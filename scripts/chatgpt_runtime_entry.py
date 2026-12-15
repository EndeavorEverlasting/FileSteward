"""ChatGPT Python entrypoint for a connector-sourced, exact-Git-blob test package.

This is the execution half of a two-tool bridge: the connected GitHub provider
must independently corroborate branch head, commit tree and blob identities.
An inbound JSON package is never an authenticated GitHub response by itself.

Does not access desktop drives, GitHub/network, alter target files, authorize
cleanup, install runtimes, claim reviews or merge anything.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import subprocess
import sys
import tempfile
from typing import Mapping

SCHEMA = "filesteward.chatgpt-runtime-source-package/v1"
RECEIPT_SCHEMA = "filesteward.chatgpt-source-test-receipt/v1"
REPOSITORY = "EndeavorEverlasting/FileSteward"
SHA = re.compile(r"[0-9a-f]{40}\Z")
SUITE = (
    "tests/test_storage_pressure.py",
    "tests/test_pressure_models.py",
    "tests/test_platform_atlas.py",
    "tests/test_chatgpt_runtime_entry.py",
)
# This is an executable subset; a validated subset cannot claim the full suite.
SOURCE_PATHS = (
    "src/filesteward/storage_pressure.py",
    "src/filesteward/pressure_models.py",
    "src/filesteward/platform_atlas.py",
    "scripts/storage_pressure_gate.py",
    "scripts/chatgpt_runtime_entry.py",
    *SUITE,
)
MAX_FILES = 32
MAX_TOTAL_BYTES = 5_000_000

# The test accounting is obtained from pytest's event stream, not prose stdout.
# This instrumentation is runtime-owned and does not alter source test bodies.
_PYTEST_RECORDER = r'''
import json
import os
from pathlib import Path

_collected = []


def pytest_collection_finish(session):
    global _collected
    _collected = [item.nodeid for item in session.items]


def pytest_sessionfinish(session, exitstatus):
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    stats = reporter.stats if reporter is not None else {}
    statuses = {key: sorted(report.nodeid for report in stats.get(key, []) if hasattr(report, "nodeid"))
                for key in ("passed", "failed", "error", "skipped", "xfailed", "xpassed")}
    Path(os.environ["FILESTEWARD_GATE_REPORT"]).write_text(
        json.dumps({"exitstatus": exitstatus, "collected": _collected, "statuses": statuses}),
        encoding="utf-8")
'''


class AdmissionError(ValueError):
    """A source bundle cannot be admitted as an exact candidate."""


def blob_sha(data: bytes) -> str:
    return hashlib.sha1(b"blob " + str(len(data)).encode("ascii") + b"\0" + data).hexdigest()


def validate_package(package: Mapping, expected_head: str) -> dict[str, bytes]:
    """Validate source bytes against a supplied complete Git tree projection.

    Independent provider authenticity is a distinct external receipt, not
    implied by a well-formed user/model-supplied package.
    """
    if not isinstance(package, dict) or package.get("schema") != SCHEMA:
        raise AdmissionError("SCHEMA_MISMATCH")
    if package.get("repository") != REPOSITORY:
        raise AdmissionError("REPOSITORY_MISMATCH")
    if not isinstance(expected_head, str) or not SHA.fullmatch(expected_head):
        raise AdmissionError("INVALID_PINNED_HEAD")
    if package.get("candidate_head") != expected_head or not isinstance(package.get("tree_sha"), str) or not SHA.fullmatch(package["tree_sha"]):
        raise AdmissionError("CANDIDATE_OR_TREE_MISMATCH")
    if package.get("truncated") is not False:
        raise AdmissionError("INCOMPLETE_PROVIDER_TREE")
    entries = package.get("tree")
    blobs = package.get("files")
    if not isinstance(entries, list) or not isinstance(blobs, list) or len(blobs) > MAX_FILES:
        raise AdmissionError("MALFORMED_BUNDLE")
    tree = {}
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            raise AdmissionError("MALFORMED_TREE_ENTRY")
        path = entry["path"]
        if path in tree or not _safe_path(path) or entry.get("type") != "blob" or not isinstance(entry.get("sha"), str) or not SHA.fullmatch(entry["sha"]):
            raise AdmissionError("UNSAFE_OR_DUPLICATE_TREE_ENTRY")
        tree[path] = entry["sha"]
    files: dict[str, bytes] = {}
    total = 0
    for item in blobs:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str) or not isinstance(item.get("content"), str):
            raise AdmissionError("MALFORMED_FILE")
        path = item["path"]
        if path not in SOURCE_PATHS or path in files or path not in tree:
            raise AdmissionError("UNAUTHORIZED_OR_DUPLICATE_SOURCE")
        if item.get("encoding") != "utf-8":
            raise AdmissionError("INVALID_ENCODING")
        data = item["content"].encode("utf-8")
        total += len(data)
        if total > MAX_TOTAL_BYTES or blob_sha(data) != tree[path]:
            raise AdmissionError("SOURCE_BLOB_MISMATCH_OR_LIMIT")
        files[path] = data
    if set(files) != set(SOURCE_PATHS):
        raise AdmissionError("MISSING_REQUIRED_SOURCE")
    return files


def _safe_path(path: str) -> bool:
    p = PurePosixPath(path)
    return not (path.startswith("/") or "\\" in path or "//" in path
                or not path or path != str(p) or any(part in {".", ".."} for part in path.split("/")))


def run_package(package: Mapping, expected_head: str) -> tuple[int, dict]:
    files = validate_package(package, expected_head)
    with tempfile.TemporaryDirectory(prefix="fs84-chatgpt-gate-") as tmp:
        root = Path(tmp)
        for relative, content in files.items():
            destination = root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(content)
        env = dict(os.environ)
        env["PYTHONPATH"] = str(root / "src")
        # No external test injection or entry-point plugin surprise.
        env.pop("PYTEST_ADDOPTS", None)
        env.pop("PYTEST_PLUGINS", None)
        (root / "gate_recorder.py").write_text(_PYTEST_RECORDER, encoding="utf-8")
        report_path = root / "test-events.json"
        env["FILESTEWARD_GATE_REPORT"] = str(report_path)
        env["PYTHONPATH"] = os.pathsep.join((str(root), str(root / "src")))
        env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
        args = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                "-p", "gate_recorder", *SUITE]
        done = subprocess.run(args, cwd=root, env=env, capture_output=True, text=True,
                              timeout=120, check=False)
        raw_report = report_path.read_text(encoding="utf-8") if report_path.is_file() else ""
    out = (done.stdout or "") + "\n" + (done.stderr or "")
    events = json.loads(raw_report) if raw_report else {}
    statuses = events.get("statuses", {})
    collected = events.get("collected", [])
    passed_ids = statuses.get("passed", [])
    passed = len(passed_ids)
    good = (done.returncode == 0 and events.get("exitstatus") == 0
            and isinstance(collected, list) and len(collected) > 0
            and len(collected) == len(set(collected)) == passed
            and set(collected) == set(passed_ids)
            and all(not statuses.get(kind) for kind in ("failed", "error", "skipped", "xfailed", "xpassed")))
    receipt = {
        "schema": RECEIPT_SCHEMA,
        "repository": REPOSITORY,
        "candidate_head": expected_head,
        "tree_sha": package["tree_sha"],
        "test_scope": "FOCUSED_EXACT_BLOBS",
        "test_paths": list(SUITE),
        "verified_source_blobs": {p: blob_sha(data) for p, data in files.items()},
        "executed": True,
        "passed": passed,
        "test_id_sha256": hashlib.sha256(json.dumps(sorted(collected)).encode()).hexdigest(),
        "failed_or_skipped": not good,
        "exit_code": done.returncode,
        "python_version": platform.python_version(),
        "runtime": "CHATGPT_PYTHON_LINUX_CONTAINER" if sys.platform.startswith("linux") else sys.platform,
        "pytest_output_sha256": hashlib.sha256(out.encode()).hexdigest(),
        "result": "SCOPED_SOURCE_TEST_PASS" if good else "HOLD_TEST",
        "provider_authentication": "SEPARATE_CONNECTED_PROVIDER_JOIN_REQUIRED",
        "full_suite": "NOT_RUN",
        "host_installation": "NOT_OBSERVED",
        "merge": "NOT_PERFORMED",
        "destructive_authority": False,
    }
    return (0 if good else 1), receipt



def compare_original_provider(receipt: Mapping, provider: Mapping) -> dict:
    """Deterministic exact-identity join; cannot authenticate the caller's JSON.

    Callers must read the ORIGINAL connected provider independently and
    establish that this specific object really came from that provider.
    A forged local projection is no more authoritative than any local file.
    """
    expected = receipt.get("verified_source_blobs")
    tree = provider.get("tree")
    known = {}
    if isinstance(tree, list):
        for row in tree:
            if isinstance(row, dict) and row.get("type") == "blob" and row.get("path") not in known:
                known[row.get("path")] = row.get("sha")
    eligible = (receipt.get("schema") == RECEIPT_SCHEMA
                and receipt.get("result") == "SCOPED_SOURCE_TEST_PASS"
                and receipt.get("test_scope") == "FOCUSED_EXACT_BLOBS"
                and tuple(receipt.get("test_paths", ())) == SUITE
                and receipt.get("executed") is True
                and receipt.get("exit_code") == 0
                and type(receipt.get("passed")) is int and receipt["passed"] > 0
                and receipt.get("failed_or_skipped") is False
                and isinstance(receipt.get("test_id_sha256"), str)
                and re.fullmatch(r"[0-9a-f]{64}", receipt["test_id_sha256"]) is not None
                and provider.get("repository") == REPOSITORY
                and provider.get("candidate_head") == receipt.get("candidate_head")
                and provider.get("tree_sha") == receipt.get("tree_sha")
                and provider.get("truncated") is False
                and isinstance(expected, dict) and set(expected) == set(SOURCE_PATHS)
                and all(known.get(path) == sha for path, sha in expected.items()))
    return {"state": "SCOPED_SOURCE_MATCH" if eligible else "HOLD_SOURCE_OR_TEST",
            "original_provider_authentication": "EXTERNAL_CONNECTED_TOOL_REQUIRED",
            "full_suite": "NOT_RUN", "merge_permission": False}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", required=True, type=Path)
    parser.add_argument("--expected-head", required=True)
    parser.add_argument("--receipt", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.package.stat().st_size > 6_000_000:
            raise AdmissionError("SOURCE_PACKAGE_TOO_LARGE")
        package = json.loads(args.package.read_text(encoding="utf-8"))
        result, receipt = run_package(package, args.expected_head)
    except (AdmissionError, OSError, json.JSONDecodeError, subprocess.TimeoutExpired) as exc:
        result, receipt = 2, {"schema": RECEIPT_SCHEMA, "result": "HOLD_SOURCE_OR_RUNTIME",
                              "error_type": type(exc).__name__,
                              "error_code": str(exc) if isinstance(exc, AdmissionError) else type(exc).__name__,
                              "provider_authentication": "NOT_ESTABLISHED"}
    if args.receipt:
        args.receipt.parent.mkdir(parents=True, exist_ok=True)
        args.receipt.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(receipt, sort_keys=True))
    return result


if __name__ == "__main__":
    raise SystemExit(main())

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
SUMMARY = re.compile(r"(?<!\w)(\d+) passed(?:,|\s|$)")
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
        args = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *SUITE]
        done = subprocess.run(args, cwd=root, env=env, capture_output=True, text=True, timeout=120, check=False)
    out = (done.stdout or "") + "\n" + (done.stderr or "")
    match = SUMMARY.search(out)
    passed = int(match.group(1)) if match else 0
    skipped = re.search(r"\b(\d+) skipped\b", out)
    xfailed = re.search(r"\b(\d+) xfailed\b", out)
    xpassed = re.search(r"\b(\d+) xpassed\b", out)
    good = (done.returncode == 0 and passed > 0 and not skipped and not xfailed and not xpassed)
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", required=True, type=Path)
    parser.add_argument("--expected-head", required=True)
    parser.add_argument("--receipt", type=Path)
    args = parser.parse_args(argv)
    try:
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

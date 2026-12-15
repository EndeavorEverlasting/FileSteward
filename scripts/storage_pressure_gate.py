"""Exact-source runtime gate. Scope proof is separate from provider authentication."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import subprocess
import sys
from urllib.parse import quote

FOCUSED = ("src/filesteward/storage_pressure.py", "tests/test_storage_pressure.py",
           "src/filesteward/pressure_models.py", "tests/test_pressure_models.py",
           "scripts/storage_pressure_gate.py", "src/filesteward/platform_atlas.py",
           "tests/test_platform_atlas.py", "scripts/chatgpt_runtime_entry.py",
           "tests/test_chatgpt_runtime_entry.py")
FULL = FOCUSED + ("scripts/windows/Invoke-StoragePressure.ps1",
                 "harness/contracts/feature-map.v1.json")


def blob_id(path):
    data = path.read_bytes()
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()


def verify_scope(root, entries, scope):
    return [p for p in scope if not (root / p).is_file() or entries.get(p) != blob_id(root / p)]


def provider_readback(ref, expected_head):
    """Authenticated original GitHub provider read via existing gh credentials."""
    base = "repos/EndeavorEverlasting/FileSteward"
    def read(endpoint):
        completed = subprocess.run(["gh", "api", endpoint], capture_output=True, text=True, check=True, timeout=60)
        return json.loads(completed.stdout)
    head = read(base + "/git/ref/heads/" + quote(ref, safe="/"))["object"]["sha"]
    if head != expected_head:
        raise ValueError("provider head changed")
    commit = read(base + "/git/commits/" + head)
    tree = read(base + "/git/trees/" + commit["tree"]["sha"] + "?recursive=1")
    if tree.get("sha") != commit["tree"]["sha"] or tree.get("truncated") is not False:
        raise ValueError("incomplete or mismatched provider tree")
    return dict(tree, candidate_head=head, projection=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    provider = parser.add_mutually_exclusive_group(required=True)
    provider.add_argument("--provider-tree", type=Path,
                          help="original provider tree projection, independently authenticate ref")
    provider.add_argument("--provider-ref", help="read exact branch from authenticated gh API")
    parser.add_argument("--expected-head", required=True)
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    try:
        tree = (provider_readback(args.provider_ref, args.expected_head) if args.provider_ref
                else json.loads(args.provider_tree.read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        print(json.dumps({"state": "HOLD_PROVIDER", "error_type": type(exc).__name__}))
        return 2
    scope = FULL if args.full else FOCUSED
    entries = {e["path"]: e["sha"] for e in tree["tree"] if e["type"] == "blob"}
    mismatches = verify_scope(root, entries, scope)
    if tree.get("candidate_head") != args.expected_head or mismatches:
        print(json.dumps({"state": "HOLD_SOURCE", "mismatches": mismatches}))
        return 2
    if args.full:
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True)
        status = subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True)
        if (head.returncode or head.stdout.strip() != args.expected_head or status.returncode or status.stdout.strip()
                or tree.get("truncated") is not False or tree.get("projection") is not False):
            print(json.dumps({"state": "HOLD_FULL_CHECKOUT"}))
            return 2
        tests = []
    else:
        tests = ["tests/test_storage_pressure.py", "tests/test_pressure_models.py", "tests/test_platform_atlas.py",
                 "tests/test_chatgpt_runtime_entry.py"]
    cmd = [sys.executable, "-m", "pytest", "-q", *tests]
    env = dict(os.environ, PYTHONPATH=str(root / "src"))
    env.pop("PYTEST_ADDOPTS", None)
    check = subprocess.run(cmd, cwd=root, env=env)
    print(json.dumps({"state": ("FULL_TEST_PASS" if args.full else "SCOPED_TEST_PASS") if check.returncode == 0 else "HOLD_TEST",
        "candidate_head": args.expected_head, "verified_blobs": {p: entries[p] for p in scope},
        "provider_authentication": "GH_API_READBACK" if args.provider_ref else "EXTERNAL_ORIGINAL_PROVIDER_READBACK_REQUIRED",
        "test_exit": check.returncode, "native_live": "NOT_OBSERVED",
        "merge_authority": False, "full_suite": "RUN" if args.full else "NOT_RUN"}))
    return check.returncode


if __name__ == "__main__":
    raise SystemExit(main())

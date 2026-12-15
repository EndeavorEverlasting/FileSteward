"""Verify exact candidate bytes and execute focused checks; never grants merge or host authority."""
from pathlib import Path
import argparse
import hashlib
import json
import subprocess
import sys

SCOPE = ("src/filesteward/storage_pressure.py", "tests/test_storage_pressure.py",
         "scripts/storage_pressure_gate.py", "scripts/windows/Invoke-StoragePressure.ps1",
         "harness/contracts/feature-map.v1.json")


def blob_id(path):
    data = path.read_bytes()
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--provider-tree", type=Path, required=True,
                        help="exact candidate Git tree read from original provider; independently authenticate")
    args = parser.parse_args()
    root = args.root.resolve()
    tree = json.loads(args.provider_tree.read_text(encoding="utf-8"))
    entries = {e["path"]: e["sha"] for e in tree["tree"] if e["type"] == "blob"}
    mismatches = [p for p in SCOPE if not (root / p).is_file()
                  or entries.get(p) != blob_id(root / p)]
    if tree.get("truncated") is not False or mismatches:
        print(json.dumps({"state": "HOLD_SOURCE", "mismatches": mismatches}))
        return 2
    cmd = [sys.executable, "-m", "pytest", "-q", "tests/test_storage_pressure.py"]
    env = dict(__import__("os").environ, PYTHONPATH=str(root / "src"))
    check = subprocess.run(cmd, cwd=root, env=env)
    print(json.dumps({"state": "SCOPED_TEST_PASS" if check.returncode == 0 else "HOLD_TEST",
        "tree_sha": tree["sha"], "verified_blobs": {p: entries[p] for p in SCOPE},
        "provider_authentication": "EXTERNAL_ORIGINAL_PROVIDER_READBACK_REQUIRED",
        "test_exit": check.returncode, "native_live": "NOT_OBSERVED",
        "merge_authority": False, "full_suite": "NOT_RUN"}))
    return check.returncode


if __name__ == "__main__":
    raise SystemExit(main())

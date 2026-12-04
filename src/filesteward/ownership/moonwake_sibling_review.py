"""Route unregistered MoonWake-named siblings into HUMAN_REVIEW.

MoonWake's autonomous Git worktree steward owns only Git-registered MoonWake
worktrees. Unregistered MoonWake-named directories, detached clones, and
non-Git siblings remain FileSteward review territory. This module invents no
deletion, merge, or scheduler authority.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Iterable, Sequence

SCHEMA = "filesteward.moonwake-sibling-review/v1"
DISPOSITION = "HUMAN_REVIEW"
REASON = "MOONWAKE_UNREGISTERED_OR_NON_GIT_SIBLING"
_NAME = re.compile(r"(?i)^moonwake(?:-.*)?$")
_NO_AUTHORITY = {"dispatch": False, "merge": False, "delete": False, "schedule": False}


def _norm(path: Path) -> str:
    return os.path.normcase(os.path.realpath(path))


def registered_moonwake_worktrees(moonwake_root: Path) -> set[str]:
    """Return Git-registered worktree paths for an explicit MoonWake checkout."""
    child = subprocess.run(
        ["git", "-C", str(moonwake_root), "worktree", "list", "--porcelain"],
        capture_output=True, text=True, timeout=60, check=False,
    )
    if child.returncode != 0:
        raise RuntimeError("MOONWAKE_WORKTREE_LIST_UNAVAILABLE")
    paths: set[str] = set()
    for line in child.stdout.splitlines():
        if line.startswith("worktree "):
            paths.add(_norm(Path(line[len("worktree "):])))
    return paths


def classify_dev_siblings(
    *,
    dev_root: Path,
    moonwake_root: Path,
    registered: Iterable[str] | None = None,
) -> dict:
    """Inventory MoonWake-named siblings under an explicit authorized dev root."""
    if not dev_root.is_dir() or not moonwake_root.is_dir():
        raise ValueError("AUTHORIZED_ROOTS_REQUIRED")
    origin = subprocess.run(
        ["git", "-C", str(moonwake_root), "remote", "get-url", "origin"],
        capture_output=True, text=True, timeout=30, check=False,
    )
    remote = (origin.stdout or "").strip().lower().removesuffix(".git").rstrip("/")
    if origin.returncode != 0 or not remote.endswith("github.com/endeavoreverlasting/moonwake"):
        raise RuntimeError("NONCANONICAL_MOONWAKE_CHECKOUT")
    known = set(registered) if registered is not None else registered_moonwake_worktrees(moonwake_root)
    known.add(_norm(moonwake_root))
    rows = []
    for entry in sorted(dev_root.iterdir(), key=lambda p: p.name.casefold()):
        if not entry.is_dir() or entry.is_symlink() or not _NAME.fullmatch(entry.name):
            continue
        path = _norm(entry)
        if path in known:
            continue
        git_marker = entry / ".git"
        rows.append({
            "name": entry.name,
            "path": str(entry.resolve()),
            "disposition": DISPOSITION,
            "reason": REASON,
            "git_marker_present": git_marker.exists(),
            "registered_moonwake_worktree": False,
            "authority": dict(_NO_AUTHORITY),
            "next_action": "FILESTEWARD_HUMAN_REVIEW",
            "moonwake_steward_scope": "OUT_OF_SCOPE",
        })
    return {
        "schema_version": SCHEMA,
        "disposition_default": DISPOSITION,
        "dev_root": str(dev_root.resolve()),
        "moonwake_root": str(moonwake_root.resolve()),
        "candidate_count": len(rows),
        "candidates": rows,
        "authority": dict(_NO_AUTHORITY),
        "proof_ceiling": "REVIEW_QUEUE_ONLY",
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dev-root", type=Path, required=True,
                        help="Explicit authorized machine dev root")
    parser.add_argument("--moonwake-root", type=Path, required=True,
                        help="Explicit MoonWake canonical checkout")
    args = parser.parse_args(argv)
    try:
        report = classify_dev_siblings(dev_root=args.dev_root, moonwake_root=args.moonwake_root)
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({
            "schema_version": SCHEMA, "state": "HELD",
            "error_type": type(exc).__name__, "error": str(exc)[:200],
            "authority": dict(_NO_AUTHORITY),
        }, indent=2, sort_keys=True))
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

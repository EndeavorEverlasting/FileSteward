"""Read-only Git evidence interop. P16 transport, never cleanup/merge authority.

The public packet deliberately excludes roots, remote URLs, branch names and
personal filenames. Raw FileSteward ownership decisions remain local.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import re
from pathlib import Path
from typing import Any, Mapping

from filesteward.ownership._git_probe import (GitProbeResult, probe_git_repository, default_git_command)

SCHEMA = "filesteward.git-evidence/v1"
ASSESSMENT_SCHEMA = "moonwake.git-evidence-assessment/v1"
OUTCOMES = frozenset({"INSPECT_REQUIRED", "ISOLATE_EXISTING_WORK", "VERIFY_CHECKOUT"})
_ALIAS = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z")
_FACTS = ("dirty", "staged", "untracked", "unpushed_or_unique",
          "remote_recoverable", "attached_worktree", "detached")
_AUTHORITY = ("dispatch", "merge", "delete")


def _read_only_git(args, *, cwd, env=None):
    """Probe-scoped Git subprocess: never refresh the index via optional locks."""
    return default_git_command(args, cwd=cwd,
                               env={**(env or {}), "GIT_OPTIONAL_LOCKS": "0"})


def _no_authority(value):
    return (isinstance(value, Mapping) and set(value) == set(_AUTHORITY)
            and all(value[key] is False for key in _AUTHORITY))


def canonical_digest(packet: Mapping[str, Any]) -> str:
    """Digest the exact JSON transport fields (no local paths or secrets)."""
    return hashlib.sha256(json.dumps(packet, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=True).encode("utf-8")).hexdigest()


def export_git_evidence(probe: GitProbeResult, *, repository_alias: str,
                        observed_at: str) -> dict[str, Any]:
    """Project a FileSteward Git probe into a privacy-minimal advisory packet."""
    if not isinstance(repository_alias, str) or not _ALIAS.fullmatch(repository_alias):
        raise ValueError("INVALID_REPOSITORY_ALIAS")
    if not isinstance(observed_at, str) or not observed_at.endswith("Z"):
        raise ValueError("INVALID_UTC_TIMESTAMP")
    try:
        when = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("INVALID_UTC_TIMESTAMP") from exc
    if when.tzinfo is None or when.utcoffset().total_seconds() != 0:
        raise ValueError("INVALID_UTC_TIMESTAMP")
    complete = bool(probe.is_repository and not probe.probe_errors)
    # Git adapter gaps may carry unexpected provider text: never export paths.
    safe_gaps = sorted({
        gap if isinstance(gap, str) and re.fullmatch(r"[a-z_]{1,64}", gap)
        else "probe_error_redacted"
        for gap in probe.probe_errors
    })
    facts: dict[str, bool | None] = {
        "dirty": not probe.clean_working_tree,
        "staged": probe.has_staged,
        "untracked": probe.has_untracked,
        "unpushed_or_unique": probe.has_unpushed_or_unique_branch,
        "remote_recoverable": probe.remote_recoverable,
        "attached_worktree": probe.is_current_worktree,
        "detached": probe.detached,
    }
    if not complete:
        facts = {key: None for key in _FACTS}
    return {
        "schema_version": SCHEMA, "producer": "FileSteward",
        "repository_alias": repository_alias, "observed_at": observed_at,
        "coverage": {"complete": complete,
                     "gaps": safe_gaps if probe.is_repository
                             else ["not_a_git_work_tree"]},
        "facts": {"is_repository": bool(probe.is_repository), **facts},
        "authority": {"dispatch": False, "merge": False, "delete": False},
    }


def consume_workflow_assessment(packet: Mapping[str, Any],
                                assessment: Mapping[str, Any]) -> dict[str, str | bool]:
    """Accept MoonWake's *advisory* feedback without changing cleanup disposition."""
    if (not isinstance(packet, Mapping) or packet.get("schema_version") != SCHEMA
            or packet.get("producer") != "FileSteward"):
        raise ValueError("UNRECOGNIZED_EVIDENCE")
    if not _no_authority(packet.get("authority")):
        raise ValueError("SOURCE_AUTHORITY_ESCALATION_REFUSED")
    if not isinstance(assessment, Mapping) or assessment.get("schema_version") != ASSESSMENT_SCHEMA:
        raise ValueError("UNRECOGNIZED_ASSESSMENT")
    alias = packet.get("repository_alias")
    if not isinstance(alias, str) or not _ALIAS.fullmatch(alias):
        raise ValueError("REPOSITORY_IDENTITY_MISSING_OR_INVALID")
    if assessment.get("repository_alias") != alias:
        raise ValueError("REPOSITORY_IDENTITY_MISMATCH")
    if assessment.get("source_digest") != canonical_digest(packet):
        raise ValueError("EVIDENCE_DIGEST_MISMATCH")
    outcome = assessment.get("outcome")
    if not isinstance(outcome, str) or outcome not in OUTCOMES:
        raise ValueError("INVALID_ASSESSMENT_OUTCOME")
    if not _no_authority(assessment.get("authority")):
        raise ValueError("AUTHORITY_ESCALATION_REFUSED")
    return {"outcome": outcome, "provenance": "advisory_only",
            "may_delete": False, "may_merge": False, "may_dispatch": False}



def main(argv: list[str] | None = None) -> int:
    """Explicitly invoked read-only probe; no workstation scan on import."""
    parser = argparse.ArgumentParser(description="Emit privacy-minimal Git evidence")
    parser.add_argument("--root", help="Explicit Git working tree (probe mode)")
    parser.add_argument("--alias", help="Opaque non-identifying repo label (probe mode)")
    parser.add_argument("--packet", help="Previously captured evidence (receipt mode)")
    parser.add_argument("--assessment", help="MoonWake advisory response (receipt mode)")
    args = parser.parse_args(argv)
    if args.packet is not None or args.assessment is not None:
        if not (args.packet and args.assessment) or args.root or args.alias:
            parser.error("EXACT_RECEIPT_INPUT_PAIR_REQUIRED")
        try:
            evidence = json.loads(Path(args.packet).read_text(encoding="utf-8"))
            assessment = json.loads(Path(args.assessment).read_text(encoding="utf-8"))
            result = consume_workflow_assessment(evidence, assessment)
        except (OSError, ValueError, TypeError) as exc:
            parser.error("INVALID_OR_UNVERIFIED_RECEIPT")
    else:
        if not args.root or not args.alias:
            parser.error("EXPLICIT_REPOSITORY_AND_ALIAS_REQUIRED")
        root = Path(args.root)
        if not root.is_dir():
            parser.error("EXPLICIT_REPOSITORY_DIRECTORY_REQUIRED")
        observed_at = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        result = export_git_evidence(probe_git_repository(root, run_git=_read_only_git), repository_alias=args.alias,
                                     observed_at=observed_at)
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

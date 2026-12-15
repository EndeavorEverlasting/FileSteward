"""Read-only pressure intelligence; the existing ownership planner owns disposition."""
from __future__ import annotations

from collections import Counter
from fractions import Fraction
from pathlib import Path
import argparse
import time
import json
import os
import stat

MODELS = {
    "capacity": ("volume_identity", "capacity_sample"),
    "regenerability": ("owner", "regeneration_proof", "recovery_cost"),
    "application_ownership": ("owner", "runtime_dependencies", "serviceability"),
    "repository_lifecycle": ("git_state", "remote_recovery", "worktree_dependencies"),
    "duplicate_redundancy": ("content_equivalence", "independent_copy", "dependency_edges"),
    "storage_tier": ("destination_capacity", "workload_latency", "relocation_support"),
    "archive_equivalence": ("archive_integrity", "member_equivalence", "recovery_test"),
    "personal_value": ("technical_safety",),
    "forecast": ("volume_identity", "capacity_history"),
    "judgment_elimination": ("repeatable_inputs", "fixed_transition", "verified_effect"),
}
WORKSTATION = {
    "git_worktrees": "repository_lifecycle", "node_dependencies": "regenerability",
    "python_environments": "regenerability", "wsl_disks": "capacity",
    "ai_harness_storage": "application_ownership", "build_artifacts": "regenerability",
    "installers": "application_ownership", "local_ai_models": "storage_tier",
    "game_assets": "personal_value", "logs": "forecast",
}


def route(model, observed_facts=()):
    """Route evidence work, not cleanup. A fact label is not verified evidence."""
    required = MODELS[model]
    missing = sorted(set(required) - set(observed_facts))
    if missing:
        kind = "EVIDENCE_ACQUISITION"
    elif model == "personal_value":
        kind = "OPERATOR_AUTHORITY"
    elif model in {"capacity", "forecast", "judgment_elimination"}:
        kind = "DETERMINISTIC_CODE_CANDIDATE"
    else:
        kind = "QUALIFIED_DECISION_MODEL_CANDIDATE"
    return {"model": model, "route": kind, "missing": missing,
            "authorization": "UNAPPROVED", "disposition": "NOT_EVALUATED"}


def forecast(total, previous_free, free, elapsed_seconds):
    """Exact linear projection for two observations of the same unchanged volume."""
    if any(type(x) is not int for x in (total, previous_free, free, elapsed_seconds)):
        raise ValueError("integer measurements required")
    if total <= 0 or not 0 <= previous_free <= total or not 0 <= free <= total or elapsed_seconds <= 0:
        raise ValueError("invalid capacity history")
    rate = Fraction(previous_free - free, elapsed_seconds)
    critical = Fraction(total, 10)
    seconds = Fraction(0) if free < critical else ((free - critical) / rate if rate > 0 else None)
    return {"growth_bytes_per_day": float(rate * 86400),
            "seconds_to_critical_boundary": None if seconds is None else float(seconds),
            "basis": "two_sample_linear_estimate", "authorization": "UNAPPROVED"}


def metrics(events):
    """One row per decision; unknown observations remain in the denominator."""
    rows = list(events)
    ids = [e["decision_id"] for e in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate decision identity")
    counts = Counter(e["outcome"] for e in rows)
    allowed = {"deterministic", "model", "operator", "unresolved"}
    if set(counts) - allowed:
        raise ValueError("unknown outcome")
    return {"observed_decisions": len(rows), "outcome_counts": dict(sorted(counts.items())),
            "deterministic_fraction": counts["deterministic"] / len(rows) if rows else None,
            "unresolved_count": counts["unresolved"], "tokens": None,
            "verified_reclaimed_bytes": None, "receipt_coverage": None}


def summarize_inventory(root, items):
    """Logical consumption only; links/placeholders/incomplete rows never become reclaim."""
    regions = {}
    for item in items:
        path = Path(item.path)
        relative = path.relative_to(root)
        key = relative.parts[0] if relative.parts else "."
        row = regions.setdefault(key, {"logical_bytes": 0, "files": 0, "gaps": 0,
                                      "allocation_unknown": 0, "shared_or_special": 0, "logical_unknown": 0})
        if item.scan_completeness.value != "COMPLETE":
            row["gaps"] += 1
        if item.entry_type.value != "FILE":
            continue
        row["files"] += 1
        row["logical_bytes"] += item.logical_size_bytes or 0
        row["logical_unknown"] += int(item.logical_size_bytes is None)
        row["allocation_unknown"] += int(item.allocated_size_bytes is None)
        row["shared_or_special"] += int(item.link_count != 1 or item.is_cloud_placeholder
                                       or item.is_reparse_point or item.is_symlink)
    return sorted((dict(region=k, **v, projected_reclaim_bytes=None) for k, v in regions.items()),
                  key=lambda r: (-r["logical_bytes"], r["region"]))


def observe(root, *, limit=10):
    """Explicit local metadata observation only. No content read or mutation."""
    from filesteward.inventory.scan import iter_inventory
    from filesteward.ownership.capacity import read_capacity, plan_capacity_strategy
    from filesteward.ownership.current import make_current_resolver
    from filesteward.ownership.actions import plan_owner_actions, dependency_summary
    root = Path(root)
    if not root.is_absolute() or ".." in root.parts or not 1 <= limit <= 100:
        raise ValueError("absolute admitted root and bounded limit required")
    for path in reversed((root, *root.parents)):
        st = path.lstat()
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
            raise ValueError("linked/reparse root refused")
    if not root.is_dir():
        raise ValueError("root must be a directory")
    from filesteward.pressure_models import windows_volume_identity
    identity = windows_volume_identity(root)
    if os.name == "nt" and identity["state"] != "FIXED_VOLUME_OBSERVED":
        raise ValueError("native fixed-volume identity unavailable: " + identity["state"])
    total, free = read_capacity(root)
    observed_at = int(time.time())
    capacity = plan_capacity_strategy((), total_bytes=total, free_bytes=free)
    regions = summarize_inventory(root, iter_inventory(str(root)))
    resolver = make_current_resolver(root)
    with resolver.read_batch():
        for row in regions[:limit]:
            path = str(root / row["region"])
            evidence = resolver(path)
            plan = plan_owner_actions(path, evidence)
            row["ownership"] = dependency_summary(path, evidence, plan)
    facts = ["capacity_sample"] + (["volume_identity"] if identity["volume_id"] else [])
    return {"root": str(root), "total_bytes": total, "free_bytes": free,
            "volume_identity": identity, "observed_at_unix": observed_at,
            "model_routes": [route(model, facts if model == "capacity" else ()) for model in MODELS],
            "workstation_routes": WORKSTATION,
            "capacity_status": capacity.status, "shortfall_bytes": capacity.shortfall_bytes,
            "regions": regions, "authorization": "UNAPPROVED", "verified_reclaimed_bytes": None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, help="explicit operator-admitted local directory")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--read-only", action="store_true", required=True)
    args = parser.parse_args()
    print(json.dumps(observe(args.root, limit=args.limit), default=str, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Read-only platform atlas projection using the existing FileSteward feature map.

Adapted ontology: MoonWake platform-feature-atlas contract v1.3.0.
The projector does not authenticate references or authorize effects.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from filesteward.storage_pressure import MODELS

SHA = re.compile(r"[0-9a-f]{40}")
APPLICABILITY = {"APPLICABLE", "NOT_APPLICABLE", "UNKNOWN"}
PUBLIC_REF = re.compile(r"(?:https://github\.com/[^/]+/[^/]+/(?:issues|pull|commit)/[A-Za-z0-9._-]+|local:sha256:[0-9a-f]{64})")


def project(mapping, candidate_sha, receipts=(), *, verified_refs=(), expected_tests=None):
    if not isinstance(candidate_sha, str) or not SHA.fullmatch(candidate_sha):
        raise ValueError("exact Git candidate SHA required")
    expected_tests = expected_tests or {}
    atlas = mapping["platform_feature_atlas"]
    platforms = [p["id"] for p in atlas["platforms"]]
    if len(platforms) != len(set(platforms)):
        raise ValueError("duplicate platforms")
    features = atlas["features"]
    models = atlas["models"]
    if {f["id"] for f in features} != {f["id"] for f in mapping["features"]}:
        raise ValueError("feature map coverage mismatch")
    if {m["id"] for m in models} != set(MODELS):
        raise ValueError("decision model coverage mismatch")
    rows = []
    for kind, records in (("feature", features), ("model", models)):
        if len(records) != len({r["id"] for r in records}):
            raise ValueError("duplicate atlas records")
        for record in records:
            cells = record["platforms"]
            if len(cells) != len(platforms) or {c["id"] for c in cells} != set(platforms):
                raise ValueError("platform coverage mismatch")
            for cell in cells:
                applicability = cell["applicability"]
                if applicability not in APPLICABILITY:
                    raise ValueError("invalid applicability")
                rows.append(dict(kind=kind, id=record["id"], owner_issue=record.get("owner_issue"),
                    platform_id=cell["id"], applicability=applicability,
                    source_test_scope="NOT_ASSESSED", native_test="NOT_ASSESSED",
                    installed="NOT_ASSESSED", live="NOT_ASSESSED", evidence_refs=[]))
    lookup = {(r["kind"], r["id"], r["platform_id"]): r for r in rows}
    seen = set()
    for receipt in receipts:
        ref = receipt.get("evidence_ref")
        if not isinstance(ref, str) or not PUBLIC_REF.fullmatch(ref) or ref not in verified_refs or ref in seen:
            continue
        seen.add(ref)
        key = (receipt.get("kind"), receipt.get("id"), receipt.get("platform_id"))
        row = lookup.get(key)
        if row is None or receipt.get("candidate_sha") != candidate_sha or row["applicability"] != "APPLICABLE":
            continue
        evidence_kind = receipt.get("evidence_kind")
        if evidence_kind == "source_test":
            executed, passed, failed, skipped = (receipt.get(k) for k in ("executed", "passed", "failed", "skipped"))
            expected = expected_tests.get(key)
            ids = receipt.get("test_ids")
            if (expected and isinstance(ids, list) and all(isinstance(i, str) for i in ids)
                    and len(ids) == len(set(ids)) == executed and set(ids) == set(expected["test_ids"])
                    and receipt.get("test_path") == expected["test_path"] and receipt.get("test_blob") == expected["test_blob"]
                    and all(type(v) is int for v in (executed, passed, failed, skipped))
                    and executed == passed > 0 and failed == skipped == 0
                    and receipt.get("scope") == "PROTOTYPE_ONLY"
                    and isinstance(receipt.get("test_blob"), str) and SHA.fullmatch(receipt["test_blob"])):
                row["source_test_scope"] = "PROTOTYPE_TESTED"
                row["evidence_refs"].append(ref)
        elif evidence_kind in {"native_test", "installation", "live_host_readback"}:
            # Each effect needs its own original-host receipt; no stage inheritance.
            if receipt.get("observed") is True and receipt.get("exact_feature") is True:
                dimension = {"native_test": "native_test", "installation": "installed", "live_host_readback": "live"}[evidence_kind]
                row[dimension] = "OBSERVED"
                row["evidence_refs"].append(ref)
    coverage = {}
    for platform in platforms:
        scoped = [r for r in rows if r["platform_id"] == platform]
        applicable = [r for r in scoped if r["applicability"] == "APPLICABLE"]
        unknown = sum(r["applicability"] == "UNKNOWN" for r in scoped)
        live = sum(r["live"] == "OBSERVED" for r in applicable)
        coverage[platform] = dict(known_applicable=len(applicable), unknown_applicability=unknown,
            not_applicable=sum(r["applicability"] == "NOT_APPLICABLE" for r in scoped),
            prototype_tested=sum(r["source_test_scope"] == "PROTOTYPE_TESTED" for r in applicable),
            native_tested=sum(r["native_test"] == "OBSERVED" for r in applicable),
            live_observed=live, live_fraction=live / len(applicable) if applicable else None,
            partial_denominator=unknown > 0)
    return dict(schema="filesteward.platform-feature-atlas-view/v1", candidate_sha=candidate_sha,
        rows=rows, coverage=coverage, merge_state="REQUIRES_SEPARATE_PROVIDER_READBACK",
        authority="READ_ONLY_PROJECTION", external_reference_authentication_required=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--map", required=True, type=Path)
    parser.add_argument("--candidate-sha", required=True)
    args = parser.parse_args()
    mapping = json.loads(args.map.read_text(encoding="utf-8"))
    print(json.dumps(project(mapping, args.candidate_sha), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

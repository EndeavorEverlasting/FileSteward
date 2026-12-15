from types import SimpleNamespace

import pytest
from filesteward.pressure_models import (duplicate_review, archive_review, tier_review,
    regeneration_cost, preference_review, history_forecast, strangler_review, operational_metrics, MATURITY, windows_volume_identity)

REFS = {"a", "b", "c", "approval", *MATURITY}


def copy(ref, file_id, **extra):
    return dict(evidence_ref=ref, sha256="a"*64, size=12, volume_id="disk",
                file_id=file_id, link_count=1, special=False) | extra


def test_duplicate_equivalence_is_not_permission():
    a, b = copy("a", "1"), copy("b", "2")
    assert duplicate_review(a, b)["state"] == "ABSTAIN_EVIDENCE"
    result = duplicate_review(a, b, verified_refs=REFS)
    assert result["state"] == "EQUIVALENT_INDEPENDENT_COPY_REVIEW"
    assert result["authorization"] == "UNAPPROVED"
    assert duplicate_review(a, copy("b", "1"), verified_refs=REFS)["state"] == "SAME_FILE_ID_NOT_REDUNDANT_COPY"
    assert duplicate_review(a, copy("b", "2", special=True), verified_refs=REFS)["state"] == "EQUAL_CONTENT_ALLOCATION_UNKNOWN"


@pytest.mark.parametrize("name", ["../file", "/file", "C:/file", "x\\file", "CON", "x."])
def test_archive_rejects_unsafe_names(name):
    row = dict(name=name, kind="file", sha256="a"*64, size=10)
    left = dict(evidence_ref="a", complete=True, integrity_ok=True, members=[row])
    right = dict(evidence_ref="b", complete=True, members=[row])
    assert archive_review(left, right, verified_refs=REFS)["state"] == "ABSTAIN_UNSAFE_MANIFEST"


def test_archive_exact_members_and_case_collision():
    row = dict(name="a.txt", kind="file", sha256="a"*64, size=10)
    a = dict(evidence_ref="a", complete=True, integrity_ok=True, members=[row])
    b = dict(evidence_ref="b", complete=True, members=[row])
    assert archive_review(a,b,verified_refs=REFS)["state"] == "EQUIVALENT_MEMBER_REVIEW"
    b["members"] = [row, dict(row,name="A.txt")]
    assert archive_review(a,b,verified_refs=REFS)["state"] == "ABSTAIN_UNSAFE_MANIFEST"


def test_tier_review_protects_capacity_and_recovery():
    row = dict(evidence_ref="a", bytes=100, destination_total=1000, destination_free=300,
               target_p95_us=20, max_p95_us=50, source_volume_id="one", destination_volume_id="two",
               owner_relocation_supported=True, restore_tested=True)
    assert tier_review(row,verified_refs=REFS)["state"] == "RELOCATION_REVIEW"
    assert tier_review(dict(row,bytes=101),verified_refs=REFS)["state"] == "DESTINATION_DOES_NOT_MEET_POLICY"
    assert tier_review(dict(row,restore_tested=False),verified_refs=REFS)["state"] == "ABSTAIN_DEPENDENCY_OR_RECOVERY"


def test_regeneration_reuses_canonical_plan_proof():
    p = SimpleNamespace(evidence_digest="revision",regeneration_digest="proof")
    e = SimpleNamespace(digest="revision",fresh=lambda: True)
    kwargs = dict(rebuild_seconds=20,download_bytes=100,throughput_bytes_per_second=10)
    assert regeneration_cost(p,e,**kwargs)["seconds"] == 30
    e.digest = "stale"
    assert regeneration_cost(p,e,**kwargs)["state"] == "ABSTAIN_REGENERATION_PROOF"


def test_preference_is_exact_and_never_approval():
    record = dict(evidence_ref="a",scope="item",revision="r",choice="ARCHIVE")
    assert preference_review(record,scope="item",revision="new",verified_refs=REFS)["state"] == "OPERATOR_VALUE_REQUIRED"
    assert preference_review(record,scope="item",revision="r",verified_refs=REFS)["authorization"] == "UNAPPROVED"


def test_history_requires_identity_and_increasing_time():
    rows = [dict(evidence_ref=ref,volume_id="v",total=1000,free=free,timestamp=t)
            for ref,free,t in [("a",300,0),("b",250,86400),("c",200,172800)]]
    assert history_forecast(rows,verified_refs=REFS)["seconds_to_critical_boundary"] == 172800
    rows[-1]["volume_id"] = "other"
    assert history_forecast(rows,verified_refs=REFS)["state"] == "ABSTAIN_VOLUME_DRIFT"


def test_strangler_requires_independent_native_and_rollback():
    rows = [dict(stage=step,evidence_ref=step,revision="r",accepted=True,
                 independent=True,rollback_proven=True,approval_ref="approval") for step in MATURITY]
    assert strangler_review(rows,revision="r",verified_refs=REFS)["reached"] == "CUTOVER_APPROVED"
    rows[-1]["rollback_proven"] = False
    result = strangler_review(rows,revision="r",verified_refs=REFS)
    assert result["reached"] == "HOST_CERTIFIED" and not result["cutover_executed"]


def test_operational_metrics_unknown_and_denominators():
    row = dict(decision_id="1",evidence_ref="a",verified_reclaimed_bytes=100_000_000_000,operator_interactions=2,
               metered_model_tokens=0,incorrect_reclaim=0,certified_candidates=1,
               unauthorized_actions=0,executed_actions=2,verified_receipts=1)
    result = operational_metrics([row],verified_refs=REFS)
    assert result["operator_interactions_per_100gb"] == 2
    assert result["metered_model_tokens"] == 0 and result["receipt_fraction"] == .5
    assert operational_metrics([dict(decision_id="unknown")])["metered_model_tokens"] is None
    with pytest.raises(ValueError):
        operational_metrics([dict(row,verified_receipts=3)],verified_refs=REFS)


def test_volume_identity_native_adapter_fixture():
    class Kernel:
        def GetVolumePathNameW(self, root, buffer, size):
            buffer.value = "C:\\"
            return True
        def GetDriveTypeW(self, root):
            return 3
        def GetVolumeNameForVolumeMountPointW(self, root, buffer, size):
            buffer.value = "\\\\?\\Volume{11111111-1111-1111-1111-111111111111}\\"
            return True
    result = windows_volume_identity("C:\\example",kernel=Kernel())
    assert result["state"] == "FIXED_VOLUME_OBSERVED" and len(result["volume_id"]) == 64
    class Network(Kernel):
        def GetDriveTypeW(self, root):
            return 4
    assert windows_volume_identity("Z:\\example",kernel=Network())["state"] == "NON_FIXED_VOLUME_REFUSED"


def test_replayed_evidence_and_file_parent_conflict_abstain():
    assert duplicate_review(copy("a","1"),copy("a","2"),verified_refs=REFS)["state"] == "ABSTAIN_EVIDENCE"
    row = dict(name="a",kind="file",sha256="a"*64,size=1)
    rows = [row,dict(row,name="a/b")]
    a = dict(evidence_ref="a",complete=True,integrity_ok=True,members=rows)
    b = dict(evidence_ref="b",complete=True,members=rows)
    assert archive_review(a,b,verified_refs=REFS)["state"] == "ABSTAIN_UNSAFE_MANIFEST"
    records = [dict(stage=step,evidence_ref="a",revision="r",accepted=True) for step in MATURITY]
    assert strangler_review(records,revision="r",verified_refs=REFS)["reached"] == "OBSERVED"
    assert operational_metrics([dict(decision_id="a",metered_model_tokens=0)])["metered_model_tokens"] is None

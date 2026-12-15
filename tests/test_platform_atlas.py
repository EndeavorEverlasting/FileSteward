from pathlib import Path
from types import SimpleNamespace
import importlib.util
import json
import subprocess
import sys

import pytest
from filesteward.platform_atlas import project
from filesteward.storage_pressure import MODELS, observe

SHA = "a"*40


def mapping():
    def cells():
        return [{"id":"python","applicability":"APPLICABLE"},{"id":"windows","applicability":"UNKNOWN"}]
    return dict(features=[{"id":"pressure"}],platform_feature_atlas={
        "platforms":[{"id":"python"},{"id":"windows"}],
        "features":[{"id":"pressure","platforms":cells()}],
        "models":[{"id":model,"platforms":cells()} for model in MODELS]})


def test_atlas_unknown_denominator_and_unverified_evidence():
    ref = "local:sha256:" + "d"*64
    expected = dict(test_path="tests/test_storage_pressure.py",test_blob="b"*40,test_ids=["a","b","c","d"])
    scopes = {("model","capacity","python"): expected}
    receipt = dict(kind="model",id="capacity",platform_id="python",candidate_sha=SHA,
                   evidence_ref=ref,evidence_kind="source_test",executed=4,passed=4,failed=0,
                   skipped=0,scope="PROTOTYPE_ONLY",**expected)
    m = mapping()
    assert project(m,SHA,[receipt])["coverage"]["python"]["prototype_tested"] == 0
    assert project(m,SHA,[receipt],verified_refs={ref})["coverage"]["python"]["prototype_tested"] == 0
    assert project(m,SHA,[dict(receipt,test_blob="c"*40)],verified_refs={ref},expected_tests=scopes)["coverage"]["python"]["prototype_tested"] == 0
    assert project(m,SHA,[dict(receipt,test_ids=["a","b","c","z"])],verified_refs={ref},expected_tests=scopes)["coverage"]["python"]["prototype_tested"] == 0
    view = project(m,SHA,[receipt],verified_refs={ref},expected_tests=scopes)
    assert view["coverage"]["python"]["prototype_tested"] == 1
    assert view["coverage"]["python"]["live_observed"] == 0
    assert view["coverage"]["windows"]["unknown_applicability"] == 11
    assert view["coverage"]["windows"]["live_fraction"] is None
    assert project(m,"c"*40,[receipt],verified_refs={ref},expected_tests=scopes)["coverage"]["python"]["prototype_tested"] == 0
    assert project(m,SHA,[dict(receipt,skipped=1)],verified_refs={ref},expected_tests=scopes)["coverage"]["python"]["prototype_tested"] == 0


def test_atlas_missing_feature_or_platform_is_refused():
    m = mapping()
    m["platform_feature_atlas"]["models"].pop()
    with pytest.raises(ValueError):
        project(m,SHA)
    m = mapping()
    m["platform_feature_atlas"]["models"][0]["platforms"].pop()
    with pytest.raises(ValueError):
        project(m,SHA)


def test_provider_adapter_rejects_stale_or_truncated(monkeypatch):
    path = Path(__file__).resolve().parents[1] / "scripts/storage_pressure_gate.py"
    spec = importlib.util.spec_from_file_location("gate",path)
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    replies = iter([{"object":{"sha":SHA}},{"tree":{"sha":"b"*40}},
                    {"sha":"b"*40,"truncated":False,"tree":[]}])
    calls = []
    def runner(cmd,**kwargs):
        calls.append(cmd)
        return SimpleNamespace(stdout=json.dumps(next(replies)))
    monkeypatch.setattr(subprocess,"run",runner)
    assert gate.provider_readback("candidate",SHA)["candidate_head"] == SHA
    assert len(calls) == 3 and all(c[:2] == ["gh","api"] for c in calls)
    replies = iter([{"object":{"sha":"c"*40}}])
    with pytest.raises(ValueError):
        gate.provider_readback("candidate",SHA)
    replies = iter([{"object":{"sha":SHA}},{"tree":{"sha":"b"*40}},{"sha":"b"*40,"truncated":True}])
    with pytest.raises(ValueError):
        gate.provider_readback("candidate",SHA)


def test_observe_calls_existing_read_only_interfaces(tmp_path,monkeypatch):
    from contextlib import nullcontext
    from types import ModuleType
    sample = tmp_path / "sample"
    sample.write_bytes(b"fixture")
    calls = []
    def module(name,**attrs):
        obj = ModuleType(name)
        vars(obj).update(attrs)
        monkeypatch.setitem(sys.modules,name,obj)
    item = SimpleNamespace(path=str(sample),entry_type=SimpleNamespace(value="FILE"),
        logical_size_bytes=7,allocated_size_bytes=None,link_count=1,
        scan_completeness=SimpleNamespace(value="COMPLETE"),is_cloud_placeholder=False,
        is_reparse_point=False,is_symlink=False)
    module("filesteward.inventory.scan",iter_inventory=lambda root: calls.append(("scan",root)) or [item])
    module("filesteward.ownership.capacity",read_capacity=lambda root:(1000,150),
        plan_capacity_strategy=lambda candidates,**kw: SimpleNamespace(status="LOW",shortfall_bytes=50))
    class Resolver:
        def read_batch(self): return nullcontext()
        def __call__(self,path): calls.append(("resolve",path)); return "evidence"
    module("filesteward.ownership.current",make_current_resolver=lambda root:Resolver())
    module("filesteward.ownership.actions",plan_owner_actions=lambda path,evidence:"plan",
        dependency_summary=lambda path,evidence,plan:{"disposition":"UNKNOWN"})
    import filesteward.pressure_models as pm
    monkeypatch.setattr(pm,"windows_volume_identity",lambda root:{"state":"FIXED_VOLUME_OBSERVED","volume_id":"v"})
    result = observe(tmp_path)
    assert result["authorization"] == "UNAPPROVED"
    assert result["regions"][0]["ownership"]["disposition"] == "UNKNOWN"
    assert result["regions"][0]["projected_reclaim_bytes"] is None
    assert result["shortfall_bytes"] == 50 and len(result["model_routes"]) == 10
    assert calls == [("scan",str(tmp_path)),("resolve",str(sample))]
    assert sample.read_bytes() == b"fixture"

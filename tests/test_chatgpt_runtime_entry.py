"""Fail-closed source materialization and cross-runtime proof separation."""
import copy
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest


def _module():
    path = Path(__file__).resolve().parents[1] / "scripts/chatgpt_runtime_entry.py"
    spec = spec_from_file_location("chatgpt_runtime_entry", path)
    result = module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def package():
    gate = _module()
    root = Path(__file__).resolve().parents[1]
    contents = [(p, (root / p).read_text(encoding="utf-8")) for p in gate.SOURCE_PATHS]
    return {"schema": gate.SCHEMA, "repository": gate.REPOSITORY,
            "candidate_head": "a" * 40, "tree_sha": "b" * 40, "truncated": False,
            "tree": [{"path": p, "type": "blob", "sha": gate.blob_sha(s.encode())} for p, s in contents],
            "files": [{"path": p, "encoding": "utf-8", "content": s} for p, s in contents]}


def test_complete_source_package_validates_but_never_authenticates_provider():
    gate = _module()
    obj = package()
    assert set(gate.validate_package(obj, "a" * 40)) == set(gate.SOURCE_PATHS)
    assert gate.RECEIPT_SCHEMA.endswith("/v1")


@pytest.mark.parametrize("mutation", [
    lambda obj: obj.update(candidate_head="c" * 40),
    lambda obj: obj.update(tree_sha="not-a-sha"),
    lambda obj: obj.update(truncated=True),
    lambda obj: obj["files"].pop(),
    lambda obj: obj["files"][0].update(content="changed"),
    lambda obj: obj["files"][0].update(path="../escape"),
    lambda obj: obj["files"][0].update(path="/tmp/escape"),
    lambda obj: obj["files"].append(copy.deepcopy(obj["files"][0])),
    lambda obj: obj["tree"].append(copy.deepcopy(obj["tree"][0])),
    lambda obj: obj.update(repository="other/project"),
    lambda obj: obj["files"][0].update(encoding="base64"),
])
def test_invalid_packages_refuse_without_execution(mutation):
    gate = _module()
    obj = package()
    mutation(obj)
    with pytest.raises(gate.AdmissionError):
        gate.validate_package(obj, "a" * 40)


def test_scope_does_not_include_private_or_native_host_paths():
    gate = _module()
    assert all(p.startswith(("src/", "tests/", "scripts/")) for p in gate.SOURCE_PATHS)
    assert "scripts/windows/Invoke-StoragePressure.ps1" not in gate.SOURCE_PATHS
    assert not gate._safe_path("../secret")
    assert not gate._safe_path("C:\\users\\secret")


@pytest.mark.parametrize("statuses", [
    {"passed": ["a"], "skipped": ["b"]},
    {"passed": ["a"], "failed": ["b"]},
    {"passed": ["a"]},
])
def test_runtime_gate_rejects_unexecuted_or_mismatched_test_events(monkeypatch, statuses):
    import json
    from types import SimpleNamespace
    gate = _module()

    def fake_run(command, *, cwd, env, capture_output, text, timeout, check):
        events = {"exitstatus": 0, "collected": ["a", "b"], "statuses": statuses}
        Path(env["FILESTEWARD_GATE_REPORT"]).write_text(json.dumps(events), encoding="utf-8")
        return SimpleNamespace(returncode=0, stdout="999 passed in 0.01s", stderr="")

    monkeypatch.setattr(gate.subprocess, "run", fake_run)
    status, receipt = gate.run_package(package(), "a" * 40)
    assert status == 1
    assert receipt["result"] == "HOLD_TEST"
    assert receipt["failed_or_skipped"] is True
    assert receipt["provider_authentication"] == "SEPARATE_CONNECTED_PROVIDER_JOIN_REQUIRED"


def test_exact_provider_join_must_not_self_authenticate():
    gate = _module()
    expected = {p: "b" * 40 for p in gate.SOURCE_PATHS}
    receipt = {"schema": gate.RECEIPT_SCHEMA, "result": "SCOPED_SOURCE_TEST_PASS",
               "test_scope": "FOCUSED_EXACT_BLOBS", "test_paths": list(gate.SUITE),
               "executed": True,
               "exit_code": 0, "passed": 5, "failed_or_skipped": False,
               "test_id_sha256": "c" * 64, "candidate_head": "a" * 40,
               "tree_sha": "b" * 40, "verified_source_blobs": expected}
    provider = {"repository": gate.REPOSITORY, "candidate_head": "a" * 40,
                "tree_sha": "b" * 40, "truncated": False,
                "tree": [{"path": p, "sha": sha, "type": "blob"} for p, sha in expected.items()]}
    result = gate.compare_original_provider(receipt, provider)
    assert result["state"] == "SCOPED_SOURCE_MATCH"
    assert result["original_provider_authentication"] == "EXTERNAL_CONNECTED_TOOL_REQUIRED"
    for delta in [{"candidate_head": "0" * 40}, {"tree_sha": "0" * 40},
                  {"truncated": True}, {"tree": []}]:
        assert gate.compare_original_provider(receipt, dict(provider, **delta))["state"] == "HOLD_SOURCE_OR_TEST"
    assert gate.compare_original_provider(dict(receipt, passed=0), provider)["state"] == "HOLD_SOURCE_OR_TEST"
    assert gate.compare_original_provider(dict(receipt, executed=False), provider)["state"] == "HOLD_SOURCE_OR_TEST"
    assert gate.compare_original_provider(dict(receipt, test_paths=[]), provider)["state"] == "HOLD_SOURCE_OR_TEST"

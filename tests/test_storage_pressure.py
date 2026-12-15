from enum import Enum
from pathlib import Path
from types import SimpleNamespace

import pytest
from filesteward.storage_pressure import MODELS, WORKSTATION, route, forecast, metrics, summarize_inventory


def test_all_models_and_workstation_routes_abstain_without_evidence():
    assert len(MODELS) == len(WORKSTATION) == 10
    assert set(WORKSTATION.values()) <= set(MODELS)
    for model in MODELS:
        result = route(model)
        assert result["route"] == "EVIDENCE_ACQUISITION"
        assert result["authorization"] == "UNAPPROVED"
        assert result["disposition"] == "NOT_EVALUATED"


@pytest.mark.parametrize("model", MODELS)
def test_complete_labels_cannot_authorize(model):
    result = route(model, MODELS[model])
    assert result["missing"] == []
    assert result["authorization"] == "UNAPPROVED"
    assert result["disposition"] == "NOT_EVALUATED"


def test_personal_value_and_strangler_are_distinct():
    assert route("personal_value", MODELS["personal_value"])["route"] == "OPERATOR_AUTHORITY"
    assert route("judgment_elimination", MODELS["judgment_elimination"])["route"] == "DETERMINISTIC_CODE_CANDIDATE"


def test_forecast_and_invalid_history():
    assert forecast(1000, 250, 200, 86400)["seconds_to_critical_boundary"] == 172800
    assert forecast(1000, 200, 210, 86400)["seconds_to_critical_boundary"] is None
    assert forecast(1000, 100, 99, 86400)["seconds_to_critical_boundary"] == 0
    for values in [(0, 0, 0, 1), (100, 101, 50, 1), (100, 90, 50, 0), (True, 0, 0, 1)]:
        with pytest.raises(ValueError):
            forecast(*values)


def test_metrics_denominators_and_unknowns():
    assert metrics([])["deterministic_fraction"] is None
    rows = [{"decision_id": "a", "outcome": "deterministic"},
            {"decision_id": "b", "outcome": "unresolved"}]
    result = metrics(rows)
    assert result["deterministic_fraction"] == .5
    assert result["unresolved_count"] == 1
    assert result["tokens"] is None
    with pytest.raises(ValueError):
        metrics(rows + rows)


def test_allocation_and_incomplete_inventory_never_imply_reclaim(tmp_path):
    def item(name, size, links, complete, placeholder=False):
        return SimpleNamespace(path=str(tmp_path / name), entry_type=SimpleNamespace(value="FILE"),
            logical_size_bytes=size, allocated_size_bytes=None, link_count=links,
            scan_completeness=SimpleNamespace(value=complete), is_cloud_placeholder=placeholder,
            is_reparse_point=False, is_symlink=False)
    rows = summarize_inventory(tmp_path, [item("one/a", 50, 2, "COMPLETE"),
        item("one/b", 100, 1, "INCOMPLETE", True), item("two/a", 10, 1, "COMPLETE")])
    assert rows[0]["region"] == "one"
    assert rows[0]["logical_bytes"] == 150
    assert rows[0]["gaps"] == 1
    assert rows[0]["shared_or_special"] == 2
    assert rows[0]["allocation_unknown"] == 2
    assert all(r["projected_reclaim_bytes"] is None for r in rows)

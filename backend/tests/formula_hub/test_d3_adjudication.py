"""D3 审定表模型：与前端 ``d3AdjudicationModel`` 逐值对拍 + 不完整判定（spec d3-d4-formula-hub-linkage §3.1）。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.formula_hub import d3_adjudication as m

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "d3_adjudication_parity.json"


def _data():
    return json.loads(FIXTURE.read_text("utf-8"))


def _close(actual, expected, path="") -> None:
    if isinstance(expected, dict):
        assert set(actual) == set(expected), f"{path}: {sorted(set(actual) ^ set(expected))}"
        for k in expected:
            _close(actual[k], expected[k], f"{path}.{k}")
    elif isinstance(expected, list):
        assert len(actual) == len(expected), path
        for i, (a, e) in enumerate(zip(actual, expected)):
            _close(a, e, f"{path}[{i}]")
    elif isinstance(expected, bool) or isinstance(expected, str) or expected is None:
        assert actual == expected, path
    else:
        assert actual == pytest.approx(expected, abs=1e-9), path


@pytest.mark.parametrize("case", _data()["cases"], ids=lambda c: c["name"])
def test_matches_frontend_fixture(case) -> None:
    data = _data()
    segments = data["custom_segments"] if case.get("custom") else data["segments"]
    model = m.totals_from_remarks(case["remarks"], segments)
    _close(model, case["expected"])
    assert m.gap_reason(model) == case["gap"]


def test_fixture_covers_the_branches() -> None:
    names = {c["name"] for c in _data()["cases"]}
    assert {"detail_sumif_with_unclassified", "overrides", "no_detail_manual", "custom_segments", "empty",
            "bad_json", "non_object_rows"} <= names
    states = {r["override"]["state"] for c in _data()["cases"] for sec in ("nature", "aging")
              for r in c["expected"][sec]["rows"] if "override" in r}
    assert states == {"S2", "S4"}


def test_nature_rows_do_not_double_count_adjustments() -> None:
    rows = [{"nature": "其他", "endUnadjusted": 300, "endAje": 20, "endRje": -10, "endAudited": 310}]
    model = m.totals_from_remarks({m.DETAIL_ITEM: json.dumps(rows), "D3-adj-nature-other-currentAje": "999"}, [])
    other = next(r for r in model["nature"]["rows"] if r["rowKey"] == "other")
    assert other["current"]["audited"] == 310, "未审取 Q、调整取 R / S；审定表手工调整在明细有行时不参与"

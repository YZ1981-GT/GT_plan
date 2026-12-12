"""D4 审定表派生行口径：与前端 ``d4AdjudicationModel`` 逐值对拍（spec d3-d4-formula-hub-linkage §4.1）。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.formula_hub import d4_adjudication as m
from tests.formula_hub.test_d3_adjudication import _close

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "d4_adjudication_parity.json"


def _cases():
    return json.loads(FIXTURE.read_text("utf-8"))["cases"]


@pytest.mark.parametrize("case", _cases(), ids=lambda c: c["name"])
def test_matches_frontend_fixture(case) -> None:
    _close(m.aggregates_from_remarks(case["remarks"]), case["expected"])


def test_gap_reason() -> None:
    model = m.aggregates_from_remarks(_cases()[0]["remarks"])
    assert "1 行没填产品" in m.gap_reason(model, "main")
    assert "1 行没填项目" in m.gap_reason(model, "other")
    assert "还没有行" in m.gap_reason(m.aggregates_from_remarks({}), "main")
    ok = m.aggregates_from_remarks({m.MAIN_ITEM: json.dumps([{"product": "甲", "months": [1]}])})
    assert m.gap_reason(ok, "main") is None

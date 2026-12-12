"""D5 / D6 审定表模型：与前端 ``d5AdjudicationModel`` / ``d6AdjudicationModel`` 逐值对拍（spec d5-d6-d7 §4 / §5）。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.formula_hub import d5_adjudication as d5
from app.services.formula_hub import d6_adjudication as d6
from tests.formula_hub.test_d7_adjudication import close

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def _cases(name: str):
    return json.loads((FIXTURES / name).read_text("utf-8"))["cases"]


@pytest.mark.parametrize("case", _cases("d5_adjudication_parity.json"), ids=lambda c: c["name"])
def test_d5_matches_frontend_fixture(case) -> None:
    model = d5.totals_from_remarks(case["remarks"])
    close(model, case["expected"])
    assert d5.gap_reason(model) == case["gap"]


@pytest.mark.parametrize("case", _cases("d6_adjudication_parity.json"), ids=lambda c: c["name"])
def test_d6_matches_frontend_fixture(case) -> None:
    model = d6.totals_from_remarks(case["remarks"])
    close(model, case["expected"])
    assert d6.gap_reason(model) == case["gap"]


def test_fixtures_cover_overrides() -> None:
    d5_states = {r["override"]["state"] for c in _cases("d5_adjudication_parity.json")
                 for r in [*c["expected"]["rows"], c["expected"]["oci"]] if "override" in r}
    d6_states = {r["override"]["state"] for c in _cases("d6_adjudication_parity.json")
                 for r in c["expected"]["gross"]["rows"] if "override" in r}
    assert d5_states == {"S2", "S4"} and d6_states == {"S2", "S4"}


def test_d5_notes_row_does_not_add_d5_3_adjustments() -> None:
    rows = [{"category": "应收票据", "endUnadjusted": 300, "endAje": 20, "endAudited": 320}]
    remarks = {d5.DETAIL_ITEM: json.dumps(rows), "D5-3-rows": json.dumps([{"category": "账项调整", "debitAmount": 50}])}
    assert d5.totals_from_remarks(remarks)["rows"][0]["current"]["audited"] == 320

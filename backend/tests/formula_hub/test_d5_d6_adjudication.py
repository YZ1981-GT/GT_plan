"""D5 / D6 审定表模型：与前端 ``d5AdjudicationModel`` / ``d6AdjudicationModel`` 逐值对拍（spec d5-d6-d7 §4 / §5）。"""
from __future__ import annotations

import json
from decimal import Decimal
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


# ── D5 小计↔TB 差异告警（P3a 守卫，2026-12-12；与 D3/D4 同型，防回漂）──────────


def _d5_tb_rows(ending: float, opening: float) -> list[dict]:
    """模拟 note_direct.code_note_rows 的单科目行（1124，非合计行）。"""
    return [{"key": "D5-note-1124", "label": "应收款项融资", "is_total": False,
             "ending": ending, "opening": opening,
             "ending_resolved": True, "opening_resolved": True}]


def _d5_remarks(end_audited: float, prior_audited: float = 0) -> dict:
    rows = [{"category": "应收票据", "itemName": "银行承兑汇票",
             "endUnadjusted": end_audited, "endAudited": end_audited,
             "priorUnadjusted": prior_audited, "priorAudited": prior_audited}]
    return {d5.DETAIL_ITEM: json.dumps(rows)}


class TestD5SubtotalTbGap:
    def test_gap_reported_with_exact_difference(self):
        model = d5.totals_from_remarks(_d5_remarks(1_423_000))
        gap = d5.subtotal_tb_gap(model, _d5_tb_rows(500_000, 0))
        assert gap is not None
        assert "D5-1 小计" in gap and "1,423,000.00" in gap and "500,000.00" in gap and "923,000.00" in gap

    def test_matching_subtotal_returns_none(self):
        model = d5.totals_from_remarks(_d5_remarks(500_000, 400_000))
        assert d5.subtotal_tb_gap(model, _d5_tb_rows(500_000, 400_000)) is None

    def test_no_detail_or_no_tb_returns_none(self):
        assert d5.subtotal_tb_gap(d5.totals_from_remarks({}), _d5_tb_rows(1, 1)) is None
        model = d5.totals_from_remarks(_d5_remarks(500_000))
        assert d5.subtotal_tb_gap(model, []) is None
        # 科目不存在（未 resolved）⇒ 不猜、不告警
        assert d5.subtotal_tb_gap(model, [{"is_total": False, "ending_resolved": False, "opening_resolved": False}]) is None

    def test_binding_entry_warnings_wired(self):
        """binding 层接线守卫：D5 分支必须真的调 subtotal_tb_gap 并把差异点名（防「写了没接上」）。"""
        from app.services.formula_push.bindings.tier_a import binding_for

        binding = binding_for("D5")
        tb_data = {"1124": {"期末余额": Decimal("500000"), "年初余额": Decimal("0")}}
        binding._last_tb_data = tb_data
        binding._last_prior_pl = None
        warnings = binding.entry_warnings(_d5_remarks(1_423_000))
        assert len(warnings) == 1 and warnings[0].startswith("D5：")
        assert "923,000.00" in warnings[0]
        # 文案指向真实动作（D5 附注主表不推送，不得复用「附注主表按试算表列示」误导文案）
        assert "请在 D5-2 明细行核对" in warnings[0]
        assert "附注主表按试算表列示" not in warnings[0]
        # 对得上时静默
        binding._last_tb_data = {"1124": {"期末余额": Decimal("1423000"), "年初余额": Decimal("0")}}
        assert binding.entry_warnings(_d5_remarks(1_423_000)) == []

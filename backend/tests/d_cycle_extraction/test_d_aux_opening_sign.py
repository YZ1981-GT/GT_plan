"""D 循环辅助余额归集：期初方向与科目方向相反、导入存成绝对值时按「期初 ± 发生 = 期末」更正符号
（spec d3-d4-formula-hub-linkage；2026-12-10 真库安徽 2203 有 2 户借方期初存成正数）。"""
from __future__ import annotations

import asyncio

from app.services.d_cycle_extraction import d_aux_import as dai
from app.services.four_table.aux_aggregation import AuxAggregationResult, AuxEntry


def test_flips_only_when_negated_opening_reconciles() -> None:
    entries = [
        AuxEntry("贷方正常", 100.0, 30.0, 50.0, 120.0),      # 贷方科目：100 + 50 − 30 = 120
        AuxEntry("借方期初存成正数", 80.0, 0.0, 10.0, -70.0),  # −80 + 10 = −70（原值 80 对不上任一式）
        AuxEntry("借方科目正常", 100.0, 50.0, 30.0, 120.0),    # 借方科目：100 + 50 − 30 = 120
        AuxEntry("对不上", 5.0, 0.0, 0.0, 9.0),               # 取反也对不上 ⇒ 不动
        AuxEntry("期初为零", 0.0, 0.0, 3.0, 3.0),
    ]
    out, fixed = dai.reconcile_opening_sign(entries)
    assert fixed == ("借方期初存成正数",)
    assert [e.opening for e in out] == [100.0, -80.0, 100.0, 5.0, 0.0]


def test_aggregate_d_cycle_aux_returns_corrected_entries(monkeypatch) -> None:
    async def prefixes(_db, _pid, _code):
        return ["2203"], "BS-046", "report_config"

    async def agg(_db, _pid, _year, _prefixes):
        return AuxAggregationResult([AuxEntry("甲", 80.0, 0.0, 10.0, -70.0)], "客户", 1, "ok")

    monkeypatch.setattr(dai, "resolve_d_cycle_gross_prefixes", prefixes)
    monkeypatch.setattr(dai, "aggregate_aux_by_name_ex", agg)
    result = asyncio.run(dai.aggregate_d_cycle_aux(None, "p", 2025, "D3"))
    assert result.entries[0].opening == -80.0 and result.opening_sign_fixed == ("甲",)

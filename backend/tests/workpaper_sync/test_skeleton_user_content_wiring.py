# -*- coding: utf-8 -*-
"""D3 / H2 / G1 / I5 / N5 的 OO→HTML 合并必须把骨架基线交给行表引擎。

没交基线时，引擎对「store 里没有的 GTROW」一律跳过，用户在模板空行里写的字不进页面。
"""
from __future__ import annotations


def test_detail_merges_hand_the_engine_a_skeleton_baseline(monkeypatch) -> None:
    seen: list = []

    def _fake(spec, *, projection, base_rows, skeleton_baseline=None):
        seen.append(skeleton_baseline)
        return [], 0, 0, set()

    monkeypatch.setattr(
        "app.services.workpaper_sync.phase5_row_table_sheet.merge_projection_into_store_rows",
        _fake,
    )
    from app.services.workpaper_sync import phase5_d3_prepaid_receipts as d3
    from app.services.workpaper_sync import phase5_g1_trading_financial_assets as g1
    from app.services.workpaper_sync import phase5_h2_construction_in_progress as h2
    from app.services.workpaper_sync import phase5_i5_other_noncurrent_assets as i5
    from app.services.workpaper_sync import phase5_n5_income_tax_expense as n5

    d3.merge_projection_into_store_rows(projection=object(), base_rows=[])
    d3.merge_projection_into_all_d3_stores(projection=object(), base_by_item={})
    h2.merge_projection_into_store_rows(projection=object(), base_rows=[])
    g1.merge_projection_into_store_rows(projection=object(), base_rows=[])
    i5.merge_projection_into_store_rows(projection=object(), base_rows=[])
    n5.merge_projection_into_store_rows(projection=object(), base_rows=[])
    # G1 三区各调一次引擎，所以次数多于 5。
    assert len(seen) >= 5
    assert all(callable(item) for item in seen)


def test_d3_baseline_builds_from_the_authoritative_template() -> None:
    from app.services.workpaper_sync.template_skeleton_baseline import baseline_for_module

    baseline = baseline_for_module(
        "app.services.workpaper_sync.phase5_d3_prepaid_receipts"
    )
    assert baseline.cells
    assert any(key[0] for key in baseline.columns)


def test_m6_page_mirror_writes_the_row_the_page_reads() -> None:
    from app.services.workpaper_sync.phase5_m6_retained_earnings import (
        merge_fixed_text_from_projection,
    )

    class _Field:
        def __init__(self, value: str) -> None:
            self.value = value
            self.is_protected = False

    class _Projection:
        def stable_keys(self):
            return ["m6_detail_rows/GTROW-M601-0010/item_name"]

        def get(self, key):
            return _Field("T13M6") if key.endswith("item_name") else None

    changed = merge_fixed_text_from_projection(projection=_Projection(), base_by_item={})
    assert "T13M6" in changed["M6-2-row-1-data"]


def test_unchanged_invalid_template_value_remains_a_pure_skeleton() -> None:
    """N5 F10：模板数值落在 text 列时，同类型同值不算用户内容；异值仍算。"""
    from app.services.workpaper_sync.contracts import ValueType
    from app.services.workpaper_sync.template_skeleton_baseline import SkeletonBaseline

    baseline = SkeletonBaseline(
        cells={"GTROW-N52-0010": {"F": 0.25}},
        columns={("income_tax_expense_detail_rows", "remark"): ("F", ValueType.text)},
    )
    common = {
        "table_key": "income_tax_expense_detail_rows",
        "row_identity": "GTROW-N52-0010",
    }
    assert baseline.carries_user_content(
        **common, fields=[("remark", 0.25)]
    ) is False
    assert baseline.carries_user_content(
        **common, fields=[("remark", 0.5)]
    ) is True

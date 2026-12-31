# -*- coding: utf-8 -*-
"""D5/D6/D7 扩容面契约 sheets[] 构建 —— 三家共用单一实现。

spec: d567-sync-coverage-via-row-table-engine

🔴 三家 provider 已被重构成 `build_orchestration(Phase5EntryConfig(...))` 配置驱动模式，
   `build_contract_payload` 仍在各 provider 里（配置的 `build_contract_payload_fn`），
   这是扩容 sheet 的正确接入点。本模块提供三家共用的构建函数，避免三份复制。

🔴 **按 sheet_key 分组**：双区两个 spec 共享同一 sheet_key（同 managed_sheet），必须归入
   **同一个** sheets[] 条目的 tables[]，否则契约解析器报「sheet_key 重复」。
"""
from __future__ import annotations

from typing import Any


def build_expansion_sheets(
    managed_row_table_specs: Any, *, with_uuid_col: bool = False
) -> list[dict[str, Any]]:
    """把扩容面行表 spec 列表翻成契约 sheets[] 条目（按 sheet_key 分组）。

    :param managed_row_table_specs: 各家 expansion 模块的 `managed_row_table_specs()` 返回值
    :param with_uuid_col: 表上写 `uuid_col`。同 sheet 双区的兄弟 binding 靠它把 spec 与 table
        一一配对（`projection_first_publication._align_specs_to_sibling_tables` 读契约 payload）；
        D5 / D6 / D7 接进发布链时打开（第一期验收任务 7）。D3 仍走默认 False —— 它的扩容接线
        归第一期批 C，此处不动它的契约 digest。
    """
    from app.services.workpaper_sync.excel_extract import TABLE_SHEET_ANCHOR
    from app.services.workpaper_sync.phase5_row_table_sheet import (
        stable_key_for as _engine_stable_key_for,
    )

    sheets: list[dict[str, Any]] = []
    by_sheet_key: dict[str, dict[str, Any]] = {}

    for spec in managed_row_table_specs:
        anchor_row = spec.header_row or spec.first_data_row - 1
        fields: list[dict[str, Any]] = []
        for column_key, column, mode, value_type, json_path, header_text, group_cell in spec.field_specs:
            field: dict[str, Any] = {
                "stable_field_key": _engine_stable_key_for(spec, column_key),
                "json_pointer": f"/rows/{{row_uuid}}/{json_path}",
                "column_key": column_key,
                "cell": {"column": column, "row_from": "row_identity"},
                "mode": mode,
                "value_type": value_type,
                "source_ref": f"源xlsx!{spec.managed_sheet}!{column}{spec.first_data_row}",
                "header_source_ref": f"源xlsx!{spec.managed_sheet}!{column}{anchor_row}",
                "store_item_id": spec.store_item_id,
                "header_text": header_text,
            }
            if group_cell:
                field["group_source_ref"] = f"源xlsx!{spec.managed_sheet}!{group_cell}"
            fields.append(field)

        table_payload = {
            "table_key": spec.table_key,
            "anchor": f"A{anchor_row}",
            "header_rows": 1,
            "row_identity": {
                "kind": "field",
                "json_pointer": f"/rows/*/{spec.row_identity_key}",
            },
            "delete_policy": "tombstone",
            # 🔴 `carries_total_formula` / `search_column` 必须**读 spec 字段**，不能硬编码。
            #    `RowTableSheetSpec.footer_carries_total_formula` 是 D3 lane 为「合计行不带
            #    公式」的区专门加的字段（默认 True）；本仓现算全部扩容 spec 里只有 D3-4 段②
            #    贷方（`GT_D34_CREDIT_ROWS`，footer 标记「差异合理性分析」）取 False。硬编码
            #    True 会让它在契约里被声明成「合计行带公式」⇒ 与模板实际不符。
            #    d5/d6/d7 现有 spec 这两个字段全取默认值 ⇒ 本次改为读字段对它们是零 diff
            #    （由三家生成脚本 check 模式实测确认）。
            "footer_anchor": {
                "marker": spec.footer_marker,
                "search_column": getattr(spec, "footer_search_column", "A") or "A",
                "carries_total_formula": bool(
                    getattr(spec, "footer_carries_total_formula", True)
                ),
            },
            "formula_mask": list(spec.formula_mask),
            "fields": fields,
        }
        # 🔴 footer 行 A 列无标签（D7-5 R14 / D7-6 R15 只有 SUM 公式）的 spec 声明
        #    `footer_marker=""`：不声明 footer_anchor（与框架层 `spec_to_contract_sheet_payload`
        #    同口径，`assert_footer_anchor_stable` 对无 footer_anchor 的表跳过）。原先补成「合计」，
        #    materialize 在 A 列找不到 ⇒ FooterAnchorDriftError（第一期验收任务 7 首版发布实测）。
        if not spec.footer_marker:
            del table_payload["footer_anchor"]
        if with_uuid_col and spec.uuid_col:
            table_payload["uuid_col"] = spec.uuid_col

        entry = by_sheet_key.get(spec.sheet_key)
        if entry is None:
            entry = {
                "sheet_key": spec.sheet_key,
                "excel_name": spec.managed_sheet,
                "locator": {"anchor": TABLE_SHEET_ANCHOR},
                "tables": [],
            }
            by_sheet_key[spec.sheet_key] = entry
            sheets.append(entry)
        entry["tables"].append(table_payload)

    return sheets


def build_adjudication_sheet(spec: Any, *, key_prefix: str) -> list[dict[str, Any]]:
    """把一个 `AdjudicationSheetSpec` 翻成契约 sheets[] 条目（per-cell 固定行）。

    🔴 审定表无 row_identity（固定行），field 的 `cell.row_from` 用固定行号。
       契约解析器要求每个 table 至少一个 field ⇒ 给每 section 一个 item_name 锚点 field。

    :param key_prefix: stable_field_key 前缀（`d5_adj` / `d6_adj` / `d7_adj`）
    """
    from app.services.workpaper_sync.excel_extract import TABLE_SHEET_ANCHOR

    if spec is None:
        return []

    header_row = spec.header_rows[0] if spec.header_rows else spec.sections[0].title_row
    return [{
        "sheet_key": spec.sheet_key,
        "excel_name": spec.managed_sheet,
        "locator": {"anchor": TABLE_SHEET_ANCHOR},
        "tables": [{
            "table_key": s.table_key,
            "anchor": f"A{s.title_row}",
            "header_rows": 2,
            "first_data_row": s.first_data_row,
            "last_data_row": s.last_data_row,
            "footer_row": s.subtotal_row,
            "row_mode": spec.row_mode.value,
            "fields": [{
                "stable_field_key": f"{key_prefix}_{s.section_key}/item_name",
                "json_pointer": f"/{s.section_key}/itemName",
                "column_key": "item_name",
                "cell": {"column": "A", "row_from": s.first_data_row},
                "mode": "editable",
                "value_type": "text",
                "source_ref": f"源xlsx!{spec.managed_sheet}!A{s.first_data_row}",
                "header_source_ref": f"源xlsx!{spec.managed_sheet}!A{header_row}",
                "store_item_id": "",
                "header_text": "项目",
            }],
        } for s in spec.sections],
    }]

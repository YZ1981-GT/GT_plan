# -*- coding: utf-8 -*-
"""D2 检查工作簿 entry 的回方向（OO → HTML）：受管行表合回各自的 store item。

第一期验收任务 10（spec workpaper-sync-phase1-bidirectional-acceptance）。

检查工作簿的出方向由各 sheet 模块手写拼装（``pilot_d2_inspection.build_combined_store_projection``），
回方向此前没有实现：注册表里没有 ``d2.inspection`` ⇒ OO 里改的检查表回不到结构化视图。

行表规格从**磁盘契约**派生（table_key / store_item_id / 每列 column_key → json 路径 / 模式 / 值类型），
几何取同序的 instrumentation spec（逐项核对 sheet_key，顺序漂移即报错），合并交框架层行表引擎
（与 D3 / D5 / D6 / D7 同一引擎）：只改受管列，``_gt`` 与宿主自有键原样保留，OO 里新增的行带上
rowId；模板骨架身份、只有杂散值的幽灵行不建。
"""
from __future__ import annotations

import dataclasses
from typing import Any, Mapping

from app.services.workpaper_sync.phase5_row_table_sheet import RowTableSheetSpec, managed_field_specs

__all__ = ["managed_row_table_specs", "merge_projection_into_all_d2_inspection_stores"]

_ROW_POINTER_PREFIX = "/rows/{row_uuid}/"

#: 幽灵行判据用哪一列（默认 A 列的名称列）。D2-7 凭证检查行常常没有客户名称
#: （抽凭回填的凭证行 customerName 为空），用凭证编号判「新增行是不是只有杂散值」。
_GHOST_ANCHOR_COLUMN: Mapping[str, str] = {
    "vc_current_rows": "voucher_no",
    "vc_post_rows": "voucher_no",
}


def _spec_for(sheet: Mapping[str, Any], table: Mapping[str, Any], geometry: Any) -> RowTableSheetSpec:
    from app.services.workpaper_sync.pilot_d2_inspection import EntrySelectionError

    table_key = str(table["table_key"])
    items = {str(f.get("store_item_id") or "") for f in table["fields"]}
    if len(items) != 1 or "" in items:
        raise EntrySelectionError(f"契约表 {table_key} 的字段应落在同一个 store item，实得 {sorted(items)}")
    fields = []
    for f in table["fields"]:
        pointer = str(f["json_pointer"])
        if not pointer.startswith(_ROW_POINTER_PREFIX):
            raise EntrySelectionError(f"契约表 {table_key} 字段 {f['column_key']} 的 json_pointer 不是行内路径: {pointer}")
        fields.append((str(f["column_key"]), str(f["cell"]["column"]), str(f["mode"]), str(f["value_type"]),
                       pointer[len(_ROW_POINTER_PREFIX):], str(f.get("header_text") or ""), ""))
    identity = str(table["row_identity"]["json_pointer"]).rsplit("/", 1)[-1]
    spec = RowTableSheetSpec(
        managed_sheet=str(sheet["excel_name"]), sheet_key=str(sheet["sheet_key"]), table_key=table_key,
        template_id=geometry.template_id, table_name=geometry.table_name, uuid_col=geometry.uuid_col,
        first_data_row=geometry.first_data_row, last_data_row=geometry.last_data_row,
        footer_row=geometry.footer_row, store_item_id=items.pop(), row_identity_key=identity,
        field_specs=tuple(fields), footer_marker=str((table.get("footer_anchor") or {}).get("marker") or "合计"),
        error_label=table_key,
    )
    anchor = _GHOST_ANCHOR_COLUMN.get(table_key)
    if anchor is None:
        return spec
    ordered = [row[0] for row in managed_field_specs(spec)]
    return dataclasses.replace(spec, ghost_row_anchor_index=ordered.index(anchor))


def managed_row_table_specs(contract: Any | None = None) -> tuple[RowTableSheetSpec, ...]:
    """本 entry 全部受管行表（契约顺序 = instrumentation 顺序）。"""
    from app.services.workpaper_sync import pilot_d2_inspection as P

    payload = (contract or P.load_entry_contract()).canonical_payload
    tables = [(sheet, table) for sheet in payload["sheets"] for table in sheet.get("tables", [])]
    geometry = P.instrumentation_specs()
    if len(tables) != len(geometry):
        raise P.EntrySelectionError(
            f"契约有 {len(tables)} 张受管表，instrumentation 有 {len(geometry)} 个 spec —— 两者须一一对应"
        )
    specs = []
    for (sheet, table), geo in zip(tables, geometry):
        if geo.sheet_key != sheet["sheet_key"]:
            raise P.EntrySelectionError(
                f"契约表 {table['table_key']} 在 {sheet['sheet_key']}，同序的 instrumentation spec 在 {geo.sheet_key}"
            )
        specs.append(_spec_for(sheet, table, geo))
    return tuple(specs)


def merge_projection_into_all_d2_inspection_stores(
    *, projection: Any, base_by_item: Mapping[str, Any]
) -> dict[str, tuple[list[dict[str, Any]], int, int, set[str]]]:
    """``store_mirror._mirror_dual_stores`` 经注册表 ``merge_all_fn`` 按名调用。"""
    from app.services.workpaper_sync.phase5_d567_entry_wiring import merge_projection_into_all_stores

    return merge_projection_into_all_stores(
        managed_row_table_specs(), projection=projection, base_by_item=base_by_item
    )

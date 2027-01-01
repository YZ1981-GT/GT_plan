# -*- coding: utf-8 -*-
"""D5 / D6 / D7 扩容面接进发布与同步链 —— 三家 entry 模块共用的伴生实现。

spec: workpaper-sync-phase1-bidirectional-acceptance · 任务 7（承接已归档的
`d567-sync-coverage-via-row-table-engine`）

═══ 修的是什么 ═══

d567 扩容只做了声明：契约 `sheets[]` 已含扩容行表与审定表静态区，但三家工厂 cfg 仍发
**单数** instrumentation（只插桩主明细表）、attach 只挂主 binding、store 只认主 item。
【测试】项目首版发布实测（2026-12-31）三家都在发布时刻结构哈希报
`sync_contract_structure_drift`，首个点名位置分别是审定表 `d51-managed` / `d61-managed` /
`d71-managed`。扩容模块的 `static_sheet_declarations()` 产出的是**契约形态**且没有调用方
（`phase5_d1_01_adjudication.static_sheet_payload_d11` 注释已记），不用它。

本模块按 spec 泛化（主 spec + 扩容 `managed_row_table_specs()`，不逐 item 手写）：

1. 复数 instrumentation：主明细表在前（主 binding），扩容行表随后；审定表经
   `mount_adjudication_static_sheet` 以 instrumentation 形态寄生在主 spec 上（G 循环同款）。
2. 出方向 `build_combined_store_projection`：每张行表按自己的 store item 走行表引擎。
3. 回方向 `merge_projection_into_all_stores`：逐 spec 走行表引擎 merge；同一 item 的多区
   （D6-3 单项 / 组合两区共用 `D6-3-rows`）按 spec 顺序穿线（引擎只动本区的行、按
   `{table_key}/` 前缀只合本表的键）。

审定表静态区的契约字段没有 store item（`store_item_id=""`，与 G11~G14 审定表同），不进 store。
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

__all__ = [
    "all_store_item_ids",
    "build_combined_store_projection",
    "instrumentation_definition_payload",
    "instrumentation_specs",
    "merge_projection_into_all_stores",
    "row_table_specs",
]


def row_table_specs(primary: Any, expansion: Any) -> tuple[Any, ...]:
    """本 entry 全部行表 spec：主明细表在前，扩容面随后（与 instrumentation 同序）。"""
    return (primary, *expansion.managed_row_table_specs())


def all_store_item_ids(specs: Sequence[Any]) -> tuple[str, ...]:
    """全部 store item（去重保序）—— 出 / 回两方向的单一口径。"""
    ids: list[str] = []
    for spec in specs:
        item_id = str(getattr(spec, "store_item_id", "") or "")
        if item_id and item_id not in ids:
            ids.append(item_id)
    return tuple(ids)


def instrumentation_specs(*, primary: Any, expansion: Any, adjudication: Any | None) -> tuple[Any, ...]:
    """主 spec + 扩容行表 spec；审定表静态区寄生在主 spec 的 `static_sheets` 上。"""
    from app.services.workpaper_sync.phase5_adjudication_sheet import (
        mount_adjudication_static_sheet,
    )

    return mount_adjudication_static_sheet((primary, *expansion.instrumentation_specs()), adjudication)


def instrumentation_definition_payload(
    *, specs: Sequence[Any], template_definition_payload: Mapping[str, Any], template_sha256: str, gate: Any
) -> dict[str, Any]:
    """复数 instrumentation definition（发布时刻与请求时刻锚点同一来源）。"""
    from app.services.workpaper_sync.definitions import canonical_digest
    from app.services.workpaper_sync.excel_instrumentation import (
        build_instrumentation_payload_for_sheets,
    )

    return build_instrumentation_payload_for_sheets(
        specs=tuple(specs),
        template_definition_sha256=canonical_digest(dict(template_definition_payload)),
        template_sha256=template_sha256,
        gate=gate,
    )


def build_combined_store_projection(
    specs: Sequence[Any],
    payloads: Mapping[str, Any],
    *,
    contract: Any,
    limits: Any | None,
    error_cls: type[Exception],
) -> Any:
    """把全部行表 store item 的载荷合成一个 Projection（materialize overlay 用）。

    缺失的 item 按该 spec 的空载荷投影（审计师还没在 HTML 侧录过那张表）。畸形载荷转成
    entry 自己的 `StorePayloadError`（domain 错误 ⇒ 4xx），并点名是哪个 item。
    """
    from app.services.workpaper_sync.adapters.base import Projection
    from app.services.workpaper_sync.phase5_row_table_sheet import (
        RowTableStorePayloadError,
        build_store_projection as _engine_build,
    )

    values: dict[str, Any] = {}
    row_keys: dict[str, tuple[str, ...]] = {}
    for spec in specs:
        raw = payloads.get(spec.store_item_id, spec.empty_payload)
        try:
            proj = _engine_build(spec, raw, contract=contract, limits=limits)
        except RowTableStorePayloadError as exc:
            raise error_cls(f"{spec.store_item_id}: {exc}") from exc
        values.update(proj.values)
        row_keys.update(dict(proj.row_keys))
    return Projection(
        contract_id=contract.contract_id,
        semantic_version=contract.semantic_version,
        document_type=contract.document_type,
        values=values,
        row_keys=row_keys,
    )


def merge_projection_into_all_stores(
    specs: Sequence[Any],
    *,
    projection: Any,
    base_by_item: Mapping[str, Any],
    skeleton_baseline: Any = None,
) -> dict[str, tuple[list[dict[str, Any]], int, int, set[str]]]:
    """回方向：按 store item 把 merged projection 合回各自的行数组。

    由 `store_mirror._mirror_dual_stores` 经注册表 `merge_all_fn` 按名调用。`base_by_item` 的值
    不是 list 时当空基线（与 D1 / D4 同款容差）。同一 item 的多区按 spec 顺序穿线，计数累加。
    `skeleton_baseline` 交给行表引擎：没传时模板骨架行仍整行跳过；传了则只跳过仍是模板原值的行。
    """
    from app.services.workpaper_sync.phase5_row_table_sheet import (
        merge_projection_into_store_rows as _engine_merge,
    )

    out: dict[str, tuple[list[dict[str, Any]], int, int, set[str]]] = {}
    for spec in specs:
        item_id = spec.store_item_id
        if item_id in out:
            rows, applied, visited, touched = out[item_id]
        else:
            base = base_by_item.get(item_id)
            rows, applied, visited, touched = (list(base) if isinstance(base, list) else []), 0, 0, set()
        merged, a, v, t = _engine_merge(
            spec,
            projection=projection,
            base_rows=rows,
            skeleton_baseline=skeleton_baseline,
        )
        out[item_id] = (merged, applied + a, visited + v, touched | set(t))
    return out

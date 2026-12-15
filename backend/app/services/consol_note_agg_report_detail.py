"""合并附注汇总三档规则 — 浮动行区溯源明细聚合（spec consol-note-agg-rules-three-tiers 任务 8 / R5.2）。

纯函数：把 ``_agg_provenance``（浮动行区行，每行 ``{entity, source_label, merged_from[]}``）
聚合成 ``agg_summary`` 的明细统计，让确认回报能展示「每组 / 每企业由什么构成」——
溯源不再只写不读。无 DB 依赖；企业名映射（node_key ``代码:角色`` → 中文企业名）由调用方
注入，映射不到时如实回退 node_key 本身（不猜名字）。

- by_column 态 ⇒ ``groups``：``[{label, rows, entity_count, entities: [{entity, name, rows}]}]``，
  组序 = 归并行序（稳定），``entities`` 序 = 组内首次出现序；
- flatten 态 ⇒ ``entity_row_counts``：``[{entity, name, rows}]``，序 = 企业首次出现序；
- 归并行 ``merged_from`` 缺失（旧数据）⇒ 按该行自身 ``{entity, source_label}`` 兜底。
"""
from __future__ import annotations

from typing import Any, Callable


def entity_display_name(entity: Any, name_map: Callable[[Any], str] | None = None) -> str:
    """溯源 entity（node_key）→ 中文展示名；映射不到 / 无映射函数时原样返回（宁缺勿造名字）。"""
    if entity is None:
        return ""
    raw = str(entity).strip()
    if not raw:
        return ""
    if name_map is not None:
        try:
            mapped = str(name_map(raw) or "").strip()
        except Exception:  # 名称解析失败不阻断回报，回退 node_key
            mapped = ""
        if mapped:
            return mapped
    return raw


def flatten_entity_counts(
    provenance: Any,
    *,
    name_map: Callable[[Any], str] | None = None,
) -> list[dict[str, Any]]:
    """平汇态：每企业浮动行数 ``[{entity, name, rows}]``（企业序 = 首次出现序）。"""
    counts: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for item in provenance or []:
        if not isinstance(item, dict):
            continue
        prov = item.get("_agg_provenance") or {}
        entity = prov.get("entity")
        key = str(entity) if entity is not None else ""
        if key not in counts:
            counts[key] = {"entity": entity, "name": entity_display_name(entity, name_map), "rows": 0}
            order.append(key)
        counts[key]["rows"] += 1
    return [counts[k] for k in order]


def merge_group_details(
    provenance: Any,
    *,
    name_map: Callable[[Any], str] | None = None,
) -> list[dict[str, Any]]:
    """归并态：每组构成明细 ``[{label, rows, entity_count, entities}]``。

    - ``rows`` = 组内浮动行数（``merged_from`` 条数，缺失时按行自身溯源兜底 1 行）；
    - ``entities`` = 组内每企业 ``[{entity, name, rows}]``（首次出现序）；
    - ``entity_count`` = 组内去重企业数。
    """
    groups: list[dict[str, Any]] = []
    for item in provenance or []:
        if not isinstance(item, dict):
            continue
        prov = item.get("_agg_provenance") or {}
        members = prov.get("merged_from")
        if not isinstance(members, list) or not members:
            members = [{"entity": prov.get("entity"), "source_label": prov.get("source_label", "")}]
        ent_counts: dict[str, dict[str, Any]] = {}
        ent_order: list[str] = []
        for m in members:
            if not isinstance(m, dict):
                continue
            entity = m.get("entity")
            key = str(entity) if entity is not None else ""
            if key not in ent_counts:
                ent_counts[key] = {"entity": entity, "name": entity_display_name(entity, name_map), "rows": 0}
                ent_order.append(key)
            ent_counts[key]["rows"] += 1
        groups.append({
            "label": str(prov.get("source_label") or "").strip(),
            "rows": sum(c["rows"] for c in ent_counts.values()),
            "entity_count": len(ent_order),
            "entities": [ent_counts[k] for k in ent_order],
        })
    return groups
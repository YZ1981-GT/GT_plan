"""合并附注明细映射工作台 —— 表对应与行对应预设（spec consol-note-mapping-workbench 任务 3，R3）。

表对应（每家企业 × 每张合并表，最多一张单体表；一张单体表可对多张合并表）按序命中即停：
1. ``confirmed``   本项目已确认的表对应（1.0）
2. ``template``    引用模板里的表对应（同表名比较键）（0.97）
3. ``static_map``  章节映射文件给的单体子表名（含跨口径 ``standalone_table_name_by_std``）（0.95）
4. ``name_exact``  合并表标题与单体表名比较键相同（0.93）
5. ``title_path`` / ``title_similar``  标题相似度 ≥ 0.85 / 0.6~0.85，表格内容（列表头、行名重合度）只加减置信度

前四种可自动确认（``AUTO_TABLE_MATCH_TYPES``），其余只是建议。行对应按表对应逐对喂现有
``suggest_template_rows``；引用模板的行对应作为最高一级历史传入，目标行按 id 找不到时按目标行名回落。
金额只作提示，不参与任何判定（R3.3）。
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

from app.services.consol_note_workbench_source import normalize_table_key

__all__ = ["AUTO_TABLE_MATCH_TYPES", "content_score", "table_presets", "row_presets", "expand_row_mappings",
           "normalize_merge"]

AUTO_TABLE_MATCH_TYPES = frozenset({"confirmed", "template", "static_map", "name_exact"})
_TITLE_PATH = 0.85
_TITLE_SIMILAR = 0.6

# 续表标题的后缀：「（续：期初数）」「（续表）」「续表」「（续）」「(续:…)」等，匹配前剥掉（R3 逐表匹配）
_CONTINUATION_RE = re.compile(r"[（(]\s*续\s*[：:，,]?[^）)]*[）)]|续表|\b续\b")


def strip_continuation(key: str) -> str:
    """剥掉表名比较键里的续表标记；剥空返回空串（纯「续表」标题不拿去比相似度）。"""
    return _CONTINUATION_RE.sub("", key or "").strip()


def _jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if (a or b) else 0.0


def content_score(target: dict[str, Any], table: dict[str, Any]) -> float:
    """内容辅助分 0~1：列表头（去第 0 列）重合度 × 0.5 + 行名重合度 × 0.5（行名对模板行名与别名）。"""
    th = {normalize_table_key(h) for h in (target.get("headers") or [])[1:] if normalize_table_key(h)}
    sh = {normalize_table_key(h) for h in (table.get("headers") or [])[1:] if normalize_table_key(h)}
    names: set[str] = set()
    for row in target.get("template_rows") or []:
        names.add(normalize_table_key(row.get("canonical_name")))
        names.update(normalize_table_key(a) for a in row.get("aliases") or [])
    names.discard("")
    labels = {normalize_table_key(r.get("label")) for r in table.get("rows") or []} - {""}
    return round(0.5 * _jaccard(th, sh) + 0.5 * _jaccard(names, labels), 3)


def _entity_tables(entity: dict[str, Any]) -> list[dict[str, Any]]:
    return [{**table, "note_section": s.get("note_section", ""), "section_title": s.get("section_title", "")}
            for s in entity.get("sections") or [] for table in s.get("tables") or []]


def _preset(entity: dict[str, Any], target: dict[str, Any], table: dict[str, Any], match_type: str,
            confidence: float, **extra: Any) -> dict[str, Any]:
    return {
        "entity_node_key": entity["node_key"],
        "consol_section_id": target["consol_section_id"],
        "source_note_section": table.get("note_section", ""),
        "source_table_key": table["table_key"],
        "source_table_ordinal": int(table.get("ordinal") or 0),
        "source_table_name": table.get("name", ""),
        "match_type": match_type,
        "confidence": round(float(confidence), 3),
        "auto": match_type in AUTO_TABLE_MATCH_TYPES,
        **extra,
    }


def _explicit(entity: dict[str, Any], target: dict[str, Any], tables: list[dict[str, Any]],
              confirmed: dict[tuple[str, str], list[tuple[str, int]]],
              template: dict[str, set[str]]) -> list[dict[str, Any]]:
    """前四级（可自动确认）。已确认的可以是多张（一张合并表收同一企业的几张单体表），其余取第一张。"""
    by_ref = {(t["table_key"], int(t.get("ordinal") or 0)): t for t in tables}
    sid = target["consol_section_id"]
    picked = [by_ref[ref] for ref in confirmed.get((entity["node_key"], sid), []) if ref in by_ref]
    if picked:
        return [_preset(entity, target, t, "confirmed", 1.0) for t in picked]
    keys = template.get(sid, set())
    hit = next((t for t in tables if t["table_key"] in keys), None)
    if hit is not None:
        return [_preset(entity, target, hit, "template", 0.97)]
    variant = entity.get("template_variant")
    static_name = (target.get("standalone_table_name_by_std") or {}).get(variant) or target.get("standalone_table_name")
    static_key = normalize_table_key(static_name)
    hit = next((t for t in tables if static_key and t["table_key"] == static_key), None)
    if hit is not None:
        return [_preset(entity, target, hit, "static_map", 0.95)]
    title_key = normalize_table_key(target.get("title"))
    hit = next((t for t in tables if title_key and t["table_key"] == title_key), None)
    if hit is not None:
        return [_preset(entity, target, hit, "name_exact", 0.93)]
    return []


def table_presets(
    source: dict[str, Any],
    *,
    confirmed: list[dict[str, Any]] | None = None,
    template_tables: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """每家可用来源企业 × 每张合并表的表对应预设。

    ``confirmed``：本项目已确认的表对应 ``[{entity_node_key, consol_section_id, source_table_key, source_table_ordinal}]``；
    ``template_tables``：引用模板的表对应 ``[{consol_section_id, source_table_key}]``（不绑企业）。
    相似度类建议里一张单体表只建议给它最像的那张合并表，避免一张泛名表被建议到整个科目。
    """
    confirmed_idx: dict[tuple[str, str], list[tuple[str, int]]] = {}
    for c in confirmed or []:
        confirmed_idx.setdefault((str(c["entity_node_key"]), str(c["consol_section_id"])), []).append(
            (str(c["source_table_key"]), int(c.get("source_table_ordinal") or 0)))
    template_idx: dict[str, set[str]] = {}
    for t in template_tables or []:
        template_idx.setdefault(str(t["consol_section_id"]), set()).add(normalize_table_key(t["source_table_key"]))

    out: list[dict[str, Any]] = []
    for entity in source.get("entities") or []:
        tables = _entity_tables(entity)
        if entity.get("status") != "found" or not tables:
            continue
        targets = source.get("targets") or []
        used_targets: set[str] = set()
        fuzzy: list[tuple[float, float, dict[str, Any], dict[str, Any]]] = []
        # 续表条目先配（映射文件 continuation 的 standalone_table_name 与来源表名几乎全等，
        # 若放到 static_map / name_exact 之后会被主表逻辑抢走）
        for target in targets:
            cont = _continuation_match(entity, target, tables,
                                       {(p["source_table_key"], int(p["source_table_ordinal"]))
                                        for p in out if p["entity_node_key"] == entity["node_key"]})
            if cont:
                out.extend(cont)
                used_targets.add(target["consol_section_id"])
        for target in targets:
            if target["consol_section_id"] in used_targets:
                continue
            explicit = _explicit(entity, target, tables, confirmed_idx, template_idx)
            if explicit:
                out.extend(explicit)
                used_targets.add(target["consol_section_id"])
                continue
            title_key = strip_continuation(normalize_table_key(target.get("title")))
            for table in tables:
                ratio = SequenceMatcher(None, title_key, strip_continuation(table["table_key"])).ratio() \
                    if title_key else 0.0
                if ratio >= _TITLE_SIMILAR:
                    fuzzy.append((ratio, content_score(target, table), target, table))
        # 相似度类：全局按（标题相似度, 内容分）从高到低贪心，一张单体表、一张合并表各只用一次。
        # 顺序换成「逐来源表」会让先处理的泛名表抢走合并表、挤掉内容更贴合的表（实测复现），
        # 全局排序保证内容分高的优先成交。仍只是建议，不自动确认。
        used_tables: set[tuple[str, int]] = {
            (p["source_table_key"], int(p["source_table_ordinal"])) for p in out
            if p["entity_node_key"] == entity["node_key"]}
        occupied = {p["consol_section_id"] for p in out if p["entity_node_key"] == entity["node_key"]}
        for ratio, content, target, table in sorted(fuzzy, key=lambda x: (-x[0], -x[1], x[2]["consol_section_id"])):
            ref = (table["table_key"], int(table.get("ordinal") or 0))
            if ref in used_tables or target["consol_section_id"] in occupied:
                continue
            used_tables.add(ref)
            occupied.add(target["consol_section_id"])
            if ratio >= _TITLE_PATH:
                out.append(_preset(entity, target, table, "title_path", min(0.92, 0.9 * ratio + 0.1 * content),
                                   title_ratio=round(ratio, 3), content_score=content))
            else:
                out.append(_preset(entity, target, table, "title_similar", 0.8 * ratio + 0.2 * content,
                                   title_ratio=round(ratio, 3), content_score=content))
        # 逐表匹配不遗漏（R3）：没得到任何对应的单体表也产出条目，供前端标「未匹配」，不静默缺席
        matched = {(p["source_table_key"], int(p["source_table_ordinal"])) for p in out
                   if p["entity_node_key"] == entity["node_key"]}
        for table in tables:
            ref = (table["table_key"], int(table.get("ordinal") or 0))
            if ref in matched:
                continue
            out.append({
                "entity_node_key": entity["node_key"],
                "consol_section_id": "",
                "source_note_section": table.get("note_section", ""),
                "source_table_key": table["table_key"],
                "source_table_ordinal": int(table.get("ordinal") or 0),
                "source_table_name": table.get("name", ""),
                "match_type": "unmatched",
                "confidence": 0.0,
                "auto": False,
                "reason": "没有匹配到本科目的合并表，请手工对应或忽略",
            })
    return out


def _continuation_match(entity: dict[str, Any], target: dict[str, Any], tables: list[dict[str, Any]],
                        taken: set[tuple[str, int]]) -> list[dict[str, Any]]:
    """续表合并条目（映射文件 match_type=continuation）：来源表剥续表标记后与任一未取来源表同名即建议。

    只是建议（confidence 0.9 以下、auto=False），确认走人工。
    """
    if str(target.get("match_type") or "") != "continuation":
        return []
    variant = entity.get("template_variant")
    static_name = (target.get("standalone_table_name_by_std") or {}).get(variant) or target.get("standalone_table_name")
    # 续表条目的 standalone_table_name 在映射文件里本身就带「（续：…）」后缀（如 五-5-3），
    # 剥后缀与不剥都试：先找带后缀的原文，找不到再按剥后缀同名找
    raw_key = normalize_table_key(static_name or target.get("title"))
    cont_key = strip_continuation(raw_key)
    if not cont_key:
        return []
    hit = next((t for t in tables
                if (t["table_key"], int(t.get("ordinal") or 0)) not in taken
                and t["table_key"] == raw_key), None)
    if hit is None:
        hit = next((t for t in tables
                    if (t["table_key"], int(t.get("ordinal") or 0)) not in taken
                    and strip_continuation(t["table_key"]) == cont_key), None)
    if hit is None:
        return []
    return [_preset(entity, target, hit, "continuation", 0.9)]


def _resolve_target(template_rows: list[dict[str, Any]], target_row_id: Any, canonical_name: Any) -> str | None:
    """模板 / 历史里的目标行在当前模板里的 id：按 id 找，找不到按目标行名回落（跨项目引用模板时模板版本不同）。"""
    ids = {str(r.get("target_row_id") or "") for r in template_rows}
    if target_row_id and str(target_row_id) in ids:
        return str(target_row_id)
    key = normalize_table_key(canonical_name)
    hits = [r for r in template_rows if key and normalize_table_key(r.get("canonical_name")) == key]
    return str(hits[0]["target_row_id"]) if len(hits) == 1 else None


def _suggestion_for(row: dict[str, Any], suggestions: list[dict[str, Any]]) -> dict[str, Any] | None:
    """来源行对应的那条建议：同名行拆开时按（分组, 组内序号）找，否则按行名找。"""
    same = [s for s in suggestions if s.get("source_label") == row["label"]]
    grouped = [s for s in same if "source_group" in s]
    if grouped:
        return next((s for s in grouped if s["source_group"] == row["group"]
                     and int(s.get("source_group_occurrence") or 0) == int(row["group_occurrence"])), None)
    return same[0] if same else None


def expand_row_mappings(
    entity_node_key: str,
    mapping: dict[str, Any],
    rows: list[dict[str, Any]],
    suggestions: list[dict[str, Any]],
    template_rows: list[dict[str, Any]],
    template_hits: dict[tuple[str, str, int], dict[str, Any]],
) -> list[dict[str, Any]]:
    """把（按行名的）建议展开成逐来源行的行对应；引用模板的命中优先；多行落同一目标 ⇒ 合并映射。

    规则模板级的行对应带分组时按（行名, 分组, 组内序号）命中，不带分组的按行名命中（键里分组为空串、序号 -1）。
    """
    from app.services.consol_note_detail_suggest import TOTAL_IGNORED_REASON, is_auto_confirmable

    out: list[dict[str, Any]] = []
    for row in rows:
        base = {
            "entity_node_key": entity_node_key,
            "consol_section_id": mapping["consol_section_id"],
            "source_table_key": mapping["source_table_key"],
            "source_table_ordinal": int(mapping.get("source_table_ordinal") or 0),
            "source_label": row["label"],
            "source_group": row["group"],
            "source_group_occurrence": int(row["group_occurrence"]),
            "source_occurrence": int(row["occurrence"]),
            "row_type": row["row_type"],
        }
        hit = template_hits.get((row["label"], row["group"], int(row["group_occurrence"]))) \
            or template_hits.get((row["label"], "", -1))
        resolved = _resolve_target(template_rows, hit.get("target_row_id"), hit.get("target_canonical_name")) \
            if hit and hit.get("mapping_action") != "ignore" else None
        if hit and hit.get("mapping_action") == "ignore":
            out.append({**base, "target_row_id": None, "mapping_action": "ignore", "match_type": "template",
                        "confidence": 0.97, "auto": True, "ignore_reason": hit.get("ignore_reason") or "模板规则：忽略"})
            continue
        if resolved:
            out.append({**base, "target_row_id": resolved, "mapping_action": "map", "match_type": "template",
                        "confidence": 0.97, "auto": True})
            continue
        s = _suggestion_for(row, suggestions) or {"match_type": "manual", "confidence": 0.0}
        target = s.get("suggested_target") if isinstance(s.get("suggested_target"), dict) else None
        ignore = s.get("mapping_action") == "ignore"
        out.append({
            **base,
            "target_row_id": None if ignore or not target else str(target.get("target_row_id") or "") or None,
            "mapping_action": "ignore" if ignore else ("map" if target else None),
            "match_type": str(s.get("match_type") or "manual"),
            "confidence": float(s.get("confidence") or 0.0),
            "auto": is_auto_confirmable(s),
            **({"ignore_reason": s.get("ignore_reason") or TOTAL_IGNORED_REASON} if ignore else {}),
        })
    return normalize_merge(out)


def normalize_merge(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """同一企业同一合并表里多条来源行落到同一目标行 ⇒ 全部「合并映射」；只剩一条的退回「映射」（闭合校验要求显式）。"""
    counts: dict[tuple[str, str, str], int] = {}
    for item in items:
        if item.get("mapping_action") in ("map", "map_merge") and item.get("target_row_id"):
            key = (item["entity_node_key"], item["consol_section_id"], item["target_row_id"])
            counts[key] = counts.get(key, 0) + 1
    for item in items:
        if item.get("mapping_action") in ("map", "map_merge") and item.get("target_row_id"):
            key = (item["entity_node_key"], item["consol_section_id"], item["target_row_id"])
            item["mapping_action"] = "map_merge" if counts[key] > 1 else "map"
    return items


def row_presets(
    source: dict[str, Any],
    table_mappings: list[dict[str, Any]],
    *,
    history_by_section: dict[str, list[dict[str, Any]]] | None = None,
    template_rows_mappings: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """按表对应逐对生成行对应预设。合并表没绑定模板的跳过（前端提示先绑定模板）。

    ``history_by_section``：本项目已确认规则的映射（``consol_note_mapping_rule.mappings``）按合并表分；
    ``template_rows_mappings``：引用模板的行对应（按 ``consol_section_id`` + ``source_table_key`` 归属）。
    """
    from app.services.consol_note_detail_suggest import suggest_template_rows

    targets = {t["consol_section_id"]: t for t in source.get("targets") or []}
    entities = {e["node_key"]: e for e in source.get("entities") or []}
    tpl_index: dict[tuple[str, str], dict[tuple[str, str, int], dict[str, Any]]] = {}
    for m in template_rows_mappings or []:
        bucket = tpl_index.setdefault((str(m["consol_section_id"]), normalize_table_key(m["source_table_key"])), {})
        group = m.get("source_group")
        key = (str(m["source_label"]), str(group), int(m.get("source_group_occurrence") or 0)) \
            if isinstance(group, str) else (str(m["source_label"]), "", -1)
        bucket[key] = m

    out: list[dict[str, Any]] = []
    for mapping in table_mappings:
        target = targets.get(mapping["consol_section_id"])
        entity = entities.get(mapping["entity_node_key"])
        if target is None or entity is None or not target.get("template_rows"):
            continue
        table = next((t for t in _entity_tables(entity) if t["table_key"] == mapping["source_table_key"]
                      and int(t.get("ordinal") or 0) == int(mapping.get("source_table_ordinal") or 0)), None)
        if table is None:
            continue
        group = {"hash": "", "source_rows": [{
            "label": r["label"], "row_type": r["row_type"], "group": r["group"],
            "group_occurrence": r["group_occurrence"], "occurrence": r["occurrence"],
            **({"_pushed_row_id": r["pushed_row_id"]} if r.get("pushed_row_id") else {}),
        } for r in table["rows"]]}
        suggestions = suggest_template_rows(
            [group], existing_template_rows=target["template_rows"],
            history_mappings=(history_by_section or {}).get(target["consol_section_id"], []),
        )
        out.extend(expand_row_mappings(
            entity["node_key"], mapping, table["rows"], suggestions, target["template_rows"],
            tpl_index.get((target["consol_section_id"], mapping["source_table_key"]), {}),
        ))
    return normalize_merge(out)

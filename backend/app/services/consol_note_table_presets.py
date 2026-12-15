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

from collections import Counter, defaultdict
from difflib import SequenceMatcher
from typing import Any

from app.services.consol_note_workbench_source import normalize_table_key
from app.services.note_table_header_library import (
    base_key, column_keys, is_continuation_name, name_period, path_keys, period_side,
)

__all__ = ["AUTO_TABLE_MATCH_TYPES", "content_score", "table_presets", "row_presets", "expand_row_mappings",
           "normalize_merge"]

AUTO_TABLE_MATCH_TYPES = frozenset({"confirmed", "template", "static_map", "name_exact"})
_TITLE_PATH = 0.85
_TITLE_SIMILAR = 0.6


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
    return [{**table, "note_section": s.get("note_section", ""),
             "requested_sections": s.get("requested_sections") or []}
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


def _ref(table: dict[str, Any]) -> tuple[str, int]:
    return table["table_key"], int(table.get("ordinal") or 0)


def _columns(table: dict[str, Any]) -> tuple[tuple, ...]:
    name = table.get("name") or table.get("title")
    paths = table.get("column_paths")
    keys = path_keys(paths, name=name) if paths else column_keys({**table, "name": name})
    return tuple((k.kind, k.period, k.measure) for k in keys[1:])


def _periods(table: dict[str, Any]) -> set[str]:
    return {side for _, period, _ in _columns(table) if (side := period_side(period))}


def _compatible_period(target_sides: set[str], table: dict[str, Any]) -> bool:
    source_sides = _periods(table)
    return not target_sides or not source_sides or bool(target_sides & source_sides)


def _choose_named(target: dict[str, Any], candidates: list[dict[str, Any]], expected: set[str]) -> list[dict[str, Any]]:
    """先核期间，多个同名候选才按完整列语义缩小；不靠先后次序排除歧义。"""
    usable = [t for t in candidates if _compatible_period(expected, t)]
    if len(usable) > 1:
        explicit_path = target.get("heading_path") or []
        expected_path = tuple(normalize_table_key(p) for p in explicit_path)
        by_path = [t for t in usable if expected_path and tuple(normalize_table_key(p) for p in
                   (t.get("heading_path") or [])) == expected_path]
        if by_path:
            usable = by_path
        columns = _columns(target)
        exact = [t for t in usable if columns and _columns(t) == columns]
        if exact:
            return exact
    return usable


def table_presets(
    source: dict[str, Any],
    *,
    confirmed: list[dict[str, Any]] | None = None,
    template_tables: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """逐来源表产出有效对应或说明；无法定位的候选不进入行预设、草稿或 Excel 对应。"""
    confirmed_idx: dict[tuple[str, str], set[tuple[str, int, str]]] = defaultdict(set)
    for c in confirmed or []:
        confirmed_idx[(str(c["entity_node_key"]), str(c["consol_section_id"]))].add(
            (str(c["source_table_key"]), int(c.get("source_table_ordinal") or 0), str(c.get("source_note_section") or "")))
    template_idx: dict[str, set[str]] = defaultdict(set)
    for t in template_tables or []:
        template_idx[str(t["consol_section_id"])].add(normalize_table_key(t["source_table_key"]))

    out: list[dict[str, Any]] = []
    for entity in source.get("entities") or []:
        tables = _entity_tables(entity)
        if entity.get("status") != "found":
            continue
        counts = Counter(_ref(t) for t in tables)
        accounted: set[str] = set()
        selected: list[dict[str, Any]] = []
        issues: dict[tuple[str, int], dict[str, str]] = defaultdict(dict)
        fuzzy: list[tuple[float, float, dict[str, Any], dict[str, Any]]] = []

        def choose(target: dict[str, Any], candidates: list[dict[str, Any]], kind: str, confidence: float,
                   *, rejected: list[dict[str, Any]] | None = None) -> None:
            sid = target["consol_section_id"]
            accounted.add(sid)
            if len(candidates) == 1 and counts[_ref(candidates[0])] == 1 and not rejected:
                selected.append(_preset(entity, target, candidates[0], kind, confidence))
                return
            if kind == "confirmed":
                reason = "已有对应失效或存在多张来源；同一企业的合并表只能对应一张单体表"
            elif rejected:
                reason = "候选表期间与目标不一致或无法确认，请手工复核"
            else:
                reason = "有多个候选（或来源标识冲突），不能唯一确定，请核对标题路径、期间和列含义"
            for table in rejected or candidates:
                issues[_ref(table)][sid] = reason

        checks = []
        for target in source.get("targets") or []:
            sid = target["consol_section_id"]
            variant = entity.get("template_variant")
            cross = (target.get("standalone_source_by_std") or {}).get(variant) or {}
            chapter = cross.get("note_section") or target.get("standalone_note_section")
            scope = [t for t in tables if not chapter or chapter in (t["note_section"], *t["requested_sections"])]
            static_name = (target.get("standalone_table_name_by_std") or {}).get(variant) or target.get("standalone_table_name")
            title = target.get("title")
            original_name = target.get("standalone_table_name")
            continuation = target.get("match_type") == "continuation" or any(
                is_continuation_name(n) for n in (title, static_name, original_name) if n)
            named_side = period_side(name_period(static_name) or name_period(title) or name_period(original_name))
            expected = _periods(target) if not named_side else {named_side}
            checks.append((target, scope, static_name, continuation, expected))

            refs = confirmed_idx[(entity["node_key"], sid)]
            if refs:
                by_ref = {ref: [t for t in tables if _ref(t) == ref[:2]
                                and (not ref[2] or ref[2] == t["note_section"])] for ref in refs}
                hits = [t for t in tables if any(t in candidates for candidates in by_ref.values())]
                stale = any(not candidates for candidates in by_ref.values())
                choose(target, hits, "confirmed", 1.0, rejected=(hits or scope or tables) if stale else None)
            elif keys := template_idx[sid]:
                hits = [t for t in scope if t["table_key"] in keys]
                if hits:
                    usable = _choose_named(target, hits, expected)
                    choose(target, usable, "template", 0.97, rejected=None if usable else hits)

        # 续表须先保留人工确认/模板；自动建议只凭名称和期间，不让期末主表兜成期初续表。
        for target, scope, static_name, continuation, expected in checks:
            sid = target["consol_section_id"]
            if sid in accounted or not continuation:
                continue
            raw = normalize_table_key(static_name or target.get("title"))
            original = target.get("standalone_table_name") or target.get("title")
            bases = {base_key(n) for n in (raw, original, target.get("title")) if n} - {""}
            hits = [t for t in scope if base_key(t["table_key"]) in bases]
            exact = [t for t in hits if t["table_key"] == raw and (is_continuation_name(raw) or _periods(t) == expected)]
            usable = [t for t in hits if (_periods(t) == expected and bool(expected)) or
                      (is_continuation_name(t["table_key"]) and _compatible_period(expected, t))]
            exact = [t for t in exact if t in usable]
            if hits:
                choose(target, _choose_named(target, exact or usable, expected), "continuation", 0.9,
                       rejected=None if usable else hits)
            accounted.add(sid)

        for target, scope, static_name, _, expected in checks:
            sid = target["consol_section_id"]
            if sid in accounted:
                continue
            for name, kind, score in ((static_name, "static_map", 0.95), (target.get("title"), "name_exact", 0.93)):
                key = normalize_table_key(name)
                hits = [t for t in scope if key and t["table_key"] == key]
                if hits:
                    usable = _choose_named(target, hits, expected)
                    choose(target, usable, kind, score, rejected=None if usable else hits)
                    break
            if sid in accounted:
                continue
            title_key = base_key(target.get("title"))
            for table in scope:
                if counts[_ref(table)] != 1 or is_continuation_name(table["table_key"]) or not _compatible_period(expected, table):
                    continue
                ratio = SequenceMatcher(None, title_key, base_key(table["table_key"])).ratio() if title_key else 0.0
                if ratio >= _TITLE_SIMILAR:
                    fuzzy.append((ratio, content_score(target, table), target, table))

        # 相似度建议全局择优；标题与内容同分不能靠表序猜测。
        taken = {(p["source_table_key"], p["source_table_ordinal"]) for p in selected}
        for ratio, content, target, table in sorted(fuzzy, key=lambda x: (-x[0], -x[1], x[2]["consol_section_id"])):
            sid = target["consol_section_id"]
            if _ref(table) in taken or sid in accounted:
                continue
            ties = [t for r, c, target2, t in fuzzy if (r, c, target2["consol_section_id"]) == (ratio, content, sid)
                    and _ref(t) not in taken]
            if len(ties) > 1:
                choose(target, ties, "title_similar", 0.0)
                continue
            taken.add(_ref(table))
            accounted.add(sid)
            kind = "title_path" if ratio >= _TITLE_PATH else "title_similar"
            score = min(0.92, 0.9 * ratio + 0.1 * content) if kind == "title_path" else 0.8 * ratio + 0.2 * content
            selected.append(_preset(entity, target, table, kind, score, title_ratio=round(ratio, 3), content_score=content))
        out.extend(selected)
        for table in tables:
            ref = _ref(table)
            reasons = issues.get(ref, {})
            if ref in taken and not reasons:
                continue
            reason = "；".join(f"{sid}：{message}" for sid, message in reasons.items())
            if counts[ref] > 1:
                reason = "同名同序号的来源跨章节重复，现有映射无法区分" + (f"；{reason}" if reason else "")
            out.append(_preset(entity, {"consol_section_id": ""}, table, "unmatched", 0.0,
                               reason=reason or "没有匹配到本科目的合并表，请手工对应或忽略",
                               candidate_target_ids=list(reasons)))
    return out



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
        hit_action = (hit or {}).get("mapping_action")
        if hit_action == "float" and row["row_type"] not in ("header", "total", "subtotal"):
            out.append({**base, "target_row_id": None, "mapping_action": "float", "match_type": "template",
                        "confidence": 0.97, "auto": True})
            continue
        resolved = _resolve_target(template_rows, hit.get("target_row_id"), hit.get("target_canonical_name")) \
            if hit and hit_action in ("map", "map_merge") else None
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

    from app.services.consol_note_mapping_rule_service import _matching_source_indexes

    history = history_by_section or {}
    out: list[dict[str, Any]] = []
    for mapping in table_mappings:
        target = targets.get(mapping["consol_section_id"])
        entity = entities.get(mapping["entity_node_key"])
        if target is None or entity is None or not target.get("template_rows"):
            continue
        hits = [t for t in _entity_tables(entity) if _ref(t) == (mapping["source_table_key"],
                                                               int(mapping.get("source_table_ordinal") or 0))]
        if len(hits) != 1:
            continue
        table = hits[0]
        group = {"hash": "", "source_rows": [{
            "label": r["label"], "row_type": r["row_type"], "group": r["group"],
            "group_occurrence": r["group_occurrence"], "occurrence": r["occurrence"],
            **({"_pushed_row_id": r["pushed_row_id"]} if r.get("pushed_row_id") else {}),
        } for r in table["rows"]]}
        section_history = history.get(target["consol_section_id"], [])
        suggestions = suggest_template_rows(
            [group], existing_template_rows=target["template_rows"], history_mappings=section_history,
        )
        template_hits = tpl_index.get((target["consol_section_id"], mapping["source_table_key"]), {})
        items = expand_row_mappings(entity["node_key"], mapping, table["rows"], suggestions,
                                    target["template_rows"], template_hits)
        if mapping.get("match_type") == "confirmed":
            target_ids = {r["target_row_id"] for r in target["template_rows"]}
            for rule_item in section_history:
                if entity["node_key"] not in rule_item.get("confirmed_nodes", ()) \
                        or rule_item.get("template_version_id") != target.get("template_version_id"):
                    continue
                action = rule_item.get("mapping_action")
                if action not in ("float", "ignore", "map", "map_merge"):
                    continue
                target_id = rule_item.get("target_row_id") if action in ("map", "map_merge") else None
                valid_target = action not in ("map", "map_merge") or target_id in target_ids
                for i in _matching_source_indexes(rule_item, group["source_rows"]):
                    if items[i]["match_type"] == "template":
                        continue
                    items[i].pop("ignore_reason", None)
                    items[i].update(mapping_action=action, target_row_id=target_id,
                                    match_type="history", confidence=1.0 if valid_target else 0.0, auto=valid_target)
                    if action == "ignore":
                        items[i]["ignore_reason"] = rule_item.get("ignore_reason") or "历史规则：忽略"
        out.extend(items)
    return normalize_merge(out)

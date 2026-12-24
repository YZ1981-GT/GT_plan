"""合并附注明细映射工作台服务（spec consol-note-mapping-workbench 任务 5）。

- :func:`load_workbench`：左右栏数据 + 已确认表对应 + 表 / 行预设 + 草稿 + 统计（只读）；
- :func:`save_draft`：草稿按版本号 CAS 保存；
- :func:`confirm_workbench`：表对应写库 → 逐合并表按企业重读来源行 → 按结构组调用 ``confirm_mapping``
  （闭合校验沿用）；任一失败抛 :class:`WorkbenchError`，调用方整体回滚。

只 flush 不 commit（路由统一提交）。行对应仍落 V186 规则 + 企业绑定，汇总链路不变。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.consol_note_workbench_models import ConsolNoteTableMapping, ConsolNoteWorkbenchDraft

__all__ = ["WorkbenchError", "load_workbench", "suggest_rows", "save_draft", "confirm_workbench", "workbench_stats"]


class WorkbenchError(Exception):
    def __init__(self, status: int, code: str, message: str, detail: Any = None):
        super().__init__(message)
        self.status, self.code, self.message, self.detail = status, code, message, detail


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def _confirmed_table_rows(db: AsyncSession, project_id: UUID, year: int,
                                section_ids: list[str]) -> list[ConsolNoteTableMapping]:
    if not section_ids:
        return []
    return list((await db.execute(sa.select(ConsolNoteTableMapping).where(
        ConsolNoteTableMapping.project_id == project_id,
        ConsolNoteTableMapping.year == year,
        ConsolNoteTableMapping.consol_section_id.in_(section_ids),
        ConsolNoteTableMapping.is_active == sa.true(),
        ConsolNoteTableMapping.confirmed_at.is_not(None),
    ))).scalars().all())


async def _draft(db: AsyncSession, project_id: UUID, year: int, node_key: str,
                 consol_parent: str) -> ConsolNoteWorkbenchDraft | None:
    return (await db.execute(sa.select(ConsolNoteWorkbenchDraft).where(
        ConsolNoteWorkbenchDraft.project_id == project_id,
        ConsolNoteWorkbenchDraft.year == year,
        ConsolNoteWorkbenchDraft.node_key == node_key,
        ConsolNoteWorkbenchDraft.consol_parent == consol_parent,
    ))).scalar_one_or_none()


def workbench_stats(source: dict[str, Any], table_mappings: list[dict[str, Any]],
                    row_mappings: list[dict[str, Any]]) -> dict[str, int]:
    """顶部统计（R1.4）：表对应已确认 / 待确认、行对应已处理 / 未处理、需复核。"""
    usable = [e for e in source.get("entities") or [] if e.get("status") == "found"]
    total_pairs = len(usable) * len(source.get("targets") or [])
    real = [m for m in table_mappings if m.get("match_type") != "unmatched"]
    tables_auto = sum(1 for m in real if m.get("auto"))
    rows_done = sum(1 for r in row_mappings if r.get("mapping_action"))
    return {
        "entity_count": len(source.get("entities") or []),
        "usable_entity_count": len(usable),
        "target_count": len(source.get("targets") or []),
        "table_pairs": total_pairs,
        "table_mapped": len(real),
        "table_confirmed": sum(1 for m in real if m.get("match_type") == "confirmed"),
        "table_needs_review": len(real) - tables_auto,
        "table_unmatched": len(table_mappings) - len(real),
        "row_total": len(row_mappings),
        "row_done": rows_done,
        "row_pending": len(row_mappings) - rows_done,
        "row_needs_review": sum(1 for r in row_mappings if r.get("mapping_action") and not r.get("auto")),
    }


async def _history_by_section(db: AsyncSession, project_id: UUID, section_ids: list[str]) -> dict[str, list]:
    from app.models.consol_note_mapping_models import ConsolNoteMappingBinding, ConsolNoteMappingRule
    from app.services.consol_note_mapping_rule_service import get_active_rules

    bindings = (await db.execute(sa.select(ConsolNoteMappingBinding.rule_id, ConsolNoteMappingBinding.entity_node_key)
        .join(ConsolNoteMappingRule, ConsolNoteMappingRule.id == ConsolNoteMappingBinding.rule_id)
        .where(ConsolNoteMappingBinding.project_id == project_id,
               ConsolNoteMappingBinding.section_id.in_(section_ids), ConsolNoteMappingBinding.status == "confirmed",
               ConsolNoteMappingRule.is_active.is_(True)))).all()
    nodes_by_rule: dict[str, set[str]] = {}
    for rule_id, node_key in bindings:
        nodes_by_rule.setdefault(str(rule_id), set()).add(node_key)
    out: dict[str, list[dict[str, Any]]] = {}
    for rule in await get_active_rules(db, project_id=project_id):
        if rule["section_id"] in section_ids:
            out.setdefault(rule["section_id"], []).extend(
                {**m, "source_structure_hash": rule["source_structure_hash"],
                 "confirmed_nodes": nodes_by_rule.get(rule["id"], set()),
                 "template_version_id": rule["template_version_id"]} for m in rule["mappings"])
    return out


async def _agg_kinds(source: dict[str, Any], tables: list[dict[str, Any]],
                     decisions: list[dict[str, Any]]) -> None:
    """只用实际对应的单体表预判档位，显式行决定优先。"""
    from app.services.consol_note_agg_rules import classify_table_kind, suggest_merge_columns
    from app.services.consol_note_table_presets import _entity_tables, _ref

    def key(row: dict[str, Any]) -> tuple:
        return (row.get("entity_node_key"), row.get("consol_section_id"), row.get("source_table_key"),
                row.get("source_table_ordinal"))

    sources: dict[tuple, list[dict[str, Any]]] = {}
    for entity in source.get("entities") or []:
        if entity.get("status") != "found":
            continue
        for table in _entity_tables(entity):
            sources.setdefault((entity["node_key"], *_ref(table)), []).append(table)
    decided = {(*key(r), r.get("source_label"), r.get("source_group"), r.get("source_group_occurrence")): r
               for r in decisions}
    has_source_rows = any(t.get("rows") for hits in sources.values() for t in hits)
    for target in source.get("targets") or []:
        sid = target["consol_section_id"]
        template = target.get("template_rows") or []
        detail_ids = {str(r.get("target_row_id") or "") for r in template
                      if r.get("row_type") not in ("header", "total", "subtotal")}
        fixed = floating = matched = failed = False
        for m in tables:
            if m.get("consol_section_id") != sid or m.get("match_type") == "unmatched":
                continue
            node, _, table_key, ordinal = key(m)
            hits = sources.get((node, table_key, ordinal), [])
            if len(hits) != 1 or (m.get("source_note_section") and m["source_note_section"] != hits[0]["note_section"]):
                continue
            matched = True
            for row in hits[0]["rows"]:
                if row.get("row_type") in ("header", "total", "subtotal"):
                    continue
                decision = decided.get((*key(m), row["label"], row["group"], row["group_occurrence"]), {})
                action = decision.get("mapping_action")
                target_id = str(decision.get("target_row_id") or "")
                if action == "float" and not target_id:
                    floating = True
                elif action in ("map", "map_merge") and target_id in detail_ids:
                    fixed = True
                elif not action:
                    # 未决定的行只用于预览结构，不自动生成浮动规则。
                    try:
                        extra = bool(classify_table_kind(template, [row])["floating"])
                    except Exception:  # noqa: BLE001 — 预览判档失败不阻断工作台
                        failed = True
                        break
                    floating |= extra
                    fixed |= not extra
        target["agg_kind"] = ("mixed" if fixed else "floating") if floating and not failed else "fixed"
        target["agg_kind_degraded"] = failed or (not matched and has_source_rows)
        target["suggested_merge_columns"] = suggest_merge_columns(target.get("headers") or [])


async def load_workbench(
    db: AsyncSession, *, project_id: UUID, year: int, consol_parent: str, node_key: str | None = None,
    template_payload: dict[str, Any] | None = None, include_excel_context: bool = False,
) -> dict[str, Any]:
    """工作台载荷。``template_payload`` 为引用的规则模板（作为最高一级预设套用，不落库）。"""
    from app.services.consol_note_confirmed_agg import bound_rule_options, collect_options
    from app.services.consol_note_table_presets import row_presets, table_presets
    from app.services.consol_note_workbench_source import load_workbench_source

    source = await load_workbench_source(db, project_id=project_id, year=year, consol_parent=consol_parent,
                                         node_key=node_key)
    section_ids = [t["consol_section_id"] for t in source["targets"]]
    confirmed_options, option_conflicts = collect_options(await bound_rule_options(db, project_id, section_ids))
    confirmed = [{"entity_node_key": r.entity_node_key, "consol_section_id": r.consol_section_id,
                  "source_table_key": r.source_table_key, "source_table_ordinal": r.source_table_ordinal,
                  "source_note_section": r.standalone_note_section}
                 for r in await _confirmed_table_rows(db, project_id, year, section_ids)]
    scope_nodes = {e["node_key"] for e in source["entities"]}
    tpl = template_payload or {}
    tables = table_presets(source, confirmed=confirmed, template_tables=tpl.get("table_mappings") or [])
    history = await _history_by_section(db, project_id, section_ids)
    rows = row_presets(source, tables, history_by_section=history,
                       template_rows_mappings=tpl.get("row_mappings") or [])
    draft = await _draft(db, project_id, year, node_key or "", consol_parent)
    payload = draft.payload if draft else {}
    await _agg_kinds(source,
                     payload["table_mappings"] if isinstance(payload.get("table_mappings"), list) else tables,
                     payload["row_mappings"] if isinstance(payload.get("row_mappings"), list) else rows)
    return {
        **source,
        "table_mappings": tables,
        "row_mappings": rows,
        "confirmed_agg_options": confirmed_options,
        "agg_option_conflicts": option_conflicts,
        "draft": {"payload": draft.payload, "version": draft.version,
                  "updated_at": draft.updated_at.isoformat() if draft.updated_at else None} if draft else None,
        **({
            "confirmed_table_mappings": [m for m in confirmed if m["entity_node_key"] in scope_nodes],
            "confirmed_row_mappings": [
                (sid, sorted(row["confirmed_nodes"] & scope_nodes), row["template_version_id"],
                 row["source_structure_hash"], row.get("source_label"), row.get("source_group"),
                 row.get("source_group_occurrence"), row.get("mapping_action"), row.get("target_row_id"),
                 row.get("ignore_reason"))
                for sid, decisions in history.items() for row in decisions if row["confirmed_nodes"] & scope_nodes
            ],
        } if include_excel_context else {}),
        "stats": workbench_stats(source, tables, rows),
    }


async def suggest_rows(
    db: AsyncSession, *, project_id: UUID, year: int, consol_parent: str, node_key: str | None,
    table_mappings: list[dict[str, Any]], template_payload: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """用户改了表对应后，按新的表对应重算行对应预设（前端只替换受影响的那几对）。"""
    from app.services.consol_note_table_presets import row_presets
    from app.services.consol_note_workbench_source import load_workbench_source

    source = await load_workbench_source(db, project_id=project_id, year=year, consol_parent=consol_parent,
                                         node_key=node_key)
    valid = _validate_table_mappings(source, table_mappings)
    section_ids = [t["consol_section_id"] for t in source["targets"]]
    return row_presets(source, valid, history_by_section=await _history_by_section(db, project_id, section_ids),
                       template_rows_mappings=(template_payload or {}).get("row_mappings") or [])


async def save_draft(
    db: AsyncSession, *, project_id: UUID, year: int, consol_parent: str, node_key: str | None,
    payload: dict[str, Any], expected_version: int | None, user_id: UUID | None,
) -> dict[str, Any]:
    """草稿 CAS：已有草稿须带对得上的版本号；首次保存 ``expected_version`` 须为空或 0。"""
    draft = await _draft(db, project_id, year, node_key or "", consol_parent)
    if draft is None:
        if expected_version not in (None, 0):
            raise WorkbenchError(409, "DRAFT_VERSION_CONFLICT", "草稿已被删除或尚未保存，请重新打开工作台")
        draft = ConsolNoteWorkbenchDraft(project_id=project_id, year=year, node_key=node_key or "",
                                         consol_parent=consol_parent, payload=payload, version=1,
                                         updated_by=user_id, updated_at=_now())
        db.add(draft)
    else:
        if expected_version != draft.version:
            raise WorkbenchError(409, "DRAFT_VERSION_CONFLICT", "草稿已被其他人修改，请刷新后再保存",
                                 {"current_version": draft.version})
        draft.payload, draft.version = payload, draft.version + 1
        draft.updated_by, draft.updated_at = user_id, _now()
    await db.flush()
    return {"version": draft.version, "updated_at": draft.updated_at.isoformat()}


def _validate_table_mappings(source: dict[str, Any], table_mappings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """表对应须指向本科目的合并表与该企业现有的单体表；一家企业一张合并表只能对一张单体表。

    ``unmatched`` 预设条目（没有目标合并表，只为「逐表不遗漏」展示）在这里直接丢弃。
    """
    targets = {t["consol_section_id"] for t in source.get("targets") or []}
    tables = {
        e["node_key"]: {(t["table_key"], int(t["ordinal"])): (t, s) for s in e.get("sections") or []
                        for t in s.get("tables") or []}
        for e in source.get("entities") or [] if e.get("status") == "found"
    }
    from collections import Counter

    duplicates = {
        (e["node_key"], ref) for e in source.get("entities") or [] if e.get("status") == "found"
        for ref, count in Counter((t["table_key"], int(t["ordinal"])) for s in e.get("sections") or []
                                  for t in s.get("tables") or []).items() if count > 1
    }
    problems: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    out: list[dict[str, Any]] = []
    for m in table_mappings:
        if m.get("match_type") == "unmatched":
            continue
        node, sid = str(m.get("entity_node_key") or ""), str(m.get("consol_section_id") or "")
        ref = (str(m.get("source_table_key") or ""), int(m.get("source_table_ordinal") or 0))
        hit = tables.get(node, {}).get(ref)
        if sid not in targets:
            problems.append({"entity_node_key": node, "consol_section_id": sid, "reason": "合并表不属于本科目"})
        elif (node, ref) in duplicates:
            problems.append({"entity_node_key": node, "consol_section_id": sid,
                             "reason": "同名同序号的来源跨章节重复，现有映射无法区分"})
        elif hit is None:
            problems.append({"entity_node_key": node, "consol_section_id": sid,
                             "reason": "该企业单体附注里没有这张表（来源已变化或企业不可用），请刷新工作台"})
        elif (node, sid) in seen:
            problems.append({"entity_node_key": node, "consol_section_id": sid,
                             "reason": "同一企业的一张合并表只能对应一张单体表"})
        else:
            seen.add((node, sid))
            table, section = hit
            out.append({**m, "entity_node_key": node, "consol_section_id": sid, "source_table_key": ref[0],
                        "source_table_ordinal": ref[1], "source_table_name": table.get("name", ""),
                        "source_note_section": section.get("note_section", "")})
    if problems:
        raise WorkbenchError(422, "INVALID_TABLE_MAPPINGS", f"有 {len(problems)} 条表对应无效", {"problems": problems})
    return out


async def _replace_table_mappings(db: AsyncSession, *, project_id: UUID, year: int, source: dict[str, Any],
                                  mappings: list[dict[str, Any]], user_id: UUID | None) -> None:
    """本科目、本节点范围内企业的表对应整体替换（旧的停用，不物理删）。"""
    section_ids = [t["consol_section_id"] for t in source.get("targets") or []]
    scope = [e["node_key"] for e in source.get("entities") or []]
    pids = {e["node_key"]: UUID(str(e["project_id"])) for e in source.get("entities") or []}
    if section_ids and scope:
        await db.execute(sa.update(ConsolNoteTableMapping).where(
            ConsolNoteTableMapping.project_id == project_id,
            ConsolNoteTableMapping.year == year,
            ConsolNoteTableMapping.consol_section_id.in_(section_ids),
            ConsolNoteTableMapping.entity_node_key.in_(scope),
            ConsolNoteTableMapping.is_active == sa.true(),
        ).values(is_active=False).execution_options(synchronize_session=False))
        await db.flush()
    now = _now()
    for m in mappings:
        db.add(ConsolNoteTableMapping(
            project_id=project_id, year=year, consol_section_id=m["consol_section_id"],
            entity_node_key=m["entity_node_key"], entity_project_id=pids[m["entity_node_key"]],
            standalone_note_section=m.get("source_note_section", ""), source_table_key=m["source_table_key"],
            source_table_name=m.get("source_table_name", ""), source_table_ordinal=m["source_table_ordinal"],
            match_type=str(m.get("match_type") or "manual")[:32], confirmed_by=user_id, confirmed_at=now,
        ))
    await db.flush()


def _rule_mappings(items: list[dict[str, Any]], reader_rows: list[dict[str, Any]]) -> tuple[list[dict], list[str]]:
    """工作台行对应 → 规则映射（selector 用读取层现读行的分组值，两边分组算法相同但行集可能差折叠行）。

    先按（行名, 分组, 组内序号）找读取层的行，找不到按（行名, 第几次出现）找；读取层没有的行（并进合计的
    「小计」「减：坏账准备」等）不进规则。返回（规则映射, 未决定的来源行名）。
    """
    by_group = {(r["label"], r["group"], int(r["group_occurrence"])): r for r in reader_rows}
    by_occ = {(r["label"], int(r["occurrence"])): r for r in reader_rows}
    out: list[dict[str, Any]] = []
    undecided: list[str] = []
    for item in items:
        row = by_group.get((item["source_label"], item.get("source_group", ""), int(item.get("source_group_occurrence") or 0))) \
            or by_occ.get((item["source_label"], int(item.get("source_occurrence") or 0)))
        if row is None:
            if item.get("mapping_action") == "float":
                undecided.append(f"{item['source_label']}（不在可汇总的明细中）")
            continue
        action = item.get("mapping_action")
        if not action:
            undecided.append(item["source_label"])
            continue
        mapping = {"source_label": row["label"], "source_group": row["group"],
                   "source_group_occurrence": int(row["group_occurrence"]), "mapping_action": action}
        if action == "ignore":
            mapping["ignore_reason"] = str(item.get("ignore_reason") or "工作台标记忽略")
        elif action != "float" or item.get("target_row_id"):
            mapping["target_row_id"] = str(item.get("target_row_id") or "")
        out.append(mapping)
    return out, undecided


def _mapping_signature(mappings: list[dict[str, Any]]) -> list[tuple]:
    return sorted((m["source_label"], m["source_group"], m["source_group_occurrence"], m["mapping_action"],
                   m.get("target_row_id", ""), m.get("ignore_reason", "")) for m in mappings)


async def _confirm_section(db: AsyncSession, *, project_id: UUID, year: int, target: dict[str, Any],
                           mapped_entities: dict[str, dict[str, Any]], row_items: list[dict[str, Any]],
                           user_id: UUID | None, tree: Any,
                           agg_options: dict[str, Any] | None = None) -> tuple[int, list[dict[str, Any]]]:
    """一张合并表：按结构组确认规则。返回（绑定企业数, 问题列表）。"""
    from app.services.consol_note_detail_source_service import extract_source_rows, scan_all_entities
    from app.services.consol_note_mapping_rule_service import MappingRuleError, confirm_mapping

    sid = target["consol_section_id"]
    if not target.get("template_version_id"):
        # 没做行处理的未绑模板表由 confirm_workbench 跳过；走到这里说明用户对它做过行处理，悄悄丢掉会丢用户意图
        decided = sum(1 for r in row_items if r.get("mapping_action"))
        return 0, [{"consol_section_id": sid,
                    "reason": f"该合并表未绑定明细模板，已做的 {decided} 行处理无法保存；"
                              "请先绑定模板（右栏表节点「按来源生成行」）或撤销这些行处理"}]
    scanned = {e["node_key"]: e for e in await scan_all_entities(
        db, consol_project_id=project_id, section_id=sid, year=year, tree=tree)}
    problems: list[dict[str, Any]] = []
    groups: dict[str, dict[str, Any]] = {}
    for node_key in mapped_entities:
        current = scanned.get(node_key)
        if current is None or not current.get("rows"):
            reason = ((current or {}).get("source_status") or {}).get("reason") or "读不到来源行"
            problems.append({"consol_section_id": sid, "entity_node_key": node_key, "reason": reason})
            continue
        reader_rows = extract_source_rows(current["rows"])
        mappings, undecided = _rule_mappings(
            [r for r in row_items if r["entity_node_key"] == node_key], reader_rows)
        if undecided:
            problems.append({"consol_section_id": sid, "entity_node_key": node_key,
                             "reason": f"还有 {len(undecided)} 行未处理：{'、'.join(undecided[:5])}"})
            continue
        group = groups.setdefault(current["hash"], {"mappings": mappings, "entities": [], "rows": {},
                                                    "legacy": set(), "agg_options": agg_options})
        if _mapping_signature(group["mappings"]) != _mapping_signature(mappings):
            problems.append({"consol_section_id": sid, "entity_node_key": node_key,
                             "reason": "与同结构的其他企业行对应不一致（同一种表结构只能有一套行对应）"})
            continue
        group["entities"].append({"node_key": node_key, "project_id": str(current["project_id"]),
                                  "hash": current["hash"], "company_name": current.get("company_name") or "",
                                  "source_table": (current.get("source_status") or {}).get("table_name") or ""})
        group["rows"][node_key] = reader_rows
        if current.get("legacy_hash"):
            group["legacy"].add(current["legacy_hash"])
    if problems:
        return 0, problems
    bound = 0
    for hash_value, group in groups.items():
        try:
            result = await confirm_mapping(
                db, project_id=project_id, section_id=sid, year=year,
                template_version_id=UUID(target["template_version_id"]), source_structure_hash=hash_value,
                mappings=group["mappings"], entity_node_keys=group["entities"], confirmed_by=user_id,
                current_entity_hashes={e["node_key"]: e["hash"] for e in group["entities"]},
                source_rows_by_entity=group["rows"], legacy_hashes=sorted(group["legacy"]),
                agg_options=group.get("agg_options"),
            )
        except MappingRuleError as exc:
            problems.append({"consol_section_id": sid, "code": exc.code, "reason": exc.message, "detail": exc.detail})
            continue
        bound += int(result.get("bound_count") or len(group["entities"]))
    return bound, problems


async def confirm_workbench(
    db: AsyncSession, *, project_id: UUID, year: int, consol_parent: str, node_key: str | None,
    table_mappings: list[dict[str, Any]], row_mappings: list[dict[str, Any]], user_id: UUID | None,
    agg_options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """确认：表对应整体替换 → 逐合并表确认行对应。任一合并表有问题 ⇒ 抛错（路由回滚，不留半确认）。

    ``agg_options``（design §2，表粒度 ``{consol_section_id: {...}}``）随确认落到该表新建 / 升版
    规则的 ``agg_options`` JSONB 列（D8）；没给的表沿用规则上已存的设置。
    """
    from collections import defaultdict

    from app.services.consol_note_confirmed_agg import (
        AggOptionError, bound_rule_options, collect_options, conflict_error, scoped_leaves, validate_merge,
    )
    from app.services.consol_note_table_presets import _entity_tables, _ref, normalize_merge
    from app.services.consol_note_workbench_source import load_workbench_source
    from app.services.consol_tree_service import build_tree

    tree = await build_tree(db, project_id)
    source = await load_workbench_source(db, project_id=project_id, year=year, consol_parent=consol_parent,
                                         node_key=node_key, tree=tree)
    if not source["targets"]:
        raise WorkbenchError(404, "SUBJECT_NOT_FOUND", f"附注科目「{consol_parent}」没有可对应的合并表")
    valid = _validate_table_mappings(source, table_mappings)
    target_by_sid = {t["consol_section_id"]: t for t in source["targets"]}
    mapped_sections = {m["consol_section_id"] for m in valid}
    supplied = agg_options or {}
    if source.get("scope_valid") is False:
        raise WorkbenchError(404, "NODE_NOT_FOUND", "当前节点已不在企业树中，请重新选择")
    unknown = sorted(supplied.keys() - target_by_sid.keys())
    if unknown:
        raise WorkbenchError(422, "INVALID_AGG_SECTION", f"汇总设置不属于当前科目：{'、'.join(unknown[:10])}")
    bound_options = await bound_rule_options(db, project_id, list(mapped_sections))
    current_options, conflicts = collect_options(bound_options)
    effective = {**current_options, **supplied}
    for sid in sorted(mapped_sections | supplied.keys()):
        if sid not in effective and sid not in conflicts:
            continue
        try:
            if sid in conflicts and sid not in supplied:
                raise conflict_error(conflicts[sid])
            scoped_leaves(tree, effective[sid], node_key)
            validate_merge(effective[sid], target_by_sid[sid]["headers"])
        except AggOptionError as exc:
            raise WorkbenchError(exc.status, exc.code, f"表「{sid}」：{exc.message}") from exc
    existing = await _confirmed_table_rows(db, project_id, year, list(target_by_sid))
    live = {e["node_key"]: _entity_tables(e) for e in source["entities"] if e.get("status") == "found"}
    previous: dict[tuple[str, str], set[tuple[str, int, str]]] = defaultdict(set)
    for r in existing:
        previous[(r.entity_node_key, r.consol_section_id)].add(
            (r.source_table_key, r.source_table_ordinal, r.standalone_note_section or ""))
    pairs = {(m["entity_node_key"], m["consol_section_id"]) for m in valid}

    def stale(node: str, ref: tuple[str, int, str]) -> bool:
        hits = [t for t in live[node] if _ref(t) == ref[:2]]
        return len(hits) != 1 or bool(ref[2] and ref[2] != hits[0]["note_section"])

    unresolved = [{"entity_node_key": node, "consol_section_id": sid, "reason": "已有对应失效或存在多张来源"}
                  for (node, sid), refs in previous.items() if node in live and (node, sid) not in pairs
                  and (len(refs) != 1 or any(stale(node, ref) for ref in refs))]
    if unresolved:
        raise WorkbenchError(422, "UNRESOLVED_TABLE_MAPPING", "已有表对应存在冲突，请先重新选择来源表",
                             {"problems": unresolved})
    rows = normalize_merge([dict(r) for r in row_mappings])
    table_refs = {(m["entity_node_key"], m["consol_section_id"], m["source_table_key"], m["source_table_ordinal"])
                  for m in valid}
    wrong_tables = [r for r in rows if r.get("mapping_action") and (
        r.get("entity_node_key"), r.get("consol_section_id"), r.get("source_table_key"), r.get("source_table_ordinal"),
    ) not in table_refs]
    if wrong_tables:
        raise WorkbenchError(422, "CROSS_TABLE_ROW_MAPPING", "存在行对应不属于所选来源表，请重新对应",
                             {"problems": wrong_tables[:20]})
    await _replace_table_mappings(db, project_id=project_id, year=year, source=source, mappings=valid,
                                  user_id=user_id)
    problems: list[dict[str, Any]] = []
    bound = 0
    sections: list[str] = []
    skipped: list[dict[str, Any]] = []
    for target in source["targets"]:
        sid = target["consol_section_id"]
        mapped = {m["entity_node_key"]: m for m in valid if m["consol_section_id"] == sid}
        if not mapped:
            continue
        section_rows = [r for r in rows if r.get("consol_section_id") == sid]
        if not target.get("template_version_id") and not any(r.get("mapping_action") for r in section_rows):
            # 未绑定明细模板、也没有行处理（表对应多是自动预设）：只保存表对应，不拦其他已就绪的表
            skipped.append({"section_id": sid, "title": target.get("title") or sid,
                            "reason": "未绑定明细模板，本次只保存了表对应、未确认行对应；绑定模板后再确认"})
            continue
        sections.append(sid)
        count, issues = await _confirm_section(
            db, project_id=project_id, year=year, target=target, mapped_entities=mapped,
            row_items=section_rows, user_id=user_id, tree=tree,
            agg_options=effective.get(sid))
        bound += count
        problems.extend(issues)
    if problems:
        raise WorkbenchError(400, "WORKBENCH_CONFIRM_FAILED",
                             f"有 {len(problems)} 处对应未通过校验，未保存任何确认", {"problems": problems})
    # 在子树确认时，未升版的其他结构组也必须采用同一张表的设置。
    for rule, _ in bound_options:
        if rule.is_active and rule.section_id in supplied:
            rule.agg_options = effective[rule.section_id]
    draft = await _draft(db, project_id, year, node_key or "", consol_parent)
    if draft is not None:
        await db.delete(draft)
    await db.flush()
    return {"table_mapping_count": len(valid), "sections": sections, "bound_count": bound, "skipped": skipped}

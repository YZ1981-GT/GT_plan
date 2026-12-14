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
    from app.services.consol_note_mapping_rule_service import get_active_rules

    out: dict[str, list[dict[str, Any]]] = {}
    for rule in await get_active_rules(db, project_id=project_id):
        if rule["section_id"] in section_ids:
            out.setdefault(rule["section_id"], []).extend(
                {**m, "source_structure_hash": rule["source_structure_hash"]} for m in rule["mappings"])
    return out


async def _agg_kinds(source: dict[str, Any]) -> None:
    """给每个 target 标 ``agg_kind``（固定 / 浮动 / 混合，R1.2 / design §3）。

    模板行 = 已绑定模板版本；来源行 = 全部可用企业按章节分组的行名并集（合并章节映射的
    ``standalone_note_section`` 就是单体附注章节号，与来源 sections 的 ``note_section`` 同键）。
    判定失败 / 来源缺失时缺省 ``fixed``（= 现状语义），不抛错（工作台只读路径不因档位判定失败而 500）。
    """
    from app.services.consol_note_agg_rules import classify_table_kind

    union_by_section: dict[str, set[str]] = {}
    for entity in source.get("entities") or []:
        if entity.get("status") != "found":
            continue
        for section in entity.get("sections") or []:
            for table in section.get("tables") or []:
                bucket = union_by_section.setdefault(str(section.get("note_section") or ""), set())
                bucket.update(str(r.get("label") or "") for r in table.get("rows") or [])
    for target in source.get("targets") or []:
        try:
            rows = union_by_section.get(str(target.get("standalone_note_section") or ""), set())
            kind = classify_table_kind(target.get("template_rows") or [], sorted(rows) if rows else [])["kind"]
        except Exception:  # noqa: BLE001 — 判定失败缺省固定，不打挂整个工作台载荷
            kind = "fixed"
        target["agg_kind"] = kind


async def load_workbench(
    db: AsyncSession, *, project_id: UUID, year: int, consol_parent: str, node_key: str | None = None,
    template_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """工作台载荷。``template_payload`` 为引用的规则模板（作为最高一级预设套用，不落库）。"""
    from app.services.consol_note_table_presets import row_presets, table_presets
    from app.services.consol_note_workbench_source import load_workbench_source

    source = await load_workbench_source(db, project_id=project_id, year=year, consol_parent=consol_parent,
                                         node_key=node_key)
    await _agg_kinds(source)
    section_ids = [t["consol_section_id"] for t in source["targets"]]
    confirmed = [{"entity_node_key": r.entity_node_key, "consol_section_id": r.consol_section_id,
                  "source_table_key": r.source_table_key, "source_table_ordinal": r.source_table_ordinal}
                 for r in await _confirmed_table_rows(db, project_id, year, section_ids)]
    tpl = template_payload or {}
    tables = table_presets(source, confirmed=confirmed, template_tables=tpl.get("table_mappings") or [])
    rows = row_presets(source, tables, history_by_section=await _history_by_section(db, project_id, section_ids),
                       template_rows_mappings=tpl.get("row_mappings") or [])
    draft = await _draft(db, project_id, year, node_key or "", consol_parent)
    return {
        **source,
        "table_mappings": tables,
        "row_mappings": rows,
        "draft": {"payload": draft.payload, "version": draft.version,
                  "updated_at": draft.updated_at.isoformat() if draft.updated_at else None} if draft else None,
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
            continue
        action = item.get("mapping_action")
        if not action:
            undecided.append(item["source_label"])
            continue
        mapping = {"source_label": row["label"], "source_group": row["group"],
                   "source_group_occurrence": int(row["group_occurrence"]), "mapping_action": action}
        if action == "ignore":
            mapping["ignore_reason"] = str(item.get("ignore_reason") or "工作台标记忽略")
        else:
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
        return 0, [{"consol_section_id": sid, "reason": "该合并表未绑定明细模板，请先绑定模板再确认行对应"}]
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
                                  "hash": current["hash"]})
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
    from app.services.consol_note_table_presets import normalize_merge
    from app.services.consol_note_workbench_source import load_workbench_source
    from app.services.consol_tree_service import build_tree

    tree = await build_tree(db, project_id)
    source = await load_workbench_source(db, project_id=project_id, year=year, consol_parent=consol_parent,
                                         node_key=node_key, tree=tree)
    if not source["targets"]:
        raise WorkbenchError(404, "SUBJECT_NOT_FOUND", f"附注科目「{consol_parent}」没有可对应的合并表")
    valid = _validate_table_mappings(source, table_mappings)
    await _replace_table_mappings(db, project_id=project_id, year=year, source=source, mappings=valid,
                                  user_id=user_id)
    rows = normalize_merge([dict(r) for r in row_mappings])
    problems: list[dict[str, Any]] = []
    bound = 0
    sections: list[str] = []
    for target in source["targets"]:
        sid = target["consol_section_id"]
        mapped = {m["entity_node_key"]: m for m in valid if m["consol_section_id"] == sid}
        if not mapped:
            continue
        sections.append(sid)
        count, issues = await _confirm_section(
            db, project_id=project_id, year=year, target=target, mapped_entities=mapped,
            row_items=[r for r in rows if r.get("consol_section_id") == sid], user_id=user_id, tree=tree,
            agg_options=(agg_options or {}).get(sid) or None)
        bound += count
        problems.extend(issues)
    if problems:
        raise WorkbenchError(400, "WORKBENCH_CONFIRM_FAILED",
                             f"有 {len(problems)} 处对应未通过校验，未保存任何确认", {"problems": problems})
    draft = await _draft(db, project_id, year, node_key or "", consol_parent)
    if draft is not None:
        await db.delete(draft)
    await db.flush()
    return {"table_mapping_count": len(valid), "sections": sections, "bound_count": bound}

"""合并附注明细映射工作台 —— 科目级来源与目标读取（spec consol-note-mapping-workbench 任务 2）。

一个科目（合并章节映射里的 ``consol_parent``，如「应收账款」）下：
- 右栏目标：该科目全部合并表（章节映射条目）+ 各表绑定的明细模板行（带表内分组）；
- 左栏来源：节点范围内每家数据叶子企业，在这些合并表对应的单体章节里能看到的**全部**表
  （与单体附注页面同一读法 ``_tables_of``），每张表的行带分组与本期金额。

只读，不写库。读不到来源的企业带中文原因，不静默缺席（R1.5）。
"""
from __future__ import annotations

import re
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.report_models import DisclosureNote

__all__ = ["normalize_table_key", "load_workbench_source", "subject_entries", "table_rows"]

# 表名前的编号：「（1）」「(2)」「1.」「1、」「一、」「（一）」「1)」
_NUMBERING_RE = re.compile(r"^\s*(?:[（(]\s*[0-9一二三四五六七八九十]+\s*[）)]|[0-9一二三四五六七八九十]+\s*[、.．)）])\s*")
# 带编号的表名是一级标题；没有编号的附表在树里挂到前一个编号标题下
_NUMBERED_TITLE = _NUMBERING_RE


def _number_of(title: str) -> str:
    import unicodedata

    m = _NUMBERED_TITLE.match(title)
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", m.group(0))) if m else ""


def normalize_table_key(name: Any) -> str:
    """表名比较键：去编号前缀、全半角与空白差异（与表头库 ``norm`` 同口径）。空名返回空串。"""
    from app.services.note_table_header_library import norm

    text = str(name or "").strip()
    previous = None
    while previous != text:  # 「（1）1、」这类叠加编号逐层去掉
        previous = text
        text = _NUMBERING_RE.sub("", text, count=1)
    return norm(text)


def subject_entries(template_type: str, consol_parent: str) -> list[dict[str, Any]]:
    """科目下的合并表（章节映射条目），按合并附注里的顺序。"""
    from app.services.consol_note_section_mapping import all_mapped_sections

    rows = [e for e in all_mapped_sections(template_type) if str(e.get("consol_parent") or "") == consol_parent]
    return sorted(rows, key=lambda e: (int(e.get("consol_seq") or 0), str(e.get("consol_section_id") or "")))


def _first_amount(row: Any) -> float | int | None:
    from app.services.note_table_header_match import row_values, to_number

    for value in row_values(row):
        number = to_number(value)
        if number is not None:
            return number
    return None


def table_rows(table: dict[str, Any]) -> list[dict[str, Any]]:
    """单体表的行（跳过占位 / 表头行，与读取层 ``_rows_from`` 同口径），带分组、同名序号与本期金额。

    行对应的选择器是（行名, 分组, 组内序号），与读取层产出的来源行用同一个 ``row_groups`` 算，
    这样工作台里确认的行对应在拉数时能取到同一行。
    """
    from app.services.consol_note_row_groups import group_label, row_groups
    from app.services.consol_note_standalone_reader import _row_label, _source_row_type

    picked: list[tuple[str, str, Any]] = []
    for raw in table.get("rows") or []:
        label = _row_label(raw)
        if not label:
            continue
        row_type = _source_row_type(raw, label)
        if row_type is None:
            continue
        picked.append((label, row_type, raw))
    groups = row_groups([p[0] for p in picked], [p[1] for p in picked])
    seen: dict[str, int] = {}
    out: list[dict[str, Any]] = []
    for (label, row_type, raw), (group, group_occurrence) in zip(picked, groups):
        out.append({
            "label": label,
            "row_type": row_type,
            "group": group,
            "group_label": group_label(group),
            "group_occurrence": group_occurrence,
            "occurrence": seen.get(label, 0),
            "amount": _first_amount(raw),
            **({"pushed_row_id": str(raw["_pushed_row_id"])}
               if isinstance(raw, dict) and raw.get("_pushed_row_id") else {}),
        })
        seen[label] = seen.get(label, 0) + 1
    return out


def table_identity_keys(tables: list[Any], *, section_title: str | None = None) -> list[tuple[str | None, int]]:
    """章节里每张表的（表名比较键, 同名第几张）；非表格项为 (None, 0)。

    工作台展示与读取层强制选表（``forced_table_index``）共用，确认的表对应在拉数时认到同一张表。
    没有表名的表按章节标题取名，标题也空 ⇒ 用 ``#序号``。
    """
    seen: dict[str, int] = {}
    out: list[tuple[str | None, int]] = []
    for index, table in enumerate(tables):
        if not isinstance(table, dict):
            out.append((None, 0))
            continue
        name = str(table.get("name") or "").strip() or str(section_title or "")
        key = normalize_table_key(name) or f"#{index}"
        out.append((key, seen.get(key, 0)))
        seen[key] = seen.get(key, 0) + 1
    return out


def _source_tables(note: Any) -> list[dict[str, Any]]:
    """一节单体附注里用户看到的全部表；同名表按出现次序编 ordinal。

    多表章节在表前插「标题行」条目（``_kind="heading"``，R1.2 的各级标题层级）：
    单体附注的表名就是编号标题（「（1）按账龄披露应收账款」），Word 导出对多表章节
    也在表前渲染表名 H4（``note_word_exporter``）。表条目带 ``_index``（原表序）供
    消费方定位；表名归一键为空（非表格项）的表不进标题也不进表清单。
    """
    from app.services.consol_note_standalone_reader import _tables_of
    from app.services.note_table_header_library import column_paths

    tables = _tables_of(note.table_data, section_number=note.note_section,
                        source_provenance=getattr(note, "last_sync_source", None))
    section_title = str(getattr(note, "section_title", "") or "")
    keys = table_identity_keys(tables, section_title=section_title)
    out: list[dict[str, Any]] = []
    multi = sum(1 for key, _ in keys if key is not None) > 1
    numbered_parent: str | None = None
    for index, (table, (key, ordinal)) in enumerate(zip(tables, keys)):
        if key is None:
            continue
        name = str(table.get("name") or "").strip() or section_title
        # heading_path 是表身份（预设按路径消歧、导出摘要），保持单层；树形层级另用 display_path
        heading_path = [name] if multi and name != section_title else []
        display_path = list(heading_path)
        if heading_path:
            number = _NUMBERED_TITLE.match(name)
            if number and numbered_parent and _number_of(numbered_parent) == _number_of(name):
                # 同号续表（「（2）…（续：期初数）」）挂在本号标题下，后续附表仍挂本号
                display_path = [numbered_parent, name]
                out.append({"_kind": "heading", "title": name, "level": 2})
            elif number:
                numbered_parent = name
                out.append({"_kind": "heading", "title": name, "level": 1})
            elif numbered_parent:
                # 无「（n）」编号的附表（「收回或转回的坏账准备」「组合计提项目：…」）挂在前一个编号标题下
                display_path = [numbered_parent, name]
                out.append({"_kind": "heading", "title": name, "level": 2})
            else:
                out.append({"_kind": "heading", "title": name, "level": 1})
        out.append({
            "_kind": "table",
            "heading_path": heading_path,
            "display_path": display_path,
            "table_key": key,
            "ordinal": ordinal,
            "name": name,
            "index": index,
            "_index": index,
            "headers": [str(h) for h in (table.get("headers") or [])],
            "column_paths": column_paths(table),
            "rows": table_rows(table),
        })
    return out


async def _targets(db: AsyncSession, project_id: UUID, template_type: str,
                   entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """右栏：每张合并表 + 绑定的模板行（带表内分组，供行对应与连线定位）。"""
    from app.models.consol_note_mapping_models import ConsolNoteDetailTemplateVersion, ConsolNoteTemplateBinding
    from app.services.consol_note_formula_service import find_table
    from app.services.consol_note_row_groups import group_label, row_groups
    from app.services.note_table_header_library import column_paths

    section_ids = [str(e["consol_section_id"]) for e in entries]
    bindings = {b.section_id: b for b in (await db.execute(sa.select(ConsolNoteTemplateBinding).where(
        ConsolNoteTemplateBinding.project_id == project_id,
        ConsolNoteTemplateBinding.section_id.in_(section_ids),
    ))).scalars().all()} if section_ids else {}
    version_ids = [b.template_version_id for b in bindings.values()]
    versions = {v.id: v for v in (await db.execute(sa.select(ConsolNoteDetailTemplateVersion).where(
        ConsolNoteDetailTemplateVersion.id.in_(version_ids),
    ))).scalars().all()} if version_ids else {}

    out: list[dict[str, Any]] = []
    for entry in entries:
        section_id = str(entry["consol_section_id"])
        binding = bindings.get(section_id)
        version = versions.get(binding.template_version_id) if binding is not None else None
        rows = [r for r in (version.rows if version is not None and isinstance(version.rows, list) else [])
                if isinstance(r, dict)]
        groups = row_groups([r.get("canonical_name", "") for r in rows], [r.get("row_type") for r in rows])
        consol_table = find_table(template_type, section_id) or {}
        parent = str(consol_table.get("parent_section") or entry.get("consol_parent") or "")
        title = str(consol_table.get("title") or "").strip()
        out.append({
            "consol_section_id": section_id,
            "title": str(entry.get("consol_title") or ""),
            "seq": int(entry.get("consol_seq") or 0),
            "match_type": str(entry.get("match_type") or ""),
            "standalone_note_section": str(entry.get("standalone_note_section") or ""),
            "standalone_section_title": str(entry.get("standalone_section_title") or ""),
            "standalone_table_name": str(entry.get("standalone_table_name") or ""),
            "standalone_table_name_by_std": dict(entry.get("standalone_table_name_by_std") or {}),
            "standalone_source_by_std": dict(entry.get("standalone_source_by_std") or {}),
            "consol_parent": parent,
            "consol_parent_key": section_id.rsplit("-", 1)[0],
            "heading_path": [title] if title and title != parent else [],
            "headers": [str(h) for h in (consol_table.get("headers") or [])],
            "column_paths": column_paths(consol_table),
            "template_version_id": str(binding.template_version_id) if binding is not None else None,
            "template_rows": [{
                "target_row_id": str(r.get("target_row_id") or ""),
                "canonical_name": str(r.get("canonical_name") or ""),
                "row_type": str(r.get("row_type") or "data"),
                "aliases": [str(a) for a in (r.get("aliases") or [])],
                "group": group,
                "group_label": group_label(group),
                "group_occurrence": occ,
            } for r, (group, occ) in zip(rows, groups)],
        })
    return out


def _wanted_sections(entries: list[dict[str, Any]], std: str, template_type: str) -> list[tuple[str, str]]:
    """该企业口径下要读的单体章节（章节号, 章节标题），去重保序；跨口径按 ``standalone_source_by_std``。"""
    out: list[tuple[str, str]] = []
    for entry in entries:
        if std != template_type:
            cross = (entry.get("standalone_source_by_std") or {}).get(std) or {}
            section, title = str(cross.get("note_section") or ""), str(cross.get("section_title") or "")
        else:
            section = str(entry.get("standalone_note_section") or "")
            title = str(entry.get("standalone_section_title") or "")
        if section and (section, title) not in out:
            out.append((section, title))
    return out


def _entity_sections(notes: list[Any], wanted: list[tuple[str, str]]) -> tuple[list[dict[str, Any]], str, str]:
    """一家企业的来源章节 + 汇总状态（found / missing / not_applicable / stale / unreadable）与原因。"""
    from app.services.consol_note_detail_source_service import prefer_standalone_note

    sections: list[dict[str, Any]] = []
    problems: list[tuple[str, str]] = []
    for section, title in wanted:
        held = None
        for note in notes:
            if note.note_section == section or (title and note.section_title == title):
                held = prefer_standalone_note(held, note, section)
        if held is None:
            problems.append(("missing", f"单体附注未生成章节 {section}"))
            continue
        if held.is_empty:
            problems.append(("not_applicable", f"单体附注 {section} 标为本期无此情形"))
            continue
        if bool(getattr(held, "is_stale", False)):
            problems.append(("stale", f"单体附注 {section} 待刷新，请先在该单体项目执行附注刷新"))
            continue
        try:
            tables = _source_tables(held)
        except ValueError as exc:  # 读取层 fail-closed（底稿披露表投影失败）
            problems.append(("unreadable", f"单体附注 {section} 读不出表：{exc}"))
            continue
        # 表前标题行条目（_kind=heading）不进「表清单」：确认 / 校验 / 预设 / 导出只认表条目；
        # 前端树形按 items 还原「标题行 → 表」层级（R1.2）
        table_items = [t for t in tables if t.get("_kind") != "heading"]
        actual = next((s for s in sections if s["note_section"] == held.note_section), None)
        if actual is not None:
            if section not in actual["requested_sections"]:
                actual["requested_sections"].append(section)
            continue
        sections.append({"note_section": held.note_section, "section_title": held.section_title or "",
                         "requested_sections": [section], "tables": table_items, "items": tables})
    if sections:
        return sections, "found", "；".join(reason for _, reason in problems)
    status, reason = problems[0] if problems else ("missing", "章节映射未覆盖本科目")
    return sections, status, reason


async def load_workbench_source(
    db: AsyncSession,
    *,
    project_id: UUID,
    year: int,
    consol_parent: str,
    node_key: str | None = None,
    tree: Any = None,
) -> dict[str, Any]:
    """科目级工作台数据：``{consol_parent, template_type, node_key, targets, entities}``。

    ``node_key`` 给出时只取该节点子树的数据叶子（中间层合并节点的工作台）；否则整棵树。
    """
    from app.services.consol_calc_basis import data_leaves
    from app.services.consol_note_detail_source_service import (
        _STANDALONE_NOTE_ORDER,
        resolve_section_template_type,
    )
    from app.services.consol_tree_service import build_tree, find_node_by_key
    from app.services.note_template_type_resolver import resolve_active_note_template_types

    template_type = await resolve_section_template_type(db, project_id)
    entries = subject_entries(template_type, consol_parent)
    result: dict[str, Any] = {"consol_parent": consol_parent, "template_type": template_type,
                              "node_key": node_key, "targets": [], "entities": []}
    if not entries:
        return result
    result["targets"] = await _targets(db, project_id, template_type, entries)

    if tree is None:
        tree = await build_tree(db, project_id)
    root = find_node_by_key(tree, node_key) if (tree is not None and node_key) else tree
    if root is None:
        if node_key:
            result["scope_valid"] = False
        return result
    leaves = [leaf for leaf in data_leaves(root) if leaf.project_id is not None]
    ids = list(dict.fromkeys(leaf.project_id for leaf in leaves))
    variants = {pid: ("listed" if "listed" in str(v or "").lower() else "soe")
                for pid, v in (await resolve_active_note_template_types(db, ids)).items()} if ids else {}
    wanted_by_pid = {pid: _wanted_sections(entries, variants.get(pid, template_type), template_type) for pid in ids}
    numbers = {s for wanted in wanted_by_pid.values() for s, _ in wanted}
    titles = {t for wanted in wanted_by_pid.values() for _, t in wanted if t}
    notes_by_pid: dict[UUID, list[Any]] = {}
    if ids and numbers:
        rows = (await db.execute(sa.select(DisclosureNote).where(
            DisclosureNote.project_id.in_(ids),
            DisclosureNote.year == year,
            DisclosureNote.is_deleted == sa.false(),
            sa.or_(DisclosureNote.note_section.in_(numbers),
                   *([DisclosureNote.section_title.in_(titles)] if titles else [])),
        ).order_by(*_STANDALONE_NOTE_ORDER))).scalars().all()
        for note in rows:
            notes_by_pid.setdefault(note.project_id, []).append(note)

    for leaf in leaves:
        sections, status, reason = _entity_sections(notes_by_pid.get(leaf.project_id, []),
                                                    wanted_by_pid.get(leaf.project_id, []))
        result["entities"].append({
            "node_key": leaf.node_key,
            "project_id": str(leaf.project_id),
            "company_name": getattr(leaf, "company_name", "") or "",
            "template_variant": variants.get(leaf.project_id, template_type),
            "status": status,
            "reason": reason or None,
            "sections": sections,
        })
    return result

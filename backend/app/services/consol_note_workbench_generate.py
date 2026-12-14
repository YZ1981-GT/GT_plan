"""合并附注明细映射工作台 —— 按来源生成合并表的目标行（spec consol-note-mapping-workbench 任务 13 / R1.6）。

右栏合并表未绑定明细模板时，原来卡死「请先绑定模板再确认行对应」。本服务复用「⚡ 自动映射」的落库链路
（`suggest_detail_rows` 建议行 → `create_template / add_version` → `bind_template_version`），按结构组生成：

- **档①**（合并模板有该表骨架）：建议行 = 骨架 + 来源并集 / 别名 / 账龄档并入（``suggest_detail_rows`` 骨架分支）；
- **档②**（合并模板没有该表）：建议行 = 按来源出现顺序、合计行放最后（同函数无骨架分支）。

同构判定（用户 2026-12-14 拍板）：来源结构组（``group_entities_by_structure`` 的 v2 hash）仅一个 ⇒ 同构；
多组（三年段 / 五年段并存）⇒ 用户选目标结构，默认家数最多的组（并列取企业树先序第一组）。
列结构以合并模板现有列为准（模板没有该表时以来源列为准），不参与同构判定。

生成前非阻断预览（``preview_generate``）：返回结构组清单与默认组建议行，用户点「采用」才落库（``apply_generate``）。
模板命名仿「（自动映射）」：``{section_id}（自动映射）``，created_by = 操作人。前 N 名表（topn）跳过。
Service 只 flush 不 commit（路由统一提交）。
"""
from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.consol_note_workbench_service import WorkbenchError

logger = logging.getLogger(__name__)

__all__ = ["apply_generate", "preview_generate"]

AUTO_MAP_NAME_SUFFIX = "（自动映射）"


def _template_rows_for_create(suggested: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """``suggest_detail_rows`` 输出 → 模板行（与 ``consol_note_auto_mapping._bound_version`` 同口径）。"""
    return [{"canonical_name": r["canonical_name"], "aliases": r.get("aliases") or [],
             "row_type": r.get("row_type") or "data", "category": r.get("category") or "required"}
            for r in suggested if str(r.get("canonical_name") or "").strip()]


def _default_group(groups: list[dict[str, Any]]) -> dict[str, Any]:
    """默认结构组 = 家数最多；并列取第一组（``group_entities_by_structure`` 按企业树先序建组，max 取首个最大）。"""
    return max(groups, key=lambda g: len(g["entities"]))


async def _scan(db: AsyncSession, *, project_id: UUID, section_id: str, year: int, tree: Any,
                template_type: str) -> list[dict[str, Any]]:
    from app.services.consol_note_detail_source_service import scan_all_entities

    return [e for e in await scan_all_entities(
        db, consol_project_id=project_id, section_id=section_id, year=year,
        template_type=template_type, tree=tree) if e.get("rows")]


def _groups_report(groups: list[dict[str, Any]], default_hash: str) -> list[dict[str, Any]]:
    return [{
        "hash": g["hash"],
        "entity_count": len(g["entities"]),
        "is_default": g["hash"] == default_hash,
        "companies": [e.get("company_name") or e["node_key"] for e in g["entities"]],
        "rows": [{"label": r.get("label", ""), "row_type": r.get("row_type", "data")} for r in g["source_rows"]],
    } for g in groups]


async def _collect(db: AsyncSession, *, project_id: UUID, section_id: str, year: int, tree: Any) -> dict[str, Any]:
    """扫描 + 分组 + 判定模式；topn / 无来源等跳过情形在 ``status`` 里回报，不抛错。"""
    from app.services.consol_note_detail_source_service import (
        _entity_source_report,
        group_entities_by_structure,
        resolve_section_template_type,
    )
    from app.services.consol_note_formula_service import find_table
    from app.services.consol_note_topn import section_topn_limit

    template_type = await resolve_section_template_type(db, project_id)
    topn = section_topn_limit(template_type, section_id)
    if topn:
        return {"status": "skipped", "template_type": template_type,
                "reason": f"前 {topn} 名表按欠款单位跨企业合并重排，不需要行模板（「🔄 重新汇总」直接从单体附注取数）"}
    scanned = await _scan(db, project_id=project_id, section_id=section_id, year=year, tree=tree,
                          template_type=template_type)
    if not scanned:
        return {"status": "skipped", "template_type": template_type,
                "reason": "没有读到任何子企业的单体附注来源行（未生成 / 本期无此情形 / 待刷新），无法按来源生成"}
    groups = group_entities_by_structure(scanned)
    consol_table = find_table(template_type, section_id) or {}
    default = _default_group(groups)
    return {"status": "ok", "template_type": template_type, "consol_table": consol_table,
            "mode": "skeleton" if (consol_table.get("rows") or consol_table.get("headers")) else "by_source",
            "groups": groups, "default_group": default, "scanned": scanned,
            "entity_sources": _entity_source_report(scanned)}


async def preview_generate(
    db: AsyncSession, *, project_id: UUID, section_id: str, year: int, tree: Any,
) -> dict[str, Any]:
    """生成前预览（非阻断）：结构组清单、默认组、默认组口径下将生成的行清单。不落库。"""
    from app.services.consol_note_detail_order import suggest_detail_rows
    from app.services.consol_note_detail_template_service import get_binding

    info = await _collect(db, project_id=project_id, section_id=section_id, year=year, tree=tree)
    if info["status"] != "ok":
        return {"status": "skipped", "reason": info["reason"]}
    binding = await get_binding(db, project_id, section_id)
    if binding is not None:
        return {"status": "already_bound", "template_version_id": binding["template_version_id"],
                "reason": "该合并表已绑定明细模板；如需换结构请先解绑或重新映射"}
    default = info["default_group"]
    suggested = suggest_detail_rows(info["consol_table"], [e["rows"] for e in _entities_of(info, default)])
    return {
        "status": "ok",
        "consol_section_id": section_id,
        "mode": info["mode"],
        "group_count": len(info["groups"]),
        "groups": _groups_report(info["groups"], default["hash"]),
        "default_group_hash": default["hash"],
        "suggested_rows": [{
            "canonical_name": r["canonical_name"], "aliases": r.get("aliases") or [],
            "row_type": r.get("row_type") or "data", "category": r.get("category") or "required",
            "frequency": r.get("frequency") or 0, "entity_total": r.get("entity_total") or 0,
        } for r in suggested],
        "entity_count": len(info["scanned"]),
        "entity_sources": info["entity_sources"],
    }


def _entities_of(info: dict[str, Any], group: dict[str, Any]) -> list[dict[str, Any]]:
    """结构组内企业在扫描结果里的行（``source_rows`` 是提取后的结构，生成模板要原始行）。"""
    by_node = {e["node_key"]: e for e in info["scanned"]}
    return [by_node[m["node_key"]] for m in group["entities"] if m["node_key"] in by_node]


async def _existing_template(db: AsyncSession, *, template_type: str, section_id: str, user_id: UUID | None):
    from app.models.consol_note_mapping_models import ConsolNoteDetailTemplate

    if user_id is None:
        return None
    return (await db.execute(sa.select(ConsolNoteDetailTemplate).where(
        ConsolNoteDetailTemplate.template_type == template_type,
        ConsolNoteDetailTemplate.section_id == section_id,
        ConsolNoteDetailTemplate.created_by == user_id,
        ConsolNoteDetailTemplate.is_deleted == sa.false(),
    ))).scalar_one_or_none()


async def apply_generate(
    db: AsyncSession, *, project_id: UUID, section_id: str, year: int, tree: Any, user_id: UUID | None,
    structure_hash: str | None = None,
) -> dict[str, Any]:
    """按选定结构组生成明细模板版本并绑定。``structure_hash`` 为空取默认组（家数最多）。"""
    from app.services.consol_note_detail_order import suggest_detail_rows
    from app.services.consol_note_detail_template_service import (
        TemplateServiceError,
        add_version,
        bind_template_version,
        create_template,
        get_binding,
    )

    info = await _collect(db, project_id=project_id, section_id=section_id, year=year, tree=tree)
    if info["status"] != "ok":
        raise WorkbenchError(422, "GENERATE_SKIPPED", info["reason"])
    if await get_binding(db, project_id, section_id) is not None:
        raise WorkbenchError(409, "ALREADY_BOUND", "该合并表已绑定明细模板，不能重复生成；如需换结构请先解绑")
    groups = info["groups"]
    group = next((g for g in groups if g["hash"] == structure_hash), None) if structure_hash else None
    if structure_hash and group is None:
        raise WorkbenchError(422, "UNKNOWN_STRUCTURE_HASH", "指定的结构组已不存在（来源可能已变化），请刷新后重新选择")
    group = group or info["default_group"]
    rows = _template_rows_for_create(
        suggest_detail_rows(info["consol_table"], [e["rows"] for e in _entities_of(info, group)]))
    if not rows:
        raise WorkbenchError(422, "GENERATE_EMPTY", "按该结构组没有生成出任何模板行，请检查来源附注")

    mine = await _existing_template(db, template_type=info["template_type"], section_id=section_id,
                                    user_id=user_id)
    try:
        if mine is None:
            created = await create_template(
                db, template_type=info["template_type"], section_id=section_id,
                name=f"{section_id}{AUTO_MAP_NAME_SUFFIX}", rows=rows,
                change_note="明细对应工作台按来源生成", created_by=user_id,
            )
            version_id, action = created["latest_version"]["id"], "created"
        else:
            version = await add_version(db, mine.id, rows=rows, change_note="明细对应工作台按来源生成追加",
                                        created_by=user_id)
            version_id, action = version["id"], "versioned"
        await bind_template_version(
            db, project_id=project_id, section_id=section_id,
            template_version_id=UUID(str(version_id)), bound_by=user_id, confirm=True,
        )
    except TemplateServiceError as exc:
        raise WorkbenchError(exc.status, exc.code, exc.message, exc.detail) from exc
    await db.flush()
    return {
        "status": "generated", "consol_section_id": section_id, "mode": info["mode"],
        "template_action": action, "template_version_id": str(version_id),
        "row_count": len(rows),
        "structure_hash": group["hash"], "entity_count": len(group["entities"]),
        "group_count": len(groups),
    }
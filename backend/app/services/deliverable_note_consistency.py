"""附注导出前一致性检查（deliverable-writeback-and-online-edit-integrity Phase D / US-4）。

方向裁定（2026-10-17 用户确认）：附注唯一权威源是底稿披露表的单项推送（底稿 → 附注），交付中心是只读下游。
因此交付中心**不回写附注**，改为导出前比对「附注模块当前内容」与「底稿披露表应推送内容」，列出不一致章节让用户
确认或先去同步。

判定不新造：直接复用 ``note_readiness_service.build_readiness`` 的两类信号——
- ``needs_sync``：有对应底稿披露表（note_workpaper_sync_registry）但 ``last_sync_at`` 为空 ⇒ 从未同步到附注；
- ``is_stale``：上游变更后被标记过期、附注未刷新。

看板查询异常时仅忽略看板结果，D1 始终独立核对。两者均在保存点内只读执行并回滚，
避免内部吞掉的语句失败污染调用方事务。
"""
from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)


def _d1_unknown(code: str | None, reason: str) -> dict[str, Any]:
    return {
        "note_section": code, "period": "期初及期末", "main_table": "应收票据主表",
        "category_table": "按计提方法分类表", "metric": "勾稽查询", "status": "unknown", "reason": reason,
    }


async def check_note_consistency(
    db: AsyncSession,
    project_id: UUID,
    year: int,
    *,
    selected_sections: list[str] | None = None,
    d1_export_snapshot: Any | None = None,
) -> dict[str, Any]:
    """返回附注与底稿的一致性结论。

    Returns::

        {
          "consistent": bool,
          "never_synced": [{"note_section", "section_title", "wp_codes", "wp_ids", "wp_sheet"}...],
          "stale": [{"note_section", "section_title"}...],
          "d1_findings": [应收票据表间差异或缺依据...],
        }

    ``selected_sections`` 非空时只看选中章节（与导出范围一致）。
    """
    readiness_data: dict[str, Any] = {}
    try:
        from app.services.note_readiness_service import build_readiness

        # 保存点必须回滚，即使看板内部吞掉 SQL 错误、未向这里抛错。
        savepoint = await db.begin_nested()
        try:
            data = await build_readiness(db, project_id, year)
        finally:
            await savepoint.rollback()
    except Exception as err:  # noqa: BLE001 — 看板故障不得阻断独立 D1 核对
        logger.warning("note consistency readiness check failed: %s", err)
    else:
        readiness_data = data

    sections = readiness_data.get("sections") or []
    picked = {str(s) for s in selected_sections or []}
    if picked:
        sections = [s for s in sections if s.get("note_section") in picked]

    never_synced = [
        {
            "note_section": s.get("note_section"),
            "section_title": s.get("section_title") or "",
            "wp_codes": s.get("wp_codes") or [],
            "wp_ids": s.get("wp_ids") or {},
            "wp_sheet": s.get("wp_sheet"),
        }
        for s in sections
        if s.get("needs_sync")
    ]
    stale = [
        {"note_section": s.get("note_section"), "section_title": s.get("section_title") or ""}
        for s in sections
        if s.get("is_stale")
    ]

    d1_codes = {"八、4", "五、4"}
    code = None
    d1_findings: list[dict[str, Any]] = []
    try:
        if d1_export_snapshot is not None:
            if d1_export_snapshot.d1_applicable:
                d1_findings = d1_export_snapshot.d1_findings
            code = d1_export_snapshot.project.template_type
            from app.services.d1_note_table_consistency import d1_note_section
            from app.services.note_section_catalog import normalize_template_type

            code = d1_note_section(normalize_template_type(code))
        else:
            from app.models.core import Project
            from app.models.report_models import DisclosureNote
            from app.services.d1_note_export_confirmation import load_d1_cross_sources
            from app.services.d1_note_table_consistency import (
                check_d1_note_table_consistency,
                d1_note_section,
                with_cross_source_checks,
            )
            from app.services.note_section_catalog import normalize_report_scope, normalize_template_type

            # 独立保存点：看板与 D1 读取均不能污染交付事务。
            savepoint = await db.begin_nested()
            try:
                project = (await db.execute(
                    sa.select(Project.template_type, Project.report_scope).where(
                        Project.id == project_id, Project.is_deleted == sa.false(),
                    )
                )).one_or_none()
                if project and normalize_report_scope(project[1]) == "standalone":
                    template = normalize_template_type(project[0])
                    code = d1_note_section(template)
                    if not picked or code in picked:
                        note = (await db.execute(
                            sa.select(DisclosureNote.table_data, DisclosureNote.is_empty, DisclosureNote.status)
                            .where(
                                DisclosureNote.project_id == project_id,
                                DisclosureNote.year == year,
                                DisclosureNote.note_section == code,
                                DisclosureNote.is_deleted == sa.false(),
                            )
                        )).one_or_none()
                        if note is None:
                            d1_findings = [_d1_unknown(code, "缺少应收票据附注章节，无法核对。")]
                        elif not note[1] and getattr(note[2], "value", note[2]) != "not_applicable":
                            # 与导出确认快照同一套：表间勾稽 + 同期对照（试算表 / D1-1 / 资产负债表）
                            d1_findings = with_cross_source_checks(
                                check_d1_note_table_consistency(note[0], template, code), note[0], template, code,
                                await load_d1_cross_sources(db, project_id, year),
                            )
            finally:
                await savepoint.rollback()
    except Exception as err:  # noqa: BLE001 — 读取失败不等于一致
        logger.warning("D1 note consistency check failed: %s", err)
        candidates = picked & d1_codes
        if not picked or candidates:
            section = code if code is not None else next(iter(candidates)) if len(candidates) == 1 else None
            d1_findings = [_d1_unknown(section, "核对数据读取失败，无法确认表间一致性。")]

    return {
        "consistent": not never_synced and not stale and not d1_findings,
        "never_synced": never_synced,
        "stale": stale,
        "d1_findings": d1_findings,
    }


__all__ = ["check_note_consistency"]

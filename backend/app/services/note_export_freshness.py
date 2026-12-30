"""Word 附注导出时提示数据是否最新（spec trim-refresh-sampling-defect-closure R6）。

导出读的是库里附注的当前值。以下情况导出件可能不是最新、或少了章节，追加到导出提醒（只提示不阻断）：

1. 本项目本年度的统一刷新 / 附注离屏刷新任务还在排队或运行（刷新完附注才更新）；
2. 有章节被标为已过期（上游数据变了、附注还没重算）；
3. 被程序裁剪联动标为不适用（``is_empty`` + 联动面包屑）、但现在有数据的章节：导出会跳过它。

交付中心入口的导出确认闸门已逐条列出过期章节，那里调用时传 ``include_stale=False``，不重复提示。
任何查询失败只返回已得到的提醒，不影响导出。
"""
from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

#: 会改附注内容的耐久任务
REFRESH_OPERATIONS = {"formula_hub_refresh": "统一刷新", "headless_note_refresh": "附注离屏刷新"}
ACTIVE_STATUSES = {"queued": "排队中", "running": "运行中", "retry_wait": "等待重试"}
MAX_LISTED = 5


def _listed(items: list[str]) -> str:
    shown = "、".join(items[:MAX_LISTED])
    return f"{shown} 等 {len(items)} 个" if len(items) > MAX_LISTED else shown


def _label(section: str, title: Any) -> str:
    return f"{section} {title}".strip() if title else section


def _year_of(payload: Any) -> int | None:
    try:
        return int((payload or {}).get("year"))
    except (TypeError, ValueError, AttributeError):
        return None


async def _active_jobs(db: AsyncSession, project_id: UUID, year: int) -> str | None:
    from app.models.platform_job_models import PlatformJob

    rows = (await db.execute(sa.select(PlatformJob.operation, PlatformJob.status, PlatformJob.payload_ref).where(
        PlatformJob.project_id == project_id,
        PlatformJob.operation.in_(list(REFRESH_OPERATIONS)),
        PlatformJob.status.in_(list(ACTIVE_STATUSES)),
    ))).all()
    counts: dict[tuple[str, str], int] = {}
    for operation, status, payload in rows:
        if _year_of(payload) == year:
            counts[(operation, status)] = counts.get((operation, status), 0) + 1
    if not counts:
        return None
    parts = [f"{REFRESH_OPERATIONS[op]}{ACTIVE_STATUSES[st]} {n} 个"
             for (op, st), n in sorted(counts.items(), key=lambda kv: (list(REFRESH_OPERATIONS).index(kv[0][0]),
                                                                       list(ACTIVE_STATUSES).index(kv[0][1])))]
    return f"本项目 {year} 年度有刷新任务未完成（{'、'.join(parts)}），附注可能还不是最新，建议刷新完成后重新导出。"


async def _stale_sections(db: AsyncSession, project_id: UUID, year: int, sections: list[str] | None) -> str | None:
    from app.models.report_models import DisclosureNote

    stmt = sa.select(DisclosureNote.note_section, DisclosureNote.section_title).where(
        DisclosureNote.project_id == project_id, DisclosureNote.year == year,
        DisclosureNote.is_deleted == sa.false(), DisclosureNote.is_stale == sa.true(),
    ).order_by(DisclosureNote.sort_order, DisclosureNote.note_section)
    if sections:
        stmt = stmt.where(DisclosureNote.note_section.in_([str(s) for s in sections]))
    rows = (await db.execute(stmt)).all()
    if not rows:
        return None
    return (f"有 {len(rows)} 个附注章节已过期（上游数据变了、附注还没重算）：{_listed([_label(*r) for r in rows])}，"
            "建议先统一刷新再导出。")


async def _skipped_with_content(db: AsyncSession, project_id: UUID, year: int,
                                sections: list[str] | None) -> str | None:
    from app.models.report_models import DisclosureNote
    from app.services.procedure_trim_note_linkage import note_has_manual_content, was_marked_by_linkage

    stmt = sa.select(DisclosureNote).where(
        DisclosureNote.project_id == project_id, DisclosureNote.year == year,
        DisclosureNote.is_deleted == sa.false(), DisclosureNote.is_empty == sa.true(),
    ).order_by(DisclosureNote.sort_order, DisclosureNote.note_section)
    if sections:
        stmt = stmt.where(DisclosureNote.note_section.in_([str(s) for s in sections]))
    notes = (await db.execute(stmt)).scalars().all()
    hits = [_label(n.note_section, n.section_title) for n in notes
            if was_marked_by_linkage(n) and note_has_manual_content(n)]
    if not hits:
        return None
    return (f"以下章节随程序裁剪标为「本期不适用」，但现在已有数据，本次没有导出：{_listed(hits)}；"
            "需要披露的，请在附注编辑页取消「本期不适用」。")


async def freshness_warnings(
    db: AsyncSession, project_id: UUID, year: int, sections: list[str] | None = None,
    *, include_stale: bool = True,
) -> list[str]:
    checks = [_active_jobs(db, project_id, year)]
    if include_stale:
        checks.append(_stale_sections(db, project_id, year, sections))
    checks.append(_skipped_with_content(db, project_id, year, sections))
    out: list[str] = []
    for check in checks:
        try:
            async with db.begin_nested():  # 读失败只回滚这一步，不污染导出事务
                text = await check
        except Exception:  # noqa: BLE001 — 只是提醒，失败不影响导出
            logger.warning("附注导出提醒检查失败 project=%s year=%s", project_id, year, exc_info=True)
            continue
        if text:
            out.append(text)
    return out

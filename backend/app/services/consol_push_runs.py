"""合并推送运行记录查询与动作范围投影（从 ``consol_push_service`` 迁出）。

运行记录本身不存动作范围：带 operation 的运行以 operation 请求为准；早期直连推送没有
operation，按实际执行的步骤推断（只有附注步骤 ⇒ 仅附注刷新）。``push_status`` 同时返回
最近一次运行和最近一次完整运行，页面据后者判断“合并推送失败”提示，避免仅附注刷新的成功
把完整推送的失败冲掉。
"""
from __future__ import annotations

from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.consol_operation_models import ConsolOperation
from app.models.consol_push_models import ConsolPushRun

_MAX_PAGE = 50


def _run_scope(run: ConsolPushRun, operation: ConsolOperation | None) -> tuple[list[str], bool]:
    """返回 ``(requested_actions, is_full_run)``。"""
    from app.services.consol_operation_service import (
        is_full_operation_request,
        operation_requested_actions,
    )

    if operation is not None:
        actions = operation_requested_actions(operation)
        return list(actions), is_full_operation_request(operation.operation_type, actions)
    steps = [str(item.get("step") or "") for item in run.steps or [] if isinstance(item, dict)]
    notes_only = bool(steps) and all(step == "notes" for step in steps)
    return (["notes"] if notes_only else []), not notes_only


def run_to_dict(run: ConsolPushRun, operation: ConsolOperation | None = None) -> dict:
    from app.services.consol_push_service import TRIGGER_LABELS

    requested_actions, is_full_run = _run_scope(run, operation)
    return {
        "id": str(run.id),
        "operation_id": str(run.operation_id) if run.operation_id else None,
        "project_id": str(run.project_id),
        "year": run.year,
        "trigger_source": run.trigger_source,
        "trigger_label": TRIGGER_LABELS.get(run.trigger_source, run.trigger_source),
        "triggered_by": str(run.triggered_by) if run.triggered_by else None,
        "status": run.status,
        "requested_actions": requested_actions,
        "is_full_run": is_full_run,
        "steps": list(run.steps or []),
        "warnings": list(run.warnings or []),
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
    }


async def list_runs(
    db: AsyncSession,
    project_id: UUID,
    year: int,
    limit: int = 10,
    *,
    offset: int = 0,
) -> list[dict]:
    result = await db.execute(
        sa.select(ConsolPushRun, ConsolOperation)
        .outerjoin(ConsolOperation, ConsolOperation.id == ConsolPushRun.operation_id)
        .where(ConsolPushRun.project_id == project_id, ConsolPushRun.year == year)
        .order_by(ConsolPushRun.started_at.desc(), ConsolPushRun.id.desc())
        .limit(max(1, min(int(limit), _MAX_PAGE)))
        .offset(max(0, int(offset)))
    )
    return [run_to_dict(run, operation) for run, operation in result.all()]


async def _latest_full_run(db: AsyncSession, project_id: UUID, year: int) -> dict | None:
    """分页找最近一次完整运行；仅附注刷新再多也不会把它挤出查询窗口。"""
    offset = 0
    while True:
        page = await list_runs(db, project_id, year, limit=_MAX_PAGE, offset=offset)
        for run in page:
            if run["is_full_run"]:
                return run
        if len(page) < _MAX_PAGE:
            return None
        offset += len(page)


async def push_status(db: AsyncSession, project_id: UUID, year: int) -> dict[str, Any]:
    """最近一次推送、最近一次完整推送 + 是否过期（合并试算有 is_stale 行）。"""
    from app.models.consolidation_models import ConsolTrial

    runs = await list_runs(db, project_id, year, limit=1)
    last_run = runs[0] if runs else None
    last_full_run = (
        last_run
        if last_run is None or last_run["is_full_run"]
        else await _latest_full_run(db, project_id, year)
    )
    stale = (await db.execute(
        sa.select(sa.func.count()).select_from(ConsolTrial).where(
            ConsolTrial.project_id == project_id, ConsolTrial.year == year,
            ConsolTrial.is_deleted == sa.false(), ConsolTrial.is_stale == sa.true(),
        )
    )).scalar_one()
    return {
        "last_run": last_run,
        "last_full_run": last_full_run,
        "is_stale": bool(stale),
        "stale_rows": int(stale),
    }


__all__ = ["list_runs", "push_status", "run_to_dict"]

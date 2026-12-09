"""公式管理数据中枢端点（spec formula-hub-data-chain-closure）。

| 方法 | 路径 | 权限 | 作用 |
|---|---|---|---|
| GET  | /chain-status?year=          | readonly | 链路状态（四表 → 未审 → 调整 → 审定 → 报表 → 底稿 → 附注） |
| GET  | /source?domain=&key=&year=   | readonly | 任一值的来源 + 可点开的上游节点 |
| GET  | /sources?wp_id=&year=        | readonly | 本底稿已有来源记录的值清单（关联值 + 推送目标） |
| GET  | /refresh/steps               | readonly | 刷新步骤目录（名称 / 依赖 / 默认） |
| POST | /refresh                     | edit     | 提交统一刷新（耐久任务） |
| GET  | /refresh/active              | readonly | 本人进行中的刷新任务 |
| GET  | /refresh/{job_id}            | readonly | 刷新任务进度与步骤结果 |
| GET  | /linkage                     | readonly | 底稿表间关联注册清单 |
"""
from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.deps import require_project_access
from app.models.core import User

router = APIRouter(prefix="/api/projects/{project_id}/formula-hub", tags=["formula-hub"])


async def _year(db: AsyncSession, project_id: UUID, year: int | None) -> int:
    if year is not None:
        return int(year)
    from app.services.project_audit_year import fetch_project_audit_year

    resolved = await fetch_project_audit_year(db, project_id)
    if resolved is None:
        raise HTTPException(status_code=400, detail="项目未设置审计年度")
    return int(resolved)


@router.get("/chain-status")
async def get_chain_status(
    project_id: UUID,
    year: int | None = Query(None, ge=2000, le=2100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    from app.services.formula_hub.chain_status import chain_status

    return await chain_status(db, project_id, await _year(db, project_id, year))


@router.get("/source")
async def get_source(
    project_id: UUID,
    domain: str = Query(..., max_length=32),
    key: str = Query(..., min_length=1, max_length=600),
    year: int | None = Query(None, ge=2000, le=2100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    from app.services.formula_hub.source_service import SourceKeyInvalid, SourceNotFound, get_value_source

    try:
        return await get_value_source(db, project_id=project_id, year=await _year(db, project_id, year),
                                      domain=domain, key=key)
    except SourceKeyInvalid as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except SourceNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/sources")
async def list_sources(
    project_id: UUID,
    wp_id: UUID = Query(...),
    year: int | None = Query(None, ge=2000, le=2100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    from app.services.formula_hub.source_service import SourceNotFound, list_workpaper_sources

    try:
        return await list_workpaper_sources(db, project_id=project_id, year=await _year(db, project_id, year),
                                            wp_id=wp_id)
    except SourceNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/refresh/steps")
async def refresh_steps(
    project_id: UUID,
    current_user: User = Depends(require_project_access("readonly")),
):
    from app.services.formula_hub.refresh import DEFAULT_STEPS, DEPENDENCIES, STEP_LABELS, STEPS

    return {
        "steps": [{"key": s, "label": STEP_LABELS[s], "depends_on": list(DEPENDENCIES.get(s, ())),
                   "default": s in DEFAULT_STEPS} for s in STEPS],
    }


class RefreshBody(BaseModel):
    year: int | None = Field(None, ge=2000, le=2100)
    steps: list[str] | None = Field(None, max_length=20)
    #: 「应用公式运行时」步骤的范围（原 draftRefresh 勾选项：note / adjudication / workpaper:{循环}）
    runtime_scopes: list[str] = Field(default_factory=list, max_length=40)
    confirm_overwrite: bool = False
    #: 同一用户操作的网络重试复用此 id（幂等）
    operation_id: str | None = Field(None, max_length=100)


@router.post("/refresh")
async def submit_refresh(
    project_id: UUID,
    body: RefreshBody,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("edit")),
):
    from app.services import platform_job_service as jobs
    from app.services.formula_hub import refresh_jobs
    from app.services.formula_hub.refresh import RefreshRequestError, resolve_steps

    year = await _year(db, project_id, body.year)
    try:
        steps = resolve_steps(body.steps)
    except RefreshRequestError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if "apply_runtime" in steps and not body.runtime_scopes:
        raise HTTPException(status_code=422, detail="勾选「应用公式运行时」时须选择范围")
    raw = (body.operation_id or "").strip() or uuid4().hex
    try:
        job = await refresh_jobs.enqueue_refresh(
            db, project_id=project_id, year=year, actor_id=current_user.id, steps=steps,
            runtime_scopes=body.runtime_scopes, confirm_overwrite=body.confirm_overwrite,
            idempotency_key=f"hub:{jobs.canonical_hash({'operation_id': raw})}",
        )
        await db.commit()
    except jobs.PlatformJobConflict as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    refresh_jobs.wake()
    return {"accepted": True, "year": year, **job}


@router.get("/refresh/active")
async def active_refresh(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    from app.services import platform_job_service as jobs
    from app.services.formula_hub.refresh_executor import OPERATION

    return {"job": await jobs.get_active_job_snapshot(db, project_id=project_id, actor_id=current_user.id,
                                                      operation=OPERATION)}


@router.get("/refresh/{job_id}")
async def refresh_status(
    project_id: UUID,
    job_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
) -> dict[str, Any]:
    from app.services import platform_job_service as jobs

    try:
        return {"job": await jobs.get_job_snapshot(db, project_id=project_id, actor_id=current_user.id,
                                                   job_id=job_id)}
    except jobs.PlatformJobNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/linkage")
async def linkage_registry(
    project_id: UUID,
    current_user: User = Depends(require_project_access("readonly")),
):
    from app.services.formula_hub.table_linkage import audited_items, detail_items, load_registry

    return {"entries": [
        {"wp_code": code, "detail_item": "+".join(detail_items(e)), "blocks": audited_items(e)}
        for code, e in sorted(load_registry().items())
    ]}

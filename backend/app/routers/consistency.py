"""全链路一致性校验 API 路由

Phase 9 Task 9.20
spec dashboard-consistency-gate-source R5.1：两端点改 ``require_project_access("readonly")``
（原先只校验登录，非本项目成员也能查）；检查只读，POST 不再 commit。
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.deps import require_project_access, require_project_audit_year
from app.services.consistency_check_service import ConsistencyCheckService

router = APIRouter(prefix="/api/projects", tags=["consistency"])


@router.get("/{project_id}/consistency-check")
async def get_consistency(
    project_id: UUID,
    year: int | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_project_access("readonly")),
):
    """获取全链路一致性校验结果"""
    year = await require_project_audit_year(db, project_id, year)
    svc = ConsistencyCheckService(db)
    return await svc.check_full_chain(project_id, year)


@router.post("/{project_id}/consistency-check/run")
async def run_consistency(
    project_id: UUID,
    year: int | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_project_access("readonly")),
):
    """手动触发全链路校验（只读：门禁用保存点，不写库）"""
    year = await require_project_audit_year(db, project_id, year)
    svc = ConsistencyCheckService(db)
    return await svc.check_full_chain(project_id, year)

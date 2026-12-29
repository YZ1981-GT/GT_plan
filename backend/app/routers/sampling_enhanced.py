"""抽样程序增强 API — Phase 10 Task 6.1-6.4"""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.deps import authorize_wp_read, require_project_access
from app.models.core import User
from app.services.sampling_enhanced_service import (
    AgingAnalysisService,
    CutoffTestService,
    MonthlyDetailService,
)
from app.services.sampling_population_reconcile import resolve_effective_codes
from app.services.voucher_sampling_exclusion import collect_exclusions, cutoff_tables_of

router = APIRouter(prefix="/api/projects", tags=["sampling-enhanced"])


# ── Schemas ───────────────────────────────────────────────

class CutoffTestRequest(BaseModel):
    account_codes: list[str]
    year: int
    days_before: int = 5
    days_after: int = 5
    amount_threshold: float = 10000
    # 显式截止基准日（YYYY-MM-DD）；缺省时服务端回退 year-12-31，
    # 支持期中/短期/非自然年度项目围绕正确日期抽样。
    cutoff_date: str | None = None
    # 排除结转损益凭证（R4.2，默认排除）；给了底稿时按截止面板同口径排除已抽（R4.8 / ADR-13），
    # item_id = 页面对应的一键抽凭截止表（不给按该底稿编码下全部截止表）
    exclude_closing: bool = True
    workpaper_id: UUID | None = None
    exclude_extracted: bool = True
    item_id: str | None = None
    # 窗口取侧（ADR-8）：pre 截止日前 N 天~当天，post 次日~后 M 天，both 两侧
    window_side: Literal["pre", "post", "both"] = "both"


class AgingBracket(BaseModel):
    label: str
    min_days: int = 0
    max_days: int | None = None


class AgingAnalysisRequest(BaseModel):
    account_code: str
    aging_brackets: list[AgingBracket]
    base_date: str
    year: int | None = None


class MonthlyDetailRequest(BaseModel):
    account_code: str
    year: int


# ── 截止性测试 ────────────────────────────────────────────

@router.post("/{project_id}/sampling/cutoff-test")
async def cutoff_test(
    project_id: UUID,
    req: CutoffTestRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """截止性测试 — 提取期末前后 N 天交易。

    三个端点都读项目序时账：要求项目成员（原先只校验登录，任何登录用户都能读别的项目的分录，
    spec voucher-workflow-linkage-lineage-closure R9 随抽样增强页一并收口）。
    给了 workpaper_id 时另要该底稿只读权且底稿属于本项目，排除该底稿截止已抽（与 cutoff-extract 同口径）。
    """
    exclusions = None
    if req.workpaper_id is not None:
        owner = await authorize_wp_read(db, current_user, req.workpaper_id)
        if str(owner) != str(project_id):
            raise HTTPException(status_code=403, detail="底稿不属于该项目")
        exclusions = await collect_exclusions(
            db, project_id=project_id, year=req.year, workpaper_id=req.workpaper_id, extraction_type="cutoff",
            sampling_unit="voucher", exclude_extracted=req.exclude_extracted,
            cutoff_item_ids=await cutoff_tables_of(db, req.workpaper_id, req.item_id),
        )
    closing = (await resolve_effective_codes(db, project_id, ["4103"]))[0] if req.exclude_closing else []
    svc = CutoffTestService()
    return await svc.run_cutoff_test(
        db, project_id, req.year, req.account_codes,
        req.days_before, req.days_after, req.amount_threshold,
        cutoff_date=req.cutoff_date, exclude_closing_codes=closing, exclusions=exclusions,
        window_side=req.window_side,
    )


# ── 账龄分析 ──────────────────────────────────────────────

@router.post("/{project_id}/sampling/aging-analysis")
async def aging_analysis(
    project_id: UUID,
    req: AgingAnalysisRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """账龄分析 — FIFO 先进先出核销"""
    svc = AgingAnalysisService()
    brackets = [b.model_dump() for b in req.aging_brackets]
    return await svc.analyze_aging(
        db, project_id, req.account_code, brackets, req.base_date, req.year,
    )


# ── 月度明细 ──────────────────────────────────────────────

@router.post("/{project_id}/sampling/monthly-detail")
async def monthly_detail(
    project_id: UUID,
    req: MonthlyDetailRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """月度明细填充 — 按月汇总序时账"""
    svc = MonthlyDetailService()
    return await svc.generate_monthly_detail(
        db, project_id, req.account_code, req.year,
    )


# ── 抽凭执行 ──────────────────────────────────────────────
#
# `POST /{project_id}/sampling/execute` 已于 sampling-compliance-closure Wave 2 下线
# （R4）。它走 legacy `WpSamplingEngine`，与 canonical 抽凭链路口径不同且无留痕：
#   - 金额用 debit + credit，而 canonical 用 GREATEST(debit, credit)（一借一贷会翻倍）
#   - 分层写死 max*0.33/0.66 三层 + 权重 0.2/0.3/0.5，无审计依据且不可配置
#   - MUS 用固定 interval 而非 population / sample_size
#   - 不落 workpaper_extraction_log、不入批次状态机、无方法学快照、不可撤销
#   - 前端零调用（`useWpFunctionalActions.ts` 对 `sampling` 零命中）
#
# 抽凭唯一入口 = `POST /api/projects/{pid}/sampling/voucher-extract`
# （`app/routers/voucher_sampling.py`）。

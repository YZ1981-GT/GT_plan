"""QC 风险热力图聚合 API — Phase 2 F2

GET /api/projects/{project_id}/qc/vr-heatmap

按循环(D~N) × severity(blocking/warning/info) 分组统计 VR 规则检查结果。
"""

from __future__ import annotations

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.deps import require_project_access, require_project_audit_year
from app.models.core import User
from app.services.consistency_gate import ConsistencyGate, check_status, five_state_counts, not_passed_checks

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/projects/{project_id}/qc",
    tags=["QC风险热力图"],
)

# 循环→检查方法映射
_CYCLE_CHECK_MAP: dict[str, list[str]] = {
    # spec d4-value-coverage-and-gate-closure 任务 3：旧 check_d4_revenue_reconciliation 已退役，
    # D 循环热力图改读公式中心勾稽（check_d4_revenue_hub_checks）
    # spec d-cycle-formula-second-tier-closure R3：补 D2/D3/D5/D6/D7 五科目统一分支
    "D": ["check_d4_revenue_hub_checks", "check_d_cycle_hub_checks"],
    "E": ["check_e1_cfs_reconciliation", "check_e1_cycle_hub_checks"],
    # spec f-cycle-formula-second-tier-closure R3：F 循环四科目统一分支（旧三角勾稽并存不退役）
    "F": ["check_f5_f2_triangle_reconciliation", "check_f_cycle_hub_checks"],
    "G": ["check_g_cycle_triangle_reconciliation", "check_g_cycle_hub_checks"],
    # spec h-cycle-formula-second-tier-closure R3：H 循环四科目统一分支（旧三角并存，VR-H1-01/02 已在旧方法内退役）
    "H": ["check_h_cycle_triangle_reconciliation", "check_h_cycle_hub_checks"],
    # spec i-cycle-formula-second-tier-closure R3：I 循环五科目统一分支（旧三角并存，VR-I6-01 已在旧方法内退役）
    "I": ["check_i_cycle_triangle_reconciliation", "check_i_cycle_hub_checks"],
    "J": ["check_j_cycle_triangle_reconciliation"],
    "K": ["check_k_cycle_triangle_reconciliation"],
    # spec l-cycle-formula-second-tier-closure 波次 4：L 循环八科目统一分支（旧三角勾稽并存不退役）
    "L": ["check_l_cycle_triangle_reconciliation", "check_l_cycle_hub_checks"],
    "M": ["check_m_cycle_triangle_reconciliation"],
    "N": ["check_n_cycle_triangle_reconciliation"],
}


@router.get("/vr-heatmap")
async def get_vr_heatmap(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """QC 风险热力图 — 按循环×severity 聚合 VR 检查结果

    返回 11 行(D~N) × 3 列(blocking/warning/info) 矩阵 + 汇总。
    """
    gate = ConsistencyGate(db)

    # 获取项目审计年度（统一项目年度解析，缺失时明确返回 422）
    # 2026-10-29 整合：ADR-FHIC-14 要求「年度为空 ⇒ 422」，与 audit-year-calendar-fallback-ratchet
    # 已落地的共享 helper require_project_audit_year 同义（它在年度缺失时抛 422），取共享 helper 不另写内联分支。
    year = await require_project_audit_year(db, project_id)

    matrix = []
    total = {"blocking": 0, "warning": 0, "info": 0}
    total_status = five_state_counts([])

    for cycle, methods in _CYCLE_CHECK_MAP.items():
        row = {"cycle": cycle, "blocking": 0, "warning": 0, "info": 0}
        cycle_checks: list = []
        for method_name in methods:
            method = getattr(gate, method_name, None)
            if not method:
                continue
            try:
                checks = await method(project_id, year)
                if not isinstance(checks, list):
                    checks = [checks]
                cycle_checks.extend(checks)
                for check in checks:
                    # 严重级计数保持「失败」含义（ADR-FHIC-14 第 5 点展示行）：未执行 / 不适用 / 异常另计五态
                    if check_status(check) == "failed":
                        sev = check.severity or "warning"
                        if sev in row:
                            row[sev] += 1
                            total[sev] += 1
            except Exception as e:
                logger.warning("VR heatmap: %s failed for cycle %s: %s", method_name, cycle, e)
                continue

        row["status_counts"] = five_state_counts(cycle_checks)
        row["not_passed_checks"] = not_passed_checks(cycle_checks)
        for state, n in row["status_counts"].items():
            total_status[state] += n
        matrix.append(row)

    return {"matrix": matrix, "total": total, "status_counts": total_status}

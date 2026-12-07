"""公式运行时应用入口（原「全局一键刷新」；2026-12-07 起为本项目编辑级成员可用，统一刷新入口见 formula_hub）.

公式管理库（formula-management-library）Task 5.5 / 设计 Components §1 与 §13。
formula-runtime-convergence Task 15: 收敛路由权限与 API 契约 [Req 10,12,13｜P13,P15]。

分层门禁（Req 1 / Req 20）：
- **全局一键刷新**（本模块 ``POST /api/workpapers/draft-refresh``）走**合伙人门禁**
  （``require_role(["partner", "signing_partner"])``），一次从四表库未审数生成
  未审报表 + 底稿 + 附注初稿。
- **模块/循环级局部刷新**（``wp_render_config.py`` 的 ``audit-sheet-refresh``）走
  **编辑权门禁**（``require_wp_edit_permission``），不锁死为合伙人。

门禁复用 ``deps.py`` 的 ``require_role``（不新增并行角色判断，Req 1.3）。
编排：``DraftRefreshService.precheck``（precheck 阻断 422，先于编排）+
``DraftRefreshOrchestrator.generate``（按勾选 scopes 分派生成器产 RefreshUnit + page_keys，
经 ``refresh_with_presets`` 治理：套预设 + 幂等 + Draft 标记 + 覆盖排除 + 审计留痕，Req 21）；
service 只 flush，router 层 commit（工程铁律）。

API 契约（design §11）：
- 空 scopes → 422（不再隐式全量刷新）。
- transaction_mode: all_or_nothing | partial_success（默认 all_or_nothing）。
- idempotency_key: 可选幂等键。
- rollback endpoint: POST /api/workpapers/draft-refresh/{run_id}/rollback。
- 响应严格按 DraftRefreshResponse / RollbackResponse Pydantic model。
- Runtime 冻结期（spec formula-hub-integrity-closure 需求 1.1）：刷新计划含 Runtime mutation ⇒
  409 ``FORMULA_RUNTIME_FROZEN``，未取项目锁、未写审计、未调用任何写入方。
- 结果派生（同 spec 需求 3.2 / 3.3）：``outcome == failed`` ⇒ rollback、200 ``status=failed``、不发事件；
  其余 commit 后投递编排器登记的提交后事件。
- 幂等（同 spec ADR-FHIC-08，判定在编排器取项目锁之后）：同一有效键的首次运行仍在执行 ⇒ 409
  ``DRAFT_REFRESH_IN_PROGRESS``、不 commit；命中 ⇒ 200 ``status=idempotent_hit`` + 首次运行的结果与预设套用，照常 commit
  （没有写入）、提交后事件为空即不发事件。
"""

from __future__ import annotations

import logging
from uuid import UUID

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.deps import assert_project_permission, get_current_user
from app.models.core import User
from app.schemas.formula_runtime import (
    DraftRefreshRequest,
    DraftRefreshResponse,
    PresetApplication,
    RollbackResponse,
)
from app.services.draft_refresh_service import DraftRefreshService
from app.services.formula_management.draft_refresh_orchestrator import (
    DraftRefreshOrchestrator,
)
from app.services.event_bus import event_bus
from app.services.formula_management.refresh_idempotency import RefreshInProgress

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/workpapers",
    tags=["draft-refresh"],
)

# 合伙人角色（全局一键刷新专属门禁，Req 1.1）。复用 deps.require_role，不新增并行角色判断。
#
# spec chain-closure-phase1 R1：原值 ["partner", "signing_partner"] 在真实环境**无人可达** ——
#   ① `UserRole` 枚举实有 admin/partner/manager/auditor/qc/eqcr/readonly，
#      **没有 signing_partner** ⇒ 该条目永不匹配任何用户（白名单一半是死值）；
#   ② 真库 61 个活跃用户只有 auditor(53) + admin(8)，**零个 partner**；
#   ③ `deps.require_role` 严格比对 `role.value`，admin 无后门 ⇒ admin 实测 HTTP 403。
# 三条叠加使「全局一键刷新」这个自动化总入口从未被触发过。补 admin（超管语义正确、
# 配置级可逆）；**刻意不放开 auditor/readonly** —— 全局刷新会批量改写全项目
# 底稿/报表/附注初稿，审计助理不应有此权限（测试 test_auditor_stays_denied 钉死）。
PARTNER_ROLES = ["partner", "signing_partner", "admin"]
# 🔴 spec formula-hub-data-chain-closure R1.2 / R1.5（用户 2026-12-07 拍板「放给项目成员」）：
# 刷新改为本项目编辑级成员可用（路由内 assert_project_permission(edit)），本常量不再用于门禁，
# 只保留给引用它的历史测试与审计登记；统一刷新的唯一入口见 routers/formula_hub.py。


@router.post("/draft-refresh", response_model=DraftRefreshResponse)
async def one_click_draft_refresh(
    body: DraftRefreshRequest,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> DraftRefreshResponse:
    """全局一键刷新统一入口（合伙人专属，Global_Refresh，公式管理库 Req 1）。

    一次从四表库未审数生成未审报表 + 底稿 + 附注初稿。门禁复用 ``deps.py`` 的
    ``require_role(["partner", "signing_partner"])``（不新增并行角色判断，Req 1.3）——
    非合伙人一律 403 且不执行任何数据写入（Req 1.2）。

    空 scopes → 422（Req 12 / design Error Handling：不再隐式全量刷新）。
    transaction_mode 显式传入（默认 all_or_nothing）。
    idempotency_key 可选用于幂等校验。
    project ownership 显式传 project_id 到 service 层（Req 10）。
    all-or-nothing 失败时由 router rollback（Req 9）。

    编排（Req 1.4 / Req 21）：``DraftRefreshService.precheck``（四表库完整度前置校验）→
    ``DraftRefreshOrchestrator.generate``（按勾选 ``scopes`` 分派各上游生成器产出
    ``RefreshUnit`` + ``page_keys``，交治理层统一编排：套预设 + Draft 标记 + 覆盖排除 + 快照 +
    审计留痕；报表范围走报表权威生成路径）。

    结果（spec formula-hub-integrity-closure 需求 3.2 / 3.3，ADR-FHIC-08）：``status`` / ``outcome`` 按状态表派生、
    原样返回（不再把 ``no_effect`` 报成 ``success``），``affected_count = applied_count + recomputed_count``；
    ``outcome == failed`` ⇒ 整体回滚、不发事件、200 返回 ``status=failed`` + failures；否则 commit 后投递
    ``post_commit_events``（投递失败只记日志）。
    """
    # 注意：空 scopes 已由 Pydantic min_length=1 校验，FastAPI 自动返回 422。

    # 项目级门禁（spec formula-governance-coverage-closure R1.7）：角色门只保证「是合伙人」，
    # 不含项目维度 —— 任一合伙人都能刷新（批量改写）任意项目。项目在请求体里，直调判定。
    await assert_project_permission(db, _user, body.project_id, "edit")

    service = DraftRefreshService()

    # 前置校验：四表库完整度不足则阻断，不执行任何写入（Req 2.2）——阻断不进 orchestrator
    precheck = await service.precheck(db, project_id=body.project_id, year=body.year)
    if not precheck.can_refresh:
        raise HTTPException(
            status_code=422,
            detail={"message": "四表库数据不完整，无法一键刷新", **precheck.to_dict()},
        )

    # 生成编排层（Req 21）：按勾选 scopes 分派生成器产 RefreshUnit + page_keys，
    # 交治理层 refresh_with_presets 统一编排（幂等 / Draft / 覆盖 / 快照 / 审计）
    # 显式传 project_id 到 service 层（Req 10 ownership context）
    orchestrator = DraftRefreshOrchestrator(db)
    try:
        result, preset_application = await orchestrator.generate(
            project_id=body.project_id,
            year=body.year,
            operator=_user,
            scopes=body.scopes,
            confirm_overwrite=body.confirm_overwrite,
            transaction_mode=body.transaction_mode,
            idempotency_key=body.idempotency_key,
        )
    except RefreshInProgress as busy:
        # 幂等判定（ADR-FHIC-08）：同一有效键的首次运行仍在执行。判定在取项目锁之后、任何写入之前，
        # 不 commit（会话随请求结束回滚、释放事务级咨询锁）；必须排在通用 except 之前。
        logger.info("Draft refresh rejected (same request in progress): project=%s first_run=%s",
                    body.project_id, busy.run_id)
        raise HTTPException(status_code=busy.status_code, detail=busy.to_detail()) from busy
    except Exception as exc:
        # all-or-nothing 失败由 router rollback（Req 9）
        if body.transaction_mode == "all_or_nothing":
            await db.rollback()
        logger.exception("Draft refresh failed for project %s", body.project_id)
        raise HTTPException(
            status_code=500,
            detail={"message": f"刷新执行失败: {exc}"},
        ) from exc

    # 构造标准响应（design §11）；幂等命中时预设套用是首次运行存的 dict（ADR-FHIC-08），执行时是 PresetApplication
    result_dict = result.to_dict() if hasattr(result, "to_dict") else {}
    if isinstance(preset_application, dict):
        preset_dict = preset_application
    else:
        preset_dict = preset_application.to_dict() if hasattr(preset_application, "to_dict") else {}

    # 需求 3.3 / ADR-FHIC-08：outcome == failed ⇒ 整体回滚（不留业务写入、不发事件），照常 200 返回 status=failed；
    # 否则 service 只 flush、router 层 commit（工程铁律），提交成功后逐个投递编排器登记的事件（与 reports.py 同法）。
    if result_dict.get("outcome") == "failed":
        await db.rollback()
    else:
        await db.commit()
        for event in getattr(result, "post_commit_events", None) or []:
            try:
                await event_bus.publish_immediate(event)
            except Exception:  # noqa: BLE001 — 刷新已提交，发事件失败只记日志，不变成 500
                logger.exception(
                    "Draft refresh committed but event %s failed to publish: project=%s",
                    getattr(event.event_type, "value", event.event_type), body.project_id,
                )

    raw_failures = result_dict.get("failures", [])
    failures = [
        item if isinstance(item, str) else str(item.get("error") or item)
        for item in raw_failures
    ]
    return DraftRefreshResponse(
        status=result_dict.get("status", "success"),
        outcome=result_dict.get("outcome"),
        run_id=result_dict.get("run_id") or result_dict.get("refresh_id"),
        transaction_mode=body.transaction_mode,
        affected_count=result_dict.get("affected_count", 0),
        applied_count=result_dict.get("applied_count", 0),
        recomputed_count=result_dict.get("recomputed_count", 0),
        draft_marked_count=result_dict.get("draft_marked_count", 0),
        failed_count=result_dict.get("failed_count", 0),
        skipped_count=result_dict.get("skipped_count", 0),
        scopes=body.scopes,
        idempotent=result_dict.get("idempotent", False),
        rollback_available=result_dict.get("rollback_available", True),
        warnings=result_dict.get("warnings", []),
        failures=failures,
        preset_application=PresetApplication(
            preset_count=preset_dict.get("preset_count", 0),
            presetted_pages=preset_dict.get("presetted_pages", []),
            pending_pages=preset_dict.get("pending_pages", []),
        ),
    )


@router.post(
    "/draft-refresh/{run_id}/rollback",
    response_model=RollbackResponse,
)
async def rollback_draft_refresh(
    run_id: UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> RollbackResponse:
    """回滚指定 Execution_Run（合伙人专属）。

    加载快照按写入逆序恢复业务值、Draft marker、生命周期状态等治理元数据（Req 2）。
    CAS 保护：若目标当前版本不等于快照 applied_version，返回 conflict（Req 2.4）。
    成功后写入 rolled_back 审计记录与 Outbox 失效事件。

    鉴权：按运行记录反查所属项目判 edit（路径只有 run_id；角色门不含项目维度）。
    """
    from app.models.workpaper_models import DraftRefreshAudit

    run_project = (await db.execute(
        sa.select(DraftRefreshAudit.project_id).where(DraftRefreshAudit.id == run_id)
    )).scalar_one_or_none()
    if run_project is None:
        raise HTTPException(status_code=404, detail="刷新记录不存在")
    await assert_project_permission(db, _user, run_project, "edit")

    service = DraftRefreshService()

    try:
        from app.services.formula_runtime.coordinator import FormulaRuntimeCoordinator

        adapters = FormulaRuntimeCoordinator(db).build_adapter_map({
            "workpaper", "adjudication", "report", "note", "consol_worksheet",
        })
        rollback_result = await service.rollback_refresh(
            db,
            run_id=run_id,
            adapters=adapters,
            operator=_user,
        )
    except Exception as exc:
        await db.rollback()
        logger.exception("Rollback failed for run_id %s", run_id)
        return RollbackResponse(
            status="failed",
            run_id=run_id,
            restored_count=0,
            conflicts=[],
            error=str(exc),
        )

    if rollback_result.status == "conflict":
        # restore_many 可能在发现后续冲突前已触达前序目标；service savepoint 已回滚，
        # router 还必须回滚外层事务，绝不能把冲突当成功 commit。
        await db.rollback()
        raise HTTPException(
            status_code=409,
            detail={
                "message": "回滚目标已被后续编辑，未恢复任何数据",
                "run_id": str(run_id),
                "conflicts": rollback_result.conflicts,
            },
        )

    if rollback_result.status == "failed":
        await db.rollback()
        error = (rollback_result.failures[0].get("error") if rollback_result.failures else "rollback_failed")
        return RollbackResponse(
            status="failed",
            run_id=run_id,
            restored_count=0,
            conflicts=[],
            error=str(error),
        )

    await db.commit()
    return RollbackResponse(
        status="rolled_back",
        run_id=run_id,
        restored_count=rollback_result.restored_count,
        conflicts=[],
        error=None,
    )

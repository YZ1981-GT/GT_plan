"""报告溯源 + 合并增强 + 打卡 + 辅助汇总 + 权限 + 快照 + 推荐 + 差异 + 分类 + 排版 API

Phase 10 Task 7/9/10/13/14/16/17/19/20/21 — 合并为一个路由模块减少文件数。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.deps import get_current_user, require_project_access, require_project_audit_year
from app.models.core import User
from app.services.report_trace_service import ReportTraceService
from app.services.consol_enhanced_service import ConsolLockService, IndependentModuleService
from app.services.dataset_query import active_rows_predicate, get_active_filter

router = APIRouter(tags=["phase10-misc"])


# ── 报告溯源 (Task 9) ────────────────────────────────────

@router.get("/api/report-review/{project_id}/trace/{section_number}")
async def trace_section(
    project_id: UUID, section_number: str,
    year: int | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """附注章节溯源（读项目的试算表与序时账：要求项目成员；原先只校验登录，spec voucher-workflow-linkage-lineage-closure R9.1）。"""
    svc = ReportTraceService()
    return await svc.trace_section(db, project_id, section_number, year=year)


@router.get("/api/projects/{project_id}/findings-summary")
async def findings_summary(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """项目发现汇总（要求项目成员；原先只校验登录，R9.1）。"""
    svc = ReportTraceService()
    return await svc.get_findings_summary(db, project_id)


# ── 合并锁定 (Task 7.1) ──────────────────────────────────

@router.post("/api/consolidation/{project_id}/lock")
async def lock_project(project_id: UUID, db: AsyncSession = Depends(get_db), current_user: User = Depends(require_project_access("edit"))):
    svc = ConsolLockService()
    user_id = current_user.id
    before = await svc.check_lock(db, project_id)
    result = await svc.lock_project(db, project_id, user_id)
    from app.services.consol_audit_helper import log_consol_action
    await log_consol_action(
        db,
        user_id=user_id,
        project_id=project_id,
        action="consol.lock",
        resource_type="project",
        resource_id=str(project_id),
        before=before,
        after=result,
    )
    await db.commit()
    return result


@router.post("/api/consolidation/{project_id}/unlock")
async def unlock_project(project_id: UUID, db: AsyncSession = Depends(get_db), current_user: User = Depends(require_project_access("edit"))):
    svc = ConsolLockService()
    user_id = current_user.id
    before = await svc.check_lock(db, project_id)
    result = await svc.unlock_project(db, project_id)
    from app.services.consol_audit_helper import log_consol_action
    await log_consol_action(
        db,
        user_id=user_id,
        project_id=project_id,
        action="consol.unlock",
        resource_type="project",
        resource_id=str(project_id),
        before=before,
        after=result,
    )
    await db.commit()
    return result


@router.get("/api/consolidation/{project_id}/lock-status")
async def check_lock(project_id: UUID, db: AsyncSession = Depends(get_db), current_user: User = Depends(require_project_access("readonly"))):
    svc = ConsolLockService()
    return await svc.check_lock(db, project_id)


@router.get("/api/consolidation/{project_id}/module-status")
async def get_module_status(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """合并模块开发状态（P3 防误用标记）"""
    from app.core.config import settings
    dev_mode = settings.CONSOL_MODULE_DEV_MODE
    result: dict[str, Any] = {"dev_mode": dev_mode}
    if dev_mode:
        result["warning"] = "开发中，不可用于正式合并报告"
    return result


@router.get("/api/consolidation/{project_id}/completeness-check")
async def consol_completeness_check(
    project_id: UUID,
    year: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """子公司数据完整度前置校验（需求 6 / T5 / EH5）.

    一键刷新前调用：检查各子公司 TB 审定数 + 附注生成状态。
    warning 不阻断（can_refresh 恒 True），子公司过多时超时降级返回部分结果。
    """
    from app.services.consol_completeness_service import check_subsidiary_completeness
    return await check_subsidiary_completeness(db, project_id, year)


# ── 独立模块 (Task 7.3) ──────────────────────────────────

class TempProjectRequest(BaseModel):
    module: str


@router.post("/api/temp-project")
async def create_temp_project(req: TempProjectRequest, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    svc = IndependentModuleService()
    user_id = current_user.id
    try:
        result = await svc.create_temp_project(db, req.module, user_id)
        await db.commit()
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ── 打卡签到 (Task 10.1) ─────────────────────────────────

class CheckInRequest(BaseModel):
    latitude: float | None = None
    longitude: float | None = None
    location_name: str | None = None
    check_type: str = "morning"


@router.post("/api/staff/{staff_id}/check-in")
async def check_in(staff_id: UUID, req: CheckInRequest, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    from app.models.phase10_models import CheckIn
    ci = CheckIn(
        staff_id=staff_id,
        check_time=datetime.now(timezone.utc),
        latitude=req.latitude,
        longitude=req.longitude,
        location_name=req.location_name,
        check_type=req.check_type,
    )
    db.add(ci)
    await db.commit()
    return {"id": str(ci.id), "check_time": ci.check_time.isoformat()}


@router.get("/api/staff/{staff_id}/check-ins")
async def list_check_ins(
    staff_id: UUID, limit: int = 30, db: AsyncSession = Depends(get_db),
current_user: User = Depends(get_current_user),
):
    import sqlalchemy as sa
    from app.models.phase10_models import CheckIn
    stmt = (
        sa.select(CheckIn).where(CheckIn.staff_id == staff_id)
        .order_by(CheckIn.check_time.desc()).limit(limit)
    )
    result = await db.execute(stmt)
    return [
        {
            "id": str(c.id), "check_time": c.check_time.isoformat(),
            "location_name": c.location_name, "check_type": c.check_type,
        }
        for c in result.scalars().all()
    ]


# ── 辅助余额汇总 (Task 13.1) ─────────────────────────────

@router.get("/api/projects/{project_id}/ledger/aux-summary")
async def aux_summary(project_id: UUID, year: int | None = None, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    import sqlalchemy as sa
    from app.models.audit_platform_models import TbAuxBalance, TbBalance

    # 辅助余额按科目汇总
    if year:
        aux_conditions = [await get_active_filter(db, TbAuxBalance.__table__, project_id, year)]
    else:
        # 未指定年度：各年度都只取 active 数据集的行，不读被取代的版本
        aux_conditions = [
            TbAuxBalance.project_id == project_id,
            await active_rows_predicate(db, TbAuxBalance.__table__, project_ids=[project_id], year=None),
        ]
    aux_stmt = (
        sa.select(
            TbAuxBalance.account_code,
            sa.func.sum(TbAuxBalance.closing_balance).label("aux_total"),
        )
        .where(*aux_conditions)
        .group_by(TbAuxBalance.account_code)
    )
    aux_result = await db.execute(aux_stmt)
    aux_map = {r.account_code: float(r.aux_total or 0) for r in aux_result.fetchall()}

    # 科目余额
    if year:
        bal_conditions = [await get_active_filter(db, TbBalance.__table__, project_id, year)]
    else:
        bal_conditions = [
            TbBalance.project_id == project_id,
            await active_rows_predicate(db, TbBalance.__table__, project_ids=[project_id], year=None),
        ]
    bal_stmt = (
        sa.select(TbBalance.account_code, TbBalance.account_name, TbBalance.closing_balance)
        .where(*bal_conditions)
    )
    bal_result = await db.execute(bal_stmt)

    items = []
    for r in bal_result.fetchall():
        tb_bal = float(r.closing_balance or 0)
        aux_bal = aux_map.get(r.account_code, 0)
        diff = round(tb_bal - aux_bal, 2)
        items.append({
            "account_code": r.account_code,
            "account_name": r.account_name,
            "tb_balance": tb_bal,
            "aux_summary": aux_bal,
            "diff": diff,
            "is_matched": abs(diff) < 0.01,
        })
    return items


# ── 权限精细化 (Task 14.1) ────────────────────────────────

@router.get("/api/projects/{project_id}/check-delete-permission")
async def check_delete_permission(
    project_id: UUID, object_type: str, object_id: UUID,
    db: AsyncSession = Depends(get_db),
current_user: User = Depends(get_current_user),
):
    """检查删除权限 — 从当前用户角色判断"""
    if current_user.role.value in ("admin", "partner"):
        return {"allowed": True, "reason": "管理员/合伙人权限"}
    return {"allowed": False, "reason": "仅管理员和合伙人可执行删除操作"}


# ── 合并快照 (Task 16.1) ─────────────────────────────────

@router.get("/api/consolidation/{project_id}/snapshots")
async def list_snapshots(project_id: UUID, db: AsyncSession = Depends(get_db), current_user: User = Depends(require_project_access("readonly"))):
    """列出项目的合并快照（最近 20 条），附 v2 manifest 概要（批 7 任务 7.4）。

    主工作台快照面板要展示的字段直接从 ``snapshot_data`` 读取，不触发还原/重算：
    锁定状态、根 hash、manifest 是否 partial、失败分片、operation/version refs。
    旧 v1 / 空壳快照缺这些键时安全降级（``locked`` 仍可读，其余为 None/空）。
    """
    import sqlalchemy as sa
    from app.models.phase10_models import ConsolSnapshot
    stmt = (
        sa.select(ConsolSnapshot).where(ConsolSnapshot.project_id == project_id)
        .order_by(ConsolSnapshot.created_at.desc()).limit(20)
    )
    result = await db.execute(stmt)
    rows: list[dict[str, Any]] = []
    for s in result.scalars().all():
        data = s.snapshot_data or {}
        manifest = data.get("_manifest") or {}
        meta = data.get("_meta") or {}
        rows.append({
            "id": str(s.id),
            "year": s.year,
            "trigger_reason": s.trigger_reason,
            "created_at": s.created_at.isoformat() if s.created_at else None,
            "created_by": str(s.created_by) if s.created_by else None,
            # manifest 概要（只读既存键，不解压还原）
            "format": data.get("_format"),
            "locked": bool(data.get("_locked", False)),
            "root_hash": data.get("_hash"),
            "manifest_version": manifest.get("manifest_version"),
            "partial": bool(manifest.get("partial", meta.get("partial", False))),
            "failed_sources": list(manifest.get("failed_sources", meta.get("failed_sources", []) or [])),
            "captured_sources": list(manifest.get("captured_sources", meta.get("captured_sources", []) or [])),
            "operation_ref": manifest.get("operation_ref") or {},
            "version_ref": manifest.get("version_ref") or {},
            "counts": manifest.get("counts", meta.get("counts", {}) or {}),
        })
    return rows


@router.post("/api/consolidation/{project_id}/snapshots")
async def create_snapshot(
    project_id: UUID, year: int | None = None, reason: str = "manual",
    db: AsyncSession = Depends(get_db),
current_user: User = Depends(require_project_access("edit")),
):
    """创建合并签字冻结快照（ADR-CONSOL-206 / 需求 8 / 5E.2+5E.4；批 7 任务 7.2+7.3）。

    序列化签字时刻全量合并结果 + 分片/根 hash（base64+gzip 压缩），而非旧的
    {created_at} 空壳。服务层只 flush（7.3 / ADR-CRW-007），本路由负责唯一的 commit。

    manual 诊断快照允许 partial（单分片采集失败不阻断，回执列明 failed_sources），
    只提交快照一项。

    sign/signed/lock 快照（签字冻结）在**同一事务边界**内按序写齐四项：
      ① v2 锁定快照（create_consol_snapshot）
      ② 签字记录（SignatureRecord，object_type=consol_snapshot）
      ③ operation terminal/sealed（最近成功 operation 的 result_refs.sealed 指回快照）
      ④ 合并锁定（projects.consol_lock 三字段）+ consol.lock 审计留痕
    然后单次 db.commit()。fail-closed（7.2 / R9.1）：required 分片 / readiness / artifact
    任一未满足即以 409 拒绝；门拒绝或四项任一步失败都整体 rollback，四项零落库
    （all-or-nothing）。
    """
    from app.services.consol_snapshot_service import (
        ConsolSnapshotRejected,
        _is_lock_reason,
        create_consol_snapshot,
    )
    year = await require_project_audit_year(db, project_id, year)
    sign_lock = _is_lock_reason(reason, None)
    try:
        if sign_lock:
            # 与 operation 入队及 target 推送共用项目年度锁：签字事务提交前禁止新写入穿插。
            from app.services.consol_operation_service import _request_lock
            from app.services.consol_push_service import _advisory_lock

            await _request_lock(db, project_id, year)
            await _advisory_lock(db, project_id, year)
        # 服务层只 flush（批 7 任务 7.3 / ADR-CRW-007）；commit 由本路由负责，
        # 使 snapshot + 签字记录 + operation terminal + consol_lock 落在同一事务边界。
        result = await create_consol_snapshot(
            db, project_id, year, reason, user_id=current_user.id,
        )

        if sign_lock:
            # 签字/锁定：一致事务边界内再写另外三项，任一失败整体回滚（all-or-nothing）。
            from app.services.consol_audit_helper import log_consol_action
            from app.services.consol_enhanced_service import ConsolLockService
            from app.services.consol_operation_service import seal_operation_for_signoff
            from app.services.sign_service import SignService

            # ① 签字记录（复用 SignService，只 flush）
            await SignService().sign_document(
                db,
                object_type="consol_snapshot",
                object_id=UUID(result["id"]),
                signer_id=current_user.id,
                level="level1",
                signature_data={
                    "project_id": str(project_id),
                    "year": year,
                    "reason": reason,
                    "snapshot_hash": result["hash"],
                },
            )

            # ② operation terminal / sealed（复用 batch 2 result_refs 通道，只 flush）
            sealed_operation = await seal_operation_for_signoff(
                db, project_id, year,
                snapshot_id=result["id"],
                snapshot_hash=result["hash"],
                signed_by=current_user.id,
            )
            operation_ref = dict((result.get("manifest") or {}).get("operation_ref") or {})
            sealed_ref = (
                dict((sealed_operation.result_refs or {}).get("sealed_by_project") or {}).get(
                    str(project_id)
                )
                if sealed_operation is not None
                else None
            )
            if (
                sealed_operation is None
                or str(sealed_operation.id) != str(operation_ref.get("operation_id") or "")
                or not isinstance(sealed_ref, dict)
                or str(sealed_ref.get("report_run_id") or "")
                != str(operation_ref.get("report_run_id") or "")
            ):
                raise ConsolSnapshotRejected(
                    code="operation_changed_during_signoff",
                    message="签字期间合并 operation 或正式报表运行已变化，请刷新后重试",
                    failures=[{
                        "category": "operation",
                        "code": "operation_changed_during_signoff",
                        "message": "快照引用与封存 operation/report run 不一致",
                        "detail": {"snapshot_operation_ref": operation_ref},
                    }],
                )

            # ③ 合并锁定（复用 ConsolLockService，只 flush）
            lock_before = await ConsolLockService().check_lock(db, project_id)
            lock_result = await ConsolLockService().lock_project(db, project_id, current_user.id)
            await log_consol_action(
                db,
                user_id=current_user.id,
                project_id=project_id,
                action="consol.lock",
                resource_type="project",
                resource_id=str(project_id),
                before=lock_before,
                after={**lock_result, "via": "consol.snapshot.sign", "snapshot_id": result["id"]},
            )
            result["locked_project"] = lock_result

        # 单一提交：sign/lock 的全部四项或 manual 的单项，一起落库。
        await db.commit()
        return result
    except ConsolSnapshotRejected as exc:
        # 门拒绝（7.2）：回滚使 snapshot/签字/terminal/锁定零落库。
        await db.rollback()
        raise HTTPException(
            status_code=409,
            detail={
                "code": exc.code,
                "message": exc.message,
                "failures": exc.failures,
            },
        ) from exc
    except Exception:
        # 任一步失败：整体回滚，保证 all-or-nothing（四项同生同灭）。
        await db.rollback()
        raise


async def _load_snapshot_or_404(db: AsyncSession, project_id: UUID, snapshot_id: UUID):
    """按 id 加载 ConsolSnapshot，校验归属项目，找不到返回 404。"""
    import sqlalchemy as sa
    from app.models.phase10_models import ConsolSnapshot
    stmt = sa.select(ConsolSnapshot).where(
        ConsolSnapshot.id == snapshot_id,
        ConsolSnapshot.project_id == project_id,
    )
    snap = (await db.execute(stmt)).scalar_one_or_none()
    if snap is None:
        raise HTTPException(status_code=404, detail="快照不存在")
    return snap


@router.get("/api/consolidation/{project_id}/snapshots/{snapshot_id}/restore")
async def restore_snapshot(
    project_id: UUID, snapshot_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """还原"签字时合并数" + SHA-256 完整性校验（只读，5E.3 / S8）。

    即使签字后子公司数据/抵销被改，仍能从快照反序列化还原签字时刻全量数据。
    """
    from app.services.consol_snapshot_service import restore_consol_snapshot
    snap = await _load_snapshot_or_404(db, project_id, snapshot_id)
    return restore_consol_snapshot(snap)


@router.get("/api/consolidation/{project_id}/snapshots/{snapshot_id}/compare")
async def compare_snapshot(
    project_id: UUID, snapshot_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """对比"签字时合并数" vs 当前实时合并数，逐科目展示差异（只读，5E.3）。"""
    from app.services.consol_snapshot_service import compare_snapshot_to_current
    snap = await _load_snapshot_or_404(db, project_id, snapshot_id)
    return await compare_snapshot_to_current(db, snap)


@router.get("/api/consolidation/{project_id}/snapshots/{snapshot_id}/download")
async def download_snapshot(
    project_id: UUID, snapshot_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """下载签字快照的还原后 JSON（只读，批 7 任务 7.4）。

    复用 :func:`restore_consol_snapshot`（解压 + SHA-256 校验），把还原后的全量
    合并数据 + 完整性结果序列化成 UTF-8 JSON 附件返回。浏览器原生下载带不上
    Bearer 头，故前端走 authed 下载助手（downloadFile）；此处只负责生成文件内容
    与 Content-Disposition。不重建服务，不触发任何重算。
    """
    import json

    from app.services.consol_snapshot_service import restore_consol_snapshot

    snap = await _load_snapshot_or_404(db, project_id, snapshot_id)
    restored = restore_consol_snapshot(snap)
    payload = {
        "snapshot_id": str(snap.id),
        "project_id": str(project_id),
        "year": snap.year,
        "trigger_reason": snap.trigger_reason,
        "created_at": snap.created_at.isoformat() if snap.created_at else None,
        "hash": restored.get("hash"),
        "hash_valid": restored.get("hash_valid", False),
        "locked": restored.get("locked", False),
        "manifest": restored.get("manifest"),
        "shard_mismatches": restored.get("shard_mismatches"),
        "data": restored.get("data"),
    }
    body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    file_name = f"consol-snapshot-{snap.year}-{str(snap.id)[:8]}.json"
    return Response(
        content=body,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{file_name}"'},
    )


# ── 底稿推荐 (Task 17.1) ─────────────────────────────────

@router.post("/api/projects/{project_id}/ai/recommend-workpapers")
async def recommend_workpapers(project_id: UUID, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """LLM 推荐底稿优先级 — 基于风险评估和项目进度"""
    try:
        from app.services.llm_client import chat_completion
        from sqlalchemy import text
        import json

        # 获取项目底稿概况（wp_code 在 wp_index，经 wp_index_id 关联）
        result = await db.execute(text("""
            SELECT i.wp_code, wp.status, wp.review_status,
                   (wp.parsed_data->>'audited_amount')::numeric as amount
            FROM working_paper wp
            JOIN wp_index i ON i.id = wp.wp_index_id
            WHERE wp.project_id = :pid AND wp.is_deleted = false
            ORDER BY (wp.parsed_data->>'audited_amount')::numeric DESC NULLS LAST
            LIMIT 20
        """), {"pid": str(project_id)})
        wps = result.fetchall()

        if not wps:
            return {"recommendations": [], "message": "无底稿数据"}

        wp_summary = "\n".join([f"{r[0]}: 状态={r[1]}, 金额={r[3]}" for r in wps])
        prompt = f"""你是审计项目经理，请根据以下底稿列表推荐优先复核顺序（高风险优先）：
{wp_summary}
返回 JSON 数组，每项含 wp_code 和 priority(high/medium/low) 和 reason。"""

        # 旧实现把提示词字符串当 messages 传入，每次构造请求即抛错 ⇒ 恒走金额排序降级。
        response = await chat_completion([{"role": "user", "content": prompt}])
        if response and not response.startswith("[LLM"):
            text_r = response.strip()
            if text_r.startswith("```"):
                text_r = text_r.split("```")[1]
                if text_r.startswith("json"):
                    text_r = text_r[4:]
            recs = json.loads(text_r)
            if isinstance(recs, list):
                return {"recommendations": recs[:10], "ai_generated": True}
    except Exception:
        pass

    # 降级：按金额排序
    return {
        "recommendations": [
            {"wp_code": r[0], "priority": "high" if i < 3 else "medium", "reason": f"金额 {r[3] or 0:,.0f}"}
            for i, r in enumerate(wps[:10])
        ] if 'wps' in dir() else [],
        "ai_generated": False,
    }


# ── 年度差异报告 (Task 19.1) ──────────────────────────────

@router.post("/api/projects/{project_id}/ai/annual-diff-report")
async def annual_diff_report(project_id: UUID, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """年度差异分析报告 — 对比当年与上年试算表"""
    try:
        from sqlalchemy import text
        result = await db.execute(text("""
            SELECT t1.standard_account_code,
                   t1.audited_amount as current_amount,
                   t2.audited_amount as prior_amount,
                   t1.audited_amount - COALESCE(t2.audited_amount, 0) as change_amount,
                   CASE WHEN COALESCE(t2.audited_amount, 0) != 0
                        THEN (t1.audited_amount - t2.audited_amount) / ABS(t2.audited_amount) * 100
                        ELSE NULL END as change_rate
            FROM trial_balance t1
            LEFT JOIN trial_balance t2 ON t2.project_id = t1.project_id
                AND t2.standard_account_code = t1.standard_account_code
                AND t2.year = t1.year - 1
                AND t2.is_deleted = false
            WHERE t1.project_id = :pid AND t1.is_deleted = false
            ORDER BY ABS(t1.audited_amount - COALESCE(t2.audited_amount, 0)) DESC
            LIMIT 20
        """), {"pid": str(project_id)})
        rows = result.fetchall()

        significant = [
            {
                "account_code": r[0],
                "current_amount": float(r[1] or 0),
                "prior_amount": float(r[2] or 0),
                "change_amount": float(r[3] or 0),
                "change_rate": round(float(r[4]), 1) if r[4] else None,
            }
            for r in rows if abs(float(r[3] or 0)) > 0.01
        ]

        return {
            "project_id": str(project_id),
            "report": "年度差异分析报告",
            "generated_at": str(datetime.now(timezone.utc)) if 'datetime' in dir() else None,
            "significant_changes": significant,
            "total_accounts": len(significant),
        }
    except Exception as e:
        return {
            "project_id": str(project_id),
            "report": "年度差异分析报告",
            "significant_changes": [],
            "error": str(e)[:200],
        }


# ── 附件智能分类 (Task 20.1) ──────────────────────────────

class ClassifyAttachmentRequest(BaseModel):
    attachment_id: str
    file_name: str


@router.post("/api/projects/{project_id}/attachments/classify")
async def classify_attachment(
    project_id: UUID, req: ClassifyAttachmentRequest,
    db: AsyncSession = Depends(get_db),
current_user: User = Depends(get_current_user),
):
    """附件智能分类（stub）"""
    # 简单规则分类
    name = req.file_name.lower()
    if "合同" in name or "contract" in name:
        category = "contract"
    elif "发票" in name or "invoice" in name:
        category = "invoice"
    elif "对账" in name or "reconciliation" in name:
        category = "reconciliation"
    elif "函证" in name or "confirmation" in name:
        category = "confirmation"
    else:
        category = "other"
    return {"attachment_id": req.attachment_id, "category": category, "confidence": 0.8}


# ── 排版模板 (Task 21.1) ─────────────────────────────────

@router.get("/api/report-format-templates")
async def list_format_templates(db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    import sqlalchemy as sa
    from app.models.phase10_models import ReportFormatTemplate
    stmt = (
        sa.select(ReportFormatTemplate)
        .where(ReportFormatTemplate.is_deleted == sa.false())
        .order_by(ReportFormatTemplate.created_at.desc())
    )
    result = await db.execute(stmt)
    return [
        {
            "id": str(t.id), "template_name": t.template_name,
            "template_type": t.template_type, "config": t.config,
            "version": t.version, "is_default": t.is_default,
        }
        for t in result.scalars().all()
    ]


@router.post("/api/report-format-templates")
async def create_format_template(
    req: dict[str, Any], db: AsyncSession = Depends(get_db),
current_user: User = Depends(get_current_user),
):
    from app.models.phase10_models import ReportFormatTemplate
    tpl = ReportFormatTemplate(
        template_name=req.get("template_name", "新模板"),
        template_type=req.get("template_type", "standard"),
        config=req.get("config", {}),
    )
    db.add(tpl)
    await db.commit()
    return {"id": str(tpl.id), "template_name": tpl.template_name}

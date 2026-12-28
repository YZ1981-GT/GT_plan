"""公式推送端点（公式管理「公式推送」面板）。

spec: chain-closure-phase2-formula-push-engine · design §九 · 任务 12 · 需求 1.1 / 1.4 / 2.3

| 方法 | 路径 | 权限 | 作用 |
|---|---|---|---|
| GET  | /rules?wp_code=E1        | readonly | 规则清单 |
| GET  | /active-job              | readonly | 本人进行中的推送任务（页面刷新后恢复进度） |
| POST | /run                     | edit     | 立即推送（dry_run 试跑，事务回滚） |
| GET  | /latest?year=            | readonly | 最近一次运行 + 状态计数 |
| GET  | /states?year=&state=     | readonly | 目标级状态（当前值 / 公式值 / 差异） |
| POST | /states/adopt            | edit     | 采用公式值 |
| POST | /states/lock             | edit     | 锁定 / 解锁 |

权限依赖一律 ``require_project_access``（项目维度，不只校验登录）；无权 403 由 TestClient 真请求守卫。
"""
from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.deps import get_current_user, require_project_access
from app.models.core import User
from app.models.formula_push_models import PUSH_STATES
from app.services.formula_push import engine, panel
from app.services.formula_push.bindings import supported_wp_codes, watched_prefixes

router = APIRouter(prefix="/api/projects/{project_id}/formula-push", tags=["formula-push"])


class RunBody(BaseModel):
    year: int = Field(..., ge=2000, le=2100)
    dry_run: bool = False
    wp_codes: list[str] | None = Field(None, max_length=50)
    # 相同用户操作的网络重试需复用此 id；缺省时后端生成一次性 id，避免以后同选项导出旧运行。
    operation_id: str | None = Field(None, max_length=100)
    # 兼容旧 API 客户端的同步写入；平台 UI 写入路径固定传 true，走 durable worker。
    async_mode: bool = False


class AdoptBody(BaseModel):
    year: int = Field(..., ge=2000, le=2100)
    addr_ids: list[str] = Field(..., min_length=1, max_length=500)


class LockBody(AdoptBody):
    locked: bool


class PurgeOrphanBody(BaseModel):
    year: int = Field(..., ge=2000, le=2100)
    confirm: bool = False
    recalc: bool = True


def _rule_view(rule) -> dict[str, Any]:
    target = rule.target
    return {
        "rule_id": rule.rule_id,
        "wp_code": rule.wp_code,
        "stage": rule.stage,
        "policy": rule.policy,
        "triggers": list(rule.triggers),
        "description": rule.description,
        "formula": rule.source.display_formula,
        "source_kind": rule.source.kind,
        "target": {
            "domain": target.domain,
            "sheet_code": target.sheet_code,
            "item_id": target.item_id,
            "fields": list(target.fields),
            "table": target.table,
            "sections": target.sections,
        },
    }


def _bad_request(exc: engine.PushActionError) -> HTTPException:
    return HTTPException(status_code=400, detail=str(exc))


def _durable_operation_key(operation_id: str | None) -> str:
    """有客户端 id 时重试同一 job；缺失时创建新用户操作，避免永久复用旧推送。"""
    from app.services import platform_job_service as jobs

    raw = (operation_id or "").strip() or uuid4().hex
    return f"formula:{jobs.canonical_hash({'operation_id': raw})}"


@router.get("/bindings")
async def list_bindings(
    project_id: UUID,
    current_user: User = Depends(require_project_access("readonly")),
):
    """返回公式推送 binding 接入清单；清单本身不依赖项目数据。"""
    codes = supported_wp_codes()
    prefixes = watched_prefixes()
    return {
        "supported_wp_codes": list(codes),
        "bindings": [
            {"wp_code": code, "account_prefixes": list(prefixes.get(code, ())) }
            for code in codes
        ],
    }


@router.get("/rules")
async def list_rules(
    project_id: UUID,
    wp_code: str | None = Query(None, max_length=16),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """本项目有效规则（含已停用 / 失效的）：每条带层级与可用操作（spec formula-governance-coverage-closure R2.8）。

    ``formula`` 是本项目实际推送的来源公式（改写过即改写后的），``preset_formula`` 是规则清单原文。
    """
    from app.services.formula_settings.effective import effective_slots
    from app.services.formula_settings.push_settings import effective_push_rules, rule_actions

    slots = await effective_slots(db, "push", project_id)
    rules, issues = await effective_push_rules(db, project_id, slots=slots)
    reasons = dict(issues)
    picked = [r for r in rules if wp_code is None or r.wp_code == wp_code]
    return {
        "supported_wp_codes": list(supported_wp_codes()),
        "rules": [{**_rule_view(r), **rule_actions(r, slots.get(r.rule_id)), "status": r.status,
                   "issue": reasons.get(r.rule_id)} for r in picked],
    }


@router.get("/active-job")
async def active_push_job(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """本人在本项目进行中的公式推送任务（排队 / 执行中 / 等待重试）；没有时 ``job`` 为 null。

    页面刷新、离开再回来时据此恢复「刷新全部公式」进度条（任务本身在后台 worker 里跑，不随页面结束）。
    """
    from app.services import platform_job_service as jobs
    from app.services.formula_push.durable_job_executor import OPERATION

    snapshot = await jobs.get_active_job_snapshot(
        db, project_id=project_id, actor_id=current_user.id, operation=OPERATION,
    )
    return {"job": snapshot}


@router.post("/run")
async def run_push(
    project_id: UUID,
    body: RunBody,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("edit")),
):
    """试跑同步返回明细；实际写入提交 durable job，避免公式推送占住 Web 请求。"""
    if body.wp_codes is not None:
        cleaned = list(dict.fromkeys(c.strip() for c in body.wp_codes if c and c.strip()))
        if not cleaned:
            raise HTTPException(status_code=400, detail="wp_codes 不能为空列表（省略该参数表示全量推送）")
        body.wp_codes = cleaned

    # dry run 以及旧客户端同步写入：面板需要立刻展示逐项结果，保持兼容接口。
    if body.dry_run or not body.async_mode:
        if not body.dry_run:  # 试跑不写库；实际推送前补齐打开底稿时才归集的空明细
            from app.services.formula_push.bindings import supported_wp_codes
            from app.services.workpaper_detail_auto_seed import seed_empty_details

            await seed_empty_details(
                db, project_id, set(body.wp_codes or supported_wp_codes()), year=body.year,
            )
        try:
            result = await engine.run_and_commit(
                db, project_id=project_id, year=body.year, trigger=engine.MANUAL,
                triggered_by=current_user.id, dry_run=body.dry_run,
                codes=body.wp_codes,
            )
        except engine.PushActionError as exc:
            raise _bad_request(exc) from exc
        return {
            **result.summary(),
            "items": [i.as_dict() for i in result.items],
            "orphan_push_states": await panel.orphan_state_count(
                db, project_id=project_id, year=body.year,
            ),
        }

    from app.services import platform_job_service as jobs
    from app.services.formula_push.durable_job_executor import OPERATION

    try:
        job, _created = await jobs.create_or_get_job(
            db,
            operation=OPERATION,
            project_id=project_id,
            actor_id=current_user.id,
            idempotency_key=_durable_operation_key(body.operation_id),
            payload_ref={"year": body.year, "wp_codes": body.wp_codes},
            progress_total=1,
        )
        await db.commit()
    except jobs.PlatformJobConflict as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {
        "accepted": True,
        "job_id": str(job.id),
        "status": job.status,
        "project_id": str(project_id),
        "year": body.year,
    }


@router.get("/latest")
async def latest(
    project_id: UUID,
    year: int = Query(..., ge=2000, le=2100),
    wp_code: str | None = Query(None, max_length=16),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    run = await panel.latest_run(db, project_id=project_id, year=year, wp_code=wp_code)
    return {
        "run": panel.run_view(run, wp_code=wp_code),
        "state_counts": await panel.state_counts(db, project_id=project_id, year=year, wp_code=wp_code),
        # 规则已不存在、格里还留着推送值的附注单元格（R10）：只报数，清理走修复脚本
        "orphan_push_states": await panel.orphan_state_count(db, project_id=project_id, year=year),
    }


@router.get("/states")
async def states(
    project_id: UUID,
    year: int = Query(..., ge=2000, le=2100),
    state: str | None = Query(None),
    wp_code: str | None = Query(None, max_length=16),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    if state is not None and state not in PUSH_STATES:
        raise HTTPException(status_code=400, detail=f"未知状态 {state}（可选：{'、'.join(PUSH_STATES)}）")
    rows = await panel.list_states(db, project_id=project_id, year=year, state=state, wp_code=wp_code)
    return {"states": [panel.state_view(r, allowed_project_ids={project_id}) for r in rows]}


@router.post("/states/adopt")
async def adopt(
    project_id: UUID,
    body: AdoptBody,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("edit")),
):
    try:
        result = await panel.adopt(
            db, project_id=project_id, year=body.year, addr_ids=body.addr_ids, user_id=current_user.id,
        )
    except engine.PushActionError as exc:
        raise _bad_request(exc) from exc
    wanted = set(body.addr_ids)
    return {**result.summary(), "items": [i.as_dict() for i in result.items if i.addr_id in wanted]}


@router.post("/states/lock")
async def lock(
    project_id: UUID,
    body: LockBody,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("edit")),
):
    try:
        rows = await panel.set_locked(
            db, project_id=project_id, year=body.year, addr_ids=body.addr_ids,
            locked=body.locked, user_id=current_user.id,
        )
        await db.commit()
    except engine.PushActionError as exc:
        await db.rollback()
        raise _bad_request(exc) from exc
    return {"states": [panel.state_view(r, allowed_project_ids={project_id}) for r in rows]}


# ── 运行历史与逐项明细（按 run 批次筛选 skip/failed）──────────────


@router.post("/orphan-states/purge")
async def purge_orphan_states(
    project_id: UUID,
    body: PurgeOrphanBody,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("edit")),
):
    """清理规则已不存在的附注推送状态行（原先只能跑运维脚本）。

    confirm=false 只预览；confirm=true 删除状态行，并按 recalc 重跑受影响章节的附注公式。
    只清理本项目本年度，不会动其他项目；每章重算失败不影响其他章节。
    """
    from app.services.formula_push.orphan_states import list_orphans
    from app.services.note_formula_generator import execute_note_formulas

    orphans = await list_orphans(db, project_id=project_id, year=body.year)
    sections = sorted({o.note_section for o in orphans if o.note_section})
    preview = {
        "count": len(orphans),
        "sections": sections,
        "items": [o.to_dict() for o in orphans[:200]],
    }
    if not body.confirm:
        return {"deleted": 0, "recalculated": 0, "preview": preview, "dry_run": True}
    if not orphans:
        return {"deleted": 0, "recalculated": 0, "preview": preview, "dry_run": False}

    deleted = 0
    for orphan in orphans:
        deleted += (await db.execute(
            sa.text("DELETE FROM formula_push_state WHERE project_id = CAST(:pid AS uuid) "
                    "AND year = :yr AND addr_id = :addr"),
            {"pid": orphan.project_id, "yr": orphan.year, "addr": orphan.addr_id},
        )).rowcount or 0
    await db.commit()

    updated = 0
    failed_sections: list[str] = []
    if body.recalc:
        for section in sections:
            try:
                result = await execute_note_formulas(db, project_id, body.year, section)
                await db.commit()
                updated += int((result or {}).get("updated") or 0)
            except Exception:  # noqa: BLE001 —— 单章失败不拖垮其余章节
                await db.rollback()
                failed_sections.append(section)
    return {
        "deleted": deleted,
        "recalculated": updated,
        "failed_sections": failed_sections,
        "preview": preview,
        "dry_run": False,
    }


@router.get("/runs")
async def list_runs(
    project_id: UUID,
    year: int = Query(..., ge=2000, le=2100),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """返回公式推送运行历史列表（最近优先）。"""
    runs = await panel.list_runs(db, project_id=project_id, year=year, limit=limit, offset=offset)
    return {
        "runs": [panel.run_view(r) for r in runs],
        "total": await panel.count_runs(db, project_id=project_id, year=year),
    }


@router.get("/runs/{run_id}/items")
async def run_items(
    project_id: UUID,
    run_id: UUID,
    outcome: str | None = Query(None, description="过滤 outcome: written/unchanged/kept/skipped/conflict/failed"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """按 run_id 返回逐项推送明细，可按 outcome 筛选 skip/failed 等。"""
    run = await panel.get_run(db, project_id=project_id, run_id=run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="运行记录不存在或不属于该项目")
    items = (run.detail or {}).get("items", [])
    if outcome:
        items = [i for i in items if isinstance(i, dict) and i.get("outcome") == outcome]
    return {
        "run_id": str(run.id),
        "status": run.status,
        "items": items,
        "total": len(items),
    }

# ── 全局覆盖率端点（静态数据，登录即可） ─────────────────────────────────────
# spec: formula-management-ux-improvements · B 批；口径修正见 formula-settings-wiring-closure R3.3
global_router = APIRouter(prefix="/api/formula-push", tags=["formula-push"])


@global_router.get("/coverage")
async def push_coverage(_user: User = Depends(get_current_user)):
    """推送覆盖率：分母 = 编码表 D~N 带科目码的主编码（剔除判为不适用的），分子 = 已登记推送的主编码。"""
    from app.services.formula_push.coverage import load_coverage

    return load_coverage()

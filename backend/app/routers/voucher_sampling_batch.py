"""项目级一键抽凭。

GET  /api/projects/{pid}/sampling/batch-targets  — 本项目已生成、且能写入凭证检查表的科目
POST /api/projects/{pid}/sampling/batch-run      — 对选中的一张底稿抽凭并刷新检查表
"""

from __future__ import annotations

import json
import logging
from decimal import Decimal
from typing import Literal
from uuid import UUID

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.deps import assert_project_permission, authorize_wp_edit, get_current_user
from app.services import platform_job_service as jobs, voucher_sampling_jobs as sampling_jobs
from app.models.audit_platform_models import AccountMapping, TbLedger, TrialBalance
from app.models.core import User
from app.routers.cutoff_sampling import CutoffFillRequest, stage_cutoff_fill
from app.routers.voucher_sampling import VoucherExtractRequest, voucher_extract
from app.services.checklist_response_writer import ChecklistResponseWriter
from app.services.dataset_query import get_active_dataset_id_or_none
from app.services.project_audit_phase import load_project_audit_phase, project_phase
from app.services.sampling_final_population import load_phase_contexts
from app.services import voucher_sampling_batch_methodology as batch_methodology
from app.services import voucher_sampling_batch_plan as batch_plan
from app.services.voucher_sampling_batch_plan import PreviewRef, PreviewStale
from app.services.voucher_sampling_cutoff_params import write_cutoff_params
from app.services.voucher_sampling_plan import SamplingPlan, make_extract
from app.services.voucher_sampling_rules import declared_kind, load_rules
from app.services.version_trail_service import VersionTrailService
from app.services.voucher_sampling_batch import (
    attach_population_trace,
    catalog_rows,
    merge_sheet_rows,
    needs_post_pass,
    plan_indexed_writes,
    population_diagnosis,
    population_mode_summary,
    target_by_item,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/projects/{pid}/sampling", tags=["sampling"])


async def _project_codes(db: AsyncSession, pid: UUID, year: int | None, wp_code: str) -> list[str]:
    """静态映射没有科目时，按页面同一口径从本项目报表行映射取（目前只有 I 类，如 I5）。"""
    from types import SimpleNamespace

    from app.services.four_table.i_cycle_accounts import I_CYCLE_SEGMENTS, resolve_i_cycle_accounts

    if wp_code not in I_CYCLE_SEGMENTS:
        return []
    try:
        async with db.begin_nested():
            accounts = await resolve_i_cycle_accounts(SimpleNamespace(db=db, project_id=pid, year=year), wp_code)
    except Exception:  # noqa: BLE001 — 解析失败按没有科目处理，界面显示「未配置科目」
        logger.warning("一键抽凭按项目解析科目失败 project=%s wp=%s", pid, wp_code, exc_info=True)
        return []
    return list(accounts.gross_standard or accounts.gross)


async def _active_ledger_where(db: AsyncSession, pid: UUID, year: int):
    """当前生效账套的序时账条件；与抽样查询同一 active dataset 口径。"""
    active_id = None
    try:
        async with db.begin_nested():
            active_id = await get_active_dataset_id_or_none(db, pid, year)
    except Exception:  # noqa: BLE001 — 测试库可能没有 ledger_datasets，退化为未删口径
        logger.warning("一键抽凭读取 active 账套失败 project=%s year=%s", pid, year, exc_info=True)
    conditions = [
        TbLedger.project_id == pid,
        TbLedger.year == year,
        TbLedger.is_deleted == sa.false(),
    ]
    if active_id is not None:
        conditions.append(TbLedger.dataset_id == active_id)
    return sa.and_(*conditions)


async def _project_has_ledger(db: AsyncSession, pid: UUID, year: int) -> bool | None:
    """项目本级有效序时账是否存在；取不到（测试库缺表等）返回 None 表示未知。"""
    try:
        async with db.begin_nested():
            where = await _active_ledger_where(db, pid, year)
            row = (await db.execute(
                sa.select(sa.literal(1)).select_from(TbLedger.__table__).where(where).limit(1)
            )).first()
            return row is not None
    except Exception:  # noqa: BLE001
        logger.debug("一键抽凭探测项目序时账失败 project=%s year=%s", pid, year, exc_info=True)
        return None


async def _trial_balance_has_balance(
    db: AsyncSession, pid: UUID, year: int, codes: list[str],
) -> bool | None:
    """试算表该科目是否有余额/调整；取不到返回 None 表示未知。"""
    if not codes:
        return False
    try:
        async with db.begin_nested():
            rows = (await db.execute(
                sa.select(
                    TrialBalance.unadjusted_amount, TrialBalance.aje_adjustment,
                    TrialBalance.rje_adjustment, TrialBalance.audited_amount,
                ).where(
                    TrialBalance.project_id == pid,
                    TrialBalance.year == year,
                    TrialBalance.is_deleted == sa.false(),
                    sa.or_(*[TrialBalance.standard_account_code.like(f"{code}%") for code in codes]),
                )
            )).all()
        for row in rows:
            if any(v is not None and Decimal(str(v)) != 0 for v in row):
                return True
        return False
    except Exception:  # noqa: BLE001 — 测试库缺表等，按未知处理
        logger.debug("一键抽凭探测试算表余额失败 project=%s year=%s codes=%s", pid, year, codes, exc_info=True)
        return None


async def _mapped_standard_codes(db: AsyncSession, pid: UUID) -> set[str] | None:
    """本项目科目映射里出现过的标准科目编码；取不到（旧测试库）返回 None 表示未知，不误判未映射。"""
    try:
        async with db.begin_nested():
            rows = (await db.execute(
                sa.select(AccountMapping.standard_account_code)
                .where(AccountMapping.project_id == pid, AccountMapping.is_deleted == sa.false())
                .distinct()
            )).scalars().all()
        return {str(code) for code in rows if code}
    except Exception:  # noqa: BLE001
        logger.warning("一键抽凭读取科目映射失败 project=%s", pid, exc_info=True)
        return None


def _codes_have_mapping(standard_codes: list[str], mapped_codes: set[str] | None) -> bool:
    if mapped_codes is None:
        return True
    return any(
        mapped.startswith(code)
        for code in standard_codes
        for mapped in mapped_codes
    )


async def _ledger_has_code_rows(db: AsyncSession, pid: UUID, year: int, codes: list[str]) -> bool | None:
    if not codes:
        return False
    try:
        async with db.begin_nested():
            where = await _active_ledger_where(db, pid, year)
            prefixes = [TbLedger.account_code.like(f"{code}%") for code in codes]
            row = (await db.execute(
                sa.select(sa.literal(1)).select_from(TbLedger.__table__)
                .where(where, sa.or_(*prefixes)).limit(1)
            )).first()
            return row is not None
    except Exception:  # noqa: BLE001
        logger.debug("一键抽凭探测科目账行失败 project=%s year=%s codes=%s", pid, year, codes, exc_info=True)
        return None


async def _diagnose_empty_population(
    db: AsyncSession,
    *,
    pid: UUID,
    year: int,
    wp_code: str,
    wp_id: UUID | None,
    account_codes: list[str],
    population_count: int,
    has_ledger: bool | None = None,
    mapped_codes: set[str] | None = None,
) -> dict:
    """空抽时判定四种原因里的哪一种：无本级账优先，其次未映射，最后才是筛选后为零。"""
    if has_ledger is None:
        has_ledger = await _project_has_ledger(db, pid, year)

    def build(status: str) -> dict:
        return population_diagnosis(
            status, project_id=pid, year=year, wp_code=wp_code, wp_id=wp_id,
            account_codes=account_codes, population_count=population_count,
        )

    if has_ledger is False:
        return build("no_ledger")
    if not account_codes:
        return build("unmapped")
    if mapped_codes is None:
        mapped_codes = await _mapped_standard_codes(db, pid)
    ledger_rows = await _ledger_has_code_rows(db, pid, year, account_codes)
    mapped = _codes_have_mapping(account_codes, mapped_codes)
    if ledger_rows is False:
        if await _trial_balance_has_balance(db, pid, year, account_codes) is False:
            return build("no_balance")
        return build("unmapped" if not mapped else "no_ledger_rows")
    return build("unmapped" if not mapped else "filtered_zero")


def _diagnosis_fields(diagnosis: dict) -> dict:
    """列表/预检/写入共用的四态字段；reason_detail 单独放原因文字，避免覆盖操作结果 message。"""
    return {
        "population_status": diagnosis["population_status"],
        "population_status_label": diagnosis["population_status_label"],
        "reason_code": diagnosis["reason_code"],
        "actions": diagnosis["actions"],
        "population_reason": diagnosis["message"],
    }


async def _read_anchors(db: AsyncSession, spec, wp_id: UUID) -> list | None:
    """按已有行抽凭的锚点行（K3-5 / K3-6）；没有或不是数组返回 None。"""
    if not spec.anchor_item:
        return None
    row = (await db.execute(
        sa.text("SELECT remark FROM checklist_responses WHERE wp_id = :wp AND item_id = :item LIMIT 1"),
        {"wp": str(wp_id), "item": spec.anchor_item},
    )).first()
    if row is None or not row[0]:
        return None
    try:
        parsed = json.loads(row[0])
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, list) else None


class BatchRunRequest(BaseModel):
    item_id: str
    wp_id: UUID | None = None
    write_mode: Literal["append", "replace"] = "append"
    expected_replaced: int | None = Field(default=None, ge=0)
    sampling_method: Literal["random", "mus"] = "random"
    sample_size: int = Field(default=5, ge=1, le=30)
    random_seed: int | None = None
    final_population_mode: Literal["remaining", "full_minus_interim"] | None = None
    plan: SamplingPlan | None = None  # 不带 = 统一笔数（现有行为）；带 = 按科目规则 / 逐表自定义
    preview_ref: PreviewRef | None = None  # 只由确认接口填：按预检样本写入（ADR-10）


@router.get("/batch-targets")
async def list_batch_targets(
    pid: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """只列出本项目已经生成的底稿。没有科目编码的行不能抽。"""
    await assert_project_permission(db, current_user, pid, 'readonly')
    latest_job = await sampling_jobs.latest(db, pid, current_user.id)
    rows = (await db.execute(
        sa.text("""
            SELECT DISTINCT ON (wi.wp_code)
                   wp.id::text AS wp_id, wi.wp_code, wi.wp_name
            FROM working_paper wp
            JOIN wp_index wi ON wi.id = wp.wp_index_id
            WHERE wp.project_id = :pid
              AND COALESCE(wp.is_deleted, false) = false
            ORDER BY wi.wp_code, wp.updated_at DESC NULLS LAST
        """),
        {"pid": str(pid)},
    )).mappings().all()
    by_code = {row["wp_code"]: row for row in rows}
    state = await load_project_audit_phase(db, pid)
    year = state.audit_year
    has_ledger = await _project_has_ledger(db, pid, int(year)) if year is not None else False
    mapped_codes = await _mapped_standard_codes(db, pid) if has_ledger is not False else None
    ledger_code_cache: dict[tuple[str, tuple[str, ...]], bool | None] = {}
    dynamic: dict[str, list[str]] = {}
    rules = load_rules()
    previous_plans = await batch_plan.last_plans(db, pid)
    post_cache: dict = {}
    from app.services.sheet_trim_state import try_load_sheet_trim_state

    trim_state = await try_load_sheet_trim_state(db, pid)  # 读不到按未裁剪（只影响默认可选）
    targets = []
    for spec in catalog_rows():
        found = by_code.get(spec["wp_code"])
        if found is None:
            continue
        codes = list(spec["account_codes"])
        if not codes:
            if spec["wp_code"] not in dynamic:
                dynamic[spec["wp_code"]] = await _project_codes(db, pid, year, spec["wp_code"])
            codes = dynamic[spec["wp_code"]]
        wp_id = found["wp_id"]
        status = ""
        if has_ledger is False:
            status = "no_ledger"
        elif not codes:
            status = "unmapped"
        else:
            key = (spec["wp_code"], tuple(codes))
            if key not in ledger_code_cache:
                ledger_code_cache[key] = await _ledger_has_code_rows(db, pid, int(year), codes)
            ledger_has_rows = ledger_code_cache[key]
            mapped = _codes_have_mapping(codes, mapped_codes)
            if ledger_has_rows is False:
                if await _trial_balance_has_balance(db, pid, int(year), codes) is False:
                    status = "no_balance"
                else:
                    status = "unmapped" if not mapped else "no_ledger_rows"
            elif not mapped:
                status = "unmapped"
            else:
                status = "pending_precheck"
        target = target_by_item(spec["item_id"])
        extras = await batch_plan.target_plan_extras(
            db, pid, year, target, wp_id, period_end=getattr(state, "audit_period_end", None), post_cache=post_cache)
        if status == "pending_precheck" and (extras["post_data"] or {}).get("status") == "no_post_ledger":
            status = "no_post_ledger"  # R3.4：期后表 / 截止期后段没有期后分录，不列为可抽
        diagnosis = population_diagnosis(
            status, project_id=pid, year=year, wp_code=spec["wp_code"],
            wp_id=wp_id, account_codes=codes,
        )
        # 页签已裁剪（C 类一键裁剪或程序行粗裁）⇒ 不可勾选，显示原因（spec trim-refresh-sampling-defect-closure R2.1）
        trim_reason = trim_state.reason(spec["trim_key"]) if trim_state is not None and spec["trim_key"] else None
        targets.append({
            **spec,
            "account_codes": codes,
            "sheet_name": spec["sheet_name"],
            "wp_id": wp_id,
            "wp_name": found["wp_name"] or spec["wp_name"],
            "trimmed": bool(trim_reason),
            "trim_reason": trim_reason,
            "ready": status == "pending_precheck" and not trim_reason,
            **diagnosis,
            **batch_plan.target_rule_fields(target, rules),
            "last_plan": previous_plans.get((str(wp_id), spec["item_id"])),
            **extras,
        })
    contexts = {}
    if state.phase == "final" and targets:
        contexts = await load_phase_contexts(
            db, project_id=pid, workpaper_ids={UUID(row['wp_id']) for row in targets}, state=state, year=year,
        )
    for row in targets:
        ctx = contexts.get(UUID(row['wp_id']))
        row["requires_final_population_mode"] = bool(ctx and ctx.requires_mode)
    # 打开弹窗即提示有没有实际执行的重要性（关键项目阈值），不必等预检（spec trim-refresh-sampling-defect-closure R7）
    from app.services.voucher_sampling_plan import performance_materiality

    pm = await performance_materiality(db, pid, int(year)) if year is not None else None
    return {
        "targets": targets,
        "materiality": {"performance": float(pm) if pm is not None else None},
        "latest_job": jobs.job_snapshot(latest_job) if latest_job else None,
        "population_mode": population_mode_summary(list(contexts.values())),
        "rules": {"version": rules["version"], "size_table": rules["defaults"]["size_table"],
                  "full_check_max": rules["defaults"]["full_check_max"]},
        "note": "按各科目自己的抽凭表写入。核对项保持未测，不自动下审计结论。已核对或已填支持性文件的行会保留。",
    }


class BatchJobRequest(BaseModel):
    operation_id: UUID
    preview: bool = False
    plan: SamplingPlan | None = None  # 全批共用；表上自带 plan 的以表为准（逐表自定义）
    targets: list[BatchRunRequest] = Field(min_length=1, max_length=200)


def _check_target(target: BatchRunRequest, *, preview: bool) -> None:
    if target_by_item(target.item_id) is None:
        raise HTTPException(400, '抽凭表不在一键抽凭范围内')
    if target.preview_ref is not None:
        raise HTTPException(400, '按预检样本写入只能经「确认写入」提交')
    if preview and (target.wp_id is None or target.random_seed is None):
        raise HTTPException(400, '预检需要指定底稿和随机种子')
    if not preview and target.write_mode == 'replace':
        raise HTTPException(409, '重抽需要先预检并确认替换数量')


@router.post('/batch-jobs', status_code=202)
async def submit_batch(pid: UUID, body: BatchJobRequest, db: AsyncSession = Depends(get_db),
                       current_user: User = Depends(get_current_user)):
    if len({t.item_id for t in body.targets}) != len(body.targets):
        raise HTTPException(400, '抽凭表不能重复')
    for target in body.targets:
        _check_target(target, preview=body.preview)
    if len({t.write_mode for t in body.targets}) != 1:
        raise HTTPException(400, '同一批次不能混用追加和重抽')
    targets = [t if t.plan is not None or body.plan is None else t.model_copy(update={'plan': body.plan})
               for t in body.targets]
    return await sampling_jobs.enqueue(db, pid, current_user, str(body.operation_id),
                                       [t.model_dump(mode='json') for t in targets], preview=body.preview)


class RepreviewRequest(BaseModel):
    operation_id: UUID
    target: BatchRunRequest


@router.post('/batch-jobs/{job_id}/repreview', status_code=202)
async def repreview_target(pid: UUID, job_id: UUID, body: RepreviewRequest, db: AsyncSession = Depends(get_db),
                           current_user: User = Depends(get_current_user)):
    """改了一张表的参数只重新预检这一张（ADR-11）：新预检任务带上其他表的原结果，只跑这张。"""
    from app.routers.platform_jobs import _owned_job

    await assert_project_permission(db, current_user, pid, 'edit')
    job = await _owned_job(db, pid, current_user, job_id, for_update=True)
    if job.operation != sampling_jobs.PREVIEW or job.status not in ('succeeded', 'failed'):
        raise HTTPException(409, '只能在已结束的预检上重新预检单张表')
    _check_target(body.target, preview=True)
    targets = list(job.payload_ref['targets'])
    index = next((i for i, t in enumerate(targets) if t['item_id'] == body.target.item_id), None)
    if index is None:
        raise HTTPException(409, '这张表不在本次预检里，改了勾选请整批重新预检')
    if body.target.write_mode != targets[index].get('write_mode', 'append'):
        raise HTTPException(400, '同一批次不能混用追加和重抽')
    targets[index] = body.target.model_dump(mode='json')
    return await sampling_jobs.enqueue(db, pid, current_user, f'repreview:{job.id}:{body.operation_id}', targets,
                                       previous=job, replace_item=body.target.item_id)


@router.post('/batch-jobs/{job_id}/confirm', status_code=202)
async def confirm_batch(pid: UUID, job_id: UUID, db: AsyncSession = Depends(get_db),
                        current_user: User = Depends(get_current_user)):
    from app.routers.platform_jobs import _owned_job

    await assert_project_permission(db, current_user, pid, 'edit')
    job = await _owned_job(db, pid, current_user, job_id, for_update=True)
    if job.operation != sampling_jobs.PREVIEW or job.status != 'succeeded':
        raise HTTPException(409, '只能确认全部成功的预检任务')
    rows = (job.result_ref or {}).get('rows', [])
    targets = job.payload_ref['targets']
    by_item = {r['item_id']: r for r in rows if r.get('ok') and r.get('preview') and r.get('item_id')
               and all(type(r.get(key)) is int and r[key] >= 0 for key in ('sample_count', 'replaced'))}
    if len(rows) != len(targets) or set(by_item) != {t['item_id'] for t in targets}:
        raise HTTPException(409, '预检结果不完整，请重新预检')
    confirmed = [{**t, 'expected_replaced': by_item[t['item_id']]['replaced'],
                  'preview_ref': batch_plan.preview_ref_of(by_item[t['item_id']])}
                 for t in targets if by_item[t['item_id']]['sample_count'] > 0]
    if not confirmed:
        raise HTTPException(409, '本次预检没有抽到凭证，不写入原表')
    return await sampling_jobs.enqueue(db, pid, current_user, f'confirm:{job.id}', confirmed, confirmed=job)


@router.post('/batch-jobs/{job_id}/undo')
async def undo_batch_job(pid: UUID, job_id: UUID, db: AsyncSession = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    """撤销本次一键抽凭：逐表删未核对行，已核对行保留。"""
    from app.routers.platform_jobs import _owned_job
    from app.services.voucher_sampling_batch_undo import undo_job_tables

    await assert_project_permission(db, current_user, pid, 'edit')
    job = await _owned_job(db, pid, current_user, job_id)
    return {"tables": await undo_job_tables(db, pid, current_user, job)}


@router.post("/batch-run")
async def run_batch_target(
    pid: UUID,
    body: BatchRunRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if body.write_mode == 'replace' and body.expected_replaced is None:
        raise HTTPException(status_code=409, detail='重抽需要先预检并确认替换数量')
    result = await _process_target(pid, body, db, current_user, preview=False)
    await db.commit()
    return result


@router.post('/batch-preview')
async def preview_batch_target(
    pid: UUID,
    body: BatchRunRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    tx = await db.begin_nested()
    try:
        return await _process_target(pid, body, db, current_user, preview=True)
    finally:
        await tx.rollback()


async def _process_target(pid: UUID, body: BatchRunRequest, db: AsyncSession, current_user: User, *, preview: bool):
    spec = target_by_item(body.item_id)
    if spec is None:
        raise HTTPException(status_code=400, detail="这个抽凭表不在一键抽凭范围内")
    meta = next((row for row in catalog_rows() if row["item_id"] == spec.item_id), None)
    if meta is None:
        raise HTTPException(status_code=400, detail="这个抽凭表不在一键抽凭范围内")
    wp_code = spec.wp_code
    item_id = spec.item_id

    year_row = (await db.execute(
        sa.text("SELECT audit_year, audit_period_end FROM projects WHERE id = :pid"),
        {"pid": str(pid)},
    )).first()
    year = None if year_row is None else year_row[0]
    if year is None:
        raise HTTPException(status_code=400, detail="项目未设置审计年度")
    wp = (await db.execute(
        sa.text("""
            SELECT wp.id::text
            FROM working_paper wp
            JOIN wp_index wi ON wi.id = wp.wp_index_id
            WHERE wp.project_id = :pid
              AND wi.wp_code = :code
              AND COALESCE(wp.is_deleted, false) = false
            ORDER BY wp.updated_at DESC NULLS LAST
            LIMIT 1
        """),
        {"pid": str(pid), "code": wp_code},
    )).first()
    if wp is None:
        raise HTTPException(status_code=404, detail="底稿尚未生成")
    wp_id = UUID(str(wp[0]))
    if body.wp_id is not None and body.wp_id != wp_id:
        raise HTTPException(409, '抽凭底稿已变更，请重新选择并预检')
    await authorize_wp_edit(db, current_user, wp_id)
    from app.services.sheet_trim_state import try_load_sheet_trim_state
    from app.services.voucher_sampling_batch import trim_key_of

    trim_state = await try_load_sheet_trim_state(db, pid)
    trim_reason = trim_state.reason(trim_key_of(spec)) if trim_state is not None and trim_key_of(spec) else None
    if trim_reason:
        raise HTTPException(409, f'{spec.sheet_name}所在页签 {trim_key_of(spec)} 已裁剪（{trim_reason}），'
                                 '要抽凭请先在 C 类裁剪或程序裁剪中恢复该表')
    account_codes = list(meta["account_codes"]) or await _project_codes(db, pid, int(year), wp_code)
    if not account_codes:
        diagnosis = population_diagnosis(
            "unmapped", project_id=pid, year=int(year), wp_code=wp_code,
            wp_id=wp_id, account_codes=[],
        )
        return {
            "ok": True,
            "wp_code": wp_code,
            "item_id": item_id,
            "sheet_name": spec.sheet_name,
            "wp_name": meta["wp_name"],
            "sample_count": 0,
            "population_count": 0,
            "preview": preview,
            "added": 0, "kept": 0, "replaced": 0,
            **_diagnosis_fields(diagnosis),
            "message": diagnosis["message"],
        }
    if not preview:
        await db.execute(sa.text("SELECT id FROM working_paper WHERE id = :wp FOR UPDATE"), {"wp": wp_id})

    params = (
        {"mus_sample_size": body.sample_size}
        if body.sampling_method == "mus"
        else {"sample_size": body.sample_size}
    )
    period_end = year_row[1]
    if spec.period == "post" and period_end is None:
        raise HTTPException(status_code=400, detail="项目未设置审计期末，无法抽期后凭证")
    anchors = await _read_anchors(db, spec, wp_id)

    async def extract(filters: dict, population_mode: str | None) -> dict:
        return await voucher_extract(
            pid,
            VoucherExtractRequest(
                sampling_method=body.sampling_method,
                sampling_params=params,
                random_seed=body.random_seed,
                final_population_mode=population_mode,
                filters=filters,
                workpaper_id=wp_id,
                year=int(year),
            ),
            db,
            current_user,
        )

    ref = None if preview else body.preview_ref
    try:
        if ref is not None:  # 确认写入：写预检抽中的那些分录，不再重抽（ADR-10）
            await VersionTrailService.create_snapshot_fire_and_forget(
                db=db, project_id=pid, workpaper_id=wp_id, user_id=current_user.id,
                snapshot_type="auto_sampling", description="一键抽凭确认写入（按预检样本）")
            ex = batch_plan.Extracted(await batch_plan.fetch_preview_lines(db, pid, int(year), ref),
                                      ref.population_count, {"final_population": ref.final_population},
                                      plan_resolved=ref.plan_resolved, seed=ref.seed)
        elif body.plan is not None:
            ex = await batch_plan.planned_extract(
                db=db, project_id=pid, year=int(year), target=spec, plan=body.plan, account_codes=account_codes,
                period_end=period_end, final_mode=body.final_population_mode, seed=body.random_seed,
                anchors=anchors, extract=make_extract(pid, db, current_user, wp_id=wp_id, year=int(year)), wp_id=wp_id)
        else:
            ex = await batch_plan.uniform_extract(spec, account_codes, period_end, body.final_population_mode, extract)
    except PreviewStale as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    items, stats, population = ex.items, ex.stats, ex.population
    seed = body.random_seed if ex.seed is None else ex.seed
    method = (ex.plan_resolved or {}).get("method") or body.sampling_method
    shown = batch_plan.preview_fields(ex, seed=seed, default_reason=body.sampling_method) if preview else {}
    if not items:
        if ex.status:
            diagnosis = population_diagnosis(ex.status, project_id=pid, year=int(year), wp_code=wp_code,
                                             wp_id=wp_id, account_codes=account_codes)
        else:
            diagnosis = await _diagnose_empty_population(
                db, pid=pid, year=int(year), wp_code=wp_code, wp_id=wp_id,
                account_codes=account_codes, population_count=population,
            )
        return {
            **shown,
            "ok": True,
            "wp_code": wp_code,
            "item_id": item_id,
            "sheet_name": spec.sheet_name,
            "wp_name": meta["wp_name"],
            "sample_count": 0,
            "population_count": population,
            "preview": preview,
            "added": 0, "kept": 0, "replaced": 0,
            **_diagnosis_fields(diagnosis),
            "message": diagnosis["message"],
        }

    phase = await project_phase(db, pid)
    criteria = {
        "sampling_method": method,
        "sample_size": body.sample_size if body.plan is None else len(items),
        "random_seed": seed,
        **({"plan": body.plan.model_dump(mode="json"), "plan_resolved": ex.plan_resolved} if body.plan else {}),
        "item_id": item_id,
        "account_codes": account_codes,
        "phase": phase,
        "source": "batch",
        "evaluation": {
            "conclusion_code": "undetermined",
            "conclusion_confirmed": False,
            "conclusion_message": "一键抽凭写入，核对项未测，未作审计评价",
        },
    }
    attach_population_trace(criteria, stats)
    filled = None if preview else await stage_cutoff_fill(
        pid,
        CutoffFillRequest(
            workpaper_id=wp_id,
            extraction_type="voucher_sampling",
            extraction_criteria=criteria,
            total_matched=population or len(items),
            filled_count=len(items),
            fill_mode=body.write_mode,
            filled_voucher_keys=[it["voucher_key"] for it in items if it.get("voucher_key")],
            filled_line_fps=[it["line_fp"] for it in items if it.get("line_fp")],
            filled_voucher_nos=[str(it.get("voucher_no") or "") for it in items],
        ),
        db,
        current_user,
    )
    batch_id = filled.get("batch_id") if isinstance(filled, dict) else None
    existing_ids: list[str] = []
    if spec.shape == "indexed":
        indexed_rows = (await db.execute(
            sa.text("""
                SELECT item_id, remark FROM checklist_responses
                WHERE wp_id = :wp AND item_id LIKE :prefix
            """),
            {"wp": str(wp_id), "prefix": spec.index_prefix + "%"},
        )).all()
        parsed_rows = []
        for indexed_id, raw in indexed_rows:
            existing_ids.append(str(indexed_id))
            suffix = str(indexed_id)[len(spec.index_prefix):]
            if not str(indexed_id).startswith(spec.index_prefix) or not suffix.isdigit():
                continue
            try:
                parsed = json.loads(raw or 'null')
            except json.JSONDecodeError:
                parsed = None
            if not isinstance(parsed, dict):
                raise HTTPException(status_code=409, detail="抽凭表存在无法识别的旧行，未改写")
            parsed_rows.append((int(suffix), parsed))
        parsed_rows.sort()
        stored = json.dumps([row for _index, row in parsed_rows]) if parsed_rows else None
        merge_shape = "array"
    else:
        current = (await db.execute(
            sa.text("""
                SELECT remark, conclusion FROM checklist_responses
                WHERE wp_id = :wp AND item_id = :item
                LIMIT 1
            """),
            {"wp": str(wp_id), "item": item_id},
        )).first()
        stored = None
        if current is not None:
            stored = current[1] if spec.mirror_conclusion and current[1] else current[0]
        merge_shape = spec.shape
    try:
        remark, merge_stats = merge_sheet_rows(
            stored,
            items,
            shape=merge_shape,
            write_mode=body.write_mode,
            row_style=spec.row_style,
            phase=phase,
            batch_id=None if batch_id is None else str(batch_id),
            side=spec.side,
            period=spec.period,
            period_end="" if year_row[1] is None else str(year_row[1])[:10],
            post_key=spec.post_key,
            debit_key=spec.debit_key,
            anchors=anchors,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    extractable = population_diagnosis(
        "extractable", project_id=pid, year=int(year), wp_code=wp_code,
        wp_id=wp_id, account_codes=account_codes, population_count=population,
    )
    diagnosis_fields = _diagnosis_fields(extractable)
    if preview:
        coverage = {}
        if (body.plan is None and not needs_post_pass(spec) and stats.get('sample_count') == len(items)
                and not stats.get('frame_capped')):
            coverage = {key: stats.get(key) for key in ('population_amount', 'sample_amount', 'amount_coverage_rate')}
        return {**shown, 'ok': True, 'preview': True, 'population_count': population, 'sample_count': len(items),
                **merge_stats, **coverage, **diagnosis_fields}
    if body.write_mode == 'replace' and merge_stats['replaced'] != body.expected_replaced:
        raise HTTPException(status_code=409, detail='可替换样本数已变化，未写入，请重新预检')
    writer = await ChecklistResponseWriter.for_workpaper(
        db, wp_id, expected_project_id=pid, updated_by=current_user.id,
    )
    if spec.shape == "indexed":
        writes, deletes = plan_indexed_writes(spec.index_prefix, json.loads(remark), existing_ids)
        for indexed_id, indexed_text in writes:
            await writer.upsert(indexed_id, remark=indexed_text)
        if deletes:
            await db.execute(
                sa.text("""
                    DELETE FROM checklist_responses
                    WHERE wp_id = :wp AND item_id = ANY(:ids)
                """),
                {"wp": str(wp_id), "ids": deletes},
            )
    else:
        await writer.upsert(item_id, remark=remark)
        if spec.mirror_conclusion:
            await writer.upsert(item_id, conclusion=remark)
    if declared_kind(spec) == "cutoff" and body.plan is not None and body.plan.cutoff is not None:
        # 截止参数写回该表 criteria 键，页面打开看到的就是这次用的窗口（ADR-6）；截止日只在用户改过时才写
        await write_cutoff_params(db, spec, body.plan.cutoff, wp_id=wp_id, project_id=pid)
    # 底稿方法学条显示本次方法、总体、阈值、样本量、种子、覆盖率（R6.1）：写页面方法学条读的同一条目
    fallback = ref.population_amount if ref is not None else batch_methodology.uniform_population_amount(
        spec, stats, items, has_plan=body.plan is not None)
    entry = batch_methodology.table_entry(
        target=spec, method=method, items=items, population_count=population, plan_resolved=ex.plan_resolved,
        amount=batch_methodology.population_amount(ex.plan_resolved, fallback), seed=seed,
        batch_id=None if batch_id is None else str(batch_id),
        dataset_id=ref.dataset_id if ref is not None else stats.get("dataset_id"))
    m_item, m_remark = await batch_methodology.next_methodology(db, wp_id, wp_code, entry, account_codes)
    await writer.upsert(m_item, remark=m_remark)
    return {
        "ok": True,
        "wp_code": wp_code,
        "item_id": item_id,
        "sheet_name": spec.sheet_name,
        "wp_name": meta["wp_name"],
        "sample_count": len(items),
        "population_count": population,
        "added": merge_stats["added"],
        "kept": merge_stats["kept"],
        "replaced": merge_stats["replaced"],
        "batch_id": None if batch_id is None else str(batch_id),
        **diagnosis_fields,
        "message": (f"总体 {population}，抽中 {len(items)} 条，新增 {merge_stats['added']}、"
                    f"保留 {merge_stats['kept']}、替换 {merge_stats['replaced']}，核对项未测"),
    }

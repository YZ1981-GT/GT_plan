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
from app.services.voucher_sampling_batch import (
    attach_population_trace,
    catalog_rows,
    extract_filters,
    merge_sheet_rows,
    needs_post_pass,
    plan_indexed_writes,
    population_diagnosis,
    population_mode_summary,
    select_samples,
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


class BatchRunRequest(BaseModel):
    item_id: str
    wp_id: UUID | None = None
    write_mode: Literal["append", "replace"] = "append"
    expected_replaced: int | None = Field(default=None, ge=0)
    sampling_method: Literal["random", "mus"] = "random"
    sample_size: int = Field(default=5, ge=1, le=30)
    random_seed: int | None = None
    final_population_mode: Literal["remaining", "full_minus_interim"] | None = None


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
        diagnosis = population_diagnosis(
            status, project_id=pid, year=year, wp_code=spec["wp_code"],
            wp_id=wp_id, account_codes=codes,
        )
        targets.append({
            **spec,
            "account_codes": codes,
            "sheet_name": spec["sheet_name"],
            "wp_id": wp_id,
            "wp_name": found["wp_name"] or spec["wp_name"],
            "ready": status == "pending_precheck",
            **diagnosis,
        })
    contexts = {}
    if state.phase == "final" and targets:
        contexts = await load_phase_contexts(
            db, project_id=pid, workpaper_ids={UUID(row['wp_id']) for row in targets}, state=state, year=year,
        )
    for row in targets:
        ctx = contexts.get(UUID(row['wp_id']))
        row["requires_final_population_mode"] = bool(ctx and ctx.requires_mode)
    return {
        "targets": targets,
        "latest_job": jobs.job_snapshot(latest_job) if latest_job else None,
        "population_mode": population_mode_summary(list(contexts.values())),
        "note": "按各科目自己的抽凭表写入。核对项保持未测，不自动下审计结论。已核对或已填支持性文件的行会保留。",
    }


class BatchJobRequest(BaseModel):
    operation_id: UUID
    preview: bool = False
    targets: list[BatchRunRequest] = Field(min_length=1, max_length=200)


@router.post('/batch-jobs', status_code=202)
async def submit_batch(pid: UUID, body: BatchJobRequest, db: AsyncSession = Depends(get_db),
                       current_user: User = Depends(get_current_user)):
    if len({t.item_id for t in body.targets}) != len(body.targets):
        raise HTTPException(400, '抽凭表不能重复')
    for target in body.targets:
        if target_by_item(target.item_id) is None:
            raise HTTPException(400, '抽凭表不在一键抽凭范围内')
        if body.preview and (target.wp_id is None or target.random_seed is None):
            raise HTTPException(400, '预检需要指定底稿和随机种子')
        if not body.preview and target.write_mode == 'replace':
            raise HTTPException(409, '重抽需要先预检并确认替换数量')
    if len({t.write_mode for t in body.targets}) != 1:
        raise HTTPException(400, '同一批次不能混用追加和重抽')
    return await sampling_jobs.enqueue(db, pid, current_user, str(body.operation_id),
                                       [t.model_dump(mode='json') for t in body.targets], preview=body.preview)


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
    confirmed = [{**t, 'expected_replaced': by_item[t['item_id']]['replaced']}
                 for t in targets if by_item[t['item_id']]['sample_count'] > 0]
    if not confirmed:
        raise HTTPException(409, '本次预检没有抽到凭证，不写入原表')
    return await sampling_jobs.enqueue(db, pid, current_user, f'confirm:{job.id}', confirmed, confirmed=job)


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
    # 期后窗口在年审截止日之后，「只抽剩余期间」会与之没有交集；预审样本也不在期后，按全年口径即可。
    mode = "full_minus_interim" if spec.period == "post" else body.final_population_mode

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

    extracted = await extract(extract_filters(spec, account_codes, period_end), mode)
    items = list(extracted.get("items") or [])
    stats = extracted.get("stats") or {}
    population = int(stats.get("population_count") or 0)
    if needs_post_pass(spec) and period_end is not None:
        post = await extract(extract_filters(spec, account_codes, period_end, post=True), "full_minus_interim")
        seen = {it.get("line_fp") for it in items if it.get("line_fp")}
        items += [it for it in post.get("items") or [] if not it.get("line_fp") or it.get("line_fp") not in seen]
        population += int((post.get("stats") or {}).get("population_count") or 0)
    period_end_text = "" if period_end is None else str(period_end)[:10]
    items = select_samples(items, spec.side, spec.period, period_end_text)
    if not items:
        diagnosis = await _diagnose_empty_population(
            db, pid=pid, year=int(year), wp_code=wp_code, wp_id=wp_id,
            account_codes=account_codes, population_count=population,
        )
        return {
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
        "sampling_method": body.sampling_method,
        "sample_size": body.sample_size,
        "random_seed": body.random_seed,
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
    anchors = None
    if spec.anchor_item:
        anchor_row = (await db.execute(
            sa.text("""
                SELECT remark FROM checklist_responses
                WHERE wp_id = :wp AND item_id = :item
                LIMIT 1
            """),
            {"wp": str(wp_id), "item": spec.anchor_item},
        )).first()
        if anchor_row is not None and anchor_row[0]:
            try:
                parsed_anchor = json.loads(anchor_row[0])
            except json.JSONDecodeError:
                parsed_anchor = None
            if isinstance(parsed_anchor, list):
                anchors = parsed_anchor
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
        if not needs_post_pass(spec) and stats.get('sample_count') == len(items) and not stats.get('frame_capped'):
            coverage = {key: stats.get(key) for key in ('population_amount', 'sample_amount', 'amount_coverage_rate')}
        return {'ok': True, 'preview': True, 'population_count': population, 'sample_count': len(items),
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

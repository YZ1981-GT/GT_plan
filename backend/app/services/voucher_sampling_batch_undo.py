"""按批次撤销一键抽凭（spec voucher-sampling-subject-rules R10 / ADR-14；
voucher-sampling-batch-hardening R2 / R9 / ADR-3 / ADR-11）。

逐张表：本批日志须仍是该底稿最新未撤销记录（同一次任务里的其他表不算「之后又抽过」）；年审不撤预审；
无编辑权、底稿正在编辑（任何人持有有效编辑锁）都跳过。

只删 ``_gt.b`` 等于本批、且引擎写入后没人动过的行（判据见 ``voucher_sampling_row_state``，与合并重抽同一个）：
- 本批行全部删掉：日志标撤销，登记投影按批次软删，方法学条去掉这张表；
- 还有本批行保留（用户填过内容）：部分撤销 —— 日志不标撤销，只在本批日志追加删掉行的
  ``released_line_fps``，只软删删掉行独有的凭证登记，方法学条扣减笔数与金额。
一表一事务，由调用方提交。
"""

from __future__ import annotations

import json
import logging
from decimal import Decimal, InvalidOperation
from typing import Any, Callable
from uuid import UUID

import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.voucher_sampling_batch import plan_indexed_writes, target_by_item
from app.services.voucher_sampling_batch_methodology import (
    SOURCE,
    merge_methodology,
    methodology_item_id,
    shrink_table,
)
from app.services.voucher_sampling_ledger_rows import norm_text
from app.services.voucher_sampling_row_state import engine_pristine, style_for_container

logger = logging.getLogger(__name__)

_KEPT_NOTE = "已填写或已核对，保留"
#: 这些状态的写入任务可以按批撤销（失败 / 取消的任务里已写入的表也要能撤，R2.3）
UNDOABLE_JOB_STATUSES = ("succeeded", "failed", "cancelled")


def _batch_of(row: dict) -> str:
    meta = row.get("_gt")
    return norm_text(meta.get("b")) if isinstance(meta, dict) else ""


def _brief(row: dict) -> dict[str, str]:
    meta = row.get("_gt") if isinstance(row.get("_gt"), dict) else {}
    no = norm_text(row.get("voucherNo") or row.get("voucher_no"))
    return {"voucher_no": no, "line_fp": norm_text(meta.get("lfp")), "reason": _KEPT_NOTE}


StyleOf = Callable[[str], str]


def _vacant(node: Any) -> bool:
    """抽完本批后没有剩下的行（空数组 / 空对象）。原来没有这条时，撤销应删行而不是留下 []。"""
    if node is None or node in ("", [], {}):
        return True
    if isinstance(node, list):
        return all(_vacant(item) for item in node)
    if isinstance(node, dict):
        return all(_vacant(value) for value in node.values())
    return False


def strip_node(node: Any, batch_id: str, style_of: StyleOf, container: str = "") -> tuple[Any, list[dict], list[dict]]:
    """从数组或嵌套对象里拿掉本批次引擎原样行。返回 (新节点, 删掉的行, 保留的本批行)。

    ``style_of(数组键)`` 给出该数组的行样式（E1 大额检查借 / 贷两个数组样式不同）。
    """
    if isinstance(node, list):
        out: list[Any] = []
        removed: list[dict] = []
        kept: list[dict] = []
        for item in node:
            if isinstance(item, dict) and _batch_of(item) == batch_id:
                if engine_pristine(item, style_of(container)):
                    removed.append(item)
                else:
                    kept.append(item)
                    out.append(item)
            else:
                new, r, k = strip_node(item, batch_id, style_of, container)
                removed += r
                kept += k
                out.append(new)
        return out, removed, kept
    if isinstance(node, dict) and _batch_of(node) == batch_id:
        if engine_pristine(node, style_of(container)):
            return None, [node], []
        return node, [], [node]
    if isinstance(node, dict):
        new_node: dict[str, Any] = {}
        removed, kept = [], []
        for key, value in node.items():
            child, r, k = strip_node(value, batch_id, style_of, str(key))
            new_node[key] = child
            removed += r
            kept += k
        return new_node, removed, kept
    return node, [], []


def _tables_of(stored: str | None) -> tuple[dict | None, list[dict]]:
    try:
        previous = json.loads(stored) if stored else None
    except (TypeError, ValueError):
        return None, []
    if not isinstance(previous, dict) or previous.get("source") != SOURCE:
        return None, []
    return previous, [t for t in previous.get("tables") or [] if isinstance(t, dict)]


def _rebuild(previous: dict, tables: list[dict]) -> str | None:
    if not tables:
        return None
    codes = [str(c) for c in previous.get("accountCodes") or []]
    blob: str | None = None
    for entry in tables:
        blob = json.dumps(merge_methodology(blob, entry, codes), ensure_ascii=False)
    return blob


def without_methodology_table(stored: str | None, item_id: str) -> str | None:
    """从一键抽凭方法学里去掉这张表；不是一键抽凭写的不动。没有表了返回 None（清空条目）。"""
    previous, tables = _tables_of(stored)
    if previous is None:
        return stored
    left = [t for t in tables if t.get("itemId") != item_id]
    if len(left) == len(tables):
        return stored
    return _rebuild(previous, left)


def shrink_methodology_table(stored: str | None, item_id: str, removed: int, removed_amount: Decimal) -> str | None:
    """部分撤销：这张表的样本笔数、金额扣掉删掉的行；删光就去掉这张表。"""
    previous, tables = _tables_of(stored)
    if previous is None or not removed:
        return stored
    if not any(t.get("itemId") == item_id for t in tables):
        return stored
    left = []
    for entry in tables:
        if entry.get("itemId") != item_id:
            left.append(entry)
            continue
        shrunk = shrink_table(entry, removed, removed_amount)
        if shrunk is not None:
            left.append(shrunk)
    return _rebuild(previous, left)


def _loads(raw: str | None) -> Any:
    try:
        return json.loads(raw) if raw else None
    except (TypeError, ValueError):
        return None


def _fp_of(row: dict) -> str:
    meta = row.get("_gt")
    return norm_text(meta.get("lfp")) if isinstance(meta, dict) else ""


def _vk_of(row: dict) -> str:
    meta = row.get("_gt")
    return norm_text(meta.get("vk")) if isinstance(meta, dict) else ""


def removed_amount(rows: list[dict]) -> Decimal:
    """删掉行的样本金额合计：取分录指纹里的金额（与方法学条同口径，借贷两栏绝对值较大者）。"""
    from app.services.voucher_identity import LineFingerprint

    total = Decimal("0")
    for row in rows:
        fp = _fp_of(row)
        if not fp:
            continue
        try:
            total += abs(Decimal(str(LineFingerprint.parse(fp).amount)))
        except (ValueError, InvalidOperation):
            continue
    return total


async def _unregister_vouchers(db: AsyncSession, batch_id: UUID, keys: set[str]) -> int:
    """部分撤销：按本批次软删这些凭证的登记（同批其他行还在用的凭证调用方已扣掉）。fail-open。"""
    from app.models.workpaper_models import SampledVoucher as SV
    from app.services.voucher_identity import VoucherKey

    removed = 0
    try:
        async with db.begin_nested():
            for key in sorted(keys):
                try:
                    vk = VoucherKey.from_str(key)
                except ValueError:
                    continue
                result = await db.execute(
                    sa.update(SV.__table__)
                    .where(
                        SV.batch_id == batch_id,
                        SV.voucher_no == vk.voucher_no,
                        SV.voucher_date == vk.date_value,
                        sa.func.coalesce(SV.company_code, "") == (vk.company_code or ""),
                        sa.func.coalesce(SV.voucher_type, "") == (vk.voucher_type or ""),
                        SV.is_deleted == sa.false(),
                    )
                    .values(is_deleted=True)
                )
                removed += int(result.rowcount or 0)
    except Exception:  # noqa: BLE001 — 投影失败不阻断撤销（与整批撤销同口径）
        logger.warning("部分撤销软删凭证登记失败 batch=%s", batch_id, exc_info=True)
        return 0
    return removed


async def _latest_blocks(db: AsyncSession, wp_id: UUID, log_id: Any, job_batches: set[str]) -> str | None:
    from app.models.audit_platform_models import WorkpaperExtractionLog as Log

    latest = (await db.execute(
        sa.select(Log).where(
            Log.workpaper_id == wp_id, Log.extraction_type == "voucher_sampling", Log.is_undone == sa.false(),
        ).order_by(Log.created_at.desc(), Log.id.desc()).limit(1)
    )).scalar_one_or_none()
    if latest is None or latest.id == log_id:
        return None
    if str(latest.batch_id or "") in job_batches:
        return None
    return "这张底稿在本批之后又抽过，未撤销"


async def _strip_indexed(db, writer, spec, wp_id: UUID, batch: str) -> tuple[list[dict], list[dict]]:
    rows = (await db.execute(sa.text(
        "SELECT item_id, remark FROM checklist_responses WHERE wp_id = :wp AND item_id LIKE :prefix"
    ), {"wp": str(wp_id), "prefix": spec.index_prefix + "%"})).all()
    parsed, existing = [], []
    for indexed_id, raw in rows:
        existing.append(str(indexed_id))
        suffix = str(indexed_id)[len(spec.index_prefix):]
        node = _loads(raw)
        if suffix.isdigit() and isinstance(node, dict):
            parsed.append((int(suffix), node))
    parsed.sort(key=lambda pair: pair[0])
    survivors, removed, kept = [], [], []
    for _index, node in parsed:
        if _batch_of(node) == batch:
            if engine_pristine(node, spec.row_style):
                removed.append(node)
                continue
            kept.append(node)
        survivors.append(node)
    if removed:
        writes, deletes = plan_indexed_writes(spec.index_prefix, survivors, existing)
        for indexed_id, text in writes:
            await writer.upsert(indexed_id, remark=text)
        for doomed in deletes:
            await db.execute(sa.text(
                "DELETE FROM checklist_responses WHERE wp_id = :wp AND item_id = :item"
            ), {"wp": str(wp_id), "item": doomed})
    return removed, kept


async def undo_table(
    db: AsyncSession, project_id: UUID, user: Any, *, item_id: str, wp_id: UUID, batch_id: UUID,
    job_batches: set[str],
) -> dict[str, Any]:
    """撤销一张表。不提交；调用方一表一事务。跳过时不改库。"""
    from app.deps import authorize_wp_edit
    from app.models.audit_platform_models import WorkpaperExtractionLog as Log
    from app.services.checklist_response_writer import ChecklistResponseWriter
    from app.services.editing_lock_service import find_active_lock, lock_holder_text
    from app.services.project_audit_phase import project_phase
    from app.services.sampling_registry_service import undo_sampling_registration
    from app.services.voucher_sampling_exclusion import with_released

    base = {"item_id": item_id, "wp_id": str(wp_id), "batch_id": str(batch_id)}
    log = (await db.execute(sa.select(Log).where(
        Log.project_id == project_id, Log.batch_id == batch_id, Log.extraction_type == "voucher_sampling",
    ))).scalar_one_or_none()
    if log is None or log.is_undone:
        return {**base, "status": "skipped", "reason": "找不到这批未撤销的抽凭日志"}
    if log.workpaper_id != wp_id:
        return {**base, "status": "skipped", "reason": "抽凭日志与底稿不一致"}
    phase = (log.extraction_criteria or {}).get("phase")
    if phase == "preliminary" and await project_phase(db, project_id) == "final":
        return {**base, "status": "skipped", "reason": "项目已进入年审，预审抽凭只读，不能撤销"}
    newer = await _latest_blocks(db, wp_id, log.id, job_batches)
    if newer:
        return {**base, "status": "skipped", "reason": newer}
    try:
        await authorize_wp_edit(db, user, wp_id)
    except HTTPException:
        return {**base, "status": "skipped", "reason": "没有这张底稿的编辑权限"}
    lock = await find_active_lock(db, "workpaper", str(wp_id))
    if lock is not None:
        return {**base, "status": "skipped",
                "reason": f"{lock_holder_text(lock)}正在编辑这张底稿，未撤销；请保存并关闭底稿后重试"}
    spec = target_by_item(item_id)
    if spec is None:
        return {**base, "status": "skipped", "reason": "这张抽凭表已不在一键抽凭范围内"}

    batch = str(batch_id)
    writer = await ChecklistResponseWriter.for_workpaper(db, wp_id, expected_project_id=project_id, updated_by=user.id)
    if spec.shape == "indexed":
        removed_rows, kept_rows = await _strip_indexed(db, writer, spec, wp_id, batch)
    else:
        current = (await db.execute(sa.text(
            "SELECT remark, conclusion FROM checklist_responses WHERE wp_id = :wp AND item_id = :item LIMIT 1"
        ), {"wp": str(wp_id), "item": item_id})).first()
        mirror = spec.mirror_conclusion
        stored = None if current is None else (current[1] if mirror and current[1] else current[0])
        node = _loads(stored)
        removed_rows, kept_rows = [], []
        if node is not None:
            new, removed_rows, kept_rows = strip_node(node, batch, lambda c: style_for_container(spec, c))
            if removed_rows:
                if not kept_rows and _vacant(new):
                    await db.execute(sa.text(
                        "DELETE FROM checklist_responses WHERE wp_id = :wp AND item_id = :item"
                    ), {"wp": str(wp_id), "item": item_id})
                else:
                    text = None if new is None else json.dumps(new, ensure_ascii=False)
                    await writer.upsert(item_id, remark=text)
                    if mirror:
                        await writer.upsert(item_id, conclusion=text)

    m_item = methodology_item_id(spec.wp_code)
    m_raw = (await db.execute(sa.text(
        "SELECT remark FROM checklist_responses WHERE wp_id = :wp AND item_id = :item LIMIT 1"
    ), {"wp": str(wp_id), "item": m_item})).scalar()
    removed, kept = len(removed_rows), [_brief(row) for row in kept_rows]
    if kept_rows:  # 部分撤销（ADR-3）：日志继续有效，只释放删掉的分录
        m_new = shrink_methodology_table(m_raw, item_id, removed, removed_amount(removed_rows))
        released = with_released(log.extraction_criteria, [fp for fp in map(_fp_of, removed_rows) if fp])
        if released is not None:
            log.extraction_criteria = released
        gone = {vk for vk in map(_vk_of, removed_rows) if vk} - {vk for vk in map(_vk_of, kept_rows) if vk}
        projection = {"records": 0, "vouchers": await _unregister_vouchers(db, batch_id, gone)}
        status = "partial"
    else:
        m_new = without_methodology_table(m_raw, item_id)
        log.is_undone = True
        log.status = "undone"
        status = "undone"
    if m_new != m_raw:
        await writer.upsert(m_item, remark=m_new)
    await db.flush()
    if status == "undone":
        projection = await undo_sampling_registration(db, batch_id=batch_id)
    return {**base, "status": status, "removed": removed, "kept": kept, "projection": projection}


async def undo_job_tables(db: AsyncSession, project_id: UUID, user: Any, job: Any) -> list[dict[str, Any]]:
    """按确认任务的结果逐表撤销。调用方每表提交一次。失败 / 取消的任务里已写入的表也撤。"""
    from app.services.voucher_sampling_jobs import OPERATION

    if str(getattr(job, "project_id", "")) != str(project_id) or job.operation != OPERATION:
        raise HTTPException(404, "抽凭任务不存在")
    if job.status not in UNDOABLE_JOB_STATUSES:
        raise HTTPException(409, "抽凭任务还没结束，结束后才能撤销")
    targets = {t.get("item_id"): t for t in (job.payload_ref or {}).get("targets") or [] if isinstance(t, dict)}
    specs = []
    for row in (job.result_ref or {}).get("rows") or []:
        if not row.get("ok") or row.get("preview") or not row.get("batch_id"):
            continue
        target = targets.get(row.get("item_id")) or {}
        wp = target.get("wp_id")
        if not wp:
            continue
        specs.append((row["item_id"], UUID(str(wp)), UUID(str(row["batch_id"]))))
    job_batches = {str(b) for _item, _wp, b in specs}
    out = []
    for item_id, wp_id, batch_id in specs:
        try:
            out.append(await undo_table(
                db, project_id, user, item_id=item_id, wp_id=wp_id, batch_id=batch_id, job_batches=job_batches))
            await db.commit()
        except Exception:  # noqa: BLE001 — 一张表失败不影响其他表；原因写日志
            logger.warning("按批撤销一张表失败 item=%s wp=%s batch=%s", item_id, wp_id, batch_id, exc_info=True)
            await db.rollback()
            out.append({"item_id": item_id, "wp_id": str(wp_id), "batch_id": str(batch_id),
                        "status": "skipped", "reason": "撤销失败，这张表未改"})
    return out

"""按批次撤销一键抽凭（spec voucher-sampling-subject-rules R10 / ADR-14）。



逐张表：本批日志须仍是该底稿最新未撤销记录（同一次任务里的其他表不算「之后又抽过」）；

年审不撤预审；无编辑权跳过。只删 ``_gt.b`` 等于本批次且未核对的行，已核对行保留。

日志标撤销，登记投影软删。一表一事务，由调用方提交。

"""



from __future__ import annotations



import json

from typing import Any

from uuid import UUID



import sqlalchemy as sa

from fastapi import HTTPException

from sqlalchemy.ext.asyncio import AsyncSession



from app.services.voucher_sampling_batch import plan_indexed_writes, target_by_item

from app.services.voucher_sampling_batch_methodology import SOURCE, merge_methodology, methodology_item_id

from app.services.voucher_sampling_ledger_rows import INDEX_KEYS, SUPPORT_KEYS, is_checked, norm_text



_KEPT_NOTE = "已核对或已填写，保留"





def row_user_kept(row: dict) -> bool:

    """未核对 = 无勾选 / 核对栏 / 结论，且支持性文件、附件索引、备注都空。"""

    if is_checked(row):

        return True

    for key in (*SUPPORT_KEYS, *INDEX_KEYS, "remark"):

        if norm_text(row.get(key)):

            return True

    return False





def _batch_of(row: dict) -> str:

    meta = row.get("_gt")

    return norm_text(meta.get("b")) if isinstance(meta, dict) else ""





def _brief(row: dict) -> dict[str, str]:

    meta = row.get("_gt") if isinstance(row.get("_gt"), dict) else {}

    no = norm_text(row.get("voucherNo") or row.get("voucher_no"))

    return {"voucher_no": no, "line_fp": norm_text(meta.get("lfp")), "reason": _KEPT_NOTE}





def strip_node(node: Any, batch_id: str) -> tuple[Any, int, list[dict]]:

    """从数组或嵌套对象里拿掉本批次未核对行。返回 (新节点, 删除数, 保留行)。"""

    if isinstance(node, list):

        out: list[Any] = []

        removed, kept = 0, []

        for item in node:

            if isinstance(item, dict) and _batch_of(item) == batch_id:

                if row_user_kept(item):

                    kept.append(_brief(item))

                    out.append(item)

                else:

                    removed += 1

            else:

                new, n, k = strip_node(item, batch_id)

                removed += n

                kept.extend(k)

                out.append(new)

        return out, removed, kept

    if isinstance(node, dict) and _batch_of(node) == batch_id:

        if row_user_kept(node):

            return node, 0, [_brief(node)]

        return None, 1, []

    if isinstance(node, dict):

        removed, kept = 0, []

        new = {}

        for key, value in node.items():

            child, n, k = strip_node(value, batch_id)

            new[key] = child

            removed += n

            kept.extend(k)

        return new, removed, kept

    return node, 0, []





def without_methodology_table(stored: str | None, item_id: str) -> str | None:

    """从一键抽凭方法学里去掉这张表；不是一键抽凭写的不动。没有表了返回 None（清空条目）。"""

    try:

        previous = json.loads(stored) if stored else None

    except (TypeError, ValueError):

        return stored

    if not isinstance(previous, dict) or previous.get("source") != SOURCE:

        return stored

    tables = [t for t in previous.get("tables") or [] if isinstance(t, dict)]

    left = [t for t in tables if t.get("itemId") != item_id]

    if len(left) == len(tables):

        return stored

    if not left:

        return None

    codes = [str(c) for c in previous.get("accountCodes") or []]

    blob: str | None = None

    for entry in left:

        blob = json.dumps(merge_methodology(blob, entry, codes), ensure_ascii=False)

    return blob





def _loads(raw: str | None) -> Any:

    try:

        return json.loads(raw) if raw else None

    except (TypeError, ValueError):

        return None





async def _latest_blocks(db: AsyncSession, wp_id: UUID, log_id: Any, batch_id: UUID, job_batches: set[str]) -> str | None:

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





async def undo_table(

    db: AsyncSession, project_id: UUID, user: Any, *, item_id: str, wp_id: UUID, batch_id: UUID,

    job_batches: set[str],

) -> dict[str, Any]:

    """撤销一张表。不提交；调用方一表一事务。跳过时不改库。"""

    from app.deps import authorize_wp_edit

    from app.models.audit_platform_models import WorkpaperExtractionLog as Log

    from app.services.checklist_response_writer import ChecklistResponseWriter

    from app.services.project_audit_phase import project_phase

    from app.services.sampling_registry_service import undo_sampling_registration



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

    newer = await _latest_blocks(db, wp_id, log.id, batch_id, job_batches)

    if newer:

        return {**base, "status": "skipped", "reason": newer}

    try:

        await authorize_wp_edit(db, user, wp_id)

    except HTTPException:

        return {**base, "status": "skipped", "reason": "没有这张底稿的编辑权限"}



    spec = target_by_item(item_id)

    removed, kept = 0, []

    writer = await ChecklistResponseWriter.for_workpaper(db, wp_id, expected_project_id=project_id, updated_by=user.id)

    if spec is not None and spec.shape == "indexed":

        rows = (await db.execute(sa.text(

            "SELECT item_id, remark FROM checklist_responses WHERE wp_id = :wp AND item_id LIKE :prefix"

        ), {"wp": str(wp_id), "prefix": spec.index_prefix + "%"})).all()

        parsed = []

        existing = []

        for indexed_id, raw in rows:

            existing.append(str(indexed_id))

            suffix = str(indexed_id)[len(spec.index_prefix):]

            node = _loads(raw)

            if suffix.isdigit() and isinstance(node, dict):

                parsed.append((int(suffix), node))

        parsed.sort()

        survivors = []

        for _index, node in parsed:

            if _batch_of(node) == str(batch_id) and not row_user_kept(node):

                removed += 1

            else:

                if _batch_of(node) == str(batch_id):

                    kept.append(_brief(node))

                survivors.append(node)

        writes, deletes = plan_indexed_writes(spec.index_prefix, survivors, existing)

        for indexed_id, text in writes:

            await writer.upsert(indexed_id, remark=text)

        for doomed in deletes:

            await db.execute(sa.text(

                "DELETE FROM checklist_responses WHERE wp_id = :wp AND item_id = :item"

            ), {"wp": str(wp_id), "item": doomed})

    else:

        current = (await db.execute(sa.text(

            "SELECT remark, conclusion FROM checklist_responses WHERE wp_id = :wp AND item_id = :item LIMIT 1"

        ), {"wp": str(wp_id), "item": item_id})).first()

        mirror = bool(spec and spec.mirror_conclusion)

        stored = None if current is None else (current[1] if mirror and current[1] else current[0])

        node = _loads(stored)

        new, removed, kept = strip_node(node, str(batch_id)) if node is not None else (node, 0, [])

        if removed:

            text = None if new is None else json.dumps(new, ensure_ascii=False)

            await writer.upsert(item_id, remark=text)

            if mirror:

                await writer.upsert(item_id, conclusion=text)

    if spec is not None:

        m_item = methodology_item_id(spec.wp_code)

        m_raw = (await db.execute(sa.text(

            "SELECT remark FROM checklist_responses WHERE wp_id = :wp AND item_id = :item LIMIT 1"

        ), {"wp": str(wp_id), "item": m_item})).scalar()

        m_new = without_methodology_table(m_raw, item_id)

        if m_new != m_raw:

            await writer.upsert(m_item, remark=m_new)

    log.is_undone = True

    log.status = "undone"

    await db.flush()

    projection = await undo_sampling_registration(db, batch_id=batch_id)

    return {**base, "status": "undone", "removed": removed, "kept": kept, "projection": projection}





async def undo_job_tables(db: AsyncSession, project_id: UUID, user: Any, job: Any) -> list[dict[str, Any]]:

    """按确认任务的结果逐表撤销。调用方每表提交一次。"""

    from app.services.voucher_sampling_jobs import OPERATION



    if str(getattr(job, "project_id", "")) != str(project_id) or job.operation != OPERATION:

        raise HTTPException(404, "抽凭任务不存在")

    if job.status != "succeeded":

        raise HTTPException(409, "只能撤销已完成写入的一键抽凭")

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

        except Exception:

            await db.rollback()

            out.append({"item_id": item_id, "wp_id": str(wp_id), "batch_id": str(batch_id),

                        "status": "skipped", "reason": "撤销失败，这张表未改"})

    return out


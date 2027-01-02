"""抽凭台账：电子凭证附件挂到凭证、识别并填进抽凭表（spec voucher-sampling-ledger-evidence R4、R5）。

- 一个文件只存一份附件：第一张可写底稿经 ``create_evidence`` 建附件并挂凭证级链接，其余底稿用
  ``create_voucher_link`` 引用同一附件（与底稿「引用他稿凭证证据」同一做法）。
- 识别补支持性文件说明，并按行样式把核对建议写进 ``_gt.ai``；不勾核对项、不写结论。识别结果写回附件（已人工确认的识别文字不覆盖）。
"""

from __future__ import annotations

import json
import logging
from decimal import Decimal
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.voucher_identity import VoucherKey, to_decimal
from app.services.voucher_sampling_ledger import (
    ROW_MISSING,
    Collected,
    Place,
    collect,
    voucher_evidence,
    voucher_ledger_facts,
)
from app.services.voucher_sampling_ledger_match import (
    VERDICT_LABELS,
    Recognized,
    compare,
    describe,
    verdict,
)
from app.services.voucher_sampling_ledger_rows import (
    FILLED,
    NO_COLUMN,
    SAME,
    evidence_text,
    fill_evidence,
    iter_rows,
    parse_payload,
    row_facts,
    same_voucher_row,
)

logger = logging.getLogger(__name__)


def _role_name(user: Any) -> str:
    role = getattr(user, "role", None)
    value = getattr(role, "value", role)
    return str(value or "auditor")


async def _voucher_places(db: AsyncSession, project_id: UUID, user: Any, voucher_key: str) -> tuple[Collected, str, list[Place]]:
    from app.services.voucher_evidence import normalize_voucher_key

    key = normalize_voucher_key(voucher_key)
    if key is None:
        raise HTTPException(status_code=400, detail="缺少凭证键")
    c = await collect(db, project_id, user)
    places = [p for p in c.places if p.key == key]
    if not places:
        raise HTTPException(status_code=404, detail="台账里没有这张凭证（或所在底稿你无权查看）")
    return c, key, places


async def _writable(db: AsyncSession, user: Any, wp_ids: list[str]) -> tuple[list[str], list[str]]:
    from app.deps import authorize_wp_edit

    ok, denied = [], []
    for wp_id in wp_ids:
        try:
            await authorize_wp_edit(db, user, UUID(wp_id))
            ok.append(wp_id)
        except HTTPException:
            denied.append(wp_id)
    return ok, denied


def _codes(places: list[Place], wp_ids: list[str]) -> list[str]:
    by_id = {p.wp_id: p.wp_code for p in places}
    return [by_id.get(w, w) for w in wp_ids]


async def attach_file(
    db: AsyncSession, project_id: UUID, user: Any, *, voucher_key: str, file_name: str, content: bytes,
) -> dict[str, Any]:
    """把一份电子凭证挂到抽中这张凭证的每张底稿。同一凭证已有同名附件时跳过。"""
    from app.services.voucher_evidence import VOUCHER_EVIDENCE_TYPE
    from app.services.workpaper_evidence_intake import EvidencePosition, create_evidence, load_workpaper
    from app.services.wp_evidence_service import WpEvidenceService

    c, key, places = await _voucher_places(db, project_id, user, voucher_key)
    existing = (await voucher_evidence(db, project_id, [key], c.visible)).get(key, [])
    same = next((a for a in existing if a.get("file_name") == file_name), None)
    if same is not None:
        return {"status": "skipped", "reason": "这张凭证已有同名附件", "attachment_id": same["id"],
                "file_name": file_name, "linked": [], "denied": []}
    wp_ids = list(dict.fromkeys(p.wp_id for p in places))
    writable, denied = await _writable(db, user, wp_ids)
    if not writable:
        raise HTTPException(status_code=403, detail="抽中这张凭证的底稿你都没有编辑权限")
    wp = await load_workpaper(db, UUID(writable[0]), project_id=project_id)
    created = await create_evidence(
        db, wp=wp, file_name=file_name, content=content, evidence_type=VOUCHER_EVIDENCE_TYPE,
        user=user, position=EvidencePosition(voucher_key=key),
    )
    att_id = UUID(created["attachment"]["id"])
    svc = WpEvidenceService(db)
    for wp_id in writable[1:]:
        await svc.create_voucher_link(
            wp_id=UUID(wp_id), attachment_id=att_id, created_by=user.id, voucher_key=key,
            evidence_type=VOUCHER_EVIDENCE_TYPE,
        )
    await db.commit()
    return {"status": "uploaded", "attachment_id": str(att_id), "file_name": file_name,
            "linked": _codes(places, writable), "denied": _codes(places, denied)}


async def _original_bytes(db: AsyncSession, att: Any) -> tuple[bytes | None, str]:
    """(原件字节, 失败原因)。本地文件直接读，否则按存储位置下载。"""
    from pathlib import Path

    from app.services.workpaper_evidence_intake import _local_file

    path = await _local_file(db, att.id, att.project_id, att.storage_type, att.file_path)
    if path is not None and Path(path).is_file():
        return Path(path).read_bytes(), ""
    from app.workers.attachment_ocr_worker import fetch_original_bytes

    try:
        return await fetch_original_bytes(
            storage_type=att.storage_type or "", file_path=att.file_path or "",
            paperless_document_id=getattr(att, "paperless_document_id", None),
        ), ""
    except RuntimeError as exc:
        return None, str(exc)


async def _attachment_text(db: AsyncSession, attachment_id: UUID) -> tuple[str, str, list[tuple[str, bytes]]]:
    """(文字, 失败原因, 页面图像)。附件已有识别文字直接用；否则读原件现提取（与底稿识别端点同一取法）。

    文字过少或没有金额时，先用致同本地 OCR 补原件文字；仍不够且图像兜底打开时，再取页面图像。
    """
    from app.models.attachment_models import Attachment
    from app.services.attachment_content_extractor import extract
    from app.services.voucher_evidence_extract import image_input_supported, text_needs_vision, vision_images
    from app.services.workpaper_evidence_intake import _local_file

    att = (await db.execute(
        sa.select(Attachment).where(Attachment.id == attachment_id, Attachment.is_deleted == sa.false())
    )).scalar_one_or_none()
    if att is None:
        return "", "附件已删除", []
    name = att.file_name or ""
    content: bytes | None = None
    if (att.ocr_text or "").strip():
        text, error = att.ocr_text, ""
    else:
        path = await _local_file(db, att.id, att.project_id, att.storage_type, att.file_path)
        if path is not None:
            result = await extract(path, name)
        else:
            from app.workers.attachment_ocr_worker import extract_attachment

            content, fetch_error = await _original_bytes(db, att)
            if content is None:
                return "", fetch_error, []
            result = await extract_attachment(name, content)
        text = result.text or ""
        error = "" if text.strip() else (result.error or "没有识别出文字")
    images: list[tuple[str, bytes]] = []
    if text_needs_vision(text):
        if content is None:
            content, fetch_error = await _original_bytes(db, att)
            if content is None and not text.strip():
                return "", fetch_error or error, []
        if content is not None:
            from app.services import gt_notes_ocr

            updated = await gt_notes_ocr.enrich_voucher_text(name, content, text)
            if updated.strip() and updated != text:
                text = updated
                error = ""
    if text_needs_vision(text) and image_input_supported():
        if content is None:
            content, _ = await _original_bytes(db, att)
        images = vision_images(name, content)
    return text, error, images


async def _recognize_text(
    text: str, *, role: str = "auditor", images: list[tuple[str, bytes]] | None = None,
) -> Recognized:
    """走已登记任务 ``voucher.evidence_extract``（脱敏、本机/内网）。文字不够时带页面图像；失败退回规则解析。"""
    from app.services.voucher_evidence_extract import extract_from_text

    return (await extract_from_text(text, role=role, images=images)).recognized


async def _fill_rows(
    db: AsyncSession, project_id: UUID, user: Any, places: list[Place], *, file_name: str, text: str,
    suggestions_for=None,
) -> tuple[int, int, int, list[str]]:
    """把说明写进各抽凭表行。返回 (写了几行, 已写过几行, 没有可写栏的行数, 无编辑权限的底稿编号)。

    ``suggestions_for`` 给出这一行的 ``_gt.ai``。写回仍走 ``ChecklistResponseWriter``，不改核对列。
    """
    from app.services.checklist_response_writer import ChecklistResponseWriter
    from app.services.voucher_sampling_batch import target_by_item

    live = [p for p in places if p.status != ROW_MISSING and p.entry_id]
    wp_ids = list(dict.fromkeys(p.wp_id for p in live))
    writable, denied = await _writable(db, user, wp_ids)
    filled = unchanged = no_column = 0
    for wp_id in writable:
        writer = await ChecklistResponseWriter.for_workpaper(
            db, UUID(wp_id), expected_project_id=project_id, updated_by=user.id,
        )
        by_entry: dict[str, list[Place]] = {}
        for p in live:
            if p.wp_id == wp_id:
                by_entry.setdefault(p.entry_id, []).append(p)
        for entry_id, group in by_entry.items():
            target = target_by_item(group[0].item_id)
            mirror = bool(target and target.mirror_conclusion)
            stored = (await db.execute(
                sa.text("SELECT remark, conclusion FROM checklist_responses WHERE wp_id = CAST(:wp AS uuid) AND item_id = :item"),
                {"wp": wp_id, "item": entry_id},
            )).first()
            if stored is None:
                continue
            new_text, n_filled, n_same, n_none = fill_payload(
                stored[1] if mirror and stored[1] else stored[0], group,
                indexed=bool(target and target.shape == "indexed"), file_name=file_name, text=text,
                suggestions_for=suggestions_for,
            )
            filled += n_filled
            unchanged += n_same
            no_column += n_none
            if new_text is not None:
                await writer.upsert(entry_id, remark=new_text)
                if mirror:
                    await writer.upsert(entry_id, conclusion=new_text)
    return filled, unchanged, no_column, _codes(places, denied)


def fill_payload(
    stored: str | None, places: list[Place], *, indexed: bool, file_name: str, text: str,
    suggestions_for=None,
) -> tuple[str | None, int, int, int]:
    """在一份抽凭表内容里给台账行写说明。返回 (新内容或 None=未改, 写了几行, 已写过几行, 没有可写栏的行数)。

    位置上的行与台账里的不是同一笔（读台账后页面删过行、改过行）就不写。
    ``suggestions_for(place)`` 非空时，把建议写进该行 ``_gt.ai``，核对列保持原样。
    """
    from app.services.voucher_check_criteria import write_row_ai

    payload = parse_payload(stored)
    if indexed:
        rows = [(places[0].entry_id, 0, payload)] if isinstance(payload, dict) else []
    else:
        rows = iter_rows(payload)
    counts = {FILLED: 0, SAME: 0, NO_COLUMN: 0}
    changed = False
    for place in places:
        row = next((r for c, i, r in rows if c == place.facts.container and i == place.facts.index), None)
        if row is None or not same_voucher_row(row_facts(place.facts.container, place.facts.index, row), place.facts):
            continue
        status = fill_evidence(row, file_name, text)
        ai_written = bool(suggestions_for) and write_row_ai(row, suggestions_for(place))
        if status == FILLED or ai_written:
            changed = True
            counts[FILLED] += 1
        else:
            counts[status] += 1
    new_text = json.dumps(payload, ensure_ascii=False) if changed else None
    return new_text, counts[FILLED], counts[SAME], counts[NO_COLUMN]


async def recognize_voucher(db: AsyncSession, project_id: UUID, user: Any, *, voucher_key: str) -> dict[str, Any]:
    """识别这张凭证挂的电子凭证，与账面比对，并把说明写进抽中它的每张抽凭表行。"""
    from app.services.attachment_ocr_writeback import writeback_ocr_to_linked_attachment

    c, key, places = await _voucher_places(db, project_id, user, voucher_key)
    attachments = (await voucher_evidence(db, project_id, [key], c.visible)).get(key, [])
    if not attachments:
        raise HTTPException(status_code=400, detail="这张凭证还没有挂电子凭证附件")
    vk = VoucherKey.from_str(key)
    info = await voucher_ledger_facts(db, project_id, c.year, key)
    wanted: list[Decimal] = [info.get("debit_total") or Decimal("0"), info.get("credit_total") or Decimal("0")]
    wanted += [abs(to_decimal(p.facts.amount)) for p in places if p.facts.amount]
    results = []
    for att in attachments:
        text, error, images = await _attachment_text(db, UUID(att["id"]))
        rec = await _recognize_text(text, role=_role_name(user), images=images)
        if images and rec.method == "llm":
            error = ""  # 没有文字层但页面图像认出了字段，不再算作无法判定
        result = compare(rec, vk, wanted)
        overall = verdict(result)
        if text.strip():
            await writeback_ocr_to_linked_attachment(
                db, attachment_id=UUID(att["id"]), wp_id=UUID(att["wp_ids"][0]), ocr_text=text,
                extracted_fields=rec.as_fields(), confidence=0.8 if rec.method == "llm" else 0.4,
            )
        results.append({"attachment_id": att["id"], "file_name": att["file_name"], "rec": rec,
                        "compare": result, "verdict": overall, "error": error})
    rank = {"consistent": 0, "undetermined": 1, "inconsistent": 2}
    best = min(results, key=lambda r: (bool(r["error"]), rank[r["verdict"]]))
    shown, against = describe(best["rec"], best["compare"])
    if best["error"]:
        shown, against = "", f"无法判定（{best['error']}）"
    from datetime import datetime, timezone

    from app.services.voucher_check_criteria import (
        build_ai_suggestions,
        criteria_from_recognized,
        ledger_for_sample,
        row_style_for_place,
    )

    # 判据用这张凭证全部附件的识别结果：凭证给审核人和分录，发票、回单给单据日期和往来单位（R8.3）
    recognized = criteria_from_recognized([r["rec"] for r in results if not r["error"]] or [best["rec"]])
    stamp = datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    def suggestions_for(place: Place) -> dict:
        from app.services.voucher_recognized_criteria import build_fill_suggestions

        style = row_style_for_place(place.item_id, place.facts.side, place.facts.container)
        verdicts = build_ai_suggestions(style, recognized, ledger_for_sample(info, vk.voucher_date, place.facts), at=stamp)
        return {**verdicts, **build_fill_suggestions(style, recognized, at=stamp)}

    filled, unchanged, no_column, denied = await _fill_rows(
        db, project_id, user, places, file_name=best["file_name"],
        text=evidence_text(best["file_name"], shown, against),
        suggestions_for=suggestions_for,
    )
    await db.commit()
    return {
        "voucher_key": key,
        "verdict": best["verdict"],
        "label": VERDICT_LABELS[best["verdict"]],
        "compare": best["compare"],
        "fields": best["rec"].as_fields(),
        "file_name": best["file_name"],
        "filled": filled,
        "unchanged": unchanged,
        "no_column": no_column,
        "denied": denied,
        "attachments": [
            {"attachment_id": r["attachment_id"], "file_name": r["file_name"], "verdict": r["verdict"],
             "label": VERDICT_LABELS[r["verdict"]], "error": r["error"]}
            for r in results
        ],
        "message": _fill_message(filled, unchanged, no_column),
    }


def _fill_message(filled: int, unchanged: int, no_column: int) -> str:
    parts = []
    if filled:
        parts.append(f"写入 {filled} 行")
    if unchanged:
        parts.append(f"{unchanged} 行已写过")
    if no_column:
        parts.append(f"{no_column} 行所在的表没有说明栏，只挂了附件")
    return "，".join(parts or ["抽凭表里没有找到这张凭证的行"]) + "；核对项未勾选"

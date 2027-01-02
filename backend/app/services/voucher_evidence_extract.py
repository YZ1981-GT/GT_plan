"""凭证附件识别：登记任务 ``voucher.evidence_extract``。

文本够用就只走文本。文字不够时调用方应先做致同 OCR，这里仍是图像兜底：
文字少于 50 字或认不出金额时，调用方给了页面图像（PDF 渲染页 / 原图）
且开关 ``VOUCHER_VISION_ENABLED`` 打开，就先带图识别；带图失败退回纯文字识别，再不行退回规则解析。
图片只能发往本机或所内模型，由 ``chat_completion_result`` 拦截。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from app.services.ai_task_executor import invoke_ai_task
from app.services.ai_task_verifier import _json_object
from app.services.ocr_fields_partition import SOURCE_SAMPLING_LEDGER, build_merged_ocr_cache
from app.services.voucher_identity import norm_date, norm_text
from app.services.voucher_sampling_ledger_match import Recognized, from_llm, from_text

logger = logging.getLogger(__name__)

VISION_MIN_CHARS = 50
VISION_MAX_IMAGES = 3
_AMOUNT = re.compile(
    r"(?<![\d.])(\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+\.\d{1,2})(?![\d.])"
)
NOTE_VISION_OFF = "识别文字过少或没有金额：图像识别已关闭，只用文字识别"
NOTE_NO_IMAGES = "识别文字过少或没有金额：没有可用的页面图像，只用文字识别"
NOTE_VISION_USED = "识别文字过少或没有金额，已结合页面图像识别"
NOTE_VISION_FAILED = "识别文字过少或没有金额：页面图像识别失败，已退回文字识别"


@dataclass(frozen=True)
class ExtractResult:
    recognized: Recognized
    note: str = ""


def text_needs_vision(text: str) -> bool:
    body = (text or "").strip()
    if len(body) < VISION_MIN_CHARS:
        return True
    return _AMOUNT.search(body) is None


def image_input_supported() -> bool:
    """图像兜底开关（``VOUCHER_VISION_ENABLED``）。"""
    from app.core.config import settings

    return bool(settings.VOUCHER_VISION_ENABLED)


def vision_images(
    file_name: str, content: bytes | None, *, pages: list[int] | None = None,
) -> list[tuple[str, bytes]]:
    """按文件取送模型的页面图像：PDF 渲染前几页（``pages`` 为 0 起页号），PNG / JPEG 用原字节。

    其他类型、内容与扩展名对不上或 PDF 打不开时返回空表，调用方只用文字识别。
    """
    if not content:
        return []
    suffix = (file_name or "").rsplit(".", 1)[-1].lower() if "." in (file_name or "") else ""
    if suffix == "pdf":
        from app.services.attachment_content_extractor import render_pdf_pages_png

        try:
            pngs = render_pdf_pages_png(content, pages, max_pages=VISION_MAX_IMAGES)
        except Exception as exc:  # noqa: BLE001 — 坏 PDF 不阻断文字识别
            logger.info("凭证 PDF 渲染页面图像失败 error_type=%s", type(exc).__name__)
            return []
        return [("image/png", png) for png in pngs]
    if suffix == "png" and content.startswith(b"\x89PNG"):
        return [("image/png", content)]
    if suffix in {"jpg", "jpeg"} and content.startswith(b"\xff\xd8"):
        return [("image/jpeg", content)]
    return []


def merge_recognition(existing, rec: Recognized) -> dict:
    """把本次识别写进抽凭来源分区，不覆盖其他来源。"""
    return build_merged_ocr_cache(
        existing,
        fields=rec.as_fields(),
        meta={"task": "voucher.evidence_extract"},
        confidence=0.8 if rec.method == "llm" else 0.4,
        source=SOURCE_SAMPLING_LEDGER,
    )


def _from_document(parsed: dict) -> Recognized:
    rec = from_llm(parsed)
    if not rec.voucher_no:
        rec.voucher_no = norm_text(parsed.get("doc_no"))
    if not rec.voucher_date:
        rec.voucher_date = norm_date(parsed.get("date"))
    if not rec.amounts:
        amount = parsed.get("amount")
        extra = from_llm({"amount": amount}) if amount not in (None, "", 0, "0") else None
        if extra and extra.amounts:
            rec.amounts = extra.amounts
            rec.strict_amount = True
    if not rec.summary:
        rec.summary = norm_text(parsed.get("summary"))[:200]
    _document_fields(rec, parsed)
    return rec if (rec.voucher_no or rec.voucher_date or rec.amounts) else Recognized(method="llm")


_DOC_TYPES = frozenset({"bank_receipt", "invoice", "shipping", "statement", "contract", "voucher"})
_ACCOUNT_CODE = re.compile(r"^\d{4}(?:[.\-]\d+)*$")


def _document_fields(rec: Recognized, parsed: dict) -> None:
    """保留提示词要求返回、原先解析时丢掉的单据级字段（R8.1）。

    记账凭证只收审核人、所附张数、分录；其余单据只收号码、日期、金额、对方单位。
    分录科目只收科目编码：模型常返回「应收账款」这类名称，拿名称和账面编码比会误判科目不符。
    """
    doc_type = norm_text(parsed.get("documentType")).lower()
    rec.doc_type = doc_type if doc_type in _DOC_TYPES else ""
    if rec.doc_type == "voucher" or (not rec.doc_type and norm_text(parsed.get("voucherNo"))):
        rec.reviewer = norm_text(parsed.get("reviewer"))
        try:
            count = int(str(parsed.get("attachmentCount") or "0").strip())
        except ValueError:
            count = 0
        rec.voucher_attachment_count = count if count > 0 else None
        rec.lines = _voucher_lines(parsed.get("lines"))
        return
    rec.doc_no = norm_text(parsed.get("doc_no"))
    rec.doc_date = norm_date(parsed.get("date"))
    amount = from_llm({"amount": parsed.get("amount")}).amounts if parsed.get("amount") not in (None, "", 0, "0") else []
    rec.doc_amount = amount[0] if amount else None
    rec.counterparty = norm_text(parsed.get("counterparty"))


def _voucher_lines(raw: object) -> list[dict]:
    out: list[dict] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        account = norm_text(item.get("account"))
        debit = from_llm({"amount": item.get("debit")}).amounts if item.get("debit") not in (None, "", 0, "0") else []
        credit = from_llm({"amount": item.get("credit")}).amounts if item.get("credit") not in (None, "", 0, "0") else []
        if not _ACCOUNT_CODE.match(account) or bool(debit) == bool(credit):
            continue
        out.append({"account": account, "side": "D" if debit else "C", "amount": str((debit or credit)[0])})
    return out


def _prompt(text: str, images: list[tuple[str, bytes]] | None) -> str:
    if not images:
        return f"识别文字：\n{text[:8000]}"
    body = text[:8000] if (text or "").strip() else "（没有文字层）"
    return f"识别文字：\n{body}\n\n另附单据页面图像 {len(images)} 张；文字缺失或不清时以图像为准。"


async def _llm_extract(
    text: str, *, role: str, images: list[tuple[str, bytes]] | None,
) -> Recognized | None:
    """调用一次登记任务；没认出凭证号、日期、金额中的任何一项就返回 None。"""
    try:
        invocation = await invoke_ai_task(
            "voucher.evidence_extract",
            user_prompt=_prompt(text, images),
            role=role,
            action="draft",
            temperature=0.1,
            images=images or None,
        )
        parsed = _json_object(invocation.result.text or "")
        if invocation.result.succeeded and isinstance(parsed, dict):
            rec = _from_document(parsed)
            if rec.voucher_no or rec.voucher_date or rec.amounts:
                return rec
        logger.info(
            "凭证识别任务未产出字段 with_images=%s status=%s error_code=%s",
            bool(images), invocation.result.status.value, invocation.result.error_code,
        )
    except Exception as exc:  # noqa: BLE001 — 未登记、角色被拒或模型失败都退回下一级
        logger.info("凭证识别任务失败 with_images=%s error_type=%s", bool(images), type(exc).__name__)
    return None


async def extract_from_text(
    text: str,
    *,
    role: str = "auditor",
    images: list[tuple[str, bytes]] | None = None,
    vision_enabled: bool | None = None,
) -> ExtractResult:
    """``images`` 为 (mime, 字节)，只在文字不够时使用，最多送 ``VISION_MAX_IMAGES`` 张。

    ``vision_enabled`` 为 None 时读开关 ``VOUCHER_VISION_ENABLED``。
    """
    enabled = image_input_supported() if vision_enabled is None else vision_enabled
    note = ""
    if text_needs_vision(text):
        pictures = list(images or [])[:VISION_MAX_IMAGES]
        if not enabled:
            note = NOTE_VISION_OFF
        elif not pictures:
            note = NOTE_NO_IMAGES
        else:
            rec = await _llm_extract(text, role=role, images=pictures)
            if rec is not None:
                return ExtractResult(rec, NOTE_VISION_USED)
            note = NOTE_VISION_FAILED
    if not (text or "").strip():
        return ExtractResult(Recognized(method="none"), note)
    rec = await _llm_extract(text, role=role, images=None)
    return ExtractResult(rec if rec is not None else from_text(text), note)

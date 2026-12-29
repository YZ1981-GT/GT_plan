"""凭证附件识别：登记任务 ``voucher.evidence_extract``。

文本够用就只走文本。文字少于 50 字或认不出金额时，本应把页面图片交给支持图片的模型；
当前 ``chat_completion_result`` 只收文本，这种情况跳过并在结果里说明。``vision_enabled=False`` 关闭兜底。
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
_AMOUNT = re.compile(
    r"(?<![\d.])(\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+\.\d{1,2})(?![\d.])"
)
_VISION_SKIPPED = "识别文字过少或没有金额，图像兜底已跳过：当前模型不接受图片"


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
    """平台对话入口只接受字符串。没有图片通道时不能把扫描页发给模型。"""
    return False


def vision_skip_note(*, needed: bool, enabled: bool, supported: bool) -> str:
    if needed and enabled and not supported:
        return _VISION_SKIPPED
    return ""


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
    return rec if (rec.voucher_no or rec.voucher_date or rec.amounts) else Recognized(method="llm")


async def extract_from_text(
    text: str,
    *,
    role: str = "auditor",
    vision_enabled: bool = True,
    image_supported: bool | None = None,
) -> ExtractResult:
    supported = image_input_supported() if image_supported is None else image_supported
    note = vision_skip_note(
        needed=text_needs_vision(text), enabled=vision_enabled, supported=supported,
    )
    if not (text or "").strip():
        return ExtractResult(Recognized(method="none"), note)
    try:
        invocation = await invoke_ai_task(
            "voucher.evidence_extract",
            user_prompt=f"识别文字：\n{text[:8000]}",
            role=role,
            action="draft",
            temperature=0.1,
        )
        parsed = _json_object(invocation.result.text or "")
        if invocation.result.succeeded and isinstance(parsed, dict):
            rec = _from_document(parsed)
            if rec.voucher_no or rec.voucher_date or rec.amounts:
                return ExtractResult(rec, note)
    except Exception as exc:  # noqa: BLE001 — 未登记、角色被拒或模型失败都退回规则
        logger.info("凭证识别任务未产出字段，改用规则解析 error_type=%s", type(exc).__name__)
    return ExtractResult(from_text(text), note)

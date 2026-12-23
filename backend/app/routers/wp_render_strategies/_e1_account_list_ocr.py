"""E1 货币资金 — 已开立银行结算账户清单 OCR 识别端点

POST /api/workpapers/{wp_id}/e1/account-list-ocr
Content-Type: multipart/form-data
Body: file (PDF/image)

上传人行/基本户开户行打印的《已开立银行结算账户清单》，
OCR + LLM 提取账户行，供前端确认后回填 E1-10。
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.deps import get_current_user
from app.models.core import User
from app.services.attachment_ocr_writeback import finalize_linked_ocr_writeback, parse_optional_uuid
from app.services.llm_client import chat_completion
from app.services.unified_ocr_service import UnifiedOCRService
from app.services.workpaper_evidence_intake import (
    OcrIntakeOptions,
    intake_ocr_upload,
    ocr_intake_options,
    parse_workpaper_id,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["e1-ocr"])

ACCOUNT_ROW_SCHEMA = {
    "bank": "开户银行名称",
    "accountNo": "账号",
    "accountType": "账户性质（基本/一般/专用/临时等）",
    "accountStatus": "账户状态（正常/已注销/久悬等）",
    "openDate": "开户日期(YYYY-MM-DD)",
    "closeDate": "销户日期(YYYY-MM-DD，无则空)",
}

_EMPTY_FIELDS: dict[str, Any] = {
    "entityName": "",
    "printDate": "",
    "accounts": [],
}

_LLM_SYSTEM_PROMPT = (
    "你是注册会计师审计助手，专长于解读中国人民银行或商业银行出具的"
    "《已开立银行结算账户清单》。\n"
    "请从OCR文本中提取账户清单，严格返回JSON：\n"
    "{\n"
    '  "entityName": "清单上的单位/企业名称",\n'
    '  "printDate": "打印/查询日期 YYYY-MM-DD",\n'
    '  "accounts": [ '
    + json.dumps(ACCOUNT_ROW_SCHEMA, ensure_ascii=False)
    + " ]\n"
    "}\n"
    "规则：\n"
    "1. accounts 尽量提取清单中的全部账户；不要虚构未出现的账号。\n"
    "2. 日期统一 YYYY-MM-DD；无法判断留空。\n"
    "3. accountStatus 优先用原文；无则根据销户日期推断（有销户日填已注销，否则正常）。\n"
    "4. accountType 尽量规范为：基本存款账户/一般存款账户/专用存款账户/临时存款账户。"
)


class E1AccountListOcrResponse(BaseModel):
    attachment_id: str
    ocr_text: str
    extracted_fields: dict
    confidence: float
    reused: bool = False
    written_back: bool = False
    governed: bool = False
    requires_human_confirmation: bool = True


def _parse_llm_json(raw: str) -> dict:
    json_str = (raw or "").strip()
    if "```json" in json_str:
        json_str = json_str.split("```json", 1)[1].split("```", 1)[0].strip()
    elif "```" in json_str:
        json_str = json_str.split("```", 1)[1].split("```", 1)[0].strip()
    parsed = json.loads(json_str)
    return parsed if isinstance(parsed, dict) else {}


def _normalize_accounts(raw: Any) -> list[dict[str, str]]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return []
    if not isinstance(raw, list):
        return []
    rows: list[dict[str, str]] = []
    keys = ("bank", "accountNo", "accountType", "accountStatus", "openDate", "closeDate")
    for item in raw:
        if not isinstance(item, dict):
            continue
        row = {k: str(item.get(k) or "").strip() for k in keys}
        if not row["bank"] and not row["accountNo"]:
            continue
        if not row["accountStatus"]:
            row["accountStatus"] = "已注销" if row["closeDate"] else "正常"
        rows.append(row)
    return rows


def _normalize_fields(parsed: dict) -> dict[str, Any]:
    return {
        "entityName": str(parsed.get("entityName") or "").strip(),
        "printDate": str(parsed.get("printDate") or "").strip(),
        "accounts": _normalize_accounts(parsed.get("accounts")),
    }


@router.post("/api/workpapers/{wp_id}/e1/account-list-ocr", response_model=E1AccountListOcrResponse)
async def e1_account_list_ocr(
    wp_id: str,
    file: UploadFile = File(...),
    attachment_id: str | None = Form(None),
    force_reocr: bool = Form(False),
    options: OcrIntakeOptions = Depends(ocr_intake_options),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> E1AccountListOcrResponse:
    """上传《已开立银行结算账户清单》，OCR + AI 提取账户行供 E1-10 确认回填。"""
    wp_uuid = parse_workpaper_id(wp_id)
    allowed = (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp")
    filename = file.filename or "account-list.pdf"
    suffix = Path(filename).suffix.lower()
    if parse_optional_uuid(attachment_id) is None and suffix not in allowed:
        raise HTTPException(400, f"不支持的文件类型: {suffix}，仅支持 {allowed}")

    src = await intake_ocr_upload(
        db, wp_id=wp_uuid, file=file, attachment_id=attachment_id, force_reocr=force_reocr,
        user=_user, native_type="support", native_prefix="E1", options=options,
    )
    if src.reused is not None:
        fields = src.reused["extracted_fields"] or {}
        return E1AccountListOcrResponse(
            attachment_id=str(src.attachment_id),
            ocr_text=src.reused["ocr_text"],
            extracted_fields=fields,
            confidence=float(src.reused.get("confidence") or 0),
            reused=True,
            written_back=False,
        )

    linked_att_id = src.attachment_id
    out_attachment_id = str(linked_att_id)
    file_path = src.path

    ocr_text = ""
    try:
        ocr_result = await UnifiedOCRService().recognize(str(file_path))
        ocr_text = ocr_result.get("text", "") or ""
    except Exception as e:  # noqa: BLE001
        logger.warning("E1 account-list OCR failed for %s: %s", wp_id, e)
        await finalize_linked_ocr_writeback(
            db, wp_id=wp_uuid, linked_att_id=linked_att_id, temp_id=out_attachment_id,
            ocr_text="", extracted_fields={}, confidence=0.0,
        )
        return E1AccountListOcrResponse(
            attachment_id=out_attachment_id,
            ocr_text="",
            extracted_fields=dict(_EMPTY_FIELDS),
            confidence=0,
        )

    if not ocr_text.strip():
        await finalize_linked_ocr_writeback(
            db, wp_id=wp_uuid, linked_att_id=linked_att_id, temp_id=out_attachment_id,
            ocr_text="", extracted_fields={}, confidence=0.0,
        )
        return E1AccountListOcrResponse(
            attachment_id=out_attachment_id,
            ocr_text="",
            extracted_fields=dict(_EMPTY_FIELDS),
            confidence=0,
        )

    extracted_fields = dict(_EMPTY_FIELDS)
    confidence = 0.0
    try:
        messages = [
            {"role": "system", "content": _LLM_SYSTEM_PROMPT},
            {"role": "user", "content": f"OCR文本：\n{ocr_text[:12000]}"},
        ]
        llm_result = await chat_completion(messages=messages, temperature=0.1, max_tokens=5000)
        raw = llm_result if isinstance(llm_result, str) else str(llm_result)
        extracted_fields = _normalize_fields(_parse_llm_json(raw))
        accounts = extracted_fields.get("accounts") or []
        filled = (1 if extracted_fields.get("entityName") else 0) + (1 if accounts else 0)
        # 账户越多通常越完整，轻微加权
        confidence = round(min(1.0, filled / 2 + min(len(accounts), 10) * 0.03), 2)
    except Exception as e:  # noqa: BLE001
        logger.warning("E1 account-list LLM extraction failed for %s: %s", wp_id, e)
        # 文字已识别出来、只是字段提取失败：文字照常回写附件，不标识别失败
        await finalize_linked_ocr_writeback(
            db, wp_id=wp_uuid, linked_att_id=linked_att_id, temp_id=out_attachment_id,
            ocr_text=ocr_text, extracted_fields={}, confidence=0.0,
        )
        return E1AccountListOcrResponse(
            attachment_id=out_attachment_id,
            ocr_text=ocr_text,
            extracted_fields=dict(_EMPTY_FIELDS),
            confidence=0,
        )

    out_attachment_id, written = await finalize_linked_ocr_writeback(
        db,
        wp_id=wp_uuid,
        linked_att_id=linked_att_id,
        temp_id=out_attachment_id,
        ocr_text=ocr_text,
        extracted_fields=extracted_fields,
        confidence=confidence,
    )
    return E1AccountListOcrResponse(
        attachment_id=out_attachment_id,
        ocr_text=ocr_text,
        extracted_fields=extracted_fields,
        confidence=confidence,
        written_back=written,
    )

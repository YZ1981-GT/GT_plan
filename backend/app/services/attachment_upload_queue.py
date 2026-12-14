"""附件上传后的后台提取排队挂点（spec ocr-unified-source-closure 任务 3）。

从 ``attachment_service`` 抽出（行数门禁：主文件 1322 > whitelist 1309，新逻辑抽伴生）。
判定与排队逻辑保持单一入口：上传成功路径调 :func:`queue_background_extraction`。
"""
def queue_background_extraction(result: dict, file_name: str) -> dict:
    """上传成功后挂后台内容提取。

    - unsupported 类型（zip 等）不排队：worker 的认领条件只认 ocr_status=pending，
      保持 processing/pending 都会成僵尸，故直接标 completed（无正文 = 该类型
      不支持提取的如实形态，需求 1.6）；
    - 其余经统一唤醒表 wake_worker（不 import worker 模块），回执加 extraction_queued。
    """
    from app.core.worker_wakeup import wake_worker
    from app.services.attachment_content_extractor import classify

    kind = classify("", file_name)
    if kind == "unsupported":
        result["ocr_status"] = "completed"
        result["extraction_queued"] = False
        return result
    # 其余类型（含 PDF——文字层/扫描/混合分流要读文件内容，留给 worker 判定）一律排队
    wake_worker("attachment_ocr_worker")
    result["extraction_queued"] = True
    return result
# ------------------------------------------------------------------
# 函证回函 OCR 启发式抽取（自 attachment_service 抽出，行数门禁；算法不变）
# ------------------------------------------------------------------
import re
from uuid import UUID

import sqlalchemy as sa

_AMOUNT_PATTERNS: list[str] = [
    r"(?:余额|金额|合计|总计|balance|amount)[：:\s]*([¥￥]?\s*[\d,]+\.?\d*)",
    r"([¥￥]\s*[\d,]+\.?\d*)",
    r"(\d{1,3}(?:,\d{3})*\.?\d{0,2})\s*(?:元|万元)",
]

_DATE_PATTERNS: list[str] = [
    r"(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}[日]?)",
    r"(\d{4}年\d{1,2}月\d{1,2}日)",
]

_ENTITY_PATTERNS: list[str] = [
    r"(?:单位|公司|银行|entity|company)[：:\s]*(.{2,30}?)(?:\n|$|，|,)",
    r"(?:致|to)[：:\s]*(.{2,30}?)(?:\n|$)",
]

#: 未治理启发式抽取的响应标记（P2-⑤）：正则抽取的金额/日期/主体是 **辅助线索**，
#: 未经 AI-gate / citation 治理，**必须经人工确认后** 才能进入任何正式底稿/结论。
_HEURISTIC_GOVERNANCE_MARKER: dict = {
    "governed": False,
    "requires_human_confirmation": True,
    "note": (
        "启发式正则抽取，仅供参考线索；未经 AI-gate/citation 治理。"
        "在进入任何正式底稿或函证结论前必须由具备权限的人工核对确认。"
    ),
}


async def extract_confirmation_reply(db, attachment_id: UUID) -> dict:
    """从函证回函中提取关键信息（启发式辅助，非治理结论）。

    返回值恒含 ``governed=False`` / ``requires_human_confirmation=True`` 标记：本函数用正则
    从 OCR 文本抽取金额/日期/主体，是 **辅助线索** 而非正式结论；其输出未经 AI-gate 治理，
    若要进入正式底稿/函证结论必须先由人工核对确认（P2-⑤）。抽取算法本身不变。
    """
    from app.models.attachment_models import Attachment

    result = await db.execute(
        sa.select(Attachment).where(Attachment.id == attachment_id)
    )
    att = result.scalar_one_or_none()
    if not att:
        raise ValueError("附件不存在")

    ocr_text = att.ocr_text or ""
    if not ocr_text.strip():
        return {
            "attachment_id": str(att.id),
            "reply_amount": None,
            "reply_date": None,
            "reply_entity": None,
            "confidence": "low",
            "message": "OCR 文本为空，请先完成 OCR 识别",
            **_HEURISTIC_GOVERNANCE_MARKER,
        }

    reply_amount = None
    for pattern in _AMOUNT_PATTERNS:
        match = re.search(pattern, ocr_text)
        if match:
            raw = match.group(1).replace(",", "").replace("¥", "").replace("￥", "").strip()
            try:
                reply_amount = float(raw)
            except ValueError:
                pass
            if reply_amount is not None:
                break

    reply_date = None
    for pattern in _DATE_PATTERNS:
        match = re.search(pattern, ocr_text)
        if match:
            reply_date = match.group(1)
            break

    reply_entity = None
    for pattern in _ENTITY_PATTERNS:
        match = re.search(pattern, ocr_text)
        if match:
            reply_entity = match.group(1).strip()
            break

    found_count = sum(1 for value in [reply_amount, reply_date, reply_entity] if value is not None)
    confidence = "high" if found_count == 3 else "medium" if found_count >= 1 else "low"

    return {
        "attachment_id": str(att.id),
        "reply_amount": reply_amount,
        "reply_date": reply_date,
        "reply_entity": reply_entity,
        "confidence": confidence,
        "message": f"提取到 {found_count}/3 个字段",
        **_HEURISTIC_GOVERNANCE_MARKER,
    }
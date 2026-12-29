"""底稿页 OCR → 附件证据链回流（Req5 / Wave 6）。

spec: attachment-workpaper-linkage-convergence Task 7.1

试点路径：``/d4/contract-ocr``、``/f2/contract-ocr``。
- 仅当附件已关联到底稿时写入 ``ocr_text`` / ``ocr_fields_cache``
- 恒 ``governed=False`` / ``requires_human_confirmation=True``（不落业务数据）
- 已有 OCR 可复用；``force=True`` 时重新识别覆盖
- fail-open：写入失败不阻断 OCR 主响应
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.attachment_models import Attachment, AttachmentWorkingPaper
from app.services.ocr_fields_partition import build_merged_ocr_cache, resolve_source

logger = logging.getLogger(__name__)


async def is_attachment_linked_to_wp(
    db: AsyncSession,
    attachment_id: UUID,
    wp_id: UUID,
) -> bool:
    """整稿关联、本底稿证据链接（行级证据，spec attachment-evidence-intake 需求 3.7）或 reference 任一命中即视为已关联。"""
    from app.models.wp_optimization_models import EvidenceLink

    for model in (AttachmentWorkingPaper, EvidenceLink):
        link_cnt = (
            await db.execute(
                sa.select(sa.func.count())
                .select_from(model)
                .where(model.attachment_id == attachment_id, model.wp_id == wp_id)
            )
        ).scalar()
        if int(link_cnt or 0) > 0:
            return True

    ref = (
        await db.execute(
            sa.select(Attachment.id).where(
                Attachment.id == attachment_id,
                Attachment.reference_type == "working_paper",
                Attachment.reference_id == wp_id,
                Attachment.is_deleted == sa.false(),
            )
        )
    ).scalar_one_or_none()
    return ref is not None


async def load_reusable_ocr(
    db: AsyncSession,
    attachment_id: UUID,
) -> dict[str, Any] | None:
    """若附件已有 OCR 文本，返回可复用载荷；否则 None。"""
    att = (
        await db.execute(
            sa.select(Attachment).where(
                Attachment.id == attachment_id,
                Attachment.is_deleted == sa.false(),
            )
        )
    ).scalar_one_or_none()
    if att is None:
        return None
    text = (att.ocr_text or "").strip()
    if not text:
        return None
    cache = att.ocr_fields_cache if isinstance(att.ocr_fields_cache, dict) else {}
    fields = cache.get("extracted_fields") if isinstance(cache.get("extracted_fields"), dict) else dict(cache)
    # 去掉治理标记与下划线元数据（如 worker 的 _extract_meta），避免污染 extracted_fields 视图
    fields = {
        k: v
        for k, v in (fields or {}).items()
        if k not in ("governed", "requires_human_confirmation", "extracted_fields", "ocr_text", "confidence")
        and not str(k).startswith("_")
    }
    confidence = cache.get("confidence", 0.0)
    try:
        confidence = float(confidence or 0.0)
    except (TypeError, ValueError):
        confidence = 0.0
    return {
        "ocr_text": att.ocr_text or "",
        "extracted_fields": fields,
        "confidence": confidence,
        "reused": True,
        "written_back": False,
        "governed": False,
        "requires_human_confirmation": True,
    }


#: 底稿页识别没有得到文字时记进 ``_extract_meta.last_error`` 的原因（附件管理页展示）
WORKPAPER_OCR_EMPTY = "底稿页识别没有得到文字（识别服务不可用，或原件没有可识别的文字）"


def _extract_meta_of(cache: Any) -> dict[str, Any]:
    if isinstance(cache, dict) and isinstance(cache.get("_extract_meta"), dict):
        return dict(cache["_extract_meta"])
    return {}


async def writeback_ocr_to_linked_attachment(
    db: AsyncSession,
    *,
    attachment_id: UUID,
    wp_id: UUID,
    ocr_text: str,
    extracted_fields: dict[str, Any] | None = None,
    confidence: float = 0.0,
    cache_source: str | None = None,
) -> bool:
    """回流 OCR 到已关联附件。未关联 / 失败 / 按保护规则不写 → False（fail-open）。

    保护规则（与 ``attachment_ocr_worker`` 的人工确认保护同口径）：
    - 识别文本已人工确认且确认后未改 ⇒ 不覆盖（否则确认会因全文 sha256 对不上而静默失效）；
    - 本次没识别出文字、附件已有文本 ⇒ 保留原文本与状态（强制重识别失败不清空已有结果）；
    - 写入时保留 ``_extract_meta``（尝试次数等），并把提取记录改为本次底稿页识别；
    - 写入识别文字时换新租约令牌：后台 worker 写回前按 ``attachment_ocr_worker._lease_matches`` 比对
      认领时的令牌，对不上就放弃，不会盖掉本次结果。只记失败原因时令牌不动，在途 worker 仍可交付提取结果。
    """
    try:
        if not await is_attachment_linked_to_wp(db, attachment_id, wp_id):
            return False

        att = (
            await db.execute(
                sa.select(Attachment).where(
                    Attachment.id == attachment_id,
                    Attachment.is_deleted == sa.false(),
                )
            )
        ).scalar_one_or_none()
        if att is None:
            return False

        from app.services.attachment_ocr_text import is_confirmed

        if is_confirmed(att):
            logger.info(
                "event=awp_ocr_writeback_skip_confirmed attachment_id=%s wp_id=%s", attachment_id, wp_id,
            )
            return False
        text = ocr_text or ""
        has_text = bool(text.strip())
        if not has_text and (att.ocr_text or "").strip():
            return False

        meta = _extract_meta_of(att.ocr_fields_cache)
        meta.pop("retry_at", None)
        meta["source"] = "workpaper_ocr"
        meta["extracted_at"] = datetime.now(timezone.utc).isoformat()
        if has_text:
            meta.pop("last_error", None)
            meta.pop("engine", None)  # 路由未告知引擎，宁缺勿造
            meta["method"] = "ocr"
            # 换新令牌而不是删掉：_lease_matches 把「没有令牌」按兼容口径当作匹配，删掉反而放行在途 worker
            meta["lease_token"] = uuid4().hex
        else:
            meta["last_error"] = WORKPAPER_OCR_EMPTY

        fields = dict(extracted_fields or {})
        # 人工确认闸门标记仍写在顶层（不落业务表）。字段按来源放进 by_source，只换本格。
        att.ocr_text = text
        att.ocr_fields_cache = build_merged_ocr_cache(
            att.ocr_fields_cache,
            fields=fields,
            meta=meta,
            confidence=confidence,
            source=resolve_source(fields, cache_source),
        )
        att.ocr_status = "completed" if has_text else "failed"
        await db.flush()
        return True
    except Exception:
        logger.warning(
            "event=awp_ocr_writeback_fail_open attachment_id=%s wp_id=%s",
            attachment_id,
            wp_id,
            exc_info=True,
        )
        return False


async def finalize_linked_ocr_writeback(
    db: AsyncSession,
    *,
    wp_id: UUID,
    linked_att_id: UUID | None,
    temp_id: str,
    ocr_text: str,
    extracted_fields: dict[str, Any] | None,
    confidence: float,
    cache_source: str | None = None,
) -> tuple[str, bool]:
    """统一 OCR 回流收尾：返回 ``(out_attachment_id, written_back)``。

    ``linked_att_id`` 为空时不写库，``out_id`` 用临时 id（现状兼容）。
    """
    if linked_att_id is None:
        return temp_id, False
    written = await writeback_ocr_to_linked_attachment(
        db,
        attachment_id=linked_att_id,
        wp_id=wp_id,
        ocr_text=ocr_text,
        extracted_fields=extracted_fields,
        confidence=confidence,
        cache_source=cache_source,
    )
    if written:
        try:
            await db.commit()
        except Exception:
            logger.warning(
                "event=awp_ocr_writeback_commit_fail_open attachment_id=%s wp_id=%s",
                linked_att_id,
                wp_id,
                exc_info=True,
            )
            written = False
    return str(linked_att_id), written


def parse_optional_uuid(value: str | None) -> UUID | None:
    if not value or not str(value).strip():
        return None
    try:
        return UUID(str(value).strip())
    except (ValueError, TypeError):
        return None


# 识别前建附件的写法统一在 services/workpaper_evidence_intake.py（spec attachment-evidence-intake ADR-AEI-01）：
# 原 provision_wp_linked_attachment 建附件失败时退回临时 id 继续识别，行里存下的 id 在附件表不存在，已删除。

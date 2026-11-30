"""附件证据属性（来源 / 取得日期 / 提供方 / 是否关键证据）的读写与完整状态。

元数据完整门 ``MetadataCompletenessGate`` 只认 ``attachments.metadata_status == 'complete'``，
而上传路径一律写 ``incomplete``、平台此前没有任何入口能补齐这些属性 ⇒ 任何附件都关联
不了正式证据（重大 / 高风险调整批准前必须有证据 ⇒ 这类调整永远批不了）。
2026-11-30 浏览器实测：调整证据弹窗选附件点「关联证据」恒 422「元数据不完整」。

本模块是补齐属性的唯一写入方：改属性与重算 ``metadata_status`` / ``metadata_missing``
在同一处，门禁读到的状态与属性本身不会各说各话。
"""
from __future__ import annotations

from datetime import date, datetime, time, timezone
from typing import Any

from app.models.attachment_models import Attachment

#: 与 ``metadata_gate._REQUIRED_METADATA_FIELDS`` 同一组字段。
#: ``is_key_evidence`` 是 NOT NULL 布尔列（默认 false），「否」也是明确的取值 ⇒ 不算缺失。
REQUIRED_TEXT_FIELDS: tuple[str, ...] = ("source_type", "obtained_at", "provider")

#: 证据来源的可选值（与附件证据属性表单同一组）。
SOURCE_TYPE_OPTIONS: tuple[str, ...] = ("客户提供", "第三方获取", "自行编制")


class EvidenceMetadataError(ValueError):
    """证据属性不合法（路由转 422，信息为中文）。"""


def missing_fields(att: Attachment) -> list[str]:
    missing: list[str] = []
    for name in REQUIRED_TEXT_FIELDS:
        value = getattr(att, name, None)
        if value is None or (isinstance(value, str) and not value.strip()):
            missing.append(name)
    return missing


def projection(att: Attachment) -> dict[str, Any]:
    obtained = att.obtained_at
    return {
        "id": str(att.id),
        "current_version_id": str(att.current_version_id) if att.current_version_id else None,
        "file_name": att.file_name,
        "source_type": att.source_type,
        "provider": att.provider,
        "obtained_date": obtained.date().isoformat() if obtained else None,
        "is_key_evidence": bool(att.is_key_evidence),
        "metadata_status": att.metadata_status,
        # 按属性现算（存量行 metadata_missing 为 NULL）；属性都在但状态未确认 ⇒ 空列表
        "metadata_missing": missing_fields(att) if att.metadata_status != "complete" else [],
    }


def _clean_text(value: str | None, *, label: str, max_len: int) -> str | None:
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    if len(text) > max_len:
        raise EvidenceMetadataError(f"{label}不超过 {max_len} 个字符")
    return text


def apply(
    att: Attachment,
    *,
    source_type: str | None,
    provider: str | None,
    obtained_date: date | None,
    is_key_evidence: bool,
    today: date | None = None,
) -> dict[str, Any]:
    """写入证据属性并重算完整状态；返回投影。只改内存对象，由调用方提交。"""
    source = _clean_text(source_type, label="来源", max_len=50)
    if source is not None and source not in SOURCE_TYPE_OPTIONS:
        raise EvidenceMetadataError(f"来源只能是：{'、'.join(SOURCE_TYPE_OPTIONS)}")
    clean_provider = _clean_text(provider, label="提供方", max_len=200)
    today = today or datetime.now(timezone.utc).date()
    if obtained_date is not None and obtained_date > today:
        raise EvidenceMetadataError("取得日期不能晚于今天")
    # 全部校验通过后才改对象：校验失败不留半截修改
    att.source_type = source
    att.provider = clean_provider
    att.obtained_at = (
        datetime.combine(obtained_date, time.min, tzinfo=timezone.utc) if obtained_date else None
    )
    att.is_key_evidence = bool(is_key_evidence)
    missing = missing_fields(att)
    att.metadata_status = "incomplete" if missing else "complete"
    att.metadata_missing = missing or None
    att.updated_at = datetime.now(timezone.utc)
    return projection(att)

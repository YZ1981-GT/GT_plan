"""附件列表 / 详情的 ``ocr_error``：识别失败原因（2026-12-22 附件联动复盘修复）。

原因由 worker / 手工重试 / 底稿页识别写进 ``ocr_fields_cache._extract_meta.last_error``，此前前端
没有任何地方展示（附件管理页只显示「失败」两个字）。只在失败或等待自动重试时给出，成功后不展示旧原因。
"""
from __future__ import annotations

import uuid

import pytest

from app.models.attachment_models import Attachment
from app.services.attachment_ocr_text import ocr_error_of, ocr_summary


def _att(status: str, cache) -> Attachment:
    return Attachment(
        id=uuid.uuid4(), project_id=uuid.uuid4(), file_name="x.pdf", file_path="x", file_type="pdf",
        file_size=1, ocr_status=status, ocr_fields_cache=cache,
    )


@pytest.mark.parametrize(
    ("status", "cache", "expected"),
    [
        ("failed", {"_extract_meta": {"last_error": "PDF文件已损坏"}}, "PDF文件已损坏"),
        ("pending", {"_extract_meta": {"last_error": "识别服务不可用", "retry_at": "t"}}, "识别服务不可用"),
        ("completed", {"_extract_meta": {"last_error": "旧原因"}}, None),
        ("processing", {"_extract_meta": {"last_error": "旧原因"}}, None),
        ("failed", None, None),
        ("failed", {"_extract_meta": "坏数据"}, None),
    ],
)
def test_ocr_error_only_for_failed_or_retrying(status, cache, expected):
    att = _att(status, cache)
    assert ocr_error_of(att) == expected
    assert ocr_summary(att)["ocr_error"] == expected

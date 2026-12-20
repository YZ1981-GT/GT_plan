"""evidence_refs.context JSONB 列的纯文本拒绝守卫（spec adjustment-evidence-waiver-and-context-fix 需求 R10）。

根因（2026-12-20 实测坐实）：``evidence_refs.context`` 列是 JSONB，但服务层曾把
``request.context``（纯字符串）直接绑定到该列，PG 报
``invalid input syntax for type json`` → HTTP 500。修复后由 ``_context_value`` 统一
转换：None 透传、dict 序列化、合法 JSON 字符串归一化、纯文本拒绝为 422
（METADATA_INCOMPLETE），绝不再 500。

本文件只测纯函数 ``_context_value``，不连库。
"""
from __future__ import annotations

import json

import pytest

from app.services.evidence_governance.evidence_ref_service import _context_value
from app.services.evidence_governance.frozen_contracts import (
    EvidenceErrorCode,
    EvidenceGovernanceError,
)


class TestContextValueCoercion:
    """_context_value 把 context 转成可绑定到 JSONB 列的 JSON 字符串或 None。"""

    def test_none_passes_through(self):
        assert _context_value(None) is None

    def test_dict_serialized_to_json_string(self):
        result = _context_value({"purpose": "adjustment_review_evidence"})
        assert isinstance(result, str)
        assert json.loads(result) == {"purpose": "adjustment_review_evidence"}

    def test_dict_keys_sorted_for_stability(self):
        result = _context_value({"b": 2, "a": 1})
        assert result == '{"a": 1, "b": 2}'

    def test_valid_json_string_normalized(self):
        # 合法 JSON 字符串（即使带多余空白）→ 归一化为 canonical JSON
        result = _context_value('{"purpose":  "test"  }')
        assert isinstance(result, str)
        assert json.loads(result) == {"purpose": "test"}

    def test_json_string_array_normalized(self):
        result = _context_value('[1, 2, 3]')
        assert json.loads(result) == [1, 2, 3]

    def test_plain_text_rejected_with_metadata_incomplete(self):
        # 纯文本不是合法 JSON → 拒绝为 METADATA_INCOMPLETE（422），不再 500
        with pytest.raises(EvidenceGovernanceError) as exc_info:
            _context_value("plain text not json")
        assert exc_info.value.error_code == EvidenceErrorCode.METADATA_INCOMPLETE
        assert exc_info.value.http_status == 422

    def test_empty_string_rejected(self):
        with pytest.raises(EvidenceGovernanceError) as exc_info:
            _context_value("")
        assert exc_info.value.error_code == EvidenceErrorCode.METADATA_INCOMPLETE

    def test_non_dict_non_str_rejected(self):
        # 其他类型（如 int）→ 拒绝
        with pytest.raises(EvidenceGovernanceError) as exc_info:
            _context_value(123)  # type: ignore[arg-type]
        assert exc_info.value.error_code == EvidenceErrorCode.METADATA_INCOMPLETE

    def test_unicode_preserved(self):
        result = _context_value({"说明": "中文值"})
        assert "中文值" in result
        assert json.loads(result) == {"说明": "中文值"}
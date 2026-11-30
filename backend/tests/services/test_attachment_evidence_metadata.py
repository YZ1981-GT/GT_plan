"""附件证据属性补齐（2026-11-30 浏览器实测：平台没有补齐入口 ⇒ 关联证据恒 422）。"""
from __future__ import annotations

import uuid
from datetime import date

import pytest

from app.models.attachment_models import Attachment
from app.services import attachment_evidence_metadata as meta
from app.services.evidence_governance import metadata_gate


def _att(**kw) -> Attachment:
    att = Attachment(id=uuid.uuid4(), project_id=uuid.uuid4(), file_name="证据.pdf", file_path="x")
    att.metadata_status = kw.pop("metadata_status", "incomplete")
    att.metadata_missing = kw.pop("metadata_missing", None)
    att.is_key_evidence = kw.pop("is_key_evidence", False)
    for k, v in kw.items():
        setattr(att, k, v)
    return att


def test_required_fields_match_metadata_gate():
    """补齐判据与元数据门是同一组字段（布尔列 is_key_evidence 恒有取值，不算缺失）。"""
    assert set(meta.REQUIRED_TEXT_FIELDS) | {"is_key_evidence"} == set(metadata_gate._REQUIRED_METADATA_FIELDS)


def test_apply_all_fields_marks_complete():
    att = _att()
    out = meta.apply(att, source_type="客户提供", provider=" 财务部 ", obtained_date=date(2026, 11, 20),
                     is_key_evidence=True, today=date(2026, 11, 30))
    assert att.metadata_status == "complete"
    assert att.metadata_missing is None
    assert att.provider == "财务部"
    assert att.obtained_at.date() == date(2026, 11, 20)
    assert out["metadata_status"] == "complete" and out["metadata_missing"] == []
    assert out["obtained_date"] == "2026-11-20" and out["is_key_evidence"] is True


def test_apply_partial_stays_incomplete_with_missing_list():
    att = _att(metadata_status="complete")
    out = meta.apply(att, source_type="第三方获取", provider="  ", obtained_date=None,
                     is_key_evidence=False, today=date(2026, 11, 30))
    assert att.metadata_status == "incomplete"
    assert att.metadata_missing == ["obtained_at", "provider"]
    assert att.provider is None
    assert out["metadata_missing"] == ["obtained_at", "provider"]


@pytest.mark.parametrize("kwargs, message", [
    ({"source_type": "随便写"}, "来源只能是"),
    ({"obtained_date": date(2026, 12, 1)}, "不能晚于今天"),
    ({"provider": "甲" * 201}, "提供方不超过 200"),
])
def test_apply_rejects_invalid_values_without_mutating(kwargs, message):
    att = _att()
    base = {"source_type": "客户提供", "provider": "财务部", "obtained_date": date(2026, 11, 1), "is_key_evidence": False}
    base.update(kwargs)
    with pytest.raises(meta.EvidenceMetadataError, match=message):
        meta.apply(att, today=date(2026, 11, 30), **base)
    assert att.metadata_status == "incomplete"
    assert att.source_type is None


def test_projection_computes_missing_when_stored_list_is_null():
    """存量行 metadata_missing 为 NULL：投影按属性现算，界面才能写出缺哪几项。"""
    att = _att(source_type="manual")
    assert meta.projection(att)["metadata_missing"] == ["obtained_at", "provider"]

"""合并自动树三码确认合同的无数据库回归。"""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.services.batch_project_execution import (
    BatchApplyRequest,
    _assert_self_reference_confirmations,
)
from app.services.batch_project_plan import _self_reference_confirmations
from app.services.batch_project_workbook import ParsedRow


OWN = "91110000300000000G"
OTHER = "911100002000000005"


def _row(
    row_number: int,
    *,
    company_code: str = OWN,
    parent_company_code: str = OWN,
    ultimate_company_code: str = "",
) -> ParsedRow:
    return ParsedRow(
        row_number=row_number,
        client_name=f"测试企业{row_number}",
        company_code=company_code,
        short_name=f"企业{row_number}",
        audit_year=2025,
        project_type="annual",
        accounting_standard="enterprise",
        parent_company_code=parent_company_code,
        ultimate_company_code=ultimate_company_code,
    )


def test_plan_groups_self_reference_confirmations_by_company_and_kind() -> None:
    confirmations = _self_reference_confirmations([
        _row(4),
        _row(2),
        _row(
            8,
            company_code=OTHER,
            parent_company_code=OTHER,
            ultimate_company_code=OTHER,
        ),
        _row(9, company_code=OTHER, parent_company_code=OWN),
    ])

    by_key = {
        (item["company_code"], item["kind"]): item
        for item in confirmations
    }
    assert set(by_key) == {(OWN, "top"), (OTHER, "ultimate")}
    assert by_key[(OWN, "top")]["row_numbers"] == [2, 4]
    assert by_key[(OTHER, "ultimate")]["row_numbers"] == [8]
    assert "本企业就是上级企业" in by_key[(OWN, "top")]["message"]
    assert "本企业即为最终控制方" in by_key[(OTHER, "ultimate")]["message"]


def test_apply_confirmation_set_must_match_plan_exactly() -> None:
    dependencies = {
        "self_reference_confirmations": [
            {"company_code": OWN, "kind": "top", "row_numbers": [2]},
            {"company_code": OTHER, "kind": "ultimate", "row_numbers": [8]},
        ]
    }
    assert _assert_self_reference_confirmations(
        dependencies, [OTHER, OWN, OWN]
    ) == sorted([OWN, OTHER])

    with pytest.raises(HTTPException) as missing:
        _assert_self_reference_confirmations(dependencies, [OWN])
    assert missing.value.status_code == 409
    assert missing.value.detail["missing_codes"] == [OTHER]
    assert missing.value.detail["unexpected_codes"] == []

    with pytest.raises(HTTPException) as extra:
        _assert_self_reference_confirmations(dependencies, [OWN, OTHER, "EXTRA"])
    assert extra.value.status_code == 409
    assert extra.value.detail["unexpected_codes"] == ["EXTRA"]


def test_apply_request_normalizes_sorts_and_deduplicates_codes() -> None:
    request = BatchApplyRequest(
        validation_id="11111111-1111-4111-8111-111111111111",
        idempotency_key="operation-1",
        confirmed_self_reference_codes=[f"  {OWN.lower()}  ", OTHER, OWN],
    )
    assert request.confirmed_self_reference_codes == sorted([OWN, OTHER])

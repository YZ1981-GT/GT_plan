"""roundtrip_equivalence 的真实执行路径守卫。

spec: onlyoffice-sheet-open-via-published-artifact · task 3.3
"""
from __future__ import annotations

from types import SimpleNamespace

from decimal import Decimal

import pytest

from app.services.workpaper_sync.adapters.base import FieldValue, Projection
from app.services.workpaper_sync.contracts import FieldMode, ValueType
from app.services.workpaper_sync.merge import ValueNormalizationError
from app.services.workpaper_sync.roundtrip_equivalence import (
    assert_roundtrip_equivalent,
)


def test_template_skeleton_extra_uses_shared_identity_predicate() -> None:
    """模板骨架 extra 应被共享判定豁免，且运行时不得出现 NameError。"""
    intended = Projection(
        contract_id="test",
        semantic_version="1",
        document_type="xlsx",
        values={},
        row_keys={},
    )
    extracted = Projection(
        contract_id="test",
        semantic_version="1",
        document_type="xlsx",
        values={"rows/GTROW-D410-0013/label": object()},
        row_keys={},
    )
    contract = SimpleNamespace(all_fields=lambda: [])

    assert_roundtrip_equivalent(
        intended=intended,
        extracted=extracted,
        contract=contract,
    )


def _projection_with(value):
    key = "income_tax_expense_detail_rows/GTROW-N52-0010/remark"
    field = FieldValue(
        stable_key=key,
        value=value,
        value_type=ValueType.text,
        mode=FieldMode.editable,
        row_key="GTROW-N52-0010",
    )
    return Projection(
        contract_id="test",
        semantic_version="1",
        document_type="xlsx",
        values={key: field},
        row_keys={"income_tax_expense_detail_rows": ("GTROW-N52-0010",)},
    )


def test_identical_values_that_violate_declared_type_are_not_drift() -> None:
    """N5 F10 税率 0.25 落在 text 列：提交与反读同为 float ⇒ 反读没有漂移。"""
    assert_roundtrip_equivalent(
        intended=_projection_with(0.25),
        extracted=_projection_with(0.25),
        contract=SimpleNamespace(all_fields=lambda: []),
    )


def test_same_number_in_another_numeric_type_is_not_drift() -> None:
    """公式或 openpyxl 可能把 0.25 读成 Decimal，反读仍是 float。"""
    assert_roundtrip_equivalent(
        intended=_projection_with(Decimal("0.25")),
        extracted=_projection_with(0.25),
        contract=SimpleNamespace(all_fields=lambda: []),
    )


@pytest.mark.parametrize("theirs", [0.3, None, True, "税率"])
def test_different_untyped_values_still_fail_closed(theirs) -> None:
    """原值不同或读不懂仍报原错误，不把两个读不懂的值判成相等。"""
    with pytest.raises(ValueNormalizationError):
        assert_roundtrip_equivalent(
            intended=_projection_with(0.25),
            extracted=_projection_with(theirs),
            contract=SimpleNamespace(all_fields=lambda: []),
        )


def test_refresh_ignores_identical_text_field_floats() -> None:
    """两边都是 float 0.25 时，刷新判据不得把保存打成归一化失败。"""
    from app.services.workpaper_sync.merge import projection_requires_client_refresh

    assert (
        projection_requires_client_refresh(
            settled=_projection_with(0.25),
            incoming=_projection_with(0.25),
            word_only_keys=(),
        )
        is False
    )


def test_refresh_of_different_undeclared_values_asks_reload() -> None:
    """0.25 对 0.3 要求刷新，且不抛 ValueNormalizationError。"""
    from app.services.workpaper_sync.merge import projection_requires_client_refresh

    assert (
        projection_requires_client_refresh(
            settled=_projection_with(0.25),
            incoming=_projection_with(0.3),
            word_only_keys=(),
        )
        is True
    )

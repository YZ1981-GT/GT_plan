"""调整分录科目校验 / 下拉认平台静态标准科目表（spec d5-d6-d7-formula-hub-linkage §9 G4）。

项目建账时 ``account_chart`` 由当时的 ``standard_account_chart.json`` 一次灌入；之后标准表新增的
科目（1124 应收款项融资）在已有项目里没有行 ⇒ 录 D5 调整报「科目编码不存在于标准科目表中: 1124」，
下拉里也选不到。校验与下拉都按「项目标准科目 ∪ 平台静态标准科目表」同口径判定。
"""
from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services.adjustment_service import AdjustmentService


def _db_returning(codes: list[str]):
    result = MagicMock()
    result.fetchall.return_value = [SimpleNamespace(account_code=c) for c in codes]
    db = MagicMock()
    db.execute = AsyncMock(return_value=result)
    return db


@pytest.mark.asyncio
async def test_static_chart_code_accepted_without_project_row():
    db = _db_returning([])
    await AdjustmentService(db)._validate_account_codes(uuid.uuid4(), ["1124", "1121"])
    db.execute.assert_not_awaited()  # 全在静态表里，不必查项目科目


@pytest.mark.asyncio
async def test_project_only_code_still_checked_against_project_chart():
    db = _db_returning(["9999"])
    await AdjustmentService(db)._validate_account_codes(uuid.uuid4(), ["1124", "9999"])
    db.execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_unknown_code_rejected():
    db = _db_returning([])
    with pytest.raises(ValueError, match="科目编码不存在于标准科目表中: 9998"):
        await AdjustmentService(db)._validate_account_codes(uuid.uuid4(), ["1124", "9998"])


@pytest.mark.asyncio
async def test_account_options_include_static_chart_codes_missing_from_project():
    from app.services.adjustment_account_options import list_account_options

    project_rows = MagicMock()
    project_rows.fetchall.return_value = [("1121", "应收票据", 1)]
    mapping_rows = MagicMock()
    mapping_rows.fetchall.return_value = []
    db = MagicMock()
    db.execute = AsyncMock(side_effect=[project_rows, mapping_rows])

    options = await list_account_options(db, uuid.uuid4())
    codes = [o.code for o in options]
    assert "1124" in codes and "1121" in codes
    assert codes == sorted(codes)
    assert len(codes) == len(set(codes))
    assert next(o for o in options if o.code == "1124").name == "应收款项融资"


@pytest.mark.asyncio
async def test_ensure_tb_rows_builds_row_from_static_chart():
    """批准时 TB 缺行且项目科目表也没有（1124）⇒ 按静态标准科目表建行，不报「无法建立试算表行」。"""
    from app.models.audit_platform_models import AccountCategory, TrialBalance
    from app.services.adjustment_review_coordinator import AdjustmentReviewCoordinator

    def _scalars(values):
        res = MagicMock()
        res.scalars.return_value.all.return_value = values
        return res

    db = MagicMock()
    db.execute = AsyncMock(side_effect=[_scalars([]), _scalars([])])
    db.flush = AsyncMock()
    added: list = []
    db.add = added.append
    await AdjustmentReviewCoordinator(db).ensure_tb_rows(
        project_id=uuid.uuid4(), year=2025, company_code="standalone", account_codes=["1124"],
    )
    assert len(added) == 1 and isinstance(added[0], TrialBalance)
    assert added[0].account_name == "应收款项融资"
    assert added[0].account_category == AccountCategory.asset


@pytest.mark.asyncio
async def test_ensure_tb_rows_unknown_code_still_rejected():
    from app.services.adjustment_review_coordinator import AdjustmentReviewCoordinator

    def _scalars(values):
        res = MagicMock()
        res.scalars.return_value.all.return_value = values
        return res

    db = MagicMock()
    db.execute = AsyncMock(side_effect=[_scalars([]), _scalars([])])
    with pytest.raises(ValueError, match="无法建立试算表行：9998"):
        await AdjustmentReviewCoordinator(db).ensure_tb_rows(
            project_id=uuid.uuid4(), year=2025, company_code="standalone", account_codes=["9998"],
        )

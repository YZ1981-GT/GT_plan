"""一键抽凭接入裁剪（spec trim-refresh-sampling-defect-closure R2.1）。

- 目录里每张抽凭表都登记所属模板页签，且页签在 C 类裁剪清单里、属于同一科目；
- 页签已裁剪：列表不可勾选并带原因；绕过列表直接提交返回 409，不写库。
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.routers import voucher_sampling_batch as batch
from app.services import sheet_trim_state as sts
from app.services.c_class_trim_profile import load_profile
from app.services.voucher_sampling_batch_targets import BATCH_TARGETS, trim_key_of
from tests._voucher_batch_no_lock import no_editing_lock  # noqa: F401

PID = uuid4()
WP_ID = uuid4()


def test_every_target_has_a_trim_key_in_the_same_account():
    items = load_profile().items
    bad = []
    for target in BATCH_TARGETS:
        key = trim_key_of(target)
        item = items.get(key)
        if not key or item is None or item.account != target.wp_code:
            bad.append((target.item_id, key, item.account if item else None))
    assert bad == []


@pytest.mark.parametrize("item_id, expected", [
    ("L2-L2-4-voucher-rows", "L2-4"),   # 重复前缀
    ("K8-5-amort-rows", "K8-5"),
    ("D2-vc-current-rows", "D2-7"),     # 显式登记
    ("E1-bank-flow-pack", "E1-31"),
    ("G10-voucher-rows", "G10-7"),
])
def test_trim_key_derivation(item_id, expected):
    target = next(t for t in BATCH_TARGETS if t.item_id == item_id)
    assert trim_key_of(target) == expected


class _State:
    def __init__(self, keys):
        self.keys = set(keys)

    def reason(self, key):
        return "C 类简化" if key in self.keys else None


@pytest.mark.asyncio
async def test_list_marks_trimmed_tables_not_ready(monkeypatch):
    rows = [{"wp_code": "K8", "wp_id": str(WP_ID), "wp_name": "销售费用"}]

    class _Mappings:
        def all(self):
            return rows

    db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(mappings=lambda: _Mappings())))
    monkeypatch.setattr(batch, "assert_project_permission", AsyncMock())
    monkeypatch.setattr(batch.sampling_jobs, "latest", AsyncMock(return_value=None))
    monkeypatch.setattr(batch, "load_project_audit_phase", AsyncMock(
        return_value=SimpleNamespace(audit_year=2025, phase="preliminary")))
    monkeypatch.setattr(batch, "_project_has_ledger", AsyncMock(return_value=True))
    monkeypatch.setattr(batch, "_mapped_standard_codes", AsyncMock(return_value={"6601"}))
    monkeypatch.setattr(batch, "_ledger_has_code_rows", AsyncMock(return_value=True))
    monkeypatch.setattr(sts, "try_load_sheet_trim_state", AsyncMock(return_value=_State({"K8-5"})))

    result = await batch.list_batch_targets(PID, db, SimpleNamespace(id=uuid4()))
    by_item = {row["item_id"]: row for row in result["targets"]}
    assert by_item["K8-5-amort-rows"]["trimmed"] is True
    assert by_item["K8-5-amort-rows"]["ready"] is False
    assert by_item["K8-5-amort-rows"]["trim_reason"] == "C 类简化"
    assert by_item["K8-8-voucher-check"]["trimmed"] is False and by_item["K8-8-voucher-check"]["ready"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("pm, expected", [(Decimal("19411.48"), 19411.48), (None, None)])
async def test_list_returns_performance_materiality(monkeypatch, pm, expected):
    """打开一键抽凭弹窗即知道有没有实际执行的重要性（spec trim-refresh-sampling-defect-closure R7.1）。"""
    from app.services import voucher_sampling_plan

    class _Mappings:
        def all(self):
            return []

    calls = []

    async def fake_pm(db, project_id, year):
        calls.append((project_id, year))
        return pm

    db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(mappings=lambda: _Mappings())))
    monkeypatch.setattr(batch, "assert_project_permission", AsyncMock())
    monkeypatch.setattr(batch.sampling_jobs, "latest", AsyncMock(return_value=None))
    monkeypatch.setattr(batch, "load_project_audit_phase", AsyncMock(
        return_value=SimpleNamespace(audit_year=2025, phase="preliminary")))
    monkeypatch.setattr(batch, "_project_has_ledger", AsyncMock(return_value=True))
    monkeypatch.setattr(batch, "_mapped_standard_codes", AsyncMock(return_value=set()))
    monkeypatch.setattr(sts, "try_load_sheet_trim_state", AsyncMock(return_value=None))
    monkeypatch.setattr(voucher_sampling_plan, "performance_materiality", fake_pm)

    result = await batch.list_batch_targets(PID, db, SimpleNamespace(id=uuid4()))
    assert result["materiality"] == {"performance": expected}
    assert calls == [(PID, 2025)]


@pytest.mark.asyncio
@pytest.mark.parametrize("preview", [True, False])
async def test_process_target_rejects_trimmed_table(monkeypatch, preview):
    db = SimpleNamespace(execute=AsyncMock(side_effect=[
        Mock(first=lambda: (2025, date(2025, 12, 31))),
        Mock(first=lambda: (str(WP_ID),)),
    ]), begin_nested=AsyncMock())
    monkeypatch.setattr(batch, "authorize_wp_edit", AsyncMock())
    monkeypatch.setattr(sts, "try_load_sheet_trim_state", AsyncMock(return_value=_State({"K8-5"})))
    from app.services import voucher_sampling_batch_plan as batch_plan
    extract = AsyncMock()
    monkeypatch.setattr(batch_plan, "planned_extract", extract)
    with pytest.raises(HTTPException) as err:
        await batch._process_target(PID, batch.BatchRunRequest(item_id="K8-5-amort-rows", wp_id=WP_ID, sample_size=5),
                                    db, SimpleNamespace(id=uuid4()), preview=preview)
    assert err.value.status_code == 409 and "K8-5 已裁剪" in err.value.detail
    extract.assert_not_awaited()

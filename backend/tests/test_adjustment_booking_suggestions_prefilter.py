"""客户入账建议：先按「科目 + 借贷栏 + 金额」预筛凭证，结果必须与整科目全量加载后匹配完全相同。

回归背景（2026-11-30 浏览器实测）：建议端点把相关科目的序时账整体载入（安徽页面链路 12 万行）
再逐张凭证匹配，单次约 20 秒，调整大厅每次保存后都重取，连带保存请求排队到 15 秒。
"""
from __future__ import annotations

import random
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
import sqlalchemy as sa

import app.services.adjustment_client_booking as booking
from app.models.audit_platform_models import AdjustmentType, ReviewStatus, TbLedger
from app.services.adjustment_group_writer import AdjustmentGroupLine, AdjustmentGroupWriter
from app.services.dataset_query import get_filter_with_dataset_id
from tests.test_adjustment_client_booking import world  # noqa: F401  复用同一测试世界

CODES = ("1122", "6702")


async def _full_load(db, *, project_id, year, dataset_id, account_codes, code_map, entries):
    """改动前的取数：相关科目的全部序时账。"""
    return list((await db.execute(sa.select(TbLedger).where(
        get_filter_with_dataset_id(TbLedger.__table__, project_id, year, dataset_id),
        TbLedger.account_code.in_(account_codes),
    ))).scalars().all())


async def _noise(db, rng, project_id, dataset_id, amounts):
    base = date(2025, 12, 1)
    for n in range(60):
        vdate = base + timedelta(days=rng.randrange(31))
        vno = "" if n % 17 == 0 else f"{rng.randrange(40):04d}"  # 少量凭证号为空串
        vtype = rng.choice(["记", "转", None])
        for seq in range(rng.randrange(1, 4)):
            amount = rng.choice(amounts)
            side = rng.choice(["D", "C", "X"])
            debit = amount if side in ("D", "X") else Decimal("0")
            credit = amount if side in ("C", "X") else Decimal("0")
            db.add(TbLedger(
                id=uuid.uuid4(), project_id=project_id, year=2025, company_code="001",
                voucher_date=vdate, voucher_type=vtype, voucher_no=vno, entry_seq=seq,
                account_code=rng.choice(CODES + ("1001",)), account_name="噪声",
                debit_amount=debit, credit_amount=credit, summary=f"噪声{n}", dataset_id=dataset_id,
            ))


@pytest.mark.asyncio
@pytest.mark.parametrize("seed", range(6))
async def test_prefilter_matches_full_load(world, monkeypatch, seed):  # noqa: F811
    db, user, project, _old, current, _key, _group_id = world
    rng = random.Random(seed)
    amounts = [Decimal("100"), Decimal("100.01"), Decimal("250"), Decimal("80")]
    await _noise(db, rng, project.id, current.id, amounts)
    for i, amount in enumerate((Decimal("100"), Decimal("250"), Decimal("80"))):
        await AdjustmentGroupWriter(db).write_group(
            project_id=project.id, year=2025, company_code="001",
            adjustment_no=f"AJE-PF-{seed}-{i}", adjustment_type=AdjustmentType.aje,
            description="预筛对拍", entry_group_id=uuid.uuid4(),
            lines=[
                AdjustmentGroupLine(standard_account_code="1122", account_name="应收账款", debit_amount=amount),
                AdjustmentGroupLine(standard_account_code="6702", account_name="信用减值损失", credit_amount=amount),
            ],
            content_revision=1, audit_phase="final", review_status=ReviewStatus.approved, created_by=user.id,
        )
    await db.flush()

    fast = await booking.suggest_bookings(db, project_id=project.id, year=2025)
    monkeypatch.setattr(booking, "_candidate_ledger_lines", _full_load)
    full = await booking.suggest_bookings(db, project_id=project.id, year=2025)

    def canon(items):
        return sorted((item["entry_group_id"], [c["voucher_key"] for c in item["candidates"]],
                       [[m["ledger_line_id"] for m in c["matches"]] for c in item["candidates"]]) for item in items)

    assert canon(fast) == canon(full)
    assert full, "对拍数据里至少要有一组有候选，否则比较的是两个空列表"

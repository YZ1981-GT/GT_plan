"""调整风险投影：「收入确认」不能因为科目名里有「销售 / 收入」就命中。

回归背景（2026-11-30 浏览器实测）：AJE-008「销售费用 / 其他应付款」暂估被判「收入确认」性质风险
⇒ 复核层级升到合伙人终审、批准前必须有证据。
"""
from __future__ import annotations

import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.services.adjustment_risk_projection import project_adjustment_risk


def _rows(description: str, *lines: tuple[str, str, str, str]):
    gid = uuid.uuid4()
    return [SimpleNamespace(
        entry_group_id=gid, description=description, account_code=code, account_name=name,
        debit_amount=Decimal(debit), credit_amount=Decimal(credit), origin="manual", created_at=None,
    ) for code, name, debit, credit in lines]


async def _flags(rows):
    risk = await project_adjustment_risk(None, project_id=uuid.uuid4(), year=2025, rows=rows, materiality=None)
    return {f["code"] for f in risk["risk_flags"]}, risk


@pytest.mark.asyncio
@pytest.mark.parametrize("description, lines", [
    ("销售费用暂估", (("6601", "销售费用", "10000", "0"), ("2241", "其他应付款", "0", "10000"))),
    ("核销营业外收入挂账", (("6301", "营业外收入", "500", "0"), ("2241", "其他应付款", "0", "500"))),
    ("补记存款利息收入", (("1002", "银行存款", "300", "0"), ("6603", "财务费用", "0", "300"))),
])
async def test_non_revenue_accounts_are_not_revenue_recognition(description, lines):
    flags, risk = await _flags(_rows(description, *lines))
    assert "revenue_recognition" not in flags
    assert risk["required_level"] == "manager" and risk["evidence_required"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("description, lines", [
    # 收入类科目按编码识别
    ("冲回跨期", (("6001", "主营业务收入", "1000", "0"), ("1122", "应收账款", "0", "1000"))),
    # 摘要明确写收入确认，即使科目里也有销售费用
    ("调整收入确认时点并重分类销售费用", (("6601", "销售费用", "100", "0"), ("1122", "应收账款", "0", "100"))),
    ("补记销售收入", (("1122", "应收账款", "100", "0"), ("2241", "其他应付款", "0", "100"))),
])
async def test_revenue_recognition_still_flagged(description, lines):
    flags, risk = await _flags(_rows(description, *lines))
    assert "revenue_recognition" in flags
    assert risk["required_level"] == "partner" and risk["evidence_required"] is True

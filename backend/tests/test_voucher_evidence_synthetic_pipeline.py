"""合成发票全流水线烟雾测试（spec voucher-evidence-recognition-ai 任务 11 降级验证）。

text → extract → recognize → merge → criteria 全链路，LLM 替身返回结构化 JSON，其余逻辑走真实代码。
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from app.services.llm_client import LLMInvocationResult, LLMInvocationStatus
from app.services.voucher_check_criteria import criteria_from_recognized
from app.services.voucher_evidence_extract import extract_from_text, merge_recognition
from app.services.voucher_sampling_ledger_match import FIELDS_SOURCE

INVOICE_TEXT = (
    "发票号码：FP-2025-001\n"
    "开票日期：2025-06-15\n"
    "价税合计：￥12,500.00\n"
    "购买方：测试公司\n"
    "销售方：供应商公司"
)

LLM_RESPONSE = (
    '{"documentType": "invoice", "doc_no": "FP-2025-001", "date": "2025-06-15",'
    ' "amount": "12500.00", "counterparty": "供应商公司",'
    ' "voucherNo": "", "voucherDate": "", "debitTotal": "", "creditTotal": ""}'
)


@pytest.mark.asyncio
async def test_synthetic_invoice_pipeline() -> None:
    """合成发票：识别 → 合并 → 判据输入，全链路真逻辑。"""
    ok = LLMInvocationResult(status=LLMInvocationStatus.success, text=LLM_RESPONSE)
    with patch("app.services.ai_task_executor.chat_completion_result", new=AsyncMock(return_value=ok)):
        result = await extract_from_text(INVOICE_TEXT, role="auditor")

    rec = result.recognized
    assert rec.method == "llm"
    assert rec.doc_type == "invoice"
    assert rec.doc_no == "FP-2025-001"
    assert rec.doc_date == "2025-06-15"
    assert rec.doc_amount is not None and float(rec.doc_amount) == 12500.00

    # merge 写进抽凭分区
    cache = merge_recognition({}, rec)
    partition = cache["by_source"][FIELDS_SOURCE]
    assert partition["fields"]["docNo"] == "FP-2025-001"
    assert partition["fields"]["docDate"] == "2025-06-15"

    # criteria 产出判据输入
    criteria = criteria_from_recognized(rec)
    assert criteria["document_date"] == "2025-06-15"
    assert isinstance(criteria.get("documents"), list) and len(criteria["documents"]) >= 1
    doc = criteria["documents"][0]
    assert doc["number"] == "FP-2025-001"
    assert doc["date"] == "2025-06-15"
    assert doc["amount"] == "12500.00"
    assert doc["counterparty"] == "供应商公司"


# ─── Fix 1: edge case tests ──────────────────────────────────────────────────

BANK_RECEIPT_TEXT = (
    "电子回单号：EFT-2025-0099\n"
    "交易日期：2025-06-20\n"
    "金额：￥50,000.00\n"
    "付款方：some corp\n"
    "收款方：测试公司"
)

LLM_BANK_RECEIPT = (
    '{"documentType": "bank_receipt", "doc_no": "EFT-2025-0099", "date": "2025-06-20",'
    ' "amount": "50000.00", "counterparty": "some corp",'
    ' "voucherNo": "", "voucherDate": "", "debitTotal": "", "creditTotal": ""}'
)


@pytest.mark.asyncio
async def test_bank_receipt_pipeline() -> None:
    """银行回单：识别后 doc_type=bank_receipt，criteria 输出对应类型。"""
    ok = LLMInvocationResult(status=LLMInvocationStatus.success, text=LLM_BANK_RECEIPT)
    with patch("app.services.ai_task_executor.chat_completion_result", new=AsyncMock(return_value=ok)):
        result = await extract_from_text(BANK_RECEIPT_TEXT, role="auditor")

    rec = result.recognized
    assert rec.doc_type == "bank_receipt"
    assert rec.doc_no == "EFT-2025-0099"
    assert rec.doc_date == "2025-06-20"
    assert rec.doc_amount is not None and float(rec.doc_amount) == 50000.00

    criteria = criteria_from_recognized(rec)
    docs = criteria.get("documents", [])
    assert len(docs) >= 1
    assert docs[0]["type"] == "bank_receipt"
    assert docs[0]["number"] == "EFT-2025-0099"
    assert docs[0]["amount"] == "50000.00"

    cache = merge_recognition({}, rec)
    partition = cache["by_source"][FIELDS_SOURCE]
    assert partition["fields"]["docNo"] == "EFT-2025-0099"


NONSTANDARD_TEXT = (
    "发票号码：FP-002\n"
    "开票日期：2025-07-01\n"
    "价税合计：￥8,000.00\n"
    "购买方：客户A\n"
    "销售方：供应商B"
)

LLM_NONSTANDARD = (
    '{"invoiceNumber": "FP-002", "invoiceDate": "2025-07-01",'
    ' "totalAmount": "8000", "buyer": "A", "seller": "B"}'
)


@pytest.mark.asyncio
async def test_llm_returns_nonstandard_field_names_still_recognized() -> None:
    """LLM 用非标字段名 → 标准键取不到，退回规则解析。管道不崩并产出可用结果。"""
    ok = LLMInvocationResult(status=LLMInvocationStatus.success, text=LLM_NONSTANDARD)
    with patch("app.services.ai_task_executor.chat_completion_result", new=AsyncMock(return_value=ok)):
        result = await extract_from_text(NONSTANDARD_TEXT, role="auditor")

    rec = result.recognized
    # 非标字段名让 _from_document 拿不到任何有用字段，退回 from_text 规则解析
    assert rec.method == "rule"
    # 规则解析应从原文中提取出金额
    assert len(rec.amounts) >= 1
    # 不崩即可，criteria 也正常返回 dict
    criteria = criteria_from_recognized(rec)
    assert isinstance(criteria, dict)
    # merge_recognition 不崩
    cache = merge_recognition({}, rec)
    assert isinstance(cache, dict)


PARTIAL_TEXT = (
    "凭证号：FP-003\n"
    "日期：2025-08-01\n"
    "附件共2张"
)

LLM_PARTIAL = (
    '{"doc_no": "FP-003", "date": "2025-08-01",'
    ' "voucherNo": "", "voucherDate": "", "debitTotal": "", "creditTotal": ""}'
)


@pytest.mark.asyncio
async def test_llm_returns_partial_fields_missing_amount() -> None:
    """LLM 只返回号码和日期、缺金额 → 识别不崩，有号有日期无金额。"""
    ok = LLMInvocationResult(status=LLMInvocationStatus.success, text=LLM_PARTIAL)
    with patch("app.services.ai_task_executor.chat_completion_result", new=AsyncMock(return_value=ok)):
        result = await extract_from_text(PARTIAL_TEXT, role="auditor")

    rec = result.recognized
    # doc_no 和 date 走 _from_document 兜底赋值
    assert rec.doc_no == "FP-003"
    assert rec.doc_date == "2025-08-01"
    # 无金额
    assert rec.doc_amount is None
    assert rec.strict_amount is False

    # criteria 不崩，单据清单里金额为 None
    criteria = criteria_from_recognized(rec)
    assert isinstance(criteria, dict)
    docs = criteria.get("documents", [])
    assert len(docs) >= 1
    assert docs[0]["amount"] is None

    # merge 不崩
    cache = merge_recognition({}, rec)
    assert isinstance(cache, dict)

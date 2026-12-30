"""凭证识别任务（spec voucher-evidence-recognition-ai 任务 2）。"""

from unittest.mock import AsyncMock, patch

import pytest

from app.services.ai_task_executor import invoke_ai_task
from app.services.ai_task_registry import AiTaskNotRegistered, get_ai_task_spec
from app.services.llm_client import LLMInvocationResult, LLMInvocationStatus
from app.services.voucher_evidence_extract import (
    NOTE_NO_IMAGES,
    NOTE_VISION_OFF,
    extract_from_text,
    image_input_supported,
    merge_recognition,
    text_needs_vision,
)
from app.services.voucher_sampling_ledger_match import FIELDS_SOURCE


def test_unregistered_task_fails_closed() -> None:
    with pytest.raises(AiTaskNotRegistered):
        get_ai_task_spec("voucher.not_registered")


def test_extract_task_stays_on_local_or_firm_and_masks_strictly() -> None:
    spec = get_ai_task_spec("voucher.evidence_extract")
    assert {zone.value for zone in spec.allowed_trust_zones} == {"local_device", "firm_private"}
    assert spec.mask_policy == "strict"
    assert spec.verifier_id == "voucher_evidence_json"
    # 图像兜底开关默认打开（VOUCHER_VISION_ENABLED），图片只发往上面两个信任域
    assert image_input_supported() is True


def test_vision_triggers_on_short_text_or_missing_amount() -> None:
    assert text_needs_vision("扫描件") is True
    assert text_needs_vision("这是一段足够长的记账说明，但是通篇没有合计金额，不能当作已经认出数字。") is True
    long_text = "记账凭证正文" + "甲" * 40 + " 合计 1,200.50 元"
    assert text_needs_vision(long_text) is False


@pytest.mark.asyncio
async def test_short_text_without_images_uses_text_and_still_masks() -> None:
    ok = LLMInvocationResult(
        status=LLMInvocationStatus.success,
        text='{"doc_no": "88", "date": "2025-03-01", "amount": "20.50"}',
    )
    with patch("app.services.ai_task_executor.chat_completion_result", new=AsyncMock(return_value=ok)) as model:
        result = await extract_from_text("扫描件", role="auditor")
    assert result.recognized.voucher_no == "88"
    assert result.recognized.method == "llm"
    assert result.note == NOTE_NO_IMAGES
    model.assert_awaited_once()
    kw = model.await_args.kwargs
    assert kw["client_data"] is True and kw["task_mask_policy"] == "strict"
    assert kw["allowed_trust_zones"] == frozenset({"local_device", "firm_private"})
    assert all(isinstance(message.get("content"), str) for message in model.await_args.args[0])


@pytest.mark.asyncio
async def test_vision_switch_off_says_text_only() -> None:
    ok = LLMInvocationResult(status=LLMInvocationStatus.success, text='{"voucherNo": "3", "debitTotal": "1.00"}')
    with patch("app.services.ai_task_executor.chat_completion_result", new=AsyncMock(return_value=ok)):
        result = await extract_from_text("短", role="auditor", vision_enabled=False)
    assert result.note == NOTE_VISION_OFF
    assert result.recognized.voucher_no == "3"


@pytest.mark.asyncio
async def test_invalid_json_falls_back_to_rules() -> None:
    bad = LLMInvocationResult(status=LLMInvocationStatus.success, text="不是 JSON")
    with patch("app.services.ai_task_executor.chat_completion_result", new=AsyncMock(return_value=bad)):
        result = await extract_from_text("记账凭证 记-12 2025-03-05 合计 1,200.50")
    assert result.recognized.method == "rule"
    assert result.recognized.strict_amount is False


def test_merge_recognition_writes_sampling_partition() -> None:
    from app.services.voucher_sampling_ledger_match import Recognized

    rec = Recognized(voucher_no="12", voucher_date="2025-06-30", method="llm", strict_amount=True)
    cache = merge_recognition({"match_verdict": "低置信度"}, rec)
    assert cache["by_source"][FIELDS_SOURCE]["fields"]["voucherNo"] == "12"
    assert cache["match_verdict"] == "低置信度"


@pytest.mark.asyncio
async def test_invoke_unregistered_code_does_not_call_the_model() -> None:
    with patch("app.services.ai_task_executor.chat_completion_result", new=AsyncMock()) as model:
        with pytest.raises(AiTaskNotRegistered):
            await invoke_ai_task("voucher.missing", user_prompt="x", role="auditor", action="draft")
    model.assert_not_awaited()

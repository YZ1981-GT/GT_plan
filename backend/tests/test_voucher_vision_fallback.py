"""凭证识别图像兜底（spec voucher-evidence-recognition-ai R2.3 / ADR-5）。

覆盖：多段消息文字段脱敏、图片只发往本机 / 所内、invoke_ai_task 带图、PDF 内存渲染、
识别的图像优先与逐级退回、两个调用方按需取图。
"""

from __future__ import annotations

import base64
import hashlib
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.models.ai_models import AIModelType, AIProvider
from app.services.llm_client import LLMInvocationResult, LLMInvocationStatus
from app.services.llm_provider_registry import provider_profile
from app.services.llm_runtime import ResolvedLLMConfig, RouteCandidate

PNG = b"\x89PNG\r\n\x1a\n" + b"fake-png-body"
JPG = b"\xff\xd8\xff\xe0" + b"fake-jpg-body"
OK_JSON = '{"voucherNo": "记-12", "voucherDate": "2025-03-05", "debitTotal": "1,200.50"}'
LONG_TEXT = "记账凭证 记-12 2025-03-05 " + "摘要说明" * 12 + " 合计 1,200.50 元"


def _candidate(zone: str, *, client_data_allowed: bool = True, mask_policy: str = "strict") -> RouteCandidate:
    config = ResolvedLLMConfig(
        model_name=zone,
        model_type=AIModelType.chat,
        provider=AIProvider.openai_compatible,
        endpoint_url="http://127.0.0.1:8100/v1",
        api_key=None,
        profile=provider_profile(AIProvider.openai_compatible),
        source="test",
        model_id=uuid4(),
        deployment="local" if zone == "local_device" else "server",
        trust_zone=zone,
        client_data_allowed=client_data_allowed,
        mask_policy=mask_policy,
    )
    return RouteCandidate(config.model_name, config.deployment, config.model_id, config)


def _image_part(data: bytes = PNG, mime: str = "image/png") -> dict:
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{base64.b64encode(data).decode()}"}}


# ---------------------------------------------------------------------------
# 1. sanitize_messages：多段消息
# ---------------------------------------------------------------------------


def test_list_content_text_parts_are_masked_and_restorable() -> None:
    from app.services.llm_payload_policy import restore_masked_values, sanitize_messages

    image = _image_part()
    messages = [
        {"role": "system", "content": "只返回 JSON"},
        {"role": "user", "content": [
            {"type": "text", "text": "重庆测试有限公司余额为 1,500,000.00 元"},
            image,
        ]},
    ]
    route = [_candidate("firm_private")]
    sanitized = sanitize_messages(messages, task_policy="strict", actor_role="auditor", route=route)
    parts = sanitized.messages[1]["content"]
    assert isinstance(parts, list) and len(parts) == 2
    assert "重庆测试有限公司" not in parts[0]["text"]
    assert "1,500,000.00" not in parts[0]["text"]
    assert "[gt_m1_0_" in parts[0]["text"]
    assert all(key.startswith("[gt_m1_0_") for key in sanitized.restore_mapping)
    assert sanitized.masked_value_count >= 2
    assert parts[1] == image  # 图片段原样
    restored = restore_masked_values(parts[0]["text"], sanitized.restore_mapping)
    assert restored == "重庆测试有限公司余额为 1,500,000.00 元"
    # 调用方的原消息没有被改动
    assert messages[1]["content"][0]["text"] == "重庆测试有限公司余额为 1,500,000.00 元"


def test_list_content_unchanged_when_policy_none() -> None:
    from app.services.llm_payload_policy import sanitize_messages

    route = [_candidate("local_device", mask_policy="none")]
    messages = [{"role": "user", "content": [{"type": "text", "text": "重庆测试有限公司"}, _image_part()]}]
    sanitized = sanitize_messages(messages, task_policy="none", actor_role="partner", route=route)
    assert sanitized.effective_policy == "none"
    assert sanitized.messages == messages
    assert sanitized.masked_value_count == 0 and sanitized.restore_mapping == {}


def test_string_content_masks_exactly_as_before() -> None:
    """纯字符串消息与改前算法逐字节一致（参照改前的作用域写法 gt_m{消息号}_）。"""
    from app.services.export_mask_service import export_mask_service
    from app.services.llm_payload_policy import sanitize_messages

    messages = [
        {"role": "system", "content": "甲方公司余额 1,000,000 元"},
        {"role": "user", "content": "乙方公司余额 2,000,000 元，身份证 110101199003077777"},
    ]
    expected_messages, expected_mapping = [], {}
    for index, message in enumerate(messages):
        masked, mapping = export_mask_service.mask_text(message["content"])
        for placeholder, original in mapping.items():
            scoped = f"[gt_m{index}_{placeholder.strip('[]')}]"
            masked = masked.replace(placeholder, scoped)
            expected_mapping[scoped] = original
        expected_messages.append({**message, "content": masked})
    sanitized = sanitize_messages(
        messages, task_policy="strict", actor_role="auditor", route=[_candidate("approved_provider")],
    )
    assert sanitized.messages == expected_messages
    assert sanitized.restore_mapping == expected_mapping


# ---------------------------------------------------------------------------
# 2. chat_completion_result：图片只发往本机 / 所内
# ---------------------------------------------------------------------------


async def _call(messages, route, allowed):
    from app.services import llm_client

    sender = AsyncMock(return_value="{}")
    with patch.object(llm_client, "_resolve_route", new=AsyncMock(return_value=route)), \
            patch.object(llm_client, "route_chat_sync", new=sender):
        result = await llm_client.chat_completion_result(
            messages, allowed_trust_zones=allowed, client_data=True, task_mask_policy="strict",
            actor_role="auditor",
        )
    return result, sender


_WITH_IMAGE = [{"role": "system", "content": "只返回 JSON"},
               {"role": "user", "content": [{"type": "text", "text": "识别"}, _image_part()]}]


@pytest.mark.asyncio
@pytest.mark.parametrize("outside_zone", ["approved_provider", "restricted"])
async def test_image_rejected_when_route_has_outside_candidate(outside_zone: str) -> None:
    route = [_candidate("local_device"), _candidate(outside_zone)]
    result, sender = await _call(_WITH_IMAGE, route, frozenset({"local_device", outside_zone}))
    assert result.status is LLMInvocationStatus.rejected
    assert result.error_code == "image_route_denied"
    assert "本机或所内" in (result.error_message or "")
    assert result.text is None
    sender.assert_not_awaited()


@pytest.mark.asyncio
async def test_image_rejected_when_trust_zones_unrestricted() -> None:
    result, sender = await _call(_WITH_IMAGE, [_candidate("local_device")], None)
    assert result.status is LLMInvocationStatus.rejected
    assert result.error_code == "image_route_denied"
    sender.assert_not_awaited()


@pytest.mark.asyncio
async def test_image_sent_when_every_candidate_is_local_or_firm() -> None:
    route = [_candidate("local_device"), _candidate("firm_private")]
    result, sender = await _call(_WITH_IMAGE, route, frozenset({"local_device", "firm_private"}))
    assert result.status is LLMInvocationStatus.success
    sent = sender.await_args.args[1]
    assert sent[1]["content"][1] == _WITH_IMAGE[1]["content"][1]


@pytest.mark.asyncio
async def test_text_only_call_unchanged_for_outside_route() -> None:
    route = [_candidate("approved_provider")]
    messages = [{"role": "user", "content": "识别"}]
    result, sender = await _call(messages, route, None)
    assert result.status is LLMInvocationStatus.success
    sender.assert_awaited_once()


# ---------------------------------------------------------------------------
# 3. invoke_ai_task：带图
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_invoke_with_images_sends_multipart_user_and_string_system() -> None:
    from app.services import ai_task_executor
    from app.services.ai_task_verifier import verify_ai_output

    ok = LLMInvocationResult(status=LLMInvocationStatus.success, text=OK_JSON)
    model = AsyncMock(return_value=ok)
    verifier = MagicMock(side_effect=verify_ai_output)
    with patch.object(ai_task_executor, "chat_completion_result", new=model), \
            patch.object(ai_task_executor, "verify_ai_output", new=verifier):
        invocation = await ai_task_executor.invoke_ai_task(
            "voucher.evidence_extract", user_prompt="识别文字：\n扫描件", role="auditor",
            action="draft", images=[("image/png", PNG), ("image/jpeg", JPG)],
        )
    assert invocation.result.succeeded
    system, user = model.await_args.args[0]
    assert isinstance(system["content"], str)
    assert user["content"] == [
        {"type": "text", "text": "识别文字：\n扫描件"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(PNG).decode()}},
        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(JPG).decode()}},
    ]
    assert model.await_args.kwargs["allowed_trust_zones"] == frozenset({"local_device", "firm_private"})
    assert verifier.call_args.kwargs["user_prompt"] == "识别文字：\n扫描件"
    context = invocation.envelope["context"]
    assert context["image_sha256"] == [hashlib.sha256(PNG).hexdigest(), hashlib.sha256(JPG).hexdigest()]
    assert base64.b64encode(PNG).decode() not in str(invocation.envelope)


@pytest.mark.asyncio
async def test_invoke_without_images_is_unchanged() -> None:
    from app.services import ai_task_executor

    ok = LLMInvocationResult(status=LLMInvocationStatus.success, text=OK_JSON)
    model = AsyncMock(return_value=ok)
    with patch.object(ai_task_executor, "chat_completion_result", new=model):
        invocation = await ai_task_executor.invoke_ai_task(
            "voucher.evidence_extract", user_prompt="识别文字：\n全文", role="auditor", action="draft",
        )
    system, user = model.await_args.args[0]
    assert user == {"role": "user", "content": "识别文字：\n全文"}
    assert isinstance(system["content"], str)
    assert set(invocation.envelope["context"]) == {"user_prompt_sha256", "system_addendum_sha256", "document_sha256"}


@pytest.mark.asyncio
async def test_invoke_rejects_non_image_mime_before_model() -> None:
    from app.services import ai_task_executor

    model = AsyncMock()
    with patch.object(ai_task_executor, "chat_completion_result", new=model):
        invocation = await ai_task_executor.invoke_ai_task(
            "voucher.evidence_extract", user_prompt="x", role="auditor", action="draft",
            images=[("text/html", b"<script>")],
        )
    assert invocation.result.error_code == "image_mime_invalid"
    model.assert_not_awaited()


# ---------------------------------------------------------------------------
# 4. 识别：图像优先、逐级退回
# ---------------------------------------------------------------------------


def _is_multipart(call) -> bool:
    return isinstance(call.args[0][1]["content"], list)


@pytest.mark.asyncio
async def test_enough_text_never_sends_images() -> None:
    from app.services.voucher_evidence_extract import extract_from_text

    ok = LLMInvocationResult(status=LLMInvocationStatus.success, text=OK_JSON)
    with patch("app.services.ai_task_executor.chat_completion_result", new=AsyncMock(return_value=ok)) as model:
        result = await extract_from_text(LONG_TEXT, role="auditor", images=[("image/png", PNG)])
    assert model.await_count == 1 and not _is_multipart(model.await_args)
    assert result.note == ""
    assert result.recognized.voucher_no == "记-12"


@pytest.mark.asyncio
async def test_short_text_with_images_tries_images_first() -> None:
    from app.services.voucher_evidence_extract import NOTE_VISION_USED, extract_from_text

    ok = LLMInvocationResult(status=LLMInvocationStatus.success, text=OK_JSON)
    images = [("image/png", PNG)] * 5
    with patch("app.services.ai_task_executor.chat_completion_result", new=AsyncMock(return_value=ok)) as model:
        result = await extract_from_text("扫描件", role="auditor", images=images)
    assert model.await_count == 1 and _is_multipart(model.await_args)
    assert len(model.await_args.args[0][1]["content"]) == 1 + 3  # 最多 3 张图
    assert result.note == NOTE_VISION_USED
    assert result.recognized.method == "llm" and result.recognized.voucher_no == "记-12"


@pytest.mark.asyncio
async def test_empty_text_with_images_still_uses_images() -> None:
    from app.services.voucher_evidence_extract import NOTE_VISION_USED, extract_from_text

    ok = LLMInvocationResult(status=LLMInvocationStatus.success, text=OK_JSON)
    with patch("app.services.ai_task_executor.chat_completion_result", new=AsyncMock(return_value=ok)) as model:
        result = await extract_from_text("", role="auditor", images=[("image/png", PNG)])
    assert _is_multipart(model.await_args)
    assert result.note == NOTE_VISION_USED and result.recognized.voucher_no == "记-12"


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [
    LLMInvocationResult(status=LLMInvocationStatus.rejected, error_code="invalid_request",
                        error_message="模型不接受图片"),
    LLMInvocationResult(status=LLMInvocationStatus.rejected, error_code="image_route_denied"),
    LLMInvocationResult(status=LLMInvocationStatus.timeout, error_code="task_timeout"),
])
async def test_image_failure_falls_back_to_text(failure: LLMInvocationResult) -> None:
    from app.services.voucher_evidence_extract import NOTE_VISION_FAILED, extract_from_text

    ok = LLMInvocationResult(status=LLMInvocationStatus.success, text=OK_JSON)
    with patch("app.services.ai_task_executor.chat_completion_result",
               new=AsyncMock(side_effect=[failure, ok])) as model:
        result = await extract_from_text("凭证 记-12", role="auditor", images=[("image/png", PNG)])
    assert model.await_count == 2
    first, second = model.await_args_list
    assert _is_multipart(first) and not _is_multipart(second)
    assert second.args[0][1]["content"] == "识别文字：\n凭证 记-12"
    assert result.note == NOTE_VISION_FAILED
    assert result.recognized.method == "llm"


@pytest.mark.asyncio
async def test_image_and_text_failure_falls_back_to_rules() -> None:
    from app.services.voucher_evidence_extract import NOTE_VISION_FAILED, extract_from_text

    bad = LLMInvocationResult(status=LLMInvocationStatus.unavailable, error_code="no_route")
    with patch("app.services.ai_task_executor.chat_completion_result", new=AsyncMock(return_value=bad)) as model:
        result = await extract_from_text("记-12 2025-03-05 合计 1,200.50", role="auditor",
                                         images=[("image/png", PNG)])
    assert model.await_count == 2
    assert result.recognized.method == "rule"
    assert result.note == NOTE_VISION_FAILED


@pytest.mark.asyncio
async def test_switch_off_sends_no_images_and_says_so(monkeypatch) -> None:
    from app.core.config import settings
    from app.services.voucher_evidence_extract import NOTE_VISION_OFF, extract_from_text, image_input_supported

    monkeypatch.setattr(settings, "VOUCHER_VISION_ENABLED", False)
    assert image_input_supported() is False
    ok = LLMInvocationResult(status=LLMInvocationStatus.success, text=OK_JSON)
    with patch("app.services.ai_task_executor.chat_completion_result", new=AsyncMock(return_value=ok)) as model:
        result = await extract_from_text("扫描件", role="auditor", images=[("image/png", PNG)])
    assert model.await_count == 1 and not _is_multipart(model.await_args)
    assert result.note == NOTE_VISION_OFF


# ---------------------------------------------------------------------------
# 5. PDF 内存渲染与取图
# ---------------------------------------------------------------------------


def _pdf(pages: list[str]) -> bytes:
    import fitz

    doc = fitz.open()
    for text in pages:
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def test_render_pdf_pages_png_returns_one_png_per_page() -> None:
    from app.services.attachment_content_extractor import render_pdf_pages_png

    pngs = render_pdf_pages_png(_pdf(["page one", "page two"]))
    assert len(pngs) == 2
    assert all(png.startswith(b"\x89PNG") for png in pngs)
    assert len(render_pdf_pages_png(_pdf(["a", "b", "c"]), max_pages=2)) == 2
    assert len(render_pdf_pages_png(_pdf(["a", "b"]), [1, 7])) == 1  # 越界页跳过


def test_vision_images_by_file_type() -> None:
    from app.services.voucher_evidence_extract import vision_images

    pdf_images = vision_images("凭证.pdf", _pdf(["", "", "", ""]))
    assert [mime for mime, _ in pdf_images] == ["image/png"] * 3
    assert vision_images("a.PNG", PNG) == [("image/png", PNG)]
    assert vision_images("a.jpg", JPG) == [("image/jpeg", JPG)]
    assert vision_images("a.png", b"not a png") == []
    assert vision_images("a.docx", b"PK\x03\x04") == []
    assert vision_images("bad.pdf", b"%PDF-broken") == []


# ---------------------------------------------------------------------------
# 6. 调用方
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_staging_pdf_sends_png_only_for_the_page_without_text() -> None:
    from app.services.voucher_evidence_staging import _recognize_file

    def _keep_text(*args, **kwargs):
        return args[2] if len(args) >= 3 else kwargs["text"]

    text_page = "Voucher 12 dated 2025-03-05 paid supplier for goods, total 1,200.50 yuan"
    ok = LLMInvocationResult(status=LLMInvocationStatus.success, text=OK_JSON)
    with patch("app.services.gt_notes_ocr.enrich_voucher_text", new=AsyncMock(side_effect=_keep_text)), \
            patch("app.services.ai_task_executor.chat_completion_result", new=AsyncMock(return_value=ok)) as model:
        _text, plan, rec = await _recognize_file("凭证.pdf", _pdf(["", text_page]), role="auditor")
    calls = model.await_args_list
    assert _is_multipart(calls[0])  # 第 1 页没有文字层，送该页 PNG
    image_url = calls[0].args[0][1]["content"][1]["image_url"]["url"]
    assert base64.b64decode(image_url.split(",", 1)[1]).startswith(b"\x89PNG")
    assert len(calls[0].args[0][1]["content"]) == 2  # 只送这一页
    assert not _is_multipart(calls[1])  # 第 2 页文字够
    assert all(not _is_multipart(call) for call in calls[2:])  # 全文够用，不再送图
    assert plan is not None and rec.voucher_no == "记-12"


@pytest.mark.asyncio
async def test_staging_pdf_skips_images_when_ocr_fills_the_blank_page() -> None:
    from app.services.voucher_evidence_staging import _recognize_file

    def _fill(*args, **kwargs):
        text = args[2] if len(args) >= 3 else kwargs["text"]
        return LONG_TEXT if not str(text).strip() else text

    ok = LLMInvocationResult(status=LLMInvocationStatus.success, text=OK_JSON)
    with patch("app.services.gt_notes_ocr.enrich_voucher_text", new=AsyncMock(side_effect=_fill)), \
            patch("app.services.ai_task_executor.chat_completion_result", new=AsyncMock(return_value=ok)) as model:
        await _recognize_file("凭证.pdf", _pdf(["", LONG_TEXT]), role="auditor")
    assert model.await_count >= 1
    assert all(not _is_multipart(call) for call in model.await_args_list)


@pytest.mark.asyncio
async def test_ledger_reads_original_when_cached_text_too_short(monkeypatch, tmp_path) -> None:
    from app.services import voucher_sampling_ledger_evidence as ledger

    def _keep_text(*args, **kwargs):
        return args[2] if len(args) >= 3 else kwargs["text"]

    image = tmp_path / "凭证.png"
    image.write_bytes(PNG)
    att = SimpleNamespace(id=uuid4(), project_id=uuid4(), storage_type="local", file_path="x",
                          file_name="凭证.png", ocr_text="扫描件")
    result = MagicMock()
    result.scalar_one_or_none.return_value = att
    db = SimpleNamespace(execute=AsyncMock(return_value=result))
    monkeypatch.setattr("app.services.workpaper_evidence_intake._local_file", AsyncMock(return_value=str(image)))
    with patch("app.services.gt_notes_ocr.enrich_voucher_text", new=AsyncMock(side_effect=_keep_text)):
        text, error, images = await ledger._attachment_text(db, att.id)
    assert (text, error) == ("扫描件", "")
    assert images == [("image/png", PNG)]

    att.ocr_text = LONG_TEXT
    text, error, images = await ledger._attachment_text(db, att.id)
    assert text == LONG_TEXT and images == []  # 文字够用不读原件取图


@pytest.mark.asyncio
async def test_ledger_skips_images_when_ocr_text_is_enough(monkeypatch, tmp_path) -> None:
    from app.services import voucher_sampling_ledger_evidence as ledger

    image = tmp_path / "凭证.png"
    image.write_bytes(PNG)
    att = SimpleNamespace(id=uuid4(), project_id=uuid4(), storage_type="local", file_path="x",
                          file_name="凭证.png", ocr_text="扫描件")
    result = MagicMock()
    result.scalar_one_or_none.return_value = att
    db = SimpleNamespace(execute=AsyncMock(return_value=result))
    monkeypatch.setattr("app.services.workpaper_evidence_intake._local_file", AsyncMock(return_value=str(image)))
    with patch("app.services.gt_notes_ocr.enrich_voucher_text", new=AsyncMock(return_value=LONG_TEXT)):
        text, error, images = await ledger._attachment_text(db, att.id)
    assert text == LONG_TEXT and error == ""
    assert images == []


@pytest.mark.asyncio
async def test_ledger_recognize_text_passes_images() -> None:
    from app.services.voucher_sampling_ledger_evidence import _recognize_text

    ok = LLMInvocationResult(status=LLMInvocationStatus.success, text=OK_JSON)
    with patch("app.services.ai_task_executor.chat_completion_result", new=AsyncMock(return_value=ok)) as model:
        rec = await _recognize_text("扫描件", images=[("image/png", PNG)])
    assert _is_multipart(model.await_args) and rec.voucher_no == "记-12"

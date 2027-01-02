"""凭证对话宿主（spec voucher-evidence-recognition-ai 任务 8，R5.1 / R5.2）。

无权查看抽中该凭证的底稿时拒绝，且上下文不含那些底稿的行和识别文字。
有权时上下文含分录或识别文字。权限走底稿宿主同一道 gate_wp，不是只查登录。
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.services.ai_chat.contracts import AiChatAction, AiChatDenialCode, HostRef, HostType
from app.services.ai_chat.host_context import AuthorizedHostContext, HostContextDenial, HostContextResolver
from app.services.ai_chat.voucher_host import (
    gate_voucher_workpapers,
    load_voucher_text,
    render_voucher_context,
    texts_for_visible,
)
from app.services.voucher_identity import VoucherKey
from app.services.voucher_sampling_ledger import Place
from app.services.voucher_sampling_ledger_rows import RowFacts

KEY = VoucherKey.of(
    year="2025", company_code="FX", voucher_date="2025-01-07",
    voucher_type="FY", voucher_no="0003",
).to_str()
PID = uuid4()
HIDDEN = uuid4()
VISIBLE = uuid4()


def _user():
    return SimpleNamespace(id=uuid4(), role="manager")


def _place(wp_id, summary: str) -> Place:
    facts = RowFacts(
        container="", index=0, row_id="r", vk=None, voucher_no="0003",
        voucher_date="2025-01-07", fp="", account_code="1001", side="D",
        amount="10.00", summary=summary, batch_id="", phase="", source="engine",
        checked=False,
    )
    return Place(
        wp_id=str(wp_id), wp_code="D2", wp_name="应收账款", item_id="D2-vc-current-rows",
        entry_id="D2-vc-current-rows", sheet_name="本期凭证检查", facts=facts, key=KEY,
    )


def _host() -> AuthorizedHostContext:
    return AuthorizedHostContext(
        principal_id=uuid4(),
        project_id=PID,
        year=2025,
        resource_type=HostType.voucher,
        resource_id=KEY,
        display_label="凭证",
        permission_binding="workpaper:gate_wp",
    )


def _patch_io(monkeypatch, places, gate):
    async def places_fn(db, project_id, key):
        return 2025, places

    monkeypatch.setattr("app.services.ai_chat.voucher_host.sampling_places", places_fn)
    monkeypatch.setattr("app.services.ai_chat.voucher_host.try_gate_wp", gate)
    monkeypatch.setattr(
        "app.services.ai_chat.voucher_host._audit_year",
        AsyncMock(return_value=2025),
    )


@pytest.mark.asyncio
async def test_logged_in_user_without_workpaper_access_is_denied(monkeypatch):
    """只登录、相关底稿都过不了底稿宿主那道门 → 拒绝。拒绝结果不含底稿行。"""
    secret = _place(HIDDEN, "SECRET_ROW")

    async def gate(db, user, **kwargs):
        assert kwargs["entrypoint"] == "workpaper.ai_context"
        assert kwargs["action"] == "ai_read"
        assert kwargs["method"] == "GET"
        assert kwargs["entry_family"] == "ai_chat"
        return None

    _patch_io(monkeypatch, [secret], gate)
    user = _user()
    gated = await gate_voucher_workpapers(
        AsyncMock(), user, KEY, PID, AiChatAction.read,
    )
    assert gated is AiChatDenialCode.access_denied

    resolver = HostContextResolver(AsyncMock())
    outcome = await resolver.resolve(
        user,
        HostRef(type=HostType.voucher, id=KEY, project_id_assertion=PID, year_assertion=2025),
        AiChatAction.read,
    )
    assert isinstance(outcome, HostContextDenial)
    assert outcome.denial_code == AiChatDenialCode.access_denied.value
    assert "SECRET_ROW" not in repr(outcome)

    text = await load_voucher_text(AsyncMock(), _host(), user)
    assert text == ""
    assert "SECRET_ROW" not in text


@pytest.mark.asyncio
async def test_context_drops_hidden_rows_and_keeps_visible_ledger_or_ocr(monkeypatch):
    """看得到一张底稿时：含分录、可见行、可见识别文字；不含另一张底稿的行和识别文字。"""
    calls = []

    async def gate(db, user, **kwargs):
        calls.append(kwargs)
        if kwargs["wp_id"] == VISIBLE:
            return SimpleNamespace(project_id=PID, readonly=False, wp_index_id=uuid4())
        return None

    async def links(db, project_id, key):
        return [
            ("att-secret", str(HIDDEN), "secret.pdf", "SECRET_OCR"),
            ("att-public", str(VISIBLE), "public.pdf", "PUBLIC_OCR"),
        ]

    async def brief(db, project_id, year, key):
        return "账面分录：LEDGER_SUM；借方合计 10"

    _patch_io(monkeypatch, [_place(HIDDEN, "SECRET_ROW"), _place(VISIBLE, "PUBLIC_ROW")], gate)
    monkeypatch.setattr("app.services.ai_chat.voucher_host.raw_recognition_links", links)
    monkeypatch.setattr("app.services.ai_chat.voucher_host.ledger_brief", brief)

    text = await load_voucher_text(AsyncMock(), _host(), _user())
    assert "LEDGER_SUM" in text
    assert "PUBLIC_ROW" in text
    assert "PUBLIC_OCR" in text
    assert "SECRET_ROW" not in text
    assert "SECRET_OCR" not in text
    assert calls
    assert {c["entrypoint"] for c in calls} == {"workpaper.ai_context"}
    assert HIDDEN in {c["wp_id"] for c in calls}
    assert VISIBLE in {c["wp_id"] for c in calls}


def test_recognition_text_only_when_linked_to_a_visible_workpaper():
    links = [
        ("shared", str(HIDDEN), "a.pdf", "SHARED_OCR"),
        ("shared", str(VISIBLE), "a.pdf", "SHARED_OCR"),
        ("only-hidden", str(HIDDEN), "b.pdf", "ONLY_HIDDEN_OCR"),
    ]
    kept = texts_for_visible(links, {str(VISIBLE)})
    assert ("a.pdf", "SHARED_OCR") in kept
    assert all("ONLY_HIDDEN_OCR" not in text for _name, text in kept)


@pytest.mark.asyncio
async def test_builder_passes_the_user_into_voucher_context(monkeypatch):
    from app.services.doc_ai_context_builder import ContextBuilder

    seen = {}

    async def fake_load(db, host, user):
        seen["user"] = user
        return "账面分录：LEDGER_SUM"

    monkeypatch.setattr("app.services.ai_chat.voucher_host.load_voucher_text", fake_load)
    builder = ContextBuilder(AsyncMock())
    monkeypatch.setattr(builder, "_search_related_knowledge", AsyncMock(return_value=[]))
    monkeypatch.setattr(builder, "_get_project_summary", AsyncMock(return_value=""))
    user = _user()
    ctx = await builder.build(host=_host(), query="这张凭证", user=user, enforce_budget=False)
    assert seen["user"] is user
    assert "LEDGER_SUM" in ctx.doc_excerpt
    assert builder._doc_loaders[HostType.voucher] is not builder._doc_loaders[HostType.workpaper]



@pytest.mark.asyncio
async def test_context_contains_all_three_sections(monkeypatch):
    """R5.1 完整性：可见底稿时，上下文同时含分录摘要、底稿行和识别文字三段。"""

    async def gate(db, user, **kwargs):
        if kwargs["wp_id"] == VISIBLE:
            return SimpleNamespace(project_id=PID, readonly=False, wp_index_id=uuid4())
        return None

    async def links(db, project_id, key):
        return [("att-vis", str(VISIBLE), "invoice.pdf", "INVOICE_OCR_TEXT")]

    async def brief(db, project_id, year, key):
        return "账面分录：借方 1001 贷方 2202；借方合计 5000"

    _patch_io(monkeypatch, [_place(VISIBLE, "VISIBLE_SUMMARY")], gate)
    monkeypatch.setattr("app.services.ai_chat.voucher_host.raw_recognition_links", links)
    monkeypatch.setattr("app.services.ai_chat.voucher_host.ledger_brief", brief)

    text = await load_voucher_text(AsyncMock(), _host(), _user())

    # 1) 分录摘要
    assert "借方合计 5000" in text
    # 2) 底稿行（place）
    assert "VISIBLE_SUMMARY" in text
    assert "1001" in text
    # 3) OCR 识别文字
    assert "INVOICE_OCR_TEXT" in text


def test_render_voucher_context_with_empty_inputs():
    """所有输入为空时，拼出的上下文是空字符串。"""
    result = render_voucher_context(ledger_text="", places=[], ocr=[])
    assert result == ""


# ─── Fix 3: mutation verification for context completeness ─────────────────────


@pytest.mark.asyncio
async def test_context_missing_ledger_still_has_place_and_ocr(monkeypatch):
    """变异验证：分录摘要为空时，底稿行和识别文字仍然存在。

    证明 test_context_contains_all_three_sections 里的分录断言不是空字符串恒真。
    """

    async def gate(db, user, **kwargs):
        if kwargs["wp_id"] == VISIBLE:
            return SimpleNamespace(project_id=PID, readonly=False, wp_index_id=uuid4())
        return None

    async def links(db, project_id, key):
        return [("att-vis", str(VISIBLE), "invoice.pdf", "INVOICE_OCR_TEXT")]

    async def brief(db, project_id, year, key):
        return ""  # 分录摘要为空

    _patch_io(monkeypatch, [_place(VISIBLE, "VISIBLE_SUMMARY")], gate)
    monkeypatch.setattr("app.services.ai_chat.voucher_host.raw_recognition_links", links)
    monkeypatch.setattr("app.services.ai_chat.voucher_host.ledger_brief", brief)

    text = await load_voucher_text(AsyncMock(), _host(), _user())

    # 底稿行和 OCR 仍在
    assert "VISIBLE_SUMMARY" in text
    assert "INVOICE_OCR_TEXT" in text
    # 分录摘要为空，不含借方合计关键词
    assert "借方合计" not in text


@pytest.mark.asyncio
async def test_context_missing_ocr_still_has_ledger_and_place(monkeypatch):
    """变异验证：无识别文字时，分录摘要和底稿行仍然存在。

    证明 test_context_contains_all_three_sections 里的 OCR 断言不是空字符串恒真。
    """

    async def gate(db, user, **kwargs):
        if kwargs["wp_id"] == VISIBLE:
            return SimpleNamespace(project_id=PID, readonly=False, wp_index_id=uuid4())
        return None

    async def links(db, project_id, key):
        return []  # 无识别文字

    async def brief(db, project_id, year, key):
        return "账面分录：借方 1001 贷方 2202；借方合计 5000"

    _patch_io(monkeypatch, [_place(VISIBLE, "VISIBLE_SUMMARY")], gate)
    monkeypatch.setattr("app.services.ai_chat.voucher_host.raw_recognition_links", links)
    monkeypatch.setattr("app.services.ai_chat.voucher_host.ledger_brief", brief)

    text = await load_voucher_text(AsyncMock(), _host(), _user())

    # 分录摘要和底稿行仍在
    assert "借方合计 5000" in text
    assert "VISIBLE_SUMMARY" in text
    # 无 OCR 文字
    assert "INVOICE_OCR_TEXT" not in text

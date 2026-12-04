"""函证状态流转不再借 WORKPAPER_SAVED 广播（生产日志告警修复）。

原先 transition / reverse / apply_reply 用 WORKPAPER_SAVED 当通用审计事件，且不带 wp_id / wp_code。
后果：formula_push 警告「缺 project_id / year / wp_id」，合并附注 handler 警告「事件缺少有效的 year」。
现在审计留痕走 ConfirmationActionLog；回函的下游刷新只在能确定源底稿时发 CONFIRMATION_RECEIVED。
"""
from __future__ import annotations

import ast
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.models.audit_platform_schemas import EventPayload, EventType
from app.services import confirmation_service, confirmation_evidence_service
from app.services.consol_note_formula_refresh_handler import handle_consol_note_formula_refresh
from app.services.formula_push import triggers

SERVICES = (
    Path(confirmation_service.__file__),
    Path(confirmation_evidence_service.__file__),
)


def test_confirmation_services_do_not_publish_workpaper_saved():
    for path in SERVICES:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr == "WORKPAPER_SAVED":
                raise AssertionError(f"{path.name} 仍在发布 WORKPAPER_SAVED：{node.lineno}")


@pytest.mark.asyncio
async def test_transition_status_does_not_emit_workpaper_event(monkeypatch):
    record = SimpleNamespace(
        id=uuid.uuid4(), project_id=uuid.uuid4(), status="pending", counterparty="客户",
        updated_at=datetime.now(timezone.utc), wp_id=None, confirm_type="bank",
        account_code=None, book_amount=None, confirmed_amount=None, diff_amount=None,
        diff_note=None, created_by=None, created_at=None,
    )
    db = MagicMock()
    db.execute = AsyncMock(return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=record)))
    db.flush = AsyncMock()
    db.refresh = AsyncMock()
    publish = AsyncMock()
    monkeypatch.setattr("app.services.event_bus.event_bus.publish_immediate", publish)
    out = await confirmation_service.transition_status(db, record.id, "sent")
    assert out["status"] == "sent"
    publish.assert_not_awaited()


@pytest.mark.asyncio
async def test_formula_push_ignores_non_workpaper_event_without_warning(caplog):
    payload = EventPayload(
        event_type=EventType.WORKPAPER_SAVED,
        project_id=uuid.uuid4(),
        year=None,
        extra={"source": "apply_reply", "confirmation_id": str(uuid.uuid4())},
    )
    with caplog.at_level("WARNING"):
        await triggers.on_workpaper_saved(payload)
    assert not [r for r in caplog.records if "缺 project_id" in r.getMessage()]


@pytest.mark.asyncio
async def test_consol_note_refresh_skips_non_workpaper_event_without_warning(caplog):
    payload = EventPayload(
        event_type=EventType.WORKPAPER_SAVED,
        project_id=uuid.uuid4(),
        year=None,
        extra={"source": "apply_reply", "confirmation_id": str(uuid.uuid4())},
    )
    with caplog.at_level("WARNING"):
        result = await handle_consol_note_formula_refresh(payload)
    assert result["status"] == "skipped"
    assert not [r for r in caplog.records if "拒绝无效事件" in r.getMessage()]
@pytest.mark.asyncio
async def test_apply_reply_emits_confirmation_received_with_source(monkeypatch):
    from app.models.attachment_models import Attachment
    from app.models.confirmation_models import Confirmation

    pid = uuid.uuid4()
    conf = SimpleNamespace(
        id=uuid.uuid4(), project_id=pid, status="returned", wp_id=uuid.uuid4(),
        book_amount=100, confirmed_amount=None, diff_amount=None, reply_date=None,
    )
    att = SimpleNamespace(id=uuid.uuid4(), project_id=pid, ocr_fields_cache={"requires_human_confirmation": True})

    async def get(model, _id):
        return {Confirmation: conf, Attachment: att}[model]

    db = MagicMock()
    db.get = AsyncMock(side_effect=get)
    db.execute = AsyncMock(return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=SimpleNamespace())))
    db.flush = AsyncMock()
    db.add = MagicMock()
    monkeypatch.setattr("app.services.confirmation_service.derive_source_wp_code_and_year",
                        AsyncMock(return_value=("D0", 2025)))
    publish = AsyncMock()
    monkeypatch.setattr("app.services.event_bus.event_bus.publish_immediate", publish)

    await confirmation_evidence_service.apply_reply(
        db, confirmation_id=conf.id, attachment_id=att.id, confirmed_amount=90.0,
        reply_date="2025-06-30", target_status="discrepancy", actor_user_id=uuid.uuid4())

    payload = publish.await_args.args[0]
    assert payload.event_type == EventType.CONFIRMATION_RECEIVED
    assert payload.extra["wp_code"] == "D0" and payload.year == 2025
    assert payload.extra["reply_status"] == "discrepancy"


@pytest.mark.asyncio
async def test_apply_reply_without_source_workpaper_emits_nothing(monkeypatch):
    from app.models.attachment_models import Attachment
    from app.models.confirmation_models import Confirmation

    pid = uuid.uuid4()
    conf = SimpleNamespace(
        id=uuid.uuid4(), project_id=pid, status="returned", wp_id=None,
        book_amount=100, confirmed_amount=None, diff_amount=None, reply_date=None,
    )
    att = SimpleNamespace(id=uuid.uuid4(), project_id=pid, ocr_fields_cache={"requires_human_confirmation": True})

    async def get(model, _id):
        return {Confirmation: conf, Attachment: att}[model]

    db = MagicMock()
    db.get = AsyncMock(side_effect=get)
    db.execute = AsyncMock(return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=SimpleNamespace())))
    db.flush = AsyncMock()
    db.add = MagicMock()
    monkeypatch.setattr("app.services.confirmation_service.derive_source_wp_code_and_year",
                        AsyncMock(return_value=(None, None)))
    publish = AsyncMock()
    monkeypatch.setattr("app.services.event_bus.event_bus.publish_immediate", publish)

    await confirmation_evidence_service.apply_reply(
        db, confirmation_id=conf.id, attachment_id=att.id, confirmed_amount=90.0,
        reply_date="2025-06-30", target_status="matched", actor_user_id=uuid.uuid4())

    publish.assert_not_awaited()

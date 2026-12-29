"""batch undo tests"""
from __future__ import annotations
import json, uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch
import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from app.models.audit_platform_models import WorkpaperExtractionLog
from app.services.voucher_sampling_batch_undo import (
    row_user_kept, strip_node, undo_job_tables, undo_table, without_methodology_table,
)
PID = uuid.uuid4(); WP = uuid.uuid4(); B1 = uuid.uuid4(); B2 = uuid.uuid4(); USER = uuid.uuid4()

def row(batch, no, checked=False, remark=""):
    item = {"voucherNo": no, "conclusion": "ok" if checked else "", "remark": remark, "_gt": {"b": str(batch), "lfp": "fp-"+no}}
    return item

def test_strip_keeps_checked_and_filled_only():
    payload = {"occurrenceRows": [row(B1, "0001"), row(B1, "0002", True), row(B1, "0003", remark="note"), row(B2, "0004")]}
    new, removed, kept = strip_node(payload, str(B1))
    assert removed == 1
    assert [r["voucherNo"] for r in new["occurrenceRows"]] == ["0002", "0003", "0004"]
    assert {k["voucher_no"] for k in kept} == {"0002", "0003"}
    assert row_user_kept(row(B1, "0009")) is False

def test_methodology_drop():
    stored = json.dumps({"source": "batch", "accountCodes": ["1122"], "tables": [
        {"itemId": "K1-a", "samplingMethod": "mus", "sampleSize": 2, "populationCount": 10, "populationAmount": "100", "sampleAmount": "20"},
        {"itemId": "K1-b", "samplingMethod": "mus", "sampleSize": 1, "populationCount": 4, "populationAmount": "40", "sampleAmount": "10"},
    ]})
    left = json.loads(without_methodology_table(stored, "K1-a"))
    assert [t["itemId"] for t in left["tables"]] == ["K1-b"]
    assert without_methodology_table(json.dumps(left), "K1-b") is None
    plain = json.dumps({"samplingMethod": "random"})
    assert without_methodology_table(plain, "K1-a") == plain

class Writer:
    def __init__(self):
        self.rows = {}
    async def upsert(self, item_id, **kwargs):
        self.rows.setdefault(item_id, {}).update(kwargs)

def make_log(wp, batch, when, phase="final"):
    return WorkpaperExtractionLog(
        id=uuid.uuid4(), project_id=PID, workpaper_id=wp, user_id=USER, batch_id=batch,
        extraction_type="voucher_sampling", extraction_criteria={"phase": phase},
        is_undone=False, status="filled", created_at=when, total_matched=1, filled_count=1, fill_mode="append",
    )

@pytest.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: WorkpaperExtractionLog.__table__.create(c))
        await conn.exec_driver_sql("CREATE TABLE checklist_responses (id TEXT PRIMARY KEY, wp_id TEXT, item_id TEXT, remark TEXT, conclusion TEXT)")
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()

def job(rows, targets, status="succeeded", operation="voucher_sampling_batch"):
    class Job:
        project_id = PID
        result_ref = {"rows": rows}
        payload_ref = {"targets": targets}
    item = Job(); item.status = status; item.operation = operation
    return item

async def seed(session, logs, sheets):
    session.add_all(logs)
    import sqlalchemy as sa
    for item, remark in sheets.items():
        await session.execute(sa.text("INSERT INTO checklist_responses (id, wp_id, item_id, remark) VALUES (:i,:w,:k,:r)"),
            {"i": str(uuid.uuid4()), "w": str(WP), "k": item, "r": remark})
    await session.commit()

def user():
    return type("U", (), {"id": USER})()

@pytest.mark.asyncio
async def test_undo_removes_unchecked(db):
    now = datetime.now(timezone.utc)
    payload = json.dumps([row(B1, "0001"), row(B1, "0002", True)])
    method = json.dumps({"source": "batch", "accountCodes": [], "tables": [
        {"itemId": "K1-12-voucher-check", "samplingMethod": "mus", "sampleSize": 2, "populationCount": 2, "populationAmount": "1", "sampleAmount": "1"}]})
    log = make_log(WP, B1, now)
    await seed(db, [log], {"K1-12-voucher-check": payload, "K1-sampling-methodology": method})
    writer = Writer()
    with patch("app.services.checklist_response_writer.ChecklistResponseWriter.for_workpaper", AsyncMock(return_value=writer)), \
         patch("app.services.project_audit_phase.project_phase", AsyncMock(return_value="final")), \
         patch("app.deps.authorize_wp_edit", AsyncMock(return_value=PID)), \
         patch("app.services.sampling_registry_service.undo_sampling_registration", AsyncMock(return_value={"records": 1, "vouchers": 1})):
        out = await undo_table(db, PID, user(), item_id="K1-12-voucher-check", wp_id=WP, batch_id=B1, job_batches={str(B1)})
    assert out["status"] == "undone" and out["removed"] == 1
    assert [r["voucherNo"] for r in json.loads(writer.rows["K1-12-voucher-check"]["remark"])] == ["0002"]
    assert writer.rows["K1-sampling-methodology"]["remark"] is None
    await db.refresh(log)
    assert log.is_undone is True and log.status == "undone"

@pytest.mark.asyncio
async def test_later_batch_skipped(db):
    await seed(db, [make_log(WP, B1, datetime(2025,12,1,tzinfo=timezone.utc)), make_log(WP, B2, datetime(2025,12,2,tzinfo=timezone.utc))], {})
    with patch("app.deps.authorize_wp_edit", AsyncMock(return_value=PID)), \
         patch("app.services.project_audit_phase.project_phase", AsyncMock(return_value="final")):
        out = await undo_table(db, PID, user(), item_id="K1-12-voucher-check", wp_id=WP, batch_id=B1, job_batches={str(B1)})
    assert out["status"] == "skipped" and "\u53c8\u62bd\u8fc7" in out["reason"]

@pytest.mark.asyncio
async def test_same_job_other_table_allowed(db):
    await seed(db, [make_log(WP, B1, datetime(2025,12,1,tzinfo=timezone.utc)), make_log(WP, B2, datetime(2025,12,2,tzinfo=timezone.utc))],
               {"K1-12-voucher-check": json.dumps([row(B1, "1")])})
    writer = Writer()
    with patch("app.services.checklist_response_writer.ChecklistResponseWriter.for_workpaper", AsyncMock(return_value=writer)), \
         patch("app.services.project_audit_phase.project_phase", AsyncMock(return_value="final")), \
         patch("app.deps.authorize_wp_edit", AsyncMock(return_value=PID)), \
         patch("app.services.sampling_registry_service.undo_sampling_registration", AsyncMock(return_value={"records": 0, "vouchers": 0})):
        out = await undo_table(db, PID, user(), item_id="K1-12-voucher-check", wp_id=WP, batch_id=B1, job_batches={str(B1), str(B2)})
    assert out["status"] == "undone"

@pytest.mark.asyncio
async def test_preliminary_and_permission(db):
    now = datetime.now(timezone.utc)
    await seed(db, [make_log(WP, B1, now, phase="preliminary")], {})
    with patch("app.services.project_audit_phase.project_phase", AsyncMock(return_value="final")):
        locked = await undo_table(db, PID, user(), item_id="K1-12-voucher-check", wp_id=WP, batch_id=B1, job_batches={str(B1)})
    assert locked["status"] == "skipped" and "\u5e74\u5ba1" in locked["reason"]
    await seed(db, [make_log(WP, B2, datetime(2027,1,2,tzinfo=timezone.utc))], {})
    with patch("app.services.project_audit_phase.project_phase", AsyncMock(return_value="final")), \
         patch("app.deps.authorize_wp_edit", AsyncMock(side_effect=HTTPException(403, "no"))):
        denied = await undo_table(db, PID, user(), item_id="K1-12-voucher-check", wp_id=WP, batch_id=B2, job_batches={str(B2)})
    assert denied["status"] == "skipped" and "\u6743\u9650" in denied["reason"]

@pytest.mark.asyncio
async def test_job_gate(db):
    with pytest.raises(HTTPException):
        await undo_job_tables(db, PID, user(), job([], [], operation="voucher_sampling_preview"))
    with pytest.raises(HTTPException):
        await undo_job_tables(db, PID, user(), job([], [], status="running"))

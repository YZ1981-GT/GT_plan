"""按批撤销一键抽凭（spec voucher-sampling-subject-rules R10；voucher-sampling-batch-hardening R2 / R9）。"""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.audit_platform_models import WorkpaperExtractionLog
from app.services.voucher_sampling_batch_undo import (
    removed_amount,
    shrink_methodology_table,
    strip_node,
    undo_job_tables,
    undo_table,
    without_methodology_table,
)
from app.services.voucher_sampling_rows import build_sample_row

PID = uuid.uuid4(); WP = uuid.uuid4(); B1 = uuid.uuid4(); B2 = uuid.uuid4(); USER = uuid.uuid4()
ITEM = "K1-12-voucher-check"


def vk(no: str) -> str:
    return json.dumps(["2025", "C1", "2025-06-30", "记", no], ensure_ascii=False)


def fp(no: str, amount: str = "100.00") -> str:
    return json.dumps(["2025", "C1", "2025-06-30", "记", no, "1221", "D", amount, 0], ensure_ascii=False)


def row(batch, no, *, checked=False, remark_extra="", amount="100.00"):
    sample = {"voucher_key": vk(no), "line_fp": fp(no, amount), "voucher_no": no, "voucher_date": "2025-06-30",
              "summary": f"摘要{no}", "account_code": "1221", "debit_amount": float(amount), "credit_amount": None,
              "counterpart_account": "1002"}
    item = build_sample_row(sample, style="k1", phase="final", batch_id=str(batch), index=int(no))
    if checked:
        item["checks"][0] = True
    if remark_extra:
        item["remark"] += remark_extra
    return item


def style_k1(_container: str) -> str:
    return "k1"


def test_strip_removes_only_pristine_rows_of_the_batch():
    payload = {"occurrenceRows": [row(B1, "0001"), row(B1, "0002", checked=True),
                                  row(B1, "0003", remark_extra="；已核合同"), row(B2, "0004")]}
    new, removed, kept = strip_node(payload, str(B1), style_k1)
    assert [r["voucherNo"] for r in removed] == ["0001"]
    assert [r["voucherNo"] for r in new["occurrenceRows"]] == ["0002", "0003", "0004"]
    assert [r["voucherNo"] for r in kept] == ["0002", "0003"]


def test_fixed_engine_remark_alone_does_not_block_undo():
    """一键抽凭写的固定备注「一键抽凭写入，核对项未测」不是用户填写（原实现把它当成已填写，39 张表撤不掉）。"""
    new, removed, kept = strip_node([row(B1, "0001")], str(B1), style_k1)
    assert new == [] and len(removed) == 1 and kept == []


def test_methodology_drop_and_shrink():
    stored = json.dumps({"source": "batch", "accountCodes": ["1122"], "tables": [
        {"itemId": "K1-a", "samplingMethod": "mus", "sampleSize": 2, "populationCount": 10, "populationAmount": "100",
         "sampleAmount": "20"},
        {"itemId": "K1-b", "samplingMethod": "mus", "sampleSize": 1, "populationCount": 4, "populationAmount": "40",
         "sampleAmount": "10"},
    ]})
    left = json.loads(without_methodology_table(stored, "K1-a"))
    assert [t["itemId"] for t in left["tables"]] == ["K1-b"]
    assert without_methodology_table(json.dumps(left), "K1-b") is None
    plain = json.dumps({"samplingMethod": "random"})
    assert without_methodology_table(plain, "K1-a") == plain
    shrunk = json.loads(shrink_methodology_table(stored, "K1-a", 1, Decimal("5")))
    table = next(t for t in shrunk["tables"] if t["itemId"] == "K1-a")
    assert table["sampleSize"] == 1 and table["sampleAmount"] == "15" and table["coverageRate"] == 0.15
    assert shrunk["sampleSize"] == 2
    gone = json.loads(shrink_methodology_table(stored, "K1-a", 2, Decimal("20")))
    assert [t["itemId"] for t in gone["tables"]] == ["K1-b"]


def test_removed_amount_reads_fingerprints():
    assert removed_amount([row(B1, "0001", amount="100.00"), row(B1, "0002", amount="-50.50")]) == Decimal("150.50")


class Writer:
    def __init__(self):
        self.rows = {}

    async def upsert(self, item_id, **kwargs):
        self.rows.setdefault(item_id, {}).update(kwargs)


def make_log(wp, batch, when, phase="final", fps=()):
    return WorkpaperExtractionLog(
        id=uuid.uuid4(), project_id=PID, workpaper_id=wp, user_id=USER, batch_id=batch,
        extraction_type="voucher_sampling",
        extraction_criteria={"phase": phase, "item_id": ITEM, "filled_line_fps": list(fps)},
        is_undone=False, status="filled", created_at=when, total_matched=1, filled_count=1, fill_mode="append",
    )


@pytest.fixture
async def db():
    from app.models.workpaper_models import SampledVoucher

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: WorkpaperExtractionLog.__table__.create(c))
        await conn.run_sync(lambda c: SampledVoucher.__table__.create(c))
        await conn.exec_driver_sql(
            "CREATE TABLE checklist_responses (id TEXT PRIMARY KEY, wp_id TEXT, item_id TEXT, remark TEXT, conclusion TEXT)")
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


def job(rows, targets, status="succeeded", operation="voucher_sampling_batch"):
    return SimpleNamespace(project_id=PID, result_ref={"rows": rows}, payload_ref={"targets": targets},
                           status=status, operation=operation)


async def seed(session, logs, sheets):
    session.add_all(logs)
    for item, remark in sheets.items():
        await session.execute(sa.text("INSERT INTO checklist_responses (id, wp_id, item_id, remark) VALUES (:i,:w,:k,:r)"),
                              {"i": str(uuid.uuid4()), "w": str(WP), "k": item, "r": remark})
    await session.commit()


async def seed_vouchers(session, batch, nos):
    from app.models.workpaper_models import SampledVoucher

    for no in nos:
        session.add(SampledVoucher(id=uuid.uuid4(), project_id=PID, year=2025, voucher_no=no,
                                   voucher_date=date(2025, 6, 30), company_code="C1", voucher_type="记",
                                   working_paper_id=WP, batch_id=batch, is_deleted=False))
    await session.commit()


def user():
    return SimpleNamespace(id=USER)


def _patches(writer, lock=None):
    return (
        patch("app.services.checklist_response_writer.ChecklistResponseWriter.for_workpaper",
              AsyncMock(return_value=writer)),
        patch("app.services.project_audit_phase.project_phase", AsyncMock(return_value="final")),
        patch("app.deps.authorize_wp_edit", AsyncMock(return_value=PID)),
        patch("app.services.editing_lock_service.find_active_lock", AsyncMock(return_value=lock)),
        patch("app.services.sampling_registry_service.undo_sampling_registration",
              AsyncMock(return_value={"records": 1, "vouchers": 1})),
    )


METHOD = json.dumps({"source": "batch", "accountCodes": [], "tables": [
    {"itemId": ITEM, "samplingMethod": "mus", "sampleSize": 2, "populationCount": 2, "populationAmount": "400",
     "sampleAmount": "200"}]})


@pytest.mark.asyncio
async def test_undo_removes_all_pristine_rows_and_marks_log(db):
    log = make_log(WP, B1, datetime.now(timezone.utc))
    await seed(db, [log], {ITEM: json.dumps([row(B1, "0001"), row(B1, "0002")]), "K1-sampling-methodology": METHOD})
    writer = Writer()
    p = _patches(writer)
    with p[0], p[1], p[2], p[3], p[4]:
        out = await undo_table(db, PID, user(), item_id=ITEM, wp_id=WP, batch_id=B1, job_batches={str(B1)})
    assert out["status"] == "undone" and out["removed"] == 2 and out["kept"] == []
    assert ITEM not in writer.rows
    left = (await db.execute(sa.text(
        "SELECT remark FROM checklist_responses WHERE wp_id = :w AND item_id = :k"
    ), {"w": str(WP), "k": ITEM})).first()
    assert left is None
    assert writer.rows["K1-sampling-methodology"]["remark"] is None
    await db.refresh(log)
    assert log.is_undone is True and log.status == "undone"


@pytest.mark.asyncio
async def test_partial_undo_keeps_log_live_and_releases_only_removed_lines(db):
    kept_row = row(B1, "0002", checked=True)
    log = make_log(WP, B1, datetime.now(timezone.utc), fps=[fp("0001"), fp("0002")])
    await seed(db, [log], {ITEM: json.dumps([row(B1, "0001"), kept_row]), "K1-sampling-methodology": METHOD})
    await seed_vouchers(db, B1, ["0001", "0002"])
    writer = Writer()
    p = _patches(writer)
    with p[0], p[1], p[2], p[3], p[4] as registry:
        out = await undo_table(db, PID, user(), item_id=ITEM, wp_id=WP, batch_id=B1, job_batches={str(B1)})
    assert out["status"] == "partial" and out["removed"] == 1 and [k["voucher_no"] for k in out["kept"]] == ["0002"]
    assert [r["voucherNo"] for r in json.loads(writer.rows[ITEM]["remark"])] == ["0002"]
    registry.assert_not_awaited()
    await db.refresh(log)
    assert log.is_undone is False and log.status == "filled"
    assert log.extraction_criteria["released_line_fps"] == [fp("0001")]
    method = json.loads(writer.rows["K1-sampling-methodology"]["remark"])
    assert method["tables"][0]["sampleSize"] == 1 and method["tables"][0]["sampleAmount"] == "100.00"
    from app.models.workpaper_models import SampledVoucher
    live = (await db.execute(sa.select(SampledVoucher.voucher_no).where(SampledVoucher.is_deleted == sa.false()))).scalars().all()
    assert live == ["0002"] and out["projection"]["vouchers"] == 1


@pytest.mark.asyncio
async def test_locked_workpaper_is_skipped_without_changes(db):
    await seed(db, [make_log(WP, B1, datetime.now(timezone.utc))], {ITEM: json.dumps([row(B1, "0001")])})
    writer = Writer()
    lock = SimpleNamespace(holder_name="张三", heartbeat_at=datetime(2027, 1, 1, 6, 30, tzinfo=timezone.utc))
    p = _patches(writer, lock=lock)
    with p[0], p[1], p[2], p[3], p[4]:
        out = await undo_table(db, PID, user(), item_id=ITEM, wp_id=WP, batch_id=B1, job_batches={str(B1)})
    assert out["status"] == "skipped" and "张三" in out["reason"] and "正在编辑" in out["reason"]
    assert writer.rows == {}


@pytest.mark.asyncio
async def test_later_batch_skipped(db):
    await seed(db, [make_log(WP, B1, datetime(2025, 12, 1, tzinfo=timezone.utc)),
                    make_log(WP, B2, datetime(2025, 12, 2, tzinfo=timezone.utc))], {})
    with patch("app.deps.authorize_wp_edit", AsyncMock(return_value=PID)), \
         patch("app.services.project_audit_phase.project_phase", AsyncMock(return_value="final")):
        out = await undo_table(db, PID, user(), item_id=ITEM, wp_id=WP, batch_id=B1, job_batches={str(B1)})
    assert out["status"] == "skipped" and "又抽过" in out["reason"]


@pytest.mark.asyncio
async def test_same_job_other_table_allowed(db):
    await seed(db, [make_log(WP, B1, datetime(2025, 12, 1, tzinfo=timezone.utc)),
                    make_log(WP, B2, datetime(2025, 12, 2, tzinfo=timezone.utc))],
               {ITEM: json.dumps([row(B1, "0001")])})
    writer = Writer()
    p = _patches(writer)
    with p[0], p[1], p[2], p[3], p[4]:
        out = await undo_table(db, PID, user(), item_id=ITEM, wp_id=WP, batch_id=B1, job_batches={str(B1), str(B2)})
    assert out["status"] == "undone"


@pytest.mark.asyncio
async def test_preliminary_and_permission(db):
    now = datetime.now(timezone.utc)
    await seed(db, [make_log(WP, B1, now, phase="preliminary")], {})
    with patch("app.services.project_audit_phase.project_phase", AsyncMock(return_value="final")):
        locked = await undo_table(db, PID, user(), item_id=ITEM, wp_id=WP, batch_id=B1, job_batches={str(B1)})
    assert locked["status"] == "skipped" and "年审" in locked["reason"]
    await seed(db, [make_log(WP, B2, datetime(2027, 1, 2, tzinfo=timezone.utc))], {})
    with patch("app.services.project_audit_phase.project_phase", AsyncMock(return_value="final")), \
         patch("app.deps.authorize_wp_edit", AsyncMock(side_effect=HTTPException(403, "no"))):
        denied = await undo_table(db, PID, user(), item_id=ITEM, wp_id=WP, batch_id=B2, job_batches={str(B2)})
    assert denied["status"] == "skipped" and "权限" in denied["reason"]


@pytest.mark.asyncio
async def test_job_gate_accepts_finished_confirm_jobs_only(db):
    with pytest.raises(HTTPException) as preview:
        await undo_job_tables(db, PID, user(), job([], [], operation="voucher_sampling_preview"))
    assert preview.value.status_code == 404
    with pytest.raises(HTTPException) as running:
        await undo_job_tables(db, PID, user(), job([], [], status="running"))
    assert running.value.status_code == 409
    for status in ("failed", "cancelled", "succeeded"):
        assert await undo_job_tables(db, PID, user(), job([], [], status=status)) == []


@pytest.mark.asyncio
async def test_failed_confirm_job_undoes_tables_that_were_written(db):
    log = make_log(WP, B1, datetime.now(timezone.utc))
    await seed(db, [log], {ITEM: json.dumps([row(B1, "0001")])})
    writer = Writer()
    rows = [{"item_id": ITEM, "ok": True, "batch_id": str(B1)}, {"item_id": "K2-6-voucher-check", "ok": False}]
    targets = [{"item_id": ITEM, "wp_id": str(WP)}, {"item_id": "K2-6-voucher-check", "wp_id": str(WP)}]
    p = _patches(writer)
    with p[0], p[1], p[2], p[3], p[4]:
        out = await undo_job_tables(db, PID, user(), job(rows, targets, status="failed"))
    assert [r["status"] for r in out] == ["undone"]

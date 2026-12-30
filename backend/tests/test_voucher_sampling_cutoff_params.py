"""截止参数读写（spec voucher-sampling-subject-rules 任务 3，需求 R4.1 / R4.3）。

真 SQLite + 真 SQL：按真实列建 working_paper / checklist_responses / projects，写入经 ChecklistResponseWriter。
"""

from __future__ import annotations

import json
import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.services import voucher_sampling_cutoff_params as cp
from app.services.voucher_sampling_batch_targets import target_by_item

_DDL = (
    "CREATE TABLE working_paper (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, "
    "is_deleted BOOLEAN NOT NULL DEFAULT 0)",
    "CREATE TABLE projects (id TEXT PRIMARY KEY, audit_period_end DATE)",
    "CREATE TABLE checklist_responses (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, wp_id TEXT NOT NULL, "
    "item_id TEXT NOT NULL, conclusion TEXT, remark TEXT, wp_ref TEXT, updated_by TEXT, "
    "created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP, "
    "updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP, "
    "content_version INTEGER NOT NULL DEFAULT 1, UNIQUE (wp_id, item_id))",
)

I2_13 = target_by_item("I2-13-rows")
I2_14 = target_by_item("I2-14-rows")
K8_6 = target_by_item("K8-6-rows")
L8_PRE = target_by_item("L8-5-pre-period")
L8_POST = target_by_item("L8-5-post-period")
# window 格式、取侧可改的表（D4-17 收入截止，任务 6 加入目录）
WINDOW = target_by_item("D4-17-rows")


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.connect() as conn:
        for ddl in _DDL:
            await conn.execute(sa.text(ddl))
        await conn.commit()
        session = AsyncSession(bind=conn, expire_on_commit=False)
        try:
            yield session
        finally:
            await session.close()
    await engine.dispose()


@pytest_asyncio.fixture
async def wp(db):
    pid, wid = str(uuid.uuid4()), str(uuid.uuid4())
    await db.execute(sa.text("INSERT INTO projects (id, audit_period_end) VALUES (:id, :d)"),
                     {"id": pid, "d": date(2025, 6, 30)})
    await db.execute(sa.text("INSERT INTO working_paper (id, project_id, is_deleted) VALUES (:id, :pid, false)"),
                     {"id": wid, "pid": pid})
    await db.commit()
    return wid, pid


async def _put(db, wp, item_id: str, remark) -> None:
    wid, pid = wp
    await db.execute(
        sa.text("INSERT INTO checklist_responses (id, project_id, wp_id, item_id, remark) VALUES (:i, :p, :w, :k, :r)"),
        {"i": str(uuid.uuid4()), "p": pid, "w": wid, "k": item_id,
         "r": remark if isinstance(remark, str) else json.dumps(remark)},
    )


async def _get(db, wp, item_id: str):
    row = (await db.execute(sa.text("SELECT remark FROM checklist_responses WHERE wp_id = :w AND item_id = :k"),
                            {"w": wp[0], "k": item_id})).first()
    return row and row[0]


async def _read(db, wp, target):
    return await cp.read_cutoff_params(db, target, wp_id=wp[0], project_id=wp[1])


@pytest.mark.asyncio
async def test_nothing_saved_gives_default_five_five_and_project_period_end(db, wp):
    p = await _read(db, wp, I2_13)
    assert (p.days_before, p.days_after, p.exclude_closing, p.amount_min) == (5, 5, True, Decimal("0"))
    assert p.cutoff_date == date(2025, 6, 30)
    assert p.window_side == "pre"
    assert (await _read(db, wp, I2_14)).window_side == "post"


@pytest.mark.asyncio
async def test_cycle_reads_page_fields_and_falls_back_to_shared(db, wp):
    await _put(db, wp, "I2-cutoff-shared-criteria",
               {"cutoffDate": "2025-12-31", "daysBefore": 7, "daysAfter": 3, "amountThreshold": 1000.5})
    shared = await _read(db, wp, I2_13)
    assert (shared.cutoff_date, shared.days_before, shared.days_after, shared.amount_min) == (
        date(2025, 12, 31), 7, 3, Decimal("1000.5"))
    await _put(db, wp, "I2-13-sample-criteria",
               {"cutoffDate": "2025-12-20", "daysBefore": 0, "daysAfter": 90, "excludeClosing": False,
                "windowSide": "both", "firstYearClient": True})
    own = await _read(db, wp, I2_13)
    # 页面 Number(0)||默认 → 5；超过 60 按 60
    assert (own.cutoff_date, own.days_before, own.days_after) == (date(2025, 12, 20), 5, 60)
    assert (own.exclude_closing, own.window_side) == (False, "both")


@pytest.mark.asyncio
async def test_k8_single_day_count_applies_to_both_sides(db, wp):
    await _put(db, wp, "K8-6-criteria", {"sampleDays": 8, "sampleCount": 3, "firstEngagement": False})
    p = await _read(db, wp, K8_6)
    assert (p.days_before, p.days_after, p.window_side, p.cutoff_date) == (8, 8, "pre", date(2025, 6, 30))


@pytest.mark.asyncio
async def test_window_reads_new_key_and_date_key_wins(db, wp):
    await _put(db, wp, "D4-17-cutoff-window",
               {"daysBefore": 4, "daysAfter": 6, "windowSide": "post", "excludeClosing": False,
                "amountMin": 500, "cutoffDate": "2025-11-30"})
    p = await _read(db, wp, WINDOW)
    assert (p.days_before, p.days_after, p.window_side, p.exclude_closing, p.amount_min) == (
        4, 6, "post", False, Decimal("500"))
    assert p.cutoff_date == date(2025, 11, 30)
    await _put(db, wp, "D4-17-cutoff-date", "2025-12-31")  # 纯日期，与 L8-5-reportDate 存法相同
    assert (await _read(db, wp, WINDOW)).cutoff_date == date(2025, 12, 31)


@pytest.mark.asyncio
async def test_l8_side_is_fixed_regardless_of_saved_side(db, wp):
    await _put(db, wp, "L8-5-cutoff-window", {"daysBefore": 3, "daysAfter": 9, "windowSide": "both"})
    await _put(db, wp, "L8-5-reportDate", "2025-12-31")
    pre, post = await _read(db, wp, L8_PRE), await _read(db, wp, L8_POST)
    assert (pre.window_side, post.window_side) == ("pre", "post")
    assert pre.cutoff_date == post.cutoff_date == date(2025, 12, 31)
    assert cp.window_side_of(L8_PRE, cp.CutoffParams(window_side="both")) == "pre"


@pytest.mark.asyncio
async def test_cycle_write_back_keeps_other_fields(db, wp):
    await _put(db, wp, "I2-13-sample-criteria",
               {"cutoffDate": "2025-12-31", "daysBefore": 5, "daysAfter": 5, "amountThreshold": 0,
                "firstYearClient": True})
    params = cp.CutoffParams(cutoff_date=date(2025, 12, 25), days_before=10, days_after=2,
                             window_side="both", exclude_closing=False, amount_min=Decimal("2000"))
    await cp.write_cutoff_params(db, I2_13, params, wp_id=wp[0], project_id=wp[1])
    stored = json.loads(await _get(db, wp, "I2-13-sample-criteria"))
    assert stored == {"cutoffDate": "2025-12-25", "daysBefore": 10, "daysAfter": 2, "amountThreshold": 2000,
                      "firstYearClient": True, "excludeClosing": False, "windowSide": "both"}
    back = await _read(db, wp, I2_13)
    assert back.model_dump() == params.model_dump()


@pytest.mark.asyncio
async def test_k8_write_back_keeps_sample_days_unless_equal(db, wp):
    await _put(db, wp, "K8-6-criteria", {"sampleDays": 8, "sampleCount": 3, "firstEngagement": True})
    await cp.write_cutoff_params(db, K8_6, cp.CutoffParams(days_before=3, days_after=7),
                                 wp_id=wp[0], project_id=wp[1])
    stored = json.loads(await _get(db, wp, "K8-6-criteria"))
    assert (stored["sampleDays"], stored["sampleCount"], stored["firstEngagement"]) == (8, 3, True)
    assert (stored["daysBefore"], stored["daysAfter"]) == (3, 7)
    assert "cutoffDate" not in stored  # 截止日没给：不写
    p = await _read(db, wp, K8_6)
    assert (p.days_before, p.days_after) == (3, 7)
    await cp.write_cutoff_params(db, K8_6, cp.CutoffParams(days_before=6, days_after=6),
                                 wp_id=wp[0], project_id=wp[1])
    assert json.loads(await _get(db, wp, "K8-6-criteria"))["sampleDays"] == 6


@pytest.mark.asyncio
async def test_window_write_puts_date_in_date_key_and_skips_fixed_side(db, wp):
    await _put(db, wp, "L8-5-reportDate", "2025-12-31")
    params = cp.CutoffParams(cutoff_date=date(2026, 1, 15), days_before=4, days_after=4, window_side="both")
    merged = await cp.write_cutoff_params(db, L8_PRE, params, wp_id=wp[0], project_id=wp[1])
    assert "windowSide" not in merged and "cutoffDate" not in merged
    assert await _get(db, wp, "L8-5-reportDate") == "2026-01-15"
    assert (await _read(db, wp, L8_PRE)).cutoff_date == date(2026, 1, 15)


@pytest.mark.asyncio
async def test_write_back_only_given_fields_keeps_saved_date_side_and_days(db, wp):
    """一键抽凭只改截止日前天数：截止日、取侧、其他窗口字段用保存值，模型默认值不覆盖。"""
    await _put(db, wp, "D4-17-cutoff-window", {"daysBefore": 4, "daysAfter": 9, "windowSide": "post",
                                                "excludeClosing": False, "amountMin": 500})
    await _put(db, wp, "D4-17-cutoff-date", "2025-11-30")
    merged = await cp.write_cutoff_params(db, WINDOW, cp.CutoffParams(days_before=3), wp_id=wp[0], project_id=wp[1])
    assert merged == {"daysBefore": 3, "daysAfter": 9, "windowSide": "post", "excludeClosing": False,
                      "amountMin": 500}
    assert await _get(db, wp, "D4-17-cutoff-date") == "2025-11-30"
    back = await _read(db, wp, WINDOW)
    assert (back.cutoff_date, back.days_before, back.days_after, back.window_side) == (
        date(2025, 11, 30), 3, 9, "post")


E1_BANK = target_by_item("E1-cutoff-bank-rows")
# E1-21 页面截止取数面板保存的参数（toPanelParams：六项截止参数 + 四个筛选项）
PANEL_SAVED = {"cutoffDate": "2025-12-31", "daysBefore": 3, "daysAfter": 7, "windowSide": "post",
               "excludeClosing": False, "amountThreshold": 8000, "directionFilter": "credit",
               "voucherTypeFilter": ["记"], "summaryKeyword": "货款", "excludeExtracted": True}


@pytest.mark.asyncio
async def test_panel_reads_amount_threshold_and_cutoff_date_from_the_panel_key(db, wp):
    assert (await _read(db, wp, E1_BANK)).window_side == "both"  # 没保存：默认两侧，截止日项目期末
    await _put(db, wp, "E1-cutoff-params-bank", PANEL_SAVED)
    p = await _read(db, wp, E1_BANK)
    assert (p.cutoff_date, p.days_before, p.days_after, p.window_side) == (date(2025, 12, 31), 3, 7, "post")
    assert (p.exclude_closing, p.amount_min) == (False, Decimal("8000"))


@pytest.mark.asyncio
async def test_panel_write_back_uses_amount_threshold_and_keeps_panel_filters(db, wp):
    await _put(db, wp, "E1-cutoff-params-bank", PANEL_SAVED)
    params = cp.CutoffParams(days_before=5, amount_min=Decimal("12000.5"))
    merged = await cp.write_cutoff_params(db, E1_BANK, params, wp_id=wp[0], project_id=wp[1])
    stored = json.loads(await _get(db, wp, "E1-cutoff-params-bank"))
    assert stored == merged == {**PANEL_SAVED, "daysBefore": 5, "amountThreshold": 12000.5}
    assert "amountMin" not in stored  # 页面面板只认 amountThreshold
    back = await _read(db, wp, E1_BANK)
    assert (back.days_before, back.amount_min, back.cutoff_date) == (5, Decimal("12000.5"), date(2025, 12, 31))


def test_params_range_is_validated():
    with pytest.raises(ValueError):
        cp.CutoffParams(days_before=0)
    with pytest.raises(ValueError):
        cp.CutoffParams(days_after=61)
    with pytest.raises(ValueError):
        cp.CutoffParams(amount_min=Decimal("-1"))

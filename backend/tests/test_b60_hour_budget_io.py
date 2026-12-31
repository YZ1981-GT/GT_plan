"""B60-1 工时表 Excel 导出导入往返（spec b60-hour-budget-excel-roundtrip）。

真 SQLite + 真 SQL：按生产列建 ``working_paper`` / ``wp_index`` / ``checklist_responses``，服务语句原样执行；
xlsx 用 openpyxl 读写真文件（权威模板）。端点用只挂本 router 的最小应用 + httpx 真发请求。
"""
from __future__ import annotations

import json
import uuid
from io import BytesIO
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
import sqlalchemy as sa
from fastapi import FastAPI
from openpyxl import load_workbook
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.services import b60_hour_budget_io as io_svc
from app.services.workpaper_sync import pilot_simple_checklist as pilot

_DDL = (
    "CREATE TABLE wp_index (id TEXT PRIMARY KEY, wp_code TEXT NOT NULL)",
    "CREATE TABLE working_paper (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, wp_index_id TEXT NOT NULL, "
    "is_deleted BOOLEAN NOT NULL DEFAULT 0)",
    "CREATE TABLE checklist_responses (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, wp_id TEXT NOT NULL, "
    "item_id TEXT NOT NULL, conclusion TEXT, remark TEXT, wp_ref TEXT, updated_by TEXT, "
    "created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP, "
    "updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP, "
    "content_version INTEGER NOT NULL DEFAULT 1, UNIQUE (wp_id, item_id))",
)

ITEM = io_svc.STORE_ITEM_ID
T7, T8, T9 = (io_svc.template_row_uuid(r) for r in (7, 8, 9))


def _row(rid: str, **fields) -> dict:
    base = {"rowUuid": rid}
    base.update(fields)
    return base


#: 两行在模板位置（第 7、9 行）+ 一行面板写的字符串金额 + 一行模板外身份。
ROWS = [
    _row(T7, grade="合伙人", member_name="张三", budget_execution_hours="8", budget_review_hours="2",
         hourly_rate="1500", actual_execution_hours="7.5", actual_review_hours=None, variance_note=""),
    _row(T9, grade="高级经理Ⅱ", member_name="李四", budget_execution_hours=40, budget_review_hours=0,
         hourly_rate=900, actual_execution_hours=38, actual_review_hours=1, variance_note="多花 2 小时"),
    _row("6f1c2c9e-0000-4000-8000-000000000001", grade="外聘", member_name="王五", budget_execution_hours="3",
         budget_review_hours="0", hourly_rate="600", actual_execution_hours="3", actual_review_hours="0",
         variance_note="约 3 小时"),
]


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


async def _make_wp(db, code: str) -> SimpleNamespace:
    ref = SimpleNamespace(id=str(uuid.uuid4()), project_id=str(uuid.uuid4()), index_id=str(uuid.uuid4()))
    await db.execute(sa.text("INSERT INTO wp_index (id, wp_code) VALUES (:i, :c)"), {"i": ref.index_id, "c": code})
    await db.execute(
        sa.text("INSERT INTO working_paper (id, project_id, wp_index_id, is_deleted) VALUES (:id, :p, :i, false)"),
        {"id": ref.id, "p": ref.project_id, "i": ref.index_id},
    )
    await db.commit()
    return ref


@pytest_asyncio.fixture
async def wp(db):
    return await _make_wp(db, "B60-1")


async def _seed(db, wp_id: str, rows) -> None:
    await db.execute(
        sa.text(
            "INSERT INTO checklist_responses (id, project_id, wp_id, item_id, remark) "
            "SELECT :id, project_id, id, :item, :remark FROM working_paper WHERE id = :w"
        ),
        {"id": str(uuid.uuid4()), "item": ITEM, "remark": json.dumps(rows, ensure_ascii=False), "w": wp_id},
    )
    await db.commit()


async def _stored(db, wp_id: str):
    return (
        await db.execute(
            sa.text("SELECT remark, content_version FROM checklist_responses WHERE wp_id = :w AND item_id = :i"),
            {"w": wp_id, "i": ITEM},
        )
    ).first()


def _sheet(content: bytes, data_only: bool = False):
    return load_workbook(BytesIO(content), data_only=data_only)[io_svc.SHEET]


def _rename_footer(ws) -> None:
    """「合计」随模板外的行下移，按文字找到它再改名。"""
    row = next(r for r in range(7, ws.max_row + 1) if ws[f"A{r}"].value == "合计")
    ws[f"A{row}"] = "小计"


def _edit(content: bytes, edits: dict[str, object]) -> bytes:
    wb = load_workbook(BytesIO(content))
    ws = wb[io_svc.SHEET]
    for cell, value in edits.items():
        ws[cell] = value
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


# ─── 导出 ─────────────────────────────────────────────────────────────────


def test_constants_come_from_online_edit_definition():
    assert io_svc.SHEET == pilot.MANAGED_SHEET == "B60-1工时预算与控制表"
    assert io_svc.STORE_ITEM_ID == "B60-1-hour-budget-rows"
    assert T7 == "GTROW-B601-0007"
    assert [k for k, *_ in io_svc.EDITABLE] == [
        "grade", "member_name", "budget_execution_hours", "budget_review_hours", "hourly_rate",
        "actual_execution_hours", "actual_review_hours", "variance_note",
    ]


def test_template_hash_is_checked(monkeypatch):
    monkeypatch.setattr(io_svc._pilot, "TEMPLATE_SHA256", "0" * 64)
    with pytest.raises(RuntimeError, match="模板已变化"):
        io_svc.build_workbook([])


def test_blank_export_keeps_template_and_writes_template_ids():
    ws = _sheet(io_svc.build_workbook([]))
    assert ws["A7"].value == "合伙人" and ws["B7"].value is None
    assert ws["F7"].value == "=(C7+D7)*E7"
    assert [ws[f"J{r}"].value for r in (7, 23)] == [T7, "GTROW-B601-0023"]
    assert ws.column_dimensions["J"].hidden is True
    assert ws["A24"].value == "合计"


def test_export_places_template_rows_in_place_and_extra_rows_before_footer():
    ws = _sheet(io_svc.build_workbook(ROWS))
    assert (ws["B7"].value, ws["C7"].value, ws["G7"].value) == ("张三", 8, 7.5)  # 字符串金额写成数字
    assert ws["A8"].value == "高级经理Ⅲ" and ws["J8"].value == T8  # 没有数据的模板行保持原样
    assert (ws["B9"].value, ws["I9"].value, ws["J9"].value) == ("李四", "多花 2 小时", T9)
    # 模板外的行插在「合计」前，样式与公式照第 23 行
    assert (ws["B24"].value, ws["J24"].value, ws["F24"].value) == ("王五", ROWS[2]["rowUuid"], "=(C24+D24)*E24")
    assert ws["A25"].value == "合计"
    assert ws.print_area == "'B60-1工时预算与控制表'!$A$1:$H$25"


def test_export_clears_template_grade_when_stored_row_has_no_grade():
    ws = _sheet(io_svc.build_workbook([_row(T7, member_name="张三")]))
    assert ws["A7"].value is None and ws["B7"].value == "张三"


# ─── 往返 ─────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_roundtrip_unchanged_does_not_write(db, wp):
    await _seed(db, wp.id, ROWS)
    before = await _stored(db, wp.id)
    content = await io_svc.export_data(db, wp.id)
    stats = await io_svc.import_data(db, wp.id, content)
    await db.commit()
    assert stats.written is False and (stats.updated, stats.added, stats.kept) == (0, 0, 0)
    assert await _stored(db, wp.id) == before  # 逐字节不变、版本号不涨


@pytest.mark.asyncio
async def test_edited_values_land_on_same_row_uuid(db, wp):
    await _seed(db, wp.id, ROWS)
    content = _edit(await io_svc.export_data(db, wp.id), {"C9": 45, "I24": "改过", "B7": "张三丰"})
    stats = await io_svc.import_data(db, wp.id, content)
    await db.commit()
    rows = json.loads((await _stored(db, wp.id)).remark)
    assert [r["rowUuid"] for r in rows] == [r["rowUuid"] for r in ROWS]  # 顺序与身份不变
    assert rows[0]["member_name"] == "张三丰" and rows[0]["budget_execution_hours"] == "8"
    assert rows[1]["budget_execution_hours"] == 45
    assert rows[2]["variance_note"] == "改过"
    assert stats.written and stats.updated == 3 and stats.added == 0


@pytest.mark.asyncio
async def test_new_row_in_template_position_gets_template_id(db, wp):
    content = _edit(await io_svc.export_template(db, wp.id), {"B8": "赵六", "C8": 10})
    stats = await io_svc.import_data(db, wp.id, content)
    await db.commit()
    rows = json.loads((await _stored(db, wp.id)).remark)
    # 只有填了姓名的那行建出来；预置级别的空行不建
    assert [(r["rowUuid"], r["grade"], r["member_name"], r["budget_execution_hours"]) for r in rows] == [
        (T8, "高级经理Ⅲ", "赵六", 10)
    ]
    assert stats.added == 1
    # 同一文件再导一次不会多出行
    again = await io_svc.import_data(db, wp.id, content)
    assert again.written is False


@pytest.mark.asyncio
async def test_template_export_leaves_ids_blank_and_import_does_not_clear(db, wp):
    await _seed(db, wp.id, ROWS)
    blank = await io_svc.export_template(db, wp.id)
    ws = _sheet(blank)
    assert all(ws[f"J{r}"].value is None for r in range(7, 24)) and ws["B7"].value is None
    # 在空白模板第 7 行只填实际执行工时：按行号认到张三那行，只改这一格，其余格不被清空
    stats = await io_svc.import_data(db, wp.id, _edit(blank, {"G7": 6}))
    rows = json.loads((await _stored(db, wp.id)).remark)
    assert rows[0] == {**ROWS[0], "actual_execution_hours": 6}
    assert rows[1:] == ROWS[1:] and stats.updated == 1 and stats.added == 0


@pytest.mark.asyncio
async def test_rows_without_id_use_row_number_and_avoid_claimed_ids(db, wp):
    content = io_svc.build_workbook([])  # 无行时的数据导出：J 列是模板行身份
    # 用户在第 8 行上方插入一行：原第 8 行（J=T8）下移到第 9 行，新行 J 为空
    wb = load_workbook(BytesIO(content))
    ws = wb[io_svc.SHEET]
    ws.insert_rows(8)
    ws["B8"], ws["B9"] = "新人", "原八行"
    out = BytesIO()
    wb.save(out)
    parsed = {p.row: p.row_uuid for p in io_svc.parse_workbook(out.getvalue())}
    assert parsed[9] == T8  # 下移的行身份跟着走
    assert parsed[8].startswith("GTROW-B601-IMP-")  # T8 已被占用 ⇒ 派生 id
    assert io_svc.parse_workbook(out.getvalue())[1].row_uuid == parsed[8]  # 同一文件同一 id


@pytest.mark.asyncio
async def test_rows_missing_from_file_are_kept_and_reported(db, wp):
    await _seed(db, wp.id, ROWS)
    content = _edit(await io_svc.export_data(db, wp.id), {"J24": None, "B24": None, "C24": None})
    stats = await io_svc.import_data(db, wp.id, content)
    rows = json.loads((await _stored(db, wp.id)).remark)
    assert [r["rowUuid"] for r in rows] == [r["rowUuid"] for r in ROWS]
    assert stats.kept == 1 and any("已保留未删除" in w for w in stats.warnings)


@pytest.mark.asyncio
async def test_new_row_without_name_is_not_created_and_reported(db, wp):
    content = _edit(await io_svc.export_template(db, wp.id), {"C10": 5})
    stats = await io_svc.import_data(db, wp.id, content)
    assert stats.written is False
    assert any("第 10 行没有填姓名" in w for w in stats.warnings)
    assert await _stored(db, wp.id) is None


@pytest.mark.parametrize(
    ("base", "message"),
    [
        ([{"grade": "旧", "member_name": "无身份"}, ROWS[0]], "缺行身份"),
        ([ROWS[0], {**ROWS[1], "rowUuid": T7}], "重复的行身份"),
    ],
)
def test_malformed_stored_rows_are_refused(base, message):
    parsed = io_svc.parse_workbook(io_svc.build_workbook([]))
    with pytest.raises(ValueError, match=message):
        io_svc.merge_rows(parsed, base)


def test_amount_normalization_keeps_stored_value():
    parsed = [io_svc.ParsedRow(row=7, row_uuid=T7, values={**{k: None for k, *_ in io_svc.EDITABLE},
                                                            "grade": "合伙人", "member_name": "张三",
                                                            "budget_execution_hours": 8.0,
                                                            "budget_review_hours": 2, "hourly_rate": 1500,
                                                            "actual_execution_hours": 7.5})]
    merged, stats = io_svc.merge_rows(parsed, [ROWS[0]])
    assert merged == [ROWS[0]] and stats.written is False


# ─── 拒绝（不写库）─────────────────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda wb: wb.remove(wb[io_svc.SHEET]), "没有「B60-1工时预算与控制表」页"),
        (lambda wb: wb[io_svc.SHEET].__setitem__("B5", "名字"), "表头与 B60-1 工时表模板不一致：B5"),
        (lambda wb: _rename_footer(wb[io_svc.SHEET]), "找不到「合计」行"),
        (lambda wb: wb[io_svc.SHEET].__setitem__("J8", T7), "行身份重复（第 7 行与第 8 行）"),
    ],
)
async def test_bad_files_are_rejected_without_writing(db, wp, mutate, message):
    await _seed(db, wp.id, ROWS)
    before = await _stored(db, wp.id)
    wb = load_workbook(BytesIO(await io_svc.export_data(db, wp.id)))
    mutate(wb)
    out = BytesIO()
    wb.save(out)
    with pytest.raises(ValueError, match=message.replace("（", r"\（").replace("）", r"\）")):
        await io_svc.import_data(db, wp.id, out.getvalue())
    assert await _stored(db, wp.id) == before


@pytest.mark.asyncio
async def test_not_an_xlsx_is_rejected(db, wp):
    with pytest.raises(ValueError, match="无法按 xlsx 读取"):
        await io_svc.import_data(db, wp.id, b"not a workbook")


@pytest.mark.asyncio
async def test_only_b601_workpaper(db):
    other = await _make_wp(db, "B60")
    with pytest.raises(ValueError, match="这张底稿是 B60"):
        await io_svc.export_data(db, other.id)
    with pytest.raises(io_svc.B601NotFound):
        await io_svc.export_data(db, str(uuid.uuid4()))


@pytest.mark.asyncio
async def test_unparsable_store_is_refused(db, wp):
    await db.execute(
        sa.text("INSERT INTO checklist_responses (id, project_id, wp_id, item_id, remark) VALUES (:i, :p, :w, :t, :r)"),
        {"i": str(uuid.uuid4()), "p": wp.project_id, "w": wp.id, "t": ITEM, "r": "{坏"},
    )
    with pytest.raises(ValueError, match="无法解析"):
        await io_svc.export_data(db, wp.id)


# ─── 端点 ─────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_endpoints_roundtrip(db, wp):
    from app.core.database import get_db
    from app.deps import get_current_user
    from app.routers.b60_hour_budget_io import router

    await _seed(db, wp.id, ROWS)
    app = FastAPI()
    app.include_router(router)

    async def _db():
        yield db

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=uuid.uuid4())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
        r = await client.get(f"/api/b60-hour-budget/{wp.id}/export-data")
        assert r.status_code == 200
        assert "filename*=UTF-8''" in r.headers["content-disposition"]
        edited = _edit(r.content, {"C7": 9})
        r2 = await client.post(
            f"/api/b60-hour-budget/{wp.id}/import-data",
            files={"file": ("b601.xlsx", edited, io_svc.XLSX_MIME)},
        )
        assert r2.status_code == 200, r2.text
        assert r2.json()["updated"] == 1 and r2.json()["written"] is True
        bad = await client.post(
            f"/api/b60-hour-budget/{wp.id}/import-data", files={"file": ("x.xlsx", b"x", io_svc.XLSX_MIME)}
        )
        assert bad.status_code == 400
        missing = await client.get(f"/api/b60-hour-budget/{uuid.uuid4()}/export-template")
        assert missing.status_code == 404
    rows = json.loads((await _stored(db, wp.id)).remark)
    assert rows[0]["budget_execution_hours"] == 9

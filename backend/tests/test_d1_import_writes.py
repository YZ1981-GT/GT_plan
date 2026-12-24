"""D1 Excel 导入写库与 D1-1 审定表行数组（spec consol-note-d1-refresh-integrity 收尾一轮遗留两项）。

① 写库：各 sheet 导入原先直接拼 ``INSERT … VALUES (…, NOW()) ON CONFLICT``。SQLite 没有 ``NOW()``；真库
   ``checklist_responses.project_id`` NOT NULL 无默认，PG 先校验待插入元组再判冲突 ⇒ 新行、已有行都报
   NotNullViolation（2026-12-24 临时库实测）⇒ D1 各 sheet 的 Excel 导入在真库上从未写成功过。
② D1-1：审定表存在行数组 ``D1-adj-rows``。原导出按逐格键 ``D1-adj-{行}-{字段}`` 取数（真库逐格键 0 条 ⇒ 导出全 0），
   导入写逐格键（页面与统一刷新都优先读行数组 ⇒ 写了也不生效）。
"""
from __future__ import annotations

import io
import json
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from openpyxl import Workbook, load_workbook
from starlette.datastructures import UploadFile

from tests._d1_baseline import d1_world

_HEADERS = ["行键", "项目", "期初未审", "期初AJE", "期初RJE", "期末未审", "期末AJE", "期末RJE", "原因分析"]
_COL = {name: i for i, name in enumerate(_HEADERS)}
#: 样本（建议书第一节）：D1-2 银承期初 131,550,200.96、期末 20,209,198.18；审定表坏账为人工录入 3,800,000 / 4,010,000
G0, G1, M0, M1 = 131550200.96, 20209198.18, 3800000.0, 4010000.0


def _row(key: str, label: str = "", **values) -> list:
    out: list = [key, label, *[None] * (len(_HEADERS) - 2)]
    for header, value in values.items():
        out[_COL[header]] = value
    return out


def _sheet(*rows: list):
    wb = Workbook()
    ws = wb.active
    ws.append(_HEADERS)
    for r in rows:
        ws.append(r)
    return ws


async def _export(env) -> list[tuple]:
    from app.routers.wp_render_strategies._d1_import_export._impl import _export_d1_1_data

    async with env.factory() as db:
        resp = await _export_d1_1_data(str(env.wp_id), db)
    body = b"".join([chunk async for chunk in resp.body_iterator])
    return [tuple(r) for r in load_workbook(io.BytesIO(body)).active.iter_rows(values_only=True)]


async def _import_d1_1(env, ws) -> dict:
    from app.routers.wp_render_strategies._d1_import_export._impl import _import_d1_1_data

    async with env.factory() as db:
        return await _import_d1_1_data(str(env.wp_id), ws, list(_HEADERS), db, confirmed_by="编制人乙")


async def _item(env, item_id: str) -> dict | None:
    async with env.factory() as db:
        row = (await db.execute(sa.text(
            "SELECT remark, conclusion, project_id, content_version FROM checklist_responses "
            "WHERE wp_id = :w AND item_id = :i"), {"w": str(env.wp_id), "i": item_id})).first()
    return None if row is None else {"remark": row[0], "conclusion": row[1], "project_id": row[2], "version": row[3]}


async def _adj_rows(env) -> dict[str, dict]:
    item = await _item(env, "D1-adj-rows")
    return {r["rowId"]: r for r in json.loads(item["remark"])} if item else {}


# ── D1-1 导出 ────────────────────────────────────────────────────────────────────


async def test_export_reads_adjudication_row_array(monkeypatch):
    """导出金额取行数组（与页面同一份）：原值跟随 D1-2、坏账为人工录入；行按票据种类逐行写出。"""
    async with d1_world(monkeypatch, "sample", protected=True) as env:
        rows = await _export(env)
    assert list(rows[0]) == _HEADERS
    by_key = {r[0]: r for r in rows[1:]}
    assert [r[0] for r in rows[1:]] == ["gross-bank", "gross-commercial", "bd-bank", "bd-commercial", "tb",
                                        "zero-confirmed"]
    bank = by_key["gross-bank"]
    assert bank[1] == "原值-银行承兑汇票"
    # 按分写出：D1-2 期初 − 本期减少的浮点尾差（20209198.179999992）不进文件
    assert (bank[_COL["期初未审"]], bank[_COL["期末未审"]]) == (G0, G1)
    assert bank[_COL["期末AJE"]] == pytest.approx(1000.0)  # 人工保护格（S2）照存储值
    bd = by_key["bd-bank"]
    assert bd[_COL["期初未审"]] == pytest.approx(M0) and bd[_COL["期末未审"]] == pytest.approx(M1)
    assert by_key["gross-commercial"][_COL["期末未审"]] == 0


async def test_export_lists_d1_2_extra_category(monkeypatch):
    """D1-2 多出的票据种类在审定表单独出行（原导出写死银承 / 商承两类）。"""
    async with d1_world(monkeypatch, "sample") as env:
        cat = json.loads((await _item(env, "D1-cat-rows"))["remark"])
        cat.append({"rowId": "dynamic-fin", "category": "财务公司承兑汇票", "priorUnadjusted": 500,
                    "currentIncrease": 100, "currentDecrease": 0})
        async with env.factory() as db:
            await db.execute(sa.text("UPDATE checklist_responses SET remark = :r WHERE wp_id = :w AND item_id = 'D1-cat-rows'"),
                             {"r": json.dumps(cat, ensure_ascii=False), "w": str(env.wp_id)})
            await db.commit()
        by_key = {r[0]: r for r in (await _export(env))[1:]}
    fin = by_key["gross-c-fin"]
    assert fin[1] == "原值-财务公司承兑汇票"
    assert (fin[_COL["期初未审"]], fin[_COL["期末未审"]]) == (500, 600)
    assert "bd-c-fin" in by_key


# ── D1-1 导入 ────────────────────────────────────────────────────────────────────


async def test_import_writes_row_array_and_reports_followed_cells(monkeypatch):
    """导入写进行数组；有明细的种类未审数跟随 D1-2（D-3）不写并提示；试算平衡表数是推送键不写并提示；空格不动。"""
    async with d1_world(monkeypatch, "sample") as env:
        result = await _import_d1_1(env, _sheet(
            _row("gross-bank", "原值-银行承兑汇票", 期末AJE=300, 期末未审=999, 原因分析="期后已兑付"),
            _row("bd-bank", "坏账准备-银行承兑汇票", 期末未审=4020000),
            _row("tb", "试算平衡表数", 期末未审=1),
        ))
        rows = await _adj_rows(env)
        reason = await _item(env, "D1-adj-gross-bank-reason")
        tb = await _item(env, "D1-adj-tb-amount")
    assert result["ok"] is True
    assert rows["gross-bank"]["current-aje"] == 300
    assert rows["gross-bank"]["current-unadj"] == pytest.approx(G1)  # 跟随 D1-2，导入的 999 不写
    assert rows["bd-bank"]["current-unadj"] == 4020000              # 坏账无 D1-4 明细 ⇒ 人工值可改
    assert rows["bd-bank"]["prior-unadj"] == M0                     # 文件里空着 ⇒ 不动（不当 0 覆盖）
    assert reason["remark"] == "期后已兑付"
    assert tb is None                                               # 推送键不由导入写
    notices = "；".join(result["notices"])
    assert "原值-银行承兑汇票" in notices and "期末未审" in notices and "D1-2" in notices
    assert "试算平衡表数" in notices
    assert result["warning"] == "；".join(result["notices"])


async def test_import_matches_rows_by_label_and_skips_unknown(monkeypatch):
    """没填行键按「项目」列认行；D1-2 没有的票据种类跳过并提示行号。"""
    async with d1_world(monkeypatch, "sample") as env:
        result = await _import_d1_1(env, _sheet(
            _row("", "坏账准备-银行承兑汇票", 期初AJE=-50),
            _row("", "原值-信用证", 期末AJE=10),
        ))
        rows = await _adj_rows(env)
    assert rows["bd-bank"]["prior-aje"] == -50
    assert any("第 3 行" in n and "原值-信用证" in n for n in result["notices"])


async def test_export_then_import_is_noop(monkeypatch):
    """导出的文件原样导入：不写、不提示。"""
    async with d1_world(monkeypatch, "sample", protected=True) as env:
        exported = await _export(env)
        before = await _item(env, "D1-adj-rows")
        result = await _import_d1_1(env, _sheet(*[list(r) for r in exported[1:-1]]))
        after = await _item(env, "D1-adj-rows")
    assert result["field_count"] == 0 and "notices" not in result
    assert after == before


async def test_import_bumps_version_for_page_cas(monkeypatch):
    """写入经底稿 CAS 写入方：版本号 +1（页面据此认出外部改动），project_id 落底稿所属项目。"""
    async with d1_world(monkeypatch, "sample") as env:
        before = await _item(env, "D1-adj-rows")
        await _import_d1_1(env, _sheet(_row("gross-commercial", 期初AJE=12)))
        after = await _item(env, "D1-adj-rows")
    assert after["version"] == before["version"] + 1
    assert str(after["project_id"]).replace("-", "") == str(env.pid).replace("-", "")


# ── 其余 sheet：通用导入入口写库 ─────────────────────────────────────────────────


async def _import_sheet(env, sheet: str, wb: Workbook) -> dict:
    from app.routers.wp_render_strategies._d1_import_export._impl import d1_import_data

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    upload = UploadFile(filename=f"{sheet}.xlsx", file=buf)
    async with env.factory() as db:
        return await d1_import_data(wp_id=str(env.wp_id), sheet=sheet, file=upload, db=db,
                                    current_user=SimpleNamespace(full_name="编制人乙", username="u"))


async def test_generic_sheet_import_writes_new_and_existing_rows(monkeypatch):
    """D1-2 走通用入口：条目不存在时新建（带 project_id）、已存在时覆盖且版本 +1。"""
    from app.routers.wp_render_strategies._d1_import_export._impl import _create_template_wb, _export_d1_2_row

    def workbook(amount: float) -> Workbook:
        wb = _create_template_wb("D1-2", include_guidance=False)
        wb.active.append(_export_d1_2_row({"rowId": "fixed-bank", "category": "银行承兑汇票",
                                           "priorUnadjusted": amount, "currentIncrease": 0, "currentDecrease": 0}))
        return wb

    async with d1_world(monkeypatch, "missing") as env:  # 无 D1 底稿 ⇒ 另建一张空底稿
        import uuid

        wp = uuid.uuid4()
        async with env.factory() as db:
            await db.execute(sa.text("INSERT INTO wp_index (id, project_id, wp_code) VALUES (:i, :p, 'D1')"),
                             {"i": str(wp), "p": str(env.pid)})
            await db.execute(sa.text("INSERT INTO working_paper (id, project_id, wp_index_id) VALUES (:w, :p, :i)"),
                             {"w": str(wp), "p": str(env.pid), "i": str(wp)})
            await db.commit()
        env.wp_id = wp
        first = await _import_sheet(env, "D1-2", workbook(100))
        created = await _item(env, "D1-cat-rows")
        await _import_sheet(env, "D1-2", workbook(250))
        updated = await _item(env, "D1-cat-rows")
    assert first["ok"] is True and first["imported_count"] == 1
    assert str(created["project_id"]).replace("-", "") == str(env.pid).replace("-", "")
    assert json.loads(created["remark"])[0]["priorUnadjusted"] == 100
    assert json.loads(updated["remark"])[0]["priorUnadjusted"] == 250
    assert updated["version"] == created["version"] + 1

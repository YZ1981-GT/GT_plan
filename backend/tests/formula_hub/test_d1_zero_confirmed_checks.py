"""D-2 收尾：「本期确认无业务（金额为 0）」接入公式中心 / 推送侧与 D1-1 Excel 导入导出
（spec consol-note-d1-refresh-integrity 待决策 D-2）。

* 公式中心勾稽 ``d1.tb_check_current`` / ``d1.tb_check_prior``：审定表全零且已确认 ⇒ 按 0 与试算表核对（未确认仍不产出）；
* ``adjudication_totals["loaded"]``：已确认算已取到数（披露主表取审定表 0、D1-10/11「未加载」不再出现），``hasData`` 不变；
* D1-1 Excel：导出带确认状态（「是 / 否」），导入「是」写确认；旧文件没有这一行、或填「否」都不动已有标记。
"""
from __future__ import annotations

import io
import json

import pytest
import sqlalchemy as sa
from openpyxl import Workbook, load_workbook

from app.services.formula_hub import d1_disclosure_extract as dx
from app.services.formula_hub import d1_extra_checks as ex
from app.services.formula_hub.d1_zero_confirmation import D1_ZERO_CONFIRMED_ITEM, d1_zero_confirmed
from tests._d1_baseline import baseline_d1_entries, d1_world, zero_confirmation_entry

TB_ZERO = [{"key": "D1-note-1121", "ending": 0.0, "opening": 0.0, "ending_resolved": True, "opening_resolved": True}]


def _responses(entries: dict[str, str]) -> dict[str, dict]:
    return {k: {"remark": v, "conclusion": None} for k, v in entries.items()}


def _tb_checks(entries: dict[str, str], tb_rows=TB_ZERO) -> dict[str, dict]:
    return {c["check_id"]: c for c in dx.subject_checks(entries, tb_rows)
            if c["check_id"] in (dx.CHECK_TB_CURRENT, dx.CHECK_TB_PRIOR)}


def test_tb_checks_only_after_zero_confirmed():
    zero = baseline_d1_entries("zero")
    assert _tb_checks(zero) == {}  # 全零未确认 ⇒ 与「还没填」分不出，不产出
    confirmed = _tb_checks({**zero, **zero_confirmation_entry()})
    assert set(confirmed) == {dx.CHECK_TB_CURRENT, dx.CHECK_TB_PRIOR}
    assert all(c["ok"] and c["diff"] == 0 for c in confirmed.values())
    assert "净值小计期末审定数 0.00 与试算平衡表数 0.00" in confirmed[dx.CHECK_TB_CURRENT]["message"]
    # 已确认但试算表有数 ⇒ 按 0 核对出差额（不再静默不比）
    tb = [{**TB_ZERO[0], "ending": 500.0}]
    assert _tb_checks({**zero, **zero_confirmation_entry()}, tb)[dx.CHECK_TB_CURRENT]["diff"] == -500.0
    # 取消勾选 ⇒ 回到不产出
    assert _tb_checks({**zero, **zero_confirmation_entry(False)}) == {}


def test_loaded_flag_and_consumers():
    zero = _responses(baseline_d1_entries("zero"))
    t0 = dx.adjudication_totals(zero)
    assert (t0["hasData"], t0["zeroConfirmed"], t0["loaded"]) == (False, False, False)
    confirmed = _responses({**baseline_d1_entries("zero"), **zero_confirmation_entry()})
    t1 = dx.adjudication_totals(confirmed)
    assert (t1["hasData"], t1["zeroConfirmed"], t1["loaded"]) == (False, True, True)
    # D1-10 / D1-11 账面余额：未确认 None（页面「审定表数据未加载」），已确认 0
    assert ex._book_balance(zero) is None and ex._book_balance(confirmed) == 0
    # 披露主表：有导入的主表时，未确认取导入；已确认取审定表（0）
    imported = json.dumps([{"rowId": "x", "category": "导入行", "endBalance": 7}], ensure_ascii=False)
    key = dx.disc_key("soe", "top-summary-rows")
    assert dx.summary_rows({**zero, key: {"remark": imported}}, "soe")[0]["category"] == "导入行"
    rows = dx.summary_rows({**confirmed, key: {"remark": imported}}, "soe")
    assert [r["slug"] for r in rows] == ["bank", "commercial"] and all(r["endBalance"] == 0 for r in rows)
    # 有金额照旧 loaded（与确认无关）
    sample = dx.adjudication_totals(_responses(baseline_d1_entries("sample")))
    assert (sample["hasData"], sample["loaded"]) == (True, True)


# ── D1-1 Excel 导入导出 ─────────────────────────────────────────────────────────────


async def _export_rows(env) -> list[tuple]:
    from app.routers.wp_render_strategies._d1_import_export._impl import _export_d1_1_data

    async with env.factory() as db:
        resp = await _export_d1_1_data(str(env.wp_id), db)
    body = b"".join([chunk async for chunk in resp.body_iterator])
    ws = load_workbook(io.BytesIO(body)).active
    return [tuple(r) for r in ws.iter_rows(values_only=True)]


def _sheet(zero_value: str | None) -> tuple:
    from app.routers.wp_render_strategies._d1_import_export._impl import _D1_1_ZERO_ROW, _SHEET_HEADERS

    wb = Workbook()
    ws = wb.active
    headers = _SHEET_HEADERS["D1-1"]
    ws.append(headers)
    if zero_value is not None:
        ws.append([*_D1_1_ZERO_ROW, *[None] * (len(headers) - 3), zero_value])
    return ws, headers


async def _import(env, zero_value: str | None) -> dict:
    from app.routers.wp_render_strategies._d1_import_export._impl import _import_d1_1_data

    ws, headers = _sheet(zero_value)
    async with env.factory() as db:
        return await _import_d1_1_data(str(env.wp_id), ws, headers, db, confirmed_by="编制人乙")


async def _confirmation(env) -> dict | None:
    async with env.factory() as db:
        row = (await db.execute(sa.text("SELECT remark, content_version FROM checklist_responses "
                                        "WHERE wp_id = :w AND item_id = :i"),
                                {"w": str(env.wp_id), "i": D1_ZERO_CONFIRMED_ITEM})).first()
    return None if row is None else {"remark": json.loads(row[0]), "version": row[1]}


async def test_export_writes_zero_confirmation_row(monkeypatch):
    async with d1_world(monkeypatch, "zero", zero_confirmed=True) as env:
        rows = await _export_rows(env)
    assert rows[-1][0] == "zero-confirmed" and rows[-1][-1] == "是"
    async with d1_world(monkeypatch, "zero") as env:
        assert (await _export_rows(env))[-1][-1] == "否"


async def test_import_reads_back_without_clearing(monkeypatch):
    async with d1_world(monkeypatch, "zero") as env:
        # 旧文件（没有这一行）⇒ 不写
        assert "zero_confirmed" not in await _import(env, None)
        assert await _confirmation(env) is None
        # 「否」⇒ 不写（取消勾选在页面做）
        await _import(env, "否")
        assert await _confirmation(env) is None
        # 「是」⇒ 写确认，确认人取导入人
        assert (await _import(env, "是"))["zero_confirmed"] is True
        first = await _confirmation(env)
        assert first["remark"]["confirmed"] is True and first["remark"]["confirmedBy"] == "编制人乙"
        responses = {D1_ZERO_CONFIRMED_ITEM: {"remark": json.dumps(first["remark"])}}
        assert d1_zero_confirmed(responses)
        # 已确认再导入「是」不改原确认人 / 时间；旧文件、「否」都不清除
        for value in ("是", None, "否"):
            await _import(env, value)
            assert await _confirmation(env) == first


async def test_import_upgrades_cancelled_mark(monkeypatch):
    """页面取消过（confirmed:false）再导入「是」⇒ 改为确认，版本号 +1（页面 CAS 认得出外部改动）。"""
    async with d1_world(monkeypatch, "zero") as env:
        await env.seed_entries(zero_confirmation_entry(False))
        before = await _confirmation(env)
        await _import(env, "是")
        after = await _confirmation(env)
    assert before["remark"]["confirmed"] is False
    assert after["remark"]["confirmed"] is True and after["version"] == before["version"] + 1


@pytest.mark.parametrize("value", ["是", "否"])
async def test_round_trip(monkeypatch, value):
    """导出 → 导入同一份文件：确认状态读回（「否」不改无标记的底稿）。"""
    async with d1_world(monkeypatch, "zero", zero_confirmed=value == "是") as src:
        exported = await _export_rows(src)
    from app.routers.wp_render_strategies._d1_import_export._impl import _import_d1_1_data

    async with d1_world(monkeypatch, "zero") as dst:
        wb = Workbook()
        ws = wb.active
        ws.append(list(exported[0]))
        ws.append(list(exported[-1]))
        async with dst.factory() as db:
            await _import_d1_1_data(str(dst.wp_id), ws, list(exported[0]), db, confirmed_by="x")
        got = await _confirmation(dst)
    assert (got is not None and got["remark"]["confirmed"]) == (value == "是")

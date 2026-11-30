"""多科目附注取数行的合计只加账面余额科目（备抵科目不当正数相加）。

安徽 2025 八、5：D2 取数科目 ``1122`` 应收账款 + ``1231-02`` 坏账准备，合计原为两者之和 649,927,062.83，
被兜底写进「小 计」（账面余额）；正确值是 1122 的 623,025,343.06。
"""
from __future__ import annotations

from decimal import Decimal

import pytest

from app.services.formula_push.bindings.note_direct import (
    CONTRA_ACCOUNT_PREFIXES,
    code_note_rows,
    is_contra_code,
)


def _tb(**codes):
    return {c.replace("_", "-"): {"期末余额": Decimal(e), "年初余额": Decimal(o), "本期发生额": Decimal(e) - Decimal(o)}
            for c, (e, o) in codes.items()}


def test_receivable_total_excludes_bad_debt_provision():
    tb = _tb(**{"1122": ("623025343.06", "527338132.41"), "1231_02": ("26901719.77", "12052106.46")})
    rows = code_note_rows("D2", "应收账款", ("1122", "1231-02"), tb, None)
    total = rows[-1]
    assert total["is_total"] is True
    assert round(total["ending"], 2) == 623025343.06
    assert round(total["opening"], 2) == 527338132.41
    per_code = {r["key"]: r["ending"] for r in rows[:-1]}
    assert round(per_code["D2-note-1231-02"], 2) == 26901719.77, "备抵科目自身那一行照常输出"


def test_non_contra_multi_code_total_still_sums_all():
    tb = _tb(**{"6001": ("100", "0"), "6051": ("20", "0")})
    rows = code_note_rows("D4", "营业收入", ("6001", "6051"), tb, None)
    assert rows[-1]["ending"] == 120.0


def test_contra_prefix_table():
    assert is_contra_code("1231-02") and is_contra_code("1602") and is_contra_code("170301")
    assert not is_contra_code("1122") and not is_contra_code("1601") and not is_contra_code("6001")
    assert len(set(CONTRA_ACCOUNT_PREFIXES)) == len(CONTRA_ACCOUNT_PREFIXES)


# ── 生产路径：兜底写账面余额合计时，备抵科目写进「减：…准备」行 ─────────────────────────────

def _aging_table() -> dict:
    rows = [{"label": "1年以内（含1年）", "values": [None, None]},
            {"label": "小 计", "values": [None, None], "is_total": True, "row_type": "subtotal"},
            {"label": "减：坏账准备", "values": [None, None]},
            {"label": "合 计", "values": [None, None], "is_total": True, "row_type": "total"}]
    table = {"name": "货币资金", "headers": ["账 龄", "期末数", "期初数"], "rows": rows}
    return {"headers": list(table["headers"]), "rows": [dict(r) for r in rows],
            "_tables": [{**table, "rows": [dict(r) for r in rows]}]}


def _rows(gross, contra, *, contra_flag=True):
    base = {"is_memo": False, "ending_resolved": True, "opening_resolved": True}
    out = [
        {**base, "key": "x-1122", "label": "应收账款_1122", "note_label": "应收账款_1122", "is_total": False,
         "ending": gross[0], "opening": gross[1]},
        {**base, "key": "x-1231-02", "label": "应收账款_1231-02", "note_label": "应收账款_1231-02",
         "is_total": False, "ending": contra[0], "opening": contra[1]},
        {**base, "key": "x-total", "label": "应收账款", "note_label": "应收账款", "is_total": True,
         "ending": gross[0], "opening": gross[1]},
    ]
    if contra_flag:
        out[1]["contra"] = True
    return out


async def _push_with_rows(monkeypatch, note_rows):
    import sqlalchemy as sa

    from app.models.report_models import DisclosureNote
    from app.services.formula_push.bindings.e1 import E1Binding
    from tests._formula_push_env import make_env

    monkeypatch.setattr(E1Binding, "note_rows", lambda self, entries, template_type, rule: note_rows)
    async with make_env(monkeypatch) as env:
        await env.add_note("五、1", _aging_table())
        await env.push(skip_note_followup=True)
        async with env.factory() as db:
            td = (await db.execute(sa.select(DisclosureNote.table_data).where(
                DisclosureNote.project_id == env.pid, DisclosureNote.note_section == "五、1",
            ).execution_options(populate_existing=True))).scalar_one()
    return {r["label"]: r["values"] for r in td["_tables"][0]["rows"]}


@pytest.mark.asyncio
async def test_engine_writes_contra_into_provision_row(monkeypatch):
    rows = await _push_with_rows(monkeypatch, _rows((623025343.06, 527338132.41), (26901719.77, 12052106.46)))
    assert rows["小 计"] == [623025343.06, 527338132.41]
    assert rows["减：坏账准备"] == [26901719.77, 12052106.46]
    # 最终合计（账面价值）= 小计 − 坏账准备，由引擎一并写入：原先留给附注公式算，但推送后附注公式不一定跑
    # （2026-11-30 浏览器实测 八、5 合计停在 623,025,343.06，报表应收账款 596,123,623.29）
    assert rows["合 计"] == [596123623.29, 515286025.95]


@pytest.mark.asyncio
async def test_engine_leaves_provision_row_alone_without_contra_rows(monkeypatch):
    rows = await _push_with_rows(monkeypatch, _rows((100.0, 90.0), (10.0, 9.0), contra_flag=False))
    assert rows["小 计"] == [100, 90]
    assert rows["减：坏账准备"] == [None, None]
    assert rows["合 计"] == [100, 90]  # 准备行空 = 0 ⇒ 账面价值 = 小计


def test_find_provision_row_requires_exactly_one_non_total_row():
    from app.services.formula_push.note_total_push import find_provision_row

    assert find_provision_row(_aging_table()["rows"]) == 2
    two = _aging_table()["rows"] + [{"label": "减：减值准备", "values": []}]
    assert find_provision_row(two) is None
    assert find_provision_row([{"label": "减：坏账准备", "is_total": True}]) is None

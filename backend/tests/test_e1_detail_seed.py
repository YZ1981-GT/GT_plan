"""E1 明细后端自动归集（spec: e1-detail-backend-seed）。

- 对拍：``fixtures/e1_detail_seed_parity.json`` 由前端 vitest 用真构造函数生成，本文件断言 Python 逐值相等
  （含字段顺序：页面把落库行当已存在行，字段集与顺序都要一致）。
- 落库：键缺失才写、已有键不动、无 E1 底稿 / 无数据不写、二次运行不写。
"""
from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

import pytest

from app.services import e1_detail_seed as seed

FIXTURE = Path(__file__).parent / "fixtures" / "e1_detail_seed_parity.json"
CASES = json.loads(FIXTURE.read_text("utf-8"))["cases"]


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
@pytest.mark.parametrize("variant", ["rmb", "multi"])
def test_parity_with_frontend(case, variant):
    got = seed.build_all_rows(case["fourTablePrefill"], case["accountPrefill"], variant)
    expected = case["expected"][variant]
    assert got == expected
    for key, rows in expected.items():  # 字段顺序（JSON 序列化一致）
        assert json.dumps(got[key], ensure_ascii=False) == json.dumps(rows, ensure_ascii=False), key


def test_fixture_is_not_trivial():
    first = CASES[0]["expected"]["multi"]
    assert all(first[k] for k in seed.ROW_KEYS)


# ── 落库（假会话：按 SQL 文本分派）──────────────────────────────────────────────


class _Res:
    def __init__(self, rows=None, rowcount=0):
        self._rows, self.rowcount = rows or [], rowcount

    def first(self):
        return self._rows[0] if self._rows else None

    def all(self):
        return self._rows


class _FakeDb:
    def __init__(self, wp_id, stored):
        self.wp_id, self.stored, self.inserts, self.flushed = wp_id, dict(stored), [], 0

    async def execute(self, stmt, params=None):
        sql = str(stmt)
        if "FROM working_paper" in sql:
            return _Res([(self.wp_id,)] if self.wp_id else [])
        if sql.startswith("SELECT item_id"):
            return _Res([(k, v) for k, v in self.stored.items() if k in params["keys"]])
        if sql.startswith("INSERT INTO checklist_responses"):
            if params["key"] in self.stored:
                return _Res(rowcount=0)
            self.stored[params["key"]] = params["remark"]
            self.inserts.append(params["key"])
            return _Res(rowcount=1)
        raise AssertionError(sql)

    async def flush(self):
        self.flushed += 1


@pytest.fixture
def extraction(monkeypatch):
    case = CASES[0]
    payload = {"four_table_prefill": case["fourTablePrefill"], "account_prefill": case["accountPrefill"]}
    calls = []

    async def fake(ctx, year, *, strict=False):
        calls.append((ctx.project_id, year, strict))
        return payload

    from app.routers.wp_render_strategies import _e1_monetary_fund

    monkeypatch.setattr(_e1_monetary_fund, "_build_four_table_extraction", fake)
    return calls


@pytest.mark.asyncio
async def test_seed_writes_missing_keys_only(extraction):
    user_rows = json.dumps([{"id": "fixed-rmb", "opening": 9}])
    db = _FakeDb(str(uuid4()), {seed.CASH_ITEM: user_rows, seed.BANK_VARIANT_ITEM: "rmb"})
    out = await seed.seed_e1_details(db, uuid4(), 2025)
    assert out["status"] == "seeded"
    assert set(out["written"]) == {seed.BANK_ITEM, seed.ACCOUNT_LIST_ITEM, seed.DIGITAL_ITEM}
    assert db.stored[seed.CASH_ITEM] == user_rows  # 已有键不覆盖
    assert extraction[0][2] is True  # strict 取数
    expected = CASES[0]["expected"]["rmb"][seed.BANK_ITEM]  # 用已存 variant
    assert json.loads(db.stored[seed.BANK_ITEM]) == expected
    again = await seed.seed_e1_details(db, uuid4(), 2025)
    assert again["status"] == "kept" and again["written"] == []


@pytest.mark.asyncio
async def test_seed_defaults_to_multi(extraction):
    db = _FakeDb(str(uuid4()), {})
    out = await seed.seed_e1_details(db, uuid4(), 2025)
    assert out["variant"] == "multi"
    assert json.loads(db.stored[seed.BANK_ITEM]) == CASES[0]["expected"]["multi"][seed.BANK_ITEM]


@pytest.mark.asyncio
async def test_empty_key_counts_as_existing(extraction):
    db = _FakeDb(str(uuid4()), {k: "[]" for k in seed.ROW_KEYS})
    out = await seed.seed_e1_details(db, uuid4(), 2025)
    assert out["status"] == "kept" and db.inserts == [] and extraction == []


@pytest.mark.asyncio
async def test_no_workpaper(extraction):
    out = await seed.seed_e1_details(_FakeDb(None, {}), uuid4(), 2025)
    assert out["status"] == "no_workpaper" and extraction == []


@pytest.mark.asyncio
async def test_no_source_data(monkeypatch):
    async def fake(ctx, year, *, strict=False):
        return {"four_table_prefill": {}, "account_prefill": None}

    from app.routers.wp_render_strategies import _e1_monetary_fund

    monkeypatch.setattr(_e1_monetary_fund, "_build_four_table_extraction", fake)
    db = _FakeDb(str(uuid4()), {})
    out = await seed.seed_e1_details(db, uuid4(), 2025)
    assert out["status"] == "nothing_to_seed" and db.inserts == []
    assert set(out["empty"]) == set(seed.ROW_KEYS)


@pytest.mark.asyncio
async def test_auto_seed_dispatch_fail_open(monkeypatch):
    from app.services import workpaper_detail_auto_seed as auto

    async def boom(db, pid, year):
        raise RuntimeError("取数失败")

    class _Db:
        rolled = 0

        async def rollback(self):
            self.rolled += 1

    monkeypatch.setattr(seed, "seed_e1_details", boom)
    db = _Db()
    out = await auto.seed_empty_details(db, uuid4(), {"E1"}, year=2025)
    assert out[0]["status"] == "failed" and db.rolled == 1
    assert await auto.seed_empty_details(db, uuid4(), {"E1"}) == []  # 不给年度不做 E1

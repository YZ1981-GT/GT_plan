"""D1 公式中心值来源读取失败的故障注入（spec d1-formula-center-value-and-binding-closure 任务 7.3，R12.3）。

故障注在 ``_read_wp_values`` 的下一层：会话 ``execute`` 执行 ``formula_value_provenance`` 查询时抛数据库错误
（``OperationalError`` / ``DBAPIError`` / ``ProgrammingError``），其余语句照常。经 GET /formulas 的服务层入口
``wp_formula._build_surfaced_formulas``（D1 分支 → ``surfaced_for_wp`` → ``build_for_wp`` → ``load_snapshot``）走一遍：

- 清单照常返回，与「值来源一条记录都没有」时逐条相同（条目数、id、内容），不回退 ``degraded``；
- 条目都不带 ``value_key`` / ``current_value`` / ``current_values`` / ``value_summary``；
- 记 warning「值来源读取失败」，不抛异常；
- 现行路径调用的是生产函数 ``_read_wp_values``（spy 以 ``functools.wraps`` 包住原函数，断言被调用且
  ``spy.__wrapped__`` 就是 ``d1_formula_instance`` 模块里定义的那个函数对象），且故障确实打到了值来源查询。

运行记录读取（``check_status``）不在这里断言，由任务 8.2 的用例覆盖。
"""
from __future__ import annotations

import functools
import logging
import types
import uuid
from contextlib import asynccontextmanager

import pytest
from sqlalchemy.exc import DBAPIError, OperationalError, ProgrammingError

import app.routers.wp_formula as wp_formula_router
from app.core.config import settings
from app.services.formula_hub import d1_formula_instance as fi

WP_ID = uuid.UUID("11111111-2222-3333-4444-555555555555")
PROJECT_ID = uuid.UUID("99999999-8888-7777-6666-555555555555")
WP = str(WP_ID)
ALL_SHEETS = frozenset({"directory", "D1", "D1A", *(f"D1-{i}" for i in range(1, 17)), "附注上市", "附注国企"})
VALUE_FIELDS = {"value_key", "current_value", "current_values", "value_summary"}


def _k(item: str, row: str, field: str) -> str:
    return f"wp:{WP}:{item}:{row}:{field}"


#: 能挂上 single / parts / rows 三种形状的值来源记录（正对照：读得到时条目确实带值）
PROVENANCE_ROWS = [
    (_k("D1-pledge-rows", "_aggregate", "pledgeRatio"), 0.6),
    (_k("D1-pledge-rows", "_aggregate", "noteAmountTotal"), 2000000.0),
    (_k("D1-memo-rows", "m1", "beginningBalance"), 10.0),
    (_k("D1-memo-rows", "m2", "beginningBalance"), 0),
]


class _Result:
    """通用只读结果：够值来源 / 检查表 / 项目年度以及其他只读查询（返回空）用。"""

    def __init__(self, rows=(), scalar=None):
        self._rows, self._scalar = list(rows), scalar

    def all(self):
        return list(self._rows)

    def first(self):
        return self._rows[0] if self._rows else None

    def scalar_one_or_none(self):
        return self._scalar

    def scalar(self):
        return self._scalar

    def scalars(self):
        return _Result([r[0] if isinstance(r, tuple) else r for r in self._rows])

    def mappings(self):
        return _Result(self._rows)


class _Session:
    """会话替身：值来源查询可按需抛数据库错误（故障注入点 = ``execute``），其余语句照常。"""

    def __init__(self, *, rows=(), error: Exception | None = None):
        self.rows, self.error = list(rows), error
        self.provenance_calls = 0
        self.statements: list[str] = []

    @asynccontextmanager
    async def begin_nested(self):
        yield

    async def execute(self, stmt, params=None):
        text = str(stmt)
        self.statements.append(text)
        if "formula_value_provenance" in text:
            self.provenance_calls += 1
            if self.error is not None:
                raise self.error
            return _Result(self.rows)
        if "checklist_responses" in text:
            return _Result()
        if "projects.wizard_state" in text:  # 账龄配置读整行项目：未配置 ⇒ D1 默认段
            return _Result(scalar=types.SimpleNamespace(wizard_state=None))
        if "FROM projects" in text:
            return _Result(scalar=2025)
        return _Result()


def _db_error(kind: type[DBAPIError]) -> DBAPIError:
    return kind("SELECT … FROM formula_value_provenance", {}, ConnectionResetError("连接被对端重置"))


@pytest.fixture
def entry(monkeypatch):
    """GET /formulas 服务层入口（开关开）；页签清册不在本用例范围，换成全部可见表。"""
    monkeypatch.setattr(settings, "D1_INSTANCE_CATALOG_ENABLED", True)

    async def fake_code(_db, _wp):
        return "D1"

    async def all_sheets(_db, _wp):
        return ALL_SHEETS

    monkeypatch.setattr(wp_formula_router, "_resolve_wp_code", fake_code)
    monkeypatch.setattr(fi, "manifest_sheet_codes", all_sheets)
    wp = types.SimpleNamespace(id=WP_ID, project_id=PROJECT_ID)

    async def run(db):
        return await wp_formula_router._build_surfaced_formulas(db, wp)

    return run


@pytest.fixture
def spy(monkeypatch):
    """包住生产函数 ``_read_wp_values``（调用原函数），记录调用。"""
    original = fi._read_wp_values
    calls: list[tuple] = []

    @functools.wraps(original)
    async def wrapper(*args, **kwargs):
        calls.append(args)
        return await original(*args, **kwargs)

    monkeypatch.setattr(fi, "_read_wp_values", wrapper)
    wrapper.calls = calls  # type: ignore[attr-defined]
    wrapper.original = original  # type: ignore[attr-defined]
    return wrapper


def _assert_production(spy_fn) -> None:
    original = spy_fn.original
    assert spy_fn.__wrapped__ is original
    assert original.__module__ == fi.__name__ and original.__code__.co_filename == fi.__file__, (
        "spy 包住的须是 d1_formula_instance 模块里定义的生产函数，不是测试里的拷贝")
    assert original.__qualname__ == "_read_wp_values"


@pytest.mark.parametrize("kind", [OperationalError, DBAPIError, ProgrammingError])
async def test_provenance_execute_error_keeps_catalog_without_values(entry, spy, caplog, kind):
    baseline = await entry(_Session())  # 值来源一条都没有
    failing = _Session(rows=PROVENANCE_ROWS, error=_db_error(kind))
    with caplog.at_level(logging.WARNING, logger=fi.__name__):
        rows = await entry(failing)

    assert failing.provenance_calls == 1, "故障须打到值来源查询（_read_wp_values 的 execute）"
    assert rows and rows == baseline, "读取失败时清单须与无值时逐条相同"
    assert len(rows) == len(baseline)
    assert not any(r.get("degraded") for r in rows), "值来源读取失败不得把整份清单回退为 degraded"
    assert all(r["id"].startswith("D1:") for r in rows)
    with_values = [r["id"] for r in rows if VALUE_FIELDS & r.keys()]
    assert with_values == [], with_values
    assert "值来源读取失败" in caplog.text

    assert len(spy.calls) == 2, "现行路径须经 _read_wp_values"
    assert spy.calls[-1][0] is failing and spy.calls[-1][3] == WP_ID
    _assert_production(spy)


async def test_positive_control_values_attach_when_read_succeeds(entry, spy):
    """正对照：同一夹具读得到时条目确实带值 ⇒ 故障用例里「无值」来自读取失败，而不是夹具本身挂不上。"""
    baseline = await entry(_Session())
    db = _Session(rows=PROVENANCE_ROWS)
    rows = await entry(db)
    assert db.provenance_calls == 1 and len(spy.calls) == 2
    assert [r["id"] for r in rows] == [r["id"] for r in baseline]
    by_id = {r["id"]: r for r in rows}
    assert by_id["D1:D1-12:d1-12.pledge-ratio"]["current_value"] == 0.6
    assert "current_values" in by_id["D1:D1-12:d1-12.totals"]
    assert by_id["D1:D1-7:d1-7.opening-balance"]["value_summary"]["count"] == 2
    _assert_production(spy)


async def test_load_snapshot_survives_provenance_error(spy, caplog):
    """服务层下一层：``load_snapshot`` 本身不抛，快照值为空、其余实例事实照常。"""
    async def all_sheets(_db, _wp):
        return ALL_SHEETS

    db = _Session(rows=PROVENANCE_ROWS, error=_db_error(OperationalError))
    with caplog.at_level(logging.WARNING, logger=fi.__name__):
        snap = await fi.load_snapshot(db, WP_ID, PROJECT_ID, fi.load_meta(), sheet_loader=all_sheets)
    assert snap.values == {} and snap.sheets == ALL_SHEETS and snap.wp_id == WP
    assert db.provenance_calls == 1 and len(spy.calls) == 1
    assert "值来源读取失败" in caplog.text
    _assert_production(spy)

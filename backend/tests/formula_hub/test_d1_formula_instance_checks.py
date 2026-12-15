"""D1 公式中心：逻辑审核条目附最近一次刷新的勾稽结果（spec d1-formula-center-value-and-binding-closure 任务 8.2，
R6.3~R6.5、R12.2、R12.3 / design C6）。

- ``_latest_d1_checks``：SQLite 真 ORM 建 ``formula_push_run``，按完成时间取最近一条已完成且 ``detail.wp`` 含 D1 的运行；
  旧记录无 ``checks`` 键 ⇒ ``({}, 完成时间)``；无运行 ⇒ ``({}, None)``；读取失败 / 结构异常 ⇒ None + warning；
- ``attach_check``：勾稽绑定登记的条目带 ``{ok, diff, at}``，缺标识 ⇒ ``ok=None``；
- GET /formulas 服务层入口：不调刷新 / 推送 / 勾稽重算入口；开关关不读运行记录、不带 ``check_status``；
- ``CHECK_BINDINGS`` 定稿守卫：元数据 id 存在且为 logic_check，勾稽标识与产出方常量一致。
"""
from __future__ import annotations

import json
import logging
import types
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import pytest
import sqlalchemy as sa
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.routers.wp_formula as wp_formula_router
from app.core.config import settings
from app.models.formula_push_models import FormulaPushRun
from app.services.formula_hub import d1_disclosure_extract as dx
from app.services.formula_hub import d1_formula_instance as fi
from app.services.formula_hub import d1_value_bindings as vb
from app.services.formula_hub.d1_formula_values import attach_check

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON

WP_ID = uuid.UUID("11111111-2222-3333-4444-555555555555")
PROJECT_ID = uuid.UUID("99999999-8888-7777-6666-555555555555")
ALL_SHEETS = frozenset({"directory", "D1", "D1A", *(f"D1-{i}" for i in range(1, 17)), "附注上市", "附注国企"})
T0 = datetime(2026, 12, 13, 8, 0, tzinfo=timezone.utc)
BAD_DEBT_ID, WRITEOFF_ID = "D1:D1-1:d1-1.bad-debt-vs-d1-4", "D1:D1-16:d1-16.writeoff-diff"


def _wp(code: str = "D1") -> dict:
    return {"wp_id": str(uuid.uuid4()), "wp_code": code, "paper_code": code, "status": "pushed"}


def _chk(check_id: str, ok: bool, diff: float, code: str = "D1") -> dict:
    return {"wp_code": code, "check_id": check_id, "ok": ok, "diff": diff, "message": f"{check_id} 说明"}


# ── SQLite 真 ORM：formula_push_run ────────────────────────────────────────────────


@pytest.fixture
async def factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: FormulaPushRun.__table__.create(c))
    yield async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


async def _add_run(factory, *, detail: dict, status: str = "succeeded", finished: datetime | None = T0,
                   year: int = 2025, project_id: uuid.UUID = PROJECT_ID) -> None:
    async with factory() as db:
        db.add(FormulaPushRun(project_id=project_id, year=year, trigger_source="manual", status=status,
                              detail=detail, started_at=(finished or T0) - timedelta(seconds=5),
                              finished_at=finished))
        await db.commit()


async def _latest(factory, year: int | None = 2025):
    async with factory() as db:
        return await fi._latest_d1_checks(db, PROJECT_ID, year)


async def test_latest_picks_most_recent_finished_run_containing_d1(factory):
    target = {"wp": [_wp("D1")], "checks": [
        _chk(dx.CHECK_WRITEOFF, False, 30000.0), _chk(dx.CHECK_PROVISION_GAP, True, 0.0),
        _chk(dx.CHECK_WRITEOFF, True, 0.0, code="D2")]}  # 别的底稿同名标识不混入
    await _add_run(factory, detail=target, finished=T0)
    await _add_run(factory, detail={"wp": [_wp("E1")], "checks": []}, finished=T0 + timedelta(minutes=1))
    await _add_run(factory, detail={"wp": [_wp("D1")], "checks": []}, status="failed",
                   finished=T0 + timedelta(minutes=2))
    await _add_run(factory, detail={"wp": [_wp("D1")]}, status="running", finished=None)
    await _add_run(factory, detail={"wp": [_wp("D1")]}, year=2024, finished=T0 + timedelta(minutes=3))
    await _add_run(factory, detail={"wp": [_wp("D1")]}, project_id=uuid.uuid4(), finished=T0 + timedelta(minutes=4))

    checks, at = await _latest(factory)
    assert set(checks) == {dx.CHECK_WRITEOFF, dx.CHECK_PROVISION_GAP}
    assert (checks[dx.CHECK_WRITEOFF]["ok"], checks[dx.CHECK_WRITEOFF]["diff"]) == (False, 30000.0)
    assert datetime.fromisoformat(at).replace(tzinfo=timezone.utc) == T0


async def test_partial_run_counts_as_finished(factory):
    await _add_run(factory, detail={"wp": [_wp("D1")], "checks": [_chk(dx.CHECK_WRITEOFF, True, 0.0)]},
                   status="partial")
    checks, at = await _latest(factory)
    assert checks[dx.CHECK_WRITEOFF]["ok"] is True and at


async def test_old_run_without_checks_key_means_not_refreshed(factory):
    await _add_run(factory, detail={"wp": [_wp("D1")], "warnings": []})  # 本 spec 之前的旧记录
    checks, at = await _latest(factory)
    assert checks == {} and at is not None
    entry = attach_check({}, "d1-16.writeoff-diff", checks, at)
    assert entry["check_status"] == {"ok": None, "diff": None, "at": at}


async def test_no_run_means_not_refreshed(factory):
    await _add_run(factory, detail={"wp": [_wp("E1")]})
    assert await _latest(factory) == ({}, None)
    assert await _latest(factory, year=None) == ({}, None)
    assert attach_check({}, "d1-1.bad-debt-vs-d1-4", {}, None)["check_status"] == {"ok": None, "diff": None, "at": None}


@pytest.mark.parametrize("detail", [
    {"wp": "D1"},                                                     # wp 不是列表
    {"wp": [_wp("D1")], "checks": [{"check_id": "x", "ok": "否"}]},   # ok 不是布尔
    {"wp": [_wp("D1")], "checks": [{"check_id": "x", "ok": True, "diff": "3"}]},  # diff 不是数
    {"wp": [_wp("D1")], "checks": {"x": 1}},                          # checks 不是列表
])
async def test_malformed_detail_returns_none_with_warning(factory, caplog, detail):
    await _add_run(factory, detail=detail)
    with caplog.at_level(logging.WARNING, logger=fi.__name__):
        assert await _latest(factory) is None
    assert "运行记录读取失败" in caplog.text


class _BrokenDb:
    @asynccontextmanager
    async def begin_nested(self):
        yield

    async def execute(self, stmt, params=None):
        raise sa.exc.OperationalError(str(stmt), {}, ConnectionResetError("连接中断"))


async def test_read_failure_returns_none_with_warning(caplog):
    with caplog.at_level(logging.WARNING, logger=fi.__name__):
        assert await fi._latest_d1_checks(_BrokenDb(), PROJECT_ID, 2025) is None
    assert "运行记录读取失败" in caplog.text


# ── attach_check ──────────────────────────────────────────────────────────────────


def test_attach_check_mapping():
    checks = {dx.CHECK_WRITEOFF: _chk(dx.CHECK_WRITEOFF, False, 30000.0)}
    at = T0.isoformat()
    assert attach_check({}, "d1-16.writeoff-diff", checks, at)["check_status"] == {
        "ok": False, "diff": 30000.0, "at": at}
    assert attach_check({}, "d1-1.bad-debt-vs-d1-4", checks, at)["check_status"] == {"ok": None, "diff": None, "at": at}
    assert attach_check({}, "d1-7.derecognition-suggestion", checks, at) == {}  # 没有勾稽绑定（文字判定）：不输出
    assert attach_check({}, "d1-16.writeoff-diff", None, at) == {}     # 读取失败：不输出


def test_check_bindings_finalized():
    meta = {e["id"]: e for e in fi.load_meta()}
    # 核心映射必须存在（允许并发会话扩展更多）
    expected_subset = {"d1-1.bad-debt-vs-d1-4": dx.CHECK_PROVISION_GAP,
                       "d1-16.writeoff-diff": dx.CHECK_WRITEOFF,
                       "d1-1.gross-vs-d1-2": dx.CHECK_GROSS_VS_D1_2,
                       "d1-1.tb-check-current": dx.CHECK_TB_CURRENT,
                       "d1-1.tb-check-prior": dx.CHECK_TB_PRIOR,
                       "d1-4.note-type-check": dx.CHECK_NOTE_TYPE,
                       "d1-4.ecl-difference": dx.CHECK_ECL,
                       "d1-15.ecl-vs-d1-4": dx.CHECK_ECL,
                       "d1-13.exceeds-tolerance": dx.CHECK_SAMPLING,
                       "d1-16.reversal-diff": dx.CHECK_REVERSAL,
                       "d1-16.writeoff-exceeds-provision": dx.CHECK_WRITEOFF_PROVISION,
                       # 2026-12-16 新增
                       "d1-7.memo-vs-ledger": "d1.memo_vs_ledger",
                       "d1-7.unexpired-vs-derecognized": "d1.unexpired_vs_derecognition",
                       "d1-15.exceeds-materiality": "d1.exceeds_materiality",
                       }
    for meta_id, check_id in expected_subset.items():
        assert vb.CHECK_BINDINGS.get(meta_id) == check_id, f"{meta_id} 映射缺失或不匹配"
    for meta_id in vb.CHECK_BINDINGS:
        assert meta_id in meta and meta[meta_id]["category"] == "logic_check", meta_id
        assert not meta[meta_id].get("expand"), "勾稽状态挂在单条目上，不随种类展开"
    assert dx.CHECK_PRIOR_ADJUSTMENT not in vb.CHECK_BINDINGS.values()  # 没有对应元数据条目


# ── GET /formulas 服务层入口 ───────────────────────────────────────────────────────


class _Result:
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
    """会话替身：记录语句；``formula_push_run`` 查询返回给定运行（``(detail, finished_at)``）或抛错。"""

    def __init__(self, runs=(), *, run_error: Exception | None = None):
        self.runs, self.run_error = list(runs), run_error
        self.statements: list[str] = []

    @asynccontextmanager
    async def begin_nested(self):
        yield

    async def execute(self, stmt, params=None):
        text = str(stmt)
        self.statements.append(text)
        if "formula_push_run" in text:
            if self.run_error is not None:
                raise self.run_error
            return _Result(self.runs)
        if "projects.wizard_state" in text:  # 账龄配置读整行项目：未配置 ⇒ D1 默认段
            return _Result(scalar=types.SimpleNamespace(wizard_state=None))
        if "FROM projects" in text:
            return _Result(scalar=2025)
        return _Result()

    def run_statements(self) -> list[str]:
        return [s for s in self.statements if "formula_push_run" in s]


def _boom(name):
    async def boom(*_a, **_k):
        raise AssertionError(f"GET /formulas 不得调用 {name}")

    def boom_sync(*_a, **_k):
        raise AssertionError(f"GET /formulas 不得调用 {name}")

    return boom, boom_sync


@pytest.fixture
def entry(monkeypatch):
    """GET /formulas 的服务层入口；刷新 / 推送 / 勾稽重算入口一律替换成「被调用即失败」。"""
    from app.services.formula_hub import refresh
    from app.services.formula_push import engine

    for mod, name in ((refresh, "run_refresh"), (engine, "run"), (engine, "run_and_commit")):
        monkeypatch.setattr(mod, name, _boom(f"{mod.__name__}.{name}")[0])
    monkeypatch.setattr(dx, "disclosure_checks", _boom("disclosure_checks")[1])

    async def fake_code(_db, _wp):
        return "D1"

    async def all_sheets(_db, _wp):
        return ALL_SHEETS

    monkeypatch.setattr(wp_formula_router, "_resolve_wp_code", fake_code)
    monkeypatch.setattr(fi, "manifest_sheet_codes", all_sheets)
    wp = types.SimpleNamespace(id=WP_ID, project_id=PROJECT_ID)

    async def run(db, *, enabled: bool = True):
        monkeypatch.setattr(settings, "D1_INSTANCE_CATALOG_ENABLED", enabled)
        return {r["id"]: r for r in await wp_formula_router._build_surfaced_formulas(db, wp)}

    return run


async def test_get_attaches_latest_checks_without_refreshing(entry):
    detail = {"wp": [_wp("D1")], "checks": [_chk(dx.CHECK_WRITEOFF, False, 30000.0),
                                            _chk(dx.CHECK_PROVISION_GAP, True, 0.0)]}
    db = _Session([(json.loads(json.dumps(detail)), T0)])
    rows = await entry(db)

    assert rows[WRITEOFF_ID]["check_status"] == {"ok": False, "diff": 30000.0, "at": T0.isoformat()}
    assert rows[BAD_DEBT_ID]["check_status"] == {"ok": True, "diff": 0.0, "at": T0.isoformat()}
    with_status = sorted(i for i, r in rows.items() if "check_status" in r)
    assert with_status == sorted(i for i in rows if i.split(":")[2] in vb.CHECK_BINDINGS)
    assert {BAD_DEBT_ID, WRITEOFF_ID} <= set(with_status)
    # 9.1 新绑定的勾稽在这条运行记录里没有 ⇒ 未刷新
    assert all(rows[i]["check_status"]["ok"] is None for i in with_status if i not in {BAD_DEBT_ID, WRITEOFF_ID})
    assert len(db.run_statements()) == 1 and db.run_statements()[0].lstrip().upper().startswith("SELECT")


async def test_get_without_run_marks_not_refreshed(entry):
    rows = await entry(_Session())
    assert rows[WRITEOFF_ID]["check_status"] == {"ok": None, "diff": None, "at": None}
    assert rows[BAD_DEBT_ID]["check_status"] == {"ok": None, "diff": None, "at": None}


async def test_get_run_read_failure_drops_check_status(entry, caplog):
    baseline = await entry(_Session())
    failing = _Session(run_error=sa.exc.OperationalError("SELECT … FROM formula_push_run", {}, RuntimeError("断")))
    with caplog.at_level(logging.WARNING, logger=fi.__name__):
        rows = await entry(failing)
    assert len(failing.run_statements()) == 1, "故障须打到运行记录查询"
    assert not any("check_status" in r for r in rows.values())
    assert not any(r.get("degraded") for r in rows.values()), "运行记录读不到不得把清单回退为 degraded"
    assert [i for i in rows] == [i for i in baseline]
    assert "运行记录读取失败" in caplog.text


async def test_switch_off_reads_no_run_and_adds_no_check_status(entry):
    db = _Session([({"wp": [_wp("D1")], "checks": [_chk(dx.CHECK_WRITEOFF, False, -1.0)]}, T0)])
    rows = await entry(db, enabled=False)
    assert rows and db.run_statements() == []
    assert not any("check_status" in r for r in rows.values())

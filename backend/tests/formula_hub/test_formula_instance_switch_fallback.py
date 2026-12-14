"""公式中心通用实例服务：开关、三级回退与只读（spec formula-center-generalization-and-coverage 任务 4.4，
R4.4 / R5.1 / R5.2 / R5.4 / R2.5，design C3 / C6）。

- ``instance_on``：``FORMULA_INSTANCE_SUBJECTS`` 含 / 不含 D1 × ``D1_INSTANCE_CATALOG_ENABLED`` 开 / 关，任一关即关；
  经 ``wp_formula._build_surfaced_formulas`` 接线：关 = 元数据原样（``static_entries``，不带 ``degraded``）且一条 SQL
  都不发，开 = 底稿实例清单；
- 三级回退：开关关 = 元数据原样；开但实例读不到 / 组装失败 = 元数据原样每条 ``degraded``；元数据读不出 = ``[]`` +
  warning；均不抛；
- 故障注在**真 SQLite 会话的 ``execute`` 层**（命中目标查询时先在当前事务插一行 fault 标记、再执行一条必错 SQL，
  真数据库错误），被测生产函数不替换，只用 ``functools.wraps`` 包住断言现行路径就是生产函数；故障后同一会话仍可
  查询，且 fault 标记被保存点回滚、调用方此前写入的标记保留（R2.5）；
- GET 只读（R4.4）：统一刷新 / 推送 / 关联 / 值来源写入入口一律换成「被调即失败」的替身，会话的 commit / flush / add
  被调即失败，生产路径发出的每条语句都是 SELECT。
"""
from __future__ import annotations

import dataclasses
import functools
import json
import logging
import types
import uuid
from datetime import datetime, timezone

import pytest
import sqlalchemy as sa
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.routers.wp_formula as wp_formula_router
from app.core.config import settings
from app.models.formula_push_models import FormulaPushRun
from app.models.formula_value_models import FormulaValueProvenance
from app.services import aging_config_service as acs
from app.services.formula_hub import d1_disclosure_extract as dx
from app.services.formula_hub import d1_formula_instance as fi
from app.services.formula_hub import formula_instance as gi
from app.services.formula_hub.formula_subjects import SUBJECTS
from app.services.formula_hub.value_provenance import wp_value_key

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON

WP_ID = uuid.UUID("11111111-2222-3333-4444-555555555555")
PROJECT_ID = uuid.UUID("99999999-8888-7777-6666-555555555555")
WP = types.SimpleNamespace(id=WP_ID, project_id=PROJECT_ID)
ALL_SHEETS = frozenset({"directory", "D1", "D1A", *(f"D1-{i}" for i in range(1, 17)), "附注上市", "附注国企"})
PLEDGE_KEY = wp_value_key(str(WP_ID), "D1-pledge-rows", "_aggregate", "pledgeRatio")
WRITEOFF_ID = "D1:D1-16:d1-16.writeoff-diff"
T0 = datetime(2026, 12, 13, 8, 0, tzinfo=timezone.utc)
VALUE_FIELDS = {"value_key", "current_value", "current_values", "value_summary", "value_unit"}
SEGMENTS = [types.SimpleNamespace(key="within_1y", label="1年以内"), types.SimpleNamespace(key="1_2y", label="1-2年")]


# ── 真 SQLite 会话 ───────────────────────────────────────────────────────────────


@pytest.fixture
async def factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.execute(sa.text("CREATE TABLE marks (tag TEXT)"))
        await conn.execute(sa.text("CREATE TABLE projects (id CHAR(32) PRIMARY KEY, audit_year INTEGER)"))
        await conn.execute(sa.text(
            "CREATE TABLE checklist_responses (wp_id TEXT, item_id TEXT, remark TEXT, conclusion TEXT, updated_at TEXT)"))
        await conn.run_sync(lambda c: FormulaPushRun.__table__.create(c))
        await conn.run_sync(lambda c: FormulaValueProvenance.__table__.create(c))
        await conn.execute(sa.text("INSERT INTO projects VALUES (:id, 2025)"), {"id": PROJECT_ID.hex})
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as db:
        db.add(FormulaValueProvenance(project_id=PROJECT_ID, year=2025, domain="wp", value_key=PLEDGE_KEY,
                                      value=0.25, provenance={}))
        db.add(FormulaPushRun(project_id=PROJECT_ID, year=2025, trigger_source="manual", status="succeeded",
                              detail={"wp": [{"wp_code": "D1"}], "checks": [
                                  {"wp_code": "D1", "check_id": dx.CHECK_WRITEOFF, "ok": False, "diff": 30000.0,
                                   "message": "核销不一致"}]},
                              started_at=T0, finished_at=T0))
        await db.commit()
    yield session_factory
    await engine.dispose()


class Probe:
    """装在真会话上的 ``execute`` 包装：记录生产路径发出的语句；语句文本含 ``target`` 时先插 fault 标记、再执行
    必错 SQL（真数据库错误，被测函数本身不替换）。commit / flush / add 被调即失败（GET 只读）。"""

    def __init__(self, db: AsyncSession, target: str | None = None):
        self.target, self.fired, self.statements = target, 0, []
        self._orig = db.execute
        db.execute = self._execute  # type: ignore[method-assign]
        for name in ("commit", "flush", "add"):
            setattr(db, name, self._forbidden(name))

    @staticmethod
    def _forbidden(name):
        def boom(*_a, **_k):
            raise AssertionError(f"GET /formulas 不得调用会话 {name}")

        return boom

    async def _execute(self, stmt, params=None, **kw):
        text = str(stmt)
        self.statements.append(text)
        if self.target and self.target in text:
            self.fired += 1
            await self._orig(sa.text("INSERT INTO marks VALUES ('fault')"))
            await self._orig(sa.text("SELECT * FROM no_such_table"))
        return await self._orig(stmt, params, **kw)

    def all_select(self) -> bool:
        return all(s.lstrip().upper().startswith("SELECT") for s in self.statements)


async def _marks(db) -> list[str]:
    return sorted((await db.execute(sa.text("SELECT tag FROM marks"))).scalars().all())


def _boom(name, *, is_async=True):
    async def aboom(*_a, **_k):
        raise AssertionError(f"GET /formulas 不得调用 {name}")

    def sboom(*_a, **_k):
        raise AssertionError(f"GET /formulas 不得调用 {name}")

    return aboom if is_async else sboom


@pytest.fixture
def wired(monkeypatch):
    """GET /formulas 服务层入口（``wp_formula._build_surfaced_formulas``）；页签清册与账龄配置不在本用例范围。
    刷新 / 推送 / 关联 / 值来源写入入口一律换成「被调即失败」。"""
    from app.services.formula_hub import (
        checklist_value_sources,
        d1_value_sources,
        refresh,
        refresh_executor,
        refresh_jobs,
        table_linkage,
    )
    from app.services.formula_push import engine

    for mod, name in ((refresh, "run_refresh"), (refresh_jobs, "enqueue_refresh"),
                      (refresh_jobs, "retry_failed_steps"), (refresh_executor, "execute_formula_hub_refresh"),
                      (engine, "run"), (engine, "run_and_commit"), (table_linkage, "run_linkage"),
                      (d1_value_sources, "save"), (checklist_value_sources, "save"),
                      (checklist_value_sources, "save_and_prune")):
        monkeypatch.setattr(mod, name, _boom(f"{mod.__name__}.{name}"))
    for name in ("disclosure_checks", "subject_checks"):
        monkeypatch.setattr(dx, name, _boom(f"勾稽重算 {name}", is_async=False))

    async def fake_code(_db, _wp):
        return "D1"

    async def all_sheets(_db, _wp):
        return ALL_SHEETS

    async def segments(_project_id, _subject, _db):
        return SEGMENTS

    monkeypatch.setattr(wp_formula_router, "_resolve_wp_code", fake_code)
    monkeypatch.setattr(fi, "manifest_sheet_codes", all_sheets)
    monkeypatch.setattr(acs, "get_effective_segments", segments)

    def switch(subjects: str, d1_flag: bool) -> None:
        monkeypatch.setattr(settings, "FORMULA_INSTANCE_SUBJECTS", subjects)
        monkeypatch.setattr(settings, "D1_INSTANCE_CATALOG_ENABLED", d1_flag)

    async def run(db) -> list[dict]:
        return await wp_formula_router._build_surfaced_formulas(db, WP)

    run.switch = switch  # type: ignore[attr-defined]
    return run


@pytest.fixture
def spies(monkeypatch):
    """包住各读取步骤的生产函数（调用原函数），记录调用次数。"""
    targets = {"read_values": (gi, "_read_wp_values"), "latest_checks": (gi, "_latest_checks"),
               "project_year": (gi, "_project_year"), "facts": (fi, "facts_loader")}
    out = {}
    for key, (mod, name) in targets.items():
        original = getattr(mod, name)
        calls: list = []

        def make(original=original, calls=calls):
            @functools.wraps(original)
            async def wrapper(*args, **kwargs):
                calls.append(args)
                return await original(*args, **kwargs)

            wrapper.calls, wrapper.original = calls, original  # type: ignore[attr-defined]
            return wrapper

        wrapper = make()
        wrapper.module = mod  # type: ignore[attr-defined]
        monkeypatch.setattr(mod, name, wrapper)
        out[key] = wrapper
    return out


def _assert_production(spy) -> None:
    original = spy.original
    assert spy.__wrapped__ is original
    assert original.__module__ == spy.module.__name__ and original.__code__.co_filename == spy.module.__file__, (
        "spy 包住的须是生产模块里定义的函数，不是测试里的拷贝")


async def _baseline_snapshot(factory) -> gi.Snapshot:
    async with factory() as db:
        return await fi.load_snapshot(db, WP_ID, PROJECT_ID, fi.load_meta())


def _dumps(rows) -> str:
    return json.dumps(rows, ensure_ascii=False)


# ── instance_on 四种组合 ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("subjects", ["D1", "D1,D2", " d1 , e1 ", "D2", "E1,D2", ""])
@pytest.mark.parametrize("d1_flag", [True, False])
def test_instance_on_combinations(monkeypatch, subjects, d1_flag):
    monkeypatch.setattr(settings, "FORMULA_INSTANCE_SUBJECTS", subjects)
    monkeypatch.setattr(settings, "D1_INSTANCE_CATALOG_ENABLED", d1_flag)
    listed = {s.strip().upper() for s in subjects.split(",") if s.strip()}
    assert gi.instance_on("D1") is ("D1" in listed and d1_flag), "列表含 D1 且旧开关开才算开（任一关即关）"
    assert gi.instance_on("D2") is ("D2" in listed), "旧开关只约束 D1"


def test_config_default_lists_d1():
    fields = type(settings).model_fields
    default = fields["FORMULA_INSTANCE_SUBJECTS"].default
    assert "D1" in {s.strip().upper() for s in default.split(",")}, "默认须开 D1 实例清单（批 3 起另含 D2）"
    assert fields["D1_INSTANCE_CATALOG_ENABLED"].default is True


@pytest.mark.parametrize(("subjects", "d1_flag"), [("D1", False), ("D2", True), ("D2", False), ("", True)])
async def test_switch_off_via_wp_formula_serves_meta_as_is_without_sql(factory, wired, subjects, d1_flag):
    """列表不含 D1 或旧开关关：经 wp_formula 接线输出元数据原样，一条 SQL 都不发，与「旧开关关」逐字节一致。"""
    wired.switch(subjects, d1_flag)
    async with factory() as db:
        probe = Probe(db)
        rows = await wired(db)
    meta = fi.load_meta()
    assert probe.statements == [], probe.statements[:3]
    assert rows and len(rows) == len(meta) == 84
    assert _dumps(rows) == _dumps(fi.static_entries(meta)) == _dumps(gi.static_entries(SUBJECTS["D1"], meta))
    assert not any(({"degraded", "instance_key", "check_status"} | VALUE_FIELDS) & r.keys() for r in rows)


async def test_switch_on_via_wp_formula_serves_instance(factory, wired, spies):
    wired.switch("D1", True)
    snap = await _baseline_snapshot(factory)
    async with factory() as db:
        probe = Probe(db)
        rows = await wired(db)
    assert rows == fi.build_entries(fi.load_meta(), snap)
    assert probe.statements and probe.all_select()
    by_id = {r["id"]: r for r in rows}
    pledge = [r for r in rows if r.get("value_key") == PLEDGE_KEY]
    assert len(pledge) == 1 and pledge[0]["current_value"] == 0.25, "正对照：值来源确实读到"
    assert by_id[WRITEOFF_ID]["check_status"]["ok"] is False, "正对照：运行记录确实读到"
    assert not any(r.get("degraded") for r in rows)
    for spy in spies.values():
        assert len(spy.calls) == 2, "基准快照 + 本次各一次"  # 基准快照也走同一生产路径
        _assert_production(spy)


# ── 三级回退 ─────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("instance", [True, False])
async def test_meta_unreadable_returns_empty_with_warning(factory, wired, monkeypatch, caplog, instance):
    wired.switch("D1", instance)

    def no_meta(*_a, **_k):
        raise FileNotFoundError("d1.json")

    monkeypatch.setattr(fi, "load_meta", no_meta)
    async with factory() as db:
        probe = Probe(db)
        with caplog.at_level(logging.WARNING):
            assert await wired(db) == []
    assert probe.statements == [] and "公式元数据读取失败" in caplog.text


@pytest.mark.parametrize("instance", [True, False])
async def test_generic_default_ops_meta_missing_returns_empty(factory, monkeypatch, caplog, instance, tmp_path):
    """通用实现（不经 D1 门面）：元数据文件不存在 ⇒ ``[]`` + warning。"""
    monkeypatch.setattr(gi, "meta_path", lambda _code: tmp_path / "missing.json")
    spec = SUBJECTS["D1"]
    async with factory() as db:
        probe = Probe(db)
        with caplog.at_level(logging.WARNING):
            assert await gi.surfaced(db, WP, spec, instance=instance, ops=gi.default_ops(spec)) == []
    assert probe.statements == [] and "公式元数据读取失败" in caplog.text


async def test_assembly_failure_returns_degraded(factory, wired, monkeypatch, caplog):
    """组装出错（值组装的下一层抛错，非被测 ``surfaced`` / ``build_for_wp`` 本身）⇒ 元数据原样每条 degraded。"""
    wired.switch("D1", True)

    def broken(*_a, **_k):
        raise KeyError("组装出错")

    monkeypatch.setattr(gi, "attach_values", broken)
    async with factory() as db:
        Probe(db)
        with caplog.at_level(logging.WARNING):
            rows = await wired(db)
        assert (await db.execute(sa.text("SELECT 1"))).scalar_one() == 1
    assert rows == fi.degraded_entries(fi.load_meta()) and all(r["degraded"] is True for r in rows)
    assert "实例公式清单组装失败" in caplog.text


async def test_single_entry_degraded_when_plugin_has_no_segments(factory, wired, monkeypatch):
    """第三级（单条）：账龄配置没有生效段 ⇒ 只有按账龄段展开的条目回退，其余照常。"""
    wired.switch("D1", True)

    async def none(*_a, **_k):
        return []

    monkeypatch.setattr(acs, "get_effective_segments", none)
    async with factory() as db:
        Probe(db)
        rows = await wired(db)
    aging_ids = {e["id"] for e in fi.load_meta() if e.get("expand") == fi.EXPAND_AGING}
    degraded = {r["id"].split(":")[2] for r in rows if r.get("degraded")}
    assert aging_ids and degraded == aging_ids
    assert any(not r.get("degraded") for r in rows)


#: (故障目标语句片段, 结果形态, warning 文字, 被故障打到的生产函数)
FAULTS = [
    ("checklist_responses", "degraded", "公式实例读取失败", "facts"),
    ("FROM projects", "degraded", "公式实例读取失败", "project_year"),
    ("formula_value_provenance", "no_values", "值来源读取失败", "read_values"),
    ("formula_push_run", "no_checks", "运行记录读取失败", "latest_checks"),
]


@pytest.mark.parametrize(("target", "shape", "warning", "step"), FAULTS, ids=[f[0] for f in FAULTS])
async def test_execute_fault_falls_back_and_session_stays_usable(factory, wired, spies, caplog,
                                                                 target, shape, warning, step):
    wired.switch("D1", True)
    snap = await _baseline_snapshot(factory)
    meta = fi.load_meta()
    async with factory() as db:
        await db.execute(sa.text("INSERT INTO marks VALUES ('caller')"))
        probe = Probe(db, target)
        with caplog.at_level(logging.WARNING):
            rows = await wired(db)
        # 故障后同一会话仍可查询；fault 标记随保存点回滚，调用方先写的标记保留
        assert (await db.execute(sa.text("SELECT 1"))).scalar_one() == 1
        assert await _marks(db) == ["caller"], "故障须在保存点内，只回滚保存点"
        assert db.in_transaction()

    assert probe.fired == 1, f"故障须打到 {target} 查询"
    assert probe.all_select()
    assert warning in caplog.text
    if shape == "degraded":
        assert rows == fi.degraded_entries(meta) and all(r["degraded"] is True for r in rows)
    elif shape == "no_values":
        assert rows == fi.build_entries(meta, dataclasses.replace(snap, values={}))
        assert not any(VALUE_FIELDS & r.keys() for r in rows)
    else:
        assert rows == fi.build_entries(meta, dataclasses.replace(snap, checks=None, checks_at=None))
        assert not any("check_status" in r for r in rows)
    if shape != "degraded":
        assert not all(r.get("degraded") for r in rows), "单步读取失败不得把整份清单回退为 degraded"
    assert len(spies[step].calls) == 2, "现行路径须经该步骤的生产函数（基准快照 + 本次）"
    _assert_production(spies[step])


# ── GET 只读：不调用刷新入口 ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(("subjects", "d1_flag"), [("D1", True), ("D1", False), ("D2", True)])
async def test_get_never_refreshes_or_writes(factory, wired, subjects, d1_flag):
    wired.switch(subjects, d1_flag)
    async with factory() as db:
        probe = Probe(db)
        rows = await wired(db)
        issued = list(probe.statements)
        assert (await db.execute(sa.text("SELECT count(*) FROM formula_push_run"))).scalar_one() == 1
        assert (await db.execute(sa.text("SELECT count(*) FROM formula_value_provenance"))).scalar_one() == 1
    assert rows and probe.all_select()
    on = subjects == "D1" and d1_flag
    assert bool(issued) is on, "开关关一条 SQL 都不发；开只发 SELECT"
    assert any("check_status" in r for r in rows) is on

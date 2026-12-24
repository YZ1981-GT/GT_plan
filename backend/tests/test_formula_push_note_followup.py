"""推送后自动运算附注公式与推送拥有格（spec note-table-structure-formula-pull-closure R4）。SQLite 内存库 + 真 ORM。

判据：①推送提交后对写入的附注章节执行附注公式并落库（合计随推送写入的明细更新）②dry_run / 没写附注不做事 ③存储表上
推送拥有的格（推送状态 auto、当前值 = 推送值）不被预设公式改写、回 kept_push，用户公式照常覆盖 ④推送状态反解到存储表格
⑤来源诊断的推送步骤写明取数口径 ⑥推送后公式只在提交边界执行一次（R20：persistence.execute_and_commit，调用方不再各调），
刷新链路经 run_and_commit(skip_note_followup=True) 显式跳过（它在回填之后自己最后执行公式）。
"""
from __future__ import annotations

import ast
import copy
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import tests.conftest  # noqa: F401  注册全部模型 + SQLite JSONB 兼容
from app.models.base import Base, ProjectStatus
from app.models.core import Project, User
from app.models.report_models import ContentType, DisclosureNote

YEAR = 2025
SECTION = "八、5"
AGING_NAME = "（1）按账龄披露应收账款"
APP = Path(__file__).resolve().parents[1] / "app"


def _aging(total=None):
    return {"name": AGING_NAME, "headers": ["账 龄", "期末数", "期初数"],
            "rows": [{"label": "1年以内（含1年）", "values": [800.0, 600.0]}, {"label": "1至2年", "values": [200.0, 50.0]},
                     {"label": "合 计", "values": [total, None], "is_total": True, "row_type": "total"}]}


def _td(table):
    return {"headers": list(table["headers"]), "rows": copy.deepcopy(table["rows"]), "_tables": [copy.deepcopy(table)]}


@pytest_asyncio.fixture
async def env(request):
    """``env`` 参数为真时另建 ``note_formula_run``：有运行记录表（PG 上恒有）才写附注公式来源信封。"""
    from app.models.note_formula_models import NoteFormulaRun

    tables = [User.__table__, Project.__table__, DisclosureNote.__table__]
    if getattr(request, "param", False):
        tables.append(NoteFormulaRun.__table__)
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=tables))
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    pid = uuid.uuid4()
    async with factory() as s:
        s.add(Project(id=pid, name="甲_2025", client_name="甲公司", template_type="soe",
                      report_scope="standalone", status=ProjectStatus.execution))
        await s.commit()

    async def add(table_data):
        async with factory() as s:
            s.add(DisclosureNote(project_id=pid, year=YEAR, note_section=SECTION, section_title="应收账款",
                                 content_type=ContentType.table, table_data=table_data))
            await s.commit()

    async def stored():
        async with factory() as s:
            return (await s.execute(sa.select(DisclosureNote.table_data).where(
                DisclosureNote.project_id == pid, DisclosureNote.note_section == SECTION))).scalar_one()

    yield SimpleNamespace(pid=pid, factory=factory, add=add, stored=stored)
    await engine.dispose()


def _result(pid, *, sections=(SECTION,), dry_run=False, run_id="r1"):
    return SimpleNamespace(project_id=pid, year=YEAR, note_sections=list(sections), dry_run=dry_run, run_id=run_id)


async def test_recalc_after_push_writes_totals_and_commits(env):
    from app.services.formula_push.note_followup import recalc_pushed_notes

    await env.add(_td(_aging()))
    async with env.factory() as s:
        runs = await recalc_pushed_notes(s, _result(env.pid))
    assert runs[SECTION]["updated"] == 2 and runs[SECTION]["error"] is None
    td = await env.stored()
    assert td["_tables"][0]["rows"][2]["values"] == [1000.0, 650.0], "提交后另开会话读到：合计 = 明细之和"


@pytest.mark.parametrize("kw", [{"dry_run": True}, {"run_id": None}, {"sections": ()}])
async def test_recalc_does_nothing_without_a_committed_note_write(env, kw):
    from app.services.formula_push.note_followup import recalc_pushed_notes

    await env.add(_td(_aging()))
    async with env.factory() as s:
        assert await recalc_pushed_notes(s, _result(env.pid, **kw)) == {}
    assert (await env.stored())["_tables"][0]["rows"][2]["values"] == [None, None]


async def test_push_owned_total_is_kept_but_user_formula_overrides(env, monkeypatch):
    from app.services import note_formula_push_guard
    from app.services.note_formula_generator import execute_note_formulas

    async def owned(*_a, **_k):
        return {(0, 2, 0)}  # 合计行期末数由推送按审定数写入

    monkeypatch.setattr(note_formula_push_guard, "push_owned_cells", owned)
    await env.add(_td(_aging(total=999.0)))
    async with env.factory() as s:
        res = await execute_note_formulas(s, env.pid, YEAR, SECTION)
        await s.commit()
    kept = [r for r in res["results"] if r["cell"] == "2:0"]
    assert kept and kept[0]["status"] == "kept_push"
    assert (await env.stored())["_tables"][0]["rows"][2]["values"] == [999.0, 650.0], "推送值保留，另一列照算"

    td = await env.stored()
    td["_user_formulas"] = [{"target": "2:0", "formula": "cell(0,0) + cell(1,0)", "category": "auto_calc"}]
    async with env.factory() as s:
        note = (await s.execute(sa.select(DisclosureNote).where(DisclosureNote.project_id == env.pid))).scalar_one()
        note.table_data = td
        await s.commit()
        await execute_note_formulas(s, env.pid, YEAR, SECTION)
        await s.commit()
    assert (await env.stored())["_tables"][0]["rows"][2]["values"][0] == 1000.0, "用户公式照常覆盖"


@pytest.mark.parametrize("env", [True], indirect=True)
async def test_push_owned_cell_is_recorded_as_kept_in_provenance(env, monkeypatch):
    """有运行记录表时来源信封真写：推送拥有格保留推送值记 ``value_state=kept``（与底稿投影表保留底稿值同一态）。

    执行结果状态 ``kept_push`` 不能原样进信封 —— ``ProvenanceValueState`` 不认 ⇒ ValidationError，整节附注公式回滚
    （2026-11-04 【测试】公式同步甲 五、1 真库离屏刷新实测）。上一例的库里没有运行记录表、信封不写，测不出。
    """
    from typing import get_args

    from app.services import note_formula_push_guard
    from app.services.formula_provenance import ProvenanceValueState
    from app.services.note_formula_generator import execute_note_formulas

    async def owned(*_a, **_k):
        return {(0, 2, 0)}

    monkeypatch.setattr(note_formula_push_guard, "push_owned_cells", owned)
    await env.add(_td(_aging(total=999.0)))
    async with env.factory() as s:
        res = await execute_note_formulas(s, env.pid, YEAR, SECTION)
        await s.commit()
    assert res.get("run_id"), "运行记录开着（来源信封真写）"
    assert [r["status"] for r in res["results"] if r["cell"] == "2:0"] == ["kept_push"]
    td = await env.stored()
    assert td["_tables"][0]["rows"][2]["values"] == [999.0, 650.0], "推送值保留，另一列照算"
    provenance = td["_formula_provenance"]
    assert provenance[f"note:{SECTION}!2:0"]["value_state"] == "kept"
    assert provenance[f"note:{SECTION}!2:1"]["value_state"] == "auto"
    assert {p["value_state"] for p in provenance.values()} <= set(get_args(ProvenanceValueState))


async def test_push_owned_cells_maps_push_state_to_stored_cell(monkeypatch):
    from app.services import note_push_ownership
    from app.services.formula_settings import push_settings
    from app.services.note_formula_push_guard import push_owned_cells

    state = SimpleNamespace(addr_id=f"note://{SECTION}/{AGING_NAME}/合计.end", rule_id="D2.note.main",
                            last_pushed_value=999.0)
    rule = SimpleNamespace(rule_id="D2.note.main", status="active", target=SimpleNamespace(fields=("end_amount", "prior_amount")))

    async def states(*_a, **_k):
        return [state]

    async def rules(*_a, **_k):
        return [rule], []

    monkeypatch.setattr(note_push_ownership, "_owned_states", states)
    monkeypatch.setattr(push_settings, "effective_push_rules", rules)
    td = _td(_aging(total=999.0))
    assert await push_owned_cells(None, project_id=uuid.uuid4(), year=YEAR, section=SECTION, td=td, view=td) == {(0, 2, 0)}
    td["_tables"][0]["rows"][2]["values"][0] = 5.0  # 推送后被改写过 ⇒ 不再归推送
    assert await push_owned_cells(None, project_id=uuid.uuid4(), year=YEAR, section=SECTION, td=td, view=td) == set()
    assert await push_owned_cells(None, project_id=uuid.uuid4(), year=YEAR, section=SECTION, td=td, view={}) == set(), \
        "底稿投影视图不在这里判"
    rule.status = "disabled"
    td["_tables"][0]["rows"][2]["values"][0] = 999.0
    assert await push_owned_cells(None, project_id=uuid.uuid4(), year=YEAR, section=SECTION, td=td, view=td) == set(), \
        "停用 / 已删除的规则不再拥有这一格"


def test_cell_source_push_step_names_the_tb_formula():
    from app.services.note_cell_sources import _decide

    push = {"rule_id": "D2.note.main", "wp_code": "D2", "rule_status": "active", "last_pushed_value": 1000.0,
            "state": "auto", "ambiguous": False, "matches_current": True,
            "source_formula": "期末 = TB('1122','期末余额')"}
    final, steps, _conflicts = _decide(mode="auto", projected=False, value=1000.0, formula=None, binding=None,
                                       pushes=[push], section_locked=False, sync={})
    assert final["kind"] == "push" and "TB('1122','期末余额')" in final["detail"]
    assert any("TB('1122','期末余额')" in s["detail"] for s in steps if s["kind"] == "push")


def _calls(path: Path, name: str) -> int:
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))  # app 下有带 BOM 的源文件
    return sum(1 for n in ast.walk(tree) if isinstance(n, ast.Call)
               and getattr(n.func, "id", getattr(n.func, "attr", None)) == name)


def test_only_the_commit_boundary_runs_post_push_note_formulas():
    """R20：推送后附注公式只在 persistence.execute_and_commit 执行；调用方（事件 / 传播 / 推送页 / 采纳）再调 = 跑两遍。"""
    callers = {str(p.relative_to(APP)).replace("\\", "/"): n for p in APP.rglob("*.py")
               if (n := _calls(p, "recalc_pushed_notes"))}
    assert callers == {"services/formula_push/persistence.py": 1}
    for rel in ("services/formula_push/triggers.py", "services/formula_settings/propagation.py",
                "services/formula_push/panel.py", "routers/formula_push.py",
                "services/note_workpaper_pull_service.py"):
        assert _calls(APP / rel, "run_and_commit") >= 1, f"{rel} 应经 run_and_commit 推送（提交边界统一执行公式）"


class _Db:
    def __init__(self, log):
        self.log = log

    async def commit(self):
        self.log.append("commit")

    async def rollback(self):
        self.log.append("rollback")


@pytest.mark.parametrize(("kwargs", "raises", "expected"), [
    ({}, False, ["op", "commit", "recalc", "notify"]),
    ({"dry_run": True}, False, ["op", "rollback", "notify"]),
    ({"_skip_note_followup": True}, False, ["op", "commit", "notify"]),
    ({}, True, ["op", "rollback"]),
])
async def test_commit_boundary_runs_note_formulas_once_after_commit(monkeypatch, kwargs, raises, expected):
    from app.services.formula_push import note_followup, persistence

    log: list[str] = []
    result = _result(uuid.uuid4(), dry_run=bool(kwargs.get("dry_run")))

    class _ActionError(Exception):
        pass

    async def operation(_db, **kw):
        log.append("op")
        assert "_skip_note_followup" not in kw, "跳过标记不能透传给推送本体"
        if raises:
            raise _ActionError("年度不符")
        return result

    async def recalc(_db, res):
        assert res is result
        log.append("recalc")
        return {}

    async def notify(res):
        log.append("notify")

    monkeypatch.setattr(note_followup, "recalc_pushed_notes", recalc)
    monkeypatch.setattr(persistence, "notify_committed", notify)
    call = persistence.execute_and_commit(operation, _ActionError, _Db(log), project_id=uuid.uuid4(), year=YEAR,
                                          trigger="manual", **kwargs)
    if raises:
        with pytest.raises(_ActionError):
            await call
    else:
        assert await call is result
    assert log == expected


@pytest.mark.parametrize("skip", [False, True])
async def test_run_and_commit_forwards_skip_note_followup(monkeypatch, skip):
    from app.services.formula_push import engine

    seen: dict = {}

    async def boundary(operation, error_type, db, **kw):
        seen.update(kw)
        return "result"

    monkeypatch.setattr(engine, "_execute_and_commit", boundary)
    kw = {"skip_note_followup": True} if skip else {}
    assert await engine.run_and_commit(None, project_id=uuid.uuid4(), year=YEAR, trigger="manual", **kw) == "result"
    assert seen["_skip_note_followup"] is skip


async def test_refresh_push_step_uses_the_real_signature_and_skips_followup(monkeypatch):
    """刷新链路的推送步骤：真实 run_and_commit 签名下拿到推送结果（HEAD 版传未知关键字 ⇒ TypeError ⇒ 恒「公式推送失败」）。"""
    from app.services import note_workpaper_pull_service as pull
    from app.services.formula_push import engine

    seen: dict = {}
    fake = SimpleNamespace(items=[], note_sections=[], run_id="r1")

    async def boundary(operation, error_type, db, **kw):
        seen.update(kw)
        return fake

    monkeypatch.setattr(engine, "_execute_and_commit", boundary)
    result, error = await pull._push(None, uuid.uuid4(), YEAR, ["D2"], None)
    assert error is None and result is fake
    assert seen["_skip_note_followup"] is True and seen["codes"] == ["D2"]


class _PostPushDb:
    def __init__(self):
        self.commits = 0
        self.rollbacks = 0

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rollbacks += 1


def _push_result(*codes):
    from app.services.formula_push.results import RunResult

    result = RunResult(project_id=uuid.uuid4(), year=YEAR, trigger="manual")
    result.workpapers = [{"wp_code": code, "status": "pushed"} for code in codes]
    return result


@pytest.mark.asyncio
async def test_run_and_commit_rebuilds_e1_sources_after_real_push(monkeypatch):
    from app.services.formula_hub import linkage_e1
    from app.services.formula_push import engine

    result = _push_result("E1")
    calls: list = []

    async def boundary(*_args, **kwargs):
        await kwargs["_after_commit"](result)
        return result

    async def rebuild(project_id, year, actor):
        calls.append((project_id, year, actor))
        return {"status": "linked", "sources_written": 12}

    monkeypatch.setattr(engine, "_execute_and_commit", boundary)
    monkeypatch.setattr(linkage_e1, "rebuild_e1_sources", rebuild)
    db = _PostPushDb()
    actor = uuid.uuid4()
    returned = await engine.run_and_commit(
        db, project_id=result.project_id, year=YEAR, trigger="manual", triggered_by=actor,
    )
    assert returned is result
    assert calls == [(result.project_id, YEAR, actor)]
    assert (db.commits, db.rollbacks) == (0, 0)


@pytest.mark.asyncio
@pytest.mark.parametrize(("dry_run", "codes"), [(True, ("E1",)), (False, ("D1",))])
async def test_run_and_commit_skips_e1_rebuild_for_dry_run_or_other_subject(monkeypatch, dry_run, codes):
    from app.services.formula_hub import linkage_e1
    from app.services.formula_push import engine

    result = _push_result(*codes)

    async def boundary(*_args, **kwargs):
        if not kwargs.get("dry_run"):
            await kwargs["_after_commit"](result)
        return result

    async def should_not_run(*_args):
        raise AssertionError("不应重建 E1 来源")

    monkeypatch.setattr(engine, "_execute_and_commit", boundary)
    monkeypatch.setattr(linkage_e1, "rebuild_e1_sources", should_not_run)
    db = _PostPushDb()
    await engine.run_and_commit(
        db, project_id=result.project_id, year=YEAR, trigger="manual", dry_run=dry_run,
    )
    assert (db.commits, db.rollbacks) == (0, 0)


@pytest.mark.asyncio
async def test_run_and_commit_warns_on_failed_e1_rebuild(monkeypatch):
    from app.services.formula_hub import linkage_e1
    from app.services.formula_push import engine

    result = _push_result("E1-1")

    async def boundary(*_args, **kwargs):
        await kwargs["_after_commit"](result)
        return result

    async def rebuild(*_args):
        return {"status": "failed", "reason": "来源值不一致"}

    monkeypatch.setattr(engine, "_execute_and_commit", boundary)
    monkeypatch.setattr(linkage_e1, "rebuild_e1_sources", rebuild)
    db = _PostPushDb()
    await engine.run_and_commit(db, project_id=result.project_id, year=YEAR, trigger="manual")
    assert db.rollbacks == 0 and db.commits == 0
    assert result.warnings == ["E1 值来源刷新失败：来源值不一致"]


@pytest.mark.asyncio
async def test_after_commit_callback_runs_before_note_followup_and_notification(monkeypatch):
    from app.services.formula_push import note_followup, persistence

    log: list[str] = []
    result = _result(uuid.uuid4())

    class _ActionError(Exception):
        pass

    async def operation(_db, **kwargs):
        assert "_after_commit" not in kwargs
        log.append("op")
        return result

    async def after_commit(res):
        assert res is result
        log.append("after")

    async def recalc(_db, _res):
        log.append("recalc")
        return {}

    async def notify(_res):
        log.append("notify")

    monkeypatch.setattr(note_followup, "recalc_pushed_notes", recalc)
    monkeypatch.setattr(persistence, "notify_committed", notify)
    returned = await persistence.execute_and_commit(
        operation, _ActionError, _Db(log), project_id=uuid.uuid4(), year=YEAR,
        trigger="manual", _after_commit=after_commit,
    )
    assert returned is result
    assert log == ["op", "commit", "after", "recalc", "notify"]

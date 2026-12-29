"""合并与单体联动断点（spec consol-standalone-linkage-gaps）。

真 SQLite + 真 ORM 行：
- R1 公式管理中心统一刷新重算试算表后，沿派生链接通知全部上级合并项目（合并试算标待更新 + push_stale）；
- R2 三码变动后新旧上级及其祖先的合并试算、合并附注都标待更新，提交后广播，回滚不广播。
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from decimal import Decimal

from app.models.audit_platform_models import AccountCategory, TrialBalance
from app.models.base import Base, ProjectStatus
from app.models.report_generation_models import ReportGenerationRun
from app.models.consol_note_data_models import ConsolNoteData
from app.models.consolidation_models import ConsolTrial
from app.models.core import Project
from app.services import group_links
from app.services.formula_hub import refresh as hub_refresh

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON
if not hasattr(SQLiteTypeCompiler, "visit_ARRAY"):
    SQLiteTypeCompiler.visit_ARRAY = lambda self, type_, **kw: "TEXT"

_engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
_factory = async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)

G = "91110000100000000R"   # 集团（顶层合并）
P = "911100002000000005"   # 中间层（合并 + 单体）
B = "91110000400000000U"   # 另一家中间层（合并 + 单体）
A = "91110000300000000G"   # 子公司（单体）
Y = 2025


@pytest_asyncio.fixture
async def db() -> AsyncSession:
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    async with _factory() as session:
        yield session


@pytest.fixture
def sse(monkeypatch):
    """收集三类合并广播：(事件, 项目 id)。"""
    calls: list[tuple[str, uuid.UUID]] = []
    import app.services.consol_note_stale_handler as note_stale
    import app.services.consol_push_service as push_svc
    import app.services.consol_scope_service as scope_svc

    monkeypatch.setattr(scope_svc, "_emit_scope_changed", lambda pid, year: calls.append(("scope", pid)))
    monkeypatch.setattr(push_svc, "broadcast_stale",
                        lambda pids, year, src: calls.extend(("push_stale", p) for p in pids))
    monkeypatch.setattr(note_stale, "_emit_consol_note_stale",
                        lambda pid, year, section, count, reason="": calls.append((f"note_stale:{reason}", pid)))
    return calls


def _project(code: str, scope: str, parent: str | None = None) -> Project:
    return Project(name=f"{code}_{scope}", client_name=f"企业{code[-4:]}", status=ProjectStatus.created,
                   company_code=code, report_scope=scope, audit_year=Y, parent_company_code=parent,
                   relation_to_parent="subsidiary" if parent else None)


async def _seed_tree(db: AsyncSession) -> dict[str, SimpleNamespace]:
    """集团 G ← 中间层 P、B（各有合并 + 单体）；子公司 A 挂在 P 下。链接按三码推导后提交。

    返回 ``{键: 只读 id 的占位对象}``：会话 expire 之后访问 ORM 对象的 id 会触发同步加载。
    """
    rows = {
        "g_c": _project(G, "consolidated"), "g_s": _project(G, "standalone"),
        "p_c": _project(P, "consolidated", G), "p_s": _project(P, "standalone", G),
        "b_c": _project(B, "consolidated", G), "b_s": _project(B, "standalone", G),
        "a": _project(A, "standalone", P),
    }
    db.add_all(rows.values())
    await db.commit()
    ids = {key: SimpleNamespace(id=row.id) for key, row in rows.items()}
    await group_links.sync_group_links(db, Y)
    await db.commit()
    return ids


def _trial(pid: uuid.UUID) -> ConsolTrial:
    return ConsolTrial(project_id=pid, year=Y, standard_account_code="1001", account_name="库存现金",
                       account_category="asset")


async def _stale_trials(db: AsyncSession) -> set[uuid.UUID]:
    db.expire_all()
    rows = (await db.execute(select(ConsolTrial))).scalars().all()
    return {r.project_id for r in rows if r.is_stale}


async def _note_reasons(db: AsyncSession) -> dict[tuple[uuid.UUID, str], str | None]:
    db.expire_all()
    rows = (await db.execute(select(ConsolNoteData))).scalars().all()
    return {(r.project_id, r.section_id): (r.stale_reason if r.is_stale else None) for r in rows}


# ─────────────────────────────── R1 统一刷新通知上级 ───────────────────────────────


async def _recalc_ok(db, project_id, year, ctx):
    """重算改了审定数（新写一行 1002 审定数）。"""
    db.add(TrialBalance(project_id=project_id, year=year, company_code=A, standard_account_code="1002",
                        account_name="银行存款", account_category=AccountCategory.asset,
                        audited_amount=Decimal(str(100 + len(_writes)))))
    _writes.append(project_id)
    return {"recalculated": True}


_writes: list[uuid.UUID] = []


async def _recalc_same(db, project_id, year, ctx):
    """重算跑完但审定数一分未变（单体统一刷新最常见的情形）。"""
    return {"recalculated": True}


def _published_run(pid: uuid.UUID) -> ReportGenerationRun:
    return ReportGenerationRun(project_id=pid, year=Y, trigger="refresh_all", status="succeeded",
                               calc_version=1, operation_id=uuid.uuid4())


async def _run_status(db: AsyncSession, run_id: uuid.UUID) -> str:
    db.expire_all()
    return (await db.get(ReportGenerationRun, run_id)).status


async def _recalc_fail(db, project_id, year, ctx):
    raise RuntimeError("四表数据缺失")


@pytest.mark.asyncio
async def test_refresh_recalc_tb_notifies_every_consol_ancestor(db, sse):
    rows = await _seed_tree(db)
    runs = {k: _published_run(rows[k].id) for k in ("p_c", "g_c", "b_c")}
    db.add_all([_trial(rows["p_c"].id), _trial(rows["g_c"].id), _trial(rows["b_c"].id), *runs.values()])
    await db.commit()
    run_ids = {k: r.id for k, r in runs.items()}
    sse.clear()

    result = await hub_refresh.run_refresh(
        project_id=rows["a"].id, year=Y, actor_id=uuid.uuid4(), steps=["recalc_tb"],
        step_fns={"recalc_tb": _recalc_ok}, session_factory=_factory,
    )

    step = result["steps"]["recalc_tb"]
    assert step["status"] == "completed"
    assert step["summary"] == {"recalculated": True, "consol_parents_notified": 2}
    assert await _stale_trials(db) == {rows["p_c"].id, rows["g_c"].id}, "中间层与顶层都标待更新，兄弟层不动"
    assert sse == [("push_stale", rows["p_c"].id), ("push_stale", rows["g_c"].id)]
    # 正式合并报表运行同口径标过期（原先只标合并试算，报表仍显示「正式结果」）
    assert await _run_status(db, run_ids["p_c"]) == "stale"
    assert await _run_status(db, run_ids["g_c"]) == "stale"
    assert await _run_status(db, run_ids["b_c"]) == "succeeded", "兄弟层的正式报表不动"
    # 页面读正式结果时说明是「已过期」而不是「从没发布」
    from app.services.consol_report_run_service import (
        STALE_RUN_MESSAGE, ReportRunError, latest_run_is_stale, published_report_payload,
    )

    assert await latest_run_is_stale(db, rows["g_c"].id, Y) is True
    assert await latest_run_is_stale(db, rows["b_c"].id, Y) is False
    with pytest.raises(ReportRunError) as err:
        await published_report_payload(db, rows["g_c"].id, Y, "balance_sheet")
    assert err.value.message == STALE_RUN_MESSAGE


@pytest.mark.asyncio
async def test_refresh_without_audited_change_does_not_notify(db, sse):
    """重算后审定数一分未变 ⇒ 不通知上级（真库 216 行合并试算假过期的根因）。"""
    rows = await _seed_tree(db)
    db.add(TrialBalance(project_id=rows["a"].id, year=Y, company_code=A, standard_account_code="1002",
                        account_name="银行存款", account_category=AccountCategory.asset,
                        audited_amount=Decimal("50.00")))
    run = _published_run(rows["p_c"].id)
    db.add_all([_trial(rows["p_c"].id), _trial(rows["g_c"].id), run])
    await db.commit()
    run_id = run.id
    sse.clear()

    result = await hub_refresh.run_refresh(
        project_id=rows["a"].id, year=Y, actor_id=uuid.uuid4(), steps=["recalc_tb"],
        step_fns={"recalc_tb": _recalc_same}, session_factory=_factory,
    )
    step = result["steps"]["recalc_tb"]
    assert step["status"] == "completed"
    assert step["summary"]["consol_parents_notified"] == 0
    assert step["summary"]["consol_notify_skipped"] == "审定数未变化，未通知上级合并项目"
    assert await _stale_trials(db) == set()
    assert await _run_status(db, run_id) == "succeeded"
    assert sse == []


@pytest.mark.asyncio
async def test_audited_digest_ignores_non_audited_noise(db):
    """摘要只看审定数：金额写法不同（50 vs 50.00）视为同一数，审定数改一分即不同。"""
    from app.services.consol_trial_stale_handler import audited_digest

    rows = await _seed_tree(db)
    tb = TrialBalance(project_id=rows["a"].id, year=Y, company_code=A, standard_account_code="1002",
                      account_name="银行存款", account_category=AccountCategory.asset,
                      audited_amount=Decimal("50"))
    db.add(tb)
    await db.commit()
    before = await audited_digest(db, rows["a"].id, Y)
    tb.audited_amount = Decimal("50.00")
    tb.unadjusted_amount = Decimal("1")
    await db.commit()
    assert await audited_digest(db, rows["a"].id, Y) == before
    tb.audited_amount = Decimal("50.01")
    await db.commit()
    assert await audited_digest(db, rows["a"].id, Y) != before


@pytest.mark.asyncio
async def test_refresh_notify_failure_does_not_fail_step(db, sse, monkeypatch):
    rows = await _seed_tree(db)

    async def boom(*args, **kwargs):
        raise RuntimeError("连接中断")

    import app.services.consol_trial_stale_handler as trial_stale

    monkeypatch.setattr(trial_stale, "notify_consol_parents_tb_changed", boom)
    result = await hub_refresh.run_refresh(
        project_id=rows["a"].id, year=Y, actor_id=uuid.uuid4(), steps=["recalc_tb"],
        step_fns={"recalc_tb": _recalc_ok}, session_factory=_factory,
    )
    step = result["steps"]["recalc_tb"]
    assert step["status"] == "completed", "试算表已提交，通知失败不回退步骤"
    assert step["summary"]["consol_notify_error"] == "RuntimeError：连接中断"


@pytest.mark.asyncio
async def test_refresh_failed_recalc_does_not_notify(db, sse):
    rows = await _seed_tree(db)
    db.add(_trial(rows["p_c"].id))
    await db.commit()
    sse.clear()

    result = await hub_refresh.run_refresh(
        project_id=rows["a"].id, year=Y, actor_id=uuid.uuid4(), steps=["recalc_tb"],
        step_fns={"recalc_tb": _recalc_fail}, session_factory=_factory,
    )
    assert result["steps"]["recalc_tb"]["status"] == "failed"
    assert await _stale_trials(db) == set()
    assert sse == []


# ─────────────────────────────── R2 三码变动 ───────────────────────────────


@pytest.mark.asyncio
async def test_tree_change_marks_whole_chain_trial_and_notes(db, sse):
    rows = await _seed_tree(db)
    pre_stale = ConsolNoteData(project_id=rows["g_c"].id, year=Y, section_id="五-1-1", data={},
                               is_stale=True, stale_reason="consol_push")
    db.add_all([
        _trial(rows["g_c"].id), _trial(rows["p_c"].id), _trial(rows["b_c"].id),
        ConsolNoteData(project_id=rows["g_c"].id, year=Y, section_id="五-5-1", data={}),
        ConsolNoteData(project_id=rows["p_c"].id, year=Y, section_id="五-5-1", data={}),
        ConsolNoteData(project_id=rows["b_c"].id, year=Y, section_id="五-5-1", data={}),
        pre_stale,
    ])
    a = await db.get(Project, rows["a"].id)
    a.parent_company_code = B   # 子公司 A 从 P 挪到 B
    await db.commit()
    sse.clear()

    affected = await group_links.sync_group_links(db, Y)
    assert sse == [], "提交前不广播"
    await db.commit()

    assert affected == {rows["p_c"].id, rows["b_c"].id}, "返回值仍只含直接新旧上级"
    chain = {rows["g_c"].id, rows["p_c"].id, rows["b_c"].id}
    assert await _stale_trials(db) == chain, "祖父级（集团）的合并试算也标待更新"
    assert await _note_reasons(db) == {
        (rows["g_c"].id, "五-5-1"): "group_tree_changed",
        (rows["p_c"].id, "五-5-1"): "group_tree_changed",
        (rows["b_c"].id, "五-5-1"): "group_tree_changed",
        (rows["g_c"].id, "五-1-1"): "consol_push",   # 已待更新的行保留原有原因
    }
    for kind in ("scope", "push_stale", "note_stale:group_tree_changed"):
        assert {pid for k, pid in sse if k == kind} == chain, kind


@pytest.mark.asyncio
async def test_tree_change_rollback_neither_marks_nor_broadcasts(db, sse):
    rows = await _seed_tree(db)
    db.add(ConsolNoteData(project_id=rows["p_c"].id, year=Y, section_id="五-5-1", data={}))
    a = await db.get(Project, rows["a"].id)
    a.parent_company_code = B
    await db.commit()
    sse.clear()

    assert await group_links.sync_group_links(db, Y)
    await db.rollback()
    assert sse == []
    assert await _note_reasons(db) == {(rows["p_c"].id, "五-5-1"): None}


@pytest.mark.asyncio
async def test_find_consol_parents_stops_on_cycle(db):
    """派生链接被手工改成环时逐级查找不死循环（原递归实现会一直递归到报错）。"""
    from app.services.consol_note_stale_handler import _find_consol_parents

    rows = await _seed_tree(db)
    g_c = await db.get(Project, rows["g_c"].id)
    g_c.parent_project_id = rows["p_c"].id
    await db.commit()
    assert await _find_consol_parents(rows["a"].id, db) == [rows["p_c"].id, rows["g_c"].id]

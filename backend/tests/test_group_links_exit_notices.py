"""合并项目退出原上级树时的说明（spec consol-note-d1-refresh-integrity D-1）。

平台不留企业树成员历史：合并项目改挂或成为顶层后，它（及其下级合并项目）的已审批分录随之移出原上级，
原上级既不计入也不列出。``sync_group_links(notices=...)`` 在这种变更时追加中文说明，向导保存、拖拽改上级、
导出回导与批量建项把它带回给前端。笔数口径 = ``group_link_exit_notices.approved_entry_counts``
（与 ``consol_calc_basis.load_tree_entries`` 同口径：已审批、未删、本年度）。
"""
from __future__ import annotations

import uuid

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.audit_platform_schemas import BasicInfoSchema, WizardStep
from app.models.base import Base
from app.models.consolidation_models import EliminationEntry, EliminationEntryType, ReviewStatusEnum
from app.models.core import Project
from app.services import group_links
from app.services import project_wizard_service as svc
from app.services.group_link_exit_notices import approved_entry_counts

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON
if not hasattr(SQLiteTypeCompiler, "visit_ARRAY"):
    SQLiteTypeCompiler.visit_ARRAY = lambda self, type_, **kw: "TEXT"

_engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)

G = "91110000100000000R"   # 集团
P = "911100002000000005"   # 中间层（合并）
A = "91110000300000000G"   # P 的下级（合并）
Q = "911100005000000007"   # G 的另一个下级（合并）
Y = 2025


@pytest_asyncio.fixture
async def db() -> AsyncSession:
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session


def _info(code: str, name: str, scope: str = "consolidated", **kw) -> BasicInfoSchema:
    return BasicInfoSchema(
        client_name=name, audit_year=Y, project_type="annual", accounting_standard="enterprise",
        company_code=code, short_name=name[:20], report_scope=scope, **kw,
    )


def _entry(pid: uuid.UUID, no: str, status: ReviewStatusEnum, *, year: int = Y, deleted: bool = False):
    return EliminationEntry(
        project_id=pid, year=year, entry_no=no, entry_type=EliminationEntryType.equity, account_code="4001",
        entry_group_id=uuid.uuid4(), review_status=status, is_deleted=deleted,
    )


async def _tree(db: AsyncSession) -> dict[str, uuid.UUID]:
    """G（合并）→ P（合并）→ A（合并）；P 有 2 笔已审批 + 草稿 / 已删 / 上年各 1 笔，A 有 1 笔已审批。"""
    ids = {
        "g": (await svc.create_project(_info(G, "某集团"), db)).id,
        "p": (await svc.create_project(_info(P, "乙控股", parent_company_code=G), db)).id,
        "a": (await svc.create_project(_info(A, "甲公司", parent_company_code=P), db)).id,
    }
    db.add_all([
        _entry(ids["p"], "P-1", ReviewStatusEnum.approved), _entry(ids["p"], "P-2", ReviewStatusEnum.approved),
        _entry(ids["p"], "P-3", ReviewStatusEnum.draft),
        _entry(ids["p"], "P-4", ReviewStatusEnum.approved, deleted=True),
        _entry(ids["p"], "P-5", ReviewStatusEnum.approved, year=Y - 1),
        _entry(ids["a"], "A-1", ReviewStatusEnum.approved),
    ])
    await db.commit()
    return ids


async def _save_parent(db: AsyncSession, pid: uuid.UUID, parent_code: str | None) -> list[str]:
    project = await db.get(Project, pid)
    payload = dict(project.wizard_state["steps"]["basic_info"]["data"], parent_company_code=parent_code)
    if parent_code is None:
        payload["relation_to_parent"] = None
    saved = await svc.update_step(pid, WizardStep.basic_info, payload, db)
    return list(saved.notices)


@pytest.mark.asyncio
async def test_approved_entry_counts_uses_calc_basis_scope(db):
    ids = await _tree(db)
    assert await approved_entry_counts(db, [ids["p"], ids["a"], ids["g"]], Y) == {ids["p"]: 2, ids["a"]: 1}


@pytest.mark.asyncio
async def test_wizard_exit_to_top_reports_subtree_entries_and_old_parent(db):
    ids = await _tree(db)
    notices = await _save_parent(db, ids["p"], None)
    moved = [n for n in notices if "已审批分录" in n]
    assert moved == ["乙控股（合并）及其下级合并项目有 3 笔已审批分录，上级变更后已随该项目移出原上级 某集团，"
                     "不再计入 某集团 的合并数（平台不保留企业树成员历史）"]
    db.expire_all()
    assert (await db.get(Project, ids["p"])).parent_project_id is None


@pytest.mark.asyncio
async def test_leaf_consol_exit_counts_own_entries_only(db):
    ids = await _tree(db)
    await svc.create_project(_info(Q, "丙控股", parent_company_code=G), db)
    notices = await _save_parent(db, ids["a"], G)  # A 从 P 改挂到 G：离开 P，G 仍是祖先
    assert [n for n in notices if "已审批分录" in n] == [
        "甲公司（合并）有 1 笔已审批分录，上级变更后已随该项目移出原上级 乙控股，"
        "不再计入 乙控股 的合并数（平台不保留企业树成员历史）"]


@pytest.mark.asyncio
async def test_move_within_old_parent_subtree_is_not_exit(db):
    ids = await _tree(db)
    await svc.create_project(_info(Q, "丙控股", parent_company_code=G), db)
    notices = await _save_parent(db, ids["p"], Q)  # P：G → Q（Q 在 G 下），仍计入 G
    assert not [n for n in notices if "已审批分录" in n]


@pytest.mark.asyncio
async def test_no_approved_entries_no_notice(db):
    ids = await _tree(db)
    await db.execute(EliminationEntry.__table__.delete())
    await db.commit()
    assert not [n for n in await _save_parent(db, ids["p"], None) if "已审批分录" in n]


@pytest.mark.asyncio
async def test_reparent_and_sync_without_notices_list(db):
    ids = await _tree(db)
    project = await db.get(Project, ids["a"])
    result = await group_links.reparent_project(db, project, None)
    assert any("甲公司（合并）有 1 笔已审批分录" in n and "原上级 乙控股" in n for n in result["notices"])
    await db.commit()
    # 调用方不传 notices：行为与原先一致（只返回受影响合并项目）
    project = (await db.execute(select(Project).where(Project.id == ids["a"]))).scalar_one()
    project.parent_company_code = P
    await db.flush()
    assert ids["p"] in await group_links.sync_group_links(db, Y)

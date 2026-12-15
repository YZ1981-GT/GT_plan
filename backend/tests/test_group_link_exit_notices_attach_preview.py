"""退出原上级说明的两个补充入口（spec consol-note-d1-refresh-integrity D-1 未覆盖项）。

- 挂接子企业 ``POST /attach-subsidiaries``：改写下级三码会同步同企业合并项目（``propagate_to_counterpart``），
  该合并项目可能因此退出原上级；说明放响应头 ``X-Group-Notices``（ASCII 转义 JSON 数组），响应体仍是裸列表。
- 批量建项预校验：``preview_exit_notices`` 按导入前 / 导入后同一批可见项目推导两份链接，
  预计退出的写进批次级提示（``warnings`` 的 ``row_number=0``），不写库。
"""
from __future__ import annotations

import json
import uuid
from io import BytesIO
from types import SimpleNamespace

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from openpyxl import Workbook
from sqlalchemy import func, select
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.database import get_db
from app.deps import get_current_user
from app.models.audit_platform_schemas import BasicInfoSchema
from app.models.base import Base, UserRole
from app.models.consolidation_models import EliminationEntry, EliminationEntryType, ReviewStatusEnum
from app.models.core import Project
from app.services import project_wizard_service as svc

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON
if not hasattr(SQLiteTypeCompiler, "visit_ARRAY"):
    SQLiteTypeCompiler.visit_ARRAY = lambda self, type_, **kw: "TEXT"

_engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)

G = "91110000100000000R"   # 新上级集团（合并）
OLD = "911100002000000005"   # 原上级集团（合并）
X = "91110000300000000G"   # 被挂接企业（单户 + 合并）
M = "91110000400000000U"   # 批量建项新建的中间层
Y = 2025


@pytest_asyncio.fixture
async def db() -> AsyncSession:
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session


class _User:
    def __init__(self):
        self.id = uuid.uuid4()
        self.username = "tester"
        self.role = UserRole.admin
        self.is_active = True
        self.is_deleted = False


@pytest_asyncio.fixture
async def client(db: AsyncSession):
    from app.routers.project_wizard import router as wizard_router

    app = FastAPI()
    app.include_router(wizard_router)

    async def _db():
        yield db

    async def _user():
        return _User()

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = _user
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


def _info(code: str, name: str, scope: str = "consolidated", **kw) -> BasicInfoSchema:
    return BasicInfoSchema(
        client_name=name, audit_year=Y, project_type="annual", accounting_standard="enterprise",
        company_code=code, short_name=name[:20], report_scope=scope, **kw,
    )


def _entry(pid: uuid.UUID, no: str, status: ReviewStatusEnum = ReviewStatusEnum.approved) -> EliminationEntry:
    return EliminationEntry(
        project_id=pid, year=Y, entry_no=no, entry_type=EliminationEntryType.equity, account_code="4001",
        entry_group_id=uuid.uuid4(), review_status=status,
    )


async def _attach_world(db: AsyncSession, *, approved: int) -> dict[str, uuid.UUID]:
    """G、OLD 两个集团（合并）；甲控股单户 + 合并都挂在 OLD 下，合并项目有 ``approved`` 笔已审批分录 + 1 笔草稿。"""
    ids = {
        "g": (await svc.create_project(_info(G, "某集团"), db)).id,
        "o": (await svc.create_project(_info(OLD, "旧集团"), db)).id,
        "x_c": (await svc.create_project(_info(X, "甲控股", parent_company_code=OLD), db)).id,
        "x_s": (await svc.create_project(_info(X, "甲控股", "standalone", parent_company_code=OLD), db)).id,
    }
    db.add_all([_entry(ids["x_c"], f"X-{i}") for i in range(approved)])
    db.add(_entry(ids["x_c"], "X-draft", ReviewStatusEnum.draft))
    await db.commit()
    db.expire_all()
    assert (await db.get(Project, ids["x_c"])).parent_project_id == ids["o"]
    return ids


@pytest.mark.asyncio
async def test_attach_moving_counterpart_consol_returns_exit_notice_header(db, client):
    ids = await _attach_world(db, approved=2)
    resp = await client.post(
        f"/api/projects/{ids['g']}/attach-subsidiaries", json={"child_project_ids": [str(ids["x_s"])]},
    )
    assert resp.status_code == 200, resp.text
    assert [r["id"] for r in resp.json()] == [str(ids["x_s"])], "响应体仍是裸列表（兼容旧调用方）"
    raw = resp.headers.get("x-group-notices")
    assert raw is not None and raw.isascii()
    assert json.loads(raw) == [
        "甲控股（合并）有 2 笔已审批分录，上级变更后已随该项目移出原上级 旧集团，"
        "不再计入 旧集团 的合并数（平台不保留企业树成员历史）"
    ]
    db.expire_all()
    assert (await db.get(Project, ids["x_c"])).parent_project_id == ids["g"]


@pytest.mark.asyncio
async def test_attach_without_approved_entries_has_no_notice_header(db, client):
    ids = await _attach_world(db, approved=0)
    resp = await client.post(
        f"/api/projects/{ids['g']}/attach-subsidiaries", json={"child_project_ids": [str(ids["x_s"])]},
    )
    assert resp.status_code == 200, resp.text
    assert "x-group-notices" not in resp.headers
    db.expire_all()
    assert (await db.get(Project, ids["x_c"])).parent_project_id == ids["g"], "链接照常改写，只是不提示"


# ─────────────────────────────── 批量建项预校验 ───────────────────────────────


def _excel(rows: list[list]) -> bytes:
    from app.services.batch_project_service import _TEMPLATE_COLUMNS

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "数据"
    sheet.append(_TEMPLATE_COLUMNS)
    for row in rows:
        sheet.append(row)
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _row(name: str, code: str, scope: str = "合并", *, parent: str = "", ultimate: str = "") -> list:
    return [name, code, name[:20], Y, "年报审计", "企业会计准则", scope, parent, ultimate, "", "新建", "", ""]


async def _preview_world(db: AsyncSession, *, approved: int) -> dict[str, uuid.UUID]:
    """甲控股（合并）上级填 M（本年度无项目 ⇒ 脱挂），按最终控制方 OLD 挂到旧集团下；新集团 G 另成一棵树。

    批量新建 M（合并，最终控制方 G）后：甲控股 → M → G，旧集团不再是祖先 ⇒ 预计退出。
    """
    ids = {
        "g": (await svc.create_project(_info(G, "某集团", ultimate_company_code=G), db)).id,
        "o": (await svc.create_project(_info(OLD, "旧集团", ultimate_company_code=OLD), db)).id,
        "x_c": (await svc.create_project(_info(X, "甲控股", parent_company_code=M, ultimate_company_code=OLD), db)).id,
    }
    db.add_all([_entry(ids["x_c"], f"X-{i}") for i in range(approved)])
    await db.commit()
    db.expire_all()
    assert (await db.get(Project, ids["x_c"])).parent_project_id == ids["o"]
    return ids


async def _batch_notices(db: AsyncSession) -> list[str]:
    from app.services.batch_project_service import validate_batch

    before = (await db.execute(select(func.count()).select_from(Project))).scalar_one()
    resp = await validate_batch(_excel([_row("乙控股", M, ultimate=G)]), db)
    assert (await db.execute(select(func.count()).select_from(Project))).scalar_one() == before, "预校验不写库"
    return [m for w in resp.warnings if w.row_number == 0 for m in w.messages if "已审批分录" in m]


@pytest.mark.asyncio
async def test_batch_validate_previews_consol_exit(db):
    await _preview_world(db, approved=1)
    assert await _batch_notices(db) == [
        "甲控股（合并）有 1 笔已审批分录，导入后将随该项目移出原上级 旧集团，"
        "不再计入 旧集团 的合并数（预计，以执行结果为准；平台不保留企业树成员历史）"
    ]


@pytest.mark.asyncio
async def test_batch_validate_without_approved_entries_no_preview_notice(db):
    await _preview_world(db, approved=0)
    assert await _batch_notices(db) == []


@pytest.mark.asyncio
async def test_preview_ignores_stored_link_not_derivable_from_visible_projects(db):
    """看不见原上级（不在传入的同一批项目里）时，两份推导都没有它 ⇒ 不报退出（库存链接仍指向它）。"""
    from app.services.group_link_exit_notices import preview_exit_notices

    ids = await _preview_world(db, approved=3)
    x_c = await db.get(Project, ids["x_c"])
    visible = [SimpleNamespace(
        id=x_c.id, company_code=X, client_name="甲控股", report_scope="consolidated", audit_year=Y,
        parent_company_code=M, ultimate_company_code=OLD, relation_to_parent=None, parent_project_id=ids["o"],
    )]
    assert await preview_exit_notices(db, visible, visible) == []

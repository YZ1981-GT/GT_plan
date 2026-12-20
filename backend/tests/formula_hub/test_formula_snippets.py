"""公式片段库服务测试（迁移 V291，公式管理体检 #2，2026-12-20）。

用 SQLite aiosqlite 内存库验证服务层 CRUD：list / save（新增 + 同名覆盖）/ delete / clear。
🔴 不连共享库：测试用独立内存引擎，不设 DATABASE_URL。
PG_UUID 在 SQLite 下以字符串存；外键约束 SQLite 默认不强制（测试库无 projects/users 表也能跑）。
"""
from __future__ import annotations

import uuid
from typing import AsyncIterator

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.base import Base
from app.models.formula_snippet_models import FormulaSnippetRow
from app.services import formula_snippets as svc


@pytest_asyncio.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    # 只建片段表（避免全量 metadata 里其他表的 PG 专有类型在 SQLite 报错）
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: FormulaSnippetRow.__table__.create(c, checkfirst=True))
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as s:
        yield s
    await engine.dispose()


@pytest.mark.asyncio
async def test_save_then_list(session: AsyncSession):
    pid, uid = uuid.uuid4(), uuid.uuid4()
    await svc.save_snippet(session, pid, uid, "公式A", "TB('1001','期末余额')")
    await session.commit()
    rows = await svc.list_snippets(session, pid, uid)
    assert len(rows) == 1
    assert rows[0]["name"] == "公式A"
    assert rows[0]["expression"] == "TB('1001','期末余额')"


@pytest.mark.asyncio
async def test_save_same_name_overwrites(session: AsyncSession):
    pid, uid = uuid.uuid4(), uuid.uuid4()
    await svc.save_snippet(session, pid, uid, "同名", "旧表达式")
    await session.commit()
    await svc.save_snippet(session, pid, uid, "同名", "新表达式")
    await session.commit()
    rows = await svc.list_snippets(session, pid, uid)
    assert len(rows) == 1
    assert rows[0]["expression"] == "新表达式"


@pytest.mark.asyncio
async def test_scoped_by_project_and_user(session: AsyncSession):
    pid1, pid2, uid = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    await svc.save_snippet(session, pid1, uid, "A", "x")
    await svc.save_snippet(session, pid2, uid, "B", "y")
    await session.commit()
    assert len(await svc.list_snippets(session, pid1, uid)) == 1
    assert len(await svc.list_snippets(session, pid2, uid)) == 1
    # 同项目不同用户互不可见
    assert len(await svc.list_snippets(session, pid1, uuid.uuid4())) == 0


@pytest.mark.asyncio
async def test_delete_only_own(session: AsyncSession):
    pid, uid = uuid.uuid4(), uuid.uuid4()
    await svc.save_snippet(session, pid, uid, "A", "x")
    await session.commit()
    rows = await svc.list_snippets(session, pid, uid)
    sid = uuid.UUID(rows[0]["id"])
    # 别人删不掉
    assert await svc.delete_snippet(session, pid, uuid.uuid4(), sid) is False
    # 本人可删
    assert await svc.delete_snippet(session, pid, uid, sid) is True
    await session.commit()
    assert len(await svc.list_snippets(session, pid, uid)) == 0


@pytest.mark.asyncio
async def test_clear_scoped(session: AsyncSession):
    pid, uid = uuid.uuid4(), uuid.uuid4()
    await svc.save_snippet(session, pid, uid, "A", "x")
    await svc.save_snippet(session, pid, uid, "B", "y")
    await session.commit()
    n = await svc.clear_snippets(session, pid, uid)
    await session.commit()
    assert n == 2
    assert len(await svc.list_snippets(session, pid, uid)) == 0


@pytest.mark.asyncio
async def test_blank_name_rejected(session: AsyncSession):
    pid, uid = uuid.uuid4(), uuid.uuid4()
    with pytest.raises(ValueError):
        await svc.save_snippet(session, pid, uid, "   ", "x")
    with pytest.raises(ValueError):
        await svc.save_snippet(session, pid, uid, "A", "  ")
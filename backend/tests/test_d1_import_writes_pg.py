"""D1 Excel 导入写库在真 PG 上（spec consol-note-d1-refresh-integrity 收尾）。

SQLite 测不出这一类：SQLite 弱类型，PG 上 ``checklist_responses.project_id`` NOT NULL 无默认、先校验待插入元组
再判 ``ON CONFLICT``（漏写时新行、已有行都报 NotNullViolation），``updated_at`` 是 timestamptz。在
``DATABASE_URL`` 指向的库里建临时 schema 跑（同 ``tests/formula_runtime/test_workpaper_adapter_pg.py``），跑完删掉；
跑时把 ``DATABASE_URL`` 指向一次性空库（``CREATE DATABASE`` → 跑 → ``DROP DATABASE … WITH (FORCE)``），不碰共享库。
"""
from __future__ import annotations

import json
import os
import uuid
from contextlib import asynccontextmanager

import pytest
import sqlalchemy as sa
from openpyxl import Workbook

pytestmark = pytest.mark.pg_only
os.environ.setdefault("DB_DISABLE_SSL", "True")

_DDL = """
CREATE TABLE projects (id UUID PRIMARY KEY);
CREATE TABLE working_paper (id UUID PRIMARY KEY, project_id UUID NOT NULL REFERENCES projects(id));
CREATE TABLE checklist_responses (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES projects(id),
    wp_id UUID NOT NULL REFERENCES working_paper(id),
    item_id VARCHAR(256) NOT NULL,
    conclusion TEXT, remark TEXT, wp_ref VARCHAR(100), updated_by UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    content_version INTEGER NOT NULL DEFAULT 1,
    UNIQUE (wp_id, item_id)
)
"""
_HEADERS = ["行键", "项目", "期初未审", "期初AJE", "期初RJE", "期末未审", "期末AJE", "期末RJE", "原因分析"]


@asynccontextmanager
async def _pg_world():
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from sqlalchemy.pool import NullPool

    from app.core.config import settings

    url = str(settings.DATABASE_URL).replace("postgresql://", "postgresql+asyncpg://", 1)
    engine = create_async_engine(url, poolclass=NullPool, connect_args={"ssl": False})
    assert engine.dialect.name == "postgresql"
    schema = f"tmp_d1_import_{uuid.uuid4().hex[:10]}"
    pid, wp = uuid.uuid4(), uuid.uuid4()
    async with engine.begin() as conn:
        await conn.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
    try:
        async with engine.connect() as conn:
            await conn.execute(sa.text(f'SET search_path TO "{schema}"'))
            for stmt in [s for s in _DDL.split(";") if s.strip()]:
                await conn.execute(sa.text(stmt))
            await conn.execute(sa.text("INSERT INTO projects (id) VALUES (:p)"), {"p": pid})
            await conn.execute(sa.text("INSERT INTO working_paper (id, project_id) VALUES (:w, :p)"), {"w": wp, "p": pid})
            await conn.commit()
            session = AsyncSession(bind=conn, expire_on_commit=False)
            try:
                yield session, conn, pid, wp
            finally:
                await session.close()
    finally:
        async with engine.begin() as conn:
            await conn.execute(sa.text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await engine.dispose()


async def _row(conn, wp, item):
    return (await conn.execute(sa.text(
        "SELECT project_id, remark, conclusion, content_version FROM checklist_responses "
        "WHERE wp_id = :w AND item_id = :i"), {"w": wp, "i": item})).one_or_none()


async def test_upsert_new_and_existing_rows_on_pg():
    """原写法在这里新行、已有行都报 NotNullViolation；现在两种都写成，版本 1 → 2。"""
    from app.routers.wp_render_strategies._d1_import_export._d1_cells import upsert_d1_response

    async with _pg_world() as (db, conn, pid, wp):
        await upsert_d1_response(db, str(wp), "D1-cat-rows", remark="[]")
        await db.commit()
        first = await _row(conn, wp, "D1-cat-rows")
        await upsert_d1_response(db, str(wp), "D1-cat-rows", remark='[{"rowId": "fixed-bank"}]')
        await upsert_d1_response(db, str(wp), "D1-policy-change-flag", conclusion="否", remark=None)
        await db.commit()
        second = await _row(conn, wp, "D1-cat-rows")
        flag = await _row(conn, wp, "D1-policy-change-flag")
    assert (first.project_id, first.remark, first.content_version) == (pid, "[]", 1)
    assert (second.remark, second.content_version) == ('[{"rowId": "fixed-bank"}]', 2)
    assert (flag.project_id, flag.conclusion, flag.remark) == (pid, "否", None)


async def test_d1_1_import_on_pg_writes_row_array_and_zero_mark():
    """D1-1 整条导入（行数组经 CAS 写入方 + 原因分析 + 确认无业务标记）在 PG 上写成、提交。"""
    from app.routers.wp_render_strategies._d1_import_export._impl import _import_d1_1_data

    async with _pg_world() as (db, conn, pid, wp):
        await conn.execute(sa.text(
            "INSERT INTO checklist_responses (project_id, wp_id, item_id, remark) VALUES (:p, :w, 'D1-adj-rows', :r)"),
            {"p": pid, "w": wp, "r": json.dumps([{"rowId": "bd-bank", "label": "银行承兑汇票", "source": "manual",
                                                 "prior-unadj": 10, "current-unadj": 20}])})
        await conn.commit()
        wb = Workbook()
        ws = wb.active
        ws.append(_HEADERS)
        ws.append(["bd-bank", "坏账准备-银行承兑汇票", None, None, None, 25, -3, None, "单项计提"])
        ws.append(["zero-confirmed", "本期确认无业务", None, None, None, None, None, None, "是"])
        result = await _import_d1_1_data(str(wp), ws, list(_HEADERS), db, confirmed_by="编制人乙")
        rows = await _row(conn, wp, "D1-adj-rows")
        reason = await _row(conn, wp, "D1-adj-bd-bank-reason")
        zero = await _row(conn, wp, "D1-1-zero-confirmed")
    assert result["ok"] and result["field_count"] == 2 and result["zero_confirmed"] is True
    bd = next(r for r in json.loads(rows.remark) if r["rowId"] == "bd-bank")
    assert (bd["prior-unadj"], bd["current-unadj"], bd["current-aje"]) == (10, 25, -3)
    assert rows.content_version == 2
    assert (reason.project_id, reason.remark) == (pid, "单项计提")
    assert zero.project_id == pid and json.loads(zero.remark)["confirmed"] is True

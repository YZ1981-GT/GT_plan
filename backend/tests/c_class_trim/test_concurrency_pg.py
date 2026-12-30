"""C 类一键裁剪：两人同时执行（spec c-class-one-click-trim R3.4），真实 PostgreSQL、两条独立连接。

- 勾选不同：项目咨询锁让两次执行排队，后执行的一方读到先执行的结果，实际变更与它预览时不同 ⇒ 409「请重新预览」，
  不覆盖对方（确认框之外的变更一律不写）；先执行的一方成功。
- 勾选相同：后执行的一方现状已是目标 ⇒ 无变化成功，不重复写。
- 不经咨询锁（防御兜底）：两条事务同时插同一张表，V289 的部分唯一索引拦下后到的一方 ⇒ 409，有效记录只有一条。

隔离：提交型临时 schema，连接的 search_path 只含该 schema（看不到 public 的同名表），``workpaper_sheet_trims`` 用 V289
迁移原文建（核对迁移与 ORM 一致、索引在 PG 上真实生效），结束 ``DROP SCHEMA … CASCADE`` 并现查已删。
连不上 PostgreSQL 时跳过（设 ``GT_REQUIRE_PG=1`` 则报错）。
"""
from __future__ import annotations

import asyncio
import os
import time
import uuid
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.services import c_class_trim_service as svc

pytestmark = [pytest.mark.pg_only, pytest.mark.asyncio]

REASON = "C 类业务按简化方案裁剪"
V289 = Path(__file__).resolve().parents[2] / "migrations" / "V289__workpaper_sheet_trims.sql"
#: 服务读写到的列（ORM 只选这些列）；不建外键依赖链上的其余表
_DDL = (
    "CREATE TABLE users (id uuid PRIMARY KEY)",
    "CREATE TABLE projects (id uuid PRIMARY KEY, business_category varchar(50), scenario varchar(50), "
    "template_type varchar(50))",
    "CREATE TABLE procedure_instances (id uuid PRIMARY KEY, project_id uuid NOT NULL, audit_cycle varchar(10), "
    "procedure_code varchar(50), procedure_name varchar(500), status varchar(20), skip_reason text, "
    "wp_code varchar(50), suggestion_state jsonb, is_custom boolean NOT NULL DEFAULT false, "
    "is_deleted boolean NOT NULL DEFAULT false)",
)
HOLD_SECONDS = 0.8   # 先执行的一方提交前停住，保证后一方在它提交前已经进门
START_DELAY = 0.25


def _engine(search_path: str | None = None):
    from app.core.config import settings

    connect_args: dict = {"ssl": False} if settings.DB_DISABLE_SSL else {}
    if search_path:
        connect_args["server_settings"] = {"search_path": search_path}
    return create_async_engine(os.environ["DATABASE_URL"], poolclass=NullPool, connect_args=connect_args)


@pytest.fixture
async def world(monkeypatch):
    monkeypatch.setattr(type(svc.audit_logger), "log_action", AsyncMock())  # 操作日志走队列，不进共享库
    admin = _engine()
    schema = f"tmp_cct_{uuid.uuid4().hex[:10]}"
    try:
        async with admin.begin() as conn:
            await conn.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
    except Exception as exc:  # noqa: BLE001 — 库不存在 / 连不上：环境问题
        await admin.dispose()
        if os.environ.get("GT_REQUIRE_PG"):
            raise
        pytest.skip(f"连不上 PostgreSQL：{type(exc).__name__}")
    engine = _engine(search_path=schema)
    try:
        async with engine.begin() as conn:
            for ddl in _DDL:
                await conn.exec_driver_sql(ddl)
            raw = await conn.get_raw_connection()  # 迁移原文是多条语句：走 asyncpg 的简单查询协议
            await raw.driver_connection.execute(V289.read_text(encoding="utf-8"))
        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        pid, users = uuid.uuid4(), [uuid.uuid4(), uuid.uuid4()]
        async with factory() as s:
            await s.execute(sa.text("INSERT INTO projects (id, business_category) VALUES (:p, 'C')"), {"p": pid})
            for u in users:
                await s.execute(sa.text("INSERT INTO users (id) VALUES (:u)"), {"u": u})
            await s.commit()
        yield {"factory": factory, "pid": pid, "users": users}
    finally:
        await engine.dispose()
        async with admin.begin() as conn:
            await conn.exec_driver_sql(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        async with admin.connect() as conn:
            left = (await conn.execute(sa.text(
                "SELECT 1 FROM information_schema.schemata WHERE schema_name = :s"), {"s": schema})).first()
        await admin.dispose()
        assert left is None, f"临时 schema {schema} 未删干净"


async def _preview(w, user, keys) -> dict:
    async with w["factory"]() as s:
        out = await svc.preview(s, w["pid"], actor_user_id=user, trim_keys=keys, reason=REASON)
        await s.commit()
    return out


async def _apply(w, user, keys, pv, *, delay=0.0, hold=0.0, marks: dict | None = None):
    """在独立连接上执行；成功返回结果，HTTPException 原样返回（交给 gather 汇总）。"""
    await asyncio.sleep(delay)
    marks = marks if marks is not None else {}
    marks.setdefault(str(user), {})["start"] = time.monotonic()
    async with w["factory"]() as s:
        try:
            out = await svc.apply(s, w["pid"], actor_user_id=user, trim_keys=keys, reason=REASON,
                                  plan_digest=pv["plan_digest"], preview_id=None, request_id=uuid.uuid4().hex)
        except HTTPException as exc:
            await s.rollback()
            marks[str(user)]["end"] = time.monotonic()
            return exc
        await asyncio.sleep(hold)
        await s.commit()
        marks[str(user)]["end"] = time.monotonic()
        return out


async def _active(w) -> set[str]:
    async with w["factory"]() as s:
        rows = await s.execute(sa.text(
            "SELECT trim_key FROM workpaper_sheet_trims WHERE project_id = :p AND is_deleted = false"), {"p": w["pid"]})
        return {r[0] for r in rows}


def _split(results) -> tuple[list, list[HTTPException]]:
    return [r for r in results if not isinstance(r, Exception)], [r for r in results if isinstance(r, HTTPException)]


async def test_two_users_different_selections_second_gets_409(world):
    a, b = world["users"]
    keys_a, keys_b = ["D1-6", "K8A#6"], ["D1-6"]
    pv_a, pv_b = await _preview(world, a, keys_a), await _preview(world, b, keys_b)
    marks: dict = {}
    results = await asyncio.gather(
        _apply(world, a, keys_a, pv_a, hold=HOLD_SECONDS, marks=marks),
        _apply(world, b, keys_b, pv_b, delay=START_DELAY, marks=marks))
    ok, conflicts = _split(results)
    assert len(ok) == 1 and len(conflicts) == 1, results
    assert conflicts[0].status_code == 409 and conflicts[0].detail["error"] == svc.PLAN_CHANGED
    winner, loser = (a, b) if results[1] is conflicts[0] else (b, a)
    w_end, l_mark = marks[str(winner)]["end"], marks[str(loser)]
    assert l_mark["start"] < w_end <= l_mark["end"], "两次执行没有重叠，测的不是并发"
    # 先执行的一方生效；后一方没有按过期的预览覆盖（A 后到则不会补裁 K8A#6，B 后到则不会替 A 恢复 K8A#6）
    assert await _active(world) == set(keys_a if winner == a else keys_b)


async def test_two_users_same_selection_second_is_noop(world):
    a, b = world["users"]
    keys = ["D1-6", "K8A#6"]
    pv_a, pv_b = await _preview(world, a, keys), await _preview(world, b, keys)
    results = await asyncio.gather(
        _apply(world, a, keys, pv_a, hold=HOLD_SECONDS), _apply(world, b, keys, pv_b, delay=START_DELAY))
    ok, conflicts = _split(results)
    assert conflicts == [] and len(ok) == 2, results
    assert sorted(r["sheets_trimmed"] + r["program_rows_trimmed"] for r in ok) == [0, 2]
    async with world["factory"]() as s:
        count = (await s.execute(sa.text("SELECT count(*) FROM workpaper_sheet_trims"))).scalar()
    assert count == 2 and await _active(world) == set(keys)


async def test_unique_index_rejects_concurrent_duplicate_without_lock(world, monkeypatch):
    """防御兜底：去掉项目咨询锁后两条事务同时插 D1-6，部分唯一索引让后到的一方在 flush 时失败 ⇒ 409。"""
    monkeypatch.setattr(svc, "lock_project_procedure_scope", AsyncMock())
    a, b = world["users"]
    keys = ["D1-6"]
    pv_a, pv_b = await _preview(world, a, keys), await _preview(world, b, keys)
    results = await asyncio.gather(
        _apply(world, a, keys, pv_a, hold=HOLD_SECONDS), _apply(world, b, keys, pv_b, delay=START_DELAY))
    ok, conflicts = _split(results)
    assert len(ok) == 1 and len(conflicts) == 1, results
    assert conflicts[0].status_code == 409 and "同时修改" in conflicts[0].detail["message"]
    assert await _active(world) == {"D1-6"}
    async with world["factory"]() as s:  # 软删后可以再裁（索引只管有效记录）
        await s.execute(sa.text("UPDATE workpaper_sheet_trims SET is_deleted = true WHERE project_id = :p"),
                        {"p": world["pid"]})
        await s.commit()
    await _apply(world, a, keys, await _preview(world, a, keys))
    assert await _active(world) == {"D1-6"}

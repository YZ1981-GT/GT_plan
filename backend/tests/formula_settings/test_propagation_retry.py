"""公式传播的人工重试与死信重投（spec formula-explainability-and-operability-closure R5）。

改造前只有后台 worker 自动重放，界面没有任何人工入口。本文件按铁律㉕做**端点级**判据：
真发请求、走生产鉴权链，而不是只测 service —— 只测 service 会漏掉鉴权与跨项目越权。

🔴 鉴权不能 override `require_project_access("edit")` 本身（依赖工厂每次返回新函数对象，
override 的 key 匹配不上、会静默失效让全部请求 401）。这里只 override 内层 `get_current_user`
与 `get_db`，让真实判定链跑起来。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
import sqlalchemy as sa
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient

from app.core.database import get_db
from app.deps import get_current_user
from app.models.audit_platform_schemas import EventType
from app.models.dataset_models import (
    EventOutboxDLQ,
    ImportEventConsumption,
    ImportEventOutbox,
    OutboxStatus,
)
from app.models.core import Department
from app.routers import formula_settings as fs_router
from app.services.formula_settings.outbox import ORIGIN

from ._env import add_member, add_project, add_user, make_db

#: 除 outbox 三张表外还要 ``sys_dept``：真实鉴权链会过「部门负责人可见集」
#: (``dept_head_visibility_service`` 递归查 ``sys_dept``)，缺表时非成员请求不是 403 而是 500。
#: 🔴 不改 ``_env.MODELS``（那是多份用例共享的建表口径），只在本文件补。
EXTRA_MODELS = (ImportEventOutbox, ImportEventConsumption, EventOutboxDLQ, Department)
T0 = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)


def _row(pid, *, status=OutboxStatus.failed, minutes=1, domain="report", origin=ORIGIN,
         attempts=1, error="注入失败", event_type=EventType.FORMULA_CONFIG_CHANGED.value):
    return ImportEventOutbox(
        id=uuid.uuid4(), event_type=event_type, project_id=pid,
        payload={"origin": origin, "domain": domain, "slot_keys": ["balance_sheet:BS-001"],
                 "source": "global_publish", "publish_token": "tok-1"},
        status=status, attempt_count=attempts, last_error=error,
        created_at=T0 + timedelta(minutes=minutes),
    )


def _dlq(pid, *, domain="report", origin=ORIGIN, resolved=None, minutes=1):
    return EventOutboxDLQ(
        id=uuid.uuid4(), event_type=EventType.FORMULA_CONFIG_CHANGED.value, project_id=pid,
        payload={"origin": origin, "domain": domain, "slot_keys": ["balance_sheet:BS-001"],
                 "source": "global_publish"},
        failure_reason="重放耗尽", attempt_count=20, resolved_at=resolved,
        moved_to_dlq_at=T0 + timedelta(minutes=minutes),
    )


@pytest_asyncio.fixture
async def api():
    """一个项目 + 三种身份（可编辑成员 / 只读成员 / 非成员）+ 另一个项目的失败事件。"""
    async with make_db(extra_models=EXTRA_MODELS) as factory:
        rows: dict = {}
        async with factory() as db:
            pid = await add_project(db, "重试")
            other = await add_project(db, "别的项目")
            users = {n: await add_user(db, n, "auditor") for n in ("editor", "reader", "outsider")}
            await add_member(db, pid, users["editor"], "edit")
            await add_member(db, pid, users["reader"], "readonly")
            mine = _row(pid, minutes=1)
            theirs = _row(other, minutes=2)
            # 非本域：origin 不同（旧路径）与别的事件类型，都不该被重试选中
            legacy = _row(pid, minutes=3, origin="formula_settings")
            foreign_type = _row(pid, minutes=4, event_type=EventType.WORKPAPER_SAVED.value)
            published = _row(pid, minutes=5, status=OutboxStatus.published, error=None)
            db.add_all([mine, theirs, legacy, foreign_type, published])
            db.add_all([_dlq(pid, minutes=1), _dlq(pid, minutes=2, resolved=T0),
                        _dlq(pid, minutes=3, origin="formula_settings"), _dlq(other, minutes=4)])
            await db.commit()
            rows = {"mine": mine.id, "theirs": theirs.id, "legacy": legacy.id,
                    "foreign_type": foreign_type.id, "published": published.id}

        app = FastAPI()
        app.include_router(fs_router.project_router)
        who: dict = {"u": None}

        async def _db():
            async with factory() as s:
                yield s

        async def _user():
            if who["u"] is None:
                raise HTTPException(status_code=401, detail="未登录")
            return who["u"]

        app.dependency_overrides[get_db] = _db
        app.dependency_overrides[get_current_user] = _user
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
            yield {"c": client, "pid": pid, "other": other, "rows": rows, "factory": factory,
                   "as": lambda n: who.update(u=users[n] if n else None)}


def _retry_path(pid) -> str:
    return f"/api/projects/{pid}/formula-settings/propagation/retry"


def _requeue_path(pid) -> str:
    return f"/api/projects/{pid}/formula-settings/propagation/dead-letters/requeue"


# ── 鉴权（R5.3）────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("path_of", [_retry_path, _requeue_path])
async def test_anonymous_is_rejected(api, path_of):
    api["as"](None)
    assert (await api["c"].post(path_of(api["pid"]), json={})).status_code == 401


@pytest.mark.parametrize("path_of", [_retry_path, _requeue_path])
async def test_outsider_and_readonly_cannot_retry(api, path_of):
    """重投是写动作：非成员与只读成员都必须被拒（不是 200 空结果）。"""
    api["as"]("outsider")
    assert (await api["c"].post(path_of(api["pid"]), json={})).status_code == 403
    api["as"]("reader")
    assert (await api["c"].post(path_of(api["pid"]), json={})).status_code == 403


# ── 重试（R5.1 / R5.2 / R5.3）─────────────────────────────────────────────────


async def test_retry_only_touches_this_projects_formula_domain_rows(api, monkeypatch):
    """只选本项目、公式域、failed 的行：别的项目 / 旧 origin / 别的事件类型 / 已发布都不碰。"""
    delivered: list[uuid.UUID] = []

    async def _fake_deliver(db, item):
        delivered.append(item.id)
        return True

    monkeypatch.setattr(
        "app.services.import_event_outbox_service.ImportEventOutboxService._deliver", _fake_deliver)

    api["as"]("editor")
    resp = await api["c"].post(_retry_path(api["pid"]), json={})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert (body["requested"], body["succeeded"], body["failed"]) == (1, 1, 0)
    assert delivered == [api["rows"]["mine"]], "只应重投本项目公式域的失败事件"

    async with api["factory"]() as db:
        states = dict((await db.execute(sa.select(
            ImportEventOutbox.id, ImportEventOutbox.status))).all())
    assert states[api["rows"]["mine"]] == OutboxStatus.published, "成功后应标 published"
    assert states[api["rows"]["legacy"]] == OutboxStatus.failed, "旧 origin 不该被动"
    assert states[api["rows"]["foreign_type"]] == OutboxStatus.failed, "别的事件类型不该被动"
    assert states[api["rows"]["theirs"]] == OutboxStatus.failed, "别的项目不该被动"


async def test_retry_rejects_outbox_id_from_another_project(api):
    """跨项目 outbox_id 必须显式 404 —— 静默跳过会让调用方以为重试过了。"""
    api["as"]("editor")
    resp = await api["c"].post(_retry_path(api["pid"]),
                               json={"outbox_ids": [str(api["rows"]["theirs"])]})
    assert resp.status_code == 404, resp.text
    assert "不属于本项目" in resp.json()["detail"]["message"]

    async with api["factory"]() as db:
        status = await db.scalar(sa.select(ImportEventOutbox.status).where(
            ImportEventOutbox.id == api["rows"]["theirs"]))
    assert status == OutboxStatus.failed, "被拒的请求不得改动任何行"


async def test_retry_failure_is_reported_and_attempt_count_grows(api, monkeypatch):
    """重投再失败：如实回报 + attempt_count 由 publish_one 累加（人工重试不绕 max_attempts）。"""
    async def _boom(db, item):
        raise RuntimeError("下游仍然失败")

    monkeypatch.setattr(
        "app.services.import_event_outbox_service.ImportEventOutboxService._deliver", _boom)

    api["as"]("editor")
    body = (await api["c"].post(_retry_path(api["pid"]), json={})).json()
    assert (body["requested"], body["succeeded"], body["failed"]) == (1, 0, 1)
    assert body["items"][0]["ok"] is False
    assert "下游仍然失败" in (body["items"][0].get("last_error") or "")

    async with api["factory"]() as db:
        row = await db.get(ImportEventOutbox, api["rows"]["mine"])
        assert row.status == OutboxStatus.failed
        assert row.attempt_count == 2, "原 attempt_count=1，重试失败后应为 2"


async def test_retry_with_no_failures_is_a_noop(api, monkeypatch):
    """没有失败条目时返回零计数，不报错、不写审计噪声。"""
    async with api["factory"]() as db:
        await db.execute(sa.update(ImportEventOutbox).values(status=OutboxStatus.published))
        await db.commit()
    api["as"]("editor")
    body = (await api["c"].post(_retry_path(api["pid"]), json={})).json()
    assert (body["requested"], body["succeeded"], body["failed"], body["items"]) == (0, 0, 0, [])


# ── 死信重投（R5.4）───────────────────────────────────────────────────────────


async def test_requeue_dead_letters_enqueues_new_event_and_marks_resolved(api):
    api["as"]("editor")
    resp = await api["c"].post(_requeue_path(api["pid"]), json={})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["requeued"] == 1, "只重投本项目未处理的公式域死信"

    async with api["factory"]() as db:
        dlq_rows = (await db.execute(sa.select(EventOutboxDLQ))).scalars().all()
        mine_unresolved = [r for r in dlq_rows
                           if r.project_id == api["pid"]
                           and (r.payload or {}).get("origin") == ORIGIN
                           and r.failure_reason == "重放耗尽"]
        # 本项目公式域死信共 2 条（1 条原本未处理、1 条原本已处理）；重投后都应有 resolved_at
        assert all(r.resolved_at is not None for r in mine_unresolved)
        # 别的项目的死信不得被标记
        assert [r.resolved_at for r in dlq_rows if r.project_id == api["other"]] == [None]
        new_row = await db.get(ImportEventOutbox, uuid.UUID(body["items"][0]["outbox_id"]))
        assert new_row is not None and new_row.status == OutboxStatus.pending
        assert new_row.project_id == api["pid"]
        assert (new_row.payload or {}).get("origin") == ORIGIN, "重投必须保留原 payload"


async def test_requeue_rejects_dlq_id_from_another_project(api):
    async with api["factory"]() as db:
        foreign = await db.scalar(sa.select(EventOutboxDLQ.id).where(
            EventOutboxDLQ.project_id == api["other"]))
    api["as"]("editor")
    resp = await api["c"].post(_requeue_path(api["pid"]), json={"dlq_ids": [str(foreign)]})
    assert resp.status_code == 404, resp.text
    async with api["factory"]() as db:
        assert await db.scalar(sa.select(EventOutboxDLQ.resolved_at).where(
            EventOutboxDLQ.id == foreign)) is None


async def test_bad_uuid_in_body_is_rejected_by_schema(api):
    """请求体里的坏 UUID 由 pydantic 挡住（422），不进服务层。"""
    api["as"]("editor")
    resp = await api["c"].post(_retry_path(api["pid"]), json={"outbox_ids": ["not-a-uuid"]})
    assert resp.status_code == 422


async def test_unknown_body_field_is_rejected(api):
    """``extra='forbid'``：拼错字段名必须 422，不能静默当成"重试全部"。"""
    api["as"]("editor")
    resp = await api["c"].post(_retry_path(api["pid"]), json={"outboxIds": []})
    assert resp.status_code == 422

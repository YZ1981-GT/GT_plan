"""子编码底稿保存后的关联与值来源落到科目主底稿（spec trim-review-followup-closure R4.1）。

原先 ``on_workpaper_saved`` 取了科目编码（``D2-6`` → ``D2``）却用子底稿自己的 ``wp_id`` 关联 ⇒ 明细种子、
审定表关联写进子底稿（安徽 H1-3 / 华氏 D2-6 的分叉数据即此来源）。
"""
from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.services.formula_hub import table_linkage


class _NullSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def commit(self):
        return None


def _payload(wp_code: str, wp_id) -> SimpleNamespace:
    return SimpleNamespace(project_id=uuid.uuid4(), year=2025, actor_id=None,
                           extra={"wp_code": wp_code, "wp_id": wp_id})


@pytest.fixture
def linked(monkeypatch):
    """替换数据库与关联执行，记录 link_workpaper 拿到的 wp_id；主底稿解析按 ``hosts`` 映射。"""
    import app.core.database as database
    import app.services.wp_account_host as host_mod

    calls: list = []
    hosts: dict = {}

    async def fake_host(db, wp_id):
        return hosts.get(str(wp_id), wp_id)

    async def fake_link(db, project_id, year, code, *, wp_id=None, triggered_by=None):
        calls.append((code, wp_id))
        return {"wp_code": code, "status": "unchanged"}

    async def no_refresh(*args, **kwargs):
        return None

    monkeypatch.setattr(database, "async_session", _NullSession)
    monkeypatch.setattr(host_mod, "host_workpaper_id", fake_host)
    monkeypatch.setattr(table_linkage, "link_workpaper", fake_link)
    monkeypatch.setattr(table_linkage, "load_registry", lambda: {"D2": {"handler": "d2_adjudication"}})
    monkeypatch.setattr(table_linkage, "broadcast_linked", lambda *a, **k: None)
    monkeypatch.setattr(table_linkage, "_refresh_notes_if_linked", no_refresh)
    return calls, hosts


@pytest.mark.asyncio
async def test_sub_workpaper_save_links_host(linked):
    calls, hosts = linked
    sub, host = uuid.uuid4(), uuid.uuid4()
    hosts[str(sub)] = host
    await table_linkage.on_workpaper_saved(_payload("D2-6", str(sub)))
    assert calls == [("D2", host)]


@pytest.mark.asyncio
async def test_main_workpaper_save_does_not_resolve(linked, monkeypatch):
    """主底稿（编码不带「-」）不查库，按原 wp_id 关联。"""
    calls, hosts = linked
    wp = uuid.uuid4()
    hosts[str(wp)] = uuid.uuid4()  # 即使映射了也不该被用到
    await table_linkage.on_workpaper_saved(_payload("D2", str(wp)))
    assert calls == [("D2", wp)]


@pytest.mark.asyncio
async def test_unresolvable_sub_keeps_original_id(linked):
    """没有主底稿 / 不同组件：host_workpaper_id 原样返回 ⇒ 按原 wp_id 关联（旧行为）。"""
    calls, _hosts = linked
    sub = uuid.uuid4()
    await table_linkage.on_workpaper_saved(_payload("D2-6", str(sub)))
    assert calls == [("D2", sub)]

"""子编码底稿 → 科目主底稿判定（spec trim-refresh-sampling-defect-closure R3 / T4）。"""
from __future__ import annotations

import uuid

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.services import wp_account_host as mod
from app.services.wp_account_host import (
    DIFFERS,
    MISSING_IN_HOST,
    HostInfo,
    compare_items,
    resolve_account_host,
    same_account_component,
)

OVERRIDES = {
    "B60": "b60-strategy",
    "B60-1": "b60-strategy",
    "D2": "d2-accounts-receivable",
    "D2-6": "d2-accounts-receivable",
    "F2": "f2-inventory-main",
    "F2-22": "f2-stocktake-bundle",
    "B1": "audit-sheet",
    "B1-2": "audit-sheet",
}


class TestSameAccountComponent:
    def test_same_account_component_redirects(self):
        assert same_account_component("D2-6", "D2", OVERRIDES) is True

    def test_other_component_of_same_account_not_redirected(self):
        assert same_account_component("F2-22", "F2", OVERRIDES) is False

    def test_generic_component_not_redirected(self):
        # 通用组件各册按自己的数据渲染：组件名不以科目编码开头
        assert same_account_component("B1-2", "B1", OVERRIDES) is False

    def test_no_override_not_redirected(self):
        assert same_account_component("D3-4", "D3", OVERRIDES) is False


class TestCompareItems:
    def test_blank_items_ignored(self):
        sub = {"a": (None, None), "b": ("  ", ""), "c": ("", None)}
        assert compare_items(sub, {}) == []

    def test_missing_and_differs(self):
        sub = {"x": ("1", None), "y": ("2", None), "z": ("3", "ok")}
        host = {"y": ("2", None), "z": ("3", "no")}
        out = compare_items(sub, host)
        assert [(d["item_id"], d["state"]) for d in out] == [("x", MISSING_IN_HOST), ("z", DIFFERS)]
        assert out[0]["label"] == "主底稿没有"
        assert out[1]["label"] == "与主底稿不同"

    def test_identical_not_listed(self):
        assert compare_items({"a": ("1", "2")}, {"a": ("1", "2")}) == []

    def test_conclusion_only_counts(self):
        assert [d["item_id"] for d in compare_items({"a": (None, "是")}, {})] == ["a"]

    def test_empty_json_values_are_blank(self):
        """页面打开时自动保存的空明细（``[]`` / ``{}`` / ``null``）不算分叉（和平药房 F1-det-rows 即 ``[]``）。"""
        sub = {"a": ("[]", None), "b": (" {} ", None), "c": ("null", ""), "d": ("[1]", None)}
        assert [d["item_id"] for d in compare_items(sub, {})] == ["d"]


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def first(self):
        return self._rows[0] if self._rows else None

    def all(self):
        return list(self._rows)

    def scalar(self):
        return self._rows[0][0] if self._rows else None


class _FakeDb:
    """按 SQL 特征分派（不按调用序号）。"""

    def __init__(self, *, code, project_id, host_id=None, items=None, versions=None):
        self.code, self.project_id, self.host_id = code, project_id, host_id
        self.items = items or {}
        self.versions = versions or {}
        self.item_queries: list[dict] = []
        self.host_queries = 0

    async def execute(self, stmt, params=None):
        sql = str(stmt)
        params = params or {}
        if "working_paper_content_version" in sql:
            assert "artifact_id IS NOT NULL" in sql, "在线编辑内容只数带文件产物的版本"
            return _Result([(self.versions.get(params["wp"], 0),)])
        if "checklist_responses" in sql:
            self.item_queries.append(dict(params))
            rows = self.items.get(params["wp"], {})
            if "items" in params:
                rows = {k: v for k, v in rows.items() if k in params["items"]}
            return _Result([(k, *v) for k, v in rows.items()])
        if "wi.wp_code = :code" in sql:
            assert params["code"] == mod.account_of_table(self.code)
            self.host_queries += 1
            return _Result([(self.host_id,)] if self.host_id else [])
        if "WHERE wp.id = :wp" in sql:
            return _Result([(self.project_id, self.code)] if self.code else [])
        raise AssertionError(f"未预期的 SQL: {sql}")


@pytest.fixture
def overrides(monkeypatch):
    import app.services.wp_code_override_loader as loader

    monkeypatch.setattr(loader, "load_wp_code_overrides", lambda: OVERRIDES)

    async def fake_first_sheet(db, project_id, wp_code):
        return f"页签{wp_code}"

    monkeypatch.setattr(mod, "_first_sheet", fake_first_sheet)


@pytest.mark.asyncio
class TestResolveAccountHost:
    async def test_missing_workpaper_returns_none(self, overrides):
        assert await resolve_account_host(_FakeDb(code=None, project_id=None), uuid.uuid4()) is None

    async def test_account_main_workpaper_has_no_host(self, overrides):
        info = await resolve_account_host(_FakeDb(code="D2", project_id=uuid.uuid4()), uuid.uuid4())
        assert info.host_wp_id is None and info.blocked is False

    async def test_sub_redirects_when_no_divergence(self, overrides):
        sub_id, host_id = str(uuid.uuid4()), str(uuid.uuid4())
        db = _FakeDb(code="d2-6", project_id=uuid.uuid4(), host_id=host_id,
                     items={sub_id: {"D2-x": ("1", None)}, host_id: {"D2-x": ("1", None)}})
        info = await resolve_account_host(db, uuid.UUID(sub_id))
        assert (info.wp_code, info.host_wp_id, info.host_wp_code) == ("D2-6", host_id, "D2")
        assert info.blocked is False and info.sheet == "页签D2-6" and info.divergent == []
        # 主底稿只取子底稿存过的条目
        assert db.item_queries[1]["items"] == ["D2-x"]

    async def test_sub_blocked_when_divergent(self, overrides):
        sub_id, host_id = str(uuid.uuid4()), str(uuid.uuid4())
        db = _FakeDb(code="D2-6", project_id=uuid.uuid4(), host_id=host_id,
                     items={sub_id: {"D2-a": ("1", None), "D2-b": ("2", None)}, host_id: {"D2-a": ("9", None)}})
        info = await resolve_account_host(db, uuid.UUID(sub_id))
        assert info.blocked is True and info.sheet is None
        assert [(d["item_id"], d["state"]) for d in info.divergent] == [("D2-a", DIFFERS), ("D2-b", MISSING_IN_HOST)]
        assert "2 项数据" in info.message and "D2" in info.message

    async def test_online_content_blocks_redirect(self, overrides):
        """子底稿有带文件产物的内容版本（在线编辑 / 页面物化的文件）⇒ 算一项分叉，不转主底稿，内容留在本底稿。
        计数 SQL 只数有文件产物的版本：版本回溯（rollback）没有文件，不算（四川 D3-1/D3-2）。"""
        sub_id, host_id = str(uuid.uuid4()), str(uuid.uuid4())
        db = _FakeDb(code="D2-6", project_id=uuid.uuid4(), host_id=host_id, versions={sub_id: 7})
        info = await resolve_account_host(db, uuid.UUID(sub_id))
        assert info.blocked is True and info.sheet is None
        assert info.divergent == [{"item_id": mod.ONLINE_CONTENT_ITEM, "state": mod.ONLINE_CONTENT,
                                   "label": "留在本底稿，共 7 个版本"}]

    async def test_host_workpaper_id_resolves_sub_to_host(self, overrides):
        sub_id, host_id = uuid.uuid4(), uuid.uuid4()
        assert await mod.host_workpaper_id(_FakeDb(code="D2-6", project_id=uuid.uuid4(), host_id=str(host_id)),
                                           sub_id) == host_id
        # 主底稿 / 不同组件 / 没有主底稿：原样返回；底稿不存在：None
        assert await mod.host_workpaper_id(_FakeDb(code="D2", project_id=uuid.uuid4()), sub_id) == sub_id
        assert await mod.host_workpaper_id(_FakeDb(code="F2-22", project_id=uuid.uuid4()), sub_id) == sub_id
        assert await mod.host_workpaper_id(_FakeDb(code="D2-6", project_id=uuid.uuid4()), sub_id) == sub_id
        assert await mod.host_workpaper_id(_FakeDb(code=None, project_id=None), sub_id) is None

    async def test_per_sheet_bundle_sub_opens_the_bundle_tab(self, overrides):
        """B60 整册按 ``wpIdMap['B60-1']`` 读写 B60-1 自己的条目与在线编辑文件（安徽 B60-1 有 7 个版本），B60-1 自己的页面
        没有整册 ⇒ 打开 B60-1 转到 B60 并选中整册的 B60-1 页签（``tab``），不比对分叉、不定位页签名；写入方仍拿到
        B60-1 自己（spec trim-review-pending-decisions R1、trim-review-retro-improvements R1）。"""
        assert same_account_component("B60-1", "B60", OVERRIDES) is True
        assert mod.is_per_sheet_bundle("b60-1", OVERRIDES) and not mod.is_per_sheet_bundle("D2-6", OVERRIDES)
        sub_id, host_id = str(uuid.uuid4()), str(uuid.uuid4())
        db = _FakeDb(code="B60-1", project_id=uuid.uuid4(), host_id=host_id,
                     items={sub_id: {"B60-1-hour-budget-rows": ("[1]", None)}}, versions={sub_id: 7})
        info = await resolve_account_host(db, uuid.UUID(sub_id))
        assert (info.wp_code, info.host_wp_id, info.host_wp_code, info.tab) == ("B60-1", host_id, "B60", "B60-1")
        assert (info.blocked, info.divergent, info.sheet) == (False, [], None)
        assert "数据仍存在 B60-1 名下" in info.message
        assert db.item_queries == [] and db.host_queries == 1
        assert await mod.host_workpaper_id(db, uuid.UUID(sub_id)) == uuid.UUID(sub_id)
        assert db.host_queries == 1, "写入方不查主底稿"

    async def test_per_sheet_bundle_sub_without_host_stays(self, overrides):
        info = await resolve_account_host(_FakeDb(code="B60-1", project_id=uuid.uuid4()), uuid.uuid4())
        assert (info.host_wp_id, info.tab, info.blocked) == (None, None, False)

    async def test_ordinary_sub_has_no_tab(self, overrides):
        sub_id, host_id = str(uuid.uuid4()), str(uuid.uuid4())
        db = _FakeDb(code="D2-6", project_id=uuid.uuid4(), host_id=host_id)
        info = await resolve_account_host(db, uuid.UUID(sub_id))
        assert (info.host_wp_id, info.tab) == (host_id, None) and info.sheet == "页签D2-6"

    async def test_no_host_workpaper(self, overrides):
        info = await resolve_account_host(_FakeDb(code="D2-6", project_id=uuid.uuid4()), uuid.uuid4())
        assert info.host_wp_id is None and info.blocked is False

    async def test_other_component_not_resolved(self, overrides):
        db = _FakeDb(code="F2-22", project_id=uuid.uuid4())
        info = await resolve_account_host(db, uuid.uuid4())
        assert info.host_wp_id is None and db.item_queries == []


def _client(monkeypatch, info: HostInfo | None, *, deny: set[str] = frozenset()):
    from app.core.database import get_db
    from app.deps import get_current_user
    from app.routers import wp_account_host as router_mod

    async def fake_authorize(db, user, wp_id):
        if str(wp_id) in deny:
            raise HTTPException(status_code=404, detail="底稿不存在")

    async def fake_resolve(db, wp_id):
        return info

    monkeypatch.setattr(router_mod, "authorize_wp_read", fake_authorize)
    monkeypatch.setattr(router_mod, "resolve_account_host", fake_resolve)
    app = FastAPI()
    app.include_router(router_mod.router)
    app.dependency_overrides[get_db] = lambda: None
    app.dependency_overrides[get_current_user] = lambda: object()
    return TestClient(app)


class TestEndpoint:
    def test_not_found(self, monkeypatch):
        resp = _client(monkeypatch, None).get(f"/api/workpapers/{uuid.uuid4()}/account-host")
        assert resp.status_code == 404

    def test_sub_not_readable_is_rejected(self, monkeypatch):
        wp = str(uuid.uuid4())
        resp = _client(monkeypatch, HostInfo(wp_id=wp, wp_code="D2-6"), deny={wp}).get(
            f"/api/workpapers/{wp}/account-host")
        assert resp.status_code == 404

    def test_redirect_returned(self, monkeypatch):
        wp, host = str(uuid.uuid4()), str(uuid.uuid4())
        info = HostInfo(wp_id=wp, wp_code="D2-6", host_wp_id=host, host_wp_code="D2", sheet="页签")
        body = _client(monkeypatch, info).get(f"/api/workpapers/{wp}/account-host").json()
        assert body["host_wp_id"] == host and body["sheet"] == "页签"

    def test_host_not_readable_drops_redirect(self, monkeypatch):
        wp, host = str(uuid.uuid4()), str(uuid.uuid4())
        info = HostInfo(wp_id=wp, wp_code="D2-6", host_wp_id=host, host_wp_code="D2", sheet="页签")
        body = _client(monkeypatch, info, deny={host}).get(f"/api/workpapers/{wp}/account-host").json()
        assert body["host_wp_id"] is None and body["sheet"] is None
        assert "没有科目主底稿 D2 的查看权限" in body["message"]

    def test_host_not_readable_drops_bundle_tab(self, monkeypatch):
        wp, host = str(uuid.uuid4()), str(uuid.uuid4())

        def info():
            return HostInfo(wp_id=wp, wp_code="B60-1", host_wp_id=host, host_wp_code="B60", tab="B60-1")

        body = _client(monkeypatch, info(), deny={host}).get(f"/api/workpapers/{wp}/account-host").json()
        assert (body["host_wp_id"], body["tab"]) == (None, None)
        ok = _client(monkeypatch, info()).get(f"/api/workpapers/{wp}/account-host").json()
        assert (ok["host_wp_id"], ok["tab"]) == (host, "B60-1")

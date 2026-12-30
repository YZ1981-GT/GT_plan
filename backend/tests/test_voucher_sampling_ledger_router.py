"""抽凭台账路由：鉴权级别、登记、批次号解析、导出响应头（spec voucher-sampling-ledger-evidence 任务 6）。

不连库：台账服务替换成桩，鉴权依赖按路由上登记的那一个覆盖。
"""

from __future__ import annotations

import inspect
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.core.database import get_db
from app.routers import voucher_sampling_ledger as mod

EXPECTED = {
    ("GET", "/api/projects/{project_id}/sampling/ledger"): "readonly",
    ("GET", "/api/projects/{project_id}/sampling/ledger/export"): "readonly",
    ("POST", "/api/projects/{project_id}/sampling/ledger/attachments/match"): "edit",
    ("POST", "/api/projects/{project_id}/sampling/ledger/attachments"): "edit",
    ("POST", "/api/projects/{project_id}/sampling/ledger/attachments/stage"): "edit",
    ("POST", "/api/projects/{project_id}/sampling/ledger/attachments/stage/confirm"): "edit",
    ("POST", "/api/projects/{project_id}/sampling/ledger/attachments/stage/cleanup"): "edit",
    ("POST", "/api/projects/{project_id}/sampling/ledger/recognize"): "edit",
    ("POST", "/api/projects/{project_id}/sampling/ledger/recognize-job"): "edit",
    ("GET", "/api/projects/{project_id}/sampling/ledger/recognize-job"): "readonly",
    ("POST", "/api/projects/{project_id}/sampling/ledger/adopt"): "edit",
    ("POST", "/api/projects/{project_id}/sampling/ledger/opened"): "edit",
    ("POST", "/api/projects/{project_id}/sampling/ledger/rows/delete"): "edit",
    ("POST", "/api/projects/{project_id}/sampling/ledger/drafts/check-note"): "edit",
    ("POST", "/api/projects/{project_id}/sampling/ledger/drafts/check-note/confirm"): "edit",
    ("POST", "/api/projects/{project_id}/sampling/ledger/drafts/sample-summary"): "edit",
    ("POST", "/api/projects/{project_id}/sampling/ledger/drafts/sample-summary/confirm"): "edit",
    ("GET", "/api/projects/{project_id}/sampling/ledger/drafts/sample-summary"): "readonly",
}


def _routes():
    for route in mod.router.routes:
        for method in route.methods:
            yield method, route


def _access_dep(route):
    for dep in route.dependant.dependencies:
        call = dep.call
        if call.__name__ == "dependency" and "min_permission" in inspect.getclosurevars(call).nonlocals:
            return call
    return None


def test_every_route_has_the_planned_permission_level():
    seen = {}
    for method, route in _routes():
        dep = _access_dep(route)
        assert dep is not None, f"{method} {route.path} 没有项目级鉴权"
        seen[(method, route.path)] = inspect.getclosurevars(dep).nonlocals["min_permission"]
    assert seen == EXPECTED


def test_router_is_registered_in_the_workpaper_group():
    src = (mod.__file__.replace("routers\\voucher_sampling_ledger.py", "router_registry\\workpaper.py")
           .replace("routers/voucher_sampling_ledger.py", "router_registry/workpaper.py"))
    text = open(src, encoding="utf-8").read()
    assert "from app.routers.voucher_sampling_ledger import router as voucher_sampling_ledger" in text
    assert "voucher_sampling_batch, voucher_sampling_ledger," in text


def test_batch_ids_parsing():
    a, b = uuid4(), uuid4()
    assert mod._batch_ids(None) == [] and mod._batch_ids(" ") == []
    assert mod._batch_ids(f"{a}, {b},{a}") == [a, b]
    with pytest.raises(HTTPException) as bad:
        mod._batch_ids("x")
    assert bad.value.status_code == 400
    with pytest.raises(HTTPException):
        mod._batch_ids(",".join(str(uuid4()) for _ in range(201)))


class _FakeDb:
    async def execute(self, *_a, **_k):
        return SimpleNamespace(scalar=lambda: "测试项目")


def _client(monkeypatch, ledger):
    app = FastAPI()
    app.include_router(mod.router)
    user = SimpleNamespace(id=uuid4(), role="auditor")
    for _method, route in _routes():
        app.dependency_overrides[_access_dep(route)] = lambda: user
    app.dependency_overrides[get_db] = lambda: _FakeDb()
    calls = []

    async def fake_build(db, project_id, current_user, *, batch_ids):
        calls.append(batch_ids)
        return ledger

    monkeypatch.setattr(mod, "build_ledger", fake_build)
    return TestClient(app), calls


def test_stage_route_turns_a_rejected_zip_into_400(monkeypatch):
    async def boom(*_a, **_k):
        from app.services.voucher_evidence_staging import ZipRejected
        raise ZipRejected("压缩包路径不合法")

    monkeypatch.setattr(mod, "stage_uploads", boom)
    client, _calls = _client(monkeypatch, {})
    resp = client.post(
        f"/api/projects/{uuid4()}/sampling/ledger/attachments/stage",
        files={"files": ("evil.zip", b"PK", "application/zip")},
    )
    assert resp.status_code == 400
    assert "路径" in resp.text


def test_ledger_and_export_pass_batches_and_name_the_file(monkeypatch):
    ledger = {"scope": "batches", "vouchers": [], "summary": {}}
    client, calls = _client(monkeypatch, ledger)
    pid, bid = uuid4(), uuid4()
    assert client.get(f"/api/projects/{pid}/sampling/ledger", params={"batch_ids": str(bid)}).json() == ledger
    resp = client.get(f"/api/projects/{pid}/sampling/ledger/export", params={"batch_ids": str(bid)})
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/vnd.openxmlformats")
    disposition = resp.headers["content-disposition"]
    assert 'filename="sampling_ledger.xlsx"' in disposition and "filename*=UTF-8''" in disposition
    assert resp.content[:2] == b"PK"
    assert calls == [[bid], [bid]]
    assert client.get(f"/api/projects/{pid}/sampling/ledger", params={"batch_ids": "bad"}).status_code == 400


def test_draft_routes_need_a_row_identity_and_pass_the_target(monkeypatch):
    from app.services import voucher_evidence_draft_writes as drafts_mod

    client, _calls = _client(monkeypatch, {})
    seen = []

    async def fake_note(db, project_id, user, target):
        seen.append(target)
        return {"written": False, "field": None, "text": None, "reason": "桩", "disposition": None, "changes": {}}

    async def fake_summary(db, project_id, user, *, wp_id, item_id, batch_ids=None):
        seen.append({"wp_id": wp_id, "item_id": item_id, "batch_ids": batch_ids})
        return {"written": False, "reason": "桩"}

    monkeypatch.setattr(drafts_mod, "draft_check_note", fake_note)
    monkeypatch.setattr(drafts_mod, "draft_sample_summary", fake_summary)
    pid, wp = uuid4(), uuid4()
    base = f"/api/projects/{pid}/sampling/ledger/drafts"
    assert client.post(f"{base}/check-note", json={"wp_id": str(wp)}).status_code == 400
    resp = client.post(f"{base}/check-note", json={"wp_id": str(wp), "line_fp": " fp-1 ", "row_id": ""})
    assert resp.status_code == 200 and resp.json()["reason"] == "桩"
    assert seen[-1] == {"wp_id": str(wp), "entry_id": "", "container": "", "index": 0, "line_fp": "fp-1", "row_id": ""}
    resp = client.post(f"{base}/sample-summary", json={"wp_id": str(wp), "item_id": "D1-sampling-vouching-rows"})
    assert resp.status_code == 200
    assert seen[-1] == {"wp_id": str(wp), "item_id": "D1-sampling-vouching-rows", "batch_ids": None}

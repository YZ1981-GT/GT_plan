"""合并附注明细映射工作台端点鉴权（spec consol-note-mapping-workbench 任务 5 / 6）。

经权限世界（``tests/authz_world.py``）真发请求：判定由生产的 ``require_project_access`` 作出，只替换当前用户、
会话与业务 service（打桩计数：放行恰 1 次、拒绝 0 次）。编制类写端点挂 edit（与既有明细映射路由一致），
查看挂 readonly；模板的列表 / 修改 / 删除只要求登录，可见性与所有者由服务层判定（另有服务层用例）。
"""
from __future__ import annotations

import pytest
import pytest_asyncio

from app.routers import consol_note_mapping_workbench, consol_note_workbench_templates
from app.services import consol_note_workbench_generate as gen_svc
from app.services import consol_note_workbench_template_service as tpl_svc
from app.services import consol_note_workbench_service as wb_svc
from app.services import consol_note_workbench_source as wb_src
from tests.authz_world import TARGET_PROJECT_ID, sqlite_world

PID = TARGET_PROJECT_ID
TID = "77777777-7777-7777-7777-777777777777"
ROUTERS = (consol_note_mapping_workbench.router, consol_note_workbench_templates.router)
SOURCE = {"template_type": "soe", "targets": [{"consol_section_id": "五-5-1", "template_rows": []}], "entities": []}

# (名称, 方法, 路径, 请求体, 级别, 业务桩 (模块, 属性, 返回值))
PROJECT_ENDPOINTS = [
    ("打开工作台", "get", f"/api/projects/{PID}/consol-note-workbench?year=2025&consol_parent=应收账款", None,
     "readonly", (wb_svc, "load_workbench", {"targets": []})),
    ("重算行建议", "post", f"/api/projects/{PID}/consol-note-workbench/row-presets",
     {"year": 2025, "consol_parent": "应收账款"}, "readonly", (wb_svc, "suggest_rows", [])),
    ("按来源生成", "post", f"/api/projects/{PID}/consol-note-workbench/generate-target",
     {"year": 2025, "consol_section_id": "五-1-1"}, "edit",
     (gen_svc, "preview_generate", {"status": "ok"})),
    ("保存草稿", "put", f"/api/projects/{PID}/consol-note-workbench/draft",
     {"year": 2025, "consol_parent": "应收账款", "payload": {}}, "edit", (wb_svc, "save_draft", {"version": 1})),
    ("确认映射", "post", f"/api/projects/{PID}/consol-note-workbench/confirm",
     {"year": 2025, "consol_parent": "应收账款"}, "edit",
     (wb_svc, "confirm_workbench", {"sections": [], "bound_count": 0, "table_mapping_count": 0})),
    ("导出半成品", "get", f"/api/projects/{PID}/consol-note-workbench/export?year=2025&consol_parent=应收账款&kind=prefilled",
     None, "readonly", (wb_svc, "load_workbench", {"targets": [], "entities": []})),
    ("保存为模板", "post", f"/api/projects/{PID}/consol-note-workbench-templates",
     {"year": 2025, "consol_parent": "应收账款", "name": "模板"}, "edit", (tpl_svc, "create_template", {"id": TID})),
]
ALLOWED = {
    "readonly": {"edit_member", "review_member", "readonly_member", "admin_non_member"},
    "edit": {"edit_member", "admin_non_member"},
}
IDENTITIES = ["edit_member", "review_member", "readonly_member", "non_member", "admin_non_member"]


@pytest_asyncio.fixture
async def world(monkeypatch: pytest.MonkeyPatch):
    async with sqlite_world(monkeypatch) as w:
        yield w


@pytest.mark.asyncio
@pytest.mark.parametrize("identity_key", IDENTITIES)
@pytest.mark.parametrize(("name", "method", "path", "body", "level", "business"), PROJECT_ENDPOINTS,
                         ids=[e[0] for e in PROJECT_ENDPOINTS])
async def test_project_endpoint_levels(world, identity_key, name, method, path, body, level, business):
    owner, attr, returns = business
    stub = world.stub(owner, attr, returns=returns)
    world.stub(wb_src, "load_workbench_source", returns=SOURCE)
    identity = await world.identity(identity_key)
    async with world.client(*ROUTERS, user=identity.user) as client:
        resp = await client.request(method.upper(), path, **({"json": body} if body is not None else {}))
    if identity_key in ALLOWED[level]:
        assert resp.status_code == 200, f"{name}：{identity.label} 应放行，实得 {resp.status_code} {resp.text}"
        assert len(stub.calls) == 1, f"{name}：放行后业务应恰调用一次"
    else:
        assert resp.status_code == 403, f"{name}：{identity.label} 应被拦，实得 {resp.status_code}"
        assert stub.calls == [], f"{name}：被拦时不得调用业务"


@pytest.mark.asyncio
@pytest.mark.parametrize(("method", "path", "body", "attr", "returns"), [
    ("get", "/api/consol-note-workbench-templates?consol_parent=应收账款", None, "list_templates", []),
    ("patch", f"/api/consol-note-workbench-templates/{TID}", {"name": "新名"}, "update_template", {"id": TID}),
    ("delete", f"/api/consol-note-workbench-templates/{TID}", None, "delete_template", None),
])
async def test_template_endpoints_require_login(world, method, path, body, attr, returns):
    stub = world.stub(tpl_svc, attr, returns=returns)
    kwargs = {"json": body} if body is not None else {}
    async with world.client(*ROUTERS, user=None) as client:
        anonymous = await client.request(method.upper(), path, **kwargs)
    assert anonymous.status_code == 401 and stub.calls == []
    identity = await world.non_member()   # 不看项目级别：任何登录用户都能调，可见性在服务层
    async with world.client(*ROUTERS, user=identity.user) as client:
        resp = await client.request(method.upper(), path, **kwargs)
    assert resp.status_code == 200 and len(stub.calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("identity_key", IDENTITIES)
async def test_import_requires_edit(world, identity_key):
    from app.services import consol_note_workbench_excel as excel

    world.stub(wb_svc, "load_workbench", returns={"targets": [], "entities": []})
    parse = world.stub(excel, "parse_workbook", returns={"invalid": []}, awaitable=False)
    identity = await world.identity(identity_key)
    async with world.client(*ROUTERS, user=identity.user) as client:
        resp = await client.request(
            "POST", f"/api/projects/{PID}/consol-note-workbench/import?year=2025&consol_parent=应收账款",
            files={"file": ("模板.xlsx", b"x", "application/octet-stream")})
    if identity_key in ALLOWED["edit"]:
        assert resp.status_code == 200 and len(parse.calls) == 1
    else:
        assert resp.status_code == 403 and parse.calls == []

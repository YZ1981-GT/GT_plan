"""附件证据属性端点（真发请求）：鉴权分级、写入后元数据门放行、列表投影。

回归背景（2026-11-30 浏览器实测）：上传一律写 ``metadata_status='incomplete'``、平台没有补齐入口，
调整证据弹窗「关联证据」恒 422 ⇒ 重大 / 高风险调整永远批不了。
"""
from __future__ import annotations

import pytest
import pytest_asyncio

from app.models.attachment_models import Attachment
from app.routers import attachment_evidence_metadata as router_module
from tests.attachment_security_baseline._world import add_attachment, sqlite_attachment_world

ROUTER = router_module.router
BODY = {"source_type": "客户提供", "provider": "【测试】财务部", "obtained_date": "2026-11-20", "is_key_evidence": True}


@pytest_asyncio.fixture
async def world(monkeypatch):
    from app.models.core import Department

    async with sqlite_attachment_world(monkeypatch) as w:
        # 列表端点挂 require_project_access：非成员时会查部门负责人（sys_dept），共用测试世界没建这张表
        await w.db.run_sync(lambda s: Department.__table__.create(s.connection(), checkfirst=True))
        yield w


async def _fresh(world, att: Attachment) -> Attachment:
    await world.db.refresh(att)
    return att


@pytest.mark.parametrize(("identity", "listed", "patched"), [
    ("anonymous", 401, 401), ("non_member", 403, 403), ("readonly", 200, 403), ("review", 200, 403),
    ("edit", 200, 200), ("admin", 200, 200), ("archived_edit", 200, 423),
])
async def test_permissions(world, identity, listed, patched):
    att = await add_attachment(world, world.target)
    factories = {
        "anonymous": None,
        "non_member": world.non_member, "readonly": lambda: world.member("readonly", "readonly"),
        "review": lambda: world.member("review", "qc"), "edit": lambda: world.member("edit", "auditor"),
        "admin": world.admin_non_member, "archived_edit": world.archived_edit_member,
    }
    factory = factories[identity]
    user = (await factory()).user if factory else None
    async with world.client(ROUTER, user=user) as client:
        got = await client.get(f"/api/projects/{world.target.id}/attachment-evidence-metadata")
        put = await client.patch(f"/api/attachments/{att.id}/evidence-metadata", json=BODY)
    assert (got.status_code, put.status_code) == (listed, patched), (got.text, put.text)
    row = await _fresh(world, att)
    assert (row.metadata_status == "complete") == (patched == 200)


async def test_complete_metadata_passes_ref_gate_and_lists(world):
    att = await add_attachment(world, world.target)
    user = (await world.member("edit", "auditor")).user
    async with world.client(ROUTER, user=user) as client:
        resp = await client.patch(f"/api/attachments/{att.id}/evidence-metadata", json=BODY)
        listed = await client.get(f"/api/projects/{world.target.id}/attachment-evidence-metadata")
    assert resp.status_code == 200, resp.text
    assert resp.json()["metadata_status"] == "complete"
    # 元数据门只认这两列（门禁本身走原生 SQL + str(uuid)，SQLite 存 32 位十六进制恒查不到 ⇒ 门禁在真 PG 上验）
    row = await _fresh(world, att)
    assert (row.metadata_status, row.metadata_missing) == ("complete", None)
    item = next(i for i in listed.json()["items"] if i["id"] == str(att.id))
    assert (item["source_type"], item["provider"], item["obtained_date"], item["is_key_evidence"]) == (
        "客户提供", "【测试】财务部", "2026-11-20", True,
    )
    assert listed.json()["source_type_options"] == ["客户提供", "第三方获取", "自行编制"]


async def test_invalid_value_is_422_in_chinese_and_unchanged(world):
    att = await add_attachment(world, world.target)
    user = (await world.member("edit", "auditor")).user
    async with world.client(ROUTER, user=user) as client:
        resp = await client.patch(f"/api/attachments/{att.id}/evidence-metadata", json={**BODY, "source_type": "随便"})
    assert resp.status_code == 422
    assert "来源只能是" in resp.text
    row = await _fresh(world, att)
    assert (row.metadata_status, row.source_type) == ("incomplete", None)

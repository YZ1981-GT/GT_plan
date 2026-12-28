"""高级查询回写退役后的隔离守卫（PG）。

三个回写端点（writeback-preview / writeback-confirm / cell-writeback）已退役为 410 桩，写入方 snapshot_writer 族
已删除（2026-12-28）。这里验证：退役端点不解析地址、不读写他项目底稿（底稿行指纹前后一致），cell-writeback 不改
真实项目（能力 ``tb_detail``）的试算行，退役桩不消费请求体。

请求经 httpx ASGI 真发到生产注册的 custom_query / custom_query_writeback router，只替换 ``get_current_user``（系统 admin）
与 ``get_db``（真库回滚事务会话）。真实项目只读。
"""
from __future__ import annotations

import uuid

import fakeredis
import fakeredis.aioredis
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

import app.core.redis as core_redis
from app.core.database import get_db
from app.deps import get_current_user
from app.models.base import UserRole
from app.models.core import User
from app.routers import custom_query, custom_query_writeback
from app.services.custom_query.addressing_service import AddressingService, ResolvedTarget
from tests.advanced_query_linkage.project_picks import Pick
from tests.authz_world import build_app

pytestmark = pytest.mark.pg_only
CQ = "/api/custom-query"
_WP_FINGERPRINT = "SELECT md5(row_to_json(w)::text) FROM working_paper w WHERE w.id = :id"
_TB_FINGERPRINT = (
    "SELECT count(*), md5(string_agg(id::text || ':' || coalesce(audited_amount::text, '') || ':' || "
    "coalesce(updated_at::text, ''), ',' ORDER BY id)) FROM trial_balance WHERE project_id = :pid"
)


async def _foreign_workpaper(gold, request_project: Pick) -> tuple[uuid.UUID, str]:
    """活项目里 updated_at 最早的一张已提交底稿（不属于请求项目）。"""
    rows = await gold.rows(
        "SELECT w.id, coalesce(i.wp_code, '') FROM working_paper w JOIN projects p ON p.id = w.project_id "
        "LEFT JOIN wp_index i ON i.id = w.wp_index_id "
        "WHERE NOT p.is_deleted AND NOT w.is_deleted AND w.project_id <> :request "
        "ORDER BY w.updated_at ASC NULLS LAST, w.id LIMIT 1",
        request=request_project.id,
    )
    assert rows, "前置：活项目里应有已提交底稿"
    return rows[0][0], rows[0][1]


@pytest_asyncio.fixture
async def client(pg_rollback_session, monkeypatch):
    redis = fakeredis.aioredis.FakeRedis(server=fakeredis.FakeServer(), decode_responses=True)
    monkeypatch.setattr(core_redis, "redis_client", redis)
    monkeypatch.setattr(core_redis, "_redis_client", redis)
    api = build_app(custom_query.router, custom_query_writeback.router)
    admin = User(id=uuid.uuid4(), username="aql-b4-admin", email="aql-b4@test.invalid", hashed_password="x",
                 role=UserRole.admin, is_active=True)

    async def _db():
        yield pg_rollback_session

    async def _user() -> User:
        return admin

    api.dependency_overrides[get_db] = _db
    api.dependency_overrides[get_current_user] = _user
    async with AsyncClient(transport=ASGITransport(app=api), base_url="http://aql-b4") as http:
        yield http
    await redis.aclose()


# ─── 回写预览门（R4.5；变异 #21）──────────────────────────────────────────────


@pytest_asyncio.fixture
async def gate_spies(monkeypatch) -> dict[str, list]:
    """在类上替换预览门的下一层（地址解析恒能解析），观测预览门有没有放行：他项目目标不该走到这一步。

    地址解析恒返回 found=True：没有归属核对时目标就会被当成「可定位」放进确认——不靠「地址恰好解析不到」碰巧挡住。
    """
    seen: dict[str, list] = {"resolved": []}

    async def _resolve_spy(self, raw, *, project_id=None, db=None, timeout_s=5.0):
        seen["resolved"].append(raw)
        return ResolvedTarget(raw=raw, found=True, addr_id=f"ADDR/{raw}")

    monkeypatch.setattr(AddressingService, "resolve_target", _resolve_spy)
    return seen


def _other_project_target(request_project: Pick, wp_id: uuid.UUID, wp_code: str) -> dict:
    return {"project_id": str(request_project.id), "targets": [{
        "module": "workpaper", "wp_id": str(wp_id), "wp_code": wp_code or "C1-1", "sheet_name": "审定表",
        "cell_ref": "B7", "new_value": 1,
    }]}


async def test_preview_endpoint_is_retired_without_touching_targets(client, gold, gate_spies,
                                                                   writable_project) -> None:
    wp_id, wp_code = await _foreign_workpaper(gold, writable_project)
    before = await gold.scalar(_WP_FINGERPRINT, id=wp_id)
    response = await client.post(f"{CQ}/writeback-preview",
                                 json=_other_project_target(writable_project, wp_id, wp_code))
    assert response.status_code == 410, response.text[:800]
    assert response.json()["detail"]["error_code"] == "ADVANCED_QUERY_WRITEBACK_RETIRED"
    assert gate_spies == {"resolved": []}
    assert await gold.scalar(_WP_FINGERPRINT, id=wp_id) == before


async def test_confirm_endpoint_is_retired_without_writing(client, gold, gate_spies, writable_project) -> None:
    wp_id, wp_code = await _foreign_workpaper(gold, writable_project)
    before = await gold.scalar(_WP_FINGERPRINT, id=wp_id)
    response = await client.post(f"{CQ}/writeback-confirm",
                                 json=_other_project_target(writable_project, wp_id, wp_code))
    assert response.status_code == 410, response.text[:800]
    assert response.json()["detail"]["error_code"] == "ADVANCED_QUERY_WRITEBACK_RETIRED"
    assert gate_spies == {"resolved": []}
    assert await gold.scalar(_WP_FINGERPRINT, id=wp_id) == before


# ─── 写入收窄（R4.1）：module=tb 422，试算行不变 ─────────────────────────────


async def test_cell_writeback_endpoint_is_retired_and_trial_balance_rows_unchanged(client, gold, picks) -> None:
    project = await picks.resolve("tb_detail")
    before = await gold.rows(_TB_FINGERPRINT, pid=project.id)
    assert before[0][0] > 0 and before[0][1], f"前置：{project} 有试算行（否则指纹前后一致是空转）"
    response = await client.post(f"{CQ}/cell-writeback", json={"malformed": True})
    assert response.status_code == 410, response.text[:800]
    assert response.json()["detail"]["error_code"] == "ADVANCED_QUERY_WRITEBACK_RETIRED"
    assert await gold.rows(_TB_FINGERPRINT, pid=project.id) == before


# ─── 退役桩不消费请求体 ────────────────────────────────────────────────────────


async def test_retired_confirm_ignores_large_or_invalid_payload(client) -> None:
    response = await client.post(f"{CQ}/writeback-confirm", json={
        "project_id": "not-a-uuid",
        "targets": [{"unexpected": "value"}] * 10_001,
    })
    assert response.status_code == 410, response.text[:800]
    assert response.json()["detail"]["error_code"] == "ADVANCED_QUERY_WRITEBACK_RETIRED"

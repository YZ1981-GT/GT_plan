"""知识库页无项目对话的会话插入回归。

页面修复后发出的请求体是 ``global_knowledge`` / ``global-knowledge`` /
``project_id_assertion=null``。``ChatRunService.create_run`` 必须能插入
session 与 run，且 ``project_id`` 为空时 ``host_type`` 是 ``global_knowledge``。

``knowledge_folder`` + 空项目仍被 ``ck_ai_chat_session_project_required`` 拒绝，
不放宽约束。夹具是回滚事务，不在共享库留下测试行。
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from app.models.ai_models import AIChatRun, AIChatSession
from app.services.ai_chat.access import ResourceAccessResolver
from app.services.ai_chat.contracts import GLOBAL_KNOWLEDGE_HOST_ID, HostType
from app.services.ai_chat.persistence import upsert_session
from app.services.ai_chat.run_contract import ChatRunRequest
from app.services.ai_chat.run_service import ChatRunService

from tests.dsh_agent_panel._fixtures import IS_PG, AccessFixture, run_with_fixture

pytestmark = pytest.mark.skipif(not IS_PG, reason="need PostgreSQL (session CHECK)")

# 与 usePlatformAiChat.sendMessageNewApi 在知识库页无项目时发出的 host 字段一致。
_PAGE_QUERY = "应收账款坏账风险复核要点有哪些"


def test_knowledge_page_without_project_creates_global_session():
    """修复后的知识库页请求能建 run；空项目的文件夹宿主仍被拒绝。"""

    async def body(fx: AccessFixture, _sql: list[str]) -> dict:
        db = fx.session
        user = fx.actor("manager").user
        rejected = None
        try:
            async with db.begin_nested():
                await upsert_session(
                    db,
                    user_id=user.id,
                    project_id=None,
                    audit_year=None,
                    host_type=HostType.knowledge_folder,
                    host_id=str(uuid.uuid4()),
                )
                await db.flush()
        except IntegrityError as exc:
            rejected = str(exc.orig)

        request = ChatRunRequest.model_validate(
            {
                "host": {
                    "type": "global_knowledge",
                    "id": GLOBAL_KNOWLEDGE_HOST_ID,
                    "project_id_assertion": None,
                    "year_assertion": None,
                },
                "query": _PAGE_QUERY,
                "idempotency_key": str(uuid.uuid4()),
            }
        )
        creation = await ChatRunService(
            db, access=ResourceAccessResolver(db, responder=fx.responder)
        ).create_run(user, request)
        session = (
            await db.execute(
                sa.select(AIChatSession).where(AIChatSession.id == creation.session_id)
            )
        ).scalar_one()
        run = (
            await db.execute(sa.select(AIChatRun).where(AIChatRun.id == creation.run_id))
        ).scalar_one()
        return {
            "rejected": rejected,
            "session_project_id": session.project_id,
            "session_host_type": session.host_type,
            "session_host_id": session.host_id,
            "run_project_id": run.project_id,
            "run_host_type": run.host_type,
            "run_host_id": run.host_id,
        }

    got = run_with_fixture(body)
    assert got["rejected"], "空项目的 knowledge_folder 会话竟被接受"
    assert "ck_ai_chat_session_project_required" in got["rejected"]
    assert got["session_project_id"] is None
    assert got["run_project_id"] is None
    assert got["session_host_type"] == HostType.global_knowledge.value
    assert got["run_host_type"] == HostType.global_knowledge.value
    assert got["session_host_id"] == GLOBAL_KNOWLEDGE_HOST_ID
    assert got["run_host_id"] == GLOBAL_KNOWLEDGE_HOST_ID

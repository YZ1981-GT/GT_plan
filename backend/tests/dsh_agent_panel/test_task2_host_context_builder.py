"""ContextBuilder 只接受已授权宿主（从 test_task2_host_context 拆出，守行数门）。"""
from __future__ import annotations

from app.services.ai_chat.contracts import HostType
from app.services.ai_chat.host_context import (
    GLOBAL_KNOWLEDGE_LABEL,
    AuthorizedHostContext,
)
from app.services.doc_ai_context_builder import ContextBuilder
from ._fixtures import (
    FIXTURE_AUDIT_YEAR,
    AccessFixture,
    run_with_fixture,
)
from app.services.ai_chat.contracts import GLOBAL_KNOWLEDGE_HOST_ID

# ===========================================================================
# Req 3.6 — ContextBuilder 只接受 AuthorizedHostContext
# ===========================================================================

class TestContextBuilderConsumesAuthorizedHost:
    """**Validates: Requirements 3.6**"""

    def test_build_signature_rejects_untrusted_scalars(self):
        """``build`` 不再接受 doc_type/doc_id/project_id 自由字符串（Req 3.6）。"""
        import inspect

        params = inspect.signature(ContextBuilder.build).parameters
        assert "host" in params, "build 必须接受已授权 HostContext"
        for legacy in ("doc_type", "doc_id", "project_id", "year"):
            assert legacy not in params, (
                f"build 仍接受未经验证的 {legacy} —— 会再次自行猜测资源类型"
            )

    def test_workpaper_content_is_bound_to_authoritative_project(self):
        """底稿正文查询绑定权威 project_id：跨项目宿主拼装拿不到别的项目的正文。"""

        async def scenario(fx: AccessFixture, _sql):
            builder = ContextBuilder(fx.session)
            # 手工拼一个"project 与底稿不匹配"的上下文（模拟绕过 resolver 的调用方）
            forged = AuthorizedHostContext(
                principal_id=fx.actor("manager").id,
                project_id=fx.project_b.id,
                year=FIXTURE_AUDIT_YEAR,
                resource_type=HostType.workpaper,
                resource_id=str(fx.wp_d_file.id),  # 实际属于 project_a
                display_label="x",
                permission_binding="x",
            )
            content = await builder._get_doc_content(forged)
            assert content == "", "底稿正文查询未绑定 project_id（跨项目可读）"

            real = AuthorizedHostContext(
                principal_id=fx.actor("manager").id,
                project_id=fx.project_a.id,
                year=FIXTURE_AUDIT_YEAR,
                resource_type=HostType.workpaper,
                resource_id=str(fx.wp_d_file.id),
                display_label="x",
                permission_binding="x",
            )
            assert await builder._get_doc_content(real) != "", (
                "同一底稿在正确项目下也读不到内容（上面的空值断言失去意义）"
            )

        run_with_fixture(scenario)

    def test_global_mode_skips_project_scoped_retrieval(self):
        """受限全局知识模式：不做项目级语义检索、不生成项目摘要（不猜测最近项目）。"""

        async def scenario(fx: AccessFixture, _sql):
            builder = ContextBuilder(fx.session)
            semantic_calls: list[dict] = []

            async def spy_semantic(**kwargs):
                semantic_calls.append(kwargs)
                return []

            from unittest.mock import patch

            with patch.object(
                builder._knowledge_svc, "semantic_search", spy_semantic
            ):
                ctx = await builder.build(
                    host=AuthorizedHostContext(
                        principal_id=fx.actor("manager").id,
                        project_id=None,
                        year=None,
                        resource_type=HostType.global_knowledge,
                        resource_id=GLOBAL_KNOWLEDGE_HOST_ID,
                        display_label=GLOBAL_KNOWLEDGE_LABEL,
                        permission_binding="global:knowledge_readonly",
                    ),
                    query="什么是审计抽样？",
                    user=fx.actor("manager").user,
                )
            assert semantic_calls == [], (
                f"全局模式竟发起了项目级语义检索: {semantic_calls}"
            )
            assert ctx.project_summary == "", "全局模式竟生成了项目摘要"
            assert ctx.doc_excerpt == ""

            # 反向对照：有项目绑定时确实会检索（证明上面的空断言不是恒真）
            with patch.object(
                builder._knowledge_svc, "semantic_search", spy_semantic
            ):
                ctx2 = await builder.build(
                    host=AuthorizedHostContext(
                        principal_id=fx.actor("manager").id,
                        project_id=fx.project_a.id,
                        year=FIXTURE_AUDIT_YEAR,
                        resource_type=HostType.note,
                        resource_id=str(fx.note_a.id),
                        display_label="x",
                        permission_binding="x",
                    ),
                    query="什么是审计抽样？",
                    user=fx.actor("manager").user,
                )
            assert len(semantic_calls) == 1
            assert semantic_calls[0]["project_id"] == fx.project_a.id
            assert ctx2.project_summary, "项目宿主未生成项目摘要"
            assert fx.note_a.section_title in ctx2.doc_excerpt

        run_with_fixture(scenario)

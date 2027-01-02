"""对话上下文：追问补全、相邻块合并、编号渲染、预算回收、引用字段。

spec knowledge-retrieval-quality 任务 7（R2.3、R4.1–R4.5）。不连共享库。
"""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.services._zh_tokenize import query_terms
from app.models.ai_models import ChatEngineName
from app.services.ai_chat.context_budget import ContextBudgetPolicy
from app.services.ai_chat.context_plan import (
    _citation_payload,
    build_context_plan,
    knowledge_slot_budget,
)
from app.services.ai_chat.engine import AuthorizedChatRunRequest
from app.services.ai_chat.knowledge_render import (
    hit_header,
    merge_adjacent_hits,
    render_knowledge_block,
)
from app.services.ai_chat.native_engine import NATIVE_SYSTEM_POLICY, build_native_messages
from app.services.ai_chat.note_service import knowledge_jump_route
from app.services.ai_chat.retrieval_query import (
    compose_retrieval_query,
    is_follow_up,
    knowledge_scope_ids,
    load_retrieval_query,
    select_previous_user_texts,
)
from app.services.ai_chat.review_mode import SystemMessageAssembler
from app.services.ai_chat.run_contract import CAPABILITIES_BY_ENGINE
from app.services.doc_ai_context_builder import (
    ChatContext,
    Citation,
    ContextBuilder,
    SearchHit,
)
from app.services.knowledge_chunking import split_header

_TODAY = date(2026, 6, 1)
_LONG_QUESTION = "银行存款函证的回函差异应当如何追查到明细账和调整分录"


def _hit(
    source: str,
    index: int,
    content: str,
    *,
    score: float = 1.0,
    name: str = "文档",
) -> SearchHit:
    return SearchHit(
        source_type="knowledge_doc",
        source_id=source,
        content=content,
        score=score,
        chunk_index=index,
        source_name=name,
    )


class TestFollowUp:
    def test_prefix_question_is_follow_up(self):
        assert is_follow_up("那分摊方面呢？")

    def test_short_query_is_follow_up(self):
        short = "坏账"
        assert len(query_terms(short)) <= 2
        assert is_follow_up(short)

    def test_marker_is_follow_up(self):
        assert is_follow_up("请结合上述差异说明是否需要追溯调整")

    def test_ordinary_question_is_not_follow_up(self):
        assert len(query_terms(_LONG_QUESTION)) > 2
        assert not _LONG_QUESTION.startswith(("那", "它", "这", "其", "该", "还有", "另外", "继续", "具体", "再"))
        assert not any(marker in _LONG_QUESTION for marker in ("上述", "刚才", "前面", "上面", "以上"))
        assert not is_follow_up(_LONG_QUESTION)

    def test_compose_uses_latest_previous_and_truncates_to_300(self):
        previous = "存货" * 200
        current = "那分摊方面呢？"
        composed = compose_retrieval_query(current, ["更早的问题", previous])
        assert len(composed) == 300
        assert composed.startswith("存货")
        assert compose_retrieval_query(_LONG_QUESTION, [previous]) == _LONG_QUESTION

    def test_no_previous_keeps_current_text(self):
        assert compose_retrieval_query("那分摊方面呢？", []) == "那分摊方面呢？"

    def test_select_previous_skips_current_run_and_non_user(self):
        entries = [
            SimpleNamespace(role="user", status="completed", run_id="old", content="上一问关于存货"),
            SimpleNamespace(role="assistant", status="completed", run_id="old", content="回答"),
            SimpleNamespace(role="user", status="draft", run_id="old", content="草稿不算"),
            SimpleNamespace(role="user", status="completed", run_id="current", content="那分摊方面呢？"),
        ]
        assert select_previous_user_texts(entries, current_run_id="current") == ["上一问关于存货"]

    @pytest.mark.asyncio
    async def test_history_failure_returns_original_query(self):
        request = SimpleNamespace(query="那分摊方面呢？", session_id=uuid4(), run_id=uuid4())
        with patch(
            "app.services.ai_chat.persistence.load_recent_history",
            new=AsyncMock(side_effect=RuntimeError("db down")),
        ):
            assert await load_retrieval_query(object(), request) == "那分摊方面呢？"


class TestMergeAndRender:
    def test_adjacent_chunks_merge_and_gap_or_other_doc_does_not(self):
        body0 = "甲" * 20
        body1 = "甲" * 10 + "乙" * 10
        first = _hit("a", 0, f"〔一级 › 二级〕\n{body0}", score=0.9)
        second = _hit("a", 1, f"〔一级 › 二级〕\n{body1}", score=0.4)
        third = _hit("a", 2, "〔三级〕\n丙丙丙丙丙丙丙丙", score=0.2)
        other = _hit("b", 1, "另一篇文档的正文", score=0.8, name="另一篇")

        merged = merge_adjacent_hits([first, second])
        assert len(merged) == 1
        assert merged[0].chunk_index == 0
        assert merged[0].content.count("〔") == 1
        assert merged[0].content.count("甲") == 20
        assert "乙" * 10 in merged[0].content

        assert len(merge_adjacent_hits([first, third])) == 2
        mixed = merge_adjacent_hits([first, other, second])
        assert [hit.source_id for hit in mixed] == ["a", "b"]
        assert mixed[0].content.count("甲") == 20

    def test_position_overlap_drops_the_covered_prefix(self):
        first = _hit("a", 0, "〔甲〕\n0123456789")
        second = _hit("a", 1, "〔甲〕\n56789ABCDE")
        first.span_start, first.span_end = 0, 10
        second.span_start, second.span_end = 5, 15
        merged = merge_adjacent_hits([first, second])
        assert len(merged) == 1
        assert merged[0].content.endswith("ABCDE")
        assert "56789ABCDE" not in merged[0].content

    def test_header_carries_number_path_authority_and_expiry(self):
        hit = SearchHit(
            source_type="knowledge_doc",
            source_id="1",
            content="〔存货 › 跌价〕\n正文不要重复路径",
            score=1.0,
            chunk_index=0,
            source_name="准则文档",
            heading_path="存货 › 跌价",
            doc_meta={
                "authority_level": "standard",
                "effective_on": "2024-01-01",
                "expired_on": "2000-01-01",
            },
        )
        text = render_knowledge_block([hit], today=_TODAY)
        assert text.startswith("【资料1】准则文档 › 存货 › 跌价（准则｜2024-01-01｜已失效）")
        assert "〔" not in text
        assert "正文不要重复路径" in text

        fresh = SearchHit(
            source_type="knowledge_doc",
            source_id="2",
            content="仍有效的正文",
            score=1.0,
            chunk_index=0,
            source_name="所内手册",
            doc_meta={"authority_level": "internal", "expired_on": "2099-01-01"},
        )
        assert "已失效" not in hit_header(fresh, 1, today=_TODAY)
        assert hit_header(fresh, 1, today=_TODAY) == "【资料1】所内手册（所内资料）"

    def test_assembler_uses_numbered_block_legacy_path_does_not(self):
        hit = _hit("a", 0, "〔存货〕\n知识片段", name="准则文档")
        assembled = SystemMessageAssembler().assemble(knowledge_hits=[hit])
        assert "【资料1】准则文档 › 存货" in assembled
        assert "〔存货〕" not in assembled

        legacy = build_native_messages(
            query="问",
            context=SimpleNamespace(project_summary="", doc_excerpt="", knowledge_hits=[hit]),
        )
        assert "【准则文档】" in legacy[0]["content"]
        assert "【资料1】" not in legacy[0]["content"]


class TestBudgetAndCitation:
    def test_unused_slots_enlarge_knowledge_budget_without_raising_the_total(self):
        policy = ContextBudgetPolicy(total_budget=8000, review_mode=False)
        allocation = policy.allocate()
        nominal = allocation.knowledge
        used = 400
        budget = knowledge_slot_budget(
            knowledge_allocation=nominal,
            relation_budget=0,
            total_budget=policy.total_budget,
            total_used=used,
        )
        assert budget > nominal
        assert budget <= policy.total_budget - used
        assert budget <= policy.total_budget

    def test_citation_payload_fields_and_chunk_is_optional(self):
        assert knowledge_jump_route(folder_id="f1", doc_id="d1") == "/knowledge?folder_id=f1&doc_id=d1"
        assert "chunk" not in knowledge_jump_route(doc_id="d1")

        builder = ContextBuilder(MagicMock())
        hits = [
            SearchHit(
                source_type="knowledge_doc",
                source_id="d1",
                content="〔存货 › 跌价〕\n片段",
                score=0.9,
                chunk_index=3,
                source_name="准则文档",
                heading_path="存货 › 跌价",
                doc_meta={"authority_level": "standard", "effective_on": "2024-01-01"},
            ),
            SearchHit(
                source_type="knowledge_doc",
                source_id="d1",
                content="另一段",
                score=0.5,
                chunk_index=9,
                source_name="准则文档",
            ),
        ]
        citations = builder._build_citations(hits)
        assert [item.number for item in citations] == [1, 2]
        payload = _citation_payload(citations[0])
        assert payload["number"] == 1
        assert payload["heading_path"] == "存货 › 跌价"
        assert payload["authority_level"] == "standard"
        assert payload["authority_label"] == "准则"
        assert payload["jump_route"] == "/knowledge?doc_id=d1&chunk=3"

        bare = Citation(
            source_type="knowledge_doc",
            source_id="d1",
            source_name="准则文档",
            paragraph_index=None,
        )
        assert _citation_payload(bare)["jump_route"] == "/knowledge?doc_id=d1"
        assert _citation_payload(bare)["authority_label"] is None

    def test_policy_mentions_numbered_sources_and_missing_coverage(self):
        assert "资料n" in NATIVE_SYSTEM_POLICY
        assert "提供的资料中没有相关内容" in NATIVE_SYSTEM_POLICY
        assert "不编造依据与条款号" in NATIVE_SYSTEM_POLICY
        assert "外部观点标明是观点" in NATIVE_SYSTEM_POLICY
        assert "已失效资料提示已失效" in NATIVE_SYSTEM_POLICY


def _request(query: str) -> AuthorizedChatRunRequest:
    host = SimpleNamespace(
        principal_id=uuid4(),
        project_id=uuid4(),
        year=2025,
        resource_type=SimpleNamespace(value="workpaper"),
        resource_id=str(uuid4()),
        display_label="E1",
        project_tools_enabled=True,
    )
    return AuthorizedChatRunRequest(
        run_id=uuid4(),
        session_id=uuid4(),
        request_id=uuid4(),
        host=host,
        query=query,
        engine=ChatEngineName.native,
        capabilities=CAPABILITIES_BY_ENGINE[ChatEngineName.native],
        assistant_message_id=uuid4(),
        principal=SimpleNamespace(id=host.principal_id),
    )


def _quiet_dependencies():
    return (
        patch("app.services.ai_chat.context_plan.load_retrieval_query", new=AsyncMock(return_value="上一问\n那分摊方面呢？")),
        patch("app.services.ai_chat.context_plan.build_audit_relation_context", new=AsyncMock(return_value=[])),
        patch("app.services.ai_chat.context_plan.resolve_review_mode", new=AsyncMock(return_value=None)),
        patch("app.services.ai_chat.context_plan.load_mention_context", new=AsyncMock(return_value=[])),
        patch("app.services.ai_chat.context_plan.AttachmentService.validate_for_run", new=AsyncMock(return_value=[])),
        patch(
            "app.services.ai_chat.context_plan.AiRunResourceService.load_project_attachment_context",
            new=AsyncMock(return_value=[]),
        ),
    )


class TestWiring:
    @pytest.mark.asyncio
    async def test_build_searches_retrieval_query_and_keeps_host_text(self):
        builder = ContextBuilder(MagicMock())
        seen: dict[str, str] = {}

        async def search(**kwargs):
            seen["query"] = kwargs["query"]
            return []

        builder._get_doc_content = AsyncMock(return_value="宿主正文")
        builder._get_project_summary = AsyncMock(return_value="")
        builder._search_related_knowledge = search
        context = await builder.build(
            host=SimpleNamespace(project_id=uuid4()),
            query="原始问题",
            user=object(),
            retrieval_query="上一问\n那分摊方面呢？",
            enforce_budget=False,
        )
        assert seen["query"] == "上一问\n那分摊方面呢？"
        assert context.doc_excerpt == "宿主正文"

    @pytest.mark.asyncio
    async def test_search_merges_adjacent_hits_and_keeps_doc_meta(self):
        builder = ContextBuilder(MagicMock())
        builder._kernel_search = AsyncMock(return_value=[
            {
                "source_type": "knowledge_doc",
                "source_id": "doc-1",
                "content": "〔甲〕\n" + "甲" * 20,
                "score": 0.9,
                "chunk_index": 0,
                "document_name": "文档",
                "doc_meta": {"authority_level": "law"},
            },
            {
                "source_type": "knowledge_doc",
                "source_id": "doc-1",
                "content": "〔甲〕\n" + "甲" * 10 + "乙" * 10,
                "score": 0.8,
                "chunk_index": 1,
                "document_name": "文档",
            },
        ])
        builder._filter_hits_by_permission = AsyncMock(side_effect=lambda hits, user: hits)
        hits = await builder._search_related_knowledge(
            project_id=uuid4(), query="存货", user=object(),
        )
        assert len(hits) == 1
        assert hits[0].heading_path == "甲"
        assert hits[0].doc_meta == {"authority_level": "law"}
        _path, body = split_header(hits[0].content)
        assert body.count("甲") == 20

    @pytest.mark.asyncio
    async def test_plan_passes_retrieval_query_and_recycles_budget(self):
        seen: dict[str, object] = {}

        class _Builder:
            token_budget = 8000

            async def build(self, *, host, query, user, enforce_budget=True, retrieval_query=None):
                seen["query"] = query
                seen["retrieval_query"] = retrieval_query
                seen["enforce_budget"] = enforce_budget
                return ChatContext(
                    doc_excerpt="",
                    project_summary="",
                    knowledge_hits=[_hit("a", 0, "知识片段", name="准则文档")],
                    citations=[],
                    token_estimate=1,
                )

            def build_citations(self, hits):
                return ContextBuilder._build_citations(self, hits)

        captured: dict[str, int] = {}
        real_budget = knowledge_slot_budget

        def spy(**kwargs):
            captured["budget"] = real_budget(**kwargs)
            captured["remaining"] = kwargs["total_budget"] - kwargs["total_used"]
            captured["nominal"] = kwargs["knowledge_allocation"] - kwargs["relation_budget"]
            return captured["budget"]

        patches = _quiet_dependencies()
        with patches[0], patches[1], patches[2], patches[3], patches[4], patches[5], patch(
            "app.services.ai_chat.context_plan.knowledge_slot_budget", spy,
        ):
            plan = await build_context_plan(MagicMock(), request=_request("那分摊方面呢？"), context_builder=_Builder())

        assert seen["query"] == "那分摊方面呢？"
        assert seen["retrieval_query"] == "上一问\n那分摊方面呢？"
        assert seen["enforce_budget"] is False
        assert captured["budget"] > captured["nominal"]
        assert captured["budget"] <= captured["remaining"]
        assert "【资料1】" in plan.system_message
        assert plan.agent_prompt("那分摊方面呢？").endswith("那分摊方面呢？")


@given(st.text(max_size=80), st.lists(st.text(max_size=120), max_size=3))
@settings(max_examples=5)
def test_compose_stays_within_300_when_it_is_a_follow_up(query, previous):
    composed = compose_retrieval_query(query, previous)
    if is_follow_up(query) and any((item or "").strip() for item in previous):
        assert len(composed) <= 300
    else:
        assert composed == (query or "")


@given(
    st.integers(min_value=0, max_value=12),
    st.integers(min_value=0, max_value=12),
    st.booleans(),
)
@settings(max_examples=5)
def test_merge_only_same_source_consecutive_indexes(left, right, same_source):
    first = _hit("a", left, "甲" * 12)
    second = _hit("a" if same_source else "b", right, "乙" * 12)
    merged = merge_adjacent_hits([first, second])
    should_merge = same_source and abs(left - right) == 1
    assert (len(merged) == 1) is should_merge


class TestKnowledgeScope:
    def test_only_global_host_keeps_folder_and_doc_mentions(self):
        folder = "33333333-3333-4333-8333-333333333333"
        doc = "55555555-5555-4555-8555-555555555555"
        mentions = (
            ("knowledge_folder", folder),
            SimpleNamespace(type="knowledge_doc", id=doc),
            ("workpaper", "not-a-scope"),
            ("knowledge_folder", folder),
        )
        assert knowledge_scope_ids("global_knowledge", mentions) == (folder, doc)
        assert knowledge_scope_ids("workpaper", mentions) == ()
        assert knowledge_scope_ids("global_knowledge", ()) == ()

    @pytest.mark.asyncio
    async def test_restrict_is_passed_to_the_main_search_and_not_widened(self):
        builder = ContextBuilder(MagicMock())
        seen: list[dict] = []

        async def kernel(**kwargs):
            seen.append(kwargs)
            return [{
                "source_type": "knowledge_doc",
                "source_id": "doc-1",
                "content": "范围内",
                "score": 0.4,
                "chunk_index": 0,
                "document_name": "范围内文档",
            }]

        builder._kernel_search = kernel
        builder._filter_hits_by_permission = AsyncMock(side_effect=lambda hits, user: hits)
        scope = "33333333-3333-4333-8333-333333333333"
        hits = await builder._search_related_knowledge(
            project_id=None, query="坏账", user=object(), retrieval_restrict=[scope, "不是uuid"],
        )
        assert len(seen) == 1
        assert seen[0]["restrict_to"][0].hex == scope.replace("-", "")
        assert hits[0].source_name == "范围内文档"

    @pytest.mark.asyncio
    async def test_plan_forwards_folder_mention_on_global_host(self):
        seen: dict[str, object] = {}

        class _Builder:
            token_budget = 8000

            async def build(self, *, host, query, user, enforce_budget=True, retrieval_query=None, retrieval_restrict=None):
                seen["restrict"] = retrieval_restrict
                return ChatContext(
                    doc_excerpt="", project_summary="", knowledge_hits=[], citations=[], token_estimate=0,
                )

        host = SimpleNamespace(
            principal_id=uuid4(), project_id=None, year=None,
            resource_type=SimpleNamespace(value="global_knowledge"),
            resource_id="global-knowledge", display_label="全局", project_tools_enabled=False,
        )
        request = AuthorizedChatRunRequest(
            run_id=uuid4(), session_id=uuid4(), request_id=uuid4(), host=host,
            query="坏账怎么复核", engine=ChatEngineName.native,
            capabilities=CAPABILITIES_BY_ENGINE[ChatEngineName.native],
            assistant_message_id=uuid4(), principal=SimpleNamespace(id=host.principal_id),
            mentions=(("knowledge_folder", "33333333-3333-4333-8333-333333333333"),),
        )
        patches = _quiet_dependencies()
        with patches[0], patches[1], patches[2], patches[3], patches[4], patches[5]:
            await build_context_plan(MagicMock(), request=request, context_builder=_Builder())
        assert seen["restrict"] == ["33333333-3333-4333-8333-333333333333"]

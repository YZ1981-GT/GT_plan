"""全局检索编排、重排下限、权威 / 时效权重（spec knowledge-retrieval-quality 任务 6）。

不连共享库。向量、判权、词法都用 mock。
"""

from __future__ import annotations

from datetime import date
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.models.knowledge_models import KnowledgeAccessLevel
from app.services.knowledge_access_policy import KnowledgeAccessSubject, KnowledgeResource, KnowledgeRetrievalMode
from app.services.knowledge_doc_search import DocHit, DocMeta
from app.services.knowledge_index_service import KnowledgeIndexService
from app.services.knowledge_retrieval_extras import (
    AUTHORITY_WEIGHTS,
    RERANK_FLOOR,
    apply_doc_weights,
    drop_below_rerank_floor,
    global_knowledge_search,
)
from app.services.knowledge_vector_support import recall_size
from app.services.llm_runtime_embedding import RerankScore
from tests._kb_mock_session import make_retrieval_session

_TODAY = date(2026, 6, 1)


def _meta(doc_id, *, authority="law", expired=None, folder_id=None):
    public = KnowledgeResource(
        access_level=KnowledgeAccessLevel.public, project_ids=frozenset(), created_by=None,
    )
    return DocMeta(
        doc_id=doc_id,
        folder_id=folder_id or uuid4(),
        name="资料.md",
        file_type="md",
        file_size=4,
        version=3,
        tags=(),
        created_by=None,
        created_at=None,
        updated_at=None,
        document=public,
        folder=public,
        authority_level=authority,
        published_on=date(2024, 1, 2),
        effective_on=date(2024, 3, 1),
        expired_on=expired,
        source_url="https://example.test/a",
        author="财政部",
    )


def _vector_hit(doc_id, content, score):
    return {
        "source_type": "knowledge_doc",
        "source_id": str(doc_id),
        "content": content,
        "score": score,
        "chunk_index": 0,
        "retrieval": "vector",
    }


def _orchestrator():
    svc = MagicMock()
    svc._db = make_retrieval_session()
    svc._ai_svc = MagicMock()
    svc._ai_svc.rerank_route = AsyncMock(return_value=[])
    svc._ai_svc.rerank = AsyncMock(return_value=[])
    svc._resolve_subject = AsyncMock(return_value=KnowledgeAccessSubject(user_id=uuid4()))
    svc._vector_search = AsyncMock(return_value=[])
    svc._lexical_doc_hits = AsyncMock(return_value=[])
    svc._enrich_results = AsyncMock(side_effect=lambda rows: rows)
    svc._doc_search = MagicMock()
    svc._doc_search.resolve_restriction = AsyncMock(return_value=((), ()))
    svc._doc_search.visible_documents = AsyncMock(return_value={})
    return svc


def test_rerank_floor_drops_below_keeps_boundary_and_unscored():
    assert RERANK_FLOOR == 0.05
    route = ["on"]
    kept = drop_below_rerank_floor(
        [
            {"id": "low", "rerank_score": 0.04, "score": 0.04},
            {"id": "edge", "rerank_score": 0.05, "score": 0.05},
            {"id": "plain", "score": 0.9, "retrieval": "lexical"},
        ],
        route,
    )
    assert [hit["id"] for hit in kept] == ["edge", "plain"]
    assert kept[1]["retrieval"] == "lexical"

    # 未启用重排：即使带了低于下限的分数也不滤
    stale = [{"id": "low", "rerank_score": 0.04}]
    assert drop_below_rerank_floor(stale, []) is stale

    assert drop_below_rerank_floor(
        [{"rerank_score": 0.01}, {"rerank_score": 0.0}], route,
    ) == []


def test_authority_weight_orders_law_above_external_and_skips_business():
    assert AUTHORITY_WEIGHTS == {
        "law": 1.15,
        "standard": 1.15,
        "regulation": 1.10,
        "guidance": 1.05,
        "internal": 1.0,
        "external": 0.85,
    }
    business = {
        "source_type": "trial_balance",
        "source_id": "tb",
        "score": 0.4,
        "retrieval": "bm25",
    }
    external = {
        "source_type": "knowledge_doc",
        "source_id": "ext",
        "score": 0.5,
        "retrieval": "vector",
        "doc_meta": {"authority_level": "external", "expired_on": None},
    }
    law = {
        "source_type": "knowledge_doc",
        "source_id": "law",
        "score": 0.5,
        "retrieval": "lexical",
        "doc_meta": {"authority_level": "law", "expired_on": "2026-06-01"},
    }
    expired = {
        "source_type": "knowledge_doc",
        "source_id": "old",
        "score": 0.5,
        "retrieval": "lexical",
        "doc_meta": {"authority_level": None, "expired_on": "2026-05-31"},
    }
    bare = {
        "source_type": "knowledge_doc",
        "source_id": "bare",
        "score": 0.2,
        "retrieval": "vector",
    }
    ordered = apply_doc_weights(
        [business, external, law, expired, bare], today=_TODAY,
    )
    assert [hit["source_id"] for hit in ordered] == ["law", "ext", "tb", "old", "bare"]
    assert law["score"] == pytest.approx(0.5 * 1.15)
    assert law["pre_weight_score"] == 0.5
    assert law["retrieval"] == "lexical"
    assert external["score"] == pytest.approx(0.5 * 0.85)
    assert law["score"] > external["score"]
    # 失效日等于今天不降权；早于今天 ×0.6。未标级别按 1.0。
    assert expired["score"] == pytest.approx(0.5 * 0.6)
    assert expired["pre_weight_score"] == 0.5
    assert business["score"] == 0.4
    assert "pre_weight_score" not in business
    assert business["retrieval"] == "bm25"
    assert bare["score"] == 0.2
    assert "pre_weight_score" not in bare
    assert "doc_meta" not in business


@pytest.mark.asyncio
async def test_global_search_falls_back_to_lexical_when_vector_raises():
    svc = _orchestrator()
    doc_id = str(uuid4())
    lexical = {
        "source_type": "knowledge_doc",
        "source_id": doc_id,
        "content": "函证",
        "score": 0.8,
        "chunk_index": 0,
        "retrieval": "lexical",
    }
    svc._vector_search = AsyncMock(side_effect=RuntimeError("embedding down"))
    svc._lexical_doc_hits = AsyncMock(return_value=[lexical])

    result = await global_knowledge_search(svc, "函证", user=object(), top_k=5)

    assert [hit["source_id"] for hit in result] == [doc_id]
    assert result[0]["retrieval"] == "lexical"
    svc._vector_search.assert_awaited_once()
    svc._doc_search.visible_documents.assert_not_awaited()
    from app.services.indexing_pipeline import GLOBAL_KB_PROJECT_ID

    args = svc._vector_search.await_args.args
    assert args[0] == GLOBAL_KB_PROJECT_ID
    assert args[1] == "函证"
    assert args[2] == 5
    assert args[3] == "knowledge_doc"
    request = svc._lexical_doc_hits.await_args.args[0]
    assert request.mode is KnowledgeRetrievalMode.global_
    assert request.project_id is None
    assert request.top_k == 5


@pytest.mark.asyncio
async def test_global_search_drops_docs_absent_from_global_visibility():
    svc = _orchestrator()
    public_id, group_id = uuid4(), uuid4()
    svc._vector_search = AsyncMock(return_value=[
        _vector_hit(group_id, "项目组资料", 0.9),
        _vector_hit(public_id, "公开准则", 0.2),
    ])
    svc._doc_search.visible_documents = AsyncMock(return_value={public_id: _meta(public_id)})

    result = await global_knowledge_search(svc, "准则", user=object(), top_k=10)

    assert [hit["source_id"] for hit in result] == [str(public_id)]
    kwargs = svc._doc_search.visible_documents.await_args.kwargs
    assert kwargs["mode"] is KnowledgeRetrievalMode.global_
    assert kwargs["project_id"] is None
    assert kwargs["subject"] is svc._resolve_subject.return_value
    assert result[0]["retrieval"] == "vector"
    assert result[0]["doc_meta"]["authority_level"] == "law"
    assert result[0]["doc_meta"]["published_on"] == "2024-01-02"
    assert result[0]["doc_meta"]["effective_on"] == "2024-03-01"
    assert result[0]["doc_meta"]["expired_on"] is None


@pytest.mark.asyncio
async def test_global_vector_hits_outside_named_doc_are_dropped():
    svc = _orchestrator()
    svc._ai_svc.rerank_route = AsyncMock(return_value=["route"])
    named, other = uuid4(), uuid4()
    svc._vector_search = AsyncMock(return_value=[
        _vector_hit(other, "范围外", 0.9),
        _vector_hit(named, "点名文档", 0.2),
    ])
    svc._doc_search.resolve_restriction = AsyncMock(return_value=((named,), ()))
    svc._doc_search.visible_documents = AsyncMock(
        return_value={named: _meta(named), other: _meta(other)},
    )

    result = await global_knowledge_search(
        svc, "准则", user=object(), top_k=10, restrict_to=[named],
    )

    assert [hit["source_id"] for hit in result] == [str(named)]
    recall_k = recall_size(10, True)
    assert svc._vector_search.await_args.args[2] == recall_k
    request = svc._lexical_doc_hits.await_args.args[0]
    assert request.top_k == recall_k
    assert request.restrict_to == (named,)
    assert request.mode is KnowledgeRetrievalMode.global_


@pytest.mark.asyncio
async def test_global_vector_hits_outside_folder_subtree_are_dropped():
    svc = _orchestrator()
    folder_ok, folder_other = uuid4(), uuid4()
    inside, outside = uuid4(), uuid4()
    svc._vector_search = AsyncMock(return_value=[
        _vector_hit(outside, "别的文件夹", 0.9),
        _vector_hit(inside, "子树内", 0.2),
    ])
    svc._doc_search.resolve_restriction = AsyncMock(return_value=((), (folder_ok,)))
    svc._doc_search.visible_documents = AsyncMock(return_value={
        inside: _meta(inside, folder_id=folder_ok),
        outside: _meta(outside, folder_id=folder_other),
    })

    result = await global_knowledge_search(
        svc, "准则", user=object(), top_k=5, restrict_to=[folder_ok],
    )

    assert [hit["source_id"] for hit in result] == [str(inside)]


@pytest.mark.asyncio
async def test_global_search_requires_user_and_skips_vector_on_blank_query():
    svc = _orchestrator()
    with pytest.raises(ValueError, match="全局知识检索必须提供当前用户"):
        await global_knowledge_search(svc, "函证", user=None)
    svc._vector_search.assert_not_called()
    svc._resolve_subject.assert_not_called()

    service = KnowledgeIndexService(make_retrieval_session())
    service._vector_search = AsyncMock()  # type: ignore[method-assign]
    with pytest.raises(ValueError, match="全局知识检索必须提供当前用户"):
        await service.search_global_knowledge("函证", user=None)
    service._vector_search.assert_not_called()

    blank = _orchestrator()
    await global_knowledge_search(blank, "   ", user=object(), top_k=3)
    blank._vector_search.assert_not_awaited()
    blank._ai_svc.rerank_route.assert_not_awaited()
    assert blank._lexical_doc_hits.await_args.args[0].query == ""
    assert blank._lexical_doc_hits.await_args.args[0].top_k == 3


@pytest.mark.asyncio
async def test_doc_meta_is_iso_on_lexical_hits_and_permission_filter():
    db = make_retrieval_session()
    service = KnowledgeIndexService(db)
    doc_id = uuid4()
    meta = _meta(doc_id, expired=date(2027, 1, 1))
    service._doc_search.search = AsyncMock(return_value=[
        DocHit(meta=meta, score=0.4, snippet="正文", chunk_index=2, matched_terms=("函证",)),
    ])
    lexical = await service._lexical_doc_hits(MagicMock())
    assert lexical[0]["doc_meta"] == {
        "authority_level": "law",
        "published_on": "2024-01-02",
        "effective_on": "2024-03-01",
        "expired_on": "2027-01-01",
        "source_url": "https://example.test/a",
        "author": "财政部",
    }
    assert lexical[0]["retrieval"] == "lexical"

    service._doc_search.resolve_restriction = AsyncMock(return_value=((), ()))
    service._doc_search.visible_documents = AsyncMock(return_value={doc_id: meta})
    business = {"source_type": "trial_balance", "source_id": "tb-1", "score": 1.0, "retrieval": "bm25"}
    filtered = await service._filter_by_permission(
        [
            business,
            {"source_type": "knowledge_doc", "source_id": str(doc_id), "score": 0.3, "retrieval": "vector"},
        ],
        object(),
        project_id=uuid4(),
        subject=KnowledgeAccessSubject(user_id=uuid4()),
    )
    assert filtered[0] is business
    assert "doc_meta" not in business
    assert filtered[1]["doc_meta"]["expired_on"] == "2027-01-01"
    assert filtered[1]["doc_meta"]["effective_on"] == "2024-03-01"
    assert filtered[1]["retrieval"] == "vector"


@pytest.mark.asyncio
async def test_semantic_search_drops_low_rerank_then_weights_docs():
    service = KnowledgeIndexService(make_retrieval_session())
    service._filter_by_permission = AsyncMock(side_effect=lambda hits, *args, **kwargs: hits)  # type: ignore[method-assign]
    service._enrich_results = AsyncMock(side_effect=lambda hits: hits)  # type: ignore[method-assign]
    service._doc_search.search = AsyncMock(return_value=[])
    service._vector_search = AsyncMock(return_value=[  # type: ignore[method-assign]
        {
            "content": "低分",
            "score": 0.8,
            "source_id": "low",
            "chunk_index": 0,
            "source_type": "knowledge_doc",
            "retrieval": "vector",
            "doc_meta": {"authority_level": "law"},
        },
        {
            "content": "保留",
            "score": 0.7,
            "source_id": "keep",
            "chunk_index": 0,
            "source_type": "knowledge_doc",
            "retrieval": "vector",
            "doc_meta": {"authority_level": "external"},
        },
    ])
    service._ai_svc.rerank = AsyncMock(  # type: ignore[method-assign]
        return_value=[RerankScore(0, 0.04), RerankScore(1, 0.2)],
    )
    with patch(
        "app.services.knowledge_index_service.resolve_rerank_route",
        new=AsyncMock(return_value=["route"]),
    ):
        results = await service.semantic_search(uuid4(), "坏账", top_k=5, scope="knowledge_doc")

    assert [hit["source_id"] for hit in results] == ["keep"]
    assert results[0]["retrieval"] == "vector"
    assert results[0]["rerank_score"] == 0.2
    assert results[0]["pre_weight_score"] == pytest.approx(0.2)
    assert results[0]["score"] == pytest.approx(0.2 * AUTHORITY_WEIGHTS["external"])

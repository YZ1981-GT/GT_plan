"""incremental_update：知识文档写入 index_text，业务数据仍走 _chunk_text，残块软删。

**Validates: Requirements 1.4, 1.5, 8.3**（spec knowledge-retrieval-quality 任务 4）
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.models.ai_models import KnowledgeIndex, KnowledgeSourceType
from app.services.knowledge_chunking import chunk_document, index_text
from app.services.knowledge_index_service import (
    KnowledgeIndexService,
    _WP_CYCLE_MAP,
    _apply_context_boost,
    _chunk_text,
)
from app.services.knowledge_retrieval_extras import (
    _WP_CYCLE_MAP as extras_cycle_map,
    _apply_context_boost as extras_boost,
    knowledge_doc_pieces,
)


def test_context_boost_names_are_reexported():
    """上下文加权迁出后，原模块仍拿到同一对象。"""
    import app.services.knowledge_index_service as kis
    import app.services.knowledge_retrieval_extras as extras

    assert kis._apply_context_boost is extras._apply_context_boost
    assert kis._WP_CYCLE_MAP is extras._WP_CYCLE_MAP
    assert kis._ACCOUNT_NAMES is extras._ACCOUNT_NAMES
    assert _apply_context_boost is extras_boost
    assert _WP_CYCLE_MAP is extras_cycle_map


def test_blank_knowledge_doc_has_no_pieces():
    assert knowledge_doc_pieces("") == []
    assert knowledge_doc_pieces("   ") == []
    assert knowledge_doc_pieces(None) == []


def test_chunk_index_follows_doc_chunk_and_text_is_index_text():
    body = "应收账款函证。" * 40
    text = f"# 收入\n## 认定\n{body}\n## 完整性\n{body}\n"
    chunks = chunk_document(text)
    pieces = knowledge_doc_pieces(text)
    assert len(chunks) >= 2
    assert pieces == [(c.index, index_text(c)) for c in chunks]
    assert pieces[0][1].startswith("〔收入 › 认定〕\n")


@settings(max_examples=5)
@given(body=st.text(alphabet="甲乙丙123", min_size=0, max_size=80))
def test_pieces_match_index_text(body: str):
    """**Validates: Requirements 1.4**"""
    text = f"# 收入\n{body}"
    chunks = chunk_document(text)
    assert knowledge_doc_pieces(text) == [(c.index, index_text(c)) for c in chunks]


def _engine():
    return create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )


async def _index(db, *, source_type: str, source_id, project_id, content: str):
    service = KnowledgeIndexService(db)

    async def fake_batch(texts, model=None, *, instruction=None):
        assert instruction is None
        service._ai_svc.last_embedding_signature = "t@2"
        return [[0.1, 0.2] for _ in texts]

    service._ai_svc.embedding_batch = fake_batch  # type: ignore[method-assign]
    await service.incremental_update(project_id, source_type, source_id, content)


async def _rows(db, source_id):
    result = await db.execute(
        select(KnowledgeIndex)
        .where(KnowledgeIndex.source_id == source_id)
        .order_by(KnowledgeIndex.chunk_index)
    )
    return list(result.scalars().all())


@pytest.mark.asyncio
async def test_knowledge_doc_writes_index_text_and_soft_deletes_surplus():
    """重新索引后块数变少，chunk_index >= 新块数的旧行软删，存活行是 index_text。"""
    body = "应收账款函证。" * 40
    text = f"# 收入\n## 认定\n{body}\n## 完整性\n{body}\n"
    pieces = knowledge_doc_pieces(text)
    assert len(pieces) >= 2
    project_id, source_id = uuid4(), uuid4()
    engine = _engine()
    async with engine.begin() as conn:
        await conn.run_sync(KnowledgeIndex.__table__.create)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            for index in range(len(pieces) + 2):
                db.add(KnowledgeIndex(
                    id=uuid4(),
                    project_id=project_id,
                    source_type=KnowledgeSourceType.knowledge_doc,
                    source_id=source_id,
                    content_text=f"旧切块{index}",
                    chunk_index=index,
                    is_deleted=False,
                    is_stale=True,
                ))
            await db.commit()
            await _index(
                db, source_type="knowledge_doc", source_id=source_id,
                project_id=project_id, content=text,
            )
            rows = await _rows(db, source_id)
    finally:
        await engine.dispose()

    assert [(row.chunk_index, row.content_text, row.is_deleted) for row in rows] == [
        *[(index, chunk_text, False) for index, chunk_text in pieces],
        (len(pieces), f"旧切块{len(pieces)}", True),
        (len(pieces) + 1, f"旧切块{len(pieces) + 1}", True),
    ]
    assert all(not row.is_stale for row in rows if not row.is_deleted)


@pytest.mark.asyncio
async def test_business_data_still_uses_fixed_chunks_and_purges_surplus():
    """试算表不走标题切块；块数变少时同样不留残块。"""
    content = "甲" * 1200
    expected = list(enumerate(_chunk_text(content)))
    assert len(expected) == 3
    assert all("〔" not in text for _, text in expected)
    project_id, source_id = uuid4(), uuid4()
    engine = _engine()
    async with engine.begin() as conn:
        await conn.run_sync(KnowledgeIndex.__table__.create)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            for index in range(5):
                db.add(KnowledgeIndex(
                    id=uuid4(),
                    project_id=project_id,
                    source_type=KnowledgeSourceType.trial_balance,
                    source_id=source_id,
                    content_text=f"旧{index}",
                    chunk_index=index,
                    is_deleted=False,
                ))
            await db.commit()
            await _index(
                db, source_type="trial_balance", source_id=source_id,
                project_id=project_id, content=content,
            )
            rows = await _rows(db, source_id)
    finally:
        await engine.dispose()

    assert [(row.chunk_index, row.content_text, row.is_deleted) for row in rows] == [
        *[(index, text, False) for index, text in expected],
        (3, "旧3", True),
        (4, "旧4", True),
    ]

@pytest.mark.asyncio
async def test_reindex_skips_embedding_when_text_and_model_match():
    """同一正文、同一模型再索引时不再调用向量接口，原向量保留。"""
    content = "甲" * 1200
    project_id, source_id = uuid4(), uuid4()
    engine = _engine()
    async with engine.begin() as conn:
        await conn.run_sync(KnowledgeIndex.__table__.create)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            first = _reuse_service(db, vector=[0.1, 0.2])
            await first.incremental_update(project_id, "trial_balance", source_id, content, doc_version=1)
            assert first.calls
            second = _reuse_service(db, vector=[0.9, 0.8])
            await second.incremental_update(project_id, "trial_balance", source_id, content, doc_version=1)
            third = _reuse_service(db, vector=[0.9, 0.8])
            await third.incremental_update(project_id, "trial_balance", source_id, content, doc_version=2)
            rows = await _rows(db, source_id)
    finally:
        await engine.dispose()
    assert second.calls == []
    assert third.calls == []
    assert all(row.embedding_vector == "0.1,0.2" for row in rows if not row.is_deleted)
    assert all(row.doc_version == 2 for row in rows if not row.is_deleted)


@pytest.mark.asyncio
async def test_only_changed_chunk_is_embedded():
    """只改后面的字时，前面没变的块抄原向量。"""
    content = "甲" * 1200
    project_id, source_id = uuid4(), uuid4()
    engine = _engine()
    async with engine.begin() as conn:
        await conn.run_sync(KnowledgeIndex.__table__.create)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            first = _reuse_service(db, vector=[0.1, 0.2])
            await first.incremental_update(project_id, "trial_balance", source_id, content)
            changed = "乙" + content[1:]
            second = _reuse_service(db, vector=[0.9, 0.8])
            await second.incremental_update(project_id, "trial_balance", source_id, changed)
            rows = await _rows(db, source_id)
    finally:
        await engine.dispose()
    live = [row for row in rows if not row.is_deleted]
    assert second.calls == [_chunk_text(changed)[0:1]]
    assert live[0].embedding_vector == "0.9,0.8"
    assert live[1].embedding_vector == "0.1,0.2"
    assert live[2].embedding_vector == "0.1,0.2"


@pytest.mark.asyncio
async def test_model_change_reembeds_every_chunk():
    content = "甲" * 600
    project_id, source_id = uuid4(), uuid4()
    engine = _engine()
    async with engine.begin() as conn:
        await conn.run_sync(KnowledgeIndex.__table__.create)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            first = _reuse_service(db, vector=[0.1, 0.2])
            await first.incremental_update(project_id, "trial_balance", source_id, content)
            second = _reuse_service(db, vector=[0.9, 0.8], model=("other", 2), signature="other@2")
            await second.incremental_update(project_id, "trial_balance", source_id, content)
            rows = await _rows(db, source_id)
    finally:
        await engine.dispose()
    live = [row for row in rows if not row.is_deleted]
    assert second.calls == [_chunk_text(content)]
    assert all(row.embedding_model == "other@2" for row in live)
    assert all(row.embedding_vector == "0.9,0.8" for row in live)


def _reuse_service(db, *, vector, model=("t", 2), signature="t@2"):
    service = KnowledgeIndexService(db)
    service.calls = []

    async def fake_batch(texts, model_name=None, *, instruction=None):
        assert instruction is None
        service._ai_svc.last_embedding_signature = signature
        service.calls.append(list(texts))
        return [list(vector) for _ in texts]

    async def fake_identity():
        return model

    service._ai_svc.embedding_batch = fake_batch
    service._ai_svc.embedding_identity = fake_identity
    return service

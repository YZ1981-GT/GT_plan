"""索引块复用。

正文没变且向量模型签名相同就抄已有向量，不再请求向量模型。
身份是块正文，不是 chunk_index。前面插了一节只挪序号，原块的向量照抄。
换模型或这一格没有向量时必须重新嵌入。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class StoredChunk:
    chunk_index: int
    content_text: str
    embedding_model: str | None
    embedding_vector: str | None
    doc_version: int | None = None


@dataclass(frozen=True)
class IndexWrite:
    chunk_index: int
    content_text: str
    reused_vector: str | None
    reused_model: str | None
    unchanged: bool


def signature_matches(stored_model, model_name, dimensions) -> bool:
    if not isinstance(stored_model, str) or not stored_model:
        return False
    if not isinstance(model_name, str) or not model_name:
        return False
    if isinstance(dimensions, int) and not isinstance(dimensions, bool):
        return stored_model == f"{model_name}@{dimensions}"
    prefix = f"{model_name}@"
    if not stored_model.startswith(prefix):
        return False
    rest = stored_model[len(prefix):]
    return rest.isdigit() and rest != ""


def _usable(chunk: StoredChunk, model_name, dimensions) -> bool:
    vector = chunk.embedding_vector
    return (
        isinstance(vector, str)
        and vector != ""
        and signature_matches(chunk.embedding_model, model_name, dimensions)
    )


def plan_index_writes(
    pieces,
    stored,
    *,
    model_name,
    dimensions,
    doc_version=None,
    check_version: bool = True,
):
    by_index = {}
    pool = {}
    for chunk in stored:
        index = chunk.chunk_index
        if isinstance(index, bool) or not isinstance(index, int):
            continue
        by_index.setdefault(index, chunk)
        if chunk.content_text not in pool and _usable(chunk, model_name, dimensions):
            pool[chunk.content_text] = chunk
    writes = []
    for index, text in pieces:
        slot = by_index.get(index)
        if slot is not None and slot.content_text == text and _usable(slot, model_name, dimensions):
            same_version = (not check_version) or slot.doc_version == doc_version
            writes.append(
                IndexWrite(index, text, slot.embedding_vector, slot.embedding_model, same_version)
            )
            continue
        donor = pool.get(text)
        if donor is not None:
            writes.append(
                IndexWrite(index, text, donor.embedding_vector, donor.embedding_model, False)
            )
            continue
        writes.append(IndexWrite(index, text, None, None, False))
    return writes

def index_pieces(source_type, text: str) -> list[tuple[int, str]]:
    from app.services.knowledge_index_service import _chunk_text
    from app.services.knowledge_retrieval_extras import knowledge_doc_pieces
    from app.models.ai_models import KnowledgeSourceType

    raw = source_type.value if isinstance(source_type, KnowledgeSourceType) else str(source_type)
    if raw == KnowledgeSourceType.knowledge_doc.value:
        return knowledge_doc_pieces(text)
    return list(enumerate(_chunk_text(text)))


async def current_embedding_identity(ai_svc) -> tuple[str | None, int | None]:
    method = getattr(ai_svc, "embedding_identity", None)
    if method is None:
        return None, None
    try:
        result = await method()
    except Exception:
        return None, None
    if not isinstance(result, tuple) or len(result) != 2:
        return None, None
    model, dims = result
    if not isinstance(model, str) or not model:
        return None, None
    if isinstance(dims, bool) or not isinstance(dims, int):
        dims = None
    return model, dims

async def load_live_chunks(db, project_id, source_id):
    from sqlalchemy import select
    from app.models.ai_models import KnowledgeIndex

    result = await db.execute(
        select(
            KnowledgeIndex.chunk_index,
            KnowledgeIndex.content_text,
            KnowledgeIndex.embedding_model,
            KnowledgeIndex.embedding_vector,
            KnowledgeIndex.doc_version,
        ).where(
            KnowledgeIndex.project_id == project_id,
            KnowledgeIndex.source_id == source_id,
            KnowledgeIndex.is_deleted == False,  # noqa: E712
        )
    )
    fetched = result.all()
    # AsyncMock 的 all() 返回协程；不 await 会在测试里留下未等待警告，真结果是 list。
    if hasattr(fetched, "__await__"):
        fetched = await fetched
    rows = fetched
    if not isinstance(rows, list):
        return []
    stored = []
    for row in rows:
        try:
            index, text, model, vector, version = row[0], row[1], row[2], row[3], row[4]
        except (TypeError, IndexError, KeyError):
            continue
        if isinstance(index, bool) or not isinstance(index, int) or not isinstance(text, str):
            continue
        if not isinstance(model, str):
            model = None
        if not isinstance(vector, str):
            vector = None
        if version is not None and (isinstance(version, bool) or not isinstance(version, int)):
            version = None
        stored.append(StoredChunk(index, text, model, vector, version))
    return stored


async def apply_index_plans(service, project_id, plans) -> int:
    """plans: (source_type, source_id, writes, doc_version)。未改的格不写，能抄的向量不嵌入。"""
    import numpy as np
    from app.models.ai_models import KnowledgeSourceType

    pending = []
    for source_type, source_id, writes, doc_version in plans:
        for write in writes:
            if write.unchanged or write.reused_vector is not None:
                continue
            pending.append((source_type, source_id, write, doc_version))
    vectors = []
    if pending:
        vectors = await service._ai_svc.embedding_batch([item[2].content_text for item in pending])
        if not isinstance(vectors, list) or len(vectors) != len(pending):
            raise RuntimeError("向量条数与待嵌入分块不一致")
    cursor = 0
    total = 0
    for source_type, source_id, writes, doc_version in plans:
        if isinstance(source_type, KnowledgeSourceType):
            st = source_type
        else:
            st = KnowledgeSourceType(str(source_type))
        for write in writes:
            total += 1
            if write.unchanged:
                continue
            if write.reused_vector is not None:
                vec = service._str_to_vector(write.reused_vector)
                model = write.reused_model
            else:
                vec = np.array(vectors[cursor])
                cursor += 1
                model = service._ai_svc.last_embedding_signature
            await service._upsert_chunk(
                project_id=project_id,
                source_type=st,
                source_id=source_id,
                content_text=write.content_text,
                embedding=vec,
                embedding_model=model,
                chunk_index=write.chunk_index,
                doc_version=doc_version,
            )
    return total

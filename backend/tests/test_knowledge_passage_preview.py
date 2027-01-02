"""段落定位：跳转地址带分块号，预览在命中时返回 passage（spec knowledge-retrieval-quality R5.1 / R5.2）。

SQLite 内存库，不连共享库。分块号缺失、无法解析、越界或正文为空时响应里没有 passage 键。
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator
from urllib.parse import parse_qs, urlsplit

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON

from app.core.database import get_db  # noqa: E402
from app.deps import get_current_user  # noqa: E402
from app.models.base import Base  # noqa: E402
from app.models.core import User  # noqa: E402
from app.models.knowledge_models import (  # noqa: E402
    KnowledgeAccessLevel as L,
    KnowledgeDocument,
    KnowledgeFolder,
)
from app.routers.knowledge_folders import router as kb_router  # noqa: E402
from app.services.ai_chat.note_service import knowledge_jump_route  # noqa: E402
from app.services.knowledge_chunking import (  # noqa: E402
    PATH_SEP,
    find_chunk,
    passage_view,
)

OWNER = uuid.UUID("00000000-0000-0000-0000-00000000a501")
_PLAIN_KEYS = {"id", "name", "file_type", "folder_id", "preview_type", "content"}


def _para(seed: str, n: int) -> str:
    unit = f"{seed}复核要点需要逐项核对。"
    return (unit * (n // len(unit) + 1))[:n]


TEXT = f"# 收入\n## 认定\n{_para('甲', 300)}\n## 截止\n{_para('乙', 300)}\n"


class _Actor:
    def __init__(self) -> None:
        self.id = OWNER
        self.role = "auditor"
        self.username = "kb-passage"
        self.email = "kb-passage@example.com"
        self.is_active = True


@pytest_asyncio.fixture
async def client() -> AsyncGenerator[tuple[AsyncClient, dict[str, uuid.UUID]], None]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda c: Base.metadata.create_all(
                c, tables=[User.__table__, KnowledgeFolder.__table__, KnowledgeDocument.__table__],
            )
        )
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    folder_id, doc_id, empty_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    async with factory() as session:
        session.add(KnowledgeFolder(id=folder_id, name="公开", access_level=L.public, created_by=OWNER))
        await session.flush()
        session.add(KnowledgeDocument(
            id=doc_id, folder_id=folder_id, name="收入.md", file_type="md",
            content_text=TEXT, created_by=OWNER,
        ))
        session.add(KnowledgeDocument(
            id=empty_id, folder_id=folder_id, name="空.md", file_type="md",
            content_text="", created_by=OWNER,
        ))
        await session.commit()

    app = FastAPI()
    app.include_router(kb_router)

    async def _override_db():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = lambda: _Actor()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http, {"doc": doc_id, "empty": empty_id, "folder": folder_id}
    await engine.dispose()


def _expected_passage(index: int) -> dict:
    chunk = find_chunk(TEXT, index)
    assert chunk is not None
    return {
        "index": chunk.index,
        "heading_path": PATH_SEP.join(chunk.heading_path),
        "start": chunk.start,
        "end": chunk.end,
        "text": chunk.body,
    }


def test_passage_view_matches_chunk_and_omits_brackets():
    view = passage_view(TEXT, 1)
    chunk = find_chunk(TEXT, 1)
    assert chunk is not None and view is not None
    assert view == _expected_passage(1)
    assert view["heading_path"] == "收入 › 截止"
    assert "〔" not in view["heading_path"] and "〕" not in view["heading_path"]
    assert view["text"] == chunk.body
    assert view["text"] != TEXT
    assert TEXT[view["start"]:view["end"]].strip() == view["text"]
    assert passage_view(TEXT, "1") == view
    assert passage_view(TEXT, 0)["index"] == 0


@pytest.mark.parametrize("bad", [None, "", "  ", -1, "abc", "1.5", "3&x=1", True, 1.2])
def test_passage_view_rejects_missing_or_unusable_index(bad):
    assert passage_view(TEXT, bad) is None
    assert passage_view("", 0) is None
    assert passage_view("  \n", 0) is None
    assert passage_view(TEXT, 99) is None


def test_jump_route_appends_chunk_query_and_leaves_plain_urls_alone():
    assert knowledge_jump_route(folder_id="f1", doc_id="d1", chunk=3) == (
        "/knowledge?folder_id=f1&doc_id=d1&chunk=3"
    )
    assert knowledge_jump_route(doc_id="d1", chunk=0) == "/knowledge?doc_id=d1&chunk=0"
    assert knowledge_jump_route(folder_id="f1", doc_id="d1") == "/knowledge?folder_id=f1&doc_id=d1"
    assert "chunk=" not in knowledge_jump_route(doc_id="d1")
    poisoned = knowledge_jump_route(doc_id="d1", chunk="3&admin=1")
    assert poisoned == "/knowledge?doc_id=d1"
    assert "admin" not in poisoned
    encoded = knowledge_jump_route(doc_id="a&b", chunk=3)
    query = parse_qs(urlsplit(encoded).query)
    assert urlsplit(encoded).path == "/knowledge"
    assert query["doc_id"] == ["a&b"]
    assert query["chunk"] == ["3"]


@settings(max_examples=5, deadline=None)
@given(st.integers(min_value=0, max_value=40))
def test_jump_route_chunk_stays_in_the_query(n: int):
    url = knowledge_jump_route(folder_id="f1", doc_id="d1", chunk=n)
    parts = urlsplit(url)
    assert parts.path == "/knowledge"
    assert "/chunk" not in url
    assert parse_qs(parts.query)["chunk"] == [str(n)]
    assert "chunk=" not in knowledge_jump_route(folder_id="f1", doc_id="d1")


@settings(max_examples=5, deadline=None)
@given(st.integers(min_value=-2, max_value=6))
def test_passage_view_tracks_find_chunk(index: int):
    view = passage_view(TEXT, index)
    chunk = find_chunk(TEXT, index) if index >= 0 else None
    if chunk is None:
        assert view is None
    else:
        assert view == {
            "index": chunk.index,
            "heading_path": PATH_SEP.join(chunk.heading_path),
            "start": chunk.start,
            "end": chunk.end,
            "text": chunk.body,
        }
        assert "〔" not in view["heading_path"] and "〕" not in view["heading_path"]


@pytest.mark.asyncio
async def test_preview_returns_passage_only_when_chunk_hits(client):
    http, ids = client
    hit = await http.get(f"/api/knowledge-library/documents/{ids['doc']}/preview", params={"chunk": "1"})
    assert hit.status_code == 200
    body = hit.json()
    assert body["preview_type"] == "text"
    assert body["content"] == TEXT
    assert body["passage"] == _expected_passage(1)
    assert set(body) == _PLAIN_KEYS | {"passage"}

    over = await http.get(f"/api/knowledge-library/documents/{ids['doc']}/preview", params={"chunk": "99"})
    assert over.status_code == 200
    assert "passage" not in over.json()
    assert over.json()["content"] == TEXT
    assert over.json()["preview_type"] == "text"

    plain = await http.get(f"/api/knowledge-library/documents/{ids['doc']}/preview")
    assert plain.status_code == 200
    assert plain.json().keys() == _PLAIN_KEYS
    assert "passage" not in plain.json()
    assert plain.json()["content"] == TEXT

    bad = await http.get(f"/api/knowledge-library/documents/{ids['doc']}/preview", params={"chunk": "abc"})
    assert bad.status_code == 200
    assert "passage" not in bad.json()
    assert bad.json()["content"] == TEXT

    empty = await http.get(
        f"/api/knowledge-library/documents/{ids['empty']}/preview", params={"chunk": "0"},
    )
    assert empty.status_code == 200
    assert "passage" not in empty.json()
    assert empty.json()["preview_type"] == "unavailable"

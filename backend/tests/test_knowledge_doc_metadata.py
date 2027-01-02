"""知识文档属性：YAML 头、校验、上传接入、读写权限（spec knowledge-retrieval-quality R3.2 / R3.3）。

编辑语义：请求里没出现的键保持原值；出现且为 null / 空白 / 空列表表示清空。
权限与改名一致：创建者与管理员可写，可读的其他人与只读角色 403，不可读 404。
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from hypothesis import given, settings, strategies as st
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON

import sqlalchemy as sa  # noqa: E402

from app.core.database import get_db  # noqa: E402
from app.deps import get_current_user  # noqa: E402
from app.models.base import Base  # noqa: E402
from app.models.core import (  # noqa: E402
    Project,
    ProjectStatus,
    ProjectType,
    ProjectUser,
    ProjectUserRole,
    User,
    UserRole,
)
from app.models.knowledge_models import KnowledgeAccessLevel as L  # noqa: E402
from app.models.knowledge_models import KnowledgeDocument, KnowledgeFolder  # noqa: E402
from app.routers.knowledge_document_meta import router as meta_router  # noqa: E402
from app.services.knowledge_doc_metadata import (  # noqa: E402
    apply_front_matter,
    apply_metadata,
    metadata_view,
    parse_authority,
    parse_front_matter,
    validate_metadata,
)

OWNER = uuid.UUID("00000000-0000-0000-0000-00000000f001")
OTHER = uuid.UUID("00000000-0000-0000-0000-00000000f002")
ADMIN = uuid.UUID("00000000-0000-0000-0000-00000000f003")
READER = uuid.UUID("00000000-0000-0000-0000-00000000f004")
P = uuid.UUID("00000000-0000-0000-0000-00000000f101")
NOT_FOUND = {"detail": "资源不存在或不可访问"}
_MANAGE_DENIED = "只有资料的创建者或系统管理员可以执行此操作"

_CN = """---
来源: https://example.com/law
发布机构: 财政部
发布日期: 2024-01-02
生效日期: 2024-02-01
失效日期: 2026-12-31
权威级别: 法律法规
标签:
  - 存货
  - 跌价
---
正文仍保留 YAML 头
"""

_EN = """---
source_url: https://example.com/std
url: https://ignored.example/std
author: IASB
published: 2023-05-01
effective_on: 2023-06-01
expired: 2023-06-01
authority: standard
tags: 准则, 披露
---
body
"""


class _Actor:
    def __init__(self, uid: uuid.UUID, role: UserRole) -> None:
        self.id = uid
        self.role = role
        self.username = f"u-{uid.hex[-4:]}"
        self.email = f"{self.username}@example.com"
        self.is_active = True


class _Upload:
    def __init__(self, filename: str, data: bytes) -> None:
        self.filename = filename
        self._data = data
        self._sent = False

    async def read(self, size: int = -1) -> bytes:
        if self._sent:
            return b""
        self._sent = True
        return self._data


ACTORS = {
    "owner": _Actor(OWNER, UserRole.auditor),
    "other": _Actor(OTHER, UserRole.auditor),
    "admin": _Actor(ADMIN, UserRole.admin),
    "reader": _Actor(READER, UserRole.readonly),
}
_TABLES = [
    User.__table__, Project.__table__, ProjectUser.__table__,
    KnowledgeFolder.__table__, KnowledgeDocument.__table__,
]


def _day(value) -> date:
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


# ---------------------------------------------------------------------------
# 纯函数
# ---------------------------------------------------------------------------


def test_authority_labels_are_the_render_dict() -> None:
    from app.services.ai_chat.knowledge_render import AUTHORITY_LABELS as rendered
    from app.services.ai_chat.knowledge_render import authority_label

    from app.services.knowledge_doc_metadata import AUTHORITY_LABELS as defined

    assert rendered is defined
    assert defined["law"] == "法律法规"
    assert authority_label("standard") == "准则"
    assert authority_label(None) is None
    assert parse_authority("法律法规") == "law"
    assert parse_authority("STANDARD") == "standard"
    assert parse_authority("没有这种级别") is None
    assert parse_authority(1) is None


def test_front_matter_chinese_and_english_keys() -> None:
    cn = validate_metadata(parse_front_matter(_CN))
    assert cn["source_url"] == "https://example.com/law"
    assert cn["author"] == "财政部"
    assert cn["published_on"] == date(2024, 1, 2)
    assert cn["effective_on"] == date(2024, 2, 1)
    assert cn["expired_on"] == date(2026, 12, 31)
    assert cn["authority_level"] == "law"
    assert cn["tags"] == ["存货", "跌价"]

    en = validate_metadata(parse_front_matter(_EN))
    assert en["source_url"] == "https://example.com/std"  # source_url 优先于 url
    assert en["author"] == "IASB"
    assert en["published_on"] == date(2023, 5, 1)
    assert en["expired_on"] == en["effective_on"]
    assert en["authority_level"] == "standard"
    assert en["tags"] == ["准则", "披露"]


def test_bad_yaml_and_missing_fence_return_empty() -> None:
    assert parse_front_matter("---\nauthor: [\n---\n正文") == {}
    assert parse_front_matter("没有头\n---\nauthor: 甲\n---\n") == {}
    assert parse_front_matter("---\nauthor: 甲\n正文没有结束标记") == {}
    assert parse_front_matter(None) == {}
    assert parse_front_matter(["不是字符串"]) == {}


def test_absent_keys_stay_and_blank_clears() -> None:
    doc = SimpleNamespace(
        source_url="https://a.example/x",
        author="甲",
        published_on=date(2020, 1, 1),
        effective_on=date(2020, 1, 2),
        expired_on=date(2021, 1, 1),
        authority_level="law",
        tags=["甲"],
    )
    apply_metadata(doc, validate_metadata({"author": None}))
    assert doc.author is None and doc.source_url == "https://a.example/x"
    apply_metadata(doc, validate_metadata({"source_url": "  ", "tags": []}))
    assert doc.source_url is None and doc.tags is None
    apply_metadata(doc, validate_metadata({}))
    assert doc.authority_level == "law" and doc.published_on == date(2020, 1, 1)
    apply_metadata(doc, validate_metadata({"authority_level": "", "published_on": None}))
    assert doc.authority_level is None and doc.published_on is None
    view = metadata_view(doc, False)
    assert view["authority_label"] is None and view["tags"] == [] and view["can_manage"] is False


@pytest.mark.parametrize("payload,message", [
    ({"source_url": "javascript:alert(1)"}, "来源链接只接受 http 或 https"),
    ({"source_url": "http://" + "a" * 1994}, "来源链接不能超过 2000 个字符"),
    ({"author": "甲" * 201}, "作者不能超过 200 个字"),
    ({"author": 1}, "作者须为文字"),
    ({"published_on": "2024/01/02"}, "发布日期须为 YYYY-MM-DD"),
    ({"effective_on": "2024-02-31"}, "生效日期不是有效日期"),
    ({"effective_on": "2024-03-01", "expired_on": "2024-02-01"}, "失效日期不能早于生效日期"),
    ({"tags": ["甲"] * 31}, "标签不能超过 30 个"),
    ({"tags": ["甲" * 51]}, "单个标签不能超过 50 个字"),
    ({"tags": [1]}, "标签须为文字"),
    ({"authority_level": "opinion"}, "权威级别无法识别"),
    ([], "属性格式不正确"),
])
def test_validate_rejects(payload, message) -> None:
    with pytest.raises(ValueError, match=message):
        validate_metadata(payload)


def test_http_url_and_same_day_expiry_pass() -> None:
    got = validate_metadata({
        "source_url": "https://example.com/a?b=1",
        "effective_on": "2024-01-01",
        "expired_on": "2024-01-01",
        "tags": " 审计， 存货 ",
    })
    assert got["source_url"] == "https://example.com/a?b=1"
    assert got["effective_on"] == got["expired_on"] == date(2024, 1, 1)
    assert got["tags"] == ["审计", "存货"]


def test_expiry_checks_each_existing_version() -> None:
    early = SimpleNamespace(effective_on=date(2020, 1, 1), expired_on=None)
    late = SimpleNamespace(effective_on=date(2025, 1, 1), expired_on=None)
    with pytest.raises(ValueError, match="失效日期不能早于生效日期"):
        validate_metadata({"expired_on": "2024-06-01"}, currents=(early, late))
    ok = validate_metadata({"expired_on": "2024-06-01"}, currents=(early,))
    assert ok == {"expired_on": date(2024, 6, 1)}


def test_apply_front_matter_keeps_body_and_drops_invalid_header() -> None:
    good = SimpleNamespace(id="1", content_text=_CN, source_url=None, author=None,
                           published_on=None, effective_on=None, expired_on=None,
                           authority_level=None, tags=None)
    apply_front_matter(good)
    assert good.author == "财政部" and good.content_text.startswith("---")
    bad = SimpleNamespace(id="2", content_text="---\nauthor: 财政部\nsource: javascript:alert(1)\n---\n正文",
                          source_url=None, author=None, published_on=None, effective_on=None,
                          expired_on=None, authority_level=None, tags=None)
    apply_front_matter(bad)
    assert bad.author is None and bad.source_url is None and "正文" in bad.content_text


@settings(max_examples=5)
@given(st.text(max_size=200))
def test_parse_front_matter_never_raises(text: str) -> None:
    """**Validates: Requirements 3.2**"""
    assert isinstance(parse_front_matter(text), dict)


@settings(max_examples=5)
@given(
    a=st.dates(min_value=date(1990, 1, 1), max_value=date(2090, 12, 31)),
    b=st.dates(min_value=date(1990, 1, 1), max_value=date(2090, 12, 31)),
)
def test_expiry_not_before_effective(a: date, b: date) -> None:
    """**Validates: Requirements 3.2**"""
    payload = {"effective_on": a.isoformat(), "expired_on": b.isoformat()}
    if b < a:
        with pytest.raises(ValueError, match="失效日期不能早于生效日期"):
            validate_metadata(payload)
    else:
        got = validate_metadata(payload)
        assert got["effective_on"] == a and got["expired_on"] == b


@settings(max_examples=5)
@given(st.from_regex(r"https://[a-z]{1,8}\.[a-z]{2}/[a-z]{0,8}", fullmatch=True))
def test_https_urls_pass(url: str) -> None:
    """**Validates: Requirements 3.2**"""
    assert validate_metadata({"source_url": url})["source_url"] == url


@settings(max_examples=5)
@given(st.text(min_size=1, max_size=12, alphabet="abcdefghijklmnopqrstuvwxyz"))
def test_javascript_urls_rejected(tail: str) -> None:
    """**Validates: Requirements 3.2**"""
    with pytest.raises(ValueError, match="来源链接只接受 http 或 https"):
        validate_metadata({"source_url": f"javascript:{tail}"})


# ---------------------------------------------------------------------------
# 上传
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def world(tmp_path: Path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'kb.db'}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=_TABLES))
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    folder_id = uuid.uuid4()
    async with factory() as s:
        s.add(KnowledgeFolder(id=folder_id, name="资料", access_level=L.public, created_by=OWNER))
        await s.commit()
    yield SimpleNamespace(factory=factory, folder_id=folder_id, tmp=tmp_path)
    await engine.dispose()


async def _store(world, files: list[_Upload]):
    from app.services import knowledge_upload_service as upload
    from app.services.knowledge_folder_service import KnowledgeDocumentService

    async def _insert(db, svc: KnowledgeDocumentService, **fields):
        async with db.begin_nested():
            return await svc.create_document(**fields)

    with patch.object(upload, "_knowledge_storage_base", lambda _fid: world.tmp):
        async with world.factory() as db:
            return await upload.store_uploaded_files(
                db, world.folder_id, files, SimpleNamespace(id=OWNER), None,
                insert_document=_insert, extract_text=AsyncMock(return_value=None),
                trigger_index_update=AsyncMock(),
            )


async def _doc_by_name(world, name: str) -> KnowledgeDocument:
    async with world.factory() as s:
        return (await s.execute(sa.select(KnowledgeDocument).where(KnowledgeDocument.name == name))).scalar_one()


@pytest.mark.asyncio
async def test_upload_md_applies_front_matter_and_bad_header_stays_empty(world) -> None:
    receipt = await _store(world, [
        _Upload("法规.md", _CN.encode("utf-8")),
        _Upload("坏头.md", "---\nauthor: [\n---\n仍然上传成功\n".encode("utf-8")),
        _Upload("说明.txt", _CN.encode("utf-8")),
    ])
    assert receipt["uploaded"] == 3 and receipt["failed"] == []
    good = await _doc_by_name(world, "法规.md")
    assert good.author == "财政部"
    assert good.source_url == "https://example.com/law"
    assert _day(good.published_on) == date(2024, 1, 2)
    assert _day(good.effective_on) == date(2024, 2, 1)
    assert _day(good.expired_on) == date(2026, 12, 31)
    assert good.authority_level == "law"
    assert good.tags == ["存货", "跌价"]
    assert good.content_text.startswith("---") and "正文仍保留 YAML 头" in good.content_text
    bad = await _doc_by_name(world, "坏头.md")
    assert bad.author is None and bad.authority_level is None and bad.tags is None
    assert "仍然上传成功" in (bad.content_text or "")
    plain = await _doc_by_name(world, "说明.txt")
    assert plain.author is None and plain.source_url is None


# ---------------------------------------------------------------------------
# 接口权限（表驱动）
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def env(tmp_path: Path) -> AsyncGenerator[dict, None]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=_TABLES))
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    ids: dict[str, uuid.UUID] = {}

    def fid(key: str) -> uuid.UUID:
        ids[key] = uuid.uuid4()
        return ids[key]

    async with factory() as s:
        s.add(Project(
            id=P, name="项目P", client_name="客户P", project_type=ProjectType.annual,
            status=ProjectStatus.execution, created_by=OWNER,
        ))
        await s.flush()
        for uid in (OWNER, OTHER, READER):
            s.add(ProjectUser(project_id=P, user_id=uid, role=ProjectUserRole.auditor))
        s.add_all([
            KnowledgeFolder(id=fid("pub"), name="公开", access_level=L.public, created_by=OWNER),
            KnowledgeFolder(id=fid("priv"), name="私有", access_level=L.private, created_by=OWNER),
        ])
        await s.flush()
        s.add_all([
            KnowledgeDocument(id=fid("doc"), folder_id=ids["pub"], name="制度.md", content_text="正文",
                              created_by=OWNER, version=1, source_url="https://keep.example/a"),
            KnowledgeDocument(id=fid("doc_v2"), folder_id=ids["pub"], name="制度.md", content_text="第二版",
                              created_by=OWNER, version=2, previous_version_id=ids["doc"],
                              source_url="https://keep.example/b"),
            KnowledgeDocument(id=fid("priv"), folder_id=ids["priv"], name="私密.md", content_text="私密",
                              created_by=OWNER),
        ])
        await s.commit()

    current = {"actor": ACTORS["owner"]}
    app = FastAPI()
    app.include_router(meta_router)

    async def _override_db():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = lambda: current["actor"]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield {"client": client, "ids": ids, "factory": factory, "as": lambda k: current.update(actor=ACTORS[k])}
    await engine.dispose()


async def _doc(env, key: str) -> KnowledgeDocument:
    async with env["factory"]() as s:
        return (await s.execute(
            sa.select(KnowledgeDocument).where(KnowledgeDocument.id == env["ids"][key])
        )).scalar_one()


@pytest.mark.asyncio
@pytest.mark.parametrize("actor,method,expected", [
    ("owner", "GET", 200),
    ("owner", "PUT", 200),
    ("admin", "GET", 200),
    ("admin", "PUT", 200),
    ("other", "GET", 200),
    ("other", "PUT", 403),
    ("reader", "GET", 200),
    ("reader", "PUT", 403),
])
async def test_metadata_permission_table(env, actor, method, expected) -> None:
    """创建者 / 管理员可写；可读非创建者与只读角色 403。"""
    env["as"](actor)
    path = f"/api/knowledge-library/documents/{env['ids']['doc']}/metadata"
    if method == "GET":
        resp = await env["client"].get(path)
    else:
        resp = await env["client"].put(path, json={"author": "新作者"})
    assert resp.status_code == expected, resp.text
    if expected == 200 and method == "GET":
        assert resp.json()["can_manage"] is (actor in ("owner", "admin"))
        assert resp.json()["source_url"] == "https://keep.example/a"
    if expected == 200 and method == "PUT":
        assert resp.json()["author"] == "新作者" and resp.json()["can_manage"] is True
        assert (await _doc(env, "doc")).author == "新作者"
        assert (await _doc(env, "doc_v2")).author == "新作者"
        assert (await _doc(env, "doc")).source_url == "https://keep.example/a"
        assert (await _doc(env, "doc_v2")).source_url == "https://keep.example/b"
    if expected == 403:
        assert resp.json()["detail"] == _MANAGE_DENIED
        assert (await _doc(env, "doc")).author is None


@pytest.mark.asyncio
@pytest.mark.parametrize("actor,method", [
    ("other", "GET"), ("other", "PUT"), ("admin", "GET"), ("admin", "PUT"),
])
async def test_unreadable_metadata_is_404(env, actor, method) -> None:
    env["as"](actor)
    path = f"/api/knowledge-library/documents/{env['ids']['priv']}/metadata"
    if method == "GET":
        resp = await env["client"].get(path)
    else:
        resp = await env["client"].put(path, json={"author": "不该写上"})
    assert resp.status_code == 404 and resp.json() == NOT_FOUND
    assert (await _doc(env, "priv")).author is None


@pytest.mark.asyncio
async def test_put_clears_only_present_keys_and_rejects_bad_url(env) -> None:
    env["as"]("owner")
    path = f"/api/knowledge-library/documents/{env['ids']['doc']}/metadata"
    bad = await env["client"].put(path, json={
        "source_url": "javascript:alert(1)",
        "author": "不该落库",
        "effective_on": "2024-05-01",
        "expired_on": "2024-01-01",
    })
    assert bad.status_code == 422
    assert bad.json()["detail"] == "来源链接只接受 http 或 https"
    assert (await _doc(env, "doc")).author is None

    order = await env["client"].put(path, json={"effective_on": "2024-05-01", "expired_on": "2024-01-01"})
    assert order.status_code == 422 and "失效日期" in order.json()["detail"]

    ok = await env["client"].put(path, json={"author": "", "tags": ["审计"]})
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["author"] is None and body["tags"] == ["审计"]
    assert body["source_url"] == "https://keep.example/a"
    assert (await _doc(env, "doc_v2")).tags == ["审计"]
    assert (await _doc(env, "doc_v2")).author is None


@pytest.mark.asyncio
async def test_chain_date_conflict_writes_nothing(env) -> None:
    async with env["factory"]() as s:
        await s.execute(sa.update(KnowledgeDocument).where(
            KnowledgeDocument.id == env["ids"]["doc"]
        ).values(effective_on=date(2020, 1, 1)))
        await s.execute(sa.update(KnowledgeDocument).where(
            KnowledgeDocument.id == env["ids"]["doc_v2"]
        ).values(effective_on=date(2025, 1, 1)))
        await s.commit()
    env["as"]("owner")
    resp = await env["client"].put(
        f"/api/knowledge-library/documents/{env['ids']['doc']}/metadata",
        json={"expired_on": "2024-06-01"},
    )
    assert resp.status_code == 422 and "失效日期" in resp.json()["detail"]
    assert (await _doc(env, "doc")).expired_on is None
    assert (await _doc(env, "doc_v2")).expired_on is None


def test_metadata_routes_are_registered() -> None:
    from app.router_registry.system import register_system_routers

    app = FastAPI()
    register_system_routers(app)
    found = {
        (getattr(route, "path", None), method)
        for route in app.routes if hasattr(route, "methods")
        for method in route.methods
    }
    assert ("/api/knowledge-library/documents/{doc_id}/metadata", "GET") in found
    assert ("/api/knowledge-library/documents/{doc_id}/metadata", "PUT") in found

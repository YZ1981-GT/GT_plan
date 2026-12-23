"""底稿关联附件已有新版本 → stale_info 明确提示（2026-12-22 附件联动复盘修复）。

旧版本链里新版本 / 版本回退都是同链新行，底稿关联仍挂在旧行上；``attachment.version_replaced`` 事件
写进治理事件箱却没有消费者 ⇒ 底稿从不知道证据换了版本。改为在读取底稿附件视图时现算。
"""
from __future__ import annotations

import uuid

import pytest
import pytest_asyncio
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.attachment_models import Attachment
from app.models.base import Base
from app.services.workpaper_attachment_stale import build_stale_info

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON

PROJECT_ID = uuid.uuid4()
WP_ID = uuid.uuid4()
WP_META = {"project_id": PROJECT_ID, "prefill_stale": False, "audit_year": 2025}


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=[Attachment.__table__]))
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


async def _row(db: AsyncSession, *, version: int, name: str = "合同.pdf", ref=None, ref_type=None,
               deleted: bool = False, previous=None) -> uuid.UUID:
    att_id = uuid.uuid4()
    db.add(Attachment(
        id=att_id, project_id=PROJECT_ID, file_name=name, file_path=f"p/{att_id}", file_type="pdf",
        file_size=1, version=version, previous_version_id=previous, reference_id=ref,
        reference_type=ref_type, is_deleted=deleted,
    ))
    await db.commit()
    return att_id


@pytest.mark.asyncio
async def test_linked_old_version_is_flagged_with_latest_version(db):
    v1 = await _row(db, version=1)
    v2 = await _row(db, version=2, previous=v1)
    await _row(db, version=3, previous=v2)

    info = await build_stale_info(db, wp_id=WP_ID, attachment_ids=[str(v1)], wp_meta=WP_META)

    assert info["has_stale"] is True and info["level"] == "definite"
    item = info["items"][0]
    assert (item["reason"], item["id"]) == ("attachment_superseded", str(v1))
    assert "已有第 3 版" in item["label"] and "仍关联第 1 版" in item["label"]


@pytest.mark.asyncio
async def test_no_flag_when_latest_version_is_also_linked(db):
    v1 = await _row(db, version=1)
    v2 = await _row(db, version=2, previous=v1)

    info = await build_stale_info(db, wp_id=WP_ID, attachment_ids=[str(v1), str(v2)], wp_meta=WP_META)

    assert info["has_stale"] is False


@pytest.mark.asyncio
async def test_same_name_independent_file_created_earlier_is_not_a_new_version(db):
    """底稿证据入口的同名文件恒为第 1 版（version_chain=False）：先建的同名第 1 版不是「新版本」。"""
    await _row(db, version=1)
    linked = await _row(db, version=1)

    info = await build_stale_info(db, wp_id=WP_ID, attachment_ids=[str(linked)], wp_meta=WP_META)

    assert info["has_stale"] is False


@pytest.mark.asyncio
async def test_linked_latest_with_older_versions_not_flagged(db):
    v1 = await _row(db, version=1)
    v2 = await _row(db, version=2, previous=v1)

    info = await build_stale_info(db, wp_id=WP_ID, attachment_ids=[str(v2)], wp_meta=WP_META)

    assert info["has_stale"] is False


@pytest.mark.asyncio
async def test_middle_version_linked_points_to_latest(db):
    v1 = await _row(db, version=1)
    v2 = await _row(db, version=2, previous=v1)
    await _row(db, version=3, previous=v2)

    info = await build_stale_info(db, wp_id=WP_ID, attachment_ids=[str(v2)], wp_meta=WP_META)

    assert [i["id"] for i in info["items"]] == [str(v2)]
    assert "已有第 3 版" in info["items"][0]["label"] and "仍关联第 2 版" in info["items"][0]["label"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "newer",
    [
        {"version": 2, "deleted": True},                       # 新版本已删除
        {"version": 2, "ref": WP_ID, "ref_type": "working_paper"},  # reference 不同 ⇒ 不同链
        {"version": 2, "name": "合同(2).pdf"},                  # 文件名不同 ⇒ 不同链
        {"version": 1},                                         # 底稿证据入口的独立同名文件（恒为第 1 版）
    ],
)
async def test_other_chains_are_not_flagged(db, newer):
    v1 = await _row(db, version=1)
    await _row(db, **newer)

    info = await build_stale_info(db, wp_id=WP_ID, attachment_ids=[str(v1)], wp_meta=WP_META)

    assert info["has_stale"] is False


@pytest.mark.asyncio
async def test_newer_version_linked_beyond_first_100_counts_as_linked(db):
    """复盘 B10：查询只取前 100 个关联，但「新版本是否也已关联」按全部关联判 —— 第 101 个是第 1 个的新版本 ⇒ 不报。"""
    v1 = await _row(db, version=1)
    others = [await _row(db, version=1, name=f"凭证{i:03d}.pdf") for i in range(99)]
    v2 = await _row(db, version=2, previous=v1)
    linked = [str(v1), *(str(o) for o in others), str(v2)]
    assert len(linked) == 101 and linked[100] == str(v2)

    info = await build_stale_info(db, wp_id=WP_ID, attachment_ids=linked, wp_meta=WP_META)

    assert info["has_stale"] is False, info["items"]

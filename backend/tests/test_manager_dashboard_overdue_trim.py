"""经理看板的底稿计数排除已整张裁剪的底稿（spec page-4xx-and-open-without-write R1.8）。

总数 / 已复核 / 待复核 / 逾期四个数同口径排除，口径同项目看板（``WpProgressService._trimmed_predicate``：
粗裁 ∪ C 类一键裁剪整张底稿）；读裁剪失败按未裁剪统计。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.models  # noqa: F401  — 注册全部表
from app.models.base import Base, ProjectStatus, ProjectType
from app.models.core import Project
from app.models.workpaper_models import WorkingPaper, WpFileStatus, WpIndex, WpSourceType
from app.services import sheet_trim_state
from app.services.manager_dashboard_service import ManagerDashboardService

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON
_engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)


@pytest_asyncio.fixture
async def db() -> AsyncSession:
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session


async def _seed(db: AsyncSession) -> uuid.UUID:
    pid = uuid.uuid4()
    db.add(Project(id=pid, name="【测试】经理看板裁剪", client_name="C", project_type=ProjectType.annual,
                   status=ProjectStatus.execution, created_by=uuid.uuid4()))
    old = (datetime.now(timezone.utc) - timedelta(days=40)).replace(tzinfo=None)
    # C1 粗裁、D2-1 C 类整张裁剪；D2 未复核且逾期、E1 已复核
    for code, status in (("C1", WpFileStatus.draft), ("D2", WpFileStatus.draft),
                         ("D2-1", WpFileStatus.review_passed), ("E1", WpFileStatus.review_passed)):
        idx = WpIndex(id=uuid.uuid4(), project_id=pid, wp_code=code, wp_name=f"WP {code}", audit_cycle=code[0])
        db.add(idx)
        db.add(WorkingPaper(id=uuid.uuid4(), project_id=pid, wp_index_id=idx.id, file_path="/tmp/t.xlsx",
                            source_type=WpSourceType.template, status=status, created_at=old))
    await db.flush()
    return pid


class _Judge:
    """整张底稿裁剪判定替身（真实判定见 sheet_trim_state.WorkpaperTrimJudge 与 c_class_trim/test_workpaper_trim_judge）。"""

    def __init__(self, codes):
        self.codes = {c.upper() for c in codes}

    def is_trimmed(self, code):
        return str(code or "").upper() in self.codes


def _patch_trims(monkeypatch, *, broken: bool = False) -> None:
    async def judge(_db, _pid):
        if broken:
            raise RuntimeError("trim table missing")
        return _Judge({"C1", "d2-1"})  # C1 粗裁；D2-1 打开后的页签全部已裁

    monkeypatch.setattr(sheet_trim_state, "load_workpaper_trim_judge", judge)


async def _card(db: AsyncSession, pid: uuid.UUID) -> dict:
    svc = ManagerDashboardService(db)
    svc._get_cache = AsyncMock(return_value=None)  # type: ignore[method-assign]
    svc._set_cache = AsyncMock()  # type: ignore[method-assign]
    user = type("U", (), {"id": uuid.uuid4()})()
    overview = await svc.get_overview(user, project_ids=[pid])
    return next(c for c in overview["projects"] if c["id"] == str(pid))


@pytest.mark.asyncio
async def test_counts_exclude_trimmed_workpapers(db, monkeypatch):
    pid = await _seed(db)
    _patch_trims(monkeypatch)
    card = await _card(db, pid)
    assert card["total_workpapers"] == 2       # D2、E1
    assert card["passed_workpapers"] == 1      # E1（D2-1 已裁剪不计）
    assert card["overdue_count"] == 1          # D2（C1 已裁剪不计）
    assert card["completion_rate"] == 50.0


@pytest.mark.asyncio
async def test_counts_everything_when_trim_read_fails(db, monkeypatch):
    pid = await _seed(db)
    _patch_trims(monkeypatch, broken=True)
    card = await _card(db, pid)
    assert card["total_workpapers"] == 4
    assert card["passed_workpapers"] == 2
    assert card["overdue_count"] == 2          # C1、D2

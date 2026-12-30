"""逾期底稿清单不含已整张裁剪的底稿（spec page-load-recovery-overdue-new-window R3.1）。

裁剪口径与 ``get_progress`` 的「底稿总数（裁剪后）」相同：粗裁 ∪ C 类一键裁剪的整张底稿；读裁剪失败按未裁剪统计。
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.models.core  # noqa: F401
import app.models.workpaper_models  # noqa: F401
from app.models.base import Base
from app.models.core import Project, ProjectStatus
from app.models.workpaper_models import WorkingPaper, WpFileStatus, WpIndex, WpSourceType
from app.services import sheet_trim_state
from app.services.wp_progress_service import WpProgressService

from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON

_engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)


@pytest_asyncio.fixture
async def db() -> AsyncSession:
    tables = [Project.__table__, WpIndex.__table__, WorkingPaper.__table__]
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all, tables=tables)
        await conn.run_sync(Base.metadata.create_all, tables=tables)
    factory = async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session


async def _seed(db, codes):
    p = Project(id=uuid.uuid4(), name="【测试】逾期", client_name="C", status=ProjectStatus.execution)
    db.add(p)
    old = datetime.now(timezone.utc) - timedelta(days=30)
    for code in codes:
        idx = WpIndex(id=uuid.uuid4(), project_id=p.id, wp_code=code, wp_name=f"WP {code}", audit_cycle=code[0],
                      created_at=old)
        db.add(idx)
        db.add(WorkingPaper(id=uuid.uuid4(), project_id=p.id, wp_index_id=idx.id, file_path="/tmp/t.xlsx",
                            source_type=WpSourceType.template, status=WpFileStatus.draft))
    await db.flush()
    return p.id


class _Judge:
    """整张底稿裁剪判定替身（真实判定见 sheet_trim_state.WorkpaperTrimJudge 与 c_class_trim/test_workpaper_trim_judge）。"""

    def __init__(self, codes):
        self.codes = {c.upper() for c in codes}

    def is_trimmed(self, code):
        return str(code or "").upper() in self.codes


@pytest.mark.asyncio
async def test_overdue_excludes_trimmed_workpapers(db, monkeypatch):
    pid = await _seed(db, ["C1", "D2", "D2-1", "E1"])

    async def judge(_db, _pid):
        return _Judge({"C1", "d2-1"})  # C1 粗裁；D2-1 打开后的页签全部已裁（大小写不敏感）

    monkeypatch.setattr(sheet_trim_state, "load_workpaper_trim_judge", judge)

    codes = sorted(r["wp_code"] for r in await WpProgressService(db).get_overdue(pid))
    assert codes == ["D2", "E1"]


@pytest.mark.asyncio
async def test_overdue_counts_all_when_trim_read_fails(db, monkeypatch):
    pid = await _seed(db, ["C1", "D2"])

    async def broken(_db, _pid):
        raise RuntimeError("trim table missing")

    monkeypatch.setattr(sheet_trim_state, "load_workpaper_trim_judge", broken)

    codes = sorted(r["wp_code"] for r in await WpProgressService(db).get_overdue(pid))
    assert codes == ["C1", "D2"]

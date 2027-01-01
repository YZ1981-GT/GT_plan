"""Word 附注导出提醒：刷新未完成 / 章节过期 / 随裁剪标不适用但有数据（spec trim-refresh-sampling-defect-closure R6 / T7）。"""
from __future__ import annotations

import ast
import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.models.base import Base
from app.models.platform_job_models import PlatformJob
from app.models.report_models import DisclosureNote
from app.services import note_export_freshness as mod
from app.services.note_export_freshness import freshness_warnings
from app.services.procedure_trim_note_linkage import LINEAGE_KEY

PID = uuid.uuid4()
YEAR = 2025
TABLE = {"rows": [{"label": "银行存款", "values": [100.0]}]}


@pytest.fixture
async def factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


def _job(operation: str, status: str, year: int | None = YEAR, project=PID) -> PlatformJob:
    return PlatformJob(operation=operation, project_id=project, actor_id=uuid.uuid4(),
                       idempotency_key=uuid.uuid4().hex, request_hash="0" * 64,
                       payload_ref={"year": year} if year is not None else {}, status=status)


def _note(section: str, *, stale=False, empty=False, linkage=False, table=None, order=0) -> DisclosureNote:
    return DisclosureNote(project_id=PID, year=YEAR, note_section=section, section_title=f"标题{section}",
                          is_stale=stale, is_empty=empty, sort_order=order, table_data=table,
                          template_lineage={LINEAGE_KEY: {"cycles": ["G"]}} if linkage else None)


async def _warnings(factory, *items, **kwargs) -> list[str]:
    async with factory() as s:
        s.add_all(items)
        await s.commit()
    async with factory() as s:
        return await freshness_warnings(s, PID, YEAR, **kwargs)


async def test_no_warnings_when_all_fresh(factory):
    assert await _warnings(factory, _note("五、1"), _job("formula_hub_refresh", "succeeded")) == []


async def test_active_refresh_jobs_of_this_year(factory):
    out = await _warnings(
        factory,
        _job("formula_hub_refresh", "queued"), _job("formula_hub_refresh", "queued"),
        _job("headless_note_refresh", "running"), _job("headless_note_refresh", "retry_wait"),
        _job("formula_hub_refresh", "running", year=2024),        # 别的年度
        _job("formula_hub_refresh", "failed"),                    # 已结束
        _job("formula_push", "running"),                          # 不改附注
        _job("formula_hub_refresh", "running", project=uuid.uuid4()),
    )
    assert out == ["本项目 2025 年度有刷新任务未完成（统一刷新排队中 2 个、附注离屏刷新运行中 1 个、"
                   "附注离屏刷新等待重试 1 个），附注可能还不是最新，建议刷新完成后重新导出。"]


async def test_stale_sections_filtered_by_selection(factory):
    items = [_note("五、1", stale=True, order=1), _note("五、2", stale=True, order=2), _note("五、3", order=3)]
    out = await _warnings(factory, *items)
    assert len(out) == 1 and "有 2 个附注章节已过期" in out[0] and "五、1 标题五、1、五、2 标题五、2" in out[0]
    async with factory() as s:
        picked = await freshness_warnings(s, PID, YEAR, ["五、2", "五、3"])
    assert len(picked) == 1 and "有 1 个" in picked[0] and "五、1" not in picked[0]


async def test_stale_can_be_skipped_for_deliverable(factory):
    assert await _warnings(factory, _note("五、1", stale=True), include_stale=False) == []


async def test_linkage_marked_section_with_data_is_reported(factory):
    out = await _warnings(
        factory,
        _note("五、7", empty=True, linkage=True, table=TABLE),   # 随裁剪标不适用、现在有数 ⇒ 提醒
        _note("五、8", empty=True, linkage=True),                # 随裁剪标不适用、没数 ⇒ 正常
        _note("五、9", empty=True, table=TABLE),                 # 审计师手工标的 ⇒ 不提醒
    )
    assert len(out) == 1 and "五、7 标题五、7" in out[0] and "本次没有导出" in out[0]
    assert "五、8" not in out[0] and "五、9" not in out[0]


async def test_long_list_is_shortened(factory):
    out = await _warnings(factory, *[_note(f"五、{i}", stale=True, order=i) for i in range(1, 9)])
    assert "等 8 个" in out[0] and "五、6" not in out[0]


async def test_one_failing_check_keeps_the_others(factory, monkeypatch):
    async def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(mod, "_stale_sections", boom)
    out = await _warnings(factory, _note("五、1", stale=True), _job("formula_hub_refresh", "running"))
    assert len(out) == 1 and "统一刷新运行中 1 个" in out[0]


ROUTERS = Path(__file__).resolve().parents[1] / "app" / "routers"


def _function_source(path: Path, name: str) -> str:
    source = path.read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return ast.get_source_segment(source, node) or ""
    raise AssertionError(f"{path.name} 没有 {name}")


@pytest.mark.parametrize("path, func, needle", [
    (ROUTERS / "disclosure_notes.py", "export_word", "meta.delivery_warnings[:0] = await freshness_warnings("),
    (ROUTERS / "note_export.py", "export_word", "meta.delivery_warnings[:0] = await freshness_warnings("),
    (ROUTERS / "deliverable.py", "_note_delivery_warnings", "include_stale=False"),
])
def test_export_entries_append_freshness_warnings(path, func, needle):
    """三个附注 Word 入口都接入（交付中心过期章节已在确认框列出，不重复）。"""
    body = _function_source(path, func)
    assert "freshness_warnings(" in body and needle in body


# ─── C 类裁剪科目附注提醒 ─────────────────────────────────────────────────


async def test_trimmed_account_notes_reported(factory, monkeypatch):
    """C 类裁剪裁掉的科目有附注章节且有数据时，导出提醒。"""
    from app.services import sheet_trim_state as sts

    class FakeJudge:
        def is_trimmed(self, wp_code):
            return str(wp_code).upper() == "E1"

    async def _fake_judge(db, pid):
        return FakeJudge()

    monkeypatch.setattr(sts, "try_load_workpaper_trim_judge", _fake_judge)
    # E1 对应的附注章节（DEFAULT_WP_MAPPING 里 "五、1" -> "E1"），有数据
    out = await _warnings(
        factory,
        _note("五、1", table=TABLE),      # E1 已裁，有数据 ⇒ 应提醒
        _note("五、3"),                    # 其他科目，不应提醒
    )
    trimmed_warns = [w for w in out if "C 类裁剪" in w]
    assert len(trimmed_warns) == 1
    assert "五、1" in trimmed_warns[0]
    assert "五、3" not in trimmed_warns[0]


async def test_trimmed_account_notes_no_warning_when_no_data(factory, monkeypatch):
    """已裁科目的附注章节没有数据（is_empty=True）时不提醒。"""
    from app.services import sheet_trim_state as sts

    class FakeJudge:
        def is_trimmed(self, wp_code):
            return str(wp_code).upper() == "E1"

    async def _fake_judge(db, pid):
        return FakeJudge()

    monkeypatch.setattr(sts, "try_load_workpaper_trim_judge", _fake_judge)
    out = await _warnings(
        factory,
        _note("五、1", empty=True),  # E1 已裁，但 is_empty=True ⇒ 不提醒
    )
    trimmed_warns = [w for w in out if "C 类裁剪" in w]
    assert len(trimmed_warns) == 0

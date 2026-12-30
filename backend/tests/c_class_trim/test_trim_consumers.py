"""其余流程统一读整张底稿裁剪判定（spec trim-refresh-sampling-defect-closure R8 / T9）。

QC 汇总、归档完整性、委派、导出包、批量页签导出都按 :class:`WorkpaperTrimJudge` 排除整张已裁剪的底稿。
SQLite 真 ORM：F1-6 整册只有一张页签且已裁（整张已裁），D2 不裁。
"""
from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON

import app.models  # noqa: E402, F401
from app.models.base import Base, ProjectStatus  # noqa: E402
from app.models.core import Project  # noqa: E402
from app.models.procedure_models import WorkpaperSheetTrim  # noqa: E402
from app.models.workpaper_models import WorkingPaper, WpIndex, WpSourceType, WpStatus  # noqa: E402
from app.models.workpaper_models import WorkpaperSheetClassification as Cls  # noqa: E402
from app.services import sheet_trim_state as sts  # noqa: E402

pytestmark = pytest.mark.asyncio
REASON = "C 类业务按简化方案裁剪"


@pytest.fixture
async def world():
    sts.reset_workbook_cache()
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    project = Project(id=uuid.uuid4(), name="【测试】裁剪消费方", client_name="【测试】裁剪消费方",
                      status=ProjectStatus.execution, template_type="soe", report_scope="standalone", audit_year=2025)
    wp: dict[str, uuid.UUID] = {}
    async with factory() as s:
        s.add(project)
        await s.flush()
        for code, status in (("F1-6", WpStatus.not_started), ("D2", WpStatus.in_progress)):
            idx = WpIndex(project_id=project.id, wp_code=code, wp_name=f"底稿{code}", audit_cycle=code[0], status=status)
            s.add(idx)
            await s.flush()
            paper = WorkingPaper(project_id=project.id, wp_index_id=idx.id, file_path="",
                                 source_type=WpSourceType.template, file_version=1)
            s.add(paper)
            await s.flush()
            wp[code] = paper.id
        s.add_all([Cls(wp_code="F1-6", sheet_name="关联方及交易检查表F1-6"), Cls(wp_code="D2", sheet_name="审定表D2-1"),
                   WorkpaperSheetTrim(project_id=project.id, trim_key="F1-6", kind="sheet", account_code="F1",
                                      reason=REASON)])
        await s.commit()
    yield {"factory": factory, "pid": project.id, "wp": wp}
    sts.reset_workbook_cache()
    await engine.dispose()


async def _boom(*_a, **_k):
    raise RuntimeError("boom")


# ─── 共用：working_paper id → 理由 ─────────────────────────────────────────


async def test_trimmed_workpaper_ids(world, monkeypatch):
    f16, d2 = str(world["wp"]["F1-6"]), str(world["wp"]["D2"])
    async with world["factory"]() as s:
        assert await sts.trimmed_workpaper_ids(s, world["pid"]) == {f16: REASON}
        assert await sts.trimmed_workpaper_ids(s, world["pid"], [d2, "不是 id"]) == {}
        assert await sts.trimmed_workpaper_ids(s, world["pid"], []) == {}
    monkeypatch.setattr(sts, "load_sheet_trim_state", _boom)
    async with world["factory"]() as s:
        assert await sts.trimmed_workpaper_ids(s, world["pid"]) == {}  # 读不到 ⇒ 按未裁剪
        with pytest.raises(RuntimeError):
            await sts.trimmed_workpaper_ids(s, world["pid"], strict=True)


# ─── QC 汇总 ──────────────────────────────────────────────────────────────


async def test_qc_summary_excludes_trimmed(world, monkeypatch):
    from app.services.qc_engine import QCEngine

    async with world["factory"]() as s:
        summary = await QCEngine().get_project_summary(s, world["pid"])
    assert (summary["total_workpapers"], summary["not_started"], summary["not_checked"], summary["trimmed"]) == (1, 0, 1, 1)
    monkeypatch.setattr(sts, "load_sheet_trim_state", _boom)  # 读不到判定 ⇒ 全部计入
    async with world["factory"]() as s:
        summary = await QCEngine().get_project_summary(s, world["pid"])
    assert (summary["total_workpapers"], summary["not_started"], summary["not_checked"], summary["trimmed"]) == (2, 1, 2, 0)


# ─── 归档完整性 ────────────────────────────────────────────────────────────


@pytest.fixture
def archive(monkeypatch):
    from app.services import archive_completeness_evidence as ace
    from app.services import archive_completeness_service as svc

    async def none(*_a, **_k):
        return []

    async def stale(db, project_id):
        return [svc.CheckItem(wp_code=c, wp_name=c, assignee=None, status="stale") for c in ("F1-6", "D2")]

    async def evidence(*_a, **_k):
        return [], [], []

    for name in ("_check_unresolved_reviews", "_check_sampling_records", "_resolve_assignee_names"):
        monkeypatch.setattr(svc, name, none)
    monkeypatch.setattr(svc, "_check_stale", stale)
    for name in ("check_missing_files", "check_unconfirmed_ocr", "check_orphan_files"):
        monkeypatch.setattr(ace, name, none)
    monkeypatch.setattr(ace, "check_evidence_detail", evidence)
    return svc


def _codes(report, category):
    return sorted(i.wp_code for c in report.categories if c.category == category for i in c.items)


async def test_archive_report_ignores_trimmed_workpapers(world, archive):
    async with world["factory"]() as s:
        report = await archive.get_archive_completeness_report(s, world["pid"])
    assert _codes(report, "unsigned") == ["D2"]
    assert _codes(report, "stale") == ["D2"]


async def test_archive_report_without_judge_keeps_everything(world, archive, monkeypatch):
    monkeypatch.setattr(sts, "load_sheet_trim_state", _boom)
    async with world["factory"]() as s:
        report = await archive.get_archive_completeness_report(s, world["pid"])
    assert _codes(report, "unsigned") == ["D2", "F1-6"]
    assert _codes(report, "stale") == ["D2", "F1-6"]


async def test_archive_missing_workpaper_that_is_trimmed_is_not_missing(world, archive):
    from sqlalchemy import update

    async with world["factory"]() as s:
        await s.execute(update(WorkingPaper).values(is_deleted=True))  # 两张底稿都进了回收站
        await s.commit()
    async with world["factory"]() as s:
        report = await archive.get_archive_completeness_report(s, world["pid"])
    assert _codes(report, "missing") == ["D2"]


# ─── 委派 ─────────────────────────────────────────────────────────────────


class _Guard:
    def __init__(self, db):
        from app.services.wp_visibility.delegation_guard import DelegationGuardMixin

        self.db = db
        self._trim_scope_cache = {}
        self._mixin = DelegationGuardMixin

    async def reject(self, project_id, wp_code):
        return await self._mixin._reject_if_trimmed(self, project_id, wp_code)


@pytest.fixture
def no_coarse(monkeypatch):
    from app.services import procedure_scope_retention as psr

    async def empty(db, project_id):
        return psr.TrimmedScope.from_rows([])

    monkeypatch.setattr(psr, "load_trimmed_scope", empty)


async def test_delegation_rejects_whole_trimmed_workpaper(world, no_coarse):
    from app.services.wp_visibility.delegation_guard import DelegationError, DelegationRejectReason

    async with world["factory"]() as s:
        guard = _Guard(s)
        await guard.reject(world["pid"], "D2")
        with pytest.raises(DelegationError) as err:
            await guard.reject(world["pid"], "F1-6")
    assert err.value.reason is DelegationRejectReason.trimmed and err.value.http_status == 409
    assert "已整张裁剪" in str(err.value) and REASON in str(err.value)


async def test_delegation_fails_closed_when_judge_unavailable(world, no_coarse, monkeypatch):
    from app.services.wp_visibility.delegation_guard import DelegationError, DelegationRejectReason

    monkeypatch.setattr(sts, "load_sheet_trim_state", _boom)
    async with world["factory"]() as s:
        with pytest.raises(DelegationError) as err:
            await _Guard(s).reject(world["pid"], "D2")
    assert err.value.reason is DelegationRejectReason.trim_scope_unavailable and err.value.http_status == 503


# ─── 导出包（异步 ZIP）──────────────────────────────────────────────────────


@pytest.fixture
def export_env(monkeypatch):
    from app.routers import batch_export_progress as router
    from app.services.wp_visibility import entry_integration

    created: list[dict] = []

    def visible_filter(*_a, **_k):
        async def visible(wp_id, sheet):
            return True
        return visible

    async def create(db, **kwargs):
        created.append(kwargs)
        return SimpleNamespace(id=uuid.uuid4(), progress_total=kwargs["progress_total"], status="queued"), True

    monkeypatch.setattr(entry_integration, "make_bulk_visible_filter", visible_filter)
    monkeypatch.setattr(router.jobs, "create_or_get_job", create)
    return router, created


async def test_export_pack_skips_trimmed(world, export_env):
    router, created = export_env
    f16, d2 = str(world["wp"]["F1-6"]), str(world["wp"]["D2"])
    async with world["factory"]() as s:
        resp = await router.batch_export_async(world["pid"], router.BatchExportAsyncRequest(wp_ids=[f16, d2]), s,
                                               SimpleNamespace(id=uuid.uuid4()))
    assert (resp.total, resp.skipped_trimmed) == (1, 1)
    assert created[0]["payload_ref"] == {"wp_ids": [d2]}


async def test_export_pack_all_trimmed_is_conflict(world, export_env):
    from fastapi import HTTPException

    router, created = export_env
    async with world["factory"]() as s:
        with pytest.raises(HTTPException) as err:
            await router.batch_export_async(world["pid"], router.BatchExportAsyncRequest(
                wp_ids=[str(world["wp"]["F1-6"])]), s, SimpleNamespace(id=uuid.uuid4()))
    assert err.value.status_code == 409 and "均已整张裁剪" in err.value.detail and created == []


# ─── 批量页签导出 ──────────────────────────────────────────────────────────


async def test_bulk_export_skips_trimmed_tabs(world):
    from app.services.bulk_tab.bulk_export_extras import SKIP_REASON_ADVICE, SKIP_REASON_LABELS, split_trimmed_entries

    entries = [SimpleNamespace(addr_id="F1-6/F1-6/x", sheet_code="F1-6", sheet_name="关联方及交易检查表F1-6",
                               parent_wp_code="F1"),
               SimpleNamespace(addr_id="D2/D2-1/x", sheet_code="D2-1", sheet_name="审定表D2-1", parent_wp_code="D2")]
    manifest = SimpleNamespace(skipped=[])
    async with world["factory"]() as s:
        kept = await split_trimmed_entries(s, world["pid"], entries, manifest)
    assert [e.sheet_code for e in kept] == ["D2-1"]
    assert [(m.sheet_code, m.skip_reason) for m in manifest.skipped] == [("F1-6", "trimmed")]
    assert SKIP_REASON_LABELS["trimmed"] == "已裁剪" and "{n}" in SKIP_REASON_ADVICE["trimmed"]


async def test_bulk_export_without_state_exports_all(world, monkeypatch):
    from app.services.bulk_tab.bulk_export_extras import split_trimmed_entries

    monkeypatch.setattr(sts, "load_sheet_trim_state", _boom)
    entries = [SimpleNamespace(addr_id="a", sheet_code="F1-6", sheet_name="关联方及交易检查表F1-6", parent_wp_code="F1")]
    manifest = SimpleNamespace(skipped=[])
    async with world["factory"]() as s:
        assert await split_trimmed_entries(s, world["pid"], entries, manifest) == entries
    assert manifest.skipped == []

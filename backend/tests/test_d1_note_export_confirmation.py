"""独立 Word 确认协议，完全隔离数据库与外部存储。"""
from __future__ import annotations

import copy
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.database import get_db
from app.deps import get_current_user
from app.models.base import UserRole
from app.services import d1_note_export_confirmation as service
from app.services.note_export_confirmation_api import prepare_confirmed_note_export
from tests.test_deliverable_note_consistency import _sample_sources, _two_period_sample

PROJECT = uuid4()
USER = uuid4()
REAL_LOAD_CROSS_SOURCES = service.load_d1_cross_sources


class _Savepoint:
    def __init__(self, log):
        self.log = log

    async def __aenter__(self):
        self.log.append("begin_nested")

    async def __aexit__(self, *exc):
        self.log.append("exit" if exc[0] is None else "rollback")
        return False


def world():
    project = SimpleNamespace(id=PROJECT, template_type="soe", report_scope="standalone", amount_unit="yuan",
                              wizard_state={}, client_name="测试公司", name="测试公司")
    note = SimpleNamespace(id=uuid4(), note_section="八、4", section_title="应收票据", sort_order=4,
                           text_content=None, table_data=_two_period_sample(), guidance_text=None,
                           source_template="soe", status="draft", is_empty=False, updated_at=None,
                           is_deleted=False)
    log: list[str] = []
    db = SimpleNamespace(execute=AsyncMock(side_effect=lambda stmt: SimpleNamespace(all=lambda: [(project, note)])),
                         begin_nested=lambda: _Savepoint(log), log=log)
    return project, note, db


@pytest.fixture(autouse=True)
def cross_sources(monkeypatch):
    """同期对照两侧来源默认取真实样本（试算表 = 分类表、D1-1 = 主表）；用例可改它。"""
    sources = _sample_sources()
    calls = []

    async def fake(db, project_id, year):
        calls.append((project_id, year))
        return copy.deepcopy(sources)

    monkeypatch.setattr(service, "load_d1_cross_sources", fake)
    return SimpleNamespace(sources=sources, calls=calls)


async def capture(db, **kwargs):
    return await service.capture_d1_note_export_snapshot(
        db, project_id=PROJECT, year=2025, entrypoint="test", **kwargs,
    )


@pytest.mark.asyncio
async def test_single_query_copies_checked_data_and_unit():
    project, note, db = world()
    snap = await capture(db)
    db.execute.assert_awaited_once()
    assert snap.notes[0] is not note
    assert snap.notes[0].table_data == note.table_data
    note.table_data.clear()
    project.amount_unit = "wan"
    assert snap.notes[0].table_data
    assert snap.unit_policy.unit == "yuan"
    assert snap.project.amount_unit == "yuan"
    assert [f["difference"] for f in snap.d1_findings if f["metric"] == "账面价值"] == ["-2847711.97", "-762867.75"]


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["amount", "unit", "excluded", "title", "updated", "scope"])
async def test_changed_snapshot_requires_new_confirmation(change):
    project, note, db = world()
    first = await capture(db)
    token = service.make_confirmation_token(first, user_id=USER, year=2025, entrypoint="test")
    if change == "amount":
        note.table_data["sub_table_data"]["应收票据分类"][0]["end_book_value"] = 1
    elif change == "unit":
        project.amount_unit = "wan"
    elif change == "excluded":
        note.table_data["_export_disabled_sub_tables"] = ["应收票据分类"]
    elif change == "title":
        note.section_title = "票据"
    elif change == "updated":
        note.updated_at = "new-version"
    else:
        project.report_scope = "consolidated"
    current = await capture(db)
    assert current.digest != first.digest
    assert not service.confirmation_matches(current, project_id=PROJECT, user_id=USER, year=2025,
                                            entrypoint="test", confirmation_token=token)


@pytest.mark.asyncio
async def test_token_binds_user_year_scope_endpoint_and_expiry(monkeypatch):
    _, _, db = world()
    snap = await capture(db)
    token = service.make_confirmation_token(snap, user_id=USER, year=2025, entrypoint="test")
    args = dict(project_id=PROJECT, user_id=USER, year=2025, entrypoint="test", confirmation_token=token)
    assert service.confirmation_matches(snap, **args)
    for field, changed in {"user_id": uuid4(), "year": 2024, "entrypoint": "other", "selected_sections": ["八、4"], "skip_empty": True}.items():
        assert not service.confirmation_matches(snap, **{**args, field: changed})
    assert not service.confirmation_matches(snap, **{**args, "confirmation_token": token + "tampered"})
    monkeypatch.setattr(service.time, "time", lambda: 99999999999)
    assert not service.confirmation_matches(snap, **args)


@pytest.mark.asyncio
async def test_d1_only_skips_readiness_and_keeps_success_docx_semantics(monkeypatch):
    _, note, db = world()
    readiness = AsyncMock(side_effect=AssertionError("不得读无关就绪度"))
    monkeypatch.setattr("app.services.note_export_confirmation_api.check_note_consistency", readiness)
    with pytest.raises(Exception) as pending:
        await prepare_confirmed_note_export(db, project_id=PROJECT, user_id=USER, year=2025,
                                            entrypoint="test", confirmation_token=None)
    assert pending.value.status_code == 409
    detail = pending.value.detail
    second = await prepare_confirmed_note_export(db, project_id=PROJECT, user_id=USER, year=2025,
                                                 entrypoint="test", confirmation_token=detail["confirmation_token"])
    assert not second.requires_confirmation
    note.is_empty = True
    with pytest.raises(Exception) as stale:
        await prepare_confirmed_note_export(db, project_id=PROJECT, user_id=USER, year=2025,
                                            entrypoint="test", confirmation_token=detail["confirmation_token"])
    assert stale.value.detail["error_code"] == "D1_NOTE_EXPORT_CONFIRMATION_STALE"
    assert stale.value.detail["d1_findings"] == []
    readiness.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("entry", ["editor", "dialog"])
async def test_two_http_downloads_confirm_change_reconfirm_and_real_docx(monkeypatch, entry):
    from app.routers import disclosure_notes, note_export
    from docx import Document
    from io import BytesIO

    project, note, db = world()
    app = FastAPI()
    app.include_router(disclosure_notes.router if entry == "editor" else note_export.router)
    async def dependency_db():
        yield db
    app.dependency_overrides[get_db] = dependency_db
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=USER, role=UserRole.admin)
    monkeypatch.setattr(disclosure_notes if entry == "editor" else note_export, "_guard_action", AsyncMock())
    url = f"/api/disclosure-notes/{PROJECT}/2025/export-word" if entry == "editor" else f"/api/projects/{PROJECT}/notes/export-word"
    body = {} if entry == "editor" else {"year": 2025}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        first = await client.post(url, json=body)
        assert first.status_code == 409
        token = first.json()["detail"]["confirmation_token"]
        assert "Content-Disposition" not in first.headers
        project.amount_unit = "wan"
        changed = await client.post(url, json={**body, "confirmation_token": token})
        assert changed.status_code == 409
        assert changed.json()["detail"]["error_code"] == "D1_NOTE_EXPORT_CONFIRMATION_STALE"
        token = changed.json()["detail"]["confirmation_token"]
        result = await client.post(url, json={**body, "confirmation_token": token})
        assert result.status_code == 200, result.text[:200]
        assert "officedocument.wordprocessingml.document" in result.headers["content-type"]
        assert "attachment" in result.headers["content-disposition"]
        assert result.content[:2] == b"PK"
        # 两个下载入口出交付版（模板排版，spec note-word-export-entry-unification D1=A）：每节包在内容控件里，
        # python-docx 的 doc.tables 不下钻 ⇒ 按单元格元素递归取文字
        from docx.oxml.ns import qn

        doc = Document(BytesIO(result.content))
        cells = ["".join(t.text or "" for t in tc.iter(qn("w:t"))) for tc in doc.element.body.iter(qn("w:tc"))]
        assert "1,619.92" in cells and "12,775.02" in cells
        # 渲染没有改写已存表，也没有自行同步或提交。
        assert note.table_data == _two_period_sample()


# ─── 同期对照：试算表 vs 分类表、D1-1 审定表 vs 主表 ─────────────────────────────


def _book(findings, comparison=None):
    return {f["period"]: f for f in findings if f.get("comparison") == comparison and f["metric"] == "账面价值"}


@pytest.mark.asyncio
async def test_cross_sources_agree_so_main_category_gap_is_attributed(cross_sources):
    from app.services.d1_note_table_consistency import ATTRIBUTION_REASON

    _, _, db = world()
    snap = await capture(db)
    assert cross_sources.calls == [(PROJECT, 2025)]
    assert not [f for f in snap.d1_findings if f.get("comparison")]
    book = _book(snap.d1_findings)
    assert {p: f["difference"] for p, f in book.items()} == {"期末": "-2847711.97", "期初": "-762867.75"}
    assert {f["reason"] for f in book.values()} == {ATTRIBUTION_REASON}


@pytest.mark.asyncio
async def test_tb_unequal_to_category_reports_gap_and_drops_attribution(cross_sources):
    cross_sources.sources["tb"] = {"期末": 19046910.15, "期初": 128513000.00}
    _, _, db = world()
    snap = await capture(db)
    tb, = _book(snap.d1_findings, "tb_vs_category").values()
    assert (tb["period"], tb["difference"], tb["main_table"]) == ("期初", "-68.71", "试算表 1121−1231-01")
    book = _book(snap.d1_findings)
    assert "reason" not in book["期初"] and "reason" in book["期末"]


@pytest.mark.asyncio
async def test_tb_change_invalidates_confirmation_token(cross_sources):
    _, _, db = world()
    first = await capture(db)
    token = service.make_confirmation_token(first, user_id=USER, year=2025, entrypoint="test")
    assert service.confirmation_matches(first, project_id=PROJECT, user_id=USER, year=2025,
                                        entrypoint="test", confirmation_token=token)
    for key, value in (("tb", {"期末": 19046910.15, "期初": 128513068.72}),
                       ("d1_1", {"期末": 16199198.19, "期初": 127750200.96})):
        original = copy.deepcopy(cross_sources.sources[key])
        cross_sources.sources[key] = value
        current = await capture(db)
        assert current.digest != first.digest
        assert not service.confirmation_matches(current, project_id=PROJECT, user_id=USER, year=2025,
                                                entrypoint="test", confirmation_token=token)
        cross_sources.sources[key] = original
    assert (await capture(db)).digest == first.digest


@pytest.mark.asyncio
async def test_empty_note_does_not_read_cross_sources(cross_sources):
    _, note, db = world()
    note.is_empty = True
    snap = await capture(db)
    assert snap.d1_findings == [] and cross_sources.calls == []


_NO_BS = (None, "本年度资产负债表没有 BS-005 行（报表未生成）")


def _patch_loader_deps(monkeypatch, *, wp_ids, tb, bs=_NO_BS):
    from app.services.formula_hub import linkage_fcycle
    from app.services.formula_push import sources as push_sources

    monkeypatch.setattr(service, "load_d1_cross_sources", REAL_LOAD_CROSS_SOURCES)

    async def read_bs(db, project_id, year):  # 报表行的真实读取在 tests/test_d1_baseline.py（SQLite 真表）
        return bs

    monkeypatch.setattr(service, "_read_bs_net", read_bs)

    async def find_wp_ids(db, project_id, code):
        assert code == "D1"
        if isinstance(wp_ids, Exception):
            raise wp_ids
        return wp_ids

    async def load_tb_audited(db, project_id, year, codes):
        assert tuple(codes) == ("1121", "1231-01")
        return tb

    monkeypatch.setattr(linkage_fcycle, "find_wp_ids", find_wp_ids)
    monkeypatch.setattr(push_sources, "load_tb_audited", load_tb_audited)


@pytest.mark.asyncio
async def test_real_loader_without_d1_paper_or_tb_reports_unknown(monkeypatch):
    from app.services.formula_push.sources import TbAuditedSnapshot

    _patch_loader_deps(monkeypatch, wp_ids=[], tb=TbAuditedSnapshot(tb_data={}, available=False))
    _, _, db = world()
    snap = await capture(db)
    new = [f for f in snap.d1_findings if f.get("comparison")]
    assert len(new) == 6 and all(f["status"] == "unknown" and f["main_amount"] is None for f in new)
    assert {f["reason"] for f in new} == {
        "试算表 1121−1231-01：本年度试算表没有数据", "D1-1 审定表：项目没有 D1 底稿",
        "资产负债表 应收票据：本年度资产负债表没有 BS-005 行（报表未生成）；试算表 1121−1231-01：本年度试算表没有数据"}
    assert all("reason" not in f for f in _book(snap.d1_findings).values())
    assert db.log == ["begin_nested", "exit"] * 3


@pytest.mark.asyncio
async def test_real_loader_reads_tb_rows_and_d1_1_and_fails_closed(monkeypatch):
    from decimal import Decimal

    from app.services.d1_note_table_consistency import ATTRIBUTION_REASON
    from app.services.formula_hub import d1_disclosure_extract, linkage_d1
    from app.services.formula_push.sources import TbAuditedSnapshot

    wp = uuid4()
    tb = TbAuditedSnapshot(tb_data={
        "1121": {"期末余额": Decimal("20209198.18"), "年初余额": Decimal("131550200.96")},
        "1231-01": {"期末余额": Decimal("1162288.03"), "年初余额": Decimal("3037132.25")},
    }, available=True)
    bs = ({"期末": Decimal("19046910.15"), "期初": Decimal("128513068.71")}, None)
    _patch_loader_deps(monkeypatch, wp_ids=[wp], tb=tb, bs=bs)
    read = AsyncMock(return_value={"D1-adj-summary": {"remark": "{}", "conclusion": None}})
    monkeypatch.setattr(linkage_d1, "_read_responses", read)
    monkeypatch.setattr(d1_disclosure_extract, "adjudication_net_amounts",
                        lambda responses: {"currentAudited": 16199198.18, "priorAudited": 127750200.96})
    _, _, db = world()
    snap = await capture(db)
    read.assert_awaited_once_with(db, wp)
    assert not [f for f in snap.d1_findings if f.get("comparison")]
    assert {f["reason"] for f in _book(snap.d1_findings).values()} == {ATTRIBUTION_REASON}

    # 底稿查询抛错 ⇒ 记缺失（unknown），不放行为一致、不归因
    _patch_loader_deps(monkeypatch, wp_ids=RuntimeError("boom"), tb=tb, bs=bs)
    db.log.clear()
    snap = await capture(db)
    d1, = [f for f in snap.d1_findings if f.get("comparison") == "d1_1_vs_main" and f["period"] == "期末"]
    assert d1["status"] == "unknown" and "读取D1-1 审定表失败" in d1["reason"]
    assert all("reason" not in f for f in _book(snap.d1_findings).values())
    assert db.log[:2] == ["begin_nested", "rollback"]


# ─── 快照副本带齐 Word 导出读的附注列（spec note-word-export-entry-unification 任务 8 实测发现）──────────

#: Word 导出（模板与程序化两种排版）的入口模块；其余读附注的模块按 ``from app.services.note_* import`` 逐层找出，
#: 导出链路新加模块不用手工登记
_EXPORT_ROOTS = ("note_word_exporter", "note_template_export_fill", "note_template_block_fill")


def _export_modules(services) -> set[str]:
    import ast

    seen, todo = set(_EXPORT_ROOTS), list(_EXPORT_ROOTS)
    while todo:
        for node in ast.walk(ast.parse((services / f"{todo.pop()}.py").read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("app.services.note_"):
                mod = node.module.removeprefix("app.services.")
                if "." not in mod and mod not in seen and (services / f"{mod}.py").exists():
                    seen.add(mod)
                    todo.append(mod)
    return seen


def _note_columns_read_by_export() -> dict[str, set[str]]:
    import ast
    from pathlib import Path

    import sqlalchemy as sa

    from app.models.report_models import DisclosureNote

    columns = {c.key for c in sa.inspect(DisclosureNote).column_attrs}
    services = Path(service.__file__).resolve().parent
    read: dict[str, set[str]] = {}
    for name in sorted(_export_modules(services)):
        for node in ast.walk(ast.parse((services / f"{name}.py").read_text(encoding="utf-8"))):
            attr = None
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "getattr"
                    and len(node.args) >= 2 and isinstance(node.args[1], ast.Constant)):
                attr = node.args[1].value
            elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in {"note", "n"}:
                attr = node.attr
            if isinstance(attr, str) and attr in columns:
                read.setdefault(attr, set()).add(name)
    return read


def test_snapshot_copies_every_note_column_the_word_export_reads():
    """交付中心与两个下载入口把快照副本当 ``preloaded_notes`` 渲染：副本少一列，导出就当它是空值。

    2026-12-24 重药安徽实测：副本缺 ``section_id`` ⇒ 模板块按 section_id 兜底认领附注失效，交付件比
    直接读库少 12 节（四章会计政策等），导出提醒里还把它们说成「附注模板里没有对应位置」。
    """
    read = _note_columns_read_by_export()
    missing = {col: sorted(mods) for col, mods in read.items() if col not in service._NOTE_FIELDS}
    assert not missing, f"Word 导出读这些附注列，但导出确认快照没有复制：{missing}"


def test_export_column_scan_sees_the_section_id_fallback():
    """反向：扫描确实顺着导入找到模板块兜底认领（读 section_id 的模块）；扫不到时上一条恒绿。"""
    from pathlib import Path

    modules = _export_modules(Path(service.__file__).resolve().parent)
    assert {"note_deliverable_outline", "note_deliverable_filter", "note_content_utils"} <= modules
    read = _note_columns_read_by_export()
    assert "note_deliverable_outline" in read.get("section_id", set())
    assert {"note_section", "text_content", "table_data"} <= set(read)


@pytest.mark.asyncio
async def test_snapshot_note_carries_section_id():
    _, note, db = world()
    note.section_id = "sec-ar-notes"
    snap = await capture(db)
    assert snap.notes[0].section_id == "sec-ar-notes"

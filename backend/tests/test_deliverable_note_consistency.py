"""附注导出前一致性检查 — deliverable-writeback-and-online-edit-integrity Phase D / US-4。

方向裁定（2026-10-17）：附注唯一权威源是底稿披露表的单项推送，交付中心是只读下游、
不回写附注。导出前比对附注模块当前内容与底稿应推送内容，列出不一致章节让用户确认或先同步。

本文件守护纯服务逻辑（judgement 复用 build_readiness 的 needs_sync / is_stale）：
- 从未同步（needs_sync）⇒ never_synced 桶，带回底稿改所需的 wp_codes/wp_ids/wp_sheet
- 上游变更未刷新（is_stale）⇒ stale 桶
- 全部已同步 ⇒ consistent=True，两桶皆空
- selected_sections 非空 ⇒ 只看选中章节（与导出范围一致）
- build_readiness 抛异常 ⇒ fail-open（consistent=True，不因看板故障阻断已完成编制）

build_readiness 的真实构建依赖多张表，这里**按其契约形状打桩**（形状已由
note_readiness_service 的 docstring + test 锁定），只验一致性判定本身。
"""
from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from app.services import deliverable_note_consistency as mod
from app.services.deliverable_note_consistency import check_note_consistency

PROJECT_ID = uuid.uuid4()
YEAR = 2025


def _section(
    note_section: str,
    *,
    needs_sync: bool = False,
    is_stale: bool = False,
    section_title: str = "",
    wp_codes: list[str] | None = None,
    wp_ids: dict[str, str] | None = None,
    wp_sheet: str | None = None,
) -> dict[str, Any]:
    """按 build_readiness 的 sections[] 契约造一条。"""
    return {
        "note_section": note_section,
        "section_title": section_title or f"{note_section} 标题",
        "needs_sync": needs_sync,
        "is_stale": is_stale,
        "wp_codes": wp_codes or [],
        "wp_ids": wp_ids or {},
        "wp_sheet": wp_sheet,
    }


def _patch_readiness(monkeypatch, sections: list[dict[str, Any]]) -> None:
    async def _fake_build_readiness(db, project_id, year):  # noqa: ANN001
        if hasattr(db, "log"):
            db.log.append("readiness")
        return {"summary": {}, "sections": sections}

    # check_note_consistency 内部 `from app.services.note_readiness_service import build_readiness`
    monkeypatch.setattr(
        "app.services.note_readiness_service.build_readiness",
        _fake_build_readiness,
    )


class _FakeSavepoint:
    def __init__(self, log: list[str]) -> None:
        self._log = log

    async def rollback(self) -> None:
        self._log.append("rollback")


class _FakeSession:
    """只实现 check_note_consistency 用到的 begin_nested，按顺序记录调用。"""

    def __init__(self) -> None:
        self.log: list[str] = []

    async def begin_nested(self) -> _FakeSavepoint:
        self.log.append("begin_nested")
        return _FakeSavepoint(self.log)


def _run(monkeypatch, sections, **kwargs):
    _patch_readiness(monkeypatch, sections)
    db = _FakeSession()
    db.execute = AsyncMock(return_value=SimpleNamespace(one_or_none=lambda: None))
    result = asyncio.run(check_note_consistency(db, PROJECT_ID, YEAR, **kwargs))
    return result


def test_d1_note_check_reports_signed_opening_and_ending_differences():
    from app.services.d1_note_table_consistency import check_d1_note_table_consistency

    td = _d1_note_data(
        {"end_balance": 100, "end_provision": 10, "end_book_value": 90,
         "prior_balance": 200, "prior_provision": 20, "prior_book_value": 180},
        {"balance": 100, "provision": 10, "book_value": 90},
        {"balance": 250, "provision": 20, "book_value": 230},
    )
    findings = check_d1_note_table_consistency(td, "soe", "八、4")
    assert [(f["period"], f["metric"], f["difference"], f["status"]) for f in findings] == [
        ("期初", "账面余额", "-50.00", "difference"),
        ("期初", "账面价值", "-50.00", "difference"),
    ]


def test_d1_note_check_preserves_explicit_zero_and_reports_missing_values():
    from app.services.d1_note_table_consistency import check_d1_note_table_consistency

    td = _d1_note_data(
        {"end_balance": 0, "end_provision": 0, "end_book_value": 0,
         "prior_balance": 0, "prior_provision": 0, "prior_book_value": 0},
        {"balance": 0, "provision": 0, "book_value": 0},
        {"balance": 0, "provision": 0, "book_value": None},
    )
    findings = check_d1_note_table_consistency(td, "soe", "八、4")
    assert len(findings) == 1
    assert findings[0]["period"] == "期初"
    assert findings[0]["status"] == "unknown"
    assert findings[0]["main_amount"] == "0.00"
    assert findings[0]["category_amount"] is None
    assert findings[0]["difference"] is None


def test_d1_note_check_compares_amounts_to_cents_and_uses_unique_totals():
    from app.services.d1_note_table_consistency import check_d1_note_table_consistency

    td = _d1_note_data(
        {"end_balance": 0.3, "end_provision": -0.3, "end_book_value": 0,
         "prior_balance": 0, "prior_provision": 0, "prior_book_value": 0},
        {"balance": 0.30000000000000004, "provision": -0.30, "book_value": 0},
        {"balance": 0, "provision": 0, "book_value": 0},
    )
    assert check_d1_note_table_consistency(td, "soe", "八、4") == []

    td["sub_table_data"]["应收票据分类"].insert(0, {"label": "合计", "end_balance": 999})
    assert check_d1_note_table_consistency(td, "soe", "八、4") == []
    td["sub_table_data"]["应收票据分类"][0]["is_total"] = True
    findings = check_d1_note_table_consistency(td, "soe", "八、4")
    assert len(findings) == 6
    assert all(f["status"] == "unknown" and "多行合计" in f["reason"] for f in findings)


def test_d1_note_check_keeps_one_cent_difference_and_signed_half_cent():
    from app.services.d1_note_table_consistency import check_d1_note_table_consistency

    td = _d1_note_data(
        {"end_balance": "0.30", "end_provision": "-0.305", "end_book_value": 0,
         "prior_balance": 0, "prior_provision": 0, "prior_book_value": 0},
        {"balance": "0.31", "provision": "-0.30", "book_value": 0},
        {"balance": 0, "provision": 0, "book_value": 0},
    )
    findings = check_d1_note_table_consistency(td, "soe", "八、4")
    assert [(f["metric"], f["main_amount"], f["difference"]) for f in findings] == [
        ("账面余额", "0.30", "-0.01"), ("坏账准备", "-0.31", "-0.01"),
    ]


@pytest.mark.parametrize("shape", ["_tables", "tables"])
@pytest.mark.parametrize("count", [2, 3])
def test_d1_note_check_keeps_duplicate_tables_ambiguous(shape, count):
    from app.services.d1_note_table_consistency import check_d1_note_table_consistency

    td = _d1_note_data(
        {"end_balance": 10, "end_provision": 1, "end_book_value": 9,
         "prior_balance": 10, "prior_provision": 1, "prior_book_value": 9},
        {"balance": 10, "provision": 1, "book_value": 9},
        {"balance": 10, "provision": 1, "book_value": 9},
    )
    tables = td["sub_table_data"]
    category_name = "按坏账准备计提方法分类披露应收票据（期末数）"
    legacy = {shape: [{"name": name, "rows": rows} for name, rows in tables.items()]
              + [{"name": category_name, "rows": tables[category_name]}] * (count - 1)}
    findings = check_d1_note_table_consistency(legacy, "soe", "八、4")
    assert len(findings) == 3
    assert all(f["period"] == "期末" and "多张同名表" in f["reason"] for f in findings)


def _two_period_sample():
    return _d1_note_data(
        {"end_balance": "20209198.18", "end_provision": "4010000.00", "end_book_value": "16199198.18",
         "prior_balance": "131550200.96", "prior_provision": "3800000.00", "prior_book_value": "127750200.96"},
        {"balance": "20209198.18", "provision": "1162288.03", "book_value": "19046910.15"},
        {"balance": "131550200.96", "provision": "3037132.25", "book_value": "128513068.71"},
    )


def test_d1_note_check_reports_real_two_period_differences_in_exact_cents():
    from app.services.d1_note_table_consistency import check_d1_note_table_consistency

    findings = check_d1_note_table_consistency(_two_period_sample(), "soe", "八、4")
    assert {(f["period"], f["metric"]): f["difference"] for f in findings} == {
        ("期末", "账面价值"): "-2847711.97", ("期初", "账面价值"): "-762867.75",
        ("期末", "坏账准备"): "2847711.97", ("期初", "坏账准备"): "762867.75",
    }
    assert all(f["status"] == "difference" and "reason" not in f for f in findings)


@pytest.mark.parametrize(("unit", "divisor", "net_values"), [
    ("yuan", 1, ("16,199,198.18", "127,750,200.96", "19,046,910.15", "128,513,068.71")),
    ("wan", 10000, ("1,619.92", "12,775.02", "1,904.69", "12,851.31")),
])
def test_d1_word_readback_uses_saved_two_period_values(monkeypatch, unit, divisor, net_values):
    import copy

    from docx import Document
    from docx.oxml.ns import qn
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    from app.services.note_word_exporter import NoteWordExporter

    td = _two_period_sample()
    before = copy.deepcopy(td)
    note = SimpleNamespace(note_section="八、4", section_title="应收票据", table_data=td,
                           text_content=None, source_template="soe", is_empty=False)
    db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(
        scalars=lambda: SimpleNamespace(all=lambda: [note]),
    )))
    monkeypatch.setattr("app.services.export_unit_policy_resolver.resolve_export_policy",
                        AsyncMock(return_value=SimpleNamespace(unit=unit, divisor=divisor)))
    output = asyncio.run(NoteWordExporter(db).export(PROJECT_ID, YEAR, report_scope="standalone", sections=["八、4"]))
    doc = Document(output)
    titles = set(td["sub_table_data"])
    seen = {}
    title = None
    for child in doc.element.body:
        if child.tag == qn("w:p"):
            text = Paragraph(child, doc).text.strip()
            if text in titles:
                title = text
        if child.tag == qn("w:tbl") and title:
            assert title not in seen
            table = Table(child, doc)
            total, = [r for r in table.rows if r.cells[0].text.strip() == "合计"]
            seen[title] = [c.text for c in total.cells]
            title = None
    assert set(seen) == titles
    main, end, opening = (seen[name] for name in td["sub_table_data"])
    assert (main[3], main[6], end[3], opening[3]) == net_values
    assert td == before


def _sample_sources(**overrides):
    """真实样本：试算表净额 = 分类表账面价值，D1-1 净值小计审定 = 主表账面价值。"""
    sources = {"tb": {"期末": 19046910.15, "期初": 128513068.71}, "tb_reason": None,
               "d1_1": {"期末": 16199198.18, "期初": 127750200.96}, "d1_1_reason": None}
    sources.update(overrides)
    return sources


def _cross(td, sources):
    from app.services.d1_note_table_consistency import check_d1_note_table_consistency, with_cross_source_checks

    return with_cross_source_checks(check_d1_note_table_consistency(td, "soe", "八、4"), td, "soe", "八、4", sources)


def test_d1_cross_check_attributes_main_category_gap_when_both_sources_agree():
    from app.services.d1_note_table_consistency import ATTRIBUTION_REASON

    findings = _cross(_two_period_sample(), _sample_sources())
    assert not [f for f in findings if f.get("comparison")]
    book = {f["period"]: f for f in findings if f["metric"] == "账面价值"}
    assert {p: f["difference"] for p, f in book.items()} == {"期末": "-2847711.97", "期初": "-762867.75"}
    assert all(f["reason"] == ATTRIBUTION_REASON for f in book.values())
    # 归因只给账面价值那条；坏账准备差额照旧没有说明
    assert all("reason" not in f for f in findings if f["metric"] == "坏账准备")


def test_d1_cross_check_reports_tb_gap_and_drops_attribution_for_that_period():
    findings = _cross(_two_period_sample(), _sample_sources(tb={"期末": "19046910.00", "期初": 128513068.71}))
    tb, = [f for f in findings if f.get("comparison") == "tb_vs_category"]
    assert (tb["period"], tb["main_table"], tb["category_table"], tb["difference"], tb["status"]) == (
        "期末", "试算表 1121−1231-01", "按坏账准备计提方法分类披露应收票据（期末数）", "-0.15", "difference")
    book = {f["period"]: f for f in findings if f["metric"] == "账面价值" and not f.get("comparison")}
    assert "reason" not in book["期末"]
    assert "reason" in book["期初"]


def test_d1_cross_check_reports_d1_1_gap_against_main_table():
    findings = _cross(_two_period_sample(), _sample_sources(d1_1={"期末": 16199198.18, "期初": 127750200.00}))
    d1, = [f for f in findings if f.get("comparison") == "d1_1_vs_main"]
    assert (d1["period"], d1["main_table"], d1["category_table"], d1["difference"]) == (
        "期初", "D1-1 审定表", "应收票据分类", "-0.96")
    book = {f["period"]: f for f in findings if f["metric"] == "账面价值" and not f.get("comparison")}
    assert "reason" not in book["期初"] and "reason" in book["期末"]


def test_d1_cross_check_missing_sources_are_unknown_not_zero():
    findings = _cross(_two_period_sample(), {"tb": None, "tb_reason": "本年度试算表没有数据",
                                             "d1_1": None, "d1_1_reason": "项目没有 D1 底稿"})
    new = [f for f in findings if f.get("comparison")]
    assert sorted((f["comparison"], f["period"]) for f in new) == [
        ("d1_1_vs_main", "期初"), ("d1_1_vs_main", "期末"), ("tb_vs_category", "期初"), ("tb_vs_category", "期末")]
    assert all(f["status"] == "unknown" and f["main_amount"] is None and f["difference"] is None for f in new)
    assert {f["reason"] for f in new if f["comparison"] == "tb_vs_category"} == {"试算表 1121−1231-01：本年度试算表没有数据"}
    assert {f["reason"] for f in new if f["comparison"] == "d1_1_vs_main"} == {"D1-1 审定表：项目没有 D1 底稿"}
    assert all("reason" not in f for f in findings if not f.get("comparison"))


def test_d1_cross_check_skips_excluded_category_table_and_keeps_inputs():
    from app.services.d1_note_table_consistency import with_cross_source_checks

    td = _two_period_sample()
    td["_export_disabled_sub_tables"] = ["按坏账准备计提方法分类披露应收票据（期末数）"]
    base = [{"period": "期末", "metric": "账面价值", "status": "difference", "difference": "1.00"}]
    findings = with_cross_source_checks(base, td, "soe", "八、4", _sample_sources(tb={"期末": 1, "期初": 128513068.71}))
    assert not [f for f in findings if f.get("comparison") == "tb_vs_category"]
    assert "reason" not in base[0]  # 不改入参；期末分类表不导出 ⇒ 证据不全，不归因
    assert "reason" not in findings[0]


def test_d1_note_check_ignores_excluded_tables():
    from app.services.d1_note_table_consistency import check_d1_note_table_consistency

    td = _d1_note_data(
        {"end_balance": 10, "end_provision": 1, "end_book_value": 9,
         "prior_balance": 10, "prior_provision": 1, "prior_book_value": 9},
        {"balance": 10, "provision": 1, "book_value": 9},
        {"balance": 10, "provision": 1, "book_value": 9},
    )
    name = "按坏账准备计提方法分类披露应收票据（期末数）"
    td["sub_table_data"][name][0]["balance"] = 99
    td["_export_disabled_sub_tables"] = [name]
    assert check_d1_note_table_consistency(td, "soe", "八、4") == []
    del td["sub_table_data"][name]
    assert check_d1_note_table_consistency(td, "soe", "八、4") == []
    td.pop("_export_disabled_sub_tables")
    findings = check_d1_note_table_consistency(td, "soe", "八、4")
    assert len(findings) == 3
    assert all(f["period"] == "期末" and f["status"] == "unknown" and "缺表" in f["reason"] for f in findings)


def _d1_note_data(main_values, end_values, opening_values):
    metrics = [("balance", "账面余额"), ("provision", "坏账准备"), ("book_value", "账面价值")]
    columns = [{"key": "label", "label": "类别", "is_label": True},
               *[{"key": m, "label": label, "kind": "amount"} for m, label in metrics]]
    return {
        "_source": "workpaper",
        "_sub_table_columns": {
            "应收票据分类": [{"key": "label", "label": "票据种类", "is_label": True},
                *[{"key": f"{p}_{m}", "label": label, "kind": "amount", "group": period}
                  for p, period in (("end", "期末数"), ("prior", "期初数")) for m, label in metrics]],
            "按坏账准备计提方法分类披露应收票据（期末数）": columns,
            "按坏账准备计提方法分类披露应收票据（续：期初数）": columns,
        },
        "sub_table_data": {
            "应收票据分类": [{"label": "合计", "is_total": True, **main_values}],
            "按坏账准备计提方法分类披露应收票据（期末数）": [{"label": "合计", "is_total": True, **end_values}],
            "按坏账准备计提方法分类披露应收票据（续：期初数）": [{"label": "合计", "is_total": True, **opening_values}],
        },
    }


# ─── never_synced ────────────────────────────────────────────────────────────


def test_never_synced_section_is_inconsistent_with_backfill_info(monkeypatch):
    """从未从底稿同步的章节 ⇒ never_synced 桶，带「回底稿改」所需的定位信息。"""
    result = _run(
        monkeypatch,
        [
            _section(
                "八、1",
                needs_sync=True,
                section_title="货币资金",
                wp_codes=["E1"],
                wp_ids={"E1": "wp-uuid-e1"},
                wp_sheet="E1-审定表",
            )
        ],
    )
    assert result["consistent"] is False
    assert result["stale"] == []
    assert len(result["never_synced"]) == 1
    item = result["never_synced"][0]
    assert item["note_section"] == "八、1"
    assert item["section_title"] == "货币资金"
    # 回底稿改需要的入口信息必须透传
    assert item["wp_codes"] == ["E1"]
    assert item["wp_ids"] == {"E1": "wp-uuid-e1"}
    assert item["wp_sheet"] == "E1-审定表"


# ─── stale ──────────────────────────────────────────────────────────────────


def test_stale_section_is_inconsistent(monkeypatch):
    """底稿已更新、附注陈旧未刷新 ⇒ stale 桶。"""
    result = _run(
        monkeypatch,
        [_section("九", is_stale=True, section_title="应收账款")],
    )
    assert result["consistent"] is False
    assert result["never_synced"] == []
    assert len(result["stale"]) == 1
    assert result["stale"][0]["note_section"] == "九"
    assert result["stale"][0]["section_title"] == "应收账款"


# ─── all consistent ──────────────────────────────────────────────────────────


def test_all_synced_is_consistent(monkeypatch):
    """全部已同步、无 stale ⇒ consistent=True，两桶皆空。"""
    result = _run(
        monkeypatch,
        [
            _section("八、1", needs_sync=False, is_stale=False),
            _section("九", needs_sync=False, is_stale=False),
        ],
    )
    assert result["consistent"] is True
    assert result["never_synced"] == []
    assert result["stale"] == []


def test_empty_sections_is_consistent(monkeypatch):
    """无任何章节（如附注未生成）⇒ consistent=True（无不一致可言）。"""
    result = _run(monkeypatch, [])
    assert result["consistent"] is True
    assert result["never_synced"] == []
    assert result["stale"] == []


# ─── selected_sections 过滤 ──────────────────────────────────────────────────


def test_selected_sections_filters_scope(monkeypatch):
    """selected_sections 非空 ⇒ 只看选中章节；未选中的不一致章节不计入。"""
    sections = [
        _section("八、1", needs_sync=True),  # 选中且不一致
        _section("九", is_stale=True),  # 未选中 → 不计入
    ]
    result = _run(monkeypatch, sections, selected_sections=["八、1"])
    assert result["consistent"] is False
    assert [i["note_section"] for i in result["never_synced"]] == ["八、1"]
    assert result["stale"] == [], "未选中的 stale 章节不应进入结果"


def test_selected_sections_all_consistent_when_bad_ones_excluded(monkeypatch):
    """选中的章节都一致 ⇒ consistent=True，即便全集里有不一致章节。"""
    sections = [
        _section("八、1", needs_sync=False, is_stale=False),  # 选中且一致
        _section("九", needs_sync=True),  # 未选中（不一致）
    ]
    result = _run(monkeypatch, sections, selected_sections=["八、1"])
    assert result["consistent"] is True
    assert result["never_synced"] == []
    assert result["stale"] == []


# ─── fail-open ────────────────────────────────────────────────────────────────


def test_fail_open_on_readiness_error(monkeypatch):
    """build_readiness 抛异常 ⇒ fail-open：consistent=True，不阻断导出。"""

    async def _boom(db, project_id, year):  # noqa: ANN001
        raise RuntimeError("看板查询炸了")

    monkeypatch.setattr(
        "app.services.note_readiness_service.build_readiness", _boom
    )
    db = _FakeSession()
    db.execute = AsyncMock(side_effect=[
        SimpleNamespace(one_or_none=lambda: ("soe", "standalone")),
        SimpleNamespace(one_or_none=lambda: (_d1_note_data(
            {"end_balance": 100, "end_provision": 10, "end_book_value": 90,
             "prior_balance": 100, "prior_provision": 10, "prior_book_value": 90},
            {"balance": 90, "provision": 10, "book_value": 80},
            {"balance": 100, "provision": 10, "book_value": 90},
        ), False, "draft")),
    ])
    calls = []

    async def _sources(db, project_id, year):  # noqa: ANN001 — 旧路径与导出快照同读同期对照来源
        calls.append((project_id, year))
        return {"tb": {"期末": 80, "期初": 90}, "tb_reason": None, "d1_1": {"期末": 90, "期初": 90},
                "d1_1_reason": None, "bs": {"期末": 80, "期初": 90}, "bs_reason": None}

    monkeypatch.setattr("app.services.d1_note_export_confirmation.load_d1_cross_sources", _sources)
    result = asyncio.run(check_note_consistency(db, PROJECT_ID, YEAR))
    assert result["consistent"] is False
    assert result["d1_findings"][0]["difference"] == "10.00"
    assert calls == [(PROJECT_ID, YEAR)]
    # 三组同期对照都一致 ⇒ 不产出；期末主表−分类表差额两组都一致 ⇒ 带归因
    assert not [f for f in result["d1_findings"] if f.get("comparison")]
    from app.services.d1_note_table_consistency import ATTRIBUTION_REASON

    assert [f.get("reason") for f in result["d1_findings"] if f["metric"] == "账面价值"] == [ATTRIBUTION_REASON]
    assert db.execute.await_count == 2
    # readiness 抛错仍不能跳过 D1 的项目与附注读取。
    assert db.log == ["begin_nested", "rollback", "begin_nested", "rollback"]


def test_d1_standalone_scope_and_absent_note(monkeypatch):
    _patch_readiness(monkeypatch, [])
    for scope, selected, note, expected_reads, expected in [
        ("standalone", ["九", "八、4"], None, 2, "缺少应收票据附注章节"),
        ("standalone", ["九", "八、4"], (None, True, "draft"), 2, None),
        ("standalone", ["九"], None, 1, None),
        ("consolidated", ["八、4"], None, 1, None),
    ]:
        db = _FakeSession()
        db.execute = AsyncMock(side_effect=[
            SimpleNamespace(one_or_none=lambda: ("soe", scope)),
            SimpleNamespace(one_or_none=lambda: note),
        ])
        result = asyncio.run(check_note_consistency(db, PROJECT_ID, YEAR, selected_sections=selected))
        assert db.execute.await_count == expected_reads
        assert result["consistent"] is (expected is None)
        if expected:
            finding, = result["d1_findings"]
            assert finding["note_section"] == "八、4"
            assert expected in finding["reason"]


def test_d1_query_failure_reports_actual_section_not_first_selection(monkeypatch):
    _patch_readiness(monkeypatch, [])
    db = _FakeSession()
    db.execute = AsyncMock(side_effect=[
        SimpleNamespace(one_or_none=lambda: ("listed", "standalone")), RuntimeError("D1 查询失败"),
    ])
    result = asyncio.run(check_note_consistency(db, PROJECT_ID, YEAR, selected_sections=["五、1", "五、4"]))
    finding, = result["d1_findings"]
    assert not result["consistent"] and finding["note_section"] == "五、4" and finding["status"] == "unknown"
    assert db.log == ["begin_nested", "readiness", "rollback", "begin_nested", "rollback"]


# ─── 反向自检：判定确实消费 needs_sync / is_stale ─────────────────────────────


def test_reverse_selfcheck_judgement_consumes_both_signals(monkeypatch):
    """反向自检：needs_sync 与 is_stale 任一为真都会使 consistent=False。

    若有人把判定改成只看其中一个信号，这条会打红。
    """
    only_needs = _run(monkeypatch, [_section("A", needs_sync=True)])
    only_stale = _run(monkeypatch, [_section("B", is_stale=True)])
    both_clean = _run(monkeypatch, [_section("C")])
    assert only_needs["consistent"] is False
    assert only_stale["consistent"] is False
    assert both_clean["consistent"] is True


def test_service_import_surface():
    """check_note_consistency 必须是 deliverable_note_consistency 的公开 API。"""
    assert hasattr(mod, "check_note_consistency")
    assert "check_note_consistency" in getattr(mod, "__all__", [])


def test_readiness_runs_in_savepoint_that_is_always_rolled_back(monkeypatch):
    """只读看板在保存点内执行，成功时也回滚到保存点。

    build_readiness 内部会吞掉查询失败；PG 上那会让整个事务 aborted，只有回滚到保存点才能恢复。
    去掉回滚的变异让本例打红（PG 层的真实恢复见 test_deliverable_note_consistency_pg.py）。
    """
    _patch_readiness(monkeypatch, [_section("八、1", needs_sync=True)])
    db = _FakeSession()
    result = asyncio.run(check_note_consistency(db, PROJECT_ID, YEAR))
    assert result["consistent"] is False
    assert db.log == ["begin_nested", "readiness", "rollback", "begin_nested", "rollback"]

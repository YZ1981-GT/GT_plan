"""合并附注「按公式填入」遇到没有合并附注公式的章节（PHASE3A 报告 C2 (a)，``consol_note_no_formula``）。

不连库：``fill_by_formula`` 走预计算 + 预取路径（同 ``test_consol_note_retired_cells`` 的替身，SQLite 方言 ⇒ 不加 PG 锁）。
章节用国企真模板 五-64-1 营业收入、营业成本：合计行是「X.XX」占位，重庆医药集团这一章没有任何合并附注公式，
各节点合计行却留着旧公式写下的个别数之和（PHASE3A C1）。
③ 有与模板不同、又没有人工保护的数字 ⇒ skipped_no_formula，不改行、不打来源、不覆盖快照，待更新原因 no_formula；
④ 只有模板内容（或数字全是人工保护格）⇒ 照旧清待更新；没有已保存行不建行；拉数行不动；
⑤ 推送回执「N 个章节没有合并附注公式，未刷新」按章节去重。
"""
from __future__ import annotations

import copy
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.models.consol_note_data_models import ConsolNoteData
from app.services import consol_note_formula_service as svc
from app.services.consol_note_no_formula import NO_FORMULA_STATUS, has_numbers_beyond_template
from app.services.consol_note_stale_state import ConsolNoteStaleSource, label_of

SECTION, NODE, TT = "五-64-1", "915000002028293351:consol", "soe"
SNAPSHOT = {"cells": [], "computed_at": "2026-12-14T09:30:00+00:00"}   # 种子被删后那次推送留下的空快照
PUSHED_AT = datetime(2026, 12, 22, 6, 23, tzinfo=timezone.utc)


class _FakeDb:
    def __init__(self) -> None:
        self.added: list = []
        self.flushes = 0

    def get_bind(self):
        return SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))

    def add(self, obj) -> None:
        self.added.append(obj)

    async def flush(self) -> None:
        self.flushes += 1


def _template() -> dict:
    return copy.deepcopy(svc.find_table(TT, SECTION))


def _residue_rows() -> list[list[str]]:
    rows = _template()["rows"]
    rows[2] = ["合  计", "9989122080.99", "9193163477.43", "X.XX", "X.XX"]
    return rows


def _record(rows, *, stale=True, source=None, snapshot=SNAPSHOT, manual=None, locked=None) -> ConsolNoteData:
    data = {"headers": _template()["headers"], "rows": rows}
    if source:
        data["_last_write_source"] = source
    if manual is not None:
        data["manual_cells"] = manual
    return ConsolNoteData(
        project_id=uuid.uuid4(), year=2025, section_id=SECTION, node_key=NODE, data=data, is_stale=stale,
        stale_reason=ConsolNoteStaleSource.CONSOL_PUSH.value if stale else None,
        stale_at=PUSHED_AT if stale else None, last_formula_value=copy.deepcopy(snapshot), locked_cells=locked,
    )


async def _fill(db: _FakeDb, record: ConsolNoteData | None, preloaded=None) -> dict:
    return await svc.fill_by_formula(
        db, record.project_id if record is not None else uuid.uuid4(), 2025, SECTION, node_key=NODE,
        template_type=TT, _precomputed_cells=[], _precomputed_is_root_consol=True,
        _preloaded_records={(SECTION, NODE): record} if preloaded is None else preloaded,
    )


@pytest.mark.asyncio
async def test_numbers_without_formula_stay_stale_with_reason():
    """③：旧数不打公式来源、不覆盖快照、不改行；推送标的待更新保留，原因改为 no_formula。"""
    record = _record(_residue_rows())
    before = copy.deepcopy(record.data)
    db = _FakeDb()
    result = await _fill(db, record)
    assert result["status"] == NO_FORMULA_STATUS and result["stale_marked"] is True
    assert record.data == before and "_last_write_source" not in record.data
    assert record.last_formula_value == SNAPSHOT, "空快照不能被本次覆盖（computed_at 仍是 12-14）"
    assert record.is_stale is True and record.stale_reason == ConsolNoteStaleSource.NO_FORMULA.value
    assert label_of(record.stale_reason) == "本章节没有合并附注公式，现有数字未随合并刷新"
    assert result["is_stale"] is True and result["filled"] == [] and result["kept_manual_count"] == 0
    assert db.added == [] and db.flushes == 1


@pytest.mark.asyncio
async def test_numbers_without_formula_mark_a_fresh_record():
    """③：手动「按公式填入」时原本不是待更新 ⇒ 标为待更新（原因 no_formula）。"""
    record = _record(_residue_rows(), stale=False, source="manual")
    result = await _fill(_FakeDb(), record)
    assert result["status"] == NO_FORMULA_STATUS
    assert (record.is_stale, record.stale_reason) == (True, "no_formula") and record.stale_at is not None
    assert record.data["_last_write_source"] == "manual"


@pytest.mark.asyncio
async def test_section_lock_is_taken_before_skipping(monkeypatch):
    """提前返回仍在章节锁之后（事务级咨询锁，随调用方事务释放）。"""
    calls: list[tuple] = []

    async def spy(db, project_id, year, section_id, node_key):
        calls.append((year, section_id, node_key))
        return False

    monkeypatch.setattr(svc, "_lock_note_section", spy)
    result = await _fill(_FakeDb(), _record(_residue_rows()))
    assert result["status"] == NO_FORMULA_STATUS and calls == [(2025, SECTION, NODE)]


@pytest.mark.asyncio
async def test_retired_formula_values_still_go_through_the_fill():
    """retired 不为空（上次快照有、本次没有公式）⇒ 不提前返回，照旧清掉已撤销公式写下的旧值。"""
    snapshot = {"cells": [{"row_index": 2, "col_index": 1, "value": "9989122080.99"}], "computed_at": "x"}
    record = _record(_residue_rows(), snapshot=snapshot)
    result = await _fill(_FakeDb(), record)
    assert result["status"] == "persisted"
    assert [(c["row_index"], c["col_index"]) for c in result["cleared"]] == [(2, 1)]
    assert record.data["rows"][2][1] == "X.XX" and record.data["_last_write_source"] == "formula"


@pytest.mark.asyncio
async def test_template_only_record_clears_stale():
    """④：只有模板内容的空表照旧清待更新；行、来源、快照都不动。"""
    record = _record(_template()["rows"])
    before = copy.deepcopy(record.data)
    result = await _fill(_FakeDb(), record)
    assert result["status"] == NO_FORMULA_STATUS and result["stale_marked"] is False
    assert (record.is_stale, record.stale_reason, record.stale_at) == (False, None, None)
    assert record.data == before and record.last_formula_value == SNAPSHOT


@pytest.mark.asyncio
@pytest.mark.parametrize(("manual", "locked", "stale_after"), [
    ([{"row": 2, "col": 1}, {"row": 2, "col": 2}], None, False),              # 两个数字都是人工录入
    (None, [{"row_index": 2, "col_index": 1}, {"row_index": 2, "col_index": 2}], False),   # 都锁定
    ([{"row": 2, "col": 1}], None, True),                                       # 另一个数字没有人工标记
])
async def test_protected_numbers_do_not_keep_the_section_stale(manual, locked, stale_after):
    """④：人工保护格是用户自己的数（手工保存不清待更新，算进来就永远待更新）；没保护的数字仍标 no_formula。"""
    record = _record(_residue_rows(), manual=manual, locked=locked)
    result = await _fill(_FakeDb(), record)
    assert result["status"] == NO_FORMULA_STATUS and result["stale_marked"] is stale_after
    assert record.is_stale is stale_after
    assert record.stale_reason == ("no_formula" if stale_after else None)


@pytest.mark.asyncio
async def test_without_saved_record_nothing_is_created():
    """④：没有已保存行 ⇒ 不建行；回执带模板行（与旧调用方读 data 的形状一致）。"""
    db = _FakeDb()
    result = await _fill(db, None, preloaded={})
    assert result["status"] == NO_FORMULA_STATUS and result["record_id"] is None and result["is_stale"] is False
    assert db.added == [] and db.flushes == 0
    assert result["data"]["rows"] == _template()["rows"] and result["data"]["headers"] == _template()["headers"]
    result["data"]["rows"][2][1] = "999.00"   # 回执交的是副本：改它不能改到模板缓存
    assert svc.find_table(TT, SECTION)["rows"][2][1] == "X.XX"


@pytest.mark.asyncio
async def test_pulled_record_is_left_alone():
    """④：从单体附注拉来的行（明细映射）不动待更新状态，也不改来源。"""
    record = _record(_residue_rows(), stale=False, source="detail_mapping")
    result = await _fill(_FakeDb(), record)
    assert result["status"] == NO_FORMULA_STATUS and result["stale_marked"] is False
    assert (record.is_stale, record.stale_reason) == (False, None)
    assert record.data["_last_write_source"] == "detail_mapping"


@pytest.mark.parametrize(("cell", "expected"), [
    ("X.XX", False), ("xx", False), ("—", False), ("", False), ("见附表", False),
    ("0.00", True), ("-12.5", True), ("1,234.00", True),
])
def test_numeric_cells_against_placeholder_template(cell, expected):
    assert has_numbers_beyond_template([["合  计", cell]], [["合  计", "X.XX"]], 2) is expected


def test_rows_are_matched_to_the_template_by_name():
    template = [["甲", "100.00"], ["合  计", ""]]
    assert has_numbers_beyond_template([["甲", "100"], ["合  计", ""]], template, 2) is False, "与模板同额（按分）"
    assert has_numbers_beyond_template([["甲", "100"], ["新增行", "5"], ["合  计", ""]], template, 2) is True
    assert has_numbers_beyond_template([["2025", ""]], [["2024", ""]], 2) is False, "第 0 列是行名，不看"
    inserted = [["甲", "100"], ["新增行", "5"], ["合  计", ""]]
    assert has_numbers_beyond_template(inserted, template, 2, {(1, 1)}) is False, "保护坐标按已保存行号"
    assert has_numbers_beyond_template(inserted, template, 2, {(2, 1)}) is True


@pytest.mark.asyncio
async def test_push_receipt_counts_sections_without_formula(monkeypatch):
    """⑤：推送附注步骤回执单列「N 个章节没有合并附注公式，未刷新」，N 按章节去重（不是节点 × 章节）。"""
    from app.services import consol_push_notes as push

    # 无公式 2 个章节、其他状态 3 个：两类章节数不同，判据写反（数成其他状态的章节）时计数变成 3，用例才拦得住
    sections = ["五-1-1", "五-2-1", "五-64-1", "五-71-1", "五-5-9"]
    status_of = {"五-1-1": "persisted", "五-2-1": "persisted", "五-64-1": NO_FORMULA_STATUS,
                 "五-71-1": NO_FORMULA_STATUS, "五-5-9": "kept_pulled"}
    nodes: list[str] = []

    async def fill_sections(_db, _project_id, _year, section_ids, **kwargs):
        nodes.append(kwargs["node_key"])
        return {"results": [{"section_id": s, "status": status_of[s]} for s in section_ids], "failures": []}

    monkeypatch.setattr(push, "_mark_notes_stale", AsyncMock(return_value=8))
    monkeypatch.setattr(svc, "resolve_note_template_type", AsyncMock(return_value=TT))
    monkeypatch.setattr(svc, "consol_note_tables", lambda _tt: [{"section_id": s} for s in sections])
    monkeypatch.setattr(svc, "fill_note_sections", fill_sections)
    monkeypatch.setattr("app.services.consol_report_view_service.load_view_context",
                        AsyncMock(return_value=SimpleNamespace()))
    tree = SimpleNamespace(node_key="G:consol", children=[SimpleNamespace(node_key="A:subsidiary", children=[])])
    db = SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock(), execute=AsyncMock(return_value=_EmptyScalars()))

    stats = await push._refresh_notes(db, uuid.uuid4(), 2025, tree=tree, context=object())
    assert nodes == ["G:consol", "A:subsidiary"]
    assert stats["no_formula_section_count"] == 2
    assert (stats["refreshed_count"], stats["kept_pulled_count"], stats["skipped_count"]) == (4, 2, 4)
    status, detail = push.note_step_verdict(stats)
    assert status == "succeeded" and "2 个章节没有合并附注公式，未刷新" in detail
    assert "没有合并附注公式" not in push.note_step_verdict({**stats, "no_formula_section_count": 0})[1]


class _EmptyScalars:
    def scalars(self):
        return self

    def all(self):
        return []


@pytest.mark.asyncio
async def test_background_refresh_clears_only_the_push_mark_on_an_unchanged_pulled_row():
    """拉数行先被标 consol_push、快照没变 ⇒ 清标记。公式值已变过的原因留下。"""
    async def _refresh(record):
        return await svc.fill_by_formula(
            _FakeDb(), record.project_id, 2025, SECTION, node_key=NODE, template_type=TT,
            preserve_pulled=True, _precomputed_cells=[], _precomputed_is_root_consol=True,
            _preloaded_records={(SECTION, NODE): record},
        )

    pushed = _record(_residue_rows(), stale=True, source="detail_mapping")
    cleared = await _refresh(pushed)
    assert cleared["status"] == "kept_pulled" and cleared["stale_marked"] is False and cleared["is_stale"] is False
    assert (pushed.is_stale, pushed.stale_reason, pushed.stale_at) == (False, None, None)
    assert pushed.data["_last_write_source"] == "detail_mapping"

    for reason in (
        ConsolNoteStaleSource.FORMULA_VALUE_CHANGED.value,
        ConsolNoteStaleSource.NO_FORMULA.value,
        ConsolNoteStaleSource.STANDALONE_NOTE_SAVED.value,
    ):
        kept = _record(_residue_rows(), stale=True, source="subtree_aggregate")
        kept.stale_reason = reason
        result = await _refresh(kept)
        assert result["stale_marked"] is False
        assert (kept.is_stale, kept.stale_reason) == (True, reason)
        assert kept.last_formula_value == SNAPSHOT


@pytest.mark.asyncio
async def test_refresh_revisits_only_sections_that_already_have_legacy_rows(monkeypatch):
    """node_key 为空的旧行只重刷已有章节，不给没有旧行的章节再调一次。"""
    from app.services import consol_push_notes as push

    sections = ["五-5-1", "五-5-9", "五-64-1"]
    calls: list[tuple] = []

    async def fill_sections(_db, _project_id, _year, section_ids, **kwargs):
        calls.append((kwargs["node_key"], list(section_ids)))
        return {"results": [{"section_id": s, "status": "kept_pulled", "is_stale": False} for s in section_ids], "failures": []}

    class _Legacy:
        def scalars(self):
            return self

        def all(self):
            return ["五-5-9", "不在本次章节里"]

    monkeypatch.setattr(push, "_mark_notes_stale", AsyncMock(return_value=1))
    monkeypatch.setattr(svc, "resolve_note_template_type", AsyncMock(return_value=TT))
    monkeypatch.setattr(svc, "consol_note_tables", lambda _tt: [{"section_id": s} for s in sections])
    monkeypatch.setattr(svc, "fill_note_sections", fill_sections)
    monkeypatch.setattr(
        "app.services.consol_report_view_service.load_view_context", AsyncMock(return_value=SimpleNamespace()),
    )
    tree = SimpleNamespace(node_key="G:consol", children=[])
    db = SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock(), execute=AsyncMock(return_value=_Legacy()))

    stats = await push._refresh_notes(db, uuid.uuid4(), 2025, tree=tree, context=object())
    assert calls == [("G:consol", sections), (None, ["五-5-9"])]
    assert stats["kept_pulled_count"] == 4 and stats["kept_pending_count"] == 0
    assert "保留单体附注拉数 4" in push.note_step_verdict(stats)[1]
    assert "待重新汇总" not in push.note_step_verdict(stats)[1]

"""拉数行待更新：不覆盖已有原因，快照未变只清 consol_push。"""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services.consol_note_stale_state import ConsolNoteStaleSource, settle_pulled_stale
from tests.services.test_consol_note_stale_state import YEAR, _note, _read_notes, stale_db

assert stale_db  # 夹具定义在原模块，导入后供本文件用例使用


def test_settle_pulled_stale_clears_only_an_unchanged_push_mark():
    """快照没变只清本次推送打上的 consol_push；已有真实原因留下，公式值变了改标。"""
    now = datetime(2026, 12, 26, 1, 0, tzinfo=timezone.utc)
    same = {"cells": [{"row_index": 1, "col_index": 1, "value": "1"}]}
    pushed = SimpleNamespace(is_stale=True, stale_reason="consol_push", stale_at=now, last_formula_value=same)
    assert settle_pulled_stale(pushed, same, False, now) is False
    assert (pushed.is_stale, pushed.stale_reason, pushed.stale_at) == (False, None, None)

    for reason in ("formula_value_changed", "no_formula", "standalone_note_saved"):
        kept = SimpleNamespace(is_stale=True, stale_reason=reason, stale_at=now, last_formula_value=same)
        assert settle_pulled_stale(kept, same, False, now) is False
        assert (kept.is_stale, kept.stale_reason, kept.stale_at, kept.last_formula_value) == (True, reason, now, same)

    changed = SimpleNamespace(is_stale=True, stale_reason="consol_push", stale_at=now, last_formula_value=None)
    new_values = {"cells": [{"row_index": 0, "col_index": 1, "value": "9"}]}
    assert settle_pulled_stale(changed, new_values, True, now) is True
    assert changed.stale_reason == ConsolNoteStaleSource.FORMULA_VALUE_CHANGED.value
    assert changed.last_formula_value is new_values


@pytest.mark.asyncio
async def test_push_writer_does_not_replace_an_existing_stale_reason(stale_db):
    """已待更新的行保持原原因。盖成 consol_push 后，快照没变的刷新会把真实原因清掉。"""
    from app.services.consol_push_notes import _mark_notes_stale

    project_id = uuid4()
    marked_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
    async with stale_db() as db:
        db.add_all([
            _note(
                project_id, section_id="五、1", is_stale=True,
                stale_reason=ConsolNoteStaleSource.FORMULA_VALUE_CHANGED.value, stale_at=marked_at,
            ),
            _note(project_id, section_id="五、2"),
        ])
        await db.commit()
        count = await _mark_notes_stale(db, project_id, YEAR)
        await db.commit()

    assert count == 1
    rows = await _read_notes(stale_db, project_id, section_id=None)
    kept = next(row for row in rows if row.section_id == "五、1")
    fresh = next(row for row in rows if row.section_id == "五、2")
    assert kept.stale_reason == ConsolNoteStaleSource.FORMULA_VALUE_CHANGED.value
    assert fresh.is_stale is True and fresh.stale_reason == ConsolNoteStaleSource.CONSOL_PUSH.value

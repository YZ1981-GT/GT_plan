"""已同步章节（显示源 = ``sub_table_data`` 投影）的写入方收口。

spec disclosure-dynamic-rows-from-workpaper R1：
* 生成 / 重新生成补模板表只补 ``_tables``，不塞进投影（R1.1）；
* 模板绑定刷新遇投影生效的章节一律不写，治理域外也记 ``inactive_container``（R1.2）；
* 存量清理工具只认注入的模板骨架表，不删 builder 行、不删有人工值的表（R1.3）。
"""
from __future__ import annotations

import copy
import importlib.util
import sys
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.models.report_models import ContentType, DisclosureNote, SourceTemplate
from app.services.disclosure_engine import DisclosureEngine, _append_missing_template_tables

_TOOL = Path(__file__).resolve().parents[1] / "scripts" / "fix" / "fix_note_injected_template_subtables.py"
_spec = importlib.util.spec_from_file_location("fix_note_injected_template_subtables", _TOOL)
tool = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = tool
_spec.loader.exec_module(tool)

#: 不在治理域（登记表）里的章节
UNGOVERNED = "五、999"
TABLE = "投资性房地产"


def _template_table(name: str = TABLE) -> dict:
    return {"name": name, "headers": ["项目", "期末", "期初"], "rows": [
        {"label": "房屋", "values": [5.0, 1.0], "_cell_modes": {"0": "auto", "1": "manual"},
         "_cell_meta": {"0": {"binding_id": "x"}}},
        {"label": "合计", "values": [5.0, 1.0], "is_total": True},
    ]}


def _synced_td() -> dict:
    return {"_source": "workpaper", "_tables": [],
            "sub_table_data": {"应收账款": [{"label": "甲", "end_amount": 1}]},
            "_sub_table_columns": {"应收账款": [{"key": "end_amount"}]}}


# ─── R1.1 ────────────────────────────────────────────────────────────────────

def test_append_missing_template_tables_only_touches_tables():
    existing = _synced_td()
    sub_before = copy.deepcopy(existing["sub_table_data"])
    cols_before = copy.deepcopy(existing["_sub_table_columns"])
    _append_missing_template_tables(existing, {"_tables": [_template_table(), _template_table("应收账款")]})
    assert existing["sub_table_data"] == sub_before, "模板表不得塞进投影"
    assert existing["_sub_table_columns"] == cols_before
    assert [t["name"] for t in existing["_tables"]] == [TABLE, "应收账款"], "缺的表仍补进结构元数据"


def test_append_missing_template_tables_keeps_existing_same_name():
    existing = {"_tables": [{"name": TABLE, "rows": []}]}
    _append_missing_template_tables(existing, {"_tables": [_template_table()]})
    assert existing["_tables"] == [{"name": TABLE, "rows": []}]


# ─── R1.2 ────────────────────────────────────────────────────────────────────

def _note(td: dict) -> MagicMock:
    note = MagicMock(spec=DisclosureNote)
    note.note_section, note.content_type, note.table_data = UNGOVERNED, ContentType.table, td
    note.source_template, note.is_local_override, note.is_deleted = SourceTemplate.listed, False, False
    return note


def _db(note) -> MagicMock:
    db = MagicMock()
    db.flush, db.rollback, db.add = AsyncMock(), AsyncMock(), MagicMock()
    result = MagicMock()
    result.scalars.return_value.all.return_value = [note]
    db.execute = AsyncMock(return_value=result)
    return db


@pytest.mark.asyncio
async def test_refill_outside_domain_does_not_write_shadowed_tables():
    td = {**_synced_td(), "_tables": [_template_table()]}
    before = copy.deepcopy(td)
    eng = DisclosureEngine(_db(_note(td)))
    binding = {"tables": [{"rows": [{"label": "房屋", "cells": [{"col": 0, "source": "tb"}]}]}]}
    with (patch.object(eng, "_preload_data_for_notes", new_callable=AsyncMock),
          patch.object(eng, "_get_active_template_type", new=AsyncMock(return_value="listed")),
          patch("app.services.note_template_bindings_loader.get_binding_for_section", return_value=binding),
          patch("app.services.note_source_resolvers.dispatch_resolver", new=AsyncMock(return_value=999.0)),
          patch("sqlalchemy.orm.attributes.flag_modified")):
        report = await eng.refill_sections(uuid.uuid4(), 2025, [UNGOVERNED], skip_manual=True)
    assert td == before, "治理域外的已同步章节也不写被遮住的 _tables"
    assert report.cells_updated == 0 and report.changed_sections == []
    assert [(b["reason_code"], b["owner_id"]) for b in report.blocked_writes] == [
        ("inactive_container", "workpaper_sync")]


@pytest.mark.asyncio
async def test_refill_outside_domain_without_projection_still_refills():
    """对照：没有投影的模板章节照常刷新（避免判据把所有章节都挡掉）。"""
    td = {"_tables": [_template_table()]}
    td["_tables"][0]["rows"][0]["_cell_meta"] = {"0": {"semantic": "closing_balance"}}
    eng = DisclosureEngine(_db(_note(td)))
    tb_end = {"source": "trial_balance", "field": "audited", "account_codes": ["1521"], "mode": "auto"}
    binding = {"tables": [{
        "header_normalize": [{"semantic": "row_label"}, {"semantic": "closing_balance"},
                             {"semantic": "opening_balance"}],
        "rows": {"房屋": {"binding": {"closing_balance": tb_end}}},
    }]}
    with (patch.object(eng, "_preload_data_for_notes", new_callable=AsyncMock),
          patch.object(eng, "_get_active_template_type", new=AsyncMock(return_value="listed")),
          patch("app.services.note_template_bindings_loader.get_binding_for_section", return_value=binding),
          patch("app.services.note_source_resolvers.dispatch_resolver", new=AsyncMock(return_value=999.0)),
          patch("sqlalchemy.orm.attributes.flag_modified")):
        report = await eng.refill_sections(uuid.uuid4(), 2025, [UNGOVERNED], skip_manual=True)
    assert report.blocked_writes == []
    assert td["_tables"][0]["rows"][0]["values"][0] == 999.0
    assert report.cells_updated >= 1


# ─── R1.3 清理工具 ────────────────────────────────────────────────────────────

def _injected_td(manual_value=None) -> dict:
    td = _synced_td()
    tpl = _template_table()
    tpl["rows"][0]["values"][1] = manual_value
    td["sub_table_data"][TABLE] = tpl
    td["sub_table_data"]["受限明细"] = [{"label": "保证金", "values": [None, None],
                                         "_cell_modes": {"0": "manual", "1": "manual"}}]
    td["_sub_table_columns"][TABLE] = [{"key": "x"}]
    return td


def test_injected_keys_finds_wrapped_and_values_rows_only():
    td = _injected_td()
    assert sorted(tool.injected_keys(td)) == sorted([TABLE, "受限明细"])
    new_td, keys = tool.strip_injected(td)
    assert sorted(keys) == sorted([TABLE, "受限明细"])
    assert list(new_td["sub_table_data"]) == ["应收账款"], "builder 行（平铺字段）保留"
    assert list(new_td["_sub_table_columns"]) == ["应收账款"]
    assert TABLE in td["sub_table_data"], "不改入参"


def test_injected_keys_ignores_non_workpaper_source_and_builder_rows():
    td = _injected_td()
    td["_source"] = "template"
    assert tool.injected_keys(td) == []
    assert tool.injected_keys(_synced_td()) == []
    assert tool.injected_keys(None) == []


def test_manual_cell_with_value_is_kept_but_empty_manual_default_is_not():
    td = _injected_td(manual_value=3.0)
    assert tool.has_manual_cells(td["sub_table_data"][TABLE]) is True
    assert tool.has_manual_cells(td["sub_table_data"]["受限明细"]) is False, "模板默认 manual 空格不算人工填写"
    assert tool.injected_keys(td) == ["受限明细"]
    assert sorted(tool.injected_keys(td, include_manual=True)) == sorted([TABLE, "受限明细"])

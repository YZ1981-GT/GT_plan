"""子表顺序不依赖 jsonb 键序（2026-12-15 合并附注工作台左栏标题乱序）。

PG jsonb 把对象键重排成「先短后长、再按字节」：重药安徽 八、5 读回时「收回或转回的坏账准备」
（最短表名）排到「（1）按账龄披露应收账款」之前。投影改按 ``_sub_table_order`` → ``_tables`` 表名排序。
"""
from __future__ import annotations

from types import SimpleNamespace

from app.services.note_sub_table_projector import (
    merge_sub_table_order,
    project_sub_tables,
    sub_table_order,
)

A, B, C = "（1）按账龄披露应收账款", "（3）本期计提、收回或转回的坏账准备情况", "收回或转回的坏账准备"


def _jsonb_order(keys):
    return sorted(keys, key=lambda k: (len(k.encode("utf-8")), k.encode("utf-8")))


def _td(order_key=None, legacy=None):
    sub = {k: [{"label": "x"}] for k in _jsonb_order([A, B, C])}
    td = {"_source": "workpaper", "sub_table_data": sub}
    if order_key is not None:
        td["_sub_table_order"] = order_key
    if legacy is not None:
        td["_tables"] = [{"name": n} for n in legacy]
    return td


def test_projection_follows_explicit_order_not_jsonb_key_order():
    assert list(_td()["sub_table_data"])[0] == C, "夹具须复现 jsonb 把最短表名排第一"
    assert [t["name"] for t in project_sub_tables(_td([A, B, C]))] == [A, B, C]


def test_projection_falls_back_to_legacy_tables_order():
    assert [t["name"] for t in project_sub_tables(_td(legacy=[A, B, C]))] == [A, B, C]


def test_unknown_tables_go_last_and_explicit_wins_over_legacy():
    assert sub_table_order({"_sub_table_order": [B], "_tables": [{"name": A}, {"name": B}]}) == [B, A]
    assert [t["name"] for t in project_sub_tables(_td([A]))][0] == A


def test_merge_keeps_previous_and_inserts_new_after_anchor():
    assert merge_sub_table_order([A, C], [A, B], [A, B, C]) == [A, B, C]
    assert merge_sub_table_order([], [A, B, C], _jsonb_order([A, B, C])) == [A, B, C]
    assert merge_sub_table_order([A, B, C], [], [A, C]) == [A, C], "删掉的表移出名单"


def test_workbench_same_number_continuation_nests_and_keeps_parent(monkeypatch):
    """「（2）…（续：期初数）」是（2）的续表：挂在（2）下，其后的无编号附表仍挂（2）（全库扫描 45 个多表章节得出）。"""
    from app.services import consol_note_standalone_reader as reader
    from app.services.consol_note_workbench_source import _source_tables

    p2, p2c, sub, p3 = "（2）按坏账准备计提方法分类", "(2) 按坏账准备计提方法分类（续：期初数）", "期末单项计提", "（3）本期计提"
    tables = [{"name": x, "headers": ["项目"], "rows": []} for x in (p2, p2c, sub, p3)]
    monkeypatch.setattr(reader, "_tables_of", lambda *a, **k: tables)
    items = _source_tables(SimpleNamespace(table_data={}, note_section="八、5", section_title="应收账款"))
    assert [(i["title"], i["level"]) for i in items if i["_kind"] == "heading"] == [(p2, 1), (p2c, 2), (sub, 2), (p3, 1)]
    assert [i["display_path"] for i in items if i["_kind"] == "table"] == [[p2], [p2, p2c], [p2, sub], [p3]]


def test_workbench_unnumbered_table_nests_under_previous_numbered_heading(monkeypatch):
    from app.services import consol_note_standalone_reader as reader
    from app.services.consol_note_workbench_source import _source_tables

    tables = [{"name": n, "headers": ["项目", "金额"], "rows": [{"label": "x", "values": [1]}]} for n in (A, B, C)]
    monkeypatch.setattr(reader, "_tables_of", lambda *a, **k: tables)
    items = _source_tables(SimpleNamespace(table_data={}, note_section="八、5", section_title="应收账款"))
    heads = [(i["title"], i["level"]) for i in items if i["_kind"] == "heading"]
    assert heads == [(A, 1), (B, 1), (C, 2)]
    last = [i for i in items if i["_kind"] == "table"][-1]
    assert last["display_path"] == [B, C] and last["heading_path"] == [C], "heading_path 是表身份，保持单层"

"""D5-2 明细逐行值来源记录（``d5_linkage_parts.row_value_records``，2026-12-16 P2）。

三条元数据 ``d5-2.audited-amount`` / ``d5-2.end-balance`` / ``d5-2.end-audited`` 的值绑定写入方：
键 ``D5-2-rows:{rowId}:{priorAudited|endBalance|endAudited}``，值与 :func:`recalc_row` / 前端
``useD5FormulaEngine`` 同口径；rowId 缺失或重复的行不记（键不唯一，同 D1 ``customer_records``）。
"""
from __future__ import annotations

import uuid

from app.services.formula_hub import d5_adjudication as m
from app.services.formula_hub import d5_linkage_parts as p5


def _rows(*raws):
    return m.detail_rows(__import__("json").dumps(list(raws), ensure_ascii=False))


def _values(records):
    return {key.rsplit(":", 2)[-2] + ":" + key.rsplit(":", 1)[-1]: value for key, value, *_ in records}


def test_row_values_match_recalc_row() -> None:
    raw = {"rowId": "r-1", "category": "应收票据", "itemName": "票据A", "priorUnadjusted": 100, "priorAje": 5,
           "priorRje": 2, "periodIncrease": 30, "periodDecrease": 10, "entityReclass": 7, "endUnadjusted": 127,
           "endAje": 3, "endRje": 1}
    recs = p5.row_value_records(uuid.uuid4(), _rows(raw))
    got = {key.split(":")[-1]: value for key, value, *_ in recs}
    # recalc_row 同式：期初审定 = 100+5+2；期末余额 = 100+30−10；期末未审 = 120+7；期末审定 = 127+3+1
    ref = p5.recalc_row(raw)
    assert got["priorAudited"] == ref["priorAudited"] == 107
    assert got["endBalance"] == ref["endBalance"] == 120
    assert got["endAudited"] == ref["endAudited"] == 131
    assert len(recs) == 3


def test_missing_or_duplicate_row_id_not_recorded() -> None:
    good = {"rowId": "r-1", "category": "应收账款", "itemName": "甲", "priorUnadjusted": 10}
    dup_a = {**good, "itemName": "乙"}
    no_id = {k: v for k, v in good.items() if k != "rowId"}
    recs = p5.row_value_records(uuid.uuid4(), _rows(good, dup_a, no_id))
    # 只有第一行 r-1 记（重复 / 无主键跳过），每行 3 条
    assert len(recs) == 3
    assert all(":r-1:" in key for key, *_ in recs)


def test_all_records_includes_row_values() -> None:
    raw = {"rowId": "r-9", "category": "应收票据", "itemName": "票据Z", "priorUnadjusted": 50, "priorAje": 0,
           "priorRje": 0, "periodIncrease": 0, "periodDecrease": 0, "endUnadjusted": 50, "endAje": 0, "endRje": 0}
    import json
    remarks = {m.DETAIL_ITEM: json.dumps([raw], ensure_ascii=False)}
    recs = p5.all_records(uuid.uuid4(), remarks, None, None)
    row_keys = [key for key, *_ in recs if ":r-9:" in key]
    assert sorted(key.split(":")[-1] for key in row_keys) == ["endAudited", "endBalance", "priorAudited"]
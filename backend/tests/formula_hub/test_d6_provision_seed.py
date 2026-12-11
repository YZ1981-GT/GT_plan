"""D6-3 跟随试算表 1142 + 1231-05（d6_linkage_parts.seed_provision）。

【测试】项目造数实测：减值准备余额 30,000 而 D6-3 没有行 ⇒ D6-1 坏账准备合计 0、与试算表差整额、附注减值准备表为空。
判据：①没有行时记一行「按组合评估计提」，期初 + 计提 − 转回 = 期末未审 ②只剩这一行且没改过时跟着试算表更新，金额相同不重写
③审计员改过或拆了行不动 ④试算表全 0 且没有行不写。
"""
from __future__ import annotations

import json

from app.services.formula_hub import d6_adjudication as m
from app.services.formula_hub import d6_linkage_parts as parts


def _rows(written):
    return json.loads(written[m.PROVISION_ITEM])


def test_empty_d6_3_gets_one_group_row_that_rolls_forward():
    written, report = parts.seed_provision({}, {"opening": 10000.0, "unadjusted": 30000.0, "audited": 30000.0})
    [row] = _rows(written)
    assert row["rowId"] == parts.PROVISION_SEED_ROW_ID and row["category"] == "group" and row["itemName"] == "按组合评估计提"
    assert (row["priorUnadjusted"], row["provision"], row["reversal"], row["endUnadjusted"]) == (10000, 20000, 0, 30000)
    assert report["rows"] == 1 and "拆分" in report["note"]
    _w, _r = parts.seed_provision({}, {"opening": 50.0, "unadjusted": 20.0, "audited": 20.0})
    assert (_rows(_w)[0]["provision"], _rows(_w)[0]["reversal"]) == (0, 30), "净减记转回"


def test_untouched_seed_row_follows_tb_but_edited_or_split_rows_are_left_alone():
    first, _ = parts.seed_provision({}, {"opening": 10000.0, "unadjusted": 30000.0, "audited": 30000.0})
    assert parts.seed_provision(first, {"opening": 10000.0, "unadjusted": 30000.0, "audited": 30000.0}) == ({}, None)
    row = _rows(first)[0]
    first[m.PROVISION_ITEM] = json.dumps([{**row, "endAje": 500}])  # 调整带入不算改种子
    again, _ = parts.seed_provision(first, {"opening": 10000.0, "unadjusted": 40000.0, "audited": 40000.0})
    moved = _rows(again)[0]
    assert moved["provision"] == 30000 and moved["endAje"] == 500 and moved["endAudited"] == 40500
    edited = {**first, m.PROVISION_ITEM: json.dumps([{**row, "provision": 1}])}
    assert parts.seed_provision(edited, {"opening": 0.0, "unadjusted": 9.0, "audited": 9.0}) == ({}, None)
    own = {**first, m.PROVISION_ITEM: json.dumps([{**row, "rowId": "user-row"}])}  # 金额碰巧相同的手工行
    assert parts.seed_provision(own, {"opening": 0.0, "unadjusted": 9.0, "audited": 9.0}) == ({}, None)
    split = {m.PROVISION_ITEM: json.dumps([row, {**row, "rowId": "r2"}])}
    assert parts.seed_provision(split, {"opening": 0.0, "unadjusted": 9.0, "audited": 9.0}) == ({}, None)


def test_zero_tb_without_rows_writes_nothing():
    assert parts.seed_provision({}, {"opening": 0.0, "unadjusted": 0.0, "audited": 0.0}) == ({}, None)
    assert parts.seed_provision({}, None) == ({}, None)

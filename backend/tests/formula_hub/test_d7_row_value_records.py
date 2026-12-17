"""D7-2 明细逐行值来源记录（``d7_value_sources.row_value_records``，spec d-cycle-formula-second-tier-closure 任务 4）。

两条元数据 ``d7-2.audited-amount``（期初审定）/ ``d7-2.credit-end-balance``（期末余额）的值绑定写入方：
键 ``D7-2-rows:{rowId}:{priorAudited|endBalance|endAudited}``，值与 :func:`d7_detail_seed.recalc_row` /
前端 ``useD7Detail.recalcRow``（贷方科目口径）同口径；rowId 缺失或重复的行不记（键不唯一，同 D5 样板）。
"""
from __future__ import annotations

import json
import uuid

from app.services.formula_hub import d7_adjudication as m
from app.services.formula_hub import d7_detail_seed as s7
from app.services.formula_hub import d7_value_sources as vs
from app.services.formula_hub import d7_value_bindings as vb

WP = uuid.UUID(int=13)
SEGMENTS = [("within1", "1年以内", 0), ("y1to2", "1-2年", 366)]


def _rows(*raws):
    return m.detail_rows(json.dumps(list(raws), ensure_ascii=False))


def _raw(row_id="r-1", **kw):
    base = {"rowId": row_id, "companyName": f"单位{row_id}", "natureType": "预收货款",
            "priorUnadjusted": 100.0, "priorAje": 5.0, "priorRje": 2.0,
            "creditAmount": 50.0, "debitAmount": 30.0, "entityReclass": 7.0,
            "endAje": 3.0, "endRje": 1.0}
    base.update(kw)
    return base


# ── 有数据：与 recalc_row 同式现算 ─────────────────────────────────────────


def test_row_values_match_recalc_row() -> None:
    raw = _raw()
    recs = vs.row_value_records(WP, _rows(raw))
    got = {key.split(":")[-1]: value for key, value, *_ in recs}
    # recalc_row 同式（贷方科目）：期初审定 = 100+5+2；期末余额 = 100+50−30；期末未审 = 120+7；期末审定 = 127+3+1
    ref = s7.recalc_row(dict(raw))
    assert got["priorAudited"] == ref["priorAudited"] == 107
    assert got["endBalance"] == ref["endBalance"] == 120
    assert got["endAudited"] == ref["endAudited"] == 131
    assert len(recs) == 3


def test_credit_side_sign_convention() -> None:
    """贷方科目口径：期末余额 = 期初未审 + 贷方 − 借方（借方发生大于贷方 ⇒ 期末余额下降，不是全 0）。"""
    raw = _raw(priorUnadjusted=200.0, creditAmount=10.0, debitAmount=80.0, priorAje=0, priorRje=0,
               entityReclass=0, endAje=0, endRje=0)
    recs = vs.row_value_records(WP, _rows(raw))
    got = {key.split(":")[-1]: value for key, value, *_ in recs}
    assert got["endBalance"] == 130.0


def test_values_recomputed_not_model_columns() -> None:
    """🔴 变异靶：原始行里的派生列（priorAudited / endBalance 等录入值）被故意写错 ⇒ 产出必须按公式
    现算的口径，不受模型列污染（D5 教训：取模型列会全 0 / 会取到陈旧值）。"""
    raw = _raw(priorUnadjusted=100.0, priorAje=5.0, priorRje=2.0, creditAmount=50.0, debitAmount=30.0,
               # 模型行映射的派生列写成完全错误的值——写入方不许读它们
               priorAudited=99999, endBalance=88888, endUnadjusted=77777, endAudited=66666)
    recs = vs.row_value_records(WP, _rows(raw))
    got = {key.split(":")[-1]: value for key, value, *_ in recs}
    assert got["priorAudited"] == 107, "期初审定必须现算（100+5+2），不是模型列的 99999"
    assert got["endBalance"] == 120, "期末余额必须现算（100+50−30），不是模型列的 88888"
    assert got["endAudited"] == 131, "期末审定必须现算（120+7+3+1），不是模型列的 66666"


# ── 缺字段 / 无行 / 重复 rowId ─────────────────────────────────────────────


def test_missing_amount_fields_default_to_zero() -> None:
    """原始行缺列 ⇒ 按 0 计（parse_num 口径），行照记不跳过。"""
    raw = {"rowId": "r-2", "companyName": "乙", "priorUnadjusted": 40.0}
    recs = vs.row_value_records(WP, _rows(raw))
    got = {key.split(":")[-1]: value for key, value, *_ in recs}
    assert got["priorAudited"] == 40.0
    assert got["endBalance"] == 40.0
    assert got["endAudited"] == 40.0


def test_missing_or_duplicate_row_id_not_recorded() -> None:
    good = _raw("r-1")
    dup = _raw("r-1", companyName="重复")
    no_id = {k: v for k, v in _raw("r-3").items() if k != "rowId"}
    recs = vs.row_value_records(WP, _rows(good, dup, no_id))
    # 只有第一行 r-1 记（重复 / 无主键跳过），每行 3 条
    assert len(recs) == 3
    assert all(":r-1:" in key for key, *_ in recs)


def test_no_rows_no_records() -> None:
    assert vs.row_value_records(WP, []) == []


def test_all_records_includes_row_values() -> None:
    raw = _raw("r-9")
    remarks = {m.DETAIL_ITEM: json.dumps([raw], ensure_ascii=False)}
    recs = vs.all_records(WP, remarks, None, SEGMENTS)
    row_keys = [key for key, *_ in recs if ":r-9:" in key
                and key.split(":")[-1] in ("priorAudited", "endBalance", "endAudited")]
    assert sorted(key.split(":")[-1] for key in row_keys) == ["endAudited", "endBalance", "priorAudited"]


def test_all_records_without_detail_no_row_values() -> None:
    """明细没有行 ⇒ 不产出逐行键（宁缺勿造）。"""
    recs = vs.all_records(WP, {}, None, SEGMENTS)
    assert not any(key.split(":")[-1] in ("priorAudited", "endBalance", "endAudited")
                   and key.split(":")[2] == m.DETAIL_ITEM and key.split(":")[-2] not in ("total",)
                   and not key.split(":")[-2].startswith(("nature-", "aging-")) for key, *_ in recs)


# ── 标签口径：纯中文可追溯 ────────────────────────────────────────────────


def test_labels_and_atoms_have_no_ascii_identifiers() -> None:
    import re

    raw = _raw()
    recs = vs.row_value_records(WP, _rows(raw))
    pat = re.compile(r"[A-Za-z_][A-Za-z0-9_]{2,}")
    for _key, _value, inputs, label, rule in recs:
        assert not pat.search(label), label
        assert not pat.search(rule), rule
        for atom in inputs:
            assert not pat.search(atom["key"]), atom["key"]


# ── 绑定形状与 REALTIME 不回流 ─────────────────────────────────────────────


def test_bindings_registered_with_each_row_shape() -> None:
    audited = [b for b in vb.BINDINGS if b.meta_id == "d7-2.audited-amount"]
    end_bal = [b for b in vb.BINDINGS if b.meta_id == "d7-2.credit-end-balance"]
    assert len(audited) == 1 and audited[0].item == "D7-2-rows" and audited[0].row == "*" \
        and audited[0].field == "priorAudited" and not audited[0].labels_source
    assert len(end_bal) == 1 and end_bal[0].field == "endBalance" and not end_bal[0].labels_source


def test_promoted_ids_not_in_realtime() -> None:
    for meta_id in ("d7-2.audited-amount", "d7-2.credit-end-balance"):
        assert meta_id not in vb.REALTIME, f"{meta_id} 已转正不得回流 REALTIME"
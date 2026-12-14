"""D1 实例键稳定性边界（spec d1-formula-center-value-and-binding-closure 任务 12.2，R9.1~R9.3）。

- 同名种类：D1-2 两行同名 ⇒ 两个展开条目名称各带「（第 1 行）」「（第 2 行）」，说明写「D1-2 有 2 行同为 {名称}」，
  实例键（slug）仍按 rowId 分开；名称唯一的种类原样；
- 全中文 rowId：有金额、派生不出实例键的行不展开，计入「未识别种类」条目并在说明中点名行名。
"""
from __future__ import annotations

import json

from app.services.formula_hub import d1_formula_instance as fi
from app.services.formula_hub import formula_instance as gfi
from app.services.formula_hub import linkage_d1 as m

META = fi.load_meta()
WP = "11111111-2222-3333-4444-555555555555"
ALL_SHEETS = frozenset({"directory", "D1", "D1A", *(f"D1-{i}" for i in range(1, 17)), "附注上市", "附注国企"})
NOTE_TYPE_META = [e for e in META if e.get("expand") == "noteType"]


def _responses(rows: list[dict]) -> dict:
    return {m.CAT_ROWS_KEY: {"remark": json.dumps(rows, ensure_ascii=False), "conclusion": None}}


def _build(rows: list[dict]) -> list[dict]:
    snap = fi.InstanceSnapshot(wp_id=WP, sheets=ALL_SHEETS, **fi.note_type_facts(_responses(rows)))
    return fi.build_entries(META, snap, sheet_codes_of=lambda t: [t])


def _expanded(out: list[dict], key: str) -> list[dict]:
    return [e for e in out if e.get("instance_key") == key]


SAME_NAME_ROWS = [
    {"rowId": "fixed-bank", "category": "银行承兑汇票", "priorUnadjusted": 100},
    {"rowId": "dynamic-a1", "category": "信用证", "currentIncrease": 10},
    {"rowId": "dynamic-a2", "category": "信用证", "currentIncrease": 20},
    {"rowId": "dynamic-b1", "category": "财务公司承兑汇票", "currentIncrease": 5},
]


def test_disambiguate_numbers_every_duplicate_and_keeps_unique():
    kinds = (fi.NoteKind("bank", "银行承兑汇票"), fi.NoteKind("c-a1", "信用证"),
             fi.NoteKind("c-b1", "其他"), fi.NoteKind("c-a2", "信用证"))
    out = fi._disambiguate(kinds)
    assert [k.slug for k in out] == ["bank", "c-a1", "c-b1", "c-a2"]
    assert out[0] == kinds[0] and out[2] == kinds[2]  # 唯一名称原样（dup_total=1）
    assert (out[1].label, out[1].dup_total, out[1].dup_name) == ("信用证（第 1 行）", 2, "信用证")
    assert (out[3].label, out[3].dup_total, out[3].dup_name) == ("信用证（第 2 行）", 2, "信用证")


def test_same_name_rows_expand_with_row_numbers():
    out = _build(SAME_NAME_ROWS)
    assert NOTE_TYPE_META
    for meta in NOTE_TYPE_META:
        first = [e for e in _expanded(out, "c-a1") if e["id"].split(":")[2] == meta["id"]]
        second = [e for e in _expanded(out, "c-a2") if e["id"].split(":")[2] == meta["id"]]
        if not first:  # D1-4 小计只出有明细的种类，本夹具没有 D1-4 明细
            continue
        assert len(first) == len(second) == 1
        assert first[0]["row_name"] == f"{meta['name']} · 信用证（第 1 行）"
        assert second[0]["row_name"] == f"{meta['name']} · 信用证（第 2 行）"
        # 后缀插在结尾标识符括号组前（formula_instance.append_note），前端仍能把函数名拆进悬浮
        text, symbols = gfi.split_trailing_symbols(meta["source"])
        for e in (first[0], second[0]):
            assert e["formula_description"] == f"{text}；D1-2 有 2 行同为 信用证{meta['source'][len(text):]}"
            assert gfi.split_trailing_symbols(e["formula_description"])[1] == symbols
    hit = [e for e in out if e.get("instance_key") in {"c-a1", "c-a2"}]
    assert hit, "同名种类应展开出条目"
    # 名称唯一的种类原样：无编号、说明 = 元数据原文
    for e in _expanded(out, "c-b1") + _expanded(out, "bank"):
        assert "（第 " not in e["row_name"]
        meta = next(x for x in NOTE_TYPE_META if x["id"] == e["id"].split(":")[2])
        assert e["formula_description"] == meta["source"]


def test_same_name_numbering_consistent_on_d1_4():
    """D1-4 按种类小计取 D1-2 的消歧结果：同一 slug 两张表编号一致，M 按 D1-2 计。"""
    rows = SAME_NAME_ROWS + [{"rowId": "dynamic-a3", "category": "信用证", "currentIncrease": 1}]
    responses = _responses(rows)
    responses[m.BD_PORTFOLIO_KEY] = {"remark": json.dumps(
        [{"rowId": "p1", "label": "组合", "noteType": "信用证", "currentProvision": 2}], ensure_ascii=False),
        "conclusion": None}
    facts = fi.note_type_facts(responses)
    by_slug = {k.slug: k for k in facts["note_kinds"]}
    assert [by_slug[s].label for s in ("c-a1", "c-a2", "c-a3")] == [
        "信用证（第 1 行）", "信用证（第 2 行）", "信用证（第 3 行）"]
    for k in facts["d14_note_kinds"]:
        assert k == by_slug.get(k.slug, k)


def test_chinese_row_id_with_amount_goes_to_unclassified_and_named():
    rows = [{"rowId": "dynamic-信用", "category": "信用证", "currentIncrease": 30},
            {"rowId": "信用证行", "category": "国内信用证", "priorUnadjusted": 5},
            {"rowId": "dynamic-零值", "category": "零值行"}]  # 无金额：不计入
    assert m.category_slug("dynamic-信用", "信用证") == "" and m.category_slug("信用证行", "国内信用证") == ""
    facts = fi.note_type_facts(_responses(rows))
    assert facts["unclassified"]["D1-2"] == (2, ("信用证", "国内信用证"))
    assert [k.slug for k in facts["note_kinds"]] == ["bank", "commercial"]  # 不展开成种类
    out = _build(rows)
    d12_meta = [x for x in NOTE_TYPE_META if fi._note_type_upstream(x["id"]) == "D1-2"]
    assert d12_meta
    for meta in d12_meta:
        unk = [e for e in out if e["id"].split(":")[2] == meta["id"] and e.get("instance_key") == fi.UNCLASSIFIED_KEY]
        assert unk, meta["id"]
        for e in unk:
            assert e["row_name"].endswith(fi.UNCLASSIFIED_LABEL)
            assert "D1-2 有 2 行明细认不出票据种类" in e["formula_description"]
            assert "信用证" in e["formula_description"] and "国内信用证" in e["formula_description"]

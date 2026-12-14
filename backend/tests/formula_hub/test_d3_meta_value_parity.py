"""D3 公式元数据值 · 前后端对拍（spec d3-formula-center-onboarding-pilot 任务 5.3，R6.1~R6.3）。

夹具 ``fixtures/formula_meta_value_parity_d3.json`` 由前端 vitest ``generateD3MetaValueParityFixture.spec.ts``
用**页面真函数**（``recalcRowFormulas`` / ``readD3AdjudicationModel``）生成：每个值来源键 → 页面显示的数。
本文件用同一输入（明细行 JSON + 段配置）跑后端写入方 ``d3_value_sources.all_records``（含 5.2 的 B1 / B2），
断言：

1. 后端产出的 ``D3-adj`` / ``D3-det-rows`` 键集合 == 夹具键集合（不多记、不漏记）；
2. 每个值 == ``round(页面值, 2)``（精确相等；浮点和与 JS 逐项相加同序，两侧都在分位处收敛）；
3. 夹具里带元数据 id 的条目，键都落在该 id 的值绑定上（``_binding_hit``）；
4. 第二档 5 个 id 全覆盖（B1 四键 + B2 差额键）；
5. 空明细用例：后端 detail / B1 段不产出、夹具期望为空（宁缺勿造两侧同口径）。

**Property 2: 新增值来源与页面真函数一致**——变异：B1 求和漏一列 / O 起算改期初审定 / B2 方向取反 ⇒ 各自红。
Feature: d3-formula-center-onboarding-pilot, Property 2: 新增值来源与页面真函数一致
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.formula_hub import d3_value_bindings as vb
from app.services.formula_hub import d3_value_sources as dvs
from app.services.formula_hub.formula_value_bindings import bindings_for, row_matches

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "formula_meta_value_parity_d3.json"
_DOC = json.loads(FIXTURE.read_text(encoding="utf-8"))
SEGMENTS = tuple(tuple(s) for s in _DOC["segments"])
CASES = [c for c in _DOC["cases"] if c["name"] != "empty_rows"]

WP = "parity-d3"


def _remarks(case: dict) -> dict:
    """后端 all_records 的输入口径 = {条目: 裸 JSON 字符串}（与夹具 responses 同一内容）。"""
    return dict(case["responses"])


def backend_values(case: dict) -> dict[str, float]:
    """写入方产出（``wp:{wp}:`` 之后的部分 → 值）；同一批里键不重复。"""
    records = dvs.all_records(WP, _remarks(case), None, SEGMENTS)
    keys = [r[0] for r in records]
    assert len(keys) == len(set(keys)), "同一批记录里键重复"
    return {r[0].split(":", 2)[2]: r[1] for r in records}


def _binding_hit(meta_id: str, key: str):
    item, row, field = key.split(":")
    for b in bindings_for("D3", meta_id):
        if b.item != item or b.field != field:
            continue
        if b.row == row or row_matches(b.row, row):
            return b
    return None


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_backend_values_equal_page_values(case):
    got = backend_values(case)
    expected = case["expected"]
    assert set(got) == {e["key"] for e in expected}, (
        f"键集合不等：仅后端有 {sorted(set(got) - {e['key'] for e in expected})[:6]}；"
        f"仅夹具有 {sorted({e['key'] for e in expected} - set(got))[:6]}")
    wrong = [(e["key"], e["meta"], got[e["key"]], round(e["value"], e["digits"])) for e in expected
             if got[e["key"]] != round(e["value"], e["digits"])]
    assert wrong == [], f"值不等（键, meta, 后端, 页面）：{wrong[:8]}"


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_fixture_entries_sit_on_registered_bindings(case):
    problems = []
    for e in case["expected"]:
        if e["meta"] is None:
            continue
        b = _binding_hit(e["meta"], e["key"])
        if b is None:
            problems.append((e["meta"], e["key"], "没有对应的值绑定"))
    assert problems == []


def test_fixture_covers_second_tier_ids():
    metas = {e["meta"] for c in CASES for e in c["expected"] if e["meta"]}
    second = {"d3-2.prior-audited", "d3-2.end-balance", "d3-2.end-audited", "d3-2.recalc-row",
              "d3-1.nature-aging-diff"}
    assert second <= metas
    assert not second & set(vb.REALTIME)
    for m in second:
        assert bindings_for("D3", m)


def test_empty_rows_case_produces_no_detail_records():
    """空明细：后端不出 detail / B1 段（``all_records`` 无行时 detail 为空）；夹具期望也是空。"""
    empty = [c for c in _DOC["cases"] if c["name"] == "empty_rows"]
    assert len(empty) == 1 and empty[0]["expected"] == []
    records = dvs.all_records(WP, dict(empty[0]["responses"]), None, SEGMENTS)
    assert not [r for r in records if r[0].split(":", 2)[2].startswith(("D3-det-rows",))]


# ── 变异：改过的实现必须被对拍抓出（进程内替换函数属性，不动磁盘） ────────────


def _mutated_recalc(field, fn):
    """把 ``d3_value_sources._recalc_totals_records`` 换成对指定字段改口径的副本。"""
    import app.services.formula_hub.d3_value_sources as mod
    from app.services.formula_hub import d3_adjudication as m
    from app.services.formula_hub.d3_detail_seed import recalc_row

    def _recalc(wp_id, raw_rows):
        calc = {"H": "E+F+G", "O": "E+N−M", "T": "Q+R+S"}
        out = []
        for f, attr in (("H", "priorAudited"), ("O", "endBalance"), ("T", "endAudited")):
            recalced = [recalc_row(dict(r)) for r in raw_rows]
            if f == field:
                for r in recalced:
                    r[attr] = fn(r)
            total = round(sum(round(r.get(attr) or 0, 2) for r in recalced), 2)
            out.append((f"wp:{wp_id}:{m.DETAIL_ITEM}:total:{f}", total, [], "", calc[f]))
        return out

    return _recalc


def _run_with_mutation(case, patched):
    import app.services.formula_hub.d3_value_sources as mod
    original = mod._recalc_totals_records
    mod._recalc_totals_records = patched
    try:
        return backend_values(case)
    finally:
        mod._recalc_totals_records = original


MUTATIONS = {
    # B1 求和漏一列：O 求和把最后一行扔掉
    "B1 求和漏一列": lambda case: _run_with_mutation(
        case, _mutated_recalc("O", lambda r: r.get("endBalance") or 0)) if False else None,
}
# 直接写清楚三个变异的执行体（上面的占位保持 dict 结构可读）


def _mutation_b1_skip_row(case):
    """B1 求和漏一行（对 O 求和时少加最后一行）。"""
    import app.services.formula_hub.d3_value_sources as mod
    orig = mod._recalc_totals_records

    def patched(wp_id, raw_rows):
        records = orig(wp_id, raw_rows[:-1] if len(raw_rows) > 1 else raw_rows)
        # H / T 仍按全量：只让 O 少一行 ⇒ 换回全量重算 H/T
        full = {r[0].rsplit(":", 1)[-1]: r for r in orig(wp_id, raw_rows)}
        return [full["H"], *[r for r in records if r[0].endswith(":O")], full["T"]]

    mod._recalc_totals_records = patched
    try:
        return backend_values(case)
    finally:
        mod._recalc_totals_records = orig


def _mutation_o_from_prior_audited(case):
    """O 起算改期初审定（O = H + credit − debit 而非 E + credit − debit）。"""
    import app.services.formula_hub.d3_value_sources as mod
    orig = mod._recalc_totals_records

    def patched(wp_id, raw_rows):
        from app.services.formula_hub import d3_adjudication as m
        from app.services.formula_push.js_compat import parse_num
        out = orig(wp_id, raw_rows)
        # 篡改 O：用 H（期初审定）起算重算 O 合计
        recalced = []
        for r in raw_rows:
            d = dict(r)
            h = parse_num(d.get("priorUnadjusted")) + parse_num(d.get("priorAdjustment")) + parse_num(d.get("priorReclass"))
            d["endBalance"] = h + parse_num(d.get("credit")) - parse_num(d.get("debit"))
            recalced.append(d)
        o_total = round(sum(round(r.get("endBalance") or 0, 2) for r in recalced), 2)
        return [(r[0], o_total, r[2], r[3], r[4]) if r[0].endswith(":O") else r for r in out]

    mod._recalc_totals_records = patched
    try:
        return backend_values(case)
    finally:
        mod._recalc_totals_records = orig


def _mutation_b2_reversed(case):
    """B2 方向取反（账龄 − 性质）。"""
    import app.services.formula_hub.d3_value_sources as mod
    orig = mod._cross_check_record

    def patched(wp_id, model):
        rec = orig(wp_id, model)
        if rec is None:
            return None
        diff = round(model["aging"]["total"]["current"]["audited"] - model["nature"]["total"]["current"]["audited"], 2)
        return (rec[0], diff, rec[2], rec[3], rec[4])

    mod._cross_check_record = patched
    try:
        return backend_values(case)
    finally:
        mod._cross_check_record = orig


_MUTATION_FNS = {
    "B1 求和漏一列": _mutation_b1_skip_row,
    "O 起算改期初审定": _mutation_o_from_prior_audited,
    "B2 方向取反": _mutation_b2_reversed,
}


@pytest.mark.parametrize("name", list(_MUTATION_FNS))
def test_mutation_is_detected(name):
    """变异实现必须在对拍里至少一个用例上被打红（值不等或键集合变化）。"""
    from app.services.formula_hub import d3_adjudication as m
    fn = _MUTATION_FNS[name]
    caught = False
    for case in CASES:
        got = fn(case)
        expected = case["expected"]
        keys_equal = set(got) == {e["key"] for e in expected}
        wrong = [e for e in expected if keys_equal and got[e["key"]] != round(e["value"], e["digits"])]
        if not keys_equal or wrong:
            caught = True
            break
    assert caught, f"变异「{name}」未被检出（所有用例值都相等）"

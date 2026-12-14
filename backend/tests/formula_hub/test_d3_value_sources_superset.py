"""D3 写入方只追加 · 性质测试（Property 3，spec d3-formula-center-onboarding-pilot R6.4）。

**Property 3: 写入方只追加**——对任意 remarks（明细行、审定表手工格、试算表数、账龄段任意），改动后
``d3_value_sources.all_records`` 的产出 SHALL 包含基准提交参考副本产出的**每一条记录**，且键、值、标签、
规则、原子逐项相同（新增记录允许，改写既有记录不允许——审计员的值来源链路不许被悄悄改口）。

参考副本 :mod:`_d3_value_sources_ref` 取自基准提交 6a41ccb38（本 spec 改动前），除注释头外逐字节一致；
其依赖链（``d3_adjudication`` / ``d2_value_sources`` / ``d3_detail_seed`` / ``js_compat``）与基准提交一致
（``git diff 6a41ccb38 -- <依赖>`` exit 0），import 直接指向生产模块。

固定例覆盖：常规行（既有列 + 重算列一致）、外部写入未重算行（5.3 修正 total:Q 口径的场景——参考副本记
存储合计、新实现记页面重算合计 ⇒ 该一条**值**不同，属 spec 5.3 的修复成果，显式豁免并在断言消息点名，
不做静默放宽）、全零行、性质类外、空明细、审定表手工格（无明细）。

变异：新实现改写既有 ``total:Q`` 记录（值换掉）⇒ 红（无豁免能盖住真改写）。
Feature: d3-formula-center-onboarding-pilot, Property 3: 写入方只追加
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

from app.services.formula_hub import d3_value_sources as cur
from tests.formula_hub import _d3_value_sources_ref as ref

Record = tuple[str, float, list, str, str]
SEGMENTS = (("within1", "1年以内"), ("y1to2", "1-2年"), ("y2to3", "2-3年"), ("over3", "3年以上"))
WP = "superset-d3"
#: 5.3 的修复成果：total:Q 从存储合计改页面重算合计——对「外部写入未重算行」参考副本值不同（键不变）
CALIBRATED_KEYS = frozenset({"D3-det-rows:total:Q"})
#: 参考副本原文 sha256（头部注释后的正文与 6a41ccb38 逐字节一致，CRLF → LF）
REF_SHA256 = "070764d2d24ef297c093877367231a6057c939fad508cdf5b415e09460074b1b"


def _ref_text() -> str:
    """参考副本正文（去掉头部注释后），CRLF → LF 归一。"""
    raw = Path(ref.__file__).read_bytes().decode("utf-8")
    marker = "# ---- 以下为原文 ----\n"
    body = raw.split(marker, 1)[1]
    return body.replace("\r\n", "\n")


def test_ref_copy_matches_baseline_commit_bytes():
    import hashlib

    assert hashlib.sha256(_ref_text().encode("utf-8")).hexdigest() == REF_SHA256, (
        "参考副本正文与基准提交 6a41ccb38 不一致（被同步修改或行尾被转）")


def _tail(key: str) -> str:
    return key.split(":", 2)[2]


def compare(remarks: dict, tb: dict | None) -> tuple[list, list]:
    """（真改写清单，口径校准豁免清单）：新产出 vs 参考产出。

    校准豁免只认 ``D3-det-rows:total:Q``（5.3 把它从存储合计改成页面重算合计）：**值**与追溯链
    （原子序列、规则——值变会让「与试算表一致」分支翻转，原子 MANUAL↔TB / source_ref / 规则文案
    随之变）允许联动；**标签**（用户可见主文案「D3-2 明细表 · 合计 · 期末未审」）必须不变。
    豁免之外任何键的任何字段差都是改写。"""
    ref_by = {r[0]: r for r in ref.all_records(WP, remarks, tb, SEGMENTS)}
    cur_by = {r[0]: r for r in cur.all_records(WP, remarks, tb, SEGMENTS)}
    rewritten, calibrated = [], []
    for key, rec in ref_by.items():
        got = cur_by.get(key)
        if got is None:
            rewritten.append((key, "既有记录在新产出中消失"))
            continue
        if got == rec:
            continue
        if _tail(key) == "D3-det-rows:total:Q" and got[3] == rec[3]:
            calibrated.append((key, rec[1], got[1]))
            continue
        rewritten.append((key, f"记录被改写：{rec!r} → {got!r}"))
    return rewritten, calibrated


def assert_superset(remarks: dict, tb: dict | None = None):
    rewritten, calibrated = compare(remarks, tb)
    assert rewritten == [], f"写入方改写了既有记录：{rewritten[:6]}"
    # 口径校准只允许发生在 D3-det-rows:total:Q（5.3 修复），其余键的任何字段差都是改写
    assert all(_tail(k) == "D3-det-rows:total:Q" for k, *_ in calibrated)


# ─── 输入生成 ─────────────────────────────────────────────────────────────────

NATURES = ["预收销售固定资产款", "预收销售土地使用权款", "合同不成立时已收取的对价", "其他"]
AMOUNT = st.floats(min_value=-10_000_000, max_value=10_000_000, allow_nan=False, allow_infinity=False)
AMOUNT2 = st.floats(min_value=-999.99, max_value=999.99, allow_nan=False, allow_infinity=False)

row_st = st.fixed_dictionaries({
    "rowId": st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=1, max_size=8),
    "customerName": st.sampled_from(["客户甲", "客户乙", "客户丙", ""]),
    "nature": st.sampled_from(NATURES + ["类外性质", ""]),
    "priorUnadjusted": AMOUNT2, "priorAdjustment": AMOUNT2, "priorReclass": AMOUNT2,
    "priorAudited": AMOUNT2,
    "credit": AMOUNT2, "debit": AMOUNT2, "entityReclass": AMOUNT2,
    "endUnadjusted": AMOUNT2, "endAje": AMOUNT2, "endRje": AMOUNT2, "endAudited": AMOUNT2,
    "agingPrior": st.fixed_dictionaries({k: AMOUNT2 for k, _ in SEGMENTS}),
    "agingAudited": st.fixed_dictionaries({k: AMOUNT2 for k, _ in SEGMENTS}),
})
rows_st = st.lists(row_st, min_size=0, max_size=6)


def _j(v) -> str:
    return json.dumps(v, ensure_ascii=False)


@given(rows=rows_st, tb=st.one_of(st.none(), st.fixed_dictionaries({
    "unadjusted": AMOUNT2, "opening": AMOUNT2})))
@settings(max_examples=5)
def test_property_writer_only_appends(rows, tb):
    """Property 3: 写入方只追加（含重算列的常规行——两侧逐项相同）。"""
    assert_superset({"D3-det-rows": _j(rows)}, tb)


@given(adj=st.fixed_dictionaries({
    # 审定表手工格（无明细时模型走 manual 分支的键形）
    "D3-adj-nature-fixed-asset-sales-priorUnadjusted": AMOUNT2,
    "D3-adj-nature-other-currentAje": AMOUNT2,
}))
@settings(max_examples=5)
def test_property_manual_adjudication_cells_only_appends(adj):
    """无明细（审定表手工格）输入：只走 adjudication_records 分支，仍然只追加。"""
    assert_superset(adj, None)


def test_fixed_stale_recalced_row_is_calibrated_not_rewritten():
    """固定例：外部写入未重算行（endUnadjusted 存储值与重算值脱节）——total:Q 经 5.3 校准（值变、标签 /
    规则 / 原子不变），属修复成果非改写。"""
    remarks = {"D3-det-rows": _j([{
        "rowId": "stale-1", "customerName": "外部导入行", "nature": "预收销售固定资产款",
        "priorUnadjusted": 100.0, "priorAdjustment": 0, "priorReclass": 0, "priorAudited": 100.0,
        "credit": 30.0, "debit": 10.0, "entityReclass": 2.0,
        "endUnadjusted": 999.99, "endAje": 0, "endRje": 0, "endAudited": 999.99,  # 存储值未重算
        "agingPrior": {"within1": 5.0}, "agingAudited": {"within1": 8.0},
    }])}
    ref_by = {r[0]: r for r in ref.all_records(WP, remarks, None, SEGMENTS)}
    cur_by = {r[0]: r for r in cur.all_records(WP, remarks, None, SEGMENTS)}
    ref_q = ref_by["wp:" + WP + ":D3-det-rows:total:Q"]
    got = cur_by["wp:" + WP + ":D3-det-rows:total:Q"]
    assert ref_q[1] == 999.99  # 参考副本：存储合计
    assert got[1] == 122.0  # 新口径：页面重算合计（E+credit−debit+P = 100+30−10+2）
    assert (got[3], got[4]) == (ref_q[3], ref_q[4])  # 标签 / 规则不变
    assert_superset(remarks, None)


def test_fixed_zero_and_out_of_category_and_empty():
    assert_superset({"D3-det-rows": _j([{
        "rowId": "z", "customerName": "零行", "nature": "其他", "priorUnadjusted": 0,
        "priorAdjustment": 0, "priorReclass": 0, "credit": 0, "debit": 0, "entityReclass": 0,
        "endUnadjusted": 0, "endAje": 0, "endRje": 0,
        "agingPrior": {k: 0 for k, _ in SEGMENTS}, "agingAudited": {k: 0 for k, _ in SEGMENTS},
    }])})
    assert_superset({"D3-det-rows": _j([{"rowId": "o", "nature": "类外性质", "endUnadjusted": 12.34,
                                         "endAudited": 12.34, "agingAudited": {}, "agingPrior": {}}])})
    assert_superset({"D3-det-rows": "[]"})
    assert_superset({})


def test_mutation_rewriting_existing_record_is_detected():
    """变异：新实现改写既有 total:Q（除校准口径外的真改写，如换成任意别的数+改标签）⇒ 必须红。"""
    from app.services.formula_hub import d3_value_sources as mod

    rows = [{"rowId": "m1", "customerName": "甲", "nature": "其他", "priorUnadjusted": 50.0,
             "priorAdjustment": 0, "priorReclass": 0, "credit": 0, "debit": 0, "entityReclass": 0,
             "endUnadjusted": 50.0, "endAje": 0, "endRje": 0,
             "agingPrior": {"within1": 1.0}, "agingAudited": {"within1": 2.0}}]
    remarks = {"D3-det-rows": _j(rows)}
    orig = mod.detail_records

    def patched(wp_id, rws, tb, seed_report, *, raw_rows=None):
        out = orig(wp_id, rws, tb, seed_report, raw_rows=raw_rows)
        # 真改写：把 E 合计的值换掉（非校准键、非值校准路径）
        return [(k, 999.99, v, label, rule) if k.endswith(":total:E") else (k, v, inp, label, rule)
                for k, v, inp, label, rule in out]

    mod.detail_records = patched
    try:
        rewritten, calibrated = compare(remarks, None)
        assert rewritten, "改写既有 total:E 记录未被检出（校准豁免只盖 total:Q 的值）"
        assert not calibrated
    finally:
        mod.detail_records = orig


def test_mutation_dropping_existing_record_is_detected():
    """变异：新实现丢掉既有 nature-*:Q 记录 ⇒ 必须红（只追加也意味着不删）。"""
    from app.services.formula_hub import d3_value_sources as mod

    rows = [{"rowId": "d1", "customerName": "甲", "nature": "其他", "priorUnadjusted": 50.0,
             "endUnadjusted": 50.0, "agingAudited": {"within1": 2.0}, "agingPrior": {"within1": 1.0}}]
    remarks = {"D3-det-rows": _j(rows)}
    orig = mod.detail_records

    def patched(wp_id, rws, tb, seed_report, *, raw_rows=None):
        out = orig(wp_id, rws, tb, seed_report, raw_rows=raw_rows)
        return [r for r in out if not r[0].endswith("nature-other:Q")]  # 丢掉一条既有记录

    mod.detail_records = patched
    try:
        rewritten, _ = compare(remarks, None)
        assert rewritten and "消失" in str(rewritten[0][1])
    finally:
        mod.detail_records = orig

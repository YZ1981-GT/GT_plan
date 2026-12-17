"""D7 第二档聚合组守卫（spec d-cycle-formula-second-tier-closure 任务 3，2026-12-17）。

写入方 ``checklist_d7_details``（伴生）产出五类聚合键；本文件钉：有数据 / 无行（宁缺勿造）/
overOneYear 段口径（dayFrom ≥ 366）/ D7 分支接线 / 绑定形状 / REALTIME 不回流。
"""
from __future__ import annotations

import json
import uuid

from app.services.formula_hub import checklist_d7_details as d7d
from app.services.formula_hub import checklist_value_sources as cvs
from app.services.formula_hub import d7_value_bindings as vb

WP = uuid.UUID(int=11)


def _resp(**items) -> dict:
    return {k: {"remark": v if isinstance(v, str) else json.dumps(v, ensure_ascii=False), "conclusion": None}
            for k, v in items.items()}


# ── D7-4 借贷分拆行合计 ────────────────────────────────────────────────────


def test_split_row_sums_recorded():
    resp = _resp(**{"D7-4-debit-rows": [{"rowId": "d1", "amount": 120.5}, {"rowId": "d2", "amount": 79.5}],
                    "D7-4-credit-rows": [{"rowId": "c1", "amount": 300}]})
    recs = {r[0]: r[1] for r in d7d.records(WP, resp)}
    assert recs[f"wp:{WP}:D7-4-debit-rows:_aggregate:rowSum"] == 200.0
    assert recs[f"wp:{WP}:D7-4-credit-rows:_aggregate:rowSum"] == 300.0


def test_split_no_rows_not_recorded():
    """无行不记（宁缺勿造，不造 0 合计空壳）；一侧有一侧无只记有行那侧。"""
    assert d7d._split_sum_records(WP, _resp()) == []
    recs = d7d._split_sum_records(WP, _resp(**{"D7-4-debit-rows": [{"amount": 5}]}))
    assert len(recs) == 1 and "D7-4-debit-rows" in recs[0][0]


# ── D7-5 合计与超 1 年 ─────────────────────────────────────────────────────


def test_long_term_totals_recorded():
    resp = _resp(**{"D7-5-rows": [{"rowId": "l1", "endBalance": 300.25, "auditDateTransfer": 100},
                                  {"rowId": "l2", "endBalance": 99.75, "auditDateTransfer": 0}]})
    recs = {r[0]: r[1] for r in d7d._long_term_total_records(WP, resp)}
    assert recs[f"wp:{WP}:D7-5-rows:_aggregate:endBalance"] == 400.0
    assert recs[f"wp:{WP}:D7-5-rows:_aggregate:auditDateTransfer"] == 100.0


def test_long_term_no_rows_not_recorded():
    assert d7d._long_term_total_records(WP, _resp()) == []


def test_over_one_year_sums_segments_from_366():
    """超 1 年合计 = Σ 明细行 dayFrom ≥ 366 段期末审定（THREE_YEAR 默认段：y1to2/y2to3/over3；
    within1 不计）。"""
    resp = _resp(**{"D7-2-rows": [
        {"rowId": "r1", "agingAudited": {"within1": 50, "y1to2": 60, "y2to3": 30, "over3": 10}},
        {"rowId": "r2", "agingAudited": {"within1": 999}},
        {"rowId": "r3"},  # 没有账龄盒 ⇒ 不计不炸
    ]})
    recs = d7d._over_one_year_records(WP, resp)
    assert len(recs) == 1
    assert recs[0][0] == f"wp:{WP}:D7-5-rows:_aggregate:overOneYear"
    assert recs[0][1] == 100.0  # 60+30+10，within1 的 999 不计


def test_over_one_year_no_detail_not_recorded():
    """明细没有行 ⇒ 不产出（宁缺勿造，不造 0 合计空壳；与分拆合计「无行不记」同口径）。

    明细有行但一段都不超 1 年 ⇒ 合计 0 照记（页面 ``d72LongTermTotal`` 只读明细行，明细在就有确定的 0）。
    """
    assert d7d._over_one_year_records(WP, _resp()) == []
    recs = d7d._over_one_year_records(
        WP, _resp(**{"D7-2-rows": [{"rowId": "r1", "agingAudited": {"within1": 50}}]}))
    assert len(recs) == 1 and recs[0][1] == 0.0


# ── D7-5 处置结论分组计数 ─────────────────────────────────────────────────


def test_disposal_counts_recorded_per_conclusion():
    """每个非空结论各一条计数键（``disposal:<结论>``）；空结论的行不计（同前端 ``if (row.disposalConclusion)``）。"""
    resp = _resp(**{"D7-5-rows": [
        {"rowId": "l1", "endBalance": 10, "disposalConclusion": "应确认收入"},
        {"rowId": "l2", "endBalance": 20, "disposalConclusion": "应确认收入"},
        {"rowId": "l3", "endBalance": 30, "disposalConclusion": "正常挂账"},
        {"rowId": "l4", "endBalance": 40, "disposalConclusion": ""},
    ]})
    recs = {r[0]: r[1] for r in d7d.records(WP, resp)}
    assert recs[f"wp:{WP}:D7-5-rows:_aggregate:disposal:应确认收入"] == 2.0
    assert recs[f"wp:{WP}:D7-5-rows:_aggregate:disposal:正常挂账"] == 1.0
    assert not any(":disposal:" in k for k in recs if k.endswith("disposal:"))


def test_disposal_all_blank_not_recorded():
    """一行都不带结论 ⇒ 不产出（宁缺勿造）。"""
    resp = _resp(**{"D7-5-rows": [{"rowId": "l1", "endBalance": 10, "disposalConclusion": ""}]})
    assert not any(":disposal:" in r[0] for r in d7d.records(WP, resp))
    assert d7d.disposal_summary_row(resp) is None


def test_disposal_summary_row_picks_dominant_deterministically():
    """代表键 = 行数最多、并列取结论文本序首个（确定性，供将来接绑定时共用同一口径）。"""
    resp = _resp(**{"D7-5-rows": [
        {"rowId": "l1", "disposalConclusion": "正常挂账"},
        {"rowId": "l2", "disposalConclusion": "应确认收入"},
        {"rowId": "l3", "disposalConclusion": "应确认收入"},
    ]})
    assert d7d.disposal_summary_row(resp) == "应确认收入"
    # 并列 1:1 ⇒ 文本序首个（应=U+5E94 < 正=U+6B63）
    resp2 = _resp(**{"D7-5-rows": [{"rowId": "l1", "disposalConclusion": "正常挂账"},
                                   {"rowId": "l2", "disposalConclusion": "应确认收入"}]})
    assert d7d.disposal_summary_row(resp2) == "应确认收入"


def test_disposal_labels_have_no_ascii():
    """计数标签 = 元数据名「处置结论统计」+ 结论原文，不得带英文字段名（结论是中文枚举）。"""
    resp = _resp(**{"D7-5-rows": [{"rowId": "l1", "disposalConclusion": "应确认收入"}]})
    label = next(r[3] for r in d7d.records(WP, resp) if ":disposal:" in r[0])
    assert label == "处置结论统计 · 应确认收入"


# ── D7-4 前 10 名集中度（任务 3.4） ───────────────────────────────────────


def test_top10_concentration_recorded():
    """Σ 期末审定前 10 明细行 ÷ 全部明细行期末审定合计（页面 top10Concentration 同式，4 位小数）。"""
    rows = [{"rowId": f"r{i}", "endAudited": v} for i, v in enumerate([100, 200, 300] + [50] * 9)]
    resp = _resp(**{"D7-2-rows": rows})
    recs = d7d._top10_concentration_record(WP, resp)
    assert len(recs) == 1
    key, value = recs[0][0], recs[0][1]
    assert key == f"wp:{WP}:D7-4-concentration:_aggregate:value"
    # 前 10 = 300+200+100+50×7 = 950；合计 1050 ⇒ 950/1050
    assert value == round(950 / 1050, 4)


def test_top10_concentration_sorts_desc():
    """降序取前 10（不是按原序切前 10）：小额行在前、大额行在后时仍取大额。"""
    rows = [{"rowId": f"r{i}", "endAudited": 1} for i in range(8)] \
        + [{"rowId": "big1", "endAudited": 40}, {"rowId": "big2", "endAudited": 50}]
    recs = d7d._top10_concentration_record(WP, _resp(**{"D7-2-rows": rows}))
    # 合计 98；前 10（全部 10 行）= 98 ⇒ 1.0（恰好 10 行时全选）
    assert recs[0][1] == 1.0
    rows12 = rows + [{"rowId": "x1", "endAudited": 1}, {"rowId": "x2", "endAudited": 1}]
    recs12 = d7d._top10_concentration_record(WP, _resp(**{"D7-2-rows": rows12}))
    # 合计 100；前 10 = 40+50+8×1 = 98 ⇒ 0.98
    assert recs12[0][1] == 0.98


def test_top10_concentration_zero_denominator_not_recorded():
    """分母 0 / 无明细 ⇒ 不记（宁缺勿造，不造 0 空壳）。"""
    assert d7d._top10_concentration_record(WP, _resp()) == []
    assert d7d._top10_concentration_record(
        WP, _resp(**{"D7-2-rows": [{"rowId": "r1", "endAudited": 0}]})) == []


def test_concentration_binding_registered():
    conc = [b for b in vb.BINDINGS if b.meta_id == "d7-4.top10-concentration"]
    assert len(conc) == 1 and conc[0].item == "D7-4-concentration" and conc[0].row == "_aggregate" \
        and conc[0].field == "value" and conc[0].unit == "ratio" and not conc[0].labels_source


def test_prune_prefixes_cover_concentration_item():
    prefixes = cvs.prune_prefixes(WP, "D7")
    assert f"wp:{WP}:D7-4-concentration:" in prefixes


# ── D7 分支接线 ────────────────────────────────────────────────────────────


def test_d7_branch_wires_checklist_d7_details():
    """checklist_value_sources.records 的 D7 分支确实调到伴生（接线不回归）。"""
    resp = _resp(**{"D7-5-rows": [{"rowId": "l1", "endBalance": 42.0, "auditDateTransfer": 0}]})
    out = cvs.records(WP, resp, "D7")
    assert any(r[0] == f"wp:{WP}:D7-5-rows:_aggregate:endBalance" and r[1] == 42.0 for r in out)


def test_prune_prefixes_cover_new_items():
    prefixes = cvs.prune_prefixes(WP, "D7")
    for item in ("D7-4-debit-rows", "D7-4-credit-rows", "D7-5-rows", "D7-4-concentration"):
        assert f"wp:{WP}:{item}:" in prefixes, f"prune 缺 {item}"


# ── 绑定形状与 REALTIME 不回流 ─────────────────────────────────────────────


def test_bindings_registered_with_correct_shape():
    sub = [b for b in vb.BINDINGS if b.meta_id == "d7-5.subtotal"]
    over = [b for b in vb.BINDINGS if b.meta_id == "d7-5.d72-long-term-total"]
    assert len(sub) == 1 and sub[0].item == "D7-5-rows" and sub[0].row == "_aggregate" \
        and sub[0].field == "endBalance"
    assert len(over) == 1 and over[0].field == "overOneYear"
    assert all(not b.labels_source for b in (*sub, *over))


def test_promoted_ids_not_in_realtime():
    """转正各条不得回流 REALTIME；保留项理由仍在（宁缺勿造的保留项）。"""
    promoted = ("d7-5.subtotal", "d7-5.d72-long-term-total", "d7-4.top10-concentration",
                "d7-1.trial-balance-diff", "d7-1.cross-validation", "d7-2.tb-check",
                "d7-4.debit-split-diff", "d7-4.credit-split-diff")
    for meta_id in promoted:
        assert meta_id not in vb.REALTIME, f"{meta_id} 已转正不得回流 REALTIME"
    for meta_id in ("d7-5.sum-over-one-year", "d7-5.disposal-summary", "d7-4.top10",
                    "d7-4.high-concentration", "d7-6.credit-end-balance",
                    "d7-7.voucher-post-transfer-total"):
        assert meta_id in vb.REALTIME and vb.REALTIME[meta_id].strip()
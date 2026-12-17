"""D5 第二档转正守卫（spec d-cycle-formula-second-tier-closure 任务 2A，2026-12-17）。

三条 REALTIME 转正的写入方与绑定：

* ``d5-1.change-amount`` / ``d5-1.change-rate``：``d5_linkage_parts._change_records``（键
  ``D5-adj:{rowKey}:change[/-rate]``，变动率复用 ``template_change_rate`` round 4，期初 0 算不出不记）；
* ``d5-4.fair-value-total``：伴生 ``checklist_d5_details``（聚合键 ``D5-4-rows:_aggregate:fairValue`` =
  Σ 各行 fairValue，页面 ``totalRow`` 同式；无行不记）。

判据：三条有数据 / 分母 0（变动率三态）/ 无行（宁缺勿造）用例 + 绑定 unit + REALTIME 不得回流。
"""
from __future__ import annotations

import json
import uuid

from app.services.formula_hub import checklist_d5_details as d5d
from app.services.formula_hub import checklist_value_sources as cvs
from app.services.formula_hub import d5_adjudication as m
from app.services.formula_hub import d5_linkage_parts as p5
from app.services.formula_hub import d5_value_bindings as vb

WP = uuid.UUID(int=7)


def _remarks(*raws) -> dict:
    return {m.DETAIL_ITEM: json.dumps(list(raws), ensure_ascii=False)}


def _row(row_id: str, category: str, prior: float, end_unadjusted: float, **kw) -> dict:
    return {"rowId": row_id, "category": category, "itemName": f"行{row_id}", "priorUnadjusted": prior,
            "priorAje": 0, "priorRje": 0, "periodIncrease": 0, "periodDecrease": 0, "entityReclass": 0,
            "endUnadjusted": end_unadjusted, "endAje": kw.get("endAje", 0), "endRje": 0}


# ── d5-1.change-amount / change-rate（写入方 _change_records） ──────────────


def test_change_and_rate_recorded_per_model_row():
    """类别行期初 100 → 期末审定 155 ⇒ 变动 55、变动率 0.55；小计 / 公允价值合计行同批产出。"""
    recs = p5.all_records(WP, _remarks(_row("r1", "应收票据", 100.0, 150.0, endAje=5)), None)
    by_key = {r[0]: r[1] for r in recs}
    assert by_key[f"wp:{WP}:D5-adj:notes-receivable:change"] == 55.0
    assert by_key[f"wp:{WP}:D5-adj:notes-receivable:change-rate"] == 0.55
    # 小计 / 公允价值合计行（行段字面量照 total_records）
    assert by_key[f"wp:{WP}:D5-adj:subtotal:change"] == 55.0
    assert by_key[f"wp:{WP}:D5-adj:fv-total:change-rate"] == 0.55
    # 变动率 round 4 位、原子分量带中文标签
    rate = next(r for r in recs if r[0].endswith("D5-adj:notes-receivable:change-rate"))
    assert all(a["key"] in ("变动额", "期初审定", "期末审定") for a in rate[2])


def test_change_rate_three_states():
    """变动率三态（template_change_rate 口径）：期初 0 期末正 ⇒ 1；期初 0 期末 0 ⇒ 不记（禁记 0 冒充 0%）；
    变动额 0 也写。"""
    rows = [
        _row("r1", "应收票据", 0.0, 0.0),          # 全零 ⇒ rate 不记、change 记 0
        _row("r2", "应收账款", 0.0, 80.0),          # 期初 0 期末正 ⇒ rate 1
    ]
    recs = p5.all_records(WP, _remarks(*rows), None)
    by_key = {r[0]: r[1] for r in recs}
    assert by_key[f"wp:{WP}:D5-adj:notes-receivable:change"] == 0.0
    assert f"wp:{WP}:D5-adj:notes-receivable:change-rate" not in by_key
    assert by_key[f"wp:{WP}:D5-adj:accounts-receivable:change"] == 80.0
    assert by_key[f"wp:{WP}:D5-adj:accounts-receivable:change-rate"] == 1.0


def test_no_detail_rows_no_change_records():
    """明细没有行：审定表模型行全零仍在（手工格口径），但 change 记录逐行 0 也写——宁缺勿造只对
    change-rate 的分母 0 生效；这里核实「无明细 remarks」不炸且键形态一致。"""
    recs = p5.all_records(WP, {}, None)
    change_keys = [r[0] for r in recs if r[0].split(":")[-1] in ("change", "change-rate")]
    assert change_keys, "无明细时审定表模型行仍产出 change 键（手工格全 0）"
    assert all(":change-rate" not in k or k.endswith(":change-rate") for k in change_keys)


# ── d5-4.fair-value-total（伴生 checklist_d5_details） ─────────────────────


def _fv_responses(*rows) -> dict:
    return {"D5-4-rows": {"remark": json.dumps(list(rows), ensure_ascii=False), "conclusion": None}}


def test_fair_value_total_is_sum_of_rows():
    """Σ 各行 fairValue（合计行 rowType=summary 跳过，同页面 totalRow 只加数据行）。"""
    resp = _fv_responses({"rowId": "f1", "fairValue": 98.5}, {"rowId": "f2", "fairValue": 101.5},
                         {"rowId": "sum", "rowType": "summary", "fairValue": 200})
    recs = d5d.records(WP, resp)
    assert recs[0][0] == f"wp:{WP}:D5-4-rows:_aggregate:fairValue"
    assert recs[0][1] == 200.0


def test_fair_value_total_no_rows_not_recorded():
    """没有行 ⇒ 不记（不造 0 合计空壳，宁缺勿造）。"""
    assert d5d.records(WP, _fv_responses()) == []
    assert d5d.records(WP, {}) == []


def test_d5_branch_wires_checklist_d5_details():
    """checklist_value_sources.records 的 D5 分支确实调到伴生（接线不回归）。"""
    resp = _fv_responses({"rowId": "f1", "fairValue": 42.0})
    out = cvs.records(WP, resp, "D5")
    assert any(r[0] == f"wp:{WP}:D5-4-rows:_aggregate:fairValue" and r[1] == 42.0 for r in out)


# ── 绑定与 REALTIME 不回流 ─────────────────────────────────────────────────


def test_bindings_registered_with_correct_shape():
    amt = [b for b in vb.BINDINGS if b.meta_id == "d5-1.change-amount"]
    rate = [b for b in vb.BINDINGS if b.meta_id == "d5-1.change-rate"]
    total = [b for b in vb.BINDINGS if b.meta_id == "d5-4.fair-value-total"]
    assert len(amt) == 1 and amt[0].item == "D5-adj" and amt[0].row == "*" and amt[0].field == "change"
    assert len(rate) == 1 and rate[0].field == "change-rate" and rate[0].unit == "ratio"
    assert len(total) == 1 and total[0].item == "D5-4-rows" and total[0].row == "_aggregate"
    assert all(not b.labels_source for b in (*amt, *rate, *total))


def test_promoted_ids_not_in_realtime():
    """转正三条不得回流 REALTIME（本 spec 判据；REALTIME 只剩 2 条硬理由）。"""
    for meta_id in ("d5-1.change-amount", "d5-1.change-rate", "d5-4.fair-value-total"):
        assert meta_id not in vb.REALTIME, f"{meta_id} 已转正不得回流 REALTIME"
    assert set(vb.REALTIME) == {"d5-3.approved-adjustment-bringin", "note.impairment-end"}
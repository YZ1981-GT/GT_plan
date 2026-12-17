"""D4 检查表层伴生模块 :mod:`d4_row_values` 的三态守卫（spec d4-value-coverage-and-gate-closure 任务 2.7）。

每个聚合器三态：无数据不记 / 有数据全记 / 分母 0 按各自口径（记 0 或不记，逐条目与页面口径对齐）。
另有 CUSTOMER_FIELDS 前端漂移守卫（现扫前端源码数 key，防「31 vs 28」这类 docstring 过期漂移）。
"""
from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

import pytest

from app.services.formula_hub.d4_row_values import (
    CUSTOMER_FIELDS_COUNT,
    FRONTEND_FIELD_SOURCE,
    records,
)
from app.services.formula_hub.d4_value_bindings import BINDINGS

WP = uuid.UUID(int=1)
ROOT = Path(__file__).resolve().parents[3]


def _resp(**items) -> dict:
    return {k: {"remark": v if isinstance(v, str) else json.dumps(v, ensure_ascii=False), "conclusion": None}
            for k, v in items.items()}


def _keys(res: dict) -> dict[str, float]:
    """产出记录 → {「item:row:field」: value}。"""
    out: dict[str, float] = {}
    for key, value, *_rest in records(WP, res):
        parts = key.split(":")
        out[f"{parts[2]}:{parts[3]}:{parts[4]}"] = value
    return out


# ── 批 A：明细 / 审定链 ───────────────────────────────────────────────────────


def test_batch_a_no_data_no_records():
    assert records(WP, _resp()) == []
    assert [k for k in _keys(_resp(**{"D4-2-rows": []})) if k.startswith("D4-2-rows")] == []


def test_batch_a_full_case():
    res = _resp(**{
        "D4-2-rows": [{"rowId": "r1", "product": "产品甲", "months": [100, 200], "auditAdjustment": 10,
                       "priorUnadjusted": 250, "priorAdjustment": 5}],
        "D4-3-rows": [{"rowId": "r2", "itemName": "材料", "currentUnadjusted": 100, "currentAdjustment": 0,
                       "priorUnadjusted": 80, "priorAdjustment": 0},
                      {"rowId": "r3", "itemName": "劳务", "currentUnadjusted": 50, "currentAdjustment": 0,
                       "priorUnadjusted": 20, "priorAdjustment": 0}],
    })
    keys = _keys(res)
    assert keys["D4-2-rows:r1:auditedWithAdj"] == 310.0
    assert keys["D4-2-rows:r1:priorAudited"] == 255.0
    assert keys["D4-2-rows:r1:auditedChangeRate"] == pytest.approx((310 - 255) / 255, abs=1e-4)
    # D4-2 本期未审合计（_aggregate:periodUnadjusted，D4-14 覆盖率追溯目标）= 100+200
    assert keys["D4-2-rows:_aggregate:periodUnadjusted"] == 300.0
    assert keys["D4-3-rows:r2:auditedWithAdj"] == 100.0
    assert keys["D4-3-rows:r2:priorAudited"] == 80.0
    # 占比落库口径 = 小数比率（unit="ratio" 显示 ×100）
    assert keys["D4-3-rows:r3:proportion"] == pytest.approx(50 / 150, abs=1e-4)
    assert keys["D4-3-rows:r2:proportion"] == pytest.approx(100 / 150, abs=1e-4)


def test_batch_a_zero_cases():
    # 本期=上期=0 → 变动率空串口径 ⇒ 不记；上期=0 本期>0 → N/A 口径 ⇒ 不记
    res = _resp(**{"D4-2-rows": [
        {"rowId": "z1", "months": [0], "auditAdjustment": 0, "priorUnadjusted": 0, "priorAdjustment": 0},
        {"rowId": "z2", "months": [5], "auditAdjustment": 0, "priorUnadjusted": 0, "priorAdjustment": 0}]})
    keys = _keys(res)
    assert "D4-2-rows:z1:auditedChangeRate" not in keys
    assert "D4-2-rows:z2:auditedChangeRate" not in keys
    assert keys["D4-2-rows:z2:auditedWithAdj"] == 5.0
    # D4-3 合计 0 → 占比整段不记
    res3 = _resp(**{"D4-3-rows": [{"rowId": "z3", "itemName": "x", "currentUnadjusted": 0, "currentAdjustment": 0,
                                   "priorUnadjusted": 0, "priorAdjustment": 0}]})
    assert not [k for k in _keys(res3) if ":proportion" in k]


# ── 批 B：分析表 ──────────────────────────────────────────────────────────────


def test_batch_b_full_case():
    res = _resp(**{
        "D4-7-monthly": {"revenue": [100, 50], "cost": [60, 20], "priorRevenue": 100, "priorCost": 60},
        "D4-8-products": [{"rowId": "p1", "name": "产品甲", "months": [{"revAmt": 100, "costAmt": 60}],
                           "priorMonths": [{"revAmt": 80, "costAmt": 50}]}],
        "D4-9-data": {"current": {"rows": [{"customer": "甲", "amount": 80}, {"customer": "乙", "amount": 20}],
                                  "totalAmount": 100}},
        "D4-10-data": {"rows": [{"customer": "甲", "amount": 70}], "totalAmount": 100},
        "D4-33-data": {"bizTypes": [{"id": "biz1", "name": "租赁"}],
                       "months": {"biz1": [{"revenue": 100, "cost": 60}]},
                       "priorYear": {"biz1": {"revenue": 90, "cost": 55}}},
    })
    keys = _keys(res)
    assert keys["D4-7-monthly:_agg0:marginMonths"] == pytest.approx(40 / 100, abs=1e-4)
    assert keys["D4-7-monthly:_aggregate:marginTotal"] == pytest.approx(70 / 150, abs=1e-4)
    assert keys["D4-7-monthly:_aggregate:marginPrior"] == pytest.approx(40 / 100, abs=1e-4)
    assert keys["D4-8-products:p1:grossMargin"] == pytest.approx(40 / 100, abs=1e-4)
    # 占比落库口径 = 小数比率（unit="ratio" 显示 ×100）
    assert keys["D4-9-data:_agg0:customerProportion"] == pytest.approx(0.8, abs=1e-4)
    assert keys["D4-9-data:_agg1:customerProportion"] == pytest.approx(0.2, abs=1e-4)
    assert keys["D4-10-data:_agg0:customerProportion"] == pytest.approx(0.7, abs=1e-4)
    assert keys["D4-33-data:_aggregate:grossMarginRate"] == pytest.approx(40 / 100, abs=1e-4)


def test_batch_b_zero_denominator():
    # 收入 0 → 毛利率记 0（页面同式）；销售总额 0 → 占比记 0
    res = _resp(**{
        "D4-7-monthly": {"revenue": [0], "cost": [30], "priorRevenue": 0, "priorCost": 0},
        "D4-9-data": {"current": {"rows": [{"customer": "甲", "amount": 0}], "totalAmount": 0}},
    })
    keys = _keys(res)
    assert keys["D4-7-monthly:_agg0:marginMonths"] == 0.0
    assert keys["D4-7-monthly:_aggregate:marginPrior"] == 0.0
    assert keys["D4-9-data:_agg0:customerProportion"] == 0.0
    # 缺整段数据 → 不记
    assert records(WP, _resp()) == []


# ── 批 C：检查表 ──────────────────────────────────────────────────────────────


def test_batch_c_d4_12_coverage_zero_revenue_records_zero():
    # 页面口径：收入 ≤0 记 0（≠ 不记）——这是本批口径例外，钉死
    res = _resp(**{
        "D4-12-contracts-v2": [{"rowId": "c1", "contractAmount": 60}],
        "D4-2-rows": [], "D4-3-rows": [],
    })
    keys = _keys(res)
    assert keys["D4-12-contracts-v2:_aggregate:coverageRate"] == 0.0


def test_batch_c_full_case():
    res = _resp(**{
        "D4-12-contracts-v2": [{"rowId": "c1", "contractAmount": 60}],
        "D4-2-rows": [{"rowId": "r1", "months": [100], "auditAdjustment": 0}],
        "D4-3-rows": [],
        "D4-15-items": [{"rowId": "i1", "isConsistent": True}, {"rowId": "i2", "isConsistent": False},
                        {"rowId": "i3", "isConsistent": None}],
        "D4-16-rows": [{"rowId": "e1", "portsDiff": 5, "taxDiff": 3}],
        "D4-17-rows": [{"rowId": "x1", "voucherNo": "记001", "isCutoff": False},
                       {"rowId": "x2", "voucherNo": "记002", "isCutoff": True},
                       {"rowId": "x3", "voucherNo": "记003", "isCutoff": None}],
        "D4-21-rows": [{"rowId": "rl1", "customerName": "关联甲", "salesAmount": 30, "avgPrice": 110,
                        "nonrelatedAvgPrice": 100, "fairPrice": 105}],
        "D4-21-revenue-audited": "1000",
        "D4-23-rows": [{"rowId": "m1", "month": "01月", "revenueTotal": 100, "invoiceTotal": 90, "diff": 10},
                       {"rowId": "m2", "month": "02月", "revenueTotal": 50, "invoiceTotal": 50, "diff": 0}],
        "D4-29-customers": [{"id": "cu1", "name": "客户甲",
                             "fields": {"isRelated": "是", "legalRep": "张三"}},
                            {"id": "cu2", "name": "客户乙", "fields": {}}],
        "D4-30-customers": {"customers": [{"id": "iv1"}], "customDimensions": []},
        "D4-32-groups": [{"id": "g1", "rows": [{"rowId": "fw1", "hasAnomaly": "是"},
                                               {"rowId": "fw2", "hasAnomaly": "否"}]}],
        "D4-34-data": {"rentals": [{"expectedRevenue": 100, "actualRevenue": 95}],
                       "consults": [{"expectedRevenue": 40, "actualRevenue": 40}]},
        "D4-35-data": {"rows": [{"amount": 50, "isAnomalous": "是"}, {"amount": 30, "isAnomalous": "否"}],
                       "periodAmount": 200},
    })
    keys = _keys(res)
    # 覆盖率 / 一致率落库口径 = 小数比率（unit="ratio" 显示 ×100）
    assert keys["D4-12-contracts-v2:_aggregate:coverageRate"] == pytest.approx(0.6, abs=1e-4)  # 60/100 封顶 100 内
    assert keys["D4-15-items:_aggregate:consistencyRate"] == pytest.approx(1 / 3, abs=1e-4)
    assert keys["D4-16-rows:_aggregate:portsDiffTotal"] == 5.0
    assert keys["D4-16-rows:_aggregate:taxDiffTotal"] == 3.0
    assert keys["D4-17-rows:x1:isCutoff"] == 0.0
    assert keys["D4-17-rows:x2:isCutoff"] == 1.0
    assert "D4-17-rows:x3:isCutoff" not in keys  # null ⇒ 不记
    # I/K 是模板 FORMULA_MASK 派生列不落库 ⇒ 后端同式现算：(110−100)/100=0.10、(110−105)/105≈0.0476
    assert keys["D4-21-rows:rl1:priceDiffRate"] == pytest.approx(0.1, abs=1e-4)
    assert keys["D4-21-rows:rl1:fairDiffRate"] == pytest.approx(5 / 105, abs=1e-4)
    assert keys["D4-21-rows:_aggregate:relatedProportion"] == pytest.approx(0.03, abs=1e-4)
    assert keys["D4-23-rows:m1:diff"] == 10.0
    assert keys["D4-23-rows:_aggregate:diff"] == 10.0
    assert keys["D4-23-rows:_aggregate:diffCount"] == 1.0
    assert keys["D4-29-customers:_aggregate:relatedCount"] == 1.0
    assert keys["D4-29-customers:_aggregate:completionRate"] == pytest.approx(2 / (2 * 28), abs=1e-4)
    assert keys["D4-30-customers:_aggregate:interviewCount"] == 1.0
    assert keys["D4-32-groups:_aggregate:anomalyCount"] == 1.0
    assert keys["D4-34-data:_aggregate:rentalsDiff"] == -5.0
    assert keys["D4-34-data:_aggregate:consultsDiff"] == 0.0
    assert keys["D4-35-data:_aggregate:anomalyRate"] == pytest.approx(0.5, abs=1e-4)
    assert keys["D4-35-data:_aggregate:coverageRate"] == pytest.approx(0.4, abs=1e-4)  # 80/200 封顶 100 内


def test_batch_c_missing_key_cases():
    # D4-21 审定数键缺失 ⇒ 占比不记（宁缺勿造）；单价列全空 ⇒ 差异率不现算不记
    res = _resp(**{"D4-21-rows": [{"rowId": "rl1", "salesAmount": 30, "priceDiffRate": 10.0}]})
    keys = _keys(res)
    assert "D4-21-rows:_aggregate:relatedProportion" not in keys
    assert "D4-21-rows:rl1:priceDiffRate" not in keys
    # 落库的旧 priceDiffRate 值不再被直读（主路径本就不落该列，直读只造成半空转）
    # 脏字符串 → parse_num 兜 0，不抛（PBT 咬出的健壮性）
    dirty = _resp(**{"D4-21-revenue-audited": "{损坏的JSON",
                     "D4-7-monthly": {"priorCost": "  ", "revenue": [], "cost": []}})
    assert records(WP, dirty) == [] or all(isinstance(r[1], (int, float)) for r in records(WP, dirty))


def test_note_records_and_missing_parts():
    # 分项齐 → 记收入 + 成本
    full = _resp(**{"D4-disc-listed-tb-balances": {"revenue_6001": 900, "revenue_6051": 100,
                                                   "cost_6401": 700, "cost_6402": 80}})
    keys = _keys(full)
    assert keys["D4-disc-listed-tb-balances:_aggregate:revenueDisclosure"] == 1000.0
    assert keys["D4-disc-listed-tb-balances:_aggregate:costFromTb"] == 780.0
    # 只有收入分项 → 只记收入（宁缺勿造）
    partial = _resp(**{"D4-disc-soe-tb-balances": {"revenue_6001": 900, "revenue_6051": 100}})
    keys2 = _keys(partial)
    assert keys2["D4-disc-soe-tb-balances:_aggregate:revenueDisclosure"] == 1000.0
    assert "D4-disc-soe-tb-balances:_aggregate:costFromTb" not in keys2
    # 缓存缺失 → 不记
    assert records(WP, _resp()) == []


# ── 绑定与写入方键的一致性 ────────────────────────────────────────────────────


def test_bindings_shape_and_units():
    by_meta: dict[str, set[tuple[str, str]]] = {}
    for b in BINDINGS:
        by_meta.setdefault(b.meta_id, set()).add((b.item, b.field))
    # 转正 id 全部有绑定；REALTIME 退役的 id 不再出现
    for meta_id in ("d4-2.audited-with-adj", "d4-3.proportion", "d4-7.margin-months", "d4-12.coverage-rate",
                    "d4-15.consistency-rate", "d4-16.change-amount", "d4-17.is-cross-period-forward",
                    "d4-21.price-diff-rate", "d4-21.related-proportion", "d4-23.revenue-invoice-diff",
                    "d4-29.related-count", "d4-29.completion-rate", "d4-30.interview-count",
                    "d4-32.anomaly-count", "d4-33.gross-margin-rate", "d4-34.change-amount",
                    "d4-35.anomaly-rate", "d4-35.coverage-rate",
                    "note.revenue-disclosure", "note.cost-from-tb"):
        assert meta_id in by_meta, f"{meta_id} 没有绑定"
    units = {b.unit for b in BINDINGS if b.unit}
    assert units <= {"ratio", "bool", "count"}


def test_prune_items_cover_all_bound_items():
    from app.services.formula_hub.d4_row_values import prune_items

    items = set(prune_items())
    for b in BINDINGS:
        if b.item in {"D4-2-rows", "D4-3-rows", "D4-4-rows", "D4-14-transactions", "D4-17-rows", "D4-18-rows",
                      "D4-19-rows", "D4-adj"}:
            continue  # 主记录器 / 聚合器既有条目
        assert b.item in items, f"绑定条目 {b.item} 不在 prune 前缀里"


# ── CUSTOMER_FIELDS 前端漂移守卫 ──────────────────────────────────────────────


def test_customer_fields_count_matches_frontend_source():
    """现扫前端源码数 ``CUSTOMER_FIELDS`` 的 key 数，钉住后端常量不漂移（前端 docstring「31个」是过期注释，
    实际 28；前端加字段 ⇒ 本守卫打红，提示同步 :data:`CUSTOMER_FIELDS_COUNT`）。"""
    src = (ROOT / FRONTEND_FIELD_SOURCE).read_text(encoding="utf-8")
    block = src.split("export const CUSTOMER_FIELDS")[1].split("export const FIELD_GROUPS")[0]
    keys = re.findall(r"\{ key: '([a-zA-Z0-9]+)'", block)
    assert len(keys) == CUSTOMER_FIELDS_COUNT, (
        f"前端 CUSTOMER_FIELDS 现为 {len(keys)} 个字段，后端 CUSTOMER_FIELDS_COUNT={CUSTOMER_FIELDS_COUNT}"
        f" 已漂移，请同步 d4_row_values.py（D4-29 完成率分母）")

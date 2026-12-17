"""检查表值来源扩展单测 — D2 / D4 / D7（spec checklist-value-provenance 续）。

D1/D5/D6 的对拍与落库单测见 ``test_checklist_value_sources.py``；本文件覆盖 2026-12-12 扩展的
三个循环，按「组记录纯函数」+「prune 前缀」+「挂钩接线」三段：

1. D2：D2-9 ECL 单项（should−actual）/ D2-10 迁徙矩阵（>0 均值 + 后续行连乘）/ D2-12 质押合计与
   比例（分母不可得 ⇒ 比例不记）/ D2-12 保理 CAS 23 判定 / D2-7 抽凭双区统计（覆盖率分母在 TB，不记）；
2. D4：D4-19 折扣率（收入或折扣 ≤ 0 → 0）/ D4-4 借贷平衡（|差额| < 0.005，与 D7-3 的 ≤0.01 不同）/
   D4-14 穿行覆盖率（min(…,100)）+ 异常率 + 抽样进度 /
   D4-17·18 跨期天数（截止日未落库 ⇒ 不记，不按前端默认值猜）；
3. D7：D7-3 借贷平衡（|差额| ≤ 0.01）/ D7-7 双区异常率；
4. 挂钩：linkage_d2 / d4 / d7 确实调用了 ``checklist_value_sources.save_and_prune``（防「代码写了
   没接上」的假绿），D3 已经伴生模块 d3_checklist_records 接入（spec d3-value-coverage-and-crosscheck 任务 2）。

口径铁律逐函数移植自前端权威实现，改动前先看 design 与前端源码（文件内 docstring 标了权威函数名）。
"""
from __future__ import annotations

import inspect
import json
import pathlib
import uuid

import pytest

from app.services.formula_hub import checklist_value_sources as cvs  # noqa: E402
from app.services.formula_hub.value_provenance import wp_value_key  # noqa: E402

WP = uuid.UUID("00000000-0000-0000-0000-00000000c0de")
SRC_DIR = pathlib.Path(__file__).resolve().parents[2] / "app" / "services" / "formula_hub"


def _resp(**items) -> dict:
    """构造 checklist_responses 形状：``{item_id: {remark: <行JSON>, conclusion: None}}``。"""
    return {k: {"remark": v if isinstance(v, str) else json.dumps(v, ensure_ascii=False), "conclusion": None}
            for k, v in items.items()}


def _values(recs) -> dict:
    """``{键尾段: 值}``，便于按 field 断言（键格式 ``wp:{wp}:{item}:{rowId}:{field}``）。"""
    return {r[0].split(":", 3)[-1]: r[1] for r in recs}


def _one(recs) -> dict:
    return _values(recs)


# ── 1. D2 ─────────────────────────────────────────────────────────────────────


class TestD2Records:
    def test_d2_9_ecl_single(self):
        """D2-9：shouldProvision = 审定余额 × 损失率；difference = should − actual（D−E 方向）。"""
        recs = cvs.records(WP, _resp(**{"D2-ecl-single-rows": [
            {"rowId": "e1", "debtorName": "债务人甲", "auditedBalance": 500000,
             "expectedLossRate": 0.5, "actualBalance": 200000},
            {"rowId": "e2", "debtorName": "债务人乙", "auditedBalance": 200000,
             "expectedLossRate": 0.3, "actualBalance": 60000},
        ]}), "D2")
        vals = _values(recs)
        assert vals["e1:shouldProvision"] == 250000.0
        assert vals["e1:difference"] == 50000.0          # 250000 − 200000（少提，正数）
        assert vals["e2:shouldProvision"] == 60000.0
        assert vals["e2:difference"] == 0.0              # 恰好持平

    def test_d2_9_negative_balance(self):
        """余额为负 ⇒ 应计提为负（不夹到 0，与 D1-15 同口径）。"""
        recs = cvs.records(WP, _resp(**{"D2-ecl-single-rows": [
            {"rowId": "eN", "auditedBalance": -100000, "expectedLossRate": 0.2, "actualBalance": 0},
        ]}), "D2")
        assert _one(recs)["eN:shouldProvision"] == -20000.0

    def test_d2_10_migration_chain(self):
        """D2-10：avgRate = >0 三年均值；expectedLossRate = 本行 avg × 后续各行 avg 连乘。"""
        recs = cvs.records(WP, _resp(**{"D2-ecl-migration-matrix": [
            {"rowId": "m1", "agingBand": "1年以内", "year1Rate": 0.1, "year2Rate": 0.2, "year3Rate": 0.3},
            {"rowId": "m2", "agingBand": "1-2年", "year1Rate": 0.4, "year2Rate": 0.5, "year3Rate": 0.6},
        ]}), "D2")
        vals = _values(recs)
        assert vals["m1:avgRate"] == round(0.2, 4)       # (0.1+0.2+0.3)/3
        assert vals["m1:expectedLossRate"] == round(0.2 * 0.5, 4)   # 本行 0.2 × 后续 0.5
        assert vals["m2:avgRate"] == round(0.5, 4)
        assert vals["m2:expectedLossRate"] == round(0.5, 4)         # 末行无后续 ⇒ 就是自身

    def test_d2_10_zero_rates_give_zero(self):
        """三年迁徙率全 0 ⇒ avgRate 0、ELR 0（前端 rates.length===0 → 0，不造除零）。"""
        recs = cvs.records(WP, _resp(**{"D2-ecl-migration-matrix": [
            {"rowId": "m0", "agingBand": "1年以内", "year1Rate": 0, "year2Rate": 0, "year3Rate": 0},
        ]}), "D2")
        vals = _one(recs)
        assert vals["m0:avgRate"] == 0.0
        assert vals["m0:expectedLossRate"] == 0.0

    def test_d2_10_skips_nonpositive_in_average(self):
        """均值只取 >0 的年份（前端 filter(r => r > 0)）：0.3 与 0.6 平均 = 0.45，不含 0。"""
        recs = cvs.records(WP, _resp(**{"D2-ecl-migration-matrix": [
            {"rowId": "m1", "year1Rate": 0.3, "year2Rate": 0, "year3Rate": 0.6},
        ]}), "D2")
        assert _one(recs)["m1:avgRate"] == round(0.45, 4)

    def test_d2_12_pledge_totals_and_ratio(self):
        """D2-12：ΣpledgeAmount / ΣendBalance / 比例 = 质押合计 ÷ 审定总额（主键有值时）。"""
        recs = cvs.records(WP, _resp(**{
            "D2-pledge-rows": [
                {"rowId": "p1", "pledgeAmount": 1200000, "endBalance": 2000000},
                {"rowId": "p2", "pledgeAmount": 300000, "endBalance": 500000},
            ],
            "D2-adj-total-audited": "6000000",
        }), "D2")
        vals = _values(recs)
        assert vals["_aggregate:pledgeTotal"] == 1500000.0
        assert vals["_aggregate:pledgeEndBalanceTotal"] == 2500000.0
        assert vals["_aggregate:pledgeRatio"] == round(1500000 / 6000000, 4)  # 0.25

    def test_d2_12_ratio_skipped_without_denominator(self):
        """审定总额键无写入方（全仓已知）⇒ 比例不记，但两个合计照记（宁缺勿造）。"""
        recs = cvs.records(WP, _resp(**{"D2-pledge-rows": [
            {"rowId": "p1", "pledgeAmount": 1200000, "endBalance": 2000000},
        ]}), "D2")
        vals = _values(recs)
        assert vals["_aggregate:pledgeTotal"] == 1200000.0
        assert "_aggregate:pledgeRatio" not in vals

    def test_d2_12_ratio_fallback_to_pledge_denominator(self):
        """任务 5.1 第二级回退：主键无值时用传入的分母（值来源库 D2-1 原值合计期末审定），ref 指该键。"""
        recs = cvs.records(WP, _resp(**{"D2-pledge-rows": [
            {"rowId": "p1", "pledgeAmount": 1500000, "endBalance": 2000000},
        ]}), "D2", pledge_denominator=6000000.0)
        vals = _values(recs)
        assert vals["_aggregate:pledgeRatio"] == round(1500000 / 6000000, 4)  # 0.25
        ratio_rec = [r for r in recs if r[0].endswith("_aggregate:pledgeRatio")][0]
        refs = [a.get("source_ref") for a in ratio_rec[2]]
        assert f"wp:{WP}:D2-adj:total:current-aud" in refs  # 分母可下钻到 D2-1 合计键

    def test_d2_12_primary_key_wins_over_fallback(self):
        """主键有值时优先主键（回退分母不生效）。"""
        recs = cvs.records(WP, _resp(**{
            "D2-pledge-rows": [{"rowId": "p1", "pledgeAmount": 100, "endBalance": 0}],
            "D2-adj-total-audited": "1000",
        }), "D2", pledge_denominator=500.0)
        vals = _values(recs)
        assert vals["_aggregate:pledgeRatio"] == 0.1  # 100/1000，不是 100/500

    def test_d2_12_factoring_cas23(self):
        """保理 CAS 23：风险已转移 → 终止确认；未转移且未保留控制 → 终止确认；未转移且保留控制 → 不终止。"""
        recs = cvs.records(WP, _resp(**{"D2-factoring-rows": [
            {"rowId": "f1", "riskTransferred": True, "controlRetained": False},   # → 终止确认
            {"rowId": "f2", "riskTransferred": False, "controlRetained": False},  # → 终止确认
            {"rowId": "f3", "riskTransferred": False, "controlRetained": True},   # → 不终止确认
        ]}), "D2")
        vals = _values(recs)
        assert vals["f1:derecognition_str"] == 1.0
        assert vals["f2:derecognition_str"] == 1.0
        assert vals["f3:derecognition_str"] == 0.0
        assert vals["_aggregate:derecognizedCount"] == 2.0

    def test_d2_7_voucher_summary_two_zones(self):
        """D2-7：两区合并统计；行金额 = 借 + 贷；异常 = isAbnormal 非空串（空白不算）。"""
        recs = cvs.records(WP, _resp(**{
            "D2-vc-current-rows": [
                {"rowId": "v1", "debitAmount": 100, "creditAmount": 50, "isAbnormal": "金额不一致"},
                {"rowId": "v2", "debitAmount": 200, "creditAmount": 0, "isAbnormal": ""},
            ],
            "D2-vc-post-rows": [
                {"rowId": "v3", "debitAmount": 0, "creditAmount": 300, "isAbnormal": "   "},
            ],
        }), "D2")
        vals = _values(recs)
        assert vals["_aggregate:checkedAmount"] == 650.0
        assert vals["_aggregate:checkedCount"] == 3.0
        assert vals["_aggregate:abnormalCount"] == 1.0        # 只有 v1（空白串不算异常）
        assert vals["_aggregate:abnormalAmount"] == 150.0
        assert vals["_aggregate:abnormalRate"] == round(100 / 3, 4)  # 33.3333（×100 口径）

    def test_d2_7_coverage_ratio_recorded_with_denominator(self):
        """覆盖率 = 已检查金额 ÷ 分母 × 100（分母由 save_and_prune 查 TB 1122 借方传入）。"""
        recs = cvs.records(WP, _resp(**{"D2-vc-current-rows": [
            {"rowId": "v1", "debitAmount": 100, "creditAmount": 0, "isAbnormal": ""},
            {"rowId": "v2", "debitAmount": 50, "creditAmount": 50, "isAbnormal": ""},
        ]}), "D2", coverage_denominator=1000.0)
        vals = _values(recs)
        assert vals["_aggregate:checkedAmount"] == 200.0
        assert vals["_aggregate:coverageRatio"] == round(200 / 1000 * 100, 4)  # 20.0

    def test_d2_7_coverage_ratio_not_recorded_without_denominator(self):
        """分母查不到（None）或 ≤ 0 ⇒ 不记覆盖率（宁缺勿造，不造假分母）。"""
        rows = {"D2-vc-current-rows": [{"rowId": "v1", "debitAmount": 100, "creditAmount": 0, "isAbnormal": ""}]}
        assert all("coverageRatio" not in r[0] for r in cvs.records(WP, _resp(**rows), "D2"))
        assert all("coverageRatio" not in r[0]
                   for r in cvs.records(WP, _resp(**rows), "D2", coverage_denominator=0.0))
        assert all("coverageRatio" not in r[0]
                   for r in cvs.records(WP, _resp(**rows), "D2", coverage_denominator=-5.0))

    def test_d2_empty_rows_no_records(self):
        """没有任何 D2 检查表行 ⇒ []（聚合器逐个早退）。"""
        assert cvs.records(WP, _resp(**{"D2-detail-rows": [{"rowId": "x"}]}), "D2") == []


# ── 2. D4 ─────────────────────────────────────────────────────────────────────


class TestD4Records:
    def test_d4_4_balance_balanced(self):
        """D4-4：借 = 贷 ⇒ isBalanced=1、差额 0（四条恒写）。"""
        recs = cvs.records(WP, _resp(**{"D4-4-rows": [
            {"rowId": "a1", "debitAmount": 30000, "creditAmount": 20000},
            {"rowId": "a2", "debitAmount": 10000, "creditAmount": 20000},
        ]}), "D4")
        vals = _values(recs)
        assert vals["_aggregate:debitTotal"] == 40000.0
        assert vals["_aggregate:creditTotal"] == 40000.0
        assert vals["_aggregate:balanceDiff"] == 0.0
        assert vals["_aggregate:isBalanced"] == 1.0

    def test_d4_4_unbalanced_beyond_tolerance(self):
        """差额 ≥ 0.005 ⇒ isBalanced=0（前端 useD4Adjustment 的 Math.abs(diff) < 0.005；与 D7-3 的 ≤0.01 不同）。"""
        recs = cvs.records(WP, _resp(**{"D4-4-rows": [
            {"rowId": "a1", "debitAmount": 100, "creditAmount": 99.99},
        ]}), "D4")
        vals = _values(recs)
        assert vals["_aggregate:balanceDiff"] == round(100 - 99.99, 2)
        assert vals["_aggregate:isBalanced"] == 0.0

    def test_d4_4_boundary_exactly_tolerance_is_unbalanced(self):
        """🔴 边界：|差额| = 0.005 严格不小于 ⇒ 不平衡（前端同判；D7-3 同差额判平衡）。

        浮点事实：100 − 100.005 的双精度差 < 字面量 0.005，故再钉一条差值明确大于容差的（0.01）判不平衡。
        """
        recs = cvs.records(WP, _resp(**{"D4-4-rows": [
            {"rowId": "a1", "debitAmount": 100, "creditAmount": 100.01},
        ]}), "D4")
        assert _one(recs)["_aggregate:isBalanced"] == 0.0
        recs = cvs.records(WP, _resp(**{"D7-3-rows": [
            {"rowId": "a1", "debitAmount": 100, "creditAmount": 100.005},
        ]}), "D7")
        assert _one(recs)["_aggregate:isBalanced"] == 1.0

    def test_d4_4_empty_rows_no_records(self):
        """没有调整分录行 ⇒ D4-4 不记（有行才写，同其余聚合器）。"""
        assert cvs.records(WP, _resp(), "D4") == []

    def test_d4_19_discount_rate(self):
        """D4-19：折扣率 = 折扣额 ÷ 收入额；收入或折扣 ≤ 0 → 0（calcDiscountRate 同口径）。"""
        recs = cvs.records(WP, _resp(**{"D4-19-rows": [
            {"id": "d1", "customerName": "客户甲", "revenueAmount": 500000, "discountAmount": 25000},
            {"id": "d2", "customerName": "客户乙", "revenueAmount": 0, "discountAmount": 100},
            {"id": "d3", "customerName": "客户丙", "revenueAmount": 10000, "discountAmount": -50},
        ]}), "D4")
        vals = _values(recs)
        assert vals["d1:discountRate"] == round(25000 / 500000, 4)   # 0.05
        assert vals["d2:discountRate"] == 0.0                        # 收入 0
        assert vals["d3:discountRate"] == 0.0                        # 折扣为负

    def test_d4_14_walkthrough_metrics(self):
        """D4-14：检查金额 Σvoucher.amount；覆盖率 min(÷收入审定×100,100)；异常率；抽样进度。"""
        recs = cvs.records(WP, _resp(**{
            "D4-14-transactions": [
                {"id": "w1", "voucher": {"amount": 50000}, "isAnomalous": False},
                {"id": "w2", "voucher": {"amount": 25000}, "isAnomalous": True},
            ],
            "D4-2-rows": [{"months": [100000, 200000], "auditAdjustment": 5000}],
            "D4-14-sampling": {"targetSampleSize": 10},
        }), "D4")
        vals = _values(recs)
        revenue = 300000 + 5000   # Σmonths + auditAdjustment
        assert vals["_aggregate:totalVoucherAmount"] == 75000.0
        assert vals["_aggregate:coverageRate"] == round(75000 / revenue * 100, 4)
        assert vals["_aggregate:anomalyRate"] == 50.0                # 1/2 × 100
        assert vals["_aggregate:samplingProgress"] == 20.0           # 2/10 × 100

    def test_d4_14_coverage_capped_at_100(self):
        """检查金额超过收入 ⇒ 覆盖率封顶 100（前端 Math.min(…, 100)）。"""
        recs = cvs.records(WP, _resp(**{
            "D4-14-transactions": [{"id": "w1", "voucher": {"amount": 900000}, "isAnomalous": False}],
            "D4-2-rows": [{"months": [100000], "auditAdjustment": 0}],
        }), "D4")
        assert _one(recs)["_aggregate:coverageRate"] == 100.0

    def test_d4_14_denominator_zero_skips_coverage(self):
        """收入审定合计为 0 ⇒ 覆盖率不记（前端 periodRevenue <= 0 → 0，本层宁缺勿造）。"""
        recs = cvs.records(WP, _resp(**{
            "D4-14-transactions": [{"id": "w1", "voucher": {"amount": 5000}, "isAnomalous": False}],
        }), "D4")
        vals = _one(recs)
        assert vals["_aggregate:totalVoucherAmount"] == 5000.0
        assert "_aggregate:coverageRate" not in vals

    def test_d4_14_d4_3_current_audited_priority(self):
        """分母含 D4-3：currentAudited 优先，缺失才用 currentUnadjusted + currentAdjustment。"""
        recs = cvs.records(WP, _resp(**{
            "D4-14-transactions": [{"id": "w1", "voucher": {"amount": 100}, "isAnomalous": False}],
            "D4-3-rows": [
                {"currentAudited": 900, "currentUnadjusted": 1, "currentAdjustment": 1},
                {"currentUnadjusted": 50, "currentAdjustment": 5},   # 无 currentAudited ⇒ 走回退
            ],
        }), "D4")
        vals = _one(recs)
        # 分母 = 900 + (50+5) = 955
        assert vals["_aggregate:coverageRate"] == round(100 / 955 * 100, 4)

    def test_d4_17_cutoff_days_with_explicit_date(self):
        """D4-17：截止日显式落库 ⇒ 跨期天数 = |凭证日 − 发货日|（四舍五入）。"""
        recs = cvs.records(WP, _resp(**{
            "D4-17-rows": [{"id": "cf1", "voucherDate": "2025-12-28", "deliveryDate": "2026-01-05"}],
            "D4-17-cutoff-date": "2025-12-31",
        }), "D4")
        assert _one(recs)["cf1:crossPeriodDays"] == 8.0

    def test_d4_17_cutoff_days_remarks_snapshot_shape(self):
        """🔴 回归（2026-12-17 真库实测发现）：linkage 传的 remarks 快照是 ``{item: remark原文}`` 裸字符串形状，
        ``_scalar_of`` 只认 Mapping 时截止日恒取不到 ⇒ 整表跨期天数不记（假绿：单测全用 _resp Mapping 形状）。"""
        recs = cvs.records(WP, {
            "D4-17-rows": json.dumps([{"id": "cf1", "voucherDate": "2025-12-28", "deliveryDate": "2026-01-05"}],
                                     ensure_ascii=False),
            "D4-17-cutoff-date": "2025-12-31",
        }, "D4")
        assert _one(recs)["cf1:crossPeriodDays"] == 8.0

    def test_d4_17_cutoff_days_skipped_without_date(self):
        """🔴 截止日是宿主本地 ref（默认 2025-12-31）且不入库 ⇒ 未落库时整表不记，不按默认值猜。"""
        recs = cvs.records(WP, _resp(**{
            "D4-17-rows": [{"id": "cf1", "voucherDate": "2025-12-28", "deliveryDate": "2026-01-05"}],
        }), "D4")
        assert recs == []

    def test_d4_17_missing_date_skipped(self):
        """行缺任一侧日期 ⇒ 该行不记（_parse_date_ms 返 None）。"""
        recs = cvs.records(WP, _resp(**{
            "D4-18-rows": [{"id": "cb1", "voucherDate": "2026-01-08", "deliveryDate": ""}],
            "D4-18-cutoff-date": "2025-12-31",
        }), "D4")
        assert recs == []

    def test_d4_rows_without_id_skipped(self):
        """无行主键 ⇒ 不记（键不唯一）。"""
        recs = cvs.records(WP, _resp(**{"D4-19-rows": [
            {"customerName": "无主键", "revenueAmount": 100, "discountAmount": 5},
        ]}), "D4")
        assert recs == []


# ── 3. D7 ─────────────────────────────────────────────────────────────────────


class TestD7Records:
    def test_d7_3_balance_balanced(self):
        """D7-3：借 = 贷 ⇒ isBalanced=1、差额 0。"""
        recs = cvs.records(WP, _resp(**{"D7-3-rows": [
            {"rowId": "a1", "debitAmount": 50000, "creditAmount": 50000},
        ]}), "D7")
        vals = _values(recs)
        assert vals["_aggregate:debitTotal"] == 50000.0
        assert vals["_aggregate:creditTotal"] == 50000.0
        assert vals["_aggregate:balanceDiff"] == 0.0
        assert vals["_aggregate:isBalanced"] == 1.0

    def test_d7_3_unbalanced_beyond_tolerance(self):
        """差额 > 0.01 ⇒ isBalanced=0（前端 Math.abs(diff) <= 0.01 判定）。"""
        recs = cvs.records(WP, _resp(**{"D7-3-rows": [
            {"rowId": "a1", "debitAmount": 50000, "creditAmount": 0},
            {"rowId": "a2", "debitAmount": 100, "creditAmount": 100.005},
        ]}), "D7")
        vals = _values(recs)
        # balanceDiff = Σ借 − Σ贷 = 50100 − 100.005
        assert vals["_aggregate:balanceDiff"] == round(50100 - 100.005, 2)
        assert vals["_aggregate:isBalanced"] == 0.0

    def test_d7_3_within_tolerance_is_balanced(self):
        """差额严格落在容差内（|−0.005| < 0.01）⇒ 判平衡。

        🔴 边界值实测（2026-12-12）：``100 − 100.01`` 在 IEEE754 下是 ``-0.010000000000005116``，
        绝对值 **大于** 0.01 ⇒ 前端 ``useD7Adjustment``（同为双精度比较）也判不平衡。本层用同样的
        浮点比较，口径与页面一致；不改成 Decimal 比较（那会与页面显示脱节）。
        """
        recs = cvs.records(WP, _resp(**{"D7-3-rows": [
            {"rowId": "a1", "debitAmount": 100, "creditAmount": 100.005},
        ]}), "D7")
        vals = _one(recs)
        assert abs(vals["_aggregate:balanceDiff"]) < 0.01
        assert vals["_aggregate:isBalanced"] == 1.0

    def test_d7_3_float_boundary_matches_frontend(self):
        """🔴 浮点边界与前端一致：100 − 100.01 = -0.010000000000005116 ⇒ 绝对值超容差 ⇒ 不平衡。

        钉住这条是防「有人把判定改成 Decimal 或加容差放宽」时页面与来源库分叉（审计员会看到
        页面「不平衡 差额 0.01」而来源库说平衡）。
        """
        assert abs(100 - 100.01) > 0.01  # IEEE754 事实，非本模块逻辑
        recs = cvs.records(WP, _resp(**{"D7-3-rows": [
            {"rowId": "a1", "debitAmount": 100, "creditAmount": 100.01},
        ]}), "D7")
        assert _one(recs)["_aggregate:isBalanced"] == 0.0

    def test_d7_7_voucher_summary_two_blocks(self):
        """D7-7：两区行数 = 已检查；isAbnormal 布尔真计异常；异常率 ×100。"""
        recs = cvs.records(WP, _resp(**{
            "D7-7-period-rows": [
                {"rowId": "c1", "isAbnormal": True},
                {"rowId": "c2", "isAbnormal": False},
            ],
            "D7-7-post-rows": [{"rowId": "c3", "isAbnormal": True}],
        }), "D7")
        vals = _values(recs)
        assert vals["_aggregate:checkedCount"] == 3.0
        assert vals["_aggregate:abnormalCount"] == 2.0
        assert vals["_aggregate:abnormalRate"] == round(200 / 3, 4)   # 66.6667

    def test_d7_7_no_rows_no_records(self):
        """两区都没有行 ⇒ 无 D7-7 记录（不记 checkedCount=0 的空壳）。

        只断言 D7-7 前缀：D7 分支现还挂伴生 checklist_d7_details（D7-4/5-rows 聚合，
        spec d-cycle 任务 3），其 overOneYear 在明细无行时也会记 0（页面同款），
        整表 == [] 的旧断言在新分支下不再成立。
        """
        recs = cvs.records(WP, _resp(**{"D7-2-rows": [{"rowId": "x"}]}), "D7")
        assert not [r for r in recs if "D7-7" in r[0]]

    def test_d7_7_string_true_counted(self):
        """历史数据把 isAbnormal 存成 "true" 字符串也认（_as_bool 与前端 value === true || 'true' 同口径）。"""
        recs = cvs.records(WP, _resp(**{"D7-7-period-rows": [{"rowId": "c1", "isAbnormal": "true"}]}), "D7")
        assert _one(recs)["_aggregate:abnormalCount"] == 1.0


# ── 4. 分派 / 前缀 / 挂钩接线 ─────────────────────────────────────────────────


class TestDispatchAndWiring:
    def test_d3_checklist_via_companion(self):
        """D3 检查表层缺口走伴生模块 d3_checklist_records（spec d3-value-coverage-and-crosscheck 任务 2）：
        逐行 spec 为空 ⇒ 不走通用分派，records() 的 D3 分支懒加载伴生模块。"""
        assert cvs.SPECS["D3"] == []
        assert cvs.records(WP, _resp(**{"D3-det-rows": [{"id": "x", "nature": "预收货款"}]}), "D3") == []

    def test_unknown_code_empty(self):
        assert cvs.records(WP, _resp(**{"D9-rows": [{"id": "x"}]}), "D99") == []

    @pytest.mark.parametrize("wp_code,expected", [
        ("D2", ["D2-ecl-single-rows", "D2-ecl-migration-matrix", "D2-pledge-rows",
                "D2-factoring-rows", "D2-vc-current-rows", "D2-vc-post-rows"]),
        ("D4", ["D4-19-rows", "D4-4-rows", "D4-14-transactions", "D4-17-rows", "D4-18-rows"]),
        ("D7", ["D7-3-rows", "D7-7-period-rows", "D7-7-post-rows"]),
    ])
    def test_prune_prefixes_cover_all_owned_items(self, wp_code, expected):
        """prune 前缀必须覆盖本记录器写入的全部条目（漏一个 ⇒ 旧键永远清不掉）。"""
        prefixes = cvs.prune_prefixes(WP, wp_code)
        for item in expected:
            assert f"wp:{WP}:{item}:" in prefixes, f"{wp_code} 缺 prune 前缀: {item}"

    def test_prune_prefixes_unchanged_for_d1_d5_d6(self):
        """回归：既有三个循环的前缀不受本次扩展影响。"""
        assert f"wp:{WP}:D1-sampling-vouching-rows:" in cvs.prune_prefixes(WP, "D1")
        assert f"wp:{WP}:D5-4-rows:" in cvs.prune_prefixes(WP, "D5")
        assert f"wp:{WP}:D6-6-block2-rows:" in cvs.prune_prefixes(WP, "D6")

    @pytest.mark.parametrize("module,wp_code", [
        ("linkage_d2", "D2"), ("linkage_d4", "D4"), ("linkage_d7", "D7"),
    ])
    def test_linkage_actually_calls_save_and_prune(self, module, wp_code):
        """🔴 防假绿：linkage 源码必须真的调用 save_and_prune（且传对本循环代号）。

        单测 records() 通过 ≠ 运行时会被调用；这里静态核对调用点与循环代号，避免「模块写好了
        但忘了挂钩」这种只有真库刷新才暴露的缺口（同 checklist-value-provenance 任务 3.x 的意图）。
        """
        source = (SRC_DIR / f"{module}.py").read_text(encoding="utf-8")
        assert "checklist_value_sources.save_and_prune" in source, f"{module} 未挂检查表来源"
        assert f'"{wp_code}")' in source, f"{module} 未传循环代号 {wp_code}"

    def test_d1_d5_d6_still_wired(self):
        """回归：既有三个循环的挂钩不动。"""
        for module, wp_code in (("linkage_d1", "D1"), ("linkage_d5", "D5"), ("linkage_d6", "D6")):
            source = (SRC_DIR / f"{module}.py").read_text(encoding="utf-8")
            assert "checklist_value_sources.save_and_prune" in source, f"{module} 挂钩丢失"

    def test_d3_linkage_wired(self):
        """D3 linkage 已接（spec d3-value-coverage-and-crosscheck 任务 2：检查表计算过程入值来源，
        经伴生模块 d3_checklist_records 分派；挂钩方式同 D2 / D4 / D7）。"""
        source = (SRC_DIR / "linkage_d3.py").read_text(encoding="utf-8")
        assert "checklist_value_sources.save_and_prune" in source
        assert '"D3")' in source

    def test_aggregate_label_and_rule_present(self):
        """每条记录的 label / rule 非空（来源面板要显示「这张表怎么算的」）。"""
        recs = cvs.records(WP, _resp(**{
            "D7-3-rows": [{"rowId": "a1", "debitAmount": 10, "creditAmount": 10}],
            "D4-19-rows": [{"id": "d1", "revenueAmount": 100, "discountAmount": 5}],
        }), "D7")
        recs += cvs.records(WP, _resp(**{
            "D4-19-rows": [{"id": "d1", "revenueAmount": 100, "discountAmount": 5}],
        }), "D4")
        assert recs
        for key, _value, _inputs, label, rule in recs:
            assert label.strip() and rule.strip(), f"{key} 缺 label/rule"


def test_no_syntax_or_sig_mismatch_in_helpers():
    """冒烟：新增辅助函数签名与调用一致（_scalar_of 收条目 Mapping，不是 (responses, item)）。"""
    params = list(inspect.signature(cvs._scalar_of).parameters)
    assert params == ["response"]
    params2 = list(inspect.signature(cvs._scalar_mapping).parameters)
    assert params2 == ["responses", "item"]
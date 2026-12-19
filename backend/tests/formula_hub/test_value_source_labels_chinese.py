"""值来源标签全中文守卫（spec formula-center-generalization-and-coverage C10 / R10.1、R10.2；取代 D1 专用的
``test_d1_value_source_labels_chinese``，其用例并入本文件）。

来源面板「项目 / 口径 / 取数明细」面向审计员，不露英文字段名。产出覆盖：

* ``checklist_value_sources.records`` 全部科目（D1~D7、E1 逐行 spec 与聚合器、D1 合计 :mod:`checklist_d1_totals`）与
  F 循环（``checklist_f1/f2/f3_sources``，经注册表分派）；
* D1 审定表 / 明细 / 合计写入方 ``d1_value_sources.all_records``、附注写入方 ``d1_note_value_sources.records``（两版）；
* D2 审定表写入方 ``d2_value_sources.all_records``。

判据：标签、口径说明、每个输入原子的 ``key`` 用 ``[A-Za-z_][A-Za-z0-9_]{2,}`` 找 ASCII 标识符，去掉技术术语白名单
（TB、AJE、RJE、ECL、CAS、MUS、SQL、PDF、LLM、API、UUID）后不得命中；检查表记录的项目名要么取元数据 name，要么在
:mod:`value_source_field_names` 登记（完备），中文名表也没有产出之外的多余项。

标签每次关联刷新都重写（``d2_value_sources.save`` → ``build_record`` 整列覆盖 provenance），真库旧的英文标签下次刷新即更新。
"""
from __future__ import annotations

import ast
import json
import re
import sys
import uuid
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from app.services.formula_hub import checklist_value_sources as cvs  # 先主模块再伴生模块（循环导入顺序）
from app.services.formula_hub import checklist_aggregates as agg  # noqa: I001
from app.services.formula_hub import d1_note_value_sources as nvs
from app.services.formula_hub import d1_value_sources as dvs
from app.services.formula_hub import d2_value_sources as d2vs
from app.services.formula_hub import d3_value_sources as d3vs
from app.services.formula_hub import value_source_field_names as vfn
from app.services.formula_hub.formula_meta import meta_name
from app.services.formula_hub.formula_subjects import subject_for_item
from app.services.formula_hub.formula_value_bindings import label_ref
from tests.formula_hub.test_d1_value_bindings import _D1_RESPONSES, _NOTE_RESPONSES

Record = tuple[str, Any, list[dict[str, Any]], str, str]

IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]{2,}")
#: 领域术语白名单：H10 / M10 / G10 / G11 是 3 位底稿科目码（两位科目如 H1 / M1 / G1 不命中正则），
#: 与 D5/D6 标签里的科目码同类
TERMS = frozenset({"TB", "AJE", "RJE", "ECL", "CAS", "MUS", "SQL", "PDF", "LLM", "API", "UUID", "SUMIF",
                   "H10", "M10", "G10", "G11", "K10", "K11", "K12", "K13"})
MODULE_PATH = Path(vfn.__file__)


def ascii_identifiers(records: Iterable[Record]) -> list[str]:
    """记录里带 ASCII 标识符（白名单外）的标签 / 口径 / 输入原子名，返回「值键 · 位置：原文」列表（空 = 通过）。"""
    out: list[str] = []
    for key, _value, inputs, label, rule in records:
        texts = [("标签", label), ("口径", rule)]
        texts += [(f"输入[{i}]", str(atom.get("key") or "")) for i, atom in enumerate(inputs or [])]
        for where, text in texts:
            bad = [w for w in IDENT.findall(text or "") if w not in TERMS]
            if bad:
                out.append(f"{key} · {where}：{text}（{'、'.join(bad)}）")
    return out


def _resp(**items) -> dict:
    return {k: {"remark": v if isinstance(v, str) else json.dumps(v, ensure_ascii=False), "conclusion": None}
            for k, v in items.items()}


#: N3 走 conclusion 列（N3Binding storage_field，读取列与其他科不同）⇒ 不能进 _resp（那只会写 remark）
_N3_RESPONSES = {"N3-1-end-balance-total": {"remark": None, "conclusion": "261487.42"}}

#: G 循环八科审定结论键走 conclusion 列（写入方 G{c}Adjudication.notifyAdjudicated）⇒ 不能进 _resp（_resp 只会写 remark）
_G_RESPONSES = {
    "G2-1-adjudicated-amount": {"remark": None, "conclusion": "125000.50"},
    "G3-1-adjudicated-amount": {"remark": None, "conclusion": "0"},
    "G4-1-adjudicated-amount": {"remark": None, "conclusion": "310000"},
    "G5-1-adjudicated-amount": {"remark": None, "conclusion": "25800000.75"},
    "G8-1-adjudicated-amount": {"remark": None, "conclusion": "99000"},
    "G9-1-adjudicated-amount": {"remark": None, "conclusion": "1000000"},
    "G10-1-adjudicated-amount": {"remark": None, "conclusion": "480000"},
    "G11-1-adjudicated-amount": {"remark": None, "conclusion": "0"},
}


#: D2~D7、E1、F1~F3 每个检查表条目至少一行（字段取各写入方实际读的列）
_OTHER_RESPONSES = _resp(**{
    "D2-ecl-single-rows": [{"rowId": "a1", "debtorName": "甲", "auditedBalance": 100, "expectedLossRate": 0.1,
                            "actualBalance": 5}],
    "D2-ecl-migration-matrix": [{"rowId": "m1", "agingBand": "1年以内", "year1Rate": 0.1, "year2Rate": 0.2},
                                {"rowId": "m2", "agingBand": "1-2年", "year1Rate": 0.3, "year3Rate": 0.1}],
    "D2-pledge-rows": [{"rowId": "p1", "pledgeAmount": 100, "endBalance": 300}],
    "D2-adj-total-audited": "1000",
    "D2-factoring-rows": [{"rowId": "f1", "debtorName": "乙", "riskTransferred": True, "controlRetained": False}],
    "D2-vc-current-rows": [{"rowId": "v1", "debitAmount": 100, "creditAmount": 0, "isAbnormal": "是"}],
    "D2-vc-post-rows": [{"rowId": "v2", "debitAmount": 50, "creditAmount": 0}],
    "D3-aje-rows": [{"rowId": "a1", "debitAmount": 10, "creditAmount": 10}],
    "D3-ana-debit-rows": [{"rowId": "d1", "amount": 5}, {"rowId": "d2", "amount": 4}],
    "D3-ana-credit-rows": [{"rowId": "c1", "amount": 5}, {"rowId": "c2", "amount": 4}],
    "D3-ana-tb-debit-total": "9",
    "D3-ana-tb-credit-total": "9",
    "D3-rp-rows": [{"rowId": "p1", "partyName": "关联方甲", "priorBalance": 1, "credit": 1, "debit": 1}],
    "D3-vc-current-rows": [{"rowId": "v3", "debitAmount": 1, "creditAmount": 1, "isAbnormal": "跨期疑点"}],
    "D4-2-rows": [{"rowId": "r", "months": [100, 200], "auditAdjustment": 0},
                  {"rowId": "r0", "months": [1, 2], "auditAdjustment": 0, "priorUnadjusted": 1, "priorAdjustment": 0}],
    "D4-3-rows": [{"rowId": "r3", "currentUnadjusted": 100, "currentAdjustment": 0, "itemName": "材料",
                   "priorUnadjusted": 80, "priorAdjustment": 0},
                  {"rowId": "r4", "currentUnadjusted": 50, "currentAdjustment": 0, "itemName": "劳务"}],
    "D4-4-rows": [{"rowId": "a1", "debitAmount": 10, "creditAmount": 10}],
    "D4-7-monthly": {"revenue": [100, 50], "cost": [60, 20], "priorRevenue": 100, "priorCost": 60},
    "D4-8-products": [{"rowId": "p1", "name": "产品甲",
                       "months": [{"revAmt": 100, "costAmt": 60}], "priorMonths": [{"revAmt": 80, "costAmt": 50}]}],
    "D4-9-data": {"current": {"rows": [{"customer": "甲", "amount": 80}, {"customer": "乙", "amount": 20}],
                              "totalAmount": 100}},
    "D4-10-data": {"rows": [{"customer": "甲", "amount": 70}], "totalAmount": 100},
    "D4-12-contracts-v2": [{"rowId": "c1", "contractAmount": 60}],
    "D4-14-transactions": [{"rowId": "t1", "voucher": {"amount": 100}, "isAnomalous": True}],
    "D4-14-sampling": {"targetSampleSize": 5},
    "D4-15-items": [{"rowId": "i1", "isConsistent": True}, {"rowId": "i2", "isConsistent": False}],
    "D4-16-rows": [{"rowId": "e1", "portsDiff": 5, "taxDiff": 3}],
    "D4-17-rows": [{"rowId": "x1", "voucherNo": "记001", "voucherDate": "2025-12-30", "deliveryDate": "2026-01-02",
                    "isCutoff": False}],
    "D4-17-cutoff-date": "2025-12-31",
    "D4-18-rows": [{"rowId": "x2", "voucherNo": "记002", "voucherDate": "2026-01-03", "deliveryDate": "2025-12-29",
                    "isCutoff": True}],
    "D4-18-cutoff-date": "2025-12-31",
    "D4-19-rows": [{"rowId": "c1", "customerName": "丙", "revenueAmount": 100, "discountAmount": 5}],
    "D4-21-rows": [{"rowId": "rl1", "customerName": "关联甲", "salesAmount": 30, "avgPrice": 110,
                    "nonrelatedAvgPrice": 100, "fairPrice": 105, "priceDiffRate": 10.0, "fairDiffRate": 4.76}],
    "D4-21-revenue-audited": "1000",
    "D4-23-rows": [{"rowId": "m1", "month": "01月", "revenueTotal": 100, "invoiceTotal": 90, "diff": 10}],
    "D4-29-customers": [{"id": "cu1", "name": "客户甲",
                         "fields": {"isRelated": "是", "legalRep": "张三", "gm": "李四"}}],
    "D4-30-customers": {"customers": [{"id": "iv1", "name": "受访甲"}], "customDimensions": []},
    "D4-32-groups": [{"id": "g1", "name": "流水组", "rows": [{"rowId": "fw1", "hasAnomaly": "是"}]}],
    "D4-33-data": {"bizTypes": [{"id": "biz1", "name": "租赁"}],
                   "months": {"biz1": [{"revenue": 100, "cost": 60}]},
                   "priorYear": {"biz1": {"revenue": 90, "cost": 55}}},
    "D4-34-data": {"rentals": [{"rowId": "rt1", "expectedRevenue": 100, "actualRevenue": 95}],
                   "consults": [{"rowId": "cs1", "expectedRevenue": 40, "actualRevenue": 40}]},
    "D4-35-data": {"rows": [{"rowId": "k1", "amount": 50, "isAnomalous": "是"}], "periodAmount": 200},
    "D4-disc-listed-tb-balances": {"revenue_6001": 900, "revenue_6051": 100, "cost_6401": 700, "cost_6402": 80},
    "D5-4-rows": [{"rowId": "g1", "itemName": "票据", "faceValue": 100, "discountRate": 0.03,
                   "measurementDate": "2025-12-31", "maturityDate": "2026-03-01"}],
    "D6-2-rows": [{"rowId": "d", "debitAmount": 100, "creditAmount": 50, "endAudited": 80}],
    "D6-6-block1-rows": [{"rowId": "b1", "debitAmount": 60, "creditAmount": 20}],
    "D6-6-block2-rows": [{"rowId": "b2", "creditAmount": 30}],
    "D6-8-single-rows": [{"rowId": "s1", "debtorName": "甲", "auditedBalance": 100, "lossRate": 0.05,
                          "bookBalance": 3}],
    "D6-8-groups": [{"groupName": "账龄组合", "rows": [{"rowId": "g1", "agingBand": "1年以内",
                                                        "auditedBalance": 50, "lossRate": 0.1, "bookBalance": 2}]}],
    # ── H 循环（spec h-cycle-formula-second-tier-closure R1 路径 B）──
    "H2-1-rows": [{"rowId": "h2r1", "name": "办公楼", "endUnadjusted": 1000, "endAdjustment": 50}],
    "H2-1-impair-rows": [{"rowId": "h2i1", "name": "减值准备", "endUnadjusted": -100, "endAdjustment": -10}],
    "H2-1-materials": "200",
    "H3-1-cost-original-rows": [{"rowId": "h3o1", "category": "房屋", "unadjusted": 500, "aje": 10, "rje": 5}],
    "H3-1-cost-dep-rows": [{"rowId": "h3d1", "category": "累计折旧", "unadjusted": -100, "aje": -5, "rje": 0}],
    "H3-1-cost-impair-rows": [{"rowId": "h3m1", "category": "减值准备", "unadjusted": -50, "aje": -2, "rje": 0}],
    "H4-1-rows": [{"rowId": "h4r1", "name": "工程物资", "endUnadjusted": 300, "endAdjustment": 20}],
    "H4-1-adjudicated-total": "320",
    "H4-1-end-total": "320",
    "H4-1-begin-total": "300",
    "H5-1-cost-rows": [{"rowId": "h5c1", "category": "油气资产", "endUnadjusted": 800, "endAdjustment": 30}],
    "H5-1-depletion-rows": [{"rowId": "h5d1", "category": "累计折耗", "endUnadjusted": -200, "endAdjustment": -10}],
    "H5-1-impairment-rows": [{"rowId": "h5i1", "category": "减值准备", "endUnadjusted": -50, "endAdjustment": -5}],
    "H5-1-cost-total": "830",
    "H5-1-cost-debit": "50",
    "H5-1-cost-credit": "30",
    "H5-1-depletion-credit": "10",
    "H6-1-rows": [{"rowId": "h6r1", "name": "清理固定资产", "endUnadjusted": 150, "endAdjustment": 10}],
    "H6-1-end-balance-audited": "160",
    "H6-1-begin-balance-audited": "150",
    "H6-1-disposal-gain-loss": "160",
    "H6-2-subtotal-gain-loss": "160",
    "H8-1-cost-rows": [{"rowId": "h8c1", "category": "使用权资产", "endUnadjusted": 2000, "endAdjustment": 100}],
    "H8-1-dep-rows": [{"rowId": "h8d1", "category": "累计折旧", "endUnadjusted": -500, "endAdjustment": -20}],
    "H8-1-impair-rows": [{"rowId": "h8m1", "category": "减值准备", "endUnadjusted": -100, "endAdjustment": -5}],
    "H8-1-cost-audited-total": "2100",
    "H8-1-dep-audited-total": "520",
    "H8-1-impair-audited-total": "105",
    "H8-1-net-audited": "1475",
    "H8-1-cost-begin-total": "2000",
    "H8-1-dep-begin-total": "500",
    "H8-1-dep-current-provision": "20",
    "H8-1-cost-audited": "2100",
    "H8-1-accdep-audited": "520",
    "H9-1-rows": [{"rowId": "h9r1", "name": "租赁负债", "endUnadjusted": 1200, "endAdjustment": 50}],
    "H9-1-liability-audited": "1250",
    "H9-1-unearned-audited": "1300",
    "H9-1-net-audited": "-50",
    "H9-1-fs-amount": "1250",
    "H10-1-adjudicated-amount": "500",
    "D7-3-rows": [{"rowId": "j1", "debitAmount": 10, "creditAmount": 10}],
    "D7-7-period-rows": [{"rowId": "k1", "isAbnormal": True}],
    "D7-7-post-rows": [{"rowId": "k2", "isAbnormal": False}],
    "E1-cash-detail-rows": [{"rowId": "c1", "currency": "人民币", "opening": 1, "increase": 2, "decrease": 1,
                             "fxRate": 1, "adjustment": 0}],
    "E1-reconciliation-rows": [{"rowId": "r1", "accountNo": "账户1", "bookBalance": 100, "statementBalance": 90,
                                "bankReceivedCompanyUnreceivedItems": [{"amount": 10}]}],
    "F1-det-rows": [{"rowId": "f1", "customerName": "甲", "priorUnadjusted": 1, "debit": 2}],
    "F1-rp-rows": [{"rowId": "f2", "partyName": "乙", "priorBalance": 1}],
    "F1-lt-rows": [{"rowId": "f3", "customerName": "丙", "endBalance": 1}],
    "F2-47-rows": {"products": [{"rowId": "p1", "itemName": "产品", "qty": 1, "bookCost": 10, "pricePreContract": 5}]},
    "F2-48-rows": [{"rowId": "o1", "itemName": "呆滞", "qty": 1, "unitPrice": 2}],
    **{f"F2-{n}-rows": [{"rowId": f"s{n}", "itemName": "原材料", "openingAmt": 1, "openingQty": 1}] for n in range(3, 9)},
    "F3-2-rows": [{"rowId": "n1", "ticketNo": "票1", "openingBalance": 1, "issueDate": "2025-01-01",
                   "dueDate": "2025-06-01"}],
    "F3-4-rows": [{"rowId": "n2", "ticketNo": "票2", "faceValue": 100, "interestRate": 3, "issueDate": "2025-01-01",
                   "dueDate": "2025-06-01"}],
    "F3-5-rows": [{"rowId": "n3", "ticketNo": "票3", "faceValue": 100, "issueDate": "2025-01-01",
                   "dueDate": "2025-06-01"}],
    # ── F4 应付账款（spec f-cycle-formula-second-tier-closure R1，checklist_f4_sources）──
    "F4-2-rows": [{"rowId": "f4d1", "creditor": "供应商甲", "openingUnadjusted": 100, "openingAje": 2,
                   "openingRje": 1, "currentDebit": 30, "currentCredit": 80, "entityReclassification": 3,
                   "closingAje": 4, "closingRje": 2}],
    "F4-1-adj-nature-rows": [{"rowKey": "goods", "label": "货款", "openingUnadjusted": 100, "openingAje": 5,
                              "openingRje": 0}],
    "F4-1-adj-aging-rows": [{"rowKey": "within1year", "label": "1年以内", "openingUnadjusted": 90,
                             "openingAje": 3, "openingRje": 0}],
    "F4-6-rows": [{"rowId": "f4r1", "partyName": "关联方甲", "openingBalance": 10, "currentDebit": 2,
                   "currentCredit": 8}],
    "F4-9-rows": [{"rowId": "f4f1", "supplierName": "供应商乙", "financingAmount": 50, "purchaseAmount": 40}],
    # ── F5 营业成本（checklist_f5_sources）──
    "F5-2-monthly-rows": [{"id": "f5m1", "product": "产品甲", "months": [1, 2, 3], "currentAje": 1,
                           "currentRje": 1, "priorUnaudited": 10, "priorAje": 2, "priorRje": 0}],
    "F5-3-other-cost-rows": [{"id": "f5o1", "item": "材料销售", "currentUnaudited": 100, "currentAje": 5,
                              "currentRje": 0, "priorUnaudited": 80, "priorAje": 0, "priorRje": 0}],
    "F5-1-adj-main-rows": [{"rowKey": "main-cogs", "label": "主营业务成本", "currentUnadjusted": 900,
                            "currentAje": 12, "currentRje": 3, "priorUnadjusted": 850, "priorAje": 0,
                            "priorRje": 0}],
    "F5-1-adj-other-rows": [{"rowKey": "other", "label": "其他业务成本", "currentUnadjusted": 100,
                             "currentAje": 5, "currentRje": 0, "priorUnadjusted": 80, "priorAje": 0,
                             "priorRje": 0}],
    "F5-7-cost-rollforward": {"version": 2, "rows": {
        "openingMaterial": {"unadjusted": 100, "aje": 5},
        "materialPurchaseNet": {"unadjusted": 200, "aje": 0},
        "closingMaterial": {"unadjusted": 50, "aje": 0},
        "directLabor": {"unadjusted": 30, "aje": 2}}},
    # ── I 循环审定锚点标量（spec i-cycle-formula-second-tier-closure 波次 2，checklist_i_sources）──
    "I1-1-tb-cost": "4900426.62",
    "I1-1-tb-amort": "820000",
    "I1-1-tb-impair": "0",
    "I2-1-tb-amount": "0",
    "I3-1-tb-amount": "0",
    "I4-1-tb-amount": "310000",
    "I6-1-tb-amount": "0",
    "I6-adj-audited-total": "800000",
    "I6-adj-capitalized-i2": "200000",
    "I6-adj-expected-total": "1000000",
    # ── J/K 循环审定锚点标量（spec jk-cycle-formula-second-tier-closure 波次 2，checklist_jk_sources）──
    # 写入方只记可解析数值 ⇒ 夹具给全 24 键样例保 FIELD_NAMES 覆盖（stale/变异守卫不误红）
    "J1-1-tb-amount": "123456.78",
    "J2-1-tb-amount": "0",
    "K1-1-audited-net": "269885933.03",
    "K1-1-audited-baddebt": "12345.67",
    "K1-1-audited-receivable": "269898278.70",
    "K1-1-receivable-r0-unadj": "1000000",
    "K1-1-receivable-r1-unadj": "1791163.9",
    "K1-1-receivable-r2-unadj": "0",
    "K1-1-receivable-r3-unadj": "0",
    "K1-1-baddebt-r0-unadj": "100",
    "K1-1-baddebt-r1-unadj": "200",
    "K1-1-baddebt-r2-unadj": "300",
    "K1-1-baddebt-r3-unadj": "400",
    "K2-1-tb-amount": "555",
    "K2-1-hall-adj-ending": "0",
    "K2-1-audited-net": "500",
    "K2-1-audited-receivable": "555",
    "K3-1-tb-amount": "0",
    "K3-1-audited-net": "0",
    "K3-1-audited-receivable": "0",
    "K4-1-audited-net": "0",
    "K4-1-audited-receivable": "0",
    "K5-1-tb-amount": "0",
    "K5-1-audited-net": "0",
    "K5-1-audited-receivable": "0",
    "K6-1-tb-amount": "0",
    "K6-1-audited-asset": "0",
    "K6-1-audited-liab": "0",
    "K7-1-tb-amount": "0",
    "K7-1-audited-net": "0",
    "K7-1-audited-receivable": "0",
    "K8-1-tb-amount": "133145053.19",
    "K9-1-tb-amount": "28105794.13",
    "K9-1-audited-total": "0",
    "K10-1-tb-amount": "0",
    "K11-1-tb-amount": "0",
    "K12-1-tb-amount": "0",
    "K13-1-tb-amount": "0",
    # ── L 循环审定锚点标量（spec l-cycle-formula-second-tier-closure 波次 2，checklist_l_sources）──
    # L6 双前缀键 = 推送规则 L6.tb_amount 的正式 target；L7 不产（无现行推送规则）
    "L1-1-tb-amount": "0",
    "L2-1-tb-amount": "0",
    "L3-1-tb-amount": "0",
    "L4-1-tb-amount": "0",
    "L5-1-tb-amount": "0",
    "L6-L6-1-total-audited": "0",
    "L8-1-tb-amount": "1328.48",
    # ── M/N 循环审定锚点标量（spec m-n-cycle-formula-second-tier-closure 波次 2，checklist_mn_sources）──
    # 写入方 0 值不记（design §2.3）⇒ 全 0 科（M1/M3/M7/M8/M10）夹具给非 0 样例保 FIELD_NAMES 覆盖；
    # N3 走 conclusion 列（_N3_RESPONSES，_resp 只会写 remark）
    "M1-1-tb-amount": "150000",
    "M2-1-tb-amount": "150000000",
    "M3-1-tb-amount": "220000",
    "M4-1-tb-amount": "310000",
    "M5-1-tb-amount": "35936721.82",
    "M6-1-tb-amount": "210542513.14",
    "M6-1-total-audited": "210542513.14",
    "M6-1-total-endBalance": "212442513.14",
    "M6-1-m6-adj-tb-4104-audited": "212442513.14",
    "M6-1-m6-adj-tb-pl-audited": "-1900000",
    "M6-M6-2-retained-end": "209016418.38",
    "M7-1-tb-amount": "98000",
    "M8-1-tb-amount": "500000",
    "M9-1-tb-amount": "68000000",
    "M10-1-tb-amount": "3600000",
    "N1-1-tb-amount": "8048699.8",
    "N2-1-tb-amount": "-1240034.29",
    "N4-1-tb-amount": "3261580.11",
    "N5-1-tb-amount": "1084898.05",
})
CHECKLIST_CODES = ("D1", "D2", "D3", "D4", "D5", "D6", "D7", "E1", "F1", "F2", "F3", "F4", "F5",
                   "H2", "H3", "H4", "H5", "H6", "H8", "H9", "H10", "I1", "I2", "I3", "I4", "I5", "I6",
                   "J1", "J2",
                   "L1", "L2", "L3", "L4", "L5", "L6", "L7", "L8",
                   "K1", "K2", "K3", "K4", "K5", "K6", "K7", "K8", "K9", "K10", "K11", "K12", "K13",
                   "M1", "M2", "M3", "M4", "M5", "M6", "M7", "M8", "M9", "M10",
                   "N1", "N2", "N3", "N4", "N5",
                   "G2", "G3", "G4", "G5", "G8", "G9", "G10", "G11")

#: D2 审定表写入方的明细 + 坏账区（与 ``test_d2_push_note`` 同形）
_D2_REMARKS = {
    "D2-detail-rows": json.dumps([
        {"rowId": "a", "customerName": "甲", "creditRiskClassification": "单项计提", "currentUnadjusted": 300,
         "currentAje": 10, "priorAudited": 250, "currentAudited": 310},
        {"rowId": "b", "customerName": "乙", "creditRiskClassification": "账龄组合", "currentUnadjusted": 700,
         "priorAudited": 550, "currentAudited": 700}], ensure_ascii=False),
    "D2-bd-individual-rows": json.dumps([{"rowId": "fixed-individual", "isFixed": True, "priorAudited": 15,
                                          "currentAudited": 25}]),
    "D2-bd-aging-rows": json.dumps([{"rowId": "fixed-aging", "isFixed": True, "priorAudited": 25, "currentAudited": 36}]),
}
WP = uuid.UUID(int=1)


#: D3 审定表写入方的明细（四类性质各一行；B1 合计 / B2 差额一起产出）
_D3_DETAIL = [_detail for _detail in ()] or [
    {"rowId": f"r-{label}", "customerName": f"客户-{label}", "nature": label,
     "priorUnadjusted": 100.0, "priorAdjustment": 5.0, "priorReclass": 0, "priorAudited": 105.0,
     "credit": 30.0, "debit": 10.0, "entityReclass": 2.0, "endUnadjusted": 122.0, "endAje": 1.0,
     "endRje": 0, "endAudited": 123.0,
     "agingPrior": {"within1": 5.0, "y1to2": 3.0}, "agingAudited": {"within1": 8.0, "y1to2": 3.0}}
    for label in ("预收销售固定资产款", "预收销售土地使用权款", "合同不成立时已收取的对价", "其他")]
_D3_REMARKS = {"D3-det-rows": json.dumps(_D3_DETAIL, ensure_ascii=False)}


def checklist_records() -> list[Record]:
    responses = {**_D1_RESPONSES, **_OTHER_RESPONSES, **_N3_RESPONSES, **_G_RESPONSES}
    out = [r for code in CHECKLIST_CODES for r in cvs.records(WP, responses, code)]
    # D2-7 覆盖率分母只在 save_and_prune 查 TB 后传入 ⇒ 这里补传一次，让 coverageRatio
    # 也进产出（否则中文名表登记它在产出里查不到，stale/变异守卫会误红）。
    out.extend(cvs.records(WP, responses, "D2", coverage_denominator=1000.0))
    return out


def writer_records() -> list[Record]:
    """检查表之外的写入方（D1 审定表 / 明细 / 合计、D1 附注两版、D2 / D3 审定表与明细）。"""
    return (list(dvs.all_records(WP, _D1_RESPONSES, {}, []))
            + list(nvs.records(WP, _NOTE_RESPONSES, "soe")) + list(nvs.records(WP, _NOTE_RESPONSES, "listed"))
            + list(d2vs.all_records(WP, _D2_REMARKS, {"unadjusted": 1000, "opening": 800}, [("y1", "1年以内")]))
            + list(d3vs.all_records(WP, _D3_REMARKS, {"unadjusted": 1000, "opening": 800},
                                    (("within1", "1年以内"), ("y1to2", "1-2年")))))


def _item_field(key: str) -> tuple[str, str]:
    parts = key.split(":")
    return parts[2], parts[-1]


def _meta_named(item: str, field: str) -> bool:
    subject = subject_for_item(item)
    ref = label_ref(subject, item, field) if subject else None
    return ref is not None and bool(meta_name(subject, *ref))


# ── 覆盖 ──────────────────────────────────────────────────────────────────────


def test_fixture_covers_every_checklist_code_and_writer():
    items = {_item_field(r[0])[0] for r in checklist_records()}
    prefixes = {code: [i for i in items if i.startswith(f"{code}-")] for code in CHECKLIST_CODES if code not in ("D3", "I5", "L7")}
    # L7 豁免理由：无现行推送规则 L7.tb_amount，L7-1-tb-amount 是历史存量不登记（KEYS_FINAL 1.1），
    # 注册表登记 L7 但 _SCALARS 无条目（空产出合法，照 I5）
    # M/N 十五科夹具全有非 0 产出（写入方 0 值不记 ⇒ 全 0 科夹具给非 0 样例；N3 走 conclusion 列
    # ⇒ _N3_RESPONSES），不再需要豁免组
    assert [code for code, hit in prefixes.items() if not hit] == [], "有科目的检查表一条记录都没产出"
    assert set(vfn.FIELD_NAMES) <= items, f"中文名表的条目没被夹具覆盖：{sorted(set(vfn.FIELD_NAMES) - items)}"
    writers = {_item_field(r[0])[0] for r in writer_records()}
    assert {"D1-adj-rows", "D1-note-category-summary", "D2-adj", "D2-detail-rows", "D3-adj", "D3-det-rows"} <= writers


# ── 判据 ──────────────────────────────────────────────────────────────────────


def test_checklist_labels_have_no_ascii_identifiers():
    assert ascii_identifiers(checklist_records()) == []


def test_other_writer_labels_have_no_ascii_identifiers():
    assert ascii_identifiers(writer_records()) == []


def test_every_checklist_field_has_chinese_name():
    """检查表记录的项目名取元数据 name 或字段中文名表（否则 ``_field_label`` 回落英文字段名）。

    聚合行（行键 ``_aggregate``）例外：聚合标签由写入方自拼中文（如「D6-8 单项计提 · 应计提 · 合计」），
    不经 ``_field_label`` 查表 ⇒ 不要求中文名表登记（登记了反而让「删表项 ⇒ 回落英文」的变异守卫
    打不红：聚合标签根本不查表）。ASCII 标识符判据（ascii_identifiers）仍照常扫聚合标签，中文自拼
    标签照样要过那关。
    """
    missing = sorted({_item_field(r[0]) for r in checklist_records()
                      if r[0].split(":")[-2] != "_aggregate"
                      and not _meta_named(*_item_field(r[0])) and vfn.field_name(*_item_field(r[0])) is None})
    assert missing == []


def test_field_name_table_has_no_stale_entries():
    """中文名表每一项都被某个检查表记录用到（不是元数据 name 已覆盖的字段）。"""
    used = {_item_field(r[0]) for r in checklist_records()}
    stale = [(i, f) for i, fields in vfn.FIELD_NAMES.items() for f in fields
             if (i, f) not in used or _meta_named(i, f)]
    assert stale == []


def test_field_name_table_values_are_chinese():
    bad = [(i, f, n) for i, fields in vfn.FIELD_NAMES.items() for f, n in fields.items()
           if not n.strip() or [w for w in IDENT.findall(n) if w not in TERMS]]
    assert bad == []


def test_field_names_module_imports_only_stdlib():
    tree = ast.parse(MODULE_PATH.read_text(encoding="utf-8"))
    names = [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
    names += [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
    assert [m for m in names if m.split(".")[0] not in sys.stdlib_module_names] == []


def test_row_rule_is_chinese():
    assert ascii_identifiers([("wp:x:i:r:f", 0, [], "标签", agg.ROW_RULE)]) == []


# ── 变异 ──────────────────────────────────────────────────────────────────────


def test_mutation_english_text_turns_guard_red():
    """变异：原子名 / 标签 / 口径带回英文字段名（驼峰、小写词、下划线）⇒ 判据打红；白名单术语不红。"""
    key, value, inputs, label, rule = checklist_records()[0]
    atom = {"kind": "WP_ROW", "key": "年初余额 beginningBalance", "value": 0, "source_ref": None}
    assert ascii_identifiers([(key, value, [atom, *inputs], label, rule)])
    assert ascii_identifiers([(key, value, inputs, f"{label} · priorProvisionAmount", rule)])
    assert ascii_identifiers([(key, value, inputs, label, "Σ debitAmount")])
    assert ascii_identifiers([(key, value, inputs, label, "借方发生 debit")])
    assert ascii_identifiers([(key, value, inputs, label, "checklist_compute:D1-interest-rows")])
    assert ascii_identifiers([(key, value, inputs, "D2-9 ECL 单项 · TB 差额 · AJE / RJE（CAS 23）", rule)]) == []


def test_mutation_drop_field_name_turns_guard_red(monkeypatch):
    """变异：中文名表删一项 ⇒ 该字段标签回落英文字段名 ⇒ 判据与完备性都红。"""
    fields = dict(vfn.FIELD_NAMES["F3-4-rows"])
    fields.pop("payableInterest")
    monkeypatch.setitem(vfn.FIELD_NAMES, "F3-4-rows", fields)
    assert any("payableInterest" in h for h in ascii_identifiers(checklist_records()))
    missing = {_item_field(r[0]) for r in checklist_records()
               if not _meta_named(*_item_field(r[0])) and vfn.field_name(*_item_field(r[0])) is None}
    assert ("F3-4-rows", "payableInterest") in missing

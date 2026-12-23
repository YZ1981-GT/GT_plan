"""值来源字段中文名表（spec formula-center-generalization-and-coverage C10，R10.2）。

检查表值来源（:mod:`checklist_value_sources` 逐行 spec 与聚合器、:mod:`checklist_aggregates`、:mod:`checklist_d1_totals`、
``checklist_f1/f2/f3_sources``）组标签时，项目名先取元数据 ``name``（登记了值绑定的字段，见
:func:`checklist_aggregates._field_label`），没有元数据名称的字段从这里按「条目 → 字段 → 中文名」取。来源面板面向审计员，
不露英文字段名；守卫 ``tests/formula_hub/test_value_source_labels_chinese.py`` 查完备（产出字段都有名）与无多余项。

D1 这一节是没登记元数据 id 的字段（录入原值 / 元数据合写一条拆不出单列名），理由见
``test_d1_formula_text_single_source.LABEL_FIELDS_KEPT``，两边键集合相等。

本模块只依赖标准库（守卫用 ast 断言），``formula_push`` / ``checklist_*`` 都可直接 import。
"""
from __future__ import annotations

#: 条目 → 字段 → 中文名
FIELD_NAMES: dict[str, dict[str, str]] = {
    # ── D1 应收票据（不取元数据 name 的字段）──
    "D1-writeoff-reversal-rows": {"reversalAmount": "收回或转回金额", "priorProvisionAmount": "转回前累计已计提"},
    "D1-writeoff-writeoff-rows": {"writeoffAmount": "核销金额"},
    "D1-pledge-rows": {"noteAmount": "票据金额", "pledgeAmount": "质押金额"},
    "D1-entry-rows": {"debitAmount": "借方金额", "creditAmount": "贷方金额", "balanceDiff": "借贷差额"},
    "D1-memo-rows": {"currentEndorsed": "本期背书", "currentMatured": "本期到期承兑", "currentDiscounted": "本期贴现"},
    # D1-9 / D1-15 合计：元数据 name（「合计与差异统计」「合计」）不按「 / 」分段，拼不出单值名；与值绑定的段名 label 同字
    "D1-interest-rows": {
        "noteAmountTotal": "票面金额合计", "interestTotal": "应计利息合计", "bookInterestTotal": "账面利息合计",
        "differenceTotal": "差异合计", "diffCount": "有差异笔数", "maxAbsDiff": "最大单笔差异（绝对值）",
    },
    "D1-ecl-total": {"shouldProvision": "应计提合计", "actualProvision": "期末坏账准备账面余额合计", "difference": "差异合计"},
    # D1-11 合计行（期末余额 / 账面价值取元数据 name）与 D1-13 检查比例：元数据 name「合计」「检查比例」不分段
    "D1-rp-rows": {"openingBalance": "期初余额", "debitOccurrence": "借方发生额", "creditOccurrence": "贷方发生额",
                   "badDebtProvision": "坏账准备", "postHonored": "期后已兑现"},
    "D1-sampling-vouching-rows": {"debitInspectionRatio": "本期借方检查比例", "creditInspectionRatio": "本期贷方检查比例",
                                  "endingInspectionRatio": "期末余额检查比例"},
    # ── D2 应收账款 ──
    "D2-ecl-single-rows": {"shouldProvision": "应计提", "difference": "差异"},
    "D2-ecl-migration-matrix": {"avgRate": "平均迁徙率", "expectedLossRate": "预期损失率"},
    "D2-pledge-rows": {"pledgeTotal": "质押金额合计", "pledgeEndBalanceTotal": "质押客户期末余额合计",
                       "pledgeRatio": "质押比例"},
    "D2-factoring-rows": {"derecognition_str": "终止确认判定", "derecognizedCount": "终止确认笔数"},
    "D2-vc-current-rows": {"checkedAmount": "已检查金额合计", "checkedCount": "已检查笔数", "abnormalCount": "异常笔数",
                           "abnormalAmount": "异常金额合计", "abnormalRate": "异常率(%)", "coverageRatio": "覆盖率(%)"},
    # ── D3 预收账款 ──
    # D3-3 / D3-4 / D3-7 的聚合字段：元数据 name 是合写条目（借贷平衡校验 / 借贷差异 / 异常汇总计数 /
    # 检查覆盖率反馈），单字段标签取中文名表（同 D4-4 / D7-7 先例）
    "D3-aje-rows": {"debitTotal": "借方合计", "creditTotal": "贷方合计", "balanceDiff": "借贷差额",
                    "isBalanced": "借贷是否平衡"},
    "D3-ana-debit-rows": {"splitTotal": "借方分拆合计", "splitDiff": "借贷差异"},
    "D3-ana-credit-rows": {"splitTotal": "贷方分拆合计", "splitDiff": "借贷差异"},
    "D3-vc-current-rows": {"anomalyRate": "异常率", "anomalyTotal": "异常总笔数", "crossPeriodCount": "跨期疑点笔数",
                           "checkedCount": "已检查笔数", "completedCount": "已完成核对笔数",
                           "completionRate": "核对完成率", "countCoverageRate": "笔数覆盖率",
                           "checkedAmount": "已检查金额合计"},
    "D3-rp-rows": {"endBalance": "期末余额"},
    # ── D4 营业收入 ──
    "D4-4-rows": {"debitTotal": "借方合计", "creditTotal": "贷方合计", "balanceDiff": "借贷差额",
                  "isBalanced": "借贷是否平衡"},
    "D4-14-transactions": {"totalVoucherAmount": "检查凭证金额合计", "coverageRate": "覆盖率(%)",
                           "anomalyRate": "异常率(%)", "samplingProgress": "抽样进度(%)"},
    "D4-17-rows": {"crossPeriodDays": "跨期天数", "isCutoff": "跨期判定"},
    "D4-18-rows": {"crossPeriodDays": "跨期天数", "isCutoff": "跨期判定"},
    "D4-19-rows": {"discountRate": "折扣率"},
    # 任务 2 批 A~C（spec d4-value-coverage-and-gate-closure）：d4_row_values 的字段中文名
    "D4-2-rows": {"auditedWithAdj": "本期审定", "priorAudited": "上期审定", "auditedChangeRate": "审定变动率",
                  # periodUnadjusted：D4-2 本期未审合计（D4-14 覆盖率 CROSS_SHEET 追溯目标，d4_row_values._batch_a）
                  "periodUnadjusted": "本期未审合计"},
    "D4-3-rows": {"auditedWithAdj": "本期审定", "priorAudited": "上期审定", "auditedChangeRate": "审定变动率",
                  "proportion": "占比(%)"},
    "D4-7-monthly": {"marginMonths": "月度毛利率", "marginTotal": "全年毛利率", "marginPrior": "上期毛利率"},
    "D4-8-products": {"grossMargin": "毛利率", "priorGrossMargin": "上期毛利率"},
    "D4-9-data": {"customerProportion": "客户销售占比"},
    "D4-10-data": {"customerProportion": "金额占比"},
    "D4-12-contracts-v2": {"coverageRate": "覆盖率(%)"},
    "D4-15-items": {"consistencyRate": "一致率(%)"},
    "D4-16-rows": {"portsDiffTotal": "口岸差异合计", "taxDiffTotal": "免抵退税差异合计"},
    "D4-21-rows": {"priceDiffRate": "价格差异率(%)", "fairDiffRate": "公允差异率(%)",
                   "relatedProportion": "关联销售占比(%)"},
    "D4-23-rows": {"diff": "差异", "revenueTotal": "营业收入合计", "invoiceTotal": "开票金额合计",
                   "diffCount": "差异月份数"},
    "D4-29-customers": {"relatedCount": "关联方客户数", "completionRate": "信息完整度(%)"},
    "D4-30-customers": {"interviewCount": "访谈记录张数"},
    "D4-32-groups": {"anomalyCount": "异常交易行数"},
    "D4-33-data": {"grossMarginRate": "毛利率", "priorGrossMarginRate": "上期毛利率"},
    "D4-34-data": {"rentalsExpected": "租赁应计收入合计", "rentalsActual": "租赁实计收入合计",
                   "rentalsDiff": "租赁差异", "consultsExpected": "咨询应计收入合计",
                   "consultsActual": "咨询实计收入合计", "consultsDiff": "咨询差异"},
    "D4-35-data": {"anomalyRate": "异常率(%)", "coverageRate": "覆盖率(%)"},
    "D4-disc-listed-tb-balances": {"revenueDisclosure": "附注披露收入合计", "costFromTb": "附注披露成本合计"},
    # ── D5 应收款项融资 ──
    "D5-4-rows": {"remainingDays": "剩余天数", "discountInterest": "贴现利息", "fairValue": "公允价值",
                  "faceValue": "票面金额", "discountRate": "贴现利率"},
    # ── D6 合同资产（检查比例三方向，字段名里的方向已是中文）──
    "D6-6-block1-rows": {"ratio_本期借方": "本期借方", "ratio_本期贷方": "本期贷方"},
    "D6-6-block2-rows": {"ratio_期后结转": "期后结转"},
    # D6-8 ECL 行级两值（spec d6-value-coverage-and-crosscheck R2）。
    # 🔴 聚合键 expected-provision-total **不登记**：伴生模块的聚合记录标签已自拼中文
    # （「D6-8 单项计提 · <字段中文名> · 合计」，经 _field_label 取行级中文名），登记聚合键会让
    # 「删中文名表项 ⇒ 标签回落英文」的变异守卫打不红（聚合标签不查表、回落不到英文）
    "D6-8-single-rows": {"expectedProvision": "应计提", "difference": "差异"},
    "D6-8-groups": {"expectedProvision": "应计提", "difference": "差异"},
    # ── D7 合同负债 ──
    "D7-3-rows": {"debitTotal": "借方合计", "creditTotal": "贷方合计", "balanceDiff": "借贷差额",
                  "isBalanced": "借贷是否平衡"},
    "D7-7-period-rows": {"checkedCount": "已检查笔数", "abnormalCount": "异常笔数", "abnormalRate": "异常率(%)"},
    # ── E1 货币资金 ──
    "E1-cash-detail-rows": {"endingFc": "期末余额（原币）", "endingRmb": "折算人民币", "auditedRmb": "审定人民币"},
    "E1-reconciliation-rows": {"reconciledBook": "调节后企业余额", "reconciledStatement": "调节后银行余额",
                               "diff": "调节差额"},
    # ── F1 预付账款 ──
    "F1-det-rows": {"priorAudited": "期初审定数", "endBalance": "期末余额", "endUnadjusted": "期末未审数",
                    "endAudited": "期末审定数"},
    "F1-rp-rows": {"endBalance": "期末余额", "bookValue": "账面价值"},
    "F1-lt-rows": {"auditedBalance": "审定余额"},
    # ── F2 存货 ──
    "F2-47-rows": {"effectiveUnitPrice": "有效售价", "nrv": "可变现净值", "requiredProvision": "应计提跌价",
                   "auditedAmount": "审定金额", "additionalProvision": "应补提跌价", "reversal": "应转回跌价"},
    "F2-48-rows": {"endingAmount": "结存金额"},
    **{f"F2-{n}-rows": {"closingAmt": "期末金额", "closingQty": "期末数量", "unitPrice": "期末单价"}
       for n in range(3, 9)},
    # ── F3 应付票据 ──
    "F3-2-rows": {"closingUnadjusted": "期末未审数", "closingAdjusted": "期末审定数", "termDays": "期限天数"},
    "F3-4-rows": {"termDays": "期限天数", "payableInterest": "应计利息", "variance": "差异"},
    "F3-5-rows": {"unpaidAmount": "未支付金额", "termDays": "期限天数"},
    # ── F4 应付账款（spec f-cycle-formula-second-tier-closure R1，checklist_f4_sources）──
    "F4-2-rows": {"openingAudited": "期初审定余额", "closingBalance": "期末余额",
                  "closingUnadjusted": "期末未审余额", "closingAudited": "期末审定数"},
    "F4-1-adj-nature-rows": {"openingAdjusted": "期初审定数"},
    "F4-1-adj-aging-rows": {"openingAdjusted": "期初审定数"},
    "F4-6-rows": {"closingBalance": "期末余额"},
    "F4-9-rows": {"difference": "融资与采购差异"},
    # ── F5 营业成本（checklist_f5_sources）──
    "F5-2-monthly-rows": {"currentUnaudited": "本期未审数", "currentAudited": "本期审定数",
                          "priorAudited": "上期审定数"},
    "F5-3-other-cost-rows": {"currentAudited": "本期审定数", "priorAudited": "上期审定数"},
    "F5-1-adj-main-rows": {"currentAdjusted": "本期审定数", "priorAdjusted": "上期审定数"},
    "F5-1-adj-other-rows": {"currentAdjusted": "本期审定数", "priorAdjusted": "上期审定数"},
    "F5-7-cost-rollforward": {
        "openingMaterial.audited": "期初原材料余额 审定", "materialPurchaseNet.audited": "本期购入材料净额 审定",
        "materialOtherIncrease.audited": "其他增加额 审定", "closingMaterial.audited": "期末原材料余额 审定",
        "materialOtherIssue.audited": "其他原材料发出额 审定", "directLabor.audited": "直接人工成本 审定",
        "manufacturingOverhead.audited": "制造费用 审定", "overheadMaterialTransfer.audited": "材料费用 审定",
        "specialTooling.audited": "专用工模具 审定", "openingWIP.audited": "在产品期初余额 审定",
        "closingWIP.audited": "在产品期末余额 审定", "openingFG.audited": "产成品期初余额 审定",
        "fgOtherIncrease.audited": "产成品其他增加额 审定", "closingFG.audited": "产成品期末余额 审定",
        "selfUseProductCost.audited": "自制自用产品成本 审定", "internalUseProductCost.audited": "内部领用产品成本 审定",
        "fgOtherIssue.audited": "其他产成品发出额 审定",
        "directMaterialCost.audited": "直接材料成本", "productProductionCost.audited": "产品生产成本",
        "finishedGoodsCost.audited": "产成品成本", "mainBusinessCOGS.audited": "主营业务成本"},
    # ── H 循环审定表（spec h-cycle-formula-second-tier-closure 波次 2，checklist_h_sources）──
    # 行审定字段：H2/H4/H5/H6/H8/H9 行计算产 endAudited（未审 + 账项调整），H3 三区块产 audited
    "H2-1-rows": {"endAudited": "期末审定数"},
    "H2-1-impair-rows": {"endAudited": "期末审定数"},
    "H2-1-materials": {"audited": "工程物资审定数"},
    "H3-1-cost-original-rows": {"audited": "期末审定数"},
    "H3-1-cost-dep-rows": {"audited": "期末审定数"},
    "H3-1-cost-impair-rows": {"audited": "期末审定数"},
    "H4-1-rows": {"endAudited": "期末审定数"},
    "H4-1-adjudicated-total": {"value": "净值审定合计"},
    "H4-1-end-total": {"value": "净值期末审定"},
    "H4-1-begin-total": {"value": "净值期初审定"},
    "H5-1-cost-rows": {"endAudited": "期末审定数"},
    "H5-1-depletion-rows": {"endAudited": "期末审定数"},
    "H5-1-impairment-rows": {"endAudited": "期末审定数"},
    "H5-1-cost-total": {"value": "原值审定合计"},
    "H5-1-cost-debit": {"value": "原值本期借方"},
    "H5-1-cost-credit": {"value": "原值本期贷方"},
    "H5-1-depletion-credit": {"value": "累计折耗本期贷方"},
    "H6-1-rows": {"endAudited": "期末审定数"},
    "H6-1-end-balance-audited": {"value": "期末审定合计"},
    "H6-1-begin-balance-audited": {"value": "期初审定合计"},
    "H6-1-disposal-gain-loss": {"value": "清理净损益"},
    "H6-2-subtotal-gain-loss": {"value": "清理净损益合计"},
    "H8-1-cost-rows": {"endAudited": "期末审定数"},
    "H8-1-dep-rows": {"endAudited": "期末审定数"},
    "H8-1-impair-rows": {"endAudited": "期末审定数"},
    "H8-1-cost-audited-total": {"value": "原值审定合计"},
    "H8-1-dep-audited-total": {"value": "累计折旧审定合计"},
    "H8-1-impair-audited-total": {"value": "减值准备审定合计"},
    "H8-1-net-audited": {"value": "净额审定"},
    "H8-1-cost-begin-total": {"value": "原值期初审定合计"},
    "H8-1-dep-begin-total": {"value": "累计折旧期初审定合计"},
    "H8-1-dep-current-provision": {"value": "折旧本期计提"},
    "H8-1-cost-audited": {"value": "原值审定数"},
    "H8-1-accdep-audited": {"value": "累计折旧审定数"},
    # ── I / L 循环审定表锚点标量（spec i/l-cycle-formula-second-tier-closure 波次 2，checklist_i_sources / checklist_l_sources）──
    # 键名即中文语义的锚点值（前端 onSave / 公式推送落库的 remark 原文），字段固定 value
    "I1-1-tb-cost": {"value": "原值期末审定数"},
    "I1-1-tb-amort": {"value": "摊销期末审定数"},
    "I1-1-tb-impair": {"value": "减值期末审定数"},
    "I2-1-tb-amount": {"value": "期末余额审定数"},
    "I3-1-tb-amount": {"value": "期末余额审定数"},
    "I4-1-tb-amount": {"value": "期末余额审定数"},
    "I6-1-tb-amount": {"value": "本期发生额审定数"},
    "I6-adj-audited-total": {"value": "审定合计"},
    "I6-adj-capitalized-i2": {"value": "资本化金额"},
    "I6-adj-expected-total": {"value": "预期总额"},
    "L1-1-tb-amount": {"value": "期末余额审定数"},
    "L2-1-tb-amount": {"value": "期末余额审定数"},
    "L3-1-tb-amount": {"value": "期末余额审定数"},
    "L4-1-tb-amount": {"value": "期末余额审定数"},
    "L5-1-tb-amount": {"value": "期末余额审定数"},
    "L6-L6-1-total-audited": {"value": "期末余额审定数"},
    "L8-1-tb-amount": {"value": "本期发生额审定数"},
    "H9-1-rows": {"endAudited": "期末审定数"},
    "H9-1-liability-audited": {"value": "租赁负债审定合计"},
    "H9-1-unearned-audited": {"value": "未确认融资费用审定合计"},
    "H9-1-net-audited": {"value": "租赁负债净额审定"},
    "H9-1-fs-amount": {"value": "租赁负债报表数"},
    # H10 审定合计标签由记录器硬编码（「H10-1 审定合计 · 审定数」，不走查表）⇒ 不登记 FIELD_NAMES
    # （登记了反而让「删表项 ⇒ 回落英文」的变异守卫打不红：H10 标签根本不查表）。
    # ── G 循环审定结论键（spec g-cycle-formula-second-tier-closure 波次 3，checklist_g_details）──
    # G1/G6 不登记（AUDITED_SOURCES 裁决 Unavailable，键从未写入）；G{c}-1-tb-amount 推送快照不做
    "G2-1-adjudicated-amount": {"value": "应收利息审定合计"},
    "G3-1-adjudicated-amount": {"value": "应收股利审定合计"},
    "G4-1-adjudicated-amount": {"value": "债权投资审定合计"},
    "G5-1-adjudicated-amount": {"value": "长期应收款审定合计"},
    "G8-1-adjudicated-amount": {"value": "其他权益工具投资审定合计"},
    "G9-1-adjudicated-amount": {"value": "其他非流动金融资产审定合计"},
    "G10-1-adjudicated-amount": {"value": "交易性金融负债审定合计"},
    "G11-1-adjudicated-amount": {"value": "投资收益审定合计"},
    # ── M/N 循环审定锚点标量（spec m-n-cycle-formula-second-tier-closure 波次 2，checklist_mn_sources）──
    # 写入方 0 值不记（design §2.3）；M8 无标准科目推送规则不存在，登记仅为 prune 覆盖历史存量
    "M1-1-tb-amount": {"value": "M1-1 试算表2232期末余额"},
    "M2-1-tb-amount": {"value": "M2-1 试算表4001期末余额"},
    "M3-1-tb-amount": {"value": "M3-1 试算表4201期末余额"},
    "M4-1-tb-amount": {"value": "M4-1 试算表4002期末余额"},
    "M5-1-tb-amount": {"value": "M5-1 试算表4101期末余额"},
    "M6-1-tb-amount": {"value": "M6-1 试算表4104期末余额"},
    "M6-1-total-audited": {"value": "M6-1 审定合计"},
    "M6-1-total-endBalance": {"value": "M6-1 期末余额合计（期初+贷方−借方）"},
    "M6-1-m6-adj-tb-4104-audited": {"value": "M6-1 试算表4104取数行审定"},
    "M6-1-m6-adj-tb-pl-audited": {"value": "M6-1 损益调整取数行审定"},
    "M6-M6-2-retained-end": {"value": "M6-2 结转后期末"},
    "M7-1-tb-amount": {"value": "M7-1 试算表4301期末余额"},
    "M8-1-tb-amount": {"value": "M8-1 试算表期末余额"},
    "M9-1-tb-amount": {"value": "M9-1 试算表4003期末余额"},
    "M10-1-tb-amount": {"value": "M10-1 试算表4401期末余额"},
    "N1-1-tb-amount": {"value": "N1-1 试算表1811期末余额"},
    "N2-1-tb-amount": {"value": "N2-1 试算表2221期末余额"},
    "N3-1-end-balance-total": {"value": "N3-1 递延所得税负债期末审定合计"},
    "N4-1-tb-amount": {"value": "N4-1 试算表6403本期发生额"},
    "N5-1-tb-amount": {"value": "N5-1 试算表6801本期发生额"},
    # ── J/K 循环审定锚点标量（spec jk-cycle-formula-second-tier-closure 波次 2，checklist_jk_sources）──
    "J1-1-tb-amount": {"value": "J1-1 试算表2211期末"},
    "J2-1-tb-amount": {"value": "J2-1 试算表2705期末"},
    "K1-1-audited-net": {"value": "K1-1 其他应收款净值审定合计"},
    "K1-1-audited-baddebt": {"value": "K1-1 坏账准备审定合计"},
    "K1-1-audited-receivable": {"value": "K1-1 其他应收款原值审定合计"},
    "K1-1-receivable-r0-unadj": {"value": "K1-1 单项计提原值未审数"},
    "K1-1-receivable-r1-unadj": {"value": "K1-1 账龄组合原值未审数"},
    "K1-1-receivable-r2-unadj": {"value": "K1-1 客户类型组合原值未审数"},
    "K1-1-receivable-r3-unadj": {"value": "K1-1 其他组合原值未审数"},
    "K1-1-baddebt-r0-unadj": {"value": "K1-1 单项计提准备未审数"},
    "K1-1-baddebt-r1-unadj": {"value": "K1-1 账龄组合准备未审数"},
    "K1-1-baddebt-r2-unadj": {"value": "K1-1 客户类型组合准备未审数"},
    "K1-1-baddebt-r3-unadj": {"value": "K1-1 其他组合准备未审数"},
    "K2-1-tb-amount": {"value": "K2-1 试算表1901期末"},
    "K2-1-hall-adj-ending": {"value": "K2-1 1901 账项调整净额"},
    "K2-1-audited-net": {"value": "K2-1 审定净值合计"},
    "K2-1-audited-receivable": {"value": "K2-1 审定原值合计"},
    "K3-1-tb-amount": {"value": "K3-1 试算表2241期末"},
    "K3-1-audited-net": {"value": "K3-1 审定净值合计"},
    "K3-1-audited-receivable": {"value": "K3-1 审定原值合计"},
    "K4-1-audited-net": {"value": "K4-1 审定净值合计"},
    "K4-1-audited-receivable": {"value": "K4-1 审定原值合计"},
    "K5-1-tb-amount": {"value": "K5-1 试算表2801期末"},
    "K5-1-audited-net": {"value": "K5-1 审定净值合计"},
    "K5-1-audited-receivable": {"value": "K5-1 审定原值合计"},
    "K6-1-tb-amount": {"value": "K6-1 试算表1481期末"},
    "K6-1-audited-asset": {"value": "K6-1 资产审定合计"},
    "K6-1-audited-liab": {"value": "K6-1 负债审定合计"},
    "K7-1-tb-amount": {"value": "K7-1 试算表2401期末"},
    "K7-1-audited-net": {"value": "K7-1 审定净值合计"},
    "K7-1-audited-receivable": {"value": "K7-1 审定原值合计"},
    "K8-1-tb-amount": {"value": "K8-1 试算表6601本期发生"},
    "K9-1-tb-amount": {"value": "K9-1 试算表6602本期发生"},
    "K9-1-audited-total": {"value": "K9-1 审定合计"},
    "K10-1-tb-amount": {"value": "K10-1 试算表6117本期发生"},
    "K11-1-tb-amount": {"value": "K11-1 试算表6701本期发生"},
    "K12-1-tb-amount": {"value": "K12-1 试算表6301本期发生"},
    "K13-1-tb-amount": {"value": "K13-1 试算表6711本期发生"},
}


def field_name(item: str, field: str) -> str | None:
    """``(条目, 字段)`` 的中文名；没登记返回 None（调用方回落字段名，守卫负责打红）。"""
    return FIELD_NAMES.get(item, {}).get(field)

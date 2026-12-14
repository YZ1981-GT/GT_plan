"""D 循环公式目录 D4 段 —— wp_surfaced_d 的伴生模块（行数门禁拆分，2026-12-12）。

CATALOG 的 D4 段原样搬出（主模块 CATALOG.update 并入，条目逐字不变）。D2 段已退役（spec
formula-center-generalization-and-coverage 任务 15.1：D2 公式中心读元数据生成物 formula_meta/d2.json）。
"""
from __future__ import annotations

SheetFormula = tuple[str, str, str, str, str]  # (项目名, 公式, 分类, 说明, 来源)


    # ═══════════════════════════════════════════════════════════════════════
    # D4 营业收入（损益类取发生额 6001 主营 + 6051 其他；无余额概念）
    # ═══════════════════════════════════════════════════════════════════════
D4_SECTION: dict[str, list[SheetFormula]] = {
    # D4-1 审定表（主营 + 其他 双区块）
    "D4-1": [
        ("审定数", "未审 + 账项调整(AJE) + 重分类调整(RJE)", "计算",
         "损益类各行审定金额（calcAuditedAmount）", "useD4FormulaEngine"),
        ("营业收入合计", "主营业务收入小计 + 其他业务收入小计", "计算",
         "grandTotalRow（calcSubtotal）", "useD4Adjudication"),
        ("主营按产品从 D4-2 聚合", "按产品 SUM(月度合计 + 审计调整)", "取数",
         "主营区块取数（mainRevenueByProduct）", "useD4Adjudication / useD4CrossSheet"),
        ("其他按项目从 D4-3 聚合", "按项目 SUM(未审 + 审计调整)", "取数",
         "其他区块取数（otherRevenueByItem）", "useD4Adjudication / useD4CrossSheet"),
        ("试算平衡表数核对", "营业收入审定合计 − 试算平衡表数(6001 + 6051)", "logic_check",
         "审定合计与 TB 核对（differenceRow）", "useD4Adjudication"),
        ("主营小计 ↔ D4-2 合计", "D4-1 主营小计 − D4-2 明细合计", "logic_check",
         "审定表↔明细表勾稽（mainCrossValidation，容差 0.005）", "useD4Adjudication"),
        ("其他小计 ↔ D4-3 合计", "D4-1 其他小计 − D4-3 合计", "logic_check",
         "审定表↔明细表勾稽（otherCrossValidation）", "useD4Adjudication"),
    ],
    # D4-2 主营明细（22 列宽表，1-12 月）
    "D4-2": [
        ("本期未审合计", "Σ(1月 ~ 12月)", "计算",
         "月度合计（calcMonthlyTotal）", "useD4FormulaEngine"),
        ("本期审定", "本期未审合计 + 本期审计调整", "计算",
         "含调整审定（calcAuditedWithAdj）", "useD4FormulaEngine"),
        ("变动率", "(本期 − 上期) ÷ 上期", "计算",
         "本期=0∧上期=0→空；上期=0→N/A（calcChangeRate）", "useD4FormulaEngine"),
        ("从序时账取数", "按产品(account_name)×月聚合 6001 贷方净额(贷−借)", "取数",
         "序时账月度取数（d4_ledger_monthly_by_product）", "useD4CrossSheet"),
    ],
    # D4-3 其他业务收入
    "D4-3": [
        ("本期审定", "本期未审 + 本期审计调整", "计算",
         "其他收入审定（calcAuditedWithAdj）", "useD4FormulaEngine"),
        ("占比", "本项 ÷ 合计 × 100%", "计算",
         "各项目占比（calcProportion）", "useD4FormulaEngine"),
    ],
    # D4-4 调整分录
    "D4-4": [
        ("借贷平衡校验", "Σ 借方金额 = Σ 贷方金额", "logic_check",
         "调整分录借贷平衡", "D4-4 调整分录"),
        ("AJE/RJE 分拆回写审定表", "6001→主营 / 6051→其他；金额 = 借方 − 贷方(损益贷方借增贷减)", "取数",
         "按科目分拆 AJE/RJE 回写 D4-1（adjustmentTotals）", "useD4CrossSheet"),
    ],
    # D4-7 月度毛利
    "D4-7": [
        ("毛利率", "(收入 − 成本) ÷ 收入", "计算",
         "月度毛利率（行内 marginMonths = revenue === 0 ? 0 : (revenue - cost) / revenue）", "D4TabMarginMonthly"),
    ],
    # D4-8 产品毛利
    "D4-8": [
        ("毛利率", "(收入 − 成本) ÷ 收入", "计算",
         "产品毛利率（行内 cur_margin = cur_revenue === 0 ? 0 : cur_profit / cur_revenue）", "D4TabProductMargin"),
    ],
    # D4-9 客户结构
    "D4-9": [
        ("客户占比", "本客户审定金额 ÷ 客户审定总额 × 100%", "计算",
         "按审定金额降序 Top 排名占比（行内 proportion = amount / total）",
         "useD4CrossSheet"),
    ],
    # D4-10 重要客户销售价格分析
    "D4-10": [
        ("本期销售总额", "WP('D4-2','本期未审合计') ≡ D4-2 主营明细本期合计", "取数",
         "公式真源 + 手工覆盖（totalAmountFormulaRef / totalAmountManualOverride）",
         "D4TabCustomerPrice / useD4CrossSheet.mainRevenueTotal"),
        ("金额占比", "销售金额 ÷ 本期销售总额", "计算",
         "客户行占比（amountRatio）", "D4TabCustomerPrice"),
        ("与均价/市价差异", "(单价 − 均价或市价) ÷ 均价或市价；|差|>20% → 异常回标 D4-2", "logic_check",
         "d4:price-abnormal → useD4PriceWriteback.priceAbnormal", "D4TabCustomerPrice"),
    ],
    # D4-11 产品销售价格分析
    "D4-11": [
        ("从 D4-2 导入产品", "按品种 merge productRevenueForMargin（金额维度）", "取数",
         "上游导入不覆盖手工行", "D4TabProductPrice / d4PriceUpstreamMerge"),
        ("与定价/市价差异", "(单价 − 定价或市价) ÷ 定价或市价；|差|>10% → 异常回标 D4-2", "logic_check",
         "d4:price-abnormal → useD4PriceWriteback.priceAbnormal", "D4TabProductPrice"),
    ],
    # D4-12 合同检查
    "D4-12": [
        ("覆盖率", "已检查金额 ÷ 收入合计 × 100%", "计算",
         "合同检查覆盖率（行内 checked_amt / revenue_total）", "D4TabContract"),
    ],
    # D4-14 收入发生检查
    "D4-14": [
        ("异常率", "异常笔数 ÷ 已检查笔数 × 100%", "计算",
         "发生检查异常率（行内 anomaly_cnt / total_checked）", "D4TabVoucherCheck"),
    ],
    # D4-15 收入完整性检查
    "D4-15": [
        ("异常率", "异常笔数 ÷ 已检查笔数 × 100%", "计算",
         "完整性检查异常率（行内 anomaly_cnt / total_checked）", "D4TabCompleteness"),
    ],
    # D4-17 截止测试（前向）
    "D4-17": [
        ("跨期判定", "凭证日期与参考日期分居资产负债表日两侧 → 跨期", "logic_check",
         "收入截止测试跨期判定（isCrossPeriodForward）", "useD4FormulaEngine"),
    ],
    # D4-18 截止测试（后向）
    "D4-18": [
        ("跨期判定", "凭证日期与参考日期分居资产负债表日两侧 → 跨期", "logic_check",
         "收入截止测试跨期判定（isCrossPeriodBackward）", "useD4FormulaEngine"),
    ],
    # D4-21 关联方价格分析
    "D4-21": [
        ("价格差异率", "(关联方单价 − 非关联方单价) ÷ 非关联方单价 × 100%", "计算",
         "关联方交易价格公允性（calcPriceDiffRate）", "useD4FormulaEngine"),
    ],
    # D4-32 资金流水检查
    # D4-29 客户信息检查表（转置矩阵：行=检查字段，列=客户；粒度=客户）
    "D4-29": [
        ("关联方客户数", "COUNT(是否为关联方 = '是')", "计算",
         "关联方客户计数（relatedCount，逐客户 fields.isRelated 聚合）", "useD4CustomerDetail"),
        ("字段完成度", "已填字段数 ÷ (客户数 × 检查字段数) × 100%", "计算",
         "信息完整度（completionRate，行内占比计算）", "useD4CustomerDetail"),
    ],
    # D4-30 客户访谈记录汇总表（转置矩阵：行=访谈维度，列=客户，含自定义维度）
    "D4-30": [
        ("已访谈客户数", "COUNT(访谈记录卡片)", "计算",
         "访谈客户计数（customers.length 聚合）", "useD4FormulaEngine"),
    ],
    # D4-31 客户访谈记录（单份结构化问卷，四章节 + 多选/条件展开）
    "D4-31": [
        ("红旗发现留痕", "关联关系/资金往来/退换货异常 → findings 记录（不自动判错报）", "logic_check",
         "访谈红旗人工认定后方可推 A13（useD4InspectionWriteback）", "useD4InspectionWriteback"),
    ],
    "D4-32": [
        ("资金回流可疑判定", "同一对手入/出金额差异<10% ∧ 间隔<30天 → 可疑", "logic_check",
         "资金回流识别（行内 diff_ratio < threshold && days_diff < 30）", "D4TabFundFlow"),
        ("异常交易笔数", "COUNT(是否发现异常交易 = '是')", "计算",
         "异常流水计数（anomaly_count，逐行 has_anomaly 聚合）", "D4TabFundFlow"),
    ],
    # D4-5 会计政策检查（审定金额展示 + 收入确认要点评价）
    "D4-5": [
        ("审定数", "未审 + AJE + RJE", "计算",
         "从审定表取数展示（calcAuditedAmount）", "useD4FormulaEngine"),
    ],
    # D4-16 出口收入核对（金额变动分析）
    "D4-16": [
        ("变动额", "本期 − 上期", "计算",
         "出口收入变动（calcChangeAmount）", "useD4FormulaEngine"),
    ],
    # D4-19 折扣折让检查
    "D4-19": [
        ("折扣率", "折扣金额 ÷ 收入金额", "计算",
         "折扣折让检查（calcDiscountRate）", "useD4FormulaEngine"),
    ],
    # D4-23 发票比较分析
    "D4-23": [
        ("收入金额解析", "数值解析（parseNum）", "计算",
         "发票与收入金额比较（parseNum 展示用）", "useD4FormulaEngine"),
    ],
    # D4-34 其他业务收入合同测算
    "D4-34": [
        ("变动额", "本期 − 上期", "计算",
         "其他收入合同变动（calcChangeAmount）", "useD4FormulaEngine"),
    ],
    # D4-35 其他业务收入检查
    "D4-35": [
        ("异常率", "异常笔数 ÷ 已检查笔数 × 100%", "计算",
         "其他收入检查异常率（calcAnomalyRate）", "useD4FormulaEngine"),
        ("覆盖率", "已检查金额 ÷ 收入合计 × 100%", "计算",
         "其他收入检查覆盖率（calcCoverageRate）", "useD4FormulaEngine"),
    ],
    # D4-36 其他业务收入截止测试
    "D4-36": [
        ("跨期判定", "凭证日期与参考日期分居资产负债表日两侧 → 跨期", "logic_check",
         "其他收入截止测试（isCrossPeriodForward / isCrossPeriodBackward）", "useD4FormulaEngine"),
    ],
    # D4-33 其他业务毛利
    "D4-33": [
        ("毛利率", "(收入 − 成本) ÷ 收入", "计算",
         "其他业务毛利率（calcGrossMarginRate）", "useD4FormulaEngine"),
    ],
    # 附注披露
    "附注上市": [
        ("附注营业收入披露", "取自 D4-1 审定表（主营审定 + 其他审定 = 合计）", "取数",
         "附注取审定数（adjudicationForDisclosure）", "useD4CrossSheet"),
        ("附注营业成本取数", "从 TB 科目 6401/6402 取本期/上期成本", "取数",
         "成本跨循环取数（costFromTb）", "useD4CrossSheet"),
    ],
    "附注国企": [
        ("附注营业收入披露", "取自 D4-1 审定表（主营审定 + 其他审定 = 合计）", "取数",
         "附注取审定数（adjudicationForDisclosure）", "useD4CrossSheet"),
    ],
}

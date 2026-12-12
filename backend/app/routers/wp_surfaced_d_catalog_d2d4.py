"""D 循环公式目录 D2/D4 段 —— wp_surfaced_d 的伴生模块（行数门禁拆分，2026-12-12）。

CATALOG 的 D2 / D4 两段原样搬出（主模块 CATALOG.update 并入，条目逐字不变）。
"""
from __future__ import annotations

SheetFormula = tuple[str, str, str, str, str]  # (项目名, 公式, 分类, 说明, 来源)


    # ═══════════════════════════════════════════════════════════════════════
    # D2 应收账款（资产借方 1122；含 ECL 单项/组合迁徙率 / 质押保理 / 截止）
    # ═══════════════════════════════════════════════════════════════════════
D2_SECTION: dict[str, list[SheetFormula]] = {
    # D2-1 审定表（单项计提/账龄组合/客户类型组合）
    "D2-1": [
        ("审定数", "未审数 + 账项调整(AJE) + 重分类调整(RJE)", "计算",
         "各分类行审定金额（getAuditedAmount）", "useD2Adjudication"),
        ("合计", "Σ（单项计提 + 账龄组合 + 客户类型组合）", "计算",
         "三分类合计（buildTotalRow）", "useD2Adjudication"),
        ("变动率", "(期末审定 − 期初审定) ÷ 期初审定", "计算",
         "期初=0 特殊处理（getChangeRate）；|变动率|>30% 高亮（isChangeRateWarning）",
         "useD2Adjudication"),
        ("按信用风险组合从 D2-2 聚合", "SUMIF(D2-2 明细, 信用风险组合方式=分类, 期末未审/AJE/RJE)", "取数",
         "按单项计提/账龄组合/客户类型组合聚合明细各值列（sumif / sumifAggregation）",
         "useD2Adjudication / useD2CrossSheet"),
        ("试算平衡表数核对", "审定合计 − 试算平衡表数(1122)", "logic_check",
         "审定合计与 TB 应收账款(1122)核对（trialBalanceDiff，容差 0.005）", "useD2Adjudication"),
        ("D2-1 原值合计 ↔ D2-2 明细合计", "D2-1 三分类审定合计 − D2-2 明细审定合计", "logic_check",
         "审定表↔明细表勾稽（detailCrossValidation，容差 0.01）", "useD2Adjudication"),
        ("D2-3 坏账准备 ↔ D2-9 ECL 应计提", "D2-3 坏账准备合计 − D2-9 应计提合计", "logic_check",
         "坏账准备与 ECL 测算勾稽（eclCrossValidation）", "useD2Adjudication"),
    ],
    # D2-2 明细表（动态账龄）
    "D2-2": [
        ("期初审定", "期初未审 + 期初 AJE + 期初 RJE", "计算",
         "明细行期初审定（getAuditedAmount / recalcRow）", "useD2Detail"),
        ("期末余额", "期初未审 + 借方发生 − 贷方发生", "计算",
         "借方科目期末余额（recalcRow）", "useD2Detail"),
        ("期末未审", "期末余额 + 被审计单位重分类", "计算",
         "明细行期末未审（recalcRow）", "useD2Detail"),
        ("期末审定", "期末未审 + 账项调整(Z) + 重分类调整(AA)", "计算",
         "明细行期末审定（getAuditedAmount / recalcRow）", "useD2Detail"),
        ("关联方自动匹配", "客户名称 ⊇ 关联方清单关键词 → 其他关联方，否则非关联方", "logic_check",
         "编辑客户名称触发关联方匹配（matchRelatedParty）", "useD2Detail"),
        ("从辅助余额表导入", "取 1122 客户维度辅助余额（期初/借方/贷方/期末），按客户名去重合并", "取数",
         "importFromAuxBalance（不覆盖 AJE/RJE/账龄）", "useD2Detail"),
        ("期后回款取数", "取基准日后 1122 贷方发生额，按客户名归集填入期后回款列", "取数",
         "序时账 1122 贷方=收款（importPostPaymentFromLedger）", "useD2Detail"),
    ],
    # D2-3 坏账准备（三分类）
    "D2-3": [
        ("期初审定", "期初未审 + 期初 AJE + 期初 RJE", "计算",
         "坏账准备行期初审定（recalcRow）", "useD2BadDebt"),
        ("期末未审数", "期初未审 + 计提 + 其他增加 − 转回 − 核销 − 其他减少", "计算",
         "坏账准备变动（recalcRow）", "useD2BadDebt"),
        ("期末审定", "期末未审 + 期末 AJE + 期末 RJE", "计算",
         "坏账准备行期末审定（getAuditedAmount）", "useD2BadDebt"),
        ("分类小计", "Σ 该分类子行", "计算",
         "单项/账龄组合/客户类型组合固定小计行（recalcFixedRow）", "useD2BadDebt"),
        ("ECL 差异", "坏账准备合计审定数 − D2-9 ECL 测算总额", "logic_check",
         "差异≠0 黄色警告（eclDifference / eclWarning）", "useD2BadDebt"),
    ],
    # D2-4 调整分录汇总表
    "D2-4": [
        ("借方合计", "Σ 各分录借方金额", "计算",
         "借方合计（debitTotal）", "useD2Adjustment"),
        ("贷方合计", "Σ 各分录贷方金额", "计算",
         "贷方合计（creditTotal）", "useD2Adjustment"),
        ("借贷平衡校验", "|借方合计 − 贷方合计| < 0.005 → 平衡", "logic_check",
         "借贷平衡（balanceDiff / isBalanced，容差 BALANCE_TOLERANCE=0.005）", "useD2Adjustment"),
    ],
    # D2-5 分析程序
    "D2-5": [
        ("应收账款周转率", "营业收入 ÷ 平均应收账款", "计算",
         "周转率（calculateTurnoverRate）", "useD2Analysis"),
        ("应收账款周转天数", "365 ÷ 周转率", "计算",
         "周转天数（calculateTurnoverDays）", "useD2Analysis"),
        ("坏账准备计提比率", "坏账准备余额 ÷ 应收账款合计", "计算",
         "坏账率（取 D2-3 坏账合计 / D2-1 审定合计）", "useD2Analysis"),
        ("前五大客户集中度", "前五大客户审定金额合计 ÷ 客户审定总额", "计算",
         "从 D2-2 明细 Top5 聚合（buildTop5FromDetail）", "useD2Analysis"),
        ("周转天数变动警告", "|(本期周转天数 − 上期) ÷ 上期| > 30%", "logic_check",
         "变动超阈值须关注（turnoverDaysWarning）", "useD2Analysis"),
    ],
    # D2-6 关联方及交易检查表
    "D2-6": [
        ("从 D2-2 导入关联方", "筛选 D2-2 明细 relationType 非空且 ≠ 非关联方 的客户行", "取数",
         "关联方客户导入（importFromDetail）", "useD2RelatedParty"),
        ("合计行", "期初余额 / 借方 / 贷方 / 期末余额 / 坏账准备 / 账面价值逐列 Σ（期后回款不合计）", "计算",
         "合计行（totalRow，NUMERIC_SUM_FIELDS 六列）", "useD2RelatedParty"),
    ],
    # D2-7 应收账款检查表（抽凭双区 + 方法学）
    "D2-7": [
        ("凭证分区", "凭证日期 ≤ 资产负债表日 → 本期区；> 资产负债表日 → 期后区（空值默认本期）", "logic_check",
         "抽凭引擎按凭证日期自动分区（classifyVoucherToZone）", "useD2VoucherCheckEnhanced"),
        ("异常率", "异常笔数（isAbnormal 非空）÷ 已检查笔数 × 100%", "计算",
         "双区合并统计（computeAuditSummary 的 abnormalRate）", "useD2VcAuditSummary"),
        ("检查覆盖比例", "已检查金额（借+贷合计）÷ 1122 本期借方发生额 × 100%", "计算",
         "覆盖比例（coverageRatio；发生额取 TB 1122 period_debit 叶子汇总）", "useD2VcAuditSummary"),
        ("MUS 推荐样本量", "可容忍错报 ÷ 可靠性系数 = 抽样间隔；样本量 = ⌈总体金额 ÷ 抽样间隔⌉", "计算",
         "MUS 抽样间隔与样本量（computeMusSampleSize，CAS 1314）", "useD2VcMethodology"),
        ("随机抽样推荐样本量", "按总体规模查置信度表（0.80 / 0.90 / 0.95 最近邻）", "计算",
         "随机抽样查表（computeRandomSampleSize）", "useD2VcMethodology"),
        ("样本量偏离指示", "用户样本量 < 推荐样本量 → below（提示偏少）；否则 ok", "logic_check",
         "偏离指示器（computeSampleSizeDeviation）", "useD2VcMethodology"),
    ],
    # D2-8 坏账准备计提会计政策检查（6 段勾选 + 历史损失率 / 迁徙率两张展示表）
    "D2-8": [
        ("历史损失率", "各年损失率 = 该行损失额 ÷ 余额；三年平均 = 大于 0 的年份求平均", "计算",
         "历史损失率展示行（historicalDisplayRows，calcLossRate + avgLossRate）", "useD2PolicyCheck"),
        ("迁徙率平均与预期信用损失率", "三年平均 = Σ(第1~3年迁徙率) ÷ 3；预期信用损失率 = 三段平均连乘", "计算",
         "迁徙率展示行（migrationDisplayRows，avgRate + calculateExpectedLossRate）", "useD2PolicyCheck"),
        ("不合规提示", "任一段结论为 N → 存在不合规项（红色边框 + 提示）", "logic_check",
         "不合规判定（hasNonCompliant）", "useD2PolicyCheck"),
    ],
    # D2-9 单项 ECL
    "D2-9": [
        ("应计提", "审定余额 × 预期信用损失率", "计算",
         "单项 ECL 应计提（calculateProvision）", "useD2Ecl"),
        ("差异", "应计提 − 期末坏账准备账面余额", "计算",
         "单项 ECL 差异，正值少提（calculateDifference，模板 ⑤=③-④）", "useD2Ecl"),
        ("从 D2-3 取实际账面余额", "取 D2-3 坏账准备各分类固定行审定数合计", "取数",
         "actualBalance 自动填入（d3BadDebtTotal）", "useD2Ecl"),
        ("从 D2-2 筛单项计提导入", "筛选 D2-2 明细信用风险组合方式=单项计提的客户", "取数",
         "导入债务人名称与审定余额（importFromDetail）", "useD2Ecl"),
    ],
    # D2-10 组合迁徙率
    "D2-10": [
        ("平均迁徙率", "AVG(第1年, 第2年, 第3年 迁徙率)", "计算",
         "各账龄段三年平均迁徙率（recalcAllMigration）", "useD2Ecl"),
        ("预期信用损失率", "本段平均迁徙率 × 后续各段平均迁徙率连乘", "计算",
         "迁徙率矩阵连乘（calculateExpectedLossRate）", "useD2FormulaEngine"),
        ("折现法预期损失率", "1 − Σ(情景现值 × 概率) ÷ 余额", "计算",
         "概率加权折现法（recalcDiscountRow）", "useD2Ecl"),
        ("迁徙率变动警告", "|(本年迁徙率 − 上年) ÷ 上年| > 50%", "logic_check",
         "迁徙率大幅变动提示（migrationChangeWarning）", "useD2Ecl"),
    ],
    # D2-11 坏账准备转回（收回）、核销检查表
    "D2-11": [
        ("转回合计", "Σ 转回区各行金额", "计算",
         "转回区合计（reversalTotal）", "useD2WriteoffCheck"),
        ("累计已计提合计", "Σ 转回区各行「收回或转回前累计已计提」（模板 F16）", "计算",
         "转回区累计已计提合计（reversalProvisionTotal）", "useD2WriteoffCheck"),
        ("核销合计", "Σ 核销区各行金额", "计算",
         "核销区合计（writeoffTotal）", "useD2WriteoffCheck"),
        ("与 D2-3 转回勾稽", "转回检查合计 − D2-3 三分类「本期转回」合计，|差| > 0.005 告警（两皆 0 不告警）", "logic_check",
         "一致性告警（reversalConsistencyWarning）", "useD2WriteoffCheck"),
    ],
    # D2-12 质押保理
    "D2-12": [
        ("质押比例", "质押总额 ÷ 应收账款审定总额", "计算",
         "质押占比（calculatePledgeRatio），跨 sheet 取 D2-1 审定合计", "useD2PledgeCheck"),
        ("质押比例警告", "质押比例 > 50%", "logic_check",
         "关注应收账款可用性（pledgeRatioWarning）", "useD2PledgeCheck"),
        ("CAS23 终止确认判定", "风险已转移→终止；风险未转移∧未保留控制→终止；否则→不终止", "logic_check",
         "保理终止确认自动判定（determineDerecognition）", "useD2PledgeCheck"),
    ],
    # D2-13 业务模式分析
    "D2-13": [
        ("业务模式判定", "SPPI不满足(Q4=N)→FVTPL；仅收取(Q1=Y∧Q2=N∧Q3=N)→摊余成本；"
         "仅出售(Q1=N∧Q2=Y∧Q3=N)→FVTPL；兼有(Q3=Y)→FVOCI；未答完不判定", "logic_check",
         "四问决策树推荐业务模式（recommendedModel，CAS 22）", "useD2BizModel"),
    ],
    # 附注披露（上市/国企）——两版计算口径一致（同一 useD2CrossSheet 来源），
    # 只在「附注上市」登记一份并在文件底部登记共享关系（对齐 D1 的做法）
    "附注上市": [
        ("附注披露金额", "取自 D2-1 审定表各分类（单项计提/账龄组合/客户类型组合）审定数（明细有行时 SUMIF 优先）", "取数",
         "附注按分类取审定数（adjudicationForDisclosure，与审定表同一模型 readD2AdjudicationTotals）", "useD2CrossSheet"),
        ("账龄段分布", "按生效账龄段（项目配置优先，未注入回退 5 年段）从 D2-2 明细聚合期初/期末/审定", "取数",
         "附注账龄披露取自明细（agingFromDetail / sumAgingBySegments）", "useD2CrossSheet"),
    ],
}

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

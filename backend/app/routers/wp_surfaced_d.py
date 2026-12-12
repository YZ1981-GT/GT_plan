"""D 循环底稿公式 surfacing 目录（与各 useD{n}* composable 同源，不臆造）。

对齐 E1 标准（wp_formula._E1_SHEET_FORMULAS）：把「专属组件底稿」（数据存
checklist_responses、无 wp_formula 网格记录）的取数/计算/逻辑审核公式以只读条目
surface 到公式管理中心，让每张 sheet 都能体现其取数逻辑。

每条公式均可在对应前端 composable 中找到依据（calc 函数 / 跨 sheet 键 / TB 核对 /
合计聚合）；找不到依据的 sheet 不写（宁缺勿造）。

分类只用三种：
  - 取数     跨 sheet / 四表库 / 从明细带入
  - 计算     表间计算（审定=未审+AJE+RJE、变动额、变动率、合计、净值、期末余额等）
  - logic_check  逻辑审核（TB 核对、审定↔明细勾稽、ECL↔坏账差异、借贷平衡、跨期判定等）

科目方向：D1 应收票据(1121)/D2 应收账款(1122)/D5 应收款项融资(1124)/D6 合同资产(1141)
为资产借方；D3 预收账款(2203)/D7 合同负债(2205)为负债贷方；D4 营业收入(6001+6051)为
损益类取发生额。
"""
from __future__ import annotations

from app.routers.wp_surfaced_d1 import D1_CATALOG

SheetFormula = tuple[str, str, str, str, str]  # (项目名, 公式, 分类, 说明, 来源)

CATALOG: dict[str, dict[str, list[SheetFormula]]] = {
    # ═══════════════════════════════════════════════════════════════════════
    # D2 应收账款（资产借方 1122；含 ECL 单项/组合迁徙率 / 质押保理 / 截止）
    # ═══════════════════════════════════════════════════════════════════════
    "D2": {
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
    },
    # ═══════════════════════════════════════════════════════════════════════
    # D3 预收账款（负债贷方 2203；含款项性质 / 动态账龄 / CAS14 收入准则）
    # ═══════════════════════════════════════════════════════════════════════
    "D3": {
        # D3-1 审定表（按性质 + 按账龄）
        "D3-1": [
            ("审定数", "未审 + 账项调整(AJE) + 重分类调整(RJE)", "计算",
             "各行审定金额（calcAuditedAmount）", "useD3FormulaEngine"),
            ("合计", "Σ 各行", "计算",
             "审定表合计（calcSubtotal）", "useD3FormulaEngine"),
            ("变动额", "期末审定 − 期初审定", "计算",
             "本期变动额（calcChangeAmount）", "useD3FormulaEngine"),
            ("变动率", "(期末审定 − 期初审定) ÷ 期初审定", "计算",
             "期初=0：期末=0 → 空，期末>0 → 100%，期末<0 → N/A（同模板 K 列，calcAdjudicationChangeRate）；"
             "|变动率|>30% 高亮（isChangeRateExceeding）",
             "useD3FormulaEngine"),
            ("按款项性质从 D3-2 聚合", "按 nature 分组 SUM(D3-2 明细 期末审定/期初审定)", "取数",
             "按性质分类区块取数（aggregateByNature / natureAggregation）", "useD3CrossSheet"),
            ("按审定账龄从 D3-2 聚合", "按项目账龄段 SUM(D3-2 明细审定账龄)", "取数",
             "按账龄分类区块取数（aggregateAgingByKeys，segment-driven）", "useD3CrossSheet"),
            ("CAS14 合同负债提示", "其他类款项性质金额>0 → 提示区分合同负债", "logic_check",
             "款项性质分类勾稽提示（contractLiabilityWarning）", "useD3Adjudication"),
            ("性质≠账龄差额勾稽", "|按性质合计 − 按账龄合计| ≥ 0.01 → 提示核对", "logic_check",
             "两区块差额提示（natureAgingDiffWarning）", "natureAgingDiff"),
        ],
        # D3-2 明细表
        "D3-2": [
            ("行内四列重算", "H/O/Q/T 四列随录入即时重算", "计算",
             "明细行公式重算（recalcRowFormulas）", "useD3Detail"),
            ("期初审定余额(H)", "期初未审(E) + 期初账项调整(F) + 期初重分类调整(G)", "计算",
             "D3-2 明细 H 列（calcPriorAudited）", "useD3FormulaEngine"),
            ("期末余额(O)", "期初未审(E) + 贷方发生(N) − 借方发生(M)", "计算",
             "贷方科目期末余额（calcEndBalance）", "useD3FormulaEngine"),
            ("期末未审余额(Q)", "期末余额(O) + 被审计单位重分类(P)", "计算",
             "D3-2 明细 Q 列（calcEndUnadjusted）", "useD3FormulaEngine"),
            ("期末审定数(T)", "期末未审(Q) + 期末账项调整(R) + 期末重分类调整(S)", "计算",
             "D3-2 明细 T 列（calcEndAudited）", "useD3FormulaEngine"),
        ],
        # D3-3 调整分录
        "D3-3": [
            ("借贷平衡校验", "Σ 借方调整金额 = Σ 贷方调整金额", "logic_check",
             "调整分录借贷平衡（checkBalance）", "useD3Adjustment"),
            ("已审批调整带入明细", "已审批 2203 调整按客户名带入 D3-2 期末账项/重分类调整", "取数",
             "后端统一刷新时带入（d3_adjustment_bringin），非前端汇总", "formula_hub"),
        ],
        # D3-4 分析表（借/贷发生额分拆 + Top5 集中度）
        "D3-4": [
            ("借方分拆合计", "Σ 借方发生额分拆行金额", "计算",
             "借方区块合计（calcSubtotal）", "useD3FormulaEngine"),
            ("贷方分拆合计", "Σ 贷方发生额分拆行金额", "计算",
             "贷方区块合计（calcSubtotal）", "useD3FormulaEngine"),
            ("借贷差异", "试算表发生额总计 − 分拆合计", "计算",
             "借/贷差异行（TB 总计取后端 d3_analysis_totals 种子）", "useD3Analysis"),
            ("Top5 预收客户", "按期末审定降序取前 5 名", "取数",
             "从 D3-2 明细取数（computeTop5）", "useD3Analysis"),
            ("Top5 变动额", "期末审定 − 期初审定", "计算",
             "各客户变动金额（calcChangeAmount）", "useD3FormulaEngine"),
            ("Top5 变动比例", "(期末 − 期初) ÷ 期初", "计算",
             "期初=0 时 N/A（calcChangeRate）；|比例|>30% 高亮（isChangeRateExceeding）", "useD3FormulaEngine"),
            ("集中度警告", "前五大合计 ÷ 期末审定合计 > 50% → 提示集中风险", "logic_check",
             "客户集中风险提示（computeTop5）", "useD3Analysis"),
        ],
        # D3-5 长期账龄检查
        "D3-5": [
            ("从 D3-2 导入长期行", "筛选 D3-2 审定账龄>1年段(dayFrom≥366)合计>0 的行", "取数",
             "长期检查导入（longTermRows，segment-driven）", "useD3CrossSheet"),
        ],
        # D3-6 关联方检查
        "D3-6": [
            ("从 D3-2 导入关联方行", "筛选 D3-2 relationType≠非关联方 的行", "取数",
             "关联方检查导入（relatedPartyRows）", "useD3CrossSheet"),
            ("关联方期末余额", "期初 + 贷方发生 − 借方发生", "计算",
             "贷方科目关联方期末余额（calcRelatedPartyEndBalance）", "useD3FormulaEngine"),
        ],
        # D3-7 检查表 / 期后结转
        "D3-7": [
            ("异常率", "异常笔数 ÷ 已检查笔数 × 100%", "计算",
             "凭证检查异常率（computeAnomalyRate，底层 calcAnomalyRate）", "useD3VoucherCheck"),
            ("跨期疑点判定", "凭证日期早于收入确认日 → 自动标「跨期疑点」", "logic_check",
             "凭证检查跨期判定（shouldMarkCrossPeriod）", "useD3VoucherCheck"),
            ("期后结转按客户聚合", "按客户 SUM(D3-7 期后结转贷方金额)", "取数",
             "供 D3-2 期后结转交叉验证（postPeriodSettlementSync）", "useD3CrossSheet"),
        ],
        # 附注披露
        "附注上市": [
            ("附注披露金额", "取自 D3-1 审定表（按性质聚合 + 按账龄聚合 + 长期行）", "取数",
             "附注取审定数（adjudicationForDisclosure）", "useD3CrossSheet"),
        ],
        "附注国企": [
            ("附注披露金额", "取自 D3-1 审定表（按性质聚合 + 按账龄聚合 + 长期行）", "取数",
             "附注取审定数（adjudicationForDisclosure）", "useD3CrossSheet"),
        ],
    },
    # ═══════════════════════════════════════════════════════════════════════
    # D4 营业收入（损益类取发生额 6001 主营 + 6051 其他；无余额概念）
    # ═══════════════════════════════════════════════════════════════════════
    "D4": {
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
    },
    # ═══════════════════════════════════════════════════════════════════════
    # D5 应收款项融资（FVOCI 资产借方 1124；公允价值贴现测算）
    # ═══════════════════════════════════════════════════════════════════════
    "D5": {
        # D5-1 审定表
        "D5-1": [
            ("审定数", "未审 + 账项调整(AJE) + 重分类调整(RJE)", "计算",
             "各行审定金额（读时现算，审定表 composable 内联）", "useD5Adjudication"),
            ("按类别从 D5-2 聚合", "按类别(应收票据/应收账款) SUM(D5-2 期末审定/期初审定)", "取数",
             "审定表分类取数（categoryAggregation）", "useD5CrossSheet"),
            ("OCI 公允价值变动", "小计(票面) − D5-4 公允价值合计", "取数",
             "从 D5-4 公允价值测算取数（ociChange）", "useD5CrossSheet"),
            ("公允价值合计", "小计 − 减:OCI 公允价值变动", "计算",
             "D5 特殊审定表结构（审定表 composable 内联）", "useD5Adjudication"),
            ("变动额", "期末审定 − 期初审定", "计算",
             "本期变动额（calcChangeAmount）", "useD5FormulaEngine"),
            ("变动率", "(期末审定 − 期初审定) ÷ 期初审定", "计算",
             "期初=0 特殊处理；|变动率|>30% 高亮（isChangeRateExceeding）",
             "useD5FormulaEngine"),
        ],
        # D5-2 明细表
        "D5-2": [
            ("期初审定", "期初未审 + 期初 AJE + 期初 RJE", "计算",
             "明细期初审定（calcAuditedAmount）", "useD5FormulaEngine"),
            ("期末余额(J)", "期初未审(C) + 本期增加(H) − 本期减少(I)", "计算",
             "借方科目期末余额（calcEndBalance）", "useD5FormulaEngine"),
            ("期末未审余额(L)", "期末余额(J) + 被审计单位重分类(K)", "计算",
             "D5-2 明细 L 列（calcEndUnadjusted）", "useD5FormulaEngine"),
            ("期末审定余额(O)", "期末未审(L) + 账项调整(M) + 重分类调整(N)", "计算",
             "D5-2 明细 O 列（calcEndAudited）", "useD5FormulaEngine"),
            ("ECL 阶段参考规则", "违约或逾期>90天→阶段三；逾期>30天→阶段二；否则阶段一（人工判定参考，不自动改数）", "logic_check",
             "信用风险显著增加判定参考规则（suggest_ecl_stage 纯函数存在，D5-2 无逾期天数字段，ecl_stage 由编制人手选；"
             "G2/K1 循环通过 suggest_ecl_stage_from_aging 按账龄自动建议）",
             "useD5FormulaEngine"),
        ],
        # D5-3 调整分录
        "D5-3": [
            ("借贷平衡校验", "Σ 借方金额 = Σ 贷方金额", "logic_check",
             "调整分录借贷平衡（checkBalance，|借−贷|<0.01 → 平衡；不平衡只提示不阻断）", "useD5Adjustment"),
            ("已审批调整带入明细", "已审批 1124 调整按往来单位带入 D5-2 明细的期末账项/重分类调整，审定表随明细聚合", "取数",
             "后端统一刷新时带入（d5_linkage_parts，aje→endAje / rje→endRje，台账 D5-adj-central-applied）；"
             "原「从 D5-3 汇总 adjustmentTotals 回写 D5-1」已删——D5-3 只是人工汇总记录，再计会与明细带入双计",
             "formula_hub/d5_linkage_parts"),
        ],
        # D5-4 公允价值测算
        "D5-4": [
            ("剩余天数(G)", "到期日 − 计量日", "计算",
             "距到期天数（calcRemainingDays）", "useD5FormulaEngine"),
            ("贴现利息(I)", "票面金额 × 市场贴现利率 × 剩余天数 ÷ 365", "计算",
             "FVOCI 贴现法（calcDiscountInterest）", "useD5FormulaEngine"),
            ("公允价值(K)", "票面金额 − 贴现利息", "计算",
             "期末公允价值（calcFairValue）", "useD5FormulaEngine"),
            ("公允价值合计", "Σ 各行公允价值", "计算",
             "供 D5-1 OCI 变动计算（fairValueTotal）", "useD5CrossSheet"),
        ],
        # 附注披露
        "附注上市": [
            ("附注披露金额", "取自 D5-1（应收票据/应收账款/小计/OCI变动/公允价值合计）", "取数",
             "附注取审定数（adjudicationForDisclosure）", "useD5CrossSheet"),
            ("减值准备期末", "上年末 + 本期计提 − 收回转回 − 核销", "计算",
             "减值准备变动表（calcImpairmentEnd）", "useD5FormulaEngine"),
        ],
        "附注国企": [
            ("附注披露金额", "取自 D5-1（应收票据/应收账款/小计/OCI变动/公允价值合计）", "取数",
             "附注取审定数（adjudicationForDisclosure）", "useD5CrossSheet"),
        ],
    },
    # ═══════════════════════════════════════════════════════════════════════
    # D6 合同资产（资产借方 1141；三区块净值 + ECL 双组合测算）
    # 合同资产科目为 1141；report_config 报表行 BS-011 四准则一致。原 `1402` 是在途物资
    # （存货类），属误用。
    # ═══════════════════════════════════════════════════════════════════════
    "D6": {
        # D6-1 审定表（三区块：原值/坏账准备/净值）
        "D6-1": [
            ("期末未审(借方科目)", "期初审定 + 借方发生 − 贷方发生", "计算",
             "借方科目期末未审（审定表 composable 读时现算）", "useD6Adjudication"),
            ("审定数", "未审 + 账项调整(AJE) + 重分类调整(RJE)", "计算",
             "各审定列（审定表 composable 读时现算）", "useD6Adjudication"),
            ("净值", "合同资产原值 − 坏账准备", "计算",
             "三区块逐行净值联动（netValueRows）", "useD6CrossSheet"),
            ("区块合计", "小计 − 减:列示于其他非流动资产的合同资产", "计算",
             "各区块合计行（calcSubtotal 在 D6-1 闭包内 + 行内扣减）", "D6TabAdjudication"),
            ("变动额", "期末审定 − 期初审定", "计算",
             "本期变动额（calcChangeAmount）", "useD6FormulaEngine"),
            ("原值从 D6-2 聚合", "按合同类型 SUM(D6-2 期末审定/期初审定)", "取数",
             "原值区块取数（originalValueAggregation）", "useD6CrossSheet"),
            ("坏账准备从 D6-3 聚合", "按分类 SUM(D6-3 期末审定/期初审定)", "取数",
             "坏账区块取数（impairmentAggregation）", "useD6CrossSheet"),
            ("已审批调整带入明细", "1141 调整按客户带入 D6-2 / 1142·1231-05 按项目带入 D6-3 的 AJE/RJE 列", "取数",
             "统一刷新时由后端带入明细行（d6_linkage_parts），审定表随明细聚合；原「从 D6-4 汇总 adjustmentTotals」已删——D6-4 只是汇总，再计会重复",
             "formula_hub/d6_linkage_parts"),
            ("净值交叉验证", "净值合计 − (原值合计 − 坏账合计)", "logic_check",
             "三区块勾稽（netValueValidation，容差 0.01）", "useD6CrossSheet"),
        ],
        # D6-2 明细表
        "D6-2": [
            ("期末未审", "期初未审 + 借方发生 − 贷方发生", "计算",
             "借方科目明细期末未审（calcEndUnadjustedDebit）", "useD6FormulaEngine"),
            ("期末审定", "期末未审 + 账项调整 + 重分类调整", "计算",
             "明细期末审定（calcEndAudited）", "useD6FormulaEngine"),
            ("1年以上收款权合计", "Σ D6-2 各行 1年以上收款权", "取数",
             "供 D6-1 非流动扣减参考（nonCurrentTotal）", "useD6CrossSheet"),
        ],
        # D6-3 减值准备明细
        "D6-3": [
            ("减值准备期末未审", "期初未审 + 计提 + 其他增加 − 转回 − 核销 − 其他减少", "计算",
             "减值准备变动（calcImpairmentEndUnadjusted）", "useD6FormulaEngine"),
            ("期末审定", "期末未审 + 账项调整 + 重分类调整", "计算",
             "减值准备期末审定（calcEndAudited）", "useD6FormulaEngine"),
        ],
        # D6-4 调整分录
        "D6-4": [
            ("借贷平衡校验", "Σ 借方金额 = Σ 贷方金额", "logic_check",
             "调整分录借贷平衡", "D6-4 调整分录"),
        ],
        # D6-5 关联方检查
        "D6-5": [
            ("关联方期末余额", "期初余额 + 借方发生 − 贷方发生", "计算",
             "借方科目关联方期末余额（calcRelatedPartyEndBalance）", "useD6FormulaEngine"),
            ("账面价值", "期末余额 − 坏账准备", "计算",
             "关联方账面价值（calcBookValue）", "useD6FormulaEngine"),
        ],
        # D6-6 检查表（凭证级细节测试：抽样参数 + 双区块 + 检查比例）
        "D6-6": [
            ("检查比例（本期借方）", "区块(1) 借方检查金额 ÷ D6-2 借方发生合计", "计算",
             "checkRatioSummary 本期借方行（分母 = Σ D6-2 debitAmount，按方向取发生额）",
             "useD6Inspection"),
            ("检查比例（本期贷方）", "区块(1) 贷方检查金额 ÷ D6-2 贷方发生合计", "计算",
             "checkRatioSummary 本期贷方行（分母 = Σ D6-2 creditAmount）", "useD6Inspection"),
            ("检查比例（期后结转）", "区块(2) 期后贷方检查金额 ÷ D6-2 期末审定合计", "计算",
             "checkRatioSummary 期后结转行（期后无发生额口径，分母保留期末审定）", "useD6Inspection"),
            ("抽样进度", "已抽取样本数 ÷ 目标样本量（进度条封顶 100%）", "计算",
             "抽样参数区进度（sampleCount / targetSampleSize）", "D6-6 检查表"),
        ],
        # D6-8 减值测算（ECL 双组合）
        "D6-8": [
            ("ECL 应计提", "审定余额 × 预期信用损失率", "计算",
             "减值测算③列（calcExpectedProvision）", "useD6FormulaEngine"),
            ("ECL 差异", "应计提 − 账面余额", "计算",
             "减值测算⑤列，正=计提不足/负=计提过多（calcEclDifference）", "useD6FormulaEngine"),
            ("ECL 应计提合计", "单项合计 + 各组合小计", "计算",
             "ECL 应计提汇总（eclReferenceValues）", "useD6CrossSheet"),
            ("D6-8 应计提 ↔ D6-3 账面减值差异", "D6-8 ECL 应计提合计 − D6-3 账面减值合计", "logic_check",
             "差异>1元视为重大（eclVsImpairmentDiff）", "useD6CrossSheet"),
        ],
        # D6-9 减值准备转回核销检查（双区块 + 与 D6-3 勾稽）
        "D6-9": [
            ("转回合计", "Σ D6-9-reversal-rows 转回金额", "计算",
             "区块(一) 合计行（reversalTotal）", "useD6WriteoffCheck"),
            ("核销合计", "Σ D6-9-writeoff-rows 核销金额", "计算",
             "区块(二) 合计行（writeoffTotal）", "useD6WriteoffCheck"),
            ("转回勾稽 D6-3", "|D6-9 转回合计 − Σ D6-3 转回列| < 0.01 → 通过", "logic_check",
             "writeoffCrossCheck 转回差异（D6-3 无数据时提示不可核对）", "D6TabWriteoffCheck"),
            ("核销勾稽 D6-3", "|D6-9 核销合计 − Σ D6-3 核销列| < 0.01 → 通过", "logic_check",
             "writeoffCrossCheck 核销差异", "D6TabWriteoffCheck"),
        ],
        # 附注披露
        "附注上市": [
            ("附注披露金额", "取自 D6-1 三区块（原值/坏账/净值）审定数", "取数",
             "附注取审定数（adjudicationForDisclosure）", "useD6CrossSheet"),
            ("比例%", "该类别金额 ÷ 合计金额 × 100", "计算",
             "附注比例列（calcPercentage）", "useD6FormulaEngine"),
            ("ECL 减值披露", "取自 D6-8 单项/组合应计提", "取数",
             "附注 ECL 取数（eclForDisclosure）", "useD6CrossSheet"),
            ("减值变动披露", "取自 D6-3 计提/转回/核销", "取数",
             "附注减值变动取数（impairmentChangesForDisclosure）", "useD6CrossSheet"),
        ],
        "附注国企": [
            ("附注披露金额", "取自 D6-1 三区块（原值/坏账/净值）审定数", "取数",
             "附注取审定数（adjudicationForDisclosure）", "useD6CrossSheet"),
            ("减值变动披露", "取自 D6-3 计提/转回/核销", "取数",
             "附注减值变动取数（impairmentChangesForDisclosure）", "useD6CrossSheet"),
        ],
    },
    # ═══════════════════════════════════════════════════════════════════════
    # D7 合同负债（负债贷方 2205；双区块 按性质 + 按账龄 + 截止）
    # ═══════════════════════════════════════════════════════════════════════
    "D7": {
        # D7-1 审定表（按性质 + 按账龄 双区块）
        "D7-1": [
            ("审定数", "未审 + 账项调整(AJE) + 重分类调整(RJE)", "计算",
             "各行审定金额（审定表 composable 读时现算）", "useD7Adjudication"),
            ("小计", "Σ 明细行", "计算",
             "各区块小计（calcSubtotal）", "useD7FormulaEngine"),
            ("合同负债合计", "小计 − 计入其他非流动负债的合同负债", "计算",
             "按性质区块合计（审定表 composable 内联扣减）", "useD7Adjudication"),
            ("变动额", "期末审定 − 期初审定", "计算",
             "本期变动额（calcChangeAmount）", "useD7FormulaEngine"),
            ("变动率", "(期末审定 − 期初审定) ÷ 期初审定", "计算",
             "期初=0 特殊处理（calcChangeRate）；|变动率|>30% 高亮（isChangeRateExceeding）",
             "useD7FormulaEngine"),
            ("按性质从 D7-2 聚合", "按款项性质 SUM(D7-2 期末审定/期初审定)", "取数",
             "按性质分类区块取数（aggregateByNature / natureAggregation）", "useD7CrossSheet"),
            ("按账龄从 D7-2 聚合", "按项目账龄段 SUM(D7-2 审定账龄)", "取数",
             "按账龄分类区块取数（aggregateAgingByKeys，segment-driven）", "useD7CrossSheet"),
            ("调整按性质/账龄双分组", "D7-3 调整分录按性质与账龄段双分组累加 AJE/RJE", "取数",
             "调整数派生（adjustmentTotals 对象的 nature/aging 属性）", "useD7CrossSheet"),
            ("试算平衡表数核对", "按账龄合计 − 试算平衡表数(2205)", "logic_check",
             "审定合计与 TB 合同负债(2205)核对（trialBalanceDiff）", "useD7Adjudication"),
            ("性质合计 ↔ 账龄合计交叉验证", "按性质合计 − 按账龄合计", "logic_check",
             "同一总额两视图应相等（crossValidation，容差 0.01）", "useD7CrossSheet"),
        ],
        # D7-2 明细表
        "D7-2": [
            ("期末余额", "期初 + 贷方发生 − 借方发生", "计算",
             "贷方科目期末余额（calcCreditEndBalance）", "useD7FormulaEngine"),
            ("审定数", "未审 + AJE + RJE", "计算",
             "明细审定金额（calcAuditedAmount）", "useD7FormulaEngine"),
        ],
        # D7-3 调整分录
        "D7-3": [
            ("借贷平衡校验", "Σ 借方金额 = Σ 贷方金额", "logic_check",
             "调整分录借贷平衡", "D7-3 调整分录"),
            ("按性质/账龄双分组回写", "借方>0→AJE / 否则贷方→RJE，按性质与账龄段双分组", "取数",
             "回写 D7-1 审定表（adjustmentTotals）", "useD7CrossSheet"),
        ],
        # D7-4 分析
        "D7-4": [
            ("Top10 债务人排序", "按期末审定金额降序取前 10", "计算",
             "Top N 排序（topNByField）", "useD7FormulaEngine"),
        ],
        # D7-5 账龄1年以上检查
        "D7-5": [
            ("期末余额合计", "Σ D7-5 各行期末余额", "计算",
             "长期挂账期末余额合计（calcSubtotal）", "useD7LongTerm"),
            ("从 D7-2 筛选超1年", "D7-2 期末审定账龄中 dayFrom≥366 的段之和 > 0 的行", "取数",
             "按项目账龄配置动态判定超1年段（sumOverOneYear / importFromD72）", "useD7LongTerm"),
            ("D7-5 ↔ D7-2 超1年勾稽", "D7-5 期末余额合计 − D7-2 账龄>1年合计", "logic_check",
             "长期挂账与明细超1年段交叉验证（d72LongTermTotal / longTermCrossCheck）", "useD7LongTerm / D7TabLongTerm"),
            ("处置结论统计", "按处置结论分组计数（应确认收入/应退回/正常挂账等）", "计算",
             "处置结论汇总与下游底稿联动提示（disposalSummary / disposalHints）", "useD7LongTerm / D7TabLongTerm"),
        ],
        # D7-6 关联方检查
        "D7-6": [
            ("关联方期末余额", "期初 + 贷方发生 − 借方发生", "计算",
             "贷方科目关联方期末余额（calcCreditEndBalance）", "useD7FormulaEngine"),
        ],
        # D7-7 凭证检查 / 期后结转
        "D7-7": [
            ("期后结转贷方合计", "Σ D7-7 期后结转贷方金额", "取数",
             "供 D7-2 期后结转勾稽（voucherPostTransferTotal）", "useD7CrossSheet"),
        ],
        # 附注披露
        "附注上市": [
            ("附注披露金额", "取自 D7-1 审定表（按性质各行 + 合同负债合计）", "取数",
             "附注取审定数（adjudicationForDisclosure）", "useD7CrossSheet"),
        ],
        "附注国企": [
            ("附注披露金额", "取自 D7-1 审定表（按性质各行 + 合同负债合计）", "取数",
             "附注取审定数（adjudicationForDisclosure）", "useD7CrossSheet"),
        ],
    },
}

# D2 无计算的表（守卫会证伪：其页面闭包不得引用 D2 共享计算模块的导出函数）
D2_NO_COMPUTATION_SHEETS: dict[str, str] = {
    "D2A": "审计程序表：只记录程序执行状态与结论",
}

# 与另一张表共用同一组条目的表（守卫按此认定覆盖）
D2_SHARED_SHEETS: dict[str, str] = {"附注国企": "附注上市"}

# D1 目录在独立模块维护（spec d1-formula-management-and-save-integrity-closure）
CATALOG["D1"] = D1_CATALOG

#: D3 里没有数值计算的表 → 理由（守卫 test_d3_surfaced_catalog_parity 会证伪：
#: 其页面闭包不得引用 D3 共享计算模块的导出函数）
D3_NO_COMPUTATION_SHEETS: dict[str, str] = {
    "D3A": "实质性程序表：只记录程序执行状态与结论，无金额计算",
}

#: 与另一张表共用同一组条目的表（守卫按此认定覆盖）
D3_SHARED_SHEETS: dict[str, str] = {"附注国企": "附注上市"}

# ── D4 ───────────────────────────────────────────────────────────────────────
D4_NO_COMPUTATION_SHEETS: dict[str, str] = {
    "D4A": "审计程序表：只记录程序执行状态与结论",
    "D4-6": "重要指标分析：后端 d4_analysis_follow 自动写种子，页面只展示",
    "D4-13": "ERP 系统核对：逐行核对记录，无聚合公式",
    "D4-20": "销售退货检查：检查记录，无聚合公式",
    "D4-22A": "IPO 审计程序表：只记录程序执行状态与结论",
    "D4-22": "IPO 重要指标分析：展示表，无独立公式",
    "D4-24": "第三方回款检查：检查记录，无聚合公式",
    "D4-25": "经销商检查：检查记录，无聚合公式",
    "D4-26": "境外销售收入检查：检查记录，无聚合公式",
    "D4-27": "未披露关联方识别：识别记录，无聚合公式",
    "D4-28": "客户信息核查清单：清单类，无聚合公式",
    "D4-31T": "访谈记录模板：示例模板，无数据",
}
D4_SHARED_SHEETS: dict[str, str] = {"附注国企": "附注上市"}

# ── D5 ───────────────────────────────────────────────────────────────────────
D5_NO_COMPUTATION_SHEETS: dict[str, str] = {
    "D5A": "审计程序表：只记录程序执行状态与结论",
}
D5_SHARED_SHEETS: dict[str, str] = {"附注国企": "附注上市"}

# ── D6 ───────────────────────────────────────────────────────────────────────
D6_NO_COMPUTATION_SHEETS: dict[str, str] = {
    "D6A": "实质性程序表：只记录程序执行状态与结论",
    "D6-7": "减值准备会计政策检查：问卷式段落评价，无数值公式",
}
D6_SHARED_SHEETS: dict[str, str] = {"附注国企": "附注上市"}

# ── D7 ───────────────────────────────────────────────────────────────────────
D7_NO_COMPUTATION_SHEETS: dict[str, str] = {
    "D7A": "审计程序表：只记录程序执行状态与结论",
}
D7_SHARED_SHEETS: dict[str, str] = {"附注国企": "附注上市"}

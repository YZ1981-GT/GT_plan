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

SheetFormula = tuple[str, str, str, str, str]  # (项目名, 公式, 分类, 说明, 来源)

CATALOG: dict[str, dict[str, list[SheetFormula]]] = {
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
             "原「从 D5-3 调整汇总回写 D5-1」的前端逻辑已删——D5-3 只是人工汇总记录，再计会与明细带入双计",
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
             "统一刷新时由后端带入明细行（d6_linkage_parts），审定表随明细聚合；原「从 D6-4 调整汇总回写」的前端逻辑已删——D6-4 只是汇总，再计会重复",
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
            ("按组合明细（期末段）", "D6-8 账龄组合各段审定余额 / 应计提 / 损失率 → 披露键 D6-note-listed-section4-groups",
             "取数", "公式推送规则 D6.disc.listed.groups 写入期末段；上年段手录不碰；用户改过期末段的不覆盖；国企模板不写",
             "公式推送（d6_disclosure）"),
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
            ("变动率", "期初=0 且 审定=0 → 空；期初=0 且 审定>0 → 1；期初=0 且 审定<0 → 'N/A'；其他 → 变动额 ÷ 期初审定", "计算",
             "模板 D7-1 K 列口径（calcTemplateChangeRate）；|变动率|>30% 高亮（isChangeRateExceeding）",
             "templateChangeRate"),
            ("按性质从 D7-2 聚合", "按款项性质 SUM(D7-2 期末审定/期初审定)", "取数",
             "按性质分类区块取数（aggregateByNature / natureAggregation）", "useD7CrossSheet"),
            ("按账龄从 D7-2 聚合", "按项目账龄段 SUM(D7-2 审定账龄)", "取数",
             "按账龄分类区块取数（aggregateAgingByKeys，segment-driven）", "useD7CrossSheet"),
            ("调整取自 D7-2 明细", "各性质 / 账龄区块的 AJE / RJE = 同组 D7-2 明细行 AJE / RJE 之和", "取数",
             "已审批 2205 调整由后端统一刷新带入 D7-2 明细（linkage_d7），审定表随明细聚合；"
             "原「D7-3 调整汇总按借贷方向双分组回写」已删——把借贷方向当成调整类型，且与明细带入双计",
             "formula_hub/linkage_d7"),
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
             "调整分录借贷平衡（只汇总，不再回写 D7-1）", "D7-3 调整分录"),
        ],
        # D7-4 分析
        "D7-4": [
            ("Top10 债务人排序", "按期末审定金额降序取前 10", "计算",
             "Top N 排序（topNByField）", "useD7FormulaEngine"),
            ("变动率", "期初=0 且 期末=0 → 空；期初=0 → 'N/A'；其他 → (期末 − 期初) ÷ 期初", "计算",
             "分析表逐行变动率（calcChangeRate）", "useD7Analysis"),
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

from app.routers.wp_surfaced_d_catalog_d2d4 import (  # noqa: E402 —— 伴生模块（行数门禁拆分）
    D4_SECTION,
)

CATALOG.update({"D4": D4_SECTION})

# D2 不在本目录：公式中心读元数据生成物 formula_meta/d2.json（spec formula-center-generalization-and-coverage
# 任务 15.1）。只保留 D2_SHARED_SHEETS 供实例服务读（formula_subjects.SUBJECTS["D2"]）；「无计算」登记
# D2_NO_COMPUTATION 只给守卫用，已迁入 tests/formula_management/test_d2_surfaced_catalog_parity.py（任务 15.2）

# 与另一张表共用同一组条目的表（守卫按此认定覆盖）
D2_SHARED_SHEETS: dict[str, str] = {"附注国企": "附注上市"}

# D1 不在本目录：公式中心读元数据生成物 formula_meta/d1.json（spec d1-formula-center-instance-driven 任务 9）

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

# ── D0 函证（豁免声明，观察项 O1 落地，2026-12-12） ─────────────────────────
#: 🔴 D0 家族（函证循环，9 个编码 D0/D0-1~D0-8）**整体不入公式目录**，与 D1~D7 的
#: 「无计算表登记」不同——这不是单表豁免，而是**架构分工声明**：
#:
#: * D0 全部走 ``confirmation-*`` 组件族（wp_code_overrides.json 实查：D0-1=confirmation-summary、
#:   D0-2=confirmation-entity-verify、D0-3=confirmation-followup、D0-4=confirmation-diff-reconcile、
#:   D0-4b=confirmation-diff-checklist、D0-5=confirmation-alternative-d05、
#:   D0-6=confirmation-alternative-d06、D0-7=confirmation-reliability、D0-8=confirmation-fraud-risk）；
#: * 业务数据存 ``working_paper.parsed_data.html_data``（confirmation-v1 格式），**checklist_responses
#:   为空** ⇒ 本模块 :mod:`checklist_value_sources` 与 linkage 链路对 D0 无可用行 JSON；
#: * 函证域的自有计算（F0 矩阵汇总、替代程序双算、回函率、差异调节）在 confirmation 组件族内部
#:   现算，不经公式目录/公式管理链路——补目录需要先为函证域建独立的 catalog 形态，超出本文件
#:   「D 循环审定表/检查表」范畴。
#:
#: 守卫（test_d0_surfaced_catalog_exemption）证伪两条：①声明里列的 componentType 必须与
#: wp_code_overrides.json 实际一致（函证域改组件族时此处必须跟着改）；②声明里列的编码不得
#: 出现在 D1~D7 任何目录键或 CYCLE_SHEET_FORMULAS 里（防将来误挂）。
D0_CONFIRMATION_EXEMPTION: dict[str, str] = {
    "D0-1": "confirmation-summary",
    "D0-2": "confirmation-entity-verify",
    "D0-3": "confirmation-followup",
    "D0-4": "confirmation-diff-reconcile",
    "D0-4b": "confirmation-diff-checklist",
    "D0-5": "confirmation-alternative-d05",
    "D0-6": "confirmation-alternative-d06",
    "D0-7": "confirmation-reliability",
    "D0-8": "confirmation-fraud-risk",
}
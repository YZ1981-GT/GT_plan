"""D1 应收票据底稿公式 surfacing 目录（只读，与前端 D1 页面实际执行的计算逐条同源）。

spec: d1-formula-management-and-save-integrity-closure R1

每条 ``(项目名, 公式, 分类, 说明, 来源)``：说明里出现的驼峰标识符（如 ``calcDiscountInterest``）
必须是该表页面实际调用的函数 / computed；带算法常数的函数在
``tests/formula_management/test_d1_surfaced_catalog_parity.py::FORMULA_PIN`` 里钉住，
与函数 JSDoc 同字。页面改公式而目录没跟着改 ⇒ 守卫打红。

没有数值计算的表登记在 :data:`D1_NO_COMPUTATION_SHEETS`（守卫会证伪）。
"""
from __future__ import annotations

SheetFormula = tuple[str, str, str, str, str]  # (项目名, 公式, 分类, 说明, 来源)

#: 没有数值计算的表 → 理由（守卫：其页面代码不得引用 D1 共享计算模块的导出函数）
D1_NO_COMPUTATION_SHEETS: dict[str, str] = {
    "D1A": "审计程序表：只记录程序执行状态与结论",
    "D1-14": "坏账准备会计政策检查：只有勾选与文字说明，唯一的 computed 用于控制明细是否展开",
}

D1_CATALOG: dict[str, list[SheetFormula]] = {
    # ── D1-1 审定表（原值 / 坏账准备 / 净值 三区块）────────────────────────────
    "D1-1": [
        ("从 D1-2 带入原值", "各票据种类：期末未审 = D1-2 期初未审 + 本期增加 − 本期减少；按种类逐行带入（逐格可人工覆盖）", "取数",
         "原值区块取自 D1-2 按类别明细（readD1CategoryAmounts，经 readD1AdjudicationTotals 合并）", "d1AdjudicationModel"),
        ("从 D1-4 带入坏账准备", "各票据种类：取 D1-4「按票据种类小计」（明细行按票据种类求和）；D1-4 无明细时保留手工值", "取数",
         "坏账区块取自 D1-4（readD1BadDebtByNoteType）", "d1AdjudicationModel"),
        ("审定数", "未审数 + 账项调整(AJE) + 重分类调整(RJE)（期初、期末分别计算）", "计算",
         "各行审定金额（readD1AdjudicationTotals）", "d1AdjudicationModel"),
        ("应收票据净值", "原值 − 坏账准备（逐列，不可手工）", "计算",
         "第三区块逐行净值（readD1AdjudicationTotals）", "d1AdjudicationModel"),
        ("区块小计", "Σ 区块内各票据种类行（各列分别求和）", "计算",
         "原值 / 坏账 / 净值各区块小计（calcSubtotal）", "useD1Adjudication"),
        ("变动额", "期末审定数 − 期初审定数", "计算", "本期较期初变动额", "useD1Adjudication"),
        ("变动率", "期初=0 且 审定=0 → 空；期初=0 且 审定>0 → 1；期初=0 且 审定<0 → 'N/A'；其他 → 变动额 ÷ 期初审定数",
         "计算", "模板 D1-1 K 列同式（calcChangeRate）；|变动率| > 30% 红色高亮（isChangeRateExceeding）", "useD1FormulaEngine"),
        ("原值小计 ↔ D1-2 合计", "审定表原值小计期末未审 − D1-2 合计期末未审", "logic_check",
         "上游勾稽提示（crossCheckRows，readD1CategoryTotal）", "useD1Adjudication"),
        ("坏账小计 ↔ D1-4 合计", "审定表坏账小计期末未审 − D1-4 合计期末未审", "logic_check",
         "上游勾稽提示（crossCheckRows，readD1BadDebtTotal）", "useD1Adjudication"),
        ("试算平衡表数核对（期末）", "净值小计期末审定数 − 试算平衡表数（期末）；试算平衡表数 = TB('1121','期末余额') − TB('1231-01','期末余额')（净额）",
         "logic_check", "模板 I20 = I18 − I19（trialBalanceDiff）；试算平衡表数由公式推送规则 D1.adj_tb_amount 写入", "useD1Adjudication"),
        ("试算平衡表数核对（期初）", "净值小计期初审定数 − 试算平衡表数（期初）；试算平衡表数 = TB('1121','年初余额') − TB('1231-01','年初余额')（净额）",
         "logic_check", "模板 E20 = E18 − E19（trialBalanceDiffPrior）；试算平衡表数由公式推送规则 D1.adj_tb_amount_prior 写入",
         "useD1Adjudication"),
    ],
    # ── D1-2 原值明细表（按类别）────────────────────────────────────────────────
    "D1-2": [
        ("期初审定数", "期初未审 + 期初 AJE + 期初 RJE", "计算", "各类别期初审定（calcAuditedAmount）", "useD1DetailCategory"),
        ("期末未审数", "期初未审 + 本期增加 − 本期减少", "计算", "模板 H = B + F − G（calcCurrentUnadjusted）", "useD1DetailCategory"),
        ("期末审定数", "期末未审 + AJE + RJE", "计算", "各类别期末审定（calcAuditedAmount）", "useD1DetailCategory"),
        ("合计", "Σ 各类别行（各列分别求和）", "计算", "合计行（calcSubtotal）", "useD1DetailCategory"),
    ],
    # ── D1-3 原值明细表（按客户）────────────────────────────────────────────────
    "D1-3": [
        ("期初审定数", "期初未审 + 期初 AJE + 期初 RJE", "计算", "各客户期初审定（calcAuditedAmount）", "useD1DetailCustomer"),
        ("期末余额", "期初未审 + 本期增加 − 本期减少", "计算", "各客户期末余额（recalcRow）", "useD1DetailCustomer"),
        ("期末未审数", "期末余额 + 重分类", "计算", "各客户期末未审（recalcRow）", "useD1DetailCustomer"),
        ("期末审定数", "期末未审 + AJE + RJE", "计算", "各客户期末审定（calcAuditedAmount）", "useD1DetailCustomer"),
        ("小计", "Σ 各客户行（筛选时只合计筛出的行）", "计算", "小计行（calcSubtotal）", "useD1DetailCustomer"),
        ("D1-3 合计 ↔ D1-2 合计", "期初审定、期末审定：D1-3 全部行合计 − D1-2 合计，按分取整，差额 ≤ 0.005 为一致", "logic_check",
         "按客户与按类别两张明细表核对（d1CustomerVsCategoryChecks）", "d1DetailCrossChecks"),
    ],
    # ── D1-4 坏账准备明细表 ─────────────────────────────────────────────────────
    "D1-4": [
        ("期初审定数", "期初未审 + 期初 AJE + 期初 RJE", "计算", "各行期初审定（calcAuditedAmount）", "useD1BadDebt"),
        ("期末未审数", "期初未审 + 本期计提 + 其他增加 − 本期转回 − 本期核销 − 其他减少（含收回）", "计算",
         "模板 K = B + SUM(F:G) − SUM(H:J)，起点是期初未审（calcBadDebtEndBalance）", "useD1BadDebt"),
        ("期末审定数", "期末未审 + AJE + RJE", "计算", "各行期末审定（calcAuditedAmount）", "useD1BadDebt"),
        ("小计", "Σ 按单项计提行 + 按组合计提行（各列分别求和）", "计算", "主表合计（calcSubtotal）", "useD1BadDebt"),
        ("按票据种类小计", "明细行按票据种类逐列求和；票据种类取：明细行选择 > 行名写明 > D1-2 只有一种有余额的票据", "计算",
         "模板 R23 / R24 改为推导（deriveD1NoteTypeRows）；认不出种类的行单独报出", "d1AdjudicationModel"),
        ("按票据种类合计 ↔ 本表合计", "按票据种类合计期初 / 期末未审 − 本表小计期初 / 期末未审，差额 ≤ 0.01 为一致", "logic_check",
         "模板 R22 = R23 + R24（noteTypeCheck）", "useD1BadDebt"),
        ("与 D1-15 ECL 测算差异", "D1-15 ECL 应计提合计 − 本表小计期末审定数；D1-15 未测算时不提示", "logic_check",
         "差异为正表示少提（eclDifference，eclWarning）", "useD1BadDebt"),
        ("本期净计提（推送 G14）", "本表小计本期计提 − |本期转回|", "计算", "计入信用减值损失（calcSourceEclProfitLoss）", "useD1BadDebt"),
    ],
    # ── D1-5 调整分录汇总 ───────────────────────────────────────────────────────
    "D1-5": [
        ("借方合计 / 贷方合计", "Σ 借方金额；Σ 贷方金额", "计算", "调整分录合计（debitTotal，creditTotal）", "useD1Adjustment"),
        ("借贷平衡校验", "|借方合计 − 贷方合计| < 0.005", "logic_check", "借贷平衡（isBalanced）", "useD1Adjustment"),
        ("账项调整合计 / 报表调整合计", "按类别分别 Σ max(借方金额, 贷方金额)", "计算", "（ajeTotal，rjeTotal）", "useD1Adjustment"),
    ],
    # ── D1-6 业务模式分析 ───────────────────────────────────────────────────────
    "D1-6": [
        ("业务模式判定", "四问都未答 → 未判断；Q1=是 ∧ Q2=否 → 收取合同现金流量和出售；Q1=是 ∧ Q2=是 → 其他业务模式；"
         "Q3=是 ∧ Q4≠是 → 收取合同现金流量和出售；Q4=是 → 其他业务模式；其余 → 以收取合同现金流量为目标",
         "logic_check", "模板 B21 嵌套 IF（determineBusinessMode）；Q1 / Q2 为现在、Q3 / Q4 为未来预期", "useD1BusinessMode"),
        ("列报项目判定", "收取合同现金流量和出售金融资产 → 应收款项融资；收取合同现金流量为目标 → 应收票据；"
         "其他业务模式 → 以公允价值计量且其变动计入当期损益的金融资产", "logic_check",
         "业务模式 → 列报科目（determineReportItem）", "useD1BusinessMode"),
    ],
    # ── D1-7 应收票据备查簿核对 ─────────────────────────────────────────────────
    "D1-7": [
        ("年初余额（Q 列）", "收到票据日期不为空 ∧ YEAR(收到票据日期) < YEAR(截止日期) → 票据金额，否则 0", "计算",
         "截止年之前收到的都算年初持有（calcMemoOpeningBalance）", "useD1MemoReconciliation"),
        ("本期收到（R 列）", "票据金额 − 年初余额", "计算", "（calcMemoCurrentReceived）", "useD1MemoReconciliation"),
        ("本期背书 / 到期承兑 / 贴现（S / T / U 列）", "票据状态 = 背书 / 到期承兑 / 贴现 → 票据金额，否则 0", "计算",
         "状态取模板下拉值，旧值先归一（calcMemoStatusMovements，normalizeMemoStatus）", "useD1MemoReconciliation"),
        ("年末持有票据余额（V 列）", "年初余额 + 本期收到 − 本期背书 − 本期到期承兑 − 本期贴现", "计算",
         "（calcMemoEndingBalance）", "useD1MemoReconciliation"),
        ("期末未到期背书或贴现金额（W 列）", "IF(到期日 < 截止日期, 0, IF(流转日期 < 到期日, 本期背书 + 本期贴现, 0))", "计算",
         "空白日期按 0 比较（calcUnexpiredEndorsedDiscounted）", "useD1MemoReconciliation"),
        ("备查簿与明细账核对", "备查簿：期初 = Σ 年初余额，本期增加 = Σ 本期收到，本期减少 = Σ（背书 + 到期承兑 + 贴现）；"
         "明细账取 D1-2 期初未审 / 本期增加 / 本期减少；差异 = 备查簿 − 明细账，按分判断", "logic_check",
         "模板 A28:E31（reconciliationRows，detailLedgerRow，hasDifference）", "useD1MemoReconciliation"),
        ("未到期背书贴现 ↔ 是否终止确认", "Σ 期末未到期背书或贴现金额 − 终止确认合计 − 未终止确认合计（非 0 说明有票据未判断）",
         "logic_check", "模板 H34（unexpiredCheckDiff）", "useD1MemoReconciliation"),
        ("终止确认建议", "状态为贴现 / 背书：商业承兑 → 否；承兑人属 6 家大型银行 + 9 家上市股份制银行 → 是；其余 → 否", "logic_check",
         "默认建议，可改（suggestDerecognized）", "useD1MemoReconciliation"),
        ("信用评级建议", "商业承兑 → 其他；高信用银行承兑 → AA；其余 → A", "logic_check",
         "默认建议，可改（suggestCreditRating）", "useD1MemoReconciliation"),
    ],
    # ── D1-8 贴现、背书未到期明细 ───────────────────────────────────────────────
    "D1-8": [
        ("贴现区合计 / 背书区合计", "Σ 各数值列", "计算", "（discountTotal，endorseTotal）", "useD1EndorsementDetail"),
        ("已贴现未终止确认合计", "Σ 贴现区中「是否终止确认」≠ 是 的汇票金额", "计算",
         "仍列示应收票据，与 D5 应收款项融资勾稽（discountNotDerecognizedTotal）", "useD1CrossSheet"),
        ("已背书转让未到期合计", "Σ 背书区汇票金额", "计算", "表外披露口径（endorsedTransferTotal）", "useD1CrossSheet"),
    ],
    # ── D1-9 贴息检查 ───────────────────────────────────────────────────────────
    "D1-9": [
        ("贴息天数", "到期日 − 贴现日（自然天数）；任一日期为空 → 0；贴现日晚于到期日 → 负数", "计算",
         "模板 H = F − G（calcDiscountDays）", "useD1InterestCheck"),
        ("应计贴现利息", "票面金额 × 贴现率 × 贴息天数 ÷ 365", "计算", "模板 J = I / 365 × H × B（calcDiscountInterest）", "useD1InterestCheck"),
        ("贴息差异", "应计贴现利息 − 账面贴现利息", "logic_check", "差异 ≠ 0 高亮（calcInterestDifference）", "useD1InterestCheck"),
        ("合计与差异统计", "Σ 票面金额、应计利息、账面利息、差异；差异 ≠ 0 的笔数；最大单笔 |差异|", "计算",
         "（totalDifference，differenceCount，maxDifference）", "useD1InterestCheck"),
    ],
    # ── D1-10 应收票据监盘 ──────────────────────────────────────────────────────
    "D1-10": [
        ("监盘金额合计", "Σ 金额", "计算", "模板 H21（sumAmount）", "useD1InventoryCount"),
        ("账面余额", "D1-1 原值期末审定合计", "取数", "（bookBalance）", "useD1InventoryCount"),
        ("监盘差异", "监盘金额合计 − 账面余额；≠ 0 提示", "logic_check", "（differenceAmount，hasDifference）", "useD1InventoryCount"),
    ],
    # ── D1-11 关联方关系及交易检查 ──────────────────────────────────────────────
    "D1-11": [
        ("期末余额", "期初余额 + 借方发生额 − 贷方发生额", "计算", "模板 F = C + D − E（computeClosingBalance）", "useD1RelatedPartyCheck"),
        ("账面价值", "期末余额 − 坏账准备", "计算", "模板 H = F − G（computeBookValue）", "useD1RelatedPartyCheck"),
        ("合计", "Σ 期初余额 / 借方 / 贷方 / 期末余额 / 坏账准备 / 账面价值 / 期后已兑现", "计算", "（summaryRow）", "useD1RelatedPartyCheck"),
        ("与审定表核对", "合计期末余额 − D1-1 原值期末审定合计", "logic_check", "（reconDifference）", "useD1RelatedPartyCheck"),
    ],
    # ── D1-12 应收票据质押检查 ──────────────────────────────────────────────────
    "D1-12": [
        ("票据金额合计 / 质押金额合计", "Σ 票据金额；Σ 质押金额", "计算", "模板 H18 / J18（sumNoteAmount，sumPledgeAmount）", "useD1PledgeCheck"),
        ("质押比例", "质押金额合计 ÷ D1-1 净值期末审定合计；净值为 0 或无数据 → N/A", "计算",
         "（computePledgeRatio）", "useD1PledgeCheck"),
        ("质押比例预警", "质押比例 > 0.5（50%）", "logic_check", "（isPledgeWarning）", "useD1PledgeCheck"),
        ("质押票据 ↔ D1-7 备查簿", "本表票据金额合计 − D1-7「是否质押 = 是」的票据金额合计，按分取整，差额 ≤ 0.005 为一致", "logic_check",
         "（d1PledgeVsMemoCheck）", "d1DetailCrossChecks"),
    ],
    # ── D1-13 应收票据检查表 ────────────────────────────────────────────────────
    "D1-13": [
        ("已核对笔数 / 金额", "存在性、准确性、记录恰当性任一已填且 ≠ 不适用 的行数 / Σ 金额", "计算",
         "（checkedCount，checkedAmountTotal）", "useD1SamplingVouching"),
        ("例外占比", "例外金额 ÷ 已核对金额（已核对金额 = 0 → 0）；存在性例外 = 未核实，准确性例外 = 金额不一致，记录恰当性例外 = 不恰当",
         "计算", "（exceptionSummary，computeExceptionRate）", "useD1SamplingVouching"),
        ("超可容忍误差", "任一例外占比 > 可容忍误差率", "logic_check", "（hasExceedingException）", "useD1SamplingVouching"),
        ("检查比例", "检查金额 ÷ D1-2 账面金额（借方 = 本期增加、贷方 = 本期减少、期末 = 期末审定），保留 4 位；账面 = 0 → 空",
         "计算", "模板 R48~R50（d1InspectionRatios）", "d1DetailCrossChecks"),
    ],
    # ── D1-15 坏账准备测试表（ECL）──────────────────────────────────────────────
    "D1-15": [
        ("应计提", "余额 × 损失率", "计算", "模板 D = B × C（calculateShouldProvision）", "useD1EclCalc"),
        ("差异", "应计提 − 期末坏账准备账面余额", "logic_check", "模板 ⑤ = ③ − ④，正值表示少提（calculateDifference）", "useD1EclCalc"),
        ("合计", "组合合计 + 单项合计（逐列）", "计算", "（calculateSumRow，calculateGrandTotal）", "useD1EclCalc"),
        ("超重要性", "重要性 > 0 ∧ |差异合计| > 重要性", "logic_check", "（checkExceedsMateriality）", "useD1EclCalc"),
        ("ECL 应计提 ↔ D1-4 坏账准备", "ECL 应计提合计 − D1-4 小计期末审定；ECL 已测算且 |差异| > 1 时在其他表顶部提示", "logic_check",
         "（eclVsBadDebtDiff）", "useD1CrossSheet"),
        ("从 D1-4 取数", "按名称匹配 D1-4 行，取期末审定（期初未审 + 本期计提 + 其他增加 − 本期转回 − 本期核销 − 其他减少（含收回）"
         " + 账项调整 + 重分类）填入 ④",
         "取数", "D1-4 只存录入列，期末审定按同口径现算（pullFromD1_4，calcBadDebtEndBalance，calcAuditedAmount）", "useD1EclCalc"),
        ("④ 合计 ↔ D1-4 期末审定", "④期末坏账准备账面余额合计 − D1-4 期末审定合计；|差异| > 0.005 时在取数按钮旁提示", "logic_check",
         "④ 只在取数时预填，D1-4 再改不会跟着变（d1_4ProvisionCheck，readD1BadDebtTotal）", "useD1EclCalc"),
    ],
    # ── D1-16 坏账准备转回、核销检查 ────────────────────────────────────────────
    "D1-16": [
        ("转回合计 / 原计提合计 / 核销合计", "Σ 转回金额；Σ 原计提金额；Σ 核销金额", "计算",
         "（reversalTotalE，reversalTotalF，writeoffTotalC）", "useD1WriteoffCheck"),
        ("转回差异", "本表转回合计 − D1-4 本期转回与收回合计", "logic_check", "（reversalDiff，readD1BadDebtChangeTotals）", "useD1WriteoffCheck"),
        ("核销差异", "本表核销合计 − D1-4 本期核销合计", "logic_check", "（writeoffDiff）", "useD1WriteoffCheck"),
        ("转回超原计提", "转回金额 > 0 ∧ 转回金额 > 原计提金额（逐行）", "logic_check", "（isReversalExceedsProvision）", "useD1WriteoffCheck"),
        ("核销超本期计提", "ECL 本期计提 > 0 ∧ 核销合计 > ECL 本期计提", "logic_check", "（isWriteoffExceedsProvision）", "useD1WriteoffCheck"),
    ],
}

#: 附注两版计算口径一致，上市 / 国企只差「哪些表存在」与期初列名
_DISCLOSURE: list[SheetFormula] = [
    ("①分类总表", "期末余额 = D1-1 原值期末审定；坏账准备 = D1-1 坏账期末审定；账面价值 = 余额 − 坏账（期初同理）；D1-1 无数据时用导入行",
     "取数", "（categorySummaryRows，readD1AdjudicationTotals）", "useD1Disclosure"),
    ("②按计提方法分类派生列", "比例 = 行余额 ÷ 合计余额；预期信用损失率 = 坏账准备 ÷ 账面余额；账面价值 = 账面余额 − 坏账准备（读时推导）",
     "计算", "F4-25 / F4-12 / F4-11（deriveClassRows）；聚合行按聚合后金额重算（ratioOf）", "useD1Disclosure"),
    ("⑤坏账准备变动表期末", "期初 + 计提 − 收回或转回 − 核销 − 转销 − 其他变动（「其他」为减项，与 D1-4 相反）", "计算",
     "源模板上市 B100 / 国企 G48（calcDisclosureBadDebtEnd）", "useD1Disclosure"),
    ("⑥⑦⑧ 合计", "质押、背书或贴现（终止 / 未终止确认）、转应收账款各列 Σ", "计算", "（calcSubtotal）", "useD1Disclosure"),
    ("披露表内部勾稽", "F4-3 明细和 = 合计；F4-3a / F4-11 余额 − 坏账 = 账面价值；F4-8~10 ①合计 = ②合计；F4-12 损失率；F4-25 合计比例 100%；"
     "F4-4 / F4-5 ②单项 / 组合行 = ③ / ④ 小计；F4-6 ①期末坏账 = ⑤期末合计；F4-7 ⑤逐行平衡；F4-20~23 明细和 = 合计；"
     "F4-24 ⑨核销总额 = ⑤本期核销", "logic_check", "两侧按 2 位四舍五入比较（runD1DisclosureChecks）", "d1DisclosureConsistency"),
]
#: 两版附注在坐标目录里都没有独立节点，按既有规则归到审定表 D1-1 节点显示 ⇒ 只登记一份，避免同一组公式重复出现
D1_CATALOG["附注上市"] = [(f"附注（上市 / 国企）· {name}", *rest) for name, *rest in _DISCLOSURE]

#: 与另一张表共用同一组条目的表（守卫按此认定覆盖）
D1_SHARED_SHEETS: dict[str, str] = {"附注国企": "附注上市"}

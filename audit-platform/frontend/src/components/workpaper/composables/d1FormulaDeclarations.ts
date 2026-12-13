/**
 * d1FormulaDeclarations — D1 公式元数据声明（只有注释，没有可执行代码）
 *
 * 承载两类公式的标签（spec d1-formula-center-instance-driven R2.3）：
 * - composable 内部的 computed / 内部函数（没有模块级导出，注释挂不到声明上）；
 * - 跨表勾稽、纯取数类条目，以及执行位置不在 D1 扫描范围内的函数。
 *
 * 标签语法同函数旁的 JSDoc，见 backend/scripts/gen/gen_d1_formula_meta.py。
 * 这里每条都显式写 @symbol（页面上实际计算的标识符）与 @owner（执行这条公式的模块）。
 * 改了对应 computed 的算式，要同步改这里的 @formula，并重跑
 * `python backend/scripts/gen/gen_d1_formula_meta.py --write`。
 */
export const D1_FORMULA_DECLARATIONS = true

// ─── D1-1 ────────────────────────────────────────────────────────

/**
 * useD1Adjudication 内 buildRow（行级派生列 change）
 *
 * @formula 期末审定数 − 期初审定数
 * @name 变动额
 * @category 计算
 * @sheet D1-1
 * @id d1-1.change-amount
 * @order 60
 * @source 本期较期初变动额
 * @owner useD1Adjudication
 * @symbol buildRow
 */

/**
 * useD1Adjudication 内 computed
 *
 * @formula 审定表原值小计期末未审 − D1-2 合计期末未审
 * @name 原值小计 ↔ D1-2 合计
 * @category logic_check
 * @sheet D1-1
 * @id d1-1.gross-vs-d1-2
 * @order 80
 * @source 上游勾稽提示（crossCheckRows，readD1CategoryTotal）
 * @owner useD1Adjudication
 * @symbol crossCheckRows
 */

/**
 * useD1Adjudication 内 computed
 *
 * @formula 审定表坏账小计期末未审 − D1-4 合计期末未审
 * @name 坏账小计 ↔ D1-4 合计
 * @category logic_check
 * @sheet D1-1
 * @id d1-1.bad-debt-vs-d1-4
 * @order 90
 * @source 上游勾稽提示（crossCheckRows，readD1BadDebtTotal）
 * @owner useD1Adjudication
 * @symbol crossCheckRows
 */

/**
 * useD1Adjudication 内 computed
 *
 * @formula 净值小计期末审定数 − 试算平衡表数（期末）；试算平衡表数 = TB('1121','期末余额') −
 *   TB('1231-01','期末余额')（净额）
 * @name 试算平衡表数核对（期末）
 * @category logic_check
 * @sheet D1-1
 * @id d1-1.tb-check-current
 * @order 100
 * @template I20 = I18 − I19
 * @source 模板 I20 = I18 − I19（trialBalanceDiff）；试算平衡表数由公式推送规则 D1.adj_tb_amount 写入
 * @owner useD1Adjudication
 * @symbol trialBalanceDiff
 */

/**
 * useD1Adjudication 内 computed
 *
 * @formula 净值小计期初审定数 − 试算平衡表数（期初）；试算平衡表数 = TB('1121','年初余额') −
 *   TB('1231-01','年初余额')（净额）
 * @name 试算平衡表数核对（期初）
 * @category logic_check
 * @sheet D1-1
 * @id d1-1.tb-check-prior
 * @order 110
 * @template E20 = E18 − E19
 * @source 模板 E20 = E18 − E19（trialBalanceDiffPrior）；试算平衡表数由公式推送规则 D1.adj_tb_amount_prior
 *   写入
 * @owner useD1Adjudication
 * @symbol trialBalanceDiffPrior
 */

// ─── D1-4 ────────────────────────────────────────────────────────

/**
 * useD1BadDebt 内 computed
 *
 * @formula 按票据种类合计期初 / 期末未审 − 本表小计期初 / 期末未审，差额 ≤ 0.01 为一致
 * @name 按票据种类合计 ↔ 本表合计
 * @category logic_check
 * @sheet D1-4
 * @id d1-4.note-type-check
 * @order 60
 * @template R22 = R23 + R24
 * @source 模板 R22 = R23 + R24（noteTypeCheck）
 * @owner useD1BadDebt
 * @symbol noteTypeCheck
 */

/**
 * useD1BadDebt 内 computed
 *
 * @formula D1-15 ECL 应计提合计 − 本表小计期末审定数；D1-15 未测算时不提示
 * @name 与 D1-15 ECL 测算差异
 * @category logic_check
 * @sheet D1-4
 * @id d1-4.ecl-difference
 * @order 70
 * @source 差异为正表示少提（eclDifference，eclWarning）
 * @owner useD1BadDebt
 * @symbol eclDifference
 */

/**
 * gCycleSourceEcl.ts（G 循环共用，不在 D1 扫描范围）
 *
 * @formula 本表小计本期计提 − |本期转回|
 * @name 本期净计提（推送 G14）
 * @category 计算
 * @sheet D1-4
 * @id d1-4.net-provision
 * @order 80
 * @source 计入信用减值损失（calcSourceEclProfitLoss）
 * @owner useD1BadDebt
 * @symbol calcSourceEclProfitLoss
 */

// ─── D1-5 ────────────────────────────────────────────────────────

/**
 * useD1Adjustment 内 computed
 *
 * @formula Σ 借方金额；Σ 贷方金额
 * @name 借方合计 / 贷方合计
 * @category 计算
 * @sheet D1-5
 * @id d1-5.debit-credit-total
 * @order 10
 * @source 调整分录合计（debitTotal，creditTotal）
 * @owner useD1Adjustment
 * @symbol debitTotal
 */

/**
 * useD1Adjustment 内 computed
 *
 * @formula |借方合计 − 贷方合计| < 0.005
 * @name 借贷平衡校验
 * @category logic_check
 * @sheet D1-5
 * @id d1-5.balance-check
 * @order 20
 * @source 借贷平衡（isBalanced）
 * @owner useD1Adjustment
 * @symbol isBalanced
 */

/**
 * useD1Adjustment 内 computed
 *
 * @formula 按类别分别 Σ max(借方金额, 贷方金额)
 * @name 账项调整合计 / 报表调整合计
 * @category 计算
 * @sheet D1-5
 * @id d1-5.aje-rje-total
 * @order 30
 * @source （ajeTotal，rjeTotal）
 * @owner useD1Adjustment
 * @symbol ajeTotal
 */

// ─── D1-7 ────────────────────────────────────────────────────────

/**
 * useD1MemoReconciliation 内 computed
 *
 * @formula 备查簿：期初 = Σ 年初余额，本期增加 = Σ 本期收到，本期减少 = Σ（背书 + 到期承兑 + 贴现）；明细账取
 *   D1-2 期初未审 / 本期增加 / 本期减少；差异 = 备查簿 − 明细账，按分判断
 * @name 备查簿与明细账核对
 * @category logic_check
 * @sheet D1-7
 * @id d1-7.memo-vs-ledger
 * @order 60
 * @template A28:E31
 * @source 模板 A28:E31（reconciliationRows，detailLedgerRow，hasDifference）
 * @owner useD1MemoReconciliation
 * @symbol reconciliationRows
 */

/**
 * useD1MemoReconciliation 内 computed
 *
 * @formula Σ 期末未到期背书或贴现金额 − 终止确认合计 − 未终止确认合计（非 0 说明有票据未判断）
 * @name 未到期背书贴现 ↔ 是否终止确认
 * @category logic_check
 * @sheet D1-7
 * @id d1-7.unexpired-vs-derecognized
 * @order 70
 * @template H34
 * @source 模板 H34（unexpiredCheckDiff）
 * @owner useD1MemoReconciliation
 * @symbol unexpiredCheckDiff
 */

// ─── D1-8 ────────────────────────────────────────────────────────

/**
 * useD1EndorsementDetail 内 computed
 *
 * @formula Σ 各数值列
 * @name 贴现区合计 / 背书区合计
 * @category 计算
 * @sheet D1-8
 * @id d1-8.section-totals
 * @order 10
 * @source （discountTotal，endorseTotal）
 * @owner useD1EndorsementDetail
 * @symbol discountTotal
 */

/**
 * useD1CrossSheet 内 computed（跨表）
 *
 * @formula Σ 贴现区中「是否终止确认」≠ 是 的汇票金额
 * @name 已贴现未终止确认合计
 * @category 计算
 * @sheet D1-8
 * @id d1-8.discount-not-derecognized
 * @order 20
 * @source 仍列示应收票据，与 D5 应收款项融资勾稽（discountNotDerecognizedTotal）
 * @owner useD1CrossSheet
 * @symbol discountNotDerecognizedTotal
 */

/**
 * useD1CrossSheet 内 computed（跨表）
 *
 * @formula Σ 背书区汇票金额
 * @name 已背书转让未到期合计
 * @category 计算
 * @sheet D1-8
 * @id d1-8.endorsed-transfer-total
 * @order 30
 * @source 表外披露口径（endorsedTransferTotal）
 * @owner useD1CrossSheet
 * @symbol endorsedTransferTotal
 */

// ─── D1-9 ────────────────────────────────────────────────────────

/**
 * useD1InterestCheck 内 computed
 *
 * @formula Σ 票面金额、应计利息、账面利息、差异；差异 ≠ 0 的笔数；最大单笔 |差异|
 * @name 合计与差异统计
 * @category 计算
 * @sheet D1-9
 * @id d1-9.totals
 * @order 40
 * @source （totalDifference，differenceCount，maxDifference）
 * @owner useD1InterestCheck
 * @symbol totalDifference
 */

// ─── D1-10 ───────────────────────────────────────────────────────

/**
 * useD1InventoryCount 内 computed
 *
 * @formula Σ 金额
 * @name 监盘金额合计
 * @category 计算
 * @sheet D1-10
 * @id d1-10.count-total
 * @order 10
 * @template H21
 * @source 模板 H21（sumAmount）
 * @owner useD1InventoryCount
 * @symbol sumAmount
 */

/**
 * useD1InventoryCount 内 computed（取 D1-1）
 *
 * @formula D1-1 原值期末审定合计
 * @name 账面余额
 * @category 取数
 * @sheet D1-10
 * @id d1-10.book-balance
 * @order 20
 * @source （bookBalance）
 * @owner useD1InventoryCount
 * @symbol bookBalance
 */

/**
 * useD1InventoryCount 内 computed
 *
 * @formula 监盘金额合计 − 账面余额；≠ 0 提示
 * @name 监盘差异
 * @category logic_check
 * @sheet D1-10
 * @id d1-10.count-difference
 * @order 30
 * @source （differenceAmount，hasDifference）
 * @owner useD1InventoryCount
 * @symbol differenceAmount
 */

// ─── D1-11 ───────────────────────────────────────────────────────

/**
 * useD1RelatedPartyCheck 内 computed
 *
 * @formula Σ 期初余额 / 借方 / 贷方 / 期末余额 / 坏账准备 / 账面价值 / 期后已兑现
 * @name 合计
 * @category 计算
 * @sheet D1-11
 * @id d1-11.total
 * @order 30
 * @source （summaryRow）
 * @owner useD1RelatedPartyCheck
 * @symbol summaryRow
 */

/**
 * useD1RelatedPartyCheck 内 computed（跨表）
 *
 * @formula 合计期末余额 − D1-1 原值期末审定合计
 * @name 与审定表核对
 * @category logic_check
 * @sheet D1-11
 * @id d1-11.vs-adjudication
 * @order 40
 * @source （reconDifference）
 * @owner useD1RelatedPartyCheck
 * @symbol reconDifference
 */

// ─── D1-12 ───────────────────────────────────────────────────────

/**
 * useD1PledgeCheck 内 computed
 *
 * @formula Σ 票据金额；Σ 质押金额
 * @name 票据金额合计 / 质押金额合计
 * @category 计算
 * @sheet D1-12
 * @id d1-12.totals
 * @order 10
 * @template H18 / J18
 * @source 模板 H18 / J18（sumNoteAmount，sumPledgeAmount）
 * @owner useD1PledgeCheck
 * @symbol sumNoteAmount
 */

/**
 * useD1PledgeCheck 内 computed
 *
 * @formula 质押比例 > 0.5（50%）
 * @name 质押比例预警
 * @category logic_check
 * @sheet D1-12
 * @id d1-12.pledge-warning
 * @order 30
 * @source （isPledgeWarning）
 * @owner useD1PledgeCheck
 * @symbol isPledgeWarning
 */

// ─── D1-13 ───────────────────────────────────────────────────────

/**
 * useD1SamplingVouching 内 computed
 *
 * @formula 存在性、准确性、记录恰当性任一已填且 ≠ 不适用 的行数 / Σ 金额
 * @name 已核对笔数 / 金额
 * @category 计算
 * @sheet D1-13
 * @id d1-13.checked
 * @order 10
 * @source （checkedCount，checkedAmountTotal）
 * @owner useD1SamplingVouching
 * @symbol checkedCount
 */

/**
 * useD1SamplingVouching 内 computed
 *
 * @formula 任一例外占比 > 可容忍误差率
 * @name 超可容忍误差
 * @category logic_check
 * @sheet D1-13
 * @id d1-13.exceeds-tolerance
 * @order 30
 * @source （hasExceedingException）
 * @owner useD1SamplingVouching
 * @symbol hasExceedingException
 */

// ─── D1-15 ───────────────────────────────────────────────────────

/**
 * useD1CrossSheet 内 computed（跨表）
 *
 * @formula ECL 应计提合计 − D1-4 小计期末审定；ECL 已测算且 |差异| > 1 时在其他表顶部提示
 * @name ECL 应计提 ↔ D1-4 坏账准备
 * @category logic_check
 * @sheet D1-15
 * @id d1-15.ecl-vs-d1-4
 * @order 50
 * @source （eclVsBadDebtDiff）
 * @owner useD1CrossSheet
 * @symbol eclVsBadDebtDiff
 */

/**
 * useD1EclCalc 内函数（跨表取数）
 *
 * @formula 按名称匹配 D1-4 行，取期末审定（期初未审 + 本期计提 + 其他增加 − 本期转回 − 本期核销 −
 *   其他减少（含收回） + 账项调整 + 重分类）填入 ④
 * @name 从 D1-4 取数
 * @category 取数
 * @sheet D1-15
 * @id d1-15.pull-from-d1-4
 * @order 60
 * @source D1-4 只存录入列，期末审定按同口径现算（pullFromD1_4，calcBadDebtEndBalance，calcAuditedAmount）
 * @owner useD1EclCalc
 * @symbol pullFromD1_4
 */

/**
 * useD1EclCalc 内 computed（跨表）
 *
 * @formula ④期末坏账准备账面余额合计 − D1-4 期末审定合计；|差异| > 0.005 时在取数按钮旁提示
 * @name ④ 合计 ↔ D1-4 期末审定
 * @category logic_check
 * @sheet D1-15
 * @id d1-15.provision-vs-d1-4
 * @order 70
 * @source ④ 只在取数时预填，D1-4 再改不会跟着变（d1_4ProvisionCheck，readD1BadDebtTotal）
 * @owner useD1EclCalc
 * @symbol d1_4ProvisionCheck
 */

// ─── D1-16 ───────────────────────────────────────────────────────

/**
 * useD1WriteoffCheck 内 computed
 *
 * @formula Σ 转回金额；Σ 原计提金额；Σ 核销金额
 * @name 转回合计 / 原计提合计 / 核销合计
 * @category 计算
 * @sheet D1-16
 * @id d1-16.totals
 * @order 10
 * @source （reversalTotalE，reversalTotalF，writeoffTotalC）
 * @owner useD1WriteoffCheck
 * @symbol reversalTotalE
 */

/**
 * useD1WriteoffCheck 内 computed（跨表）
 *
 * @formula 本表转回合计 − D1-4 本期转回与收回合计
 * @name 转回差异
 * @category logic_check
 * @sheet D1-16
 * @id d1-16.reversal-diff
 * @order 20
 * @source （reversalDiff，readD1BadDebtChangeTotals）
 * @owner useD1WriteoffCheck
 * @symbol reversalDiff
 */

/**
 * useD1WriteoffCheck 内 computed（跨表）
 *
 * @formula 本表核销合计 − D1-4 本期核销合计
 * @name 核销差异
 * @category logic_check
 * @sheet D1-16
 * @id d1-16.writeoff-diff
 * @order 30
 * @source （writeoffDiff）
 * @owner useD1WriteoffCheck
 * @symbol writeoffDiff
 */

// ─── 附注（上市 / 国企） ─────────────────────────────────────────

/**
 * useD1Disclosure 内 computed（取 D1-1）
 *
 * @formula 期末余额 = D1-1 原值期末审定；坏账准备 = D1-1 坏账期末审定；账面价值 = 余额 − 坏账（期初同理）
 *   ；D1-1 无数据时用导入行
 * @name 附注（上市 / 国企）· ①分类总表
 * @category 取数
 * @sheet 附注上市,附注国企
 * @id note.category-summary
 * @order 10
 * @source （categorySummaryRows，readD1AdjudicationTotals）
 * @owner useD1Disclosure
 * @symbol categorySummaryRows
 */

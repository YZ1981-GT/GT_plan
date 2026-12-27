/**
 * M6 未分配利润 —— 从试算表取数（明细表 M6-2 / 审定表 M6-1 共用）
 *
 * 为什么要有：未分配利润（4104）的审定数 = 4104 自身未审 + 调整 + **本期损益类调整对净利润的影响**。
 * 损益类 AJE / RJE（收入、费用）只记在 5xxx / 6xxx，不会自动结转进 4104 ⇒ 不经底稿发布，
 * 审定资产负债表必然差「损益调整净额」（【测试】安徽项目实测差 −1,900,000）。
 *
 * 取数口径（与后端试算表一致，金额正数口径、方向见 direction）：
 * - 上年年末余额 = 4104 期初余额
 * - 本期净利润 = Σ 损益类（5xxx / 6xxx）贷方科目 − Σ 借方科目，未审 / AJE / RJE 三列分别算
 * - 提取法定 / 任意盈余公积 = 4101（410102 任意）本期增加额（未审期末 − 期初）
 * - 「结转差异」= 4104 未审期末 −（期初 + 未审净利润 − 提取盈余公积）：**只显示不补平**，
 *   由编制人在明细表补录分配 / 其他行并说明原因
 */
import { fetchTrialBalanceRows, tbNumber, tbRowsUnder, tbSumUnder, type TrialBalanceRow } from '@/services/trialBalanceRows'
import { M_CYCLE_ACCOUNT } from './mCycleAccountScope'
import { roundCents } from '@/utils/decimal'

/** 科目码只取自 mCycleAccountScope（守卫 mCycleAccountCodes.spec.ts） */
export const M6_ACCOUNT = M_CYCLE_ACCOUNT.M6.code
const SURPLUS = M_CYCLE_ACCOUNT.M5.code
/** 任意盈余公积 = 盈余公积码 + 02（标准科目 410102） */
const SURPLUS_DISCRETIONARY = `${SURPLUS}02`

export interface M6Triplet { unadjusted: number; aje: number; rje: number }

export interface M6TbFigures {
  /** 4104 期初余额 */
  opening: number
  /** 4104 本期借 / 贷方发生额（审定表 B~E 列用） */
  periodDebit: number
  periodCredit: number
  /** 4104 自身未审 / 调整 / 试算表当前审定数 */
  account: M6Triplet & { audited: number }
  /** 本期净利润（损益类合计，正 = 利润） */
  netProfit: M6Triplet
  /** 提取盈余公积（本期增加额） */
  statutorySurplus: number
  discretionarySurplus: number
  /** 4104 未审期末 − 明细结转未审期末；≠0 说明有未录入的分配 / 直接计入事项 */
  rollforwardGap: number
}

const round2 = (n: number) => roundCents(n)
const num = (v: unknown) => tbNumber(v) ?? 0

/** 纯计算：试算表行 → M6 取数结果（单测直接调） */
export function computeM6TbFigures(rows: readonly TrialBalanceRow[]): M6TbFigures {
  const netProfit: M6Triplet = { unadjusted: 0, aje: 0, rje: 0 }
  // 现行科目表损益类是 6xxx、5xxx 是成本类（生产成本 / 制造费用 / 研发支出），不进净利润；
  // 只有整表没有 6xxx 时才按旧制（5xxx 损益）取
  const plDigit = rows.some((r) => String(r.standard_account_code ?? '').startsWith('6')) ? '6' : '5'
  for (const r of rows) {
    if (String(r.standard_account_code ?? '').charAt(0) !== plDigit) continue
    const sign = r.direction === 'credit' ? 1 : -1
    netProfit.unadjusted += sign * num(r.unadjusted_amount)
    netProfit.aje += sign * num(r.aje_adjustment)
    netProfit.rje += sign * num(r.rje_adjustment)
  }
  const change = (prefix: string) =>
    (tbSumUnder(rows, prefix, 'unadjusted_amount') ?? 0) - (tbSumUnder(rows, prefix, 'opening_balance') ?? 0)
  const discretionarySurplus = change(SURPLUS_DISCRETIONARY)
  const statutorySurplus = change(SURPLUS) - discretionarySurplus
  const acc = (field: Parameters<typeof tbSumUnder>[2]) => tbSumUnder(rows, M6_ACCOUNT, field) ?? 0
  const opening = acc('opening_balance')
  const unadjusted = acc('unadjusted_amount')
  const rollforwardGap = unadjusted - (opening + netProfit.unadjusted - statutorySurplus - discretionarySurplus)
  return {
    opening: round2(opening),
    periodDebit: round2(acc('period_debit')),
    periodCredit: round2(acc('period_credit')),
    account: {
      unadjusted: round2(unadjusted),
      aje: round2(acc('aje_adjustment')),
      rje: round2(acc('rje_adjustment')),
      audited: round2(acc('audited_amount')),
    },
    netProfit: { unadjusted: round2(netProfit.unadjusted), aje: round2(netProfit.aje), rje: round2(netProfit.rje) },
    statutorySurplus: round2(statutorySurplus),
    discretionarySurplus: round2(discretionarySurplus),
    rollforwardGap: round2(rollforwardGap),
  }
}

/** 取试算表并计算；试算表里没有 4104 ⇒ 抛错（调用方提示「未在试算表中找到」，不当 0 填） */
export async function fetchM6TbFigures(projectId: string): Promise<M6TbFigures> {
  const { rows } = await fetchTrialBalanceRows(projectId, { includeMovement: true })
  if (!tbRowsUnder(rows, M6_ACCOUNT).length) throw new Error('试算表中没有 4104 利润分配科目')
  return computeM6TbFigures(rows)
}

/** 审定表 M6-1 由取数生成的两行（稳定键，重复取数只更新这两行，不动手工新增行） */
export const M6_ADJ_TB_ROW_KEY = 'm6-adj-tb-4104'
export const M6_ADJ_PL_ROW_KEY = 'm6-adj-tb-pl'

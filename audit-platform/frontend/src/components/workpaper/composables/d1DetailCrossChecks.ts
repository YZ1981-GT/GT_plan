/**
 * D1 明细底稿之间的勾稽与检查比例（纯函数，无副作用）。
 *
 * 口径一律取源模板：
 * - D1-3 合计 ↔ D1-2 合计：D1-3 G21（期初审定）对 D1-2 E14，O21（期末审定）对 D1-2 K14。
 * - D1-12 合计 ↔ D1-7：D1-12 H18（质押票据金额）对 D1-7 备查簿里「是否质押 = 是」的票据金额（H 列）。
 * - D1-13 检查比例：E48 = D1-2 F14（本期增加）/ E49 = D1-2 G14（本期减少）/ E50 = D1-2 K14（期末审定），
 *   F48 = G32、F49 = H32、F50 = G45，G = IF(E=0, "", ROUND(F/E, 4))。
 *
 * D1-2 行按实际票据种类动态出行（不止银承 / 商承），合计按全部行求和。
 */
import { D1_CAT_ROWS_KEY, readD1CategoryAmounts, type D1ResponseMap } from './d1AdjudicationModel'
import { roundCents } from '@/utils/decimal'

/** 金额精度到分，半分以内视为一致（与审定表 D1_ADJ_AMOUNT_TOLERANCE 同值）。 */
const D1_ADJ_AMOUNT_TOLERANCE = 0.005

export interface D1CheckRow {
  key: string
  label: string
  /** 本表合计 */
  detail: number
  /** 对照表合计 */
  reference: number
  /** 本表 − 对照表，按分取整 */
  diff: number
  matched: boolean
}

export interface D1RatioRow {
  key: 'debit' | 'credit' | 'ending'
  direction: string
  bookAmount: number
  checkedAmount: number
  /** 模板 G48~G50：账面为 0 时为空（null），否则保留 4 位小数 */
  ratio: number | null
}

const MEMO_ROWS_KEY = 'D1-memo-rows'

function num(v: unknown): number {
  const x = typeof v === 'number' ? v : Number(String(v ?? '').replace(/,/g, '').trim())
  return Number.isFinite(x) ? x : 0
}

function parseJson(map: D1ResponseMap, key: string): unknown {
  const raw = map.get(key)?.remark
  if (!raw) return null
  try {
    return JSON.parse(raw)
  } catch {
    return null
  }
}

function checkRow(key: string, label: string, detail: number, reference: number): D1CheckRow {
  const raw = detail - reference
  return {
    key,
    label,
    detail,
    reference,
    diff: roundCents(raw),
    matched: Math.abs(raw) <= D1_ADJ_AMOUNT_TOLERANCE,
  }
}

/** D1-2 第 14 行（合计）：本期增加 F14 / 本期减少 G14 / 期初审定 E14 / 期末审定 K14。 */
export function readD1CategoryGrandTotal(map: D1ResponseMap): {
  increase: number
  decrease: number
  priorAudited: number
  currentAudited: number
  hasData: boolean
} {
  const rows = parseJson(map, D1_CAT_ROWS_KEY)
  const list = Array.isArray(rows) ? rows : []
  const amounts = Object.values(readD1CategoryAmounts(map))
  return {
    increase: list.reduce((s, r) => s + num(r?.currentIncrease), 0),
    decrease: list.reduce((s, r) => s + num(r?.currentDecrease), 0),
    priorAudited: amounts.reduce((s, a) => s + a.priorAudited, 0),
    currentAudited: amounts.reduce((s, a) => s + a.currentAudited, 0),
    hasData: list.length > 0,
  }
}

/**
 * D1-3（按客户）合计 ↔ D1-2（按类别）合计。
 *
 * @formula 期初审定、期末审定：D1-3 全部行合计 − D1-2 合计，按分取整，差额 ≤ 0.005 为一致
 * @name D1-3 合计 ↔ D1-2 合计
 * @category logic_check
 * @sheet D1-3
 * @id d1-3.vs-d1-2
 * @order 60
 * @source 按客户与按类别两张明细表核对（d1CustomerVsCategoryChecks）
 */
export function d1CustomerVsCategoryChecks(
  map: D1ResponseMap,
  customer: { priorAudited: number; currentAudited: number },
): D1CheckRow[] {
  const cat = readD1CategoryGrandTotal(map)
  return [
    checkRow('prior', '期初审定数', num(customer.priorAudited), cat.priorAudited),
    checkRow('current', '期末审定数', num(customer.currentAudited), cat.currentAudited),
  ]
}

/** D1-7 备查簿中「是否质押 = 是」的票据金额合计（不分票据种类）。 */
export function readD1MemoPledgedAmount(map: D1ResponseMap): number {
  const parsed = parseJson(map, MEMO_ROWS_KEY) as Record<string, unknown> | null
  if (!parsed || typeof parsed !== 'object') return 0
  let sum = 0
  for (const bucket of Object.values(parsed)) {
    if (!Array.isArray(bucket)) continue
    for (const r of bucket) {
      if (r && r.rowType !== 'summary' && String(r.isPledged ?? '').trim() === '是') sum += num(r.amount)
    }
  }
  return sum
}

/**
 * D1-12 质押票据金额合计 H18 ↔ D1-7 已质押票据金额。
 *
 * @formula 本表票据金额合计 − D1-7「是否质押 = 是」的票据金额合计，按分取整，差额 ≤ 0.005 为一致
 * @name 质押票据 ↔ D1-7 备查簿
 * @category logic_check
 * @sheet D1-12
 * @id d1-12.vs-memo
 * @order 40
 * @source （d1PledgeVsMemoCheck）
 */
export function d1PledgeVsMemoCheck(map: D1ResponseMap, pledgeNoteAmount: number): D1CheckRow {
  return checkRow('pledge', '质押票据金额', num(pledgeNoteAmount), readD1MemoPledgedAmount(map))
}

function ratio(checked: number, book: number): number | null {
  if (book === 0) return null
  return Math.round((checked / book) * 10000) / 10000
}

/**
 * D1-13 审计说明「本期发生额、期末余额检查比例」（模板 R48~R50）。
 *
 * @formula 检查金额 ÷ D1-2 账面金额（借方 = 本期增加、贷方 = 本期减少、期末 = 期末审定），保留 4 位；账面 = 0
 *   → 空
 * @name 检查比例
 * @category 计算
 * @sheet D1-13
 * @id d1-13.inspection-ratios
 * @order 40
 * @template R48~R50
 * @source 模板 R48~R50（d1InspectionRatios）
 */
export function d1InspectionRatios(
  map: D1ResponseMap,
  checked: { debit: number; credit: number; ending: number },
): D1RatioRow[] {
  const cat = readD1CategoryGrandTotal(map)
  const rows: Array<[D1RatioRow['key'], string, number, number]> = [
    ['debit', '本期借方', cat.increase, num(checked.debit)],
    ['credit', '本期贷方', cat.decrease, num(checked.credit)],
    ['ending', '期末余额', cat.currentAudited, num(checked.ending)],
  ]
  return rows.map(([key, direction, bookAmount, checkedAmount]) => ({
    key,
    direction,
    bookAmount,
    checkedAmount,
    ratio: ratio(checkedAmount, bookAmount),
  }))
}

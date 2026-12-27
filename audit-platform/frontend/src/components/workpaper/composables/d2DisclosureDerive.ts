/**
 * D2 披露表逐项明细的「从底稿来源派生」——Tab 的「带入」按钮与离屏同步共用的唯一映射
 * （spec note-table-structure-formula-pull-closure R7）。
 *
 * 背景：单项计提 / 转回 / 核销 / 前五名四张表原先只有用户在披露 Tab 上点「从 D2-3 带入」「从 D2-11 带入」
 * 才会有行，离屏同步（`d2HeadlessDisclosure` → 附注刷新）拿到的是空表 ⇒ 附注里这四张表长期为空，而底稿
 * D2-3 / D2-5 / D2-11 明明已有数据。
 *
 * 口径：派生只在**用户没有录入行**时作为快照兜底（不落库、不覆盖用户录入）。派生规则与「带入」完全同一份实现，
 * 避免「Tab 带入的行」与「离屏推出去的行」两套口径来回打架（原先若只在离屏里调带入函数，用户删掉一行、下次
 * 刷新又会冒出来）。
 */
import type { D2IndividualRow, D2ReversalRow, D2Top5Row, D2WriteOffRow } from './useD2DisclosureNote'
// 与原「带入」用同一个 parseNum（`useD2FormulaEngine` 的 parseFloat 口径）：换成 shared 版会让 `12abc` 从 12 变 0
import { parseNum } from './useD2FormulaEngine'
import { roundCents } from '@/utils/decimal'

/** 派生行不带 rowId：落库的行由「带入」补 id，快照不需要 id。 */
export type D2IndividualDerived = Omit<D2IndividualRow, 'rowId'>
export type D2ReversalDerived = Omit<D2ReversalRow, 'rowId'>
export type D2WriteOffDerived = Omit<D2WriteOffRow, 'rowId'>
export type D2Top5Derived = Omit<D2Top5Row, 'rowId'>

function rows(raw: unknown): Record<string, any>[] {
  return Array.isArray(raw) ? (raw as Record<string, any>[]).filter((r) => r && typeof r === 'object') : []
}

function text(value: unknown): string {
  return String(value ?? '').trim()
}

/** D2-2 明细里「信用风险组合方式 = 单项计提」的行按客户名称汇总期末 / 期初审定（同名多行相加）。 */
export function individualBalancesByName(detailRaw: unknown): Map<string, { end: number; prior: number }> {
  const out = new Map<string, { end: number; prior: number }>()
  for (const r of rows(detailRaw)) {
    const cls = text(r.creditRiskClassification || r.AI)
    const name = text(r.customerName)
    if (cls !== '单项计提' || !name) continue
    const acc = out.get(name) ?? { end: 0, prior: 0 }
    acc.end += parseNum(r.currentAudited)
    acc.prior += parseNum(r.priorAudited)
    out.set(name, acc)
  }
  return out
}

/**
 * D2-3「按单项计提」子行（`D2-bd-individual-rows`）→ 披露③行：名称 + 双期坏账准备；账面余额取 D2-2 同名
 * 「单项计提」明细行的期末 / 期初审定（`detailRaw` = `D2-detail-rows`；D2-2 没有同名单项行时为 0，需人工填）。
 */
export function deriveIndividualRows(raw: unknown, detailRaw?: unknown): D2IndividualDerived[] {
  const balances = individualBalancesByName(detailRaw)
  return rows(raw)
    .filter((r) => r.isSubRow && text(r.label))
    .map((r) => {
      const balance = balances.get(text(r.label))
      return {
        name: text(r.label),
        endAmount: balance?.end ?? 0,
        priorAmount: balance?.prior ?? 0,
        provision: parseNum(r.currentAudited),
        priorProvision: parseNum(r.priorAudited),
        aging: '',
        basis: '',
      }
    })
}

/** D2-11 转回明细（`D2-writeoff-reversal-rows`）→ 披露⑥行。 */
export function deriveReversalRows(raw: unknown): D2ReversalDerived[] {
  return rows(raw)
    .filter((r) => text(r.debtorName) || parseNum(r.amount))
    .map((r) => ({
      companyName: text(r.debtorName),
      reversalReason: String(r.reason ?? ''),
      recoveryMethod: String(r.recoveryMethod ?? ''),
      originalBasis: String(r.originalBasis ?? ''),
      cumulativeProvision: parseNum(r.cumulativeProvision),
      amount: parseNum(r.amount),
    }))
}

/** D2-11 核销明细（`D2-writeoff-writeoff-rows`）→ 披露⑦行。 */
export function deriveWriteOffRows(raw: unknown): D2WriteOffDerived[] {
  return rows(raw)
    .filter((r) => text(r.debtorName) || parseNum(r.amount))
    .map((r) => ({
      companyName: text(r.debtorName),
      nature: String(r.receivableType ?? ''),
      amount: parseNum(r.amount),
      reason: String(r.reason ?? ''),
      procedure: String(r.approvalDoc ?? ''),
      relatedParty: String(r.isRelatedParty ?? ''),
    }))
}

/**
 * 披露⑧前 5 名：D2-5 分析表「期末前十名」（`D2-analysis-top10`）有行时取它（合同资产与减值准备仍需手工）；
 * 前十名没录时按 D2-2 明细（`detailRaw`）客户名称汇总期末审定取前 5 名，坏账准备取 D2-3 同名单项子行
 * （`individualRaw` = `D2-bd-individual-rows`）期末审定，组合计提的客户没有逐户坏账准备 ⇒ 0（需人工填）。
 */
export function deriveTop5Rows(raw: unknown, detailRaw?: unknown, individualRaw?: unknown): D2Top5Derived[] {
  const top10 = rows(raw).filter((r) => text(r.customerName))
  if (top10.length) {
    return top10
      .sort((a, b) => parseNum(b.endBalance) - parseNum(a.endBalance))
      .slice(0, 5)
      .map((r) => ({
        companyName: text(r.customerName),
        arAmount: parseNum(r.endBalance),
        contractAssetAmount: 0,
        provision: 0,
      }))
  }
  const balances = new Map<string, number>()
  for (const r of rows(detailRaw)) {
    const name = text(r.customerName)
    if (name) balances.set(name, (balances.get(name) ?? 0) + parseNum(r.currentAudited))
  }
  const provisions = new Map<string, number>()
  for (const r of rows(individualRaw)) {
    if (r.isSubRow && text(r.label)) provisions.set(text(r.label), (provisions.get(text(r.label)) ?? 0) + parseNum(r.currentAudited))
  }
  return [...balances.entries()]
    .filter(([, amount]) => amount !== 0)
    // 同额按名称排序，保证离屏同步与公式管理来源取到同一批客户
    .sort((a, b) => b[1] - a[1] || (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0))
    .slice(0, 5)
    .map(([name, amount]) => ({
      companyName: name,
      arAmount: amount,
      contractAssetAmount: 0,
      provision: provisions.get(name) ?? 0,
    }))
}

/**
 * D2-5「期末前十名」从 D2-2 明细带入：按客户名称汇总期末 / 期初审定，按期末余额降序取前 10 名（同额按名称，与前五名兜底
 * 同一排序）；账龄取该客户期末审定账龄里金额最大的那段（`segments` = 项目账龄配置 `[{key, label}]`），信用期 / 逾期金额
 * 仍需人工填。
 */
export function deriveTop10FromDetail(
  detailRaw: unknown,
  segments: ReadonlyArray<{ key: string; label: string }> = [],
): Array<{ customerName: string; endBalance: number; beginBalance: number; aging: string }> {
  const acc = new Map<string, { end: number; begin: number; aging: Record<string, number> }>()
  for (const r of rows(detailRaw)) {
    const name = text(r.customerName)
    if (!name) continue
    const cur = acc.get(name) ?? { end: 0, begin: 0, aging: {} }
    cur.end += parseNum(r.currentAudited)
    cur.begin += parseNum(r.priorAudited)
    const box = r.agingAudited && typeof r.agingAudited === 'object' ? r.agingAudited : {}
    for (const s of segments) cur.aging[s.key] = (cur.aging[s.key] ?? 0) + parseNum((box as any)[s.key])
    acc.set(name, cur)
  }
  // 逐行相加会带浮点尾差（44591089.68000001），带入的是用户数据 ⇒ 按分取整后再比较 / 落库
  const cents = (x: number) => roundCents(x)
  return [...acc.entries()]
    .map(([name, v]) => [name, { ...v, end: cents(v.end), begin: cents(v.begin) }] as const)
    .filter(([, v]) => v.end !== 0)
    .sort((a, b) => b[1].end - a[1].end || (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0))
    .slice(0, 10)
    .map(([name, v]) => {
      const top = segments.reduce<{ label: string; amount: number } | null>(
        (best, s) => (Math.abs(v.aging[s.key] ?? 0) > Math.abs(best?.amount ?? 0) ? { label: s.label, amount: v.aging[s.key] } : best), null)
      return { customerName: name, endBalance: v.end, beginBalance: v.begin, aging: top?.label ?? '' }
    })
}

/**
 * 派生行里「已有行没有的那些」（按单位名称去重；名称为空的行一律算新增，与原「带入」口径一致）。
 * ``nameOf`` 从两侧各自的行上取单位名称（披露行是 `companyName` / `name`）。
 */
export function missingByName<E, D>(
  existing: readonly E[],
  derived: readonly D[],
  nameOf: (row: E | D) => string,
): D[] {
  const seen = new Set((existing ?? []).map((r) => nameOf(r).trim()).filter(Boolean))
  const out: D[] = []
  for (const row of derived ?? []) {
    const name = nameOf(row).trim()
    if (name && seen.has(name)) continue
    if (name) seen.add(name)
    out.push(row)
  }
  return out
}

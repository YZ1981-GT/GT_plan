/**
 * D1-2 金额全 0 的骨架行不算「有明细」（spec consol-note-d1-refresh-integrity D-3 收尾）：审定表该种类不跟随明细、
 * 人工未审数不被清零；但审定表未审数非零就与明细对不上 ⇒ 列出来交页面提示与勾稽 `d1.gross_vs_d1_2`，不静默。
 * 后端同口径：`d1_disclosure_extract.skeleton_manual_conflicts` / `skeleton_conflict_text`。
 */
import { CELL_VALUE_TOLERANCE } from './shared/dynamicAdjudicationRows'
import {
  readD1AdjudicationTotals,
  readD1CategoryAmounts,
  readD1GrossDetailSlugs,
  type D1AdjudicationTotals,
  type D1ResponseMap,
} from './d1AdjudicationModel'

/** D1-2 该种类只有金额全 0 的行、审定表该种类原值未审数非零。 */
export interface D1SkeletonManualConflict {
  slug: string
  label: string
  prior: number
  current: number
}

function num(v: unknown): number {
  const x = Number(v)
  return Number.isFinite(x) ? x : 0
}

export function readD1SkeletonManualConflicts(
  map: D1ResponseMap,
  totals?: D1AdjudicationTotals,
): D1SkeletonManualConflict[] {
  const cat = readD1CategoryAmounts(map)
  const withAmount = readD1GrossDetailSlugs(map)
  const t = totals ?? readD1AdjudicationTotals(map)
  const out: D1SkeletonManualConflict[] = []
  for (const c of t.categories) {
    if (!cat[c.slug] || withAmount.has(c.slug)) continue
    const prior = num(t.gross[c.slug]?.priorUnadjusted)
    const current = num(t.gross[c.slug]?.currentUnadjusted)
    if (Math.abs(prior) > CELL_VALUE_TOLERANCE || Math.abs(current) > CELL_VALUE_TOLERANCE) {
      out.push({ slug: c.slug, label: c.label, prior, current })
    }
  }
  return out
}

function fmt2(v: number): string {
  return v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

/** 逐种类说明（后端 `skeleton_conflict_text` 同文，勾稽 d1.gross_vs_d1_2 的说明里也是这句）。 */
export function d1SkeletonConflictText(conflicts: readonly D1SkeletonManualConflict[]): string {
  return conflicts
    .map((c) => `${c.label}在 D1-2 只有金额全为 0 的行，审定表未审数期初 ${fmt2(c.prior)}、期末 ${fmt2(c.current)}`
      + '未跟随明细，请在 D1-2 补录该种类金额或核对审定表')
    .join('；')
}

/**
 * D2-3 坏账准备明细表「带入调整」（spec formula-hub-data-chain-closure §8.11）。
 *
 * 坏账准备-应收账款（1231-02）的已审批调整（补提 / 冲回坏账）原先没有带入入口：D2-3 的 AJE / RJE 只能手填，没填时
 * D2-1 坏账准备与试算表差这笔调整（附注主表此时按试算表列示并告警）。这里把集中登记的 1231-02 分录列出来，逐笔选
 * D2-3 的目标行（单项子行 / 组合子行；某分类没有子行时选该分类小计行），写进该行期末 AJE / RJE。
 *
 * * 方向：坏账准备是贷方余额，D2-3 按正数记 ⇒ 净额 = Σ贷 − Σ借（补提为正）；
 * * 不猜目标：补提分录一般只写「补提坏账准备」，按名称猜不到就留空让人选，不默认落到末行；
 * * 台账 `D2-bd-adj-central-applied`（与 D2-1 的 `D2-adj-central-applied` 同形、分开记），带入过的分录组不再列出。
 */
import type { BadDebtRow } from './useD2BadDebt'

export const D2_BD_ADJ_CENTRAL_APPLIED_ITEM = 'D2-bd-adj-central-applied'
export const D2_BD_SUBJECT_PREFIX = '1231-02'

export interface BadDebtSection {
  title: string
  rows: readonly BadDebtRow[]
}

/** 带入目标：各分类有名称的子行；某分类没有子行 ⇒ 该分类小计行（此时小计行可直接录入）。 */
export function badDebtBringInRows(
  sections: readonly BadDebtSection[],
): Array<{ rowKey: string; name: string; match?: string; aje: number; rje: number }> {
  const out: Array<{ rowKey: string; name: string; match?: string; aje: number; rje: number }> = []
  for (const s of sections) {
    const subs = s.rows.filter((r) => r.isSubRow)
    const targets = subs.length ? subs.filter((r) => String(r.label || '').trim()) : s.rows.filter((r) => r.isFixed)
    for (const r of targets) {
      const label = String(r.label || '').trim()
      out.push({
        rowKey: r.rowId,
        // 显示带分类（三类子行可能同名）；按名称猜目标只用子行名（分录摘要写的是客户名，不会写分类）
        name: r.isSubRow ? `${s.title} · ${label}` : `${s.title}（${label}）`,
        match: r.isSubRow ? label : '', // 小计行不参与猜测
        aje: Number(r.currentAje) || 0,
        rje: Number(r.currentRje) || 0,
      })
    }
  }
  return out
}

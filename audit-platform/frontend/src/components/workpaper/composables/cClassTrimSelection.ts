/**
 * C 类一键裁剪弹窗的勾选模型（spec c-class-one-click-trim R2，纯函数）。
 *
 * 勾选集合只放可改键（表编码 / 程序行键 `K8A#6`）。锁定的表不进集合：固定保留的永远不裁；其他原因已裁的照旧裁；
 * 子程序表（E26A 等）随组 —— 组内其余表全部勾选时一起裁。后端按同一规则重算目标，前端只负责显示与提交。
 */
import type {
  CClassTrimAccount, CClassTrimApplyResult, CClassTrimPlan, CClassTrimPreview, CClassTrimProgramRow, CClassTrimSheet,
} from '@/services/cClassTrimApi'
import { recycleSummaryLines } from './trimRecycleConfirm'

export type CClassTrimItem = CClassTrimSheet | CClassTrimProgramRow

const MAX_LISTED = 10

export function accountsOf(plan: CClassTrimPlan | null | undefined): CClassTrimAccount[] {
  return (plan?.cycles ?? []).flatMap((c) => c.accounts)
}

function itemsOf(account: CClassTrimAccount): CClassTrimItem[] {
  return [...account.sheets, ...account.program_rows]
}

function isSubprogram(item: CClassTrimItem): item is CClassTrimSheet {
  return 'category' in item && item.category === 'subprogram'
}

/** 其他原因已裁（程序裁剪页随程序行裁掉）：弹窗里锁定、照旧裁。 */
export function trimmedElsewhere(item: CClassTrimItem): boolean {
  return item.locked && item.trimmed && !item.recorded
}

/** 首次打开按默认；执行过之后按当前记录。 */
export function initialSelection(plan: CClassTrimPlan): Set<string> {
  const applied = (plan.applied?.count ?? 0) > 0
  const selected = new Set<string>()
  for (const account of accountsOf(plan)) {
    for (const item of itemsOf(account)) {
      if (!item.locked && (applied ? item.recorded : item.default_trim)) selected.add(item.key)
    }
  }
  return selected
}

/** 按当前勾选，这张表 / 这个程序行执行后是否裁掉。 */
export function willTrim(item: CClassTrimItem, selected: ReadonlySet<string>): boolean {
  if (trimmedElsewhere(item)) return true
  if (isSubprogram(item)) return item.group.length > 0 && item.group.every((k) => selected.has(k))
  return !item.locked && selected.has(item.key)
}

export function accountCounts(account: CClassTrimAccount, selected: ReadonlySet<string>): { trimmed: number; total: number } {
  return { trimmed: account.sheets.filter((s) => willTrim(s, selected)).length, total: account.sheets.length }
}

export function setTrim(selected: ReadonlySet<string>, item: CClassTrimItem, on: boolean): Set<string> {
  const next = new Set(selected)
  if (item.locked) return next
  if (on) next.add(item.key)
  else next.delete(item.key)
  return next
}

/** 把科目（不传则全部科目）的可改项恢复成默认处理。 */
export function resetToDefault(selected: ReadonlySet<string>, accounts: CClassTrimAccount[]): Set<string> {
  const next = new Set(selected)
  for (const account of accounts) {
    for (const item of itemsOf(account)) {
      if (item.locked) continue
      if (item.default_trim) next.add(item.key)
      else next.delete(item.key)
    }
  }
  return next
}

export function isDefault(account: CClassTrimAccount, selected: ReadonlySet<string>): boolean {
  return itemsOf(account).every((item) => item.locked || item.default_trim === selected.has(item.key))
}

/** 相对已执行记录的变化（表与程序行合计；其他原因已裁的不算）。 */
export function changeCounts(plan: CClassTrimPlan, selected: ReadonlySet<string>): { trim: number; restore: number } {
  let trim = 0
  let restore = 0
  for (const account of accountsOf(plan)) {
    for (const item of itemsOf(account)) {
      if (trimmedElsewhere(item)) continue
      const will = willTrim(item, selected)
      if (will && !item.recorded) trim += 1
      else if (!will && item.recorded) restore += 1
    }
  }
  return { trim, restore }
}

export function requestKeys(selected: ReadonlySet<string>): string[] {
  return [...selected].sort()
}

export function statusText(item: CClassTrimItem): string {
  if (item.recorded) return '已裁剪（C 类）'
  return item.trimmed ? '已裁剪' : '保留'
}

function listCodes(codes: string[]): string {
  const shown = codes.slice(0, MAX_LISTED).join('、')
  return codes.length > MAX_LISTED ? `${shown} 等` : shown
}

/** 预览结果的确认框正文。 */
export function previewSummaryLines(preview: CClassTrimPreview): string[] {
  const lines: string[] = []
  const add = (codes: string[], text: (n: number) => string) => {
    if (codes.length) lines.push(`${text(codes.length)}：${listCodes(codes)}`)
  }
  const rowNames = (rows: CClassTrimPreview['rows_to_trim']) => rows.map((r) => `${r.code} ${r.name}`.trim())
  add(preview.sheets_to_trim, (n) => `将裁剪 ${n} 张底稿表`)
  add(preview.sheets_to_restore, (n) => `将恢复 ${n} 张底稿表`)
  add(preview.program_rows_to_trim, (n) => `将裁剪 ${n} 条专项程序行`)
  add(preview.program_rows_to_restore, (n) => `将恢复 ${n} 条专项程序行`)
  add(rowNames(preview.rows_to_trim), (n) => `${n} 条程序行管的表全部裁掉，整行改为不适用`)
  add(rowNames(preview.rows_to_restore), (n) => `${n} 条程序行恢复为执行`)
  return [...lines, ...recycleSummaryLines(preview.recycle_preview)]
}

/** 执行回执的成功提示（只列有变化的项；回收站去向由 describeRecycleResult 另接）。 */
export function applyResultText(result: CClassTrimApplyResult): string {
  const parts: string[] = []
  if (result.sheets_trimmed) parts.push(`裁剪 ${result.sheets_trimmed} 张底稿表`)
  if (result.sheets_restored) parts.push(`恢复 ${result.sheets_restored} 张底稿表`)
  if (result.program_rows_trimmed) parts.push(`裁剪 ${result.program_rows_trimmed} 条专项程序行`)
  if (result.program_rows_restored) parts.push(`恢复 ${result.program_rows_restored} 条专项程序行`)
  if (result.rows_trimmed?.length) parts.push(`${result.rows_trimmed.length} 条程序行改为不适用`)
  if (result.rows_restored?.length) parts.push(`${result.rows_restored.length} 条程序行恢复为执行`)
  return parts.length ? `C 类裁剪已完成：${parts.join('、')}` : 'C 类裁剪已完成'
}

/** 默认保留的这几类表被改成裁剪时，执行前单独列出：给附注供数、函证、监盘盘点、待确认里建议保留的 */
const RISKY_CATEGORIES = new Set(['disc_link', 'confirm', 'count', 'pending_keep'])

export function riskyTrimLines(plan: CClassTrimPlan, selected: ReadonlySet<string>): string[] {
  // 只看弹窗里能改的表：锁定的（含其他原因已裁的）不是这次改的
  const items = accountsOf(plan).flatMap((a) => a.sheets).filter((s) =>
    RISKY_CATEGORIES.has(s.category) && !s.locked && !s.default_trim && !s.recorded && willTrim(s, selected))
  if (!items.length) return []
  const lines = items.slice(0, MAX_LISTED).map((s) =>
    `· ${s.key} ${s.names[0] ?? ''}（${s.category_label}${s.note ? `：${s.note}` : ''}）`)
  if (items.length > MAX_LISTED) lines.push(`· 另有 ${items.length - MAX_LISTED} 张`)
  return [`以下 ${items.length} 张表默认保留，现改为裁剪，请确认：`, ...lines]
}

/** 按项目数据建议保留、但当前勾选为裁剪的表（spec trim-refresh-sampling-defect-closure R4）。 */
export function hintRestoreItems(plan: CClassTrimPlan | null | undefined, selected: ReadonlySet<string>): CClassTrimSheet[] {
  return accountsOf(plan).flatMap((a) => a.sheets).filter((s) => !!s.keep_hint && !s.locked && selected.has(s.key))
}

/** 「按建议恢复」：去掉上面这些表的裁剪勾选，其余不动。 */
export function restoreByHints(plan: CClassTrimPlan | null | undefined, selected: ReadonlySet<string>): Set<string> {
  const next = new Set(selected)
  for (const s of hintRestoreItems(plan, selected)) next.delete(s.key)
  return next
}

/** 期初期末余额与本期发生额全为 0 的科目（只提示可在程序裁剪页整科目裁剪）。 */
export function allZeroAccounts(plan: CClassTrimPlan | null | undefined): CClassTrimAccount[] {
  return accountsOf(plan).filter((a) => a.all_zero === true)
}

function hit(text: string | null | undefined, kw: string): boolean {
  return String(text ?? '').toUpperCase().includes(kw)
}

/** 科目名称 / 编号命中 ⇒ 列出全部表；否则只列编号或名称命中的表（关键字为空 ⇒ 全部）。 */
export function sheetsMatching(account: CClassTrimAccount, keyword: string): CClassTrimSheet[] {
  const kw = keyword.trim().toUpperCase()
  if (!kw || hit(account.code, kw) || hit(account.name, kw)) return account.sheets
  return account.sheets.filter((s) => hit(s.key, kw) || s.names.some((n) => hit(n, kw)))
}

/** 左栏过滤：关键字命中（科目本身或其中某张表），且「只看已生成底稿」时本项目生成了该科目的底稿；没有科目的循环不列。 */
export function filterCycles(
  plan: CClassTrimPlan | null | undefined, keyword: string, onlyGenerated = false,
): CClassTrimPlan['cycles'] {
  const kw = keyword.trim()
  if (!kw && !onlyGenerated) return plan?.cycles ?? []
  const upper = kw.toUpperCase()
  const matches = (a: CClassTrimAccount) => (!onlyGenerated || a.generated === true)
    && (!kw || hit(a.code, upper) || hit(a.name, upper) || sheetsMatching(a, kw).length > 0)
  return (plan?.cycles ?? [])
    .map((c) => ({ ...c, accounts: c.accounts.filter(matches) }))
    .filter((c) => c.accounts.length > 0)
}


/** 裁剪效果预览：执行后将整科目裁掉的科目数（所有可判定的非锁定表全勾选 = 整科目裁掉）。 */
export function trimImpactSummary(plan: CClassTrimPlan | null | undefined, selected: ReadonlySet<string>): {
  accountsTrimmed: number
  accountsTotal: number
  sheetsTrimmed: number
  sheetsTotal: number
} {
  const accs = accountsOf(plan)
  let accountsTrimmed = 0
  let sheetsTrimmed = 0
  let sheetsTotal = 0
  for (const acc of accs) {
    const trimmable = acc.sheets.filter((s) => !s.locked || trimmedElsewhere(s))
    sheetsTotal += acc.sheets.length
    const trimCount = trimmable.filter((s) => willTrim(s, selected)).length
    sheetsTrimmed += trimCount
    if (trimmable.length > 0 && trimCount === trimmable.length) accountsTrimmed += 1
  }
  return { accountsTrimmed, accountsTotal: accs.length, sheetsTrimmed, sheetsTotal }
}

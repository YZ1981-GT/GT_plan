/**
 * 一键抽凭参数模型（spec voucher-sampling-subject-rules 任务 9）：每表参数草稿、请求体组装、摘要文字。
 *
 * 后端约定：`BatchRunRequest.plan` 不带 = 统一笔数；带 plan 时为 None 的字段用规则默认值。
 * `plan.cutoff.cutoff_date` 只在用户改过截止日时才传（否则后端会把项目期末写进 criteria）。
 */
export type SamplingMode = 'rule' | 'uniform' | 'custom'
export type WindowSide = 'pre' | 'post' | 'both'
export type Method = 'random' | 'mus'
export type Risk = 'low' | 'medium' | 'high'
export type Scale = '0.5' | '1' | '1.5'

export interface CutoffDraft {
  cutoff_date: string
  days_before: number
  days_after: number
  window_side: WindowSide
  exclude_closing: boolean
  amount_min: number
}

export interface PlanDraft {
  method: Method
  risk: Risk
  /** null = 按样本量表 */
  sample_size: number | null
  key_ratio: number
  key_cap: number
  key_top_n: number
  /** null = 每次随机 */
  seed: number | null
  /** 非截止表是否排除结转损益凭证；null = 按科目默认（后端 closing_default） */
  exclude_closing: boolean | null
  cutoff: CutoffDraft | null
}

export interface PlanTarget {
  item_id: string
  rule?: { kind: string; label: string; closing_default?: boolean } | null
  defaults?: Record<string, any> | null
  last_plan?: Record<string, any> | null
  cutoff_params?: Record<string, any> | null
}

export const KIND_LABELS: Readonly<Record<string, string>> = {
  detail: '细节测试', large: '大额检查', cutoff: '截止测试', post: '期后测试',
  walkthrough: '穿行测试', anchored: '按已有行', full: '小总体全查',
}
export const RISK_LABELS: Readonly<Record<Risk, string>> = { low: '低', medium: '中', high: '高' }
export const SIDE_LABELS: Readonly<Record<WindowSide, string>> = { pre: '截止日前', post: '截止日后', both: '两侧' }
export const METHOD_LABELS: Readonly<Record<Method, string>> = { random: '随机', mus: 'MUS' }

/** L8-5 期前 / 期后两张表各取固定一侧（后端 cutoff_side_fixed），不允许改取侧。 */
const FIXED_SIDE_ITEMS = new Set(['L8-5-pre-period', 'L8-5-post-period'])
export const isSideFixed = (t: PlanTarget) => FIXED_SIDE_ITEMS.has(t.item_id)
export const isCutoff = (t: PlanTarget) => t.rule?.kind === 'cutoff'
export const isWalkthrough = (t: PlanTarget) => t.rule?.kind === 'walkthrough'

const FALLBACK = { method: 'mus', risk: 'medium', key_ratio: 0.5, key_cap: 20, key_top_n: 5 } as const

function num(value: unknown, fallback: number): number {
  const n = typeof value === 'number' ? value : Number(value)
  return value == null || value === '' || !Number.isFinite(n) ? fallback : n
}
function side(value: unknown, fallback: WindowSide): WindowSide {
  return value === 'pre' || value === 'post' || value === 'both' ? value : fallback
}

function cutoffDraft(t: PlanTarget): CutoffDraft {
  const saved = t.cutoff_params || {}
  const def = t.defaults?.cutoff || {}
  return {
    cutoff_date: String(saved.cutoff_date ?? '').slice(0, 10),
    days_before: num(saved.days_before ?? def.days_before, 5),
    days_after: num(saved.days_after ?? def.days_after, 5),
    window_side: side(saved.window_side, side(def.window_side, 'both')),
    exclude_closing: typeof saved.exclude_closing === 'boolean' ? saved.exclude_closing
      : typeof def.exclude_closing === 'boolean' ? def.exclude_closing : true,
    amount_min: num(saved.amount_min ?? def.amount_min, 0),
  }
}

/** 初始草稿：规则默认值，上次确认写入的参数（last_plan）覆盖；截止参数读该表保存的 criteria。 */
export function draftFromTarget(t: PlanTarget): PlanDraft {
  const d = t.defaults || {}
  const last = t.last_plan || {}
  const pick = (key: keyof typeof FALLBACK) => last[key] ?? d[key] ?? FALLBACK[key]
  const size = last.sample_size ?? d.sample_size
  return {
    method: pick('method') === 'random' ? 'random' : 'mus',
    risk: (['low', 'medium', 'high'] as const).includes(pick('risk') as Risk) ? pick('risk') as Risk : 'medium',
    sample_size: size == null || size === '' ? null : num(size, 0),
    key_ratio: num(pick('key_ratio'), FALLBACK.key_ratio),
    key_cap: num(pick('key_cap'), FALLBACK.key_cap),
    key_top_n: num(pick('key_top_n'), FALLBACK.key_top_n),
    seed: null,
    exclude_closing: closingDraft(t, last),
    cutoff: isCutoff(t) ? cutoffDraft(t) : null,
  }
}

/** 非截止表的结转开关：上次确认的 plan 优先，否则用规则默认。截止表走 cutoff.exclude_closing。 */
function closingDraft(t: PlanTarget, last: Record<string, any>): boolean | null {
  if (isCutoff(t)) return null
  if (typeof last.exclude_closing === 'boolean') return last.exclude_closing
  const def = t.defaults?.exclude_closing
  return typeof def === 'boolean' ? def : null
}

export const hasLastPlan = (t: PlanTarget) => !!t.last_plan && typeof t.last_plan === 'object'

function cutoffChanged(a: CutoffDraft | null, b: CutoffDraft | null): boolean {
  if (!a || !b) return false
  return (Object.keys(a) as (keyof CutoffDraft)[]).some(key => a[key] !== b[key])
}

/** 参数是否与基线不同（基线 = 打开弹窗时的草稿）；用来判断改了哪张表。 */
export function draftChanged(a: PlanDraft, b: PlanDraft): boolean {
  return (['method', 'risk', 'sample_size', 'key_ratio', 'key_cap', 'key_top_n', 'seed', 'exclude_closing'] as const)
    .some(key => a[key] !== b[key]) || cutoffChanged(a.cutoff, b.cutoff)
}

/**
 * 组装单表 `plan`；统一笔数返回 null（不带 plan，后端行为不变）。
 * 按科目规则：只带与规则默认不同的字段（含沿用上次的值）与 scale；逐表自定义：参数全部显式带上。
 */
export function buildPlan(
  mode: SamplingMode, t: PlanTarget, draft: PlanDraft, baseline: PlanDraft, scale: Scale,
): Record<string, unknown> | null {
  if (mode === 'uniform') return null
  const d = { ...FALLBACK, ...(t.defaults || {}) } as Record<string, unknown>
  const plan: Record<string, unknown> = { mode }
  const keys = isWalkthrough(t) ? [] : (['method', 'risk', 'key_ratio', 'key_cap', 'key_top_n'] as const)
  // 默认值可能是数字字符串（Decimal 序列化），按数值比
  const same = (a: unknown, b: unknown) => a === b || (typeof a === 'number' && a === num(b, NaN))
  for (const key of keys) {
    if (mode === 'custom' || !same(draft[key], d[key])) plan[key] = draft[key]
  }
  if (draft.sample_size != null && (mode === 'custom' || draft.sample_size !== (d.sample_size ?? null))) {
    plan.sample_size = draft.sample_size
  }
  if (mode === 'rule' && scale !== '1') plan.scale = scale
  if (!isCutoff(t) && draft.exclude_closing != null
      && (mode === 'custom' || draft.exclude_closing !== baseline.exclude_closing)) {
    plan.exclude_closing = draft.exclude_closing
  }
  if (draft.cutoff && baseline.cutoff && cutoffChanged(draft.cutoff, baseline.cutoff)) {
    const c = draft.cutoff
    const cutoff: Record<string, unknown> = {
      days_before: c.days_before, days_after: c.days_after, window_side: isSideFixed(t) ? baseline.cutoff.window_side : c.window_side,
      exclude_closing: c.exclude_closing, amount_min: c.amount_min,
    }
    if (c.cutoff_date && c.cutoff_date !== baseline.cutoff.cutoff_date) cutoff.cutoff_date = c.cutoff_date
    plan.cutoff = cutoff
  }
  return plan
}

export function randomSeed(): number {
  return Math.floor(Math.random() * 2147483647)
}

/** 参数列摘要文字。 */
export function planSummary(t: PlanTarget, draft: PlanDraft, mode: SamplingMode): string {
  if (mode === 'uniform') return '按统一笔数'
  const parts: string[] = []
  if (isWalkthrough(t)) {
    parts.push(`穿行 ${draft.sample_size ?? '—'} 笔`)
  } else {
    parts.push(`${METHOD_LABELS[draft.method]} · 风险${RISK_LABELS[draft.risk]}`)
    parts.push(draft.sample_size == null ? '代表性样本按样本量表' : `代表性样本 ${draft.sample_size} 笔`)
    parts.push(`关键项目 重要性×${Math.round(draft.key_ratio * 100)}%、上限 ${draft.key_cap} 笔`)
  }
  const c = draft.cutoff
  if (c) {
    parts.push(`截止 ${c.cutoff_date || '项目期末'} 前 ${c.days_before} 天 / 后 ${c.days_after} 天`
      + ` · 取${SIDE_LABELS[c.window_side]}${c.exclude_closing ? ' · 排除结转' : ''}`)
  } else if (draft.exclude_closing === true) {
    parts.push('排除结转')
  } else if (draft.exclude_closing === false) {
    parts.push('含结转凭证')
  }
  return parts.join('；')
}

export interface PreviewRowLike {
  ok?: boolean
  sample_count?: number
  samples?: Array<{ voucher_date?: string | null; voucher_no?: string | null }> | null
  samples_truncated?: boolean
  plan_resolved?: Record<string, any> | null
}

/** 工作量：分录笔数与需调取的凭证张数（按日期 + 凭证号去重；样本被截断时凭证张数为下限）。 */
export function workload(rows: PreviewRowLike[]): { lines: number; vouchers: number; partial: boolean } {
  let lines = 0
  let partial = false
  const vouchers = new Set<string>()
  for (const row of rows) {
    if (!row.ok) continue
    const count = row.sample_count ?? 0
    lines += count
    const samples = row.samples || []
    if (row.samples_truncated || samples.length < count) partial = true
    for (const s of samples) vouchers.add(`${s.voucher_date ?? ''}|${s.voucher_no ?? ''}`)
  }
  return { lines, vouchers: vouchers.size, partial }
}

/** 预检结果行的抽法简述（预检进度行前缀）。 */
export function resolvedBrief(resolved: Record<string, any> | null | undefined): string {
  if (!resolved) return ''
  const kind = String(resolved.kind || '')
  const label = KIND_LABELS[kind] || kind
  if (kind === 'full' || kind === 'walkthrough') return `${label} ${resolved.sample_size_used ?? 0} 笔，`
  if (kind === 'large') return `${label}，关键项目 ${resolved.key_taken ?? 0} 笔，`
  return `${label}，关键项目 ${resolved.key_taken ?? 0} 笔 + 代表性样本 ${resolved.sample_size_used ?? 0} 笔，`
}

/** 预检里有表因项目未录重要性改按金额前 N 笔取关键项目（R2.4）。 */
export function usesTopN(resolved: Record<string, any> | null | undefined): boolean {
  if (!resolved) return false
  return resolved.threshold_source === 'top_n' || resolved.post_pass?.threshold_source === 'top_n'
}

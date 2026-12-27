/**
 * useAdjudicationAdjustmentPull — 从集中登记按科目拉取调整分录，供审定表(X-1)带入 AJE/RJE
 *
 * spec: adjustment-collaboration-and-propagation (审定表带入增强 / K12 试点)
 *
 * 与 useAdjustmentDetailPropagation(明细行按行科目码匹配)不同：审定表按科目(subject)拉取——
 * 整张审定表对应一个科目(K12=6301)，集中调整分录中命中该科目前缀的行按分录组聚合净发生额，
 * 供审定表按目标分类行分配到 AJE/RJE 列。带入后审定数变化 → 既有 substantive:adjudicated
 * 链自动推到披露表 + 附注。
 *
 * 方向语义：
 *  - direction='credit'（损益贷方/负债/权益增益）：净额 = Σ(credit - debit)
 *  - direction='debit' （资产/损益借方增益）：      净额 = Σ(debit - credit)
 */
import { ref, type Ref } from 'vue'
import { listAdjustments } from '@/services/auditPlatformApi'
import { roundCents } from '@/utils/decimal'

export interface AdjudicationAdjMatch {
  entry_group_id: string
  adjustment_no: string
  description?: string
  /** 分录组类型：aje→带入审定表 AJE 列 / rje→RJE 列 */
  adjustment_type: 'aje' | 'rje'
  source_wp_code?: string
  origin?: string
  /** 该分录组中命中 subject 科目的净发生额（按 direction 计算，损益贷方增益为正） */
  net: number
  /** 命中的科目名（用于目标分类行的智能猜测） */
  accountNames: string[]
  /**
   * 匹配项键：一个分录组的命中行按明细维度拆成几项（同维度的行合并），各项分别选目标行；
   * 只有一项时 = 分录组 id（旧调用方按组 id 记目标的写法不变）。
   */
  key?: string
  /** 这一项的明细维度（往来单位 / 项目 / 类别 / 账龄段 / 计提方式；分录行没带为空） */
  dims?: Partial<Record<'counterparty' | 'item' | 'category' | 'aging' | 'classification', string>>
}

/** 带入时按维度找目标行的优先级（与后端 adjustment_detail_dims.DIM_KEYS 同序） */
export const DIM_MATCH_ORDER = ['counterparty', 'item', 'category', 'aging', 'classification'] as const

/**
 * 归一 `Ref | getter | 值` 三形态。
 *
 * 🔴 数组与普通字符串都走「原样返回」分支（数组既非 function 也无 `value` 键）
 * ⇒ 既有传纯字符串 / `string[]` 的调用方逐字不变。
 */
export function unwrap<T>(v: Ref<T> | (() => T) | T): T {
  if (typeof v === 'function') return (v as () => T)()
  if (v && typeof v === 'object' && 'value' in (v as any)) return (v as Ref<T>).value
  return v as T
}

/** 可延迟求值的入参（与 `projectId` / `year` 同形态） */
export type Resolvable<T> = Ref<T> | (() => T) | T

export interface UseAdjudicationAdjustmentPullOptions {
  projectId: Resolvable<string>
  year: Resolvable<number>
  /**
   * 科目码前缀（如 '6301'）；可多个。
   *
   * 🔴 2026-08-07 放宽为 `Resolvable` —— 走**语义定位**的循环（H 类）科目码是
   * 逐项目解析出来的，setup 期 `htmlData` 可能还没到；传字符串快照会在
   * 「render 后到」的路径上用兜底码拉分录（H9 实证部分项目用 `2651` 族、
   * 部分用 `2601` 族，写死任一族都会在另一批项目一条都拉不到）。
   */
  subjectPrefix: Resolvable<string | string[]>
  /** 净发生额方向；默认 'credit'（损益贷方/负债/权益） */
  direction?: 'credit' | 'debit'
}

export function useAdjudicationAdjustmentPull(opts: UseAdjudicationAdjustmentPullOptions) {
  const matches = ref<AdjudicationAdjMatch[]>([])
  const loading = ref(false)

  async function load(): Promise<void> {
    const pid = unwrap(opts.projectId)
    const yr = unwrap(opts.year)
    if (!pid || !yr) return
    const rawPrefix = unwrap(opts.subjectPrefix)
    const prefixes = (Array.isArray(rawPrefix) ? rawPrefix : [rawPrefix]).filter(Boolean)
    if (!prefixes.length) return
    const direction = opts.direction ?? 'credit'
    loading.value = true
    try {
      const data: any = await listAdjustments(pid, yr, { page_size: 200 })
      const items: any[] = Array.isArray(data) ? data : (data?.items || [])
      const out: AdjudicationAdjMatch[] = []
      for (const g of items) {
        // 命中科目的行按明细维度分组（同维度合并），各组分别成一个匹配项
        const parts = new Map<string, { debit: number; credit: number; names: string[]; dims: AdjudicationAdjMatch['dims'] }>()
        for (const li of (g.line_items || [])) {
          const code = String(li.standard_account_code || '')
          if (code && prefixes.some((p) => code.startsWith(p))) {
            const dims = cleanMatchDims(li.detail_dims)
            const sig = JSON.stringify(dims)
            const part = parts.get(sig) ?? { debit: 0, credit: 0, names: [], dims }
            part.debit += Number(li.debit_amount) || 0
            part.credit += Number(li.credit_amount) || 0
            if (li.account_name) part.names.push(String(li.account_name))
            parts.set(sig, part)
          }
        }
        const kept = [...parts.values()].filter((p) => p.debit !== 0 || p.credit !== 0)
        kept.forEach((part, i) => {
          const net = direction === 'debit' ? part.debit - part.credit : part.credit - part.debit
          out.push({
            entry_group_id: g.entry_group_id,
            adjustment_no: g.adjustment_no,
            description: g.description,
            adjustment_type: String(g.adjustment_type || 'aje').toLowerCase() === 'rje' ? 'rje' : 'aje',
            source_wp_code: g.source_ref ? String(g.source_ref).split(':')[0] : undefined,
            origin: g.origin,
            net: roundCents(net),
            accountNames: part.names,
            key: kept.length > 1 ? `${g.entry_group_id}#${i + 1}` : g.entry_group_id,
            dims: part.dims,
          })
        })
      }
      matches.value = out
    } catch {
      matches.value = []
    } finally {
      loading.value = false
    }
  }

  return { matches, loading, load }
}

/** 分录行明细维度只留五个固定键的非空值（同维度的行合并成一项） */
function cleanMatchDims(raw: unknown): AdjudicationAdjMatch['dims'] {
  const out: Record<string, string> = {}
  if (raw && typeof raw === 'object') {
    for (const key of DIM_MATCH_ORDER) {
      const text = String((raw as Record<string, unknown>)[key] ?? '').trim()
      if (text) out[key] = text
    }
  }
  return out
}

const normName = (s: unknown) => String(s ?? '').replace(/[\s\u3000]/g, '')

/**
 * 定目标行：分录行带了明细维度 ⇒ 按维度精确找（往来单位 → 项目 → 类别 → 账龄段 → 计提方式，第一个恰好命中一行的为准，
 * `by: 'dims'`）；没带维度或维度都没命中 ⇒ 按名称猜（`by: 'name'`）；再兜底「其他」/ 末行（`by: 'fallback'`）。
 */
export function guessTarget(
  match: Pick<AdjudicationAdjMatch, 'description' | 'accountNames' | 'dims'>,
  rows: Array<{ rowKey: string; name: string; match?: string }>,
  opts: { fallback?: boolean } = {},
): { rowKey: string; by: 'dims' | 'name' | 'fallback' | '' } {
  if (!rows.length) return { rowKey: '', by: '' }
  const term = (r: { name: string; match?: string }) => normName(r.match ?? r.name)
  for (const key of DIM_MATCH_ORDER) {
    const wanted = normName(match.dims?.[key])
    if (!wanted) continue
    const hits = rows.filter((r) => term(r) && term(r) === wanted)
    if (hits.length === 1) return { rowKey: hits[0].rowKey, by: 'dims' }
  }
  const byName = guessTargetRowKey(match, rows, { ...opts, fallback: false })
  if (byName) return { rowKey: byName, by: 'name' }
  const fb = guessTargetRowKey(match, rows, opts)
  return { rowKey: fb, by: fb ? 'fallback' : '' }
}

/**
 * 智能猜测目标审定表行 rowKey（纯函数，可单测）：
 *  1. 分录摘要/科目名 与 某分类行名 互相包含 → 该行；
 *  2. 否则含"其他"的行；
 *  3. 否则最后一行。
 */
export function guessTargetRowKey(
  match: Pick<AdjudicationAdjMatch, 'description' | 'accountNames'>,
  /** ``match`` = 按名称猜目标时用的词（缺省用 ``name``；显示名带了分类前缀时传原始行名） */
  rows: Array<{ rowKey: string; name: string; match?: string }>,
  opts: { fallback?: boolean } = {},
): string {
  if (!rows.length) return ''
  const hay = `${match.description || ''} ${(match.accountNames || []).join(' ')}`.trim()
  if (hay) {
    // 名称最长的命中优先（「人民医院」与「阜阳市人民医院」都命中时取后者，与后端 d2_adjustment_bringin 同）
    const term = (r: { name: string; match?: string }) => (r.match ?? r.name ?? '').trim()
    const hits = rows.filter((r) => {
      const n = term(r)
      return n && (hay.includes(n) || n.includes(hay))
    })
    if (hits.length) return hits.reduce((a, b) => (term(b).length > term(a).length ? b : a)).rowKey
  }
  // 明细客户行很多时不兜底：猜不到就留空让人选（spec formula-hub-data-chain-closure §8.11）
  if (opts.fallback === false) return ''
  const other = rows.find((r) => (r.name || '').includes('其他'))
  return other ? other.rowKey : rows[rows.length - 1].rowKey
}

export default useAdjudicationAdjustmentPull

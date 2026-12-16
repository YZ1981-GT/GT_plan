/**
 * useD7CrossSheet — D7 合同负债跨Sheet联动 computed 响应式链
 *
 * 所有跨sheet数据流通过 allResponses Map 的 computed 属性实现，不走API调用。
 * 核心联动链：D7-2→D7-1(按性质聚合) / D7-2→D7-1(按账龄聚合, segment-driven)
 *            / D7-3→D7-1(调整分录按性质/账龄双分组) / D7-7→D7-2(期后结转) / D7-1→附注
 *
 * Spec: .kiro/specs/d7-contract-liabilities-enhancement/
 * Task: 4
 * Requirements: 4.1, 4.2, 4.3, 4.4, 10.1, 10.2
 */
import { computed, ref, type Ref, type ComputedRef } from 'vue'
import {
  aggregateByNature,
  aggregateAgingByKeys,
  collectAgingKeys,
  calcSubtotal,
  type DetailRow,
} from './useD7FormulaEngine'
import { PRESET_SEGMENTS, type AgingSegment } from '@/composables/useAgingConfig'
import type { ChecklistResponse } from './useD7FormData'
import { postTransferAmount } from './useD7VoucherCheck'
import { readD7AdjudicationModel } from './d7AdjudicationModel'

// ─── Types ───────────────────────────────────────────────────────────────────

export interface UseD7CrossSheetOptions {
  allResponses: Ref<Map<string, ChecklistResponse>>
  /**
   * 项目账龄配置段（来自 useAgingConfig，subject='D7'，2-period）。
   * 提供时账龄聚合/长期筛选严格按项目配置段进行（THREE_YEAR/FIVE_YEAR/CUSTOM）；
   * 未提供时从明细数据收集段 key 兜底，避免固定 4 段导致取零。
   */
  segments?: Ref<AgingSegment[]>
}

/** 按性质聚合结果（4类 × prior/current） */
export interface NatureAggregationResult {
  revenue: { prior: number; current: number }       // 预收货款
  development: { prior: number; current: number }   // 开发项目预收款
  engineering: { prior: number; current: number }   // 预收工程款
  other: { prior: number; current: number }         // 其他
}

/** 附注披露来源数据 */
export interface DisclosureSourceData {
  natureRows: Array<{ label: string; prior: number; current: number }>
  natureTotals: { prior: number; current: number }
  nonCurrentDeduction: { prior: number; current: number }
  contractLiabilityTotal: { prior: number; current: number }
}

/** ">1年" 段判定阈值（天）：dayFrom ≥ 366 视为账龄超过 1 年 */
const OVER_ONE_YEAR_DAY_FROM = 366

// ─── Helpers ─────────────────────────────────────────────────────────────────

function safeParseJsonArray(remark: string | null | undefined): any[] {
  if (!remark) return []
  try {
    const parsed = JSON.parse(remark)
    return Array.isArray(parsed) ? parsed : []
  } catch {
    return []
  }
}

function getRemark(map: Map<string, ChecklistResponse>, itemId: string): string | null {
  return map.get(itemId)?.remark ?? null
}

/** 性质类型映射：中文名→英文key */
const NATURE_TYPE_MAP: Record<string, keyof NatureAggregationResult> = {
  '预收货款': 'revenue',
  '开发项目预收款': 'development',
  '预收工程款': 'engineering',
  '其他': 'other',
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useD7CrossSheet(options: UseD7CrossSheetOptions) {
  const { allResponses, segments } = options

  const crossSheetStatus = ref<'loaded' | 'loading' | 'error'>('loaded')

  // ─── 解析 D7-2 明细行数据 ──────────────────────────────────────────────

  const detailRows = computed<any[]>(() => safeParseJsonArray(getRemark(allResponses.value, 'D7-2-rows')))

  // ─── 有效账龄段（项目配置优先，数据兜底，最终 THREE_YEAR 默认） ──────────

  const agingSegments: ComputedRef<AgingSegment[]> = computed(() => {
    if (segments?.value?.length) return segments.value
    const dataKeys = collectAgingKeys(
      detailRows.value.map(r => ({
        agingPrior: (r.agingPrior ?? null) as Record<string, number> | null,
        agingAudited: (r.agingAudited ?? null) as Record<string, number> | null,
      })),
    )
    if (!dataKeys.length) return PRESET_SEGMENTS.THREE_YEAR
    return dataKeys.map((k, i) => ({
      key: k,
      label: k,
      dayFrom: i === 0 ? 0 : OVER_ONE_YEAR_DAY_FROM,
      dayTo: null,
    }))
  })

  const agingSegmentKeys = computed<string[]>(() => agingSegments.value.map(s => s.key))

  /** 账龄超 1 年的段 key（dayFrom ≥ 366） */
  const overOneYearKeys = computed<string[]>(() =>
    agingSegments.value.filter(s => s.dayFrom >= OVER_ONE_YEAR_DAY_FROM).map(s => s.key),
  )

  // ─── D7-2 → D7-1 按性质聚合 ────────────────────────────────────────────

  const natureAggregation: ComputedRef<NatureAggregationResult> = computed(() => {
    const rows = detailRows.value
    const result: NatureAggregationResult = {
      revenue: { prior: 0, current: 0 },
      development: { prior: 0, current: 0 },
      engineering: { prior: 0, current: 0 },
      other: { prior: 0, current: 0 },
    }
    const currentAgg = aggregateByNature(rows as DetailRow[], 'endAudited')
    const priorAgg = aggregateByNature(rows as DetailRow[], 'priorAudited')
    for (const [chName, engKey] of Object.entries(NATURE_TYPE_MAP)) {
      result[engKey].current = currentAgg[chName] || 0
      result[engKey].prior = priorAgg[chName] || 0
    }
    return result
  })

  // ─── D7-2 → D7-1 按账龄聚合（segment-driven） ──────────────────────────

  /**
   * agingByKey: 按项目账龄配置段聚合期末审定(current)与期初审定(prior)，以段 key 为索引。
   * 支持 THREE_YEAR/FIVE_YEAR/CUSTOM 任意段数；行中不在配置段的旧段 key 被忽略。
   */
  const agingByKey: ComputedRef<{ current: Record<string, number>; prior: Record<string, number> }> = computed(() => {
    const rows = detailRows.value.map(r => ({
      agingPrior: (r.agingPrior ?? null) as Record<string, number> | null,
      agingAudited: (r.agingAudited ?? null) as Record<string, number> | null,
    }))
    return aggregateAgingByKeys(rows, agingSegmentKeys.value)
  })

  // 🔴 原 `adjustmentTotals`（D7-3 调整汇总表按「借方 > 0 记 AJE、否则 RJE」双分组）是 D7-1 调整的来源 ⇒ 未审取明细
  //    审定后再加一遍、借贷当成调整类型。D7-1 调整现取 D7-2 明细（已审批调整由公式管理带入），D7-3 只是汇总表，已删。

  // ─── D7-1 → 附注 审定表数据供附注引用（读审定表模型，与审定表页同一口径）────────────

  const model = computed(() => {
    const map = allResponses.value
    return readD7AdjudicationModel((id) => map.get(id)?.remark, agingSegments.value)
  })

  /**
   * @formula 取自 D7-1 审定表（按性质各行 + 合同负债合计）
   * @name 附注披露金额
   * @category 取数
   * @sheet 附注上市、附注国企
   * @id note.adjudication-for-disclosure
   * @order 10
   * @source 附注取审定数（adjudicationForDisclosure）
   */
  const adjudicationForDisclosure: ComputedRef<DisclosureSourceData> = computed(() => {
    const m = model.value
    const pc = (t: { prior: { audited: number }; current: { audited: number } }) =>
      ({ prior: t.prior.audited, current: t.current.audited })
    return {
      natureRows: m.nature.rows.map((r) => ({ label: r.label, ...pc(r) })),
      natureTotals: pc(m.nature.subtotal),
      // 🔴 原读 `…-non-current-deduction-currentAudited`（没有任何写入方，恒 0）；扣减行审定 = 手工未审 + 调整
      nonCurrentDeduction: pc(m.nature.deduction),
      contractLiabilityTotal: pc(m.nature.total),
    }
  })

  // ─── D7-7 → D7-2 期后结转合计（区② 借方；旧行的 creditAmount 经 postTransferAmount 兼容） ───

  const voucherPostTransferTotal: ComputedRef<number> = computed(() => {
    const rows = safeParseJsonArray(getRemark(allResponses.value, 'D7-7-post-rows'))
    return calcSubtotal(rows.map((r: any) => postTransferAmount(r)))
  })

  // ─── 交叉验证：性质合计 vs 账龄合计（segment-driven） ───────────────────

  /**
   * @formula 按性质合计 − 按账龄合计
   * @name 性质合计 ↔ 账龄合计交叉验证
   * @category logic_check
   * @sheet D7-1
   * @id d7-1.cross-validation
   * @order 100
   * @source 同一总额两视图应相等（容差 0.01）（crossValidation）
   */
  const crossValidation: ComputedRef<{ isConsistent: boolean; diff: number }> = computed(() => {
    const nat = natureAggregation.value
    const natureTotal = nat.revenue.current + nat.development.current +
      nat.engineering.current + nat.other.current

    const agingCur = agingByKey.value.current
    const agingTotal = Object.values(agingCur).reduce((s, v) => s + v, 0)

    const diff = natureTotal - agingTotal
    const isConsistent = Math.abs(diff) <= 0.01
    return { isConsistent, diff }
  })

  // ─── Return ────────────────────────────────────────────────────────────

  return {
    natureAggregation,
    agingByKey,
    agingSegments,
    overOneYearKeys,
    adjudicationForDisclosure,
    /** D7-1 审定表模型（审定表页与附注同读） */
    adjudicationModel: model,
    voucherPostTransferTotal,
    crossValidation,
    crossSheetStatus,
  }
}

export default useD7CrossSheet

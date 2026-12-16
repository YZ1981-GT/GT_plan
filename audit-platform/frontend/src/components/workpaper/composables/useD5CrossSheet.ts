/**
 * useD5CrossSheet — D5 应收款项融资跨Sheet联动 computed 引擎
 *
 * 通过 allResponses Map 实现跨 sheet 数据流（纯 computed 响应式链，不走 API）。
 * 数据读取模式：allResponses.get('D5-2-rows')?.remark 存 JSON 数组，try/catch 解析。
 *
 * 跨Sheet映射：
 * - D5-2 → D5-1：审定表模型 `readD5AdjudicationModel`（按类别 SUMIF 未审 / 调整 / 重分类），本文件的按类别聚合 /
 *   OCI 变动 / 审定合计 / 附注来源都从这一份派生
 * - D5-4 → D5-1：D5-4 有行时 OCI 变动期末未审 = 小计审定 - D5-4公允价值合计
 * - D5-1 → 附注：审定表数据供附注引用
 * - D5-4 合计行：票面合计/公允价值合计
 *
 * Spec: .kiro/specs/d5-receivables-financing/
 * Task: 4.1
 * Requirements: 3.1, 3.2, 3.5, 8.3
 */
import { computed, ref, type ComputedRef, type Ref } from 'vue'
import { parseNum } from './useD5FormulaEngine'
import type { ChecklistResponse } from './useD5FormData'
import { readD5AdjudicationModel } from './d5AdjudicationModel'

// ─── Types ───────────────────────────────────────────────────────────────────

export interface UseD5CrossSheetOptions {
  allResponses: Ref<Map<string, ChecklistResponse>>
}

/** D5-2 明细行原始 JSON 结构（remark 中存储） */
export interface D5DetailRowRaw {
  rowId: string
  category: string            // 类别（应收票据/应收账款）
  itemName?: string
  priorUnadjusted?: number
  priorAje?: number
  priorRje?: number
  priorAudited?: number       // F: =C+D+E
  periodIncrease?: number
  periodDecrease?: number
  endBalance?: number
  entityReclass?: number
  endUnadjusted?: number
  endAje?: number
  endRje?: number
  endAudited?: number         // O: =L+M+N
  endOciImpairment?: number
  remark?: string
}

/** D5-3 调整分录行原始 JSON 结构 */
export interface D5AdjustmentRowRaw {
  rowId: string
  description?: string
  category?: string           // 报表调整/账项调整
  reportItem?: string
  accountName?: string
  noteItem?: string
  placeholder?: string
  debitAmount?: number
  creditAmount?: number
  indexRef?: string
  remark?: string
}

/** D5-4 公允价值测算行原始 JSON 结构 */
export interface D5FairValueRowRaw {
  rowId: string
  category?: string
  itemName?: string
  billNo?: string
  faceValue?: number          // D: 票面金额
  measurementDate?: string
  maturityDate?: string
  remainingDays?: number
  discountRate?: number
  discountInterest?: number
  discountAmount?: number
  fairValue?: number          // K: 期末公允价值
  fvHierarchy?: string
  remark?: string
}

/** D5附注披露数据结构 */
export interface D5DisclosureSourceData {
  /** 应收票据审定数 */
  notesReceivable: { prior: number; current: number }
  /** 应收账款审定数 */
  accountsReceivable: { prior: number; current: number }
  /** 小计 */
  subtotal: { prior: number; current: number }
  /** OCI变动 */
  ociChange: { prior: number; current: number }
  /** 公允价值合计 */
  fairValueTotal: { prior: number; current: number }
}

// ─── Helpers ─────────────────────────────────────────────────────────────────

/**
 * 安全解析 JSON 数组字符串，失败回退空数组
 */
function safeParseRows<T>(jsonStr: string | null | undefined): T[] {
  if (!jsonStr) return []
  try {
    const parsed = JSON.parse(jsonStr)
    return Array.isArray(parsed) ? parsed : []
  } catch {
    return []
  }
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useD5CrossSheet(options: UseD5CrossSheetOptions) {
  const { allResponses } = options

  const crossSheetStatus = ref<'loaded' | 'loading' | 'error'>('loaded')

  // ─── 解析 D5-4 公允价值测算行数据 ──────────────────────────────────────

  const fairValueRows = computed<D5FairValueRowRaw[]>(() => {
    const resp = allResponses.value.get('D5-4-rows')
    return safeParseRows<D5FairValueRowRaw>(resp?.remark)
  })

  // 🔴 按类别聚合 / OCI 变动 / 审定合计 原先各自按 D5-2「审定」列重算一遍，与审定表页（D5-2 未审 + 调整分列 SUMIF）
  //    口径不同；现全部从审定表模型派生（spec d5-d6-d7-formula-hub-linkage R4 页面取数归一）。

  // ─── D5-4 公允价值合计（Requirement 3.2 前置）──────────────────────────

  /**
   * fairValueTotal: D5-4 所有行的 fairValue 汇总
   * 期末: SUM(所有行的 fairValue)
   * 期初: 暂取0（D5-4通常只测算期末，期初参考上年底稿）
   *
   * @formula Σ 各行公允价值
   * @name 公允价值合计
   * @category 计算
   * @sheet D5-4
   * @id d5-4.fair-value-total
   * @order 40
   * @source 本表测算项目的期末公允价值合计（fairValueTotal）
   */
  const fairValueTotal: ComputedRef<{ prior: number; current: number }> = computed(() => {
    let currentTotal = 0
    let priorTotal = 0

    for (const row of fairValueRows.value) {
      currentTotal += parseNum(row.fairValue)
    }

    // 期初公允价值合计：从 allResponses 获取上期存储值
    const priorResp = allResponses.value.get('D5-4-prior-fv-total')
    priorTotal = parseNum(priorResp?.remark)

    return { prior: priorTotal, current: currentTotal }
  })

  // 🔴 原 `adjustmentTotals`（D5-3 汇总表按类别累加）是 D5-1 两行调整的来源：同一笔调整同时加到「应收票据」「应收账款」，
  //    未审又取明细审定 ⇒ 调整算两遍以上。D5-1 调整现取 D5-2 明细（已审批调整由公式管理带入），D5-3 只是汇总表，已删。

  // ─── D5-1 → 附注 审定表数据供附注引用（读审定表模型，与审定表页同一口径）────────────

  const adjudicationModel = computed(() => {
    const map = allResponses.value
    return readD5AdjudicationModel((id) => map.get(id)?.remark)
  })

  const pc = (t: { prior: { audited: number }; current: { audited: number } }) =>
    ({ prior: t.prior.audited, current: t.current.audited })

  /**
   * @formula 取自 D5-1（应收票据/应收账款/小计/OCI变动/公允价值合计）
   * @name 附注披露金额
   * @category 取数
   * @sheet 附注上市、附注国企
   * @id note.adjudication-for-disclosure
   * @order 10
   * @source 附注取审定数（adjudicationForDisclosure）
   */
  const adjudicationForDisclosure: ComputedRef<D5DisclosureSourceData> = computed(() => {
    const m = adjudicationModel.value
    return {
      notesReceivable: pc(m.rows[0]),
      accountsReceivable: pc(m.rows[1]),
      subtotal: pc(m.subtotal),
      ociChange: pc(m.oci),
      fairValueTotal: pc(m.fairValueTotal),
    }
  })

  /** D5-2 → D5-1 按类别（应收票据 / 应收账款）的审定数 */
  const categoryAggregation: ComputedRef<{
    notesReceivable: { prior: number; current: number }
    accountsReceivable: { prior: number; current: number }
  }> = computed(() => ({
    notesReceivable: pc(adjudicationModel.value.rows[0]),
    accountsReceivable: pc(adjudicationModel.value.rows[1]),
  }))

  /**
   * 减：其他综合收益-公允价值变动（审定数）：D5-4 有行时期末未审 = D5-4 各行（票面 − 公允价值）合计，否则审定表手工格
   *
   * @formula D5-4 各行（票面金额 − 公允价值）合计
   * @name OCI 公允价值变动
   * @category 取数
   * @sheet D5-1
   * @id d5-1.oci-change
   * @order 30
   * @source 从 D5-4 公允价值测算取数，只计本表测算了的项目，没列入 D5-4 的明细按账面计量、不产生变动（ociChange、readD5AdjudicationModel）
   */
  const ociChange: ComputedRef<{ prior: number; current: number }> = computed(() => pc(adjudicationModel.value.oci))

  /** D5 审定合计（小计期末）；D1 侧由主入口外部注入，勾稽 D5 + D1 ≈ TB(1121+1124) */
  const d5AuditedTotal: ComputedRef<number> = computed(() => adjudicationModel.value.subtotal.current.audited)

  // ─── Return ────────────────────────────────────────────────────────────

  return {
    // D5-2 → D5-1 按类别聚合
    categoryAggregation,
    // D5-4 → D5-1 OCI变动
    ociChange,
    // D5-1 审定表模型（审定表页与附注同读）
    adjudicationModel,
    // D5-1 → 附注
    adjudicationForDisclosure,
    // D5-4 公允价值合计
    fairValueTotal,
    // D5 vs D1 跨底稿勾稽
    d5AuditedTotal,
    // 状态
    crossSheetStatus,
  }
}

export default useD5CrossSheet

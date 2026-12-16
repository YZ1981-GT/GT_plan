/**
 * useD6CrossSheet — D6 合同资产跨Sheet联动 computed 响应式链
 *
 * 所有跨sheet数据流通过 allResponses Map 的 computed 属性实现，不走API调用。
 * 核心联动链：D6-2 / D6-3 → D6-1（审定表模型 `readD6AdjudicationModel`，原值 / 坏账 / 净值都从这一份派生）
 *            / D6-8→D6-3(ECL参考) / D6-1→附注 / D6-8→附注 / D6-3→附注
 *
 * Spec: .kiro/specs/d6-contract-assets/
 * Task: 4.1
 * Requirements: 3.1, 3.2, 3.3, 3.4, 15.2, 15.3, 15.4, 16.2, 16.3, 27.1, 27.2, 27.3
 */
import { computed, ref, type Ref, type ComputedRef } from 'vue'
import { parseNum, calcSubtotal } from './useD6FormulaEngine'
import { readD6AdjudicationModel, type D6AdjudicationModel } from './d6AdjudicationModel'
import { totalOf, type Totals } from './shared/classAdjudicationModel'
import type { ChecklistResponse } from './useD6FormData'

// ─── Types ───────────────────────────────────────────────────────────────────

export interface UseD6CrossSheetOptions {
  allResponses: Ref<Map<string, ChecklistResponse>>
}

export interface BlockTotals {
  block1: { subtotal: number; deduction: number; total: number }
  block2: { subtotal: number; deduction: number; total: number }
  block3: { subtotal: number; deduction: number; total: number }
}

export interface NetValueRow {
  rowKey: string
  prior: number
  current: number
}

export interface EclReferenceValues {
  single: number
  groups: Record<string, number>
  total: number
}

export interface DisclosureSourceData {
  block1Rows: Array<{ label: string; prior: number; current: number }>
  block2Rows: Array<{ label: string; prior: number; current: number }>
  block3Rows: Array<{ label: string; prior: number; current: number }>
  blockTotals: BlockTotals
  classificationRows: Array<{
    label: string; endOriginal: number; endImpairment: number; priorOriginal: number; priorImpairment: number
  }>
}

export interface EclDisclosureData {
  singleRows: Array<{ name: string; balance: number; provision: number; lossRate: number; basis: string }>
  agingGroups: Array<{ groupName: string; rows: Array<{ aging: string; balance: number; provision: number; lossRate: number }> }>
  totalProvision: number
}

export interface ImpairmentChangeData {
  rows: Array<{
    itemName: string; priorAudited: number; provision: number; reversal: number; writeOff: number
    otherIncrease: number; otherDecrease: number; endAudited: number
  }>
  totals: { provision: number; reversal: number; writeOff: number; otherIncrease: number; otherDecrease: number }
}

// ─── Helpers ─────────────────────────────────────────────────────────────────

/** 安全解析 JSON 数组（从 remark 字段），失败返回空数组 */
function safeParseJsonArray(remark: string | null | undefined): any[] {
  if (!remark) return []
  try {
    const parsed = JSON.parse(remark)
    return Array.isArray(parsed) ? parsed : []
  } catch {
    return []
  }
}

/** 从 allResponses 中获取指定 item_id 的 remark */
function getRemark(map: Map<string, ChecklistResponse>, itemId: string): string | null {
  return map.get(itemId)?.remark ?? null
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useD6CrossSheet(options: UseD6CrossSheetOptions) {
  const { allResponses } = options

  const crossSheetStatus = ref<'loaded' | 'loading' | 'error'>('loaded')

  // ─── D6-1 审定表模型（单一来源）──────────────────────────────────────────
  // 🔴 原先这里按 D6-2 / D6-3「审定」列各自聚合一遍，审定表页再在其上叠加审定表行上的调整 ⇒ 调整算两遍；
  //    各区「减：列示于其他非流动资产」又读从来没人写的 `…-deduction-currentAudited` 键（恒 0）。现全部从审定表模型派生
  //    （spec d5-d6-d7-formula-hub-linkage §5：未审 + 调整分列 SUMIF 明细、扣减行手工）。

  const adjudicationModel = computed<D6AdjudicationModel>(() => {
    const map = allResponses.value
    return readD6AdjudicationModel((id) => map.get(id)?.remark)
  })

  const byKey = (rows: D6AdjudicationModel['gross']['rows']) => {
    const out: Record<string, { prior: number; current: number }> = {}
    for (const r of rows) out[r.rowKey] = { prior: r.prior.audited, current: r.current.audited }
    return out
  }

  /** D6-1 一、原值各行审定数（按合同类型） */
  const originalValueAggregation: ComputedRef<Record<string, { prior: number; current: number }>> = computed(
    () => byKey(adjudicationModel.value.gross.rows))

  /** D6-1 二、坏账准备各行审定数（按计提方式 single / group） */
  const impairmentAggregation: ComputedRef<Record<string, { prior: number; current: number }>> = computed(
    () => byKey(adjudicationModel.value.provision.rows))

  // ─── D6-1 三区块小计（原值/坏账/净值，期末审定）────────────────────────────

  const blockTotals: ComputedRef<BlockTotals> = computed(() => {
    const m = adjudicationModel.value
    const pick = (subtotal: Totals, deduction: Totals, total: Totals) => ({
      subtotal: subtotal.current.audited, deduction: deduction.current.audited, total: total.current.audited,
    })
    return {
      block1: pick(m.gross.subtotal, totalOf([m.gross.deduction]), m.gross.total),
      block2: pick(m.provision.subtotal, totalOf([m.provision.deduction]), m.provision.total),
      block3: pick(m.net.subtotal, m.net.deduction, m.net.total),
    }
  })

  // ─── 净值=原值-坏账（逐行+小计+非流动+合计）─────────────────────────────

  const netValueRows: ComputedRef<NetValueRow[]> = computed(() => {
    const net = adjudicationModel.value.net
    const pc = (rowKey: string, t: Totals) => ({ rowKey, prior: t.prior.audited, current: t.current.audited })
    return [
      ...net.rows.map((r) => pc(r.rowKey, r)),
      pc('subtotal', net.subtotal), pc('deduction', net.deduction), pc('total', net.total),
    ]
  })

  // ─── D6-8 → D6-3 ECL应计提参考值 ──────────────────────────────────────

  const eclReferenceValues: ComputedRef<EclReferenceValues> = computed(() => {
    const map = allResponses.value
    const singleRows = safeParseJsonArray(getRemark(map, 'D6-8-single-rows'))
    const groupsData = safeParseJsonArray(getRemark(map, 'D6-8-groups'))

    // 单项合计
    const singleTotal = calcSubtotal(singleRows.map((r: any) => parseNum(r.expectedProvision)))

    // 各组合小计
    const groups: Record<string, number> = {}
    for (const group of groupsData) {
      const groupName = group.groupName || group.groupId || 'default'
      const groupRows: any[] = Array.isArray(group.rows) ? group.rows : []
      groups[groupName] = calcSubtotal(groupRows.map((r: any) => parseNum(r.expectedProvision)))
    }

    // 总计
    const groupsTotal = calcSubtotal(Object.values(groups))
    const total = singleTotal + groupsTotal

    return { single: singleTotal, groups, total }
  })

  /**
   * D6-8 ECL应计提 vs D6-3 账面减值余额差异告警
   *
   * @formula D6-8 ECL 应计提合计 − D6-3 账面减值合计
   * @name D6-8 应计提 ↔ D6-3 账面减值差异
   * @category logic_check
   * @sheet D6-8
   * @id d6-8.ecl-vs-impairment-diff
   * @order 40
   * @source 差异>1元视为重大（eclVsImpairmentDiff）
   */
  const eclVsImpairmentDiff: ComputedRef<{ diff: number; isSignificant: boolean }> = computed(() => {
    const eclTotal = eclReferenceValues.value.total
    const impTotal = blockTotals.value.block2.subtotal
    const diff = eclTotal - impTotal
    // >1元视为重大差异
    const isSignificant = Math.abs(diff) > 1
    return { diff, isSignificant }
  })

  /** D6-2中"1年以上收款权"合计 → D6-1非流动扣减参考值 */
  const nonCurrentTotal: ComputedRef<{ prior: number; current: number }> = computed(() => {
    const rows = safeParseJsonArray(getRemark(allResponses.value, 'D6-2-rows'))
    const currentTotal = calcSubtotal(rows.map((r: any) => parseNum(r.receivableAbove1y)))
    // 期初暂用priorAudited对应行的receivableAbove1y(若有)
    const priorTotal = calcSubtotal(rows.map((r: any) => parseNum(r.receivableAbove1y)))
    return { prior: priorTotal, current: currentTotal }
  })

  // 🔴 原 `adjustmentTotals`（D6-4 借方合计当 AJE、贷方合计当 RJE）已删：D6-4 只是调整汇总表，D6-1 的调整取
  //    D6-2 / D6-3 明细（已审批调整由公式管理带入），再汇总 D6-4 会重复计。

  // ─── 三区块交叉验证 ───────────────────────────────────────────────────

  /**
   * @formula 净值合计 − (原值合计 − 坏账合计)
   * @name 净值交叉验证
   * @category logic_check
   * @sheet D6-1
   * @id d6-1.net-value-validation
   * @order 90
   * @source 三区块勾稽（容差 0.01）（netValueValidation）
   */
  const netValueValidation: ComputedRef<{ isValid: boolean; diff: number }> = computed(() => {
    const totals = blockTotals.value
    const diff = totals.block3.total - (totals.block1.total - totals.block2.total)
    const isValid = Math.abs(diff) <= 0.01
    return { isValid, diff }
  })

  // ─── D6-1 → 附注 ─────────────────────────────────────────────────────

  /**
   * @formula 取自 D6-1 三区块（原值/坏账/净值）审定数
   * @name 附注披露金额
   * @category 取数
   * @sheet 附注上市、附注国企
   * @id note.adjudication-for-disclosure
   * @order 10
   * @source 附注取审定数（adjudicationForDisclosure）
   */
  const adjudicationForDisclosure: ComputedRef<DisclosureSourceData> = computed(() => {
    const m = adjudicationModel.value
    const pc = (r: { label: string; prior: { audited: number }; current: { audited: number } }) =>
      ({ label: r.label, prior: r.prior.audited, current: r.current.audited })
    const provisionOf = (rowKey: string) => m.provision.rows.find((r) => r.rowKey === rowKey)
    const grossOf = (rowKey: string) => m.gross.rows.find((r) => r.rowKey === rowKey)
    return {
      block1Rows: m.gross.rows.map(pc),
      block2Rows: m.provision.rows.map(pc),
      block3Rows: m.net.rows.map(pc),
      blockTotals: blockTotals.value,
      // 附注 (1) 合同资产情况：与 D6-1 三、净值同一行键对齐（原值行按合同类型、坏账行按计提方式，二者对不上时各自成行）
      classificationRows: m.net.rows.map((r) => ({
        label: r.label,
        endOriginal: grossOf(r.rowKey)?.current.audited ?? 0,
        endImpairment: provisionOf(r.rowKey)?.current.audited ?? 0,
        priorOriginal: grossOf(r.rowKey)?.prior.audited ?? 0,
        priorImpairment: provisionOf(r.rowKey)?.prior.audited ?? 0,
      })),
    }
  })

  // ─── D6-8 → 附注 ─────────────────────────────────────────────────────

  /**
   * @formula 取自 D6-8 单项/组合应计提
   * @name ECL 减值披露
   * @category 取数
   * @sheet 附注上市
   * @id note.ecl-for-disclosure
   * @order 30
   * @source 附注 ECL 取数（eclForDisclosure）
   */
  const eclForDisclosure: ComputedRef<EclDisclosureData> = computed(() => {
    const map = allResponses.value
    const singleRows = safeParseJsonArray(getRemark(map, 'D6-8-single-rows'))
    const groupsData = safeParseJsonArray(getRemark(map, 'D6-8-groups'))

    const mappedSingle = singleRows.map((r: any) => ({
      name: r.debtorName || '',
      balance: parseNum(r.auditedBalance),
      provision: parseNum(r.expectedProvision),
      lossRate: parseNum(r.lossRate),
      basis: r.basis || '',
    }))

    const mappedGroups = groupsData.map((g: any) => ({
      groupName: g.groupName || g.groupId || '',
      rows: (Array.isArray(g.rows) ? g.rows : []).map((r: any) => ({
        aging: r.agingBand || r.aging || '',
        balance: parseNum(r.auditedBalance),
        provision: parseNum(r.expectedProvision),
        lossRate: parseNum(r.lossRate),
      })),
    }))

    const totalProvision = eclReferenceValues.value.total

    return { singleRows: mappedSingle, agingGroups: mappedGroups, totalProvision }
  })

  // ─── D6-3 → 附注（计提/转回/核销变动）─────────────────────────────────

  /**
   * @formula 取自 D6-3 计提/转回/核销
   * @name 减值变动披露
   * @category 取数
   * @sheet 附注上市、附注国企
   * @id note.impairment-changes-for-disclosure
   * @order 40
   * @source 附注减值变动取数（impairmentChangesForDisclosure）
   */
  const impairmentChangesForDisclosure: ComputedRef<ImpairmentChangeData> = computed(() => {
    const rows = safeParseJsonArray(getRemark(allResponses.value, 'D6-3-rows'))

    // 审定口径：期初 = 期初审定、期末 = 期末审定；期末审计调整（补提 / 冲回）并入本期计提。
    // 两版附注变动表都只有 计提 / 转回 / 核销 三列 ⇒ 其他增减与期初调整也并入计提，
    // 使「期初 + 计提 − 转回 − 核销 = 期末」逐行成立（同 D2 国企变动表）
    const mapped = rows.map((r: any) => ({
      itemName: r.itemName || '',
      priorAudited: parseNum(r.priorAudited),
      endAudited: parseNum(r.endAudited),
      provision: parseNum(r.provision) + parseNum(r.endAje) + parseNum(r.endRje)
        + parseNum(r.otherIncrease) - parseNum(r.otherDecrease) - parseNum(r.priorAje) - parseNum(r.priorRje),
      reversal: parseNum(r.reversal),
      writeOff: parseNum(r.writeOff),
      otherIncrease: parseNum(r.otherIncrease),
      otherDecrease: parseNum(r.otherDecrease),
    }))

    const totals = {
      provision: calcSubtotal(mapped.map(r => r.provision)),
      reversal: calcSubtotal(mapped.map(r => r.reversal)),
      writeOff: calcSubtotal(mapped.map(r => r.writeOff)),
      otherIncrease: calcSubtotal(mapped.map(r => r.otherIncrease)),
      otherDecrease: calcSubtotal(mapped.map(r => r.otherDecrease)),
    }

    return { rows: mapped, totals }
  })

  // ─── Return ────────────────────────────────────────────────────────────

  return {
    originalValueAggregation,
    impairmentAggregation,
    blockTotals,
    netValueRows,
    eclReferenceValues,
    eclVsImpairmentDiff,
    nonCurrentTotal,
    adjudicationModel,
    netValueValidation,
    adjudicationForDisclosure,
    eclForDisclosure,
    impairmentChangesForDisclosure,
    crossSheetStatus,
  }
}

export default useD6CrossSheet

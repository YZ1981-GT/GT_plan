/**
 * useI1Adjudication — I1 审定表 composable
 *
 * 三区块固定行结构：
 *   一、无形资产-原值（1701，借方/资产类）：分类行 + 小计
 *   二、累计摊销（1702，贷方/备抵类）：分类行 + 小计
 *   三、减值准备（1703，贷方/备抵类）：分类行 + 小计
 *   末行：无形资产净值合计 = 原值小计 - 摊销小计 - 减值小计
 *
 * 列：项目 | 期初余额 | 本期增加 | 本期减少 | 期末余额 | 未审数 | AJE | RJE | 审定数
 *
 * 公式引擎接入：
 * - 审定数 = 未审 + AJE + RJE (calcAuditedAmount)
 * - 原值(1701): 期末 = 期初 + 增加 - 减少 (calcAssetEndBalance)
 * - 摊销/减值(1702/1703): 期末 = 期初 + 贷方 - 借方 (calcContraEndBalance)
 * - 三角勾稽: calcTriangleReconciliation(begin, increase, decrease, end) === 0
 * - 净值: calcNetValue(原值小计, 摊销小计, 减值小计)
 *
 * Spec: .kiro/specs/i1-intangible-assets/
 * Task: 3.3
 * Requirements: 2.1-2.11
 */
import { ref, computed, watch, type Ref, type ComputedRef } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '@/services/apiProxy'
import type { ChecklistItem, TbData } from './useI1FormData'
import {
  calcAuditedAmount,
  calcAssetEndBalance,
  calcContraEndBalance,
  calcTriangleReconciliation,
  calcSubtotal,
  calcNetValue,
  calcChangeRate,
} from './useI1FormulaEngine'
import { I1_DEFAULT_CATEGORIES as _I1_CATEGORY_SLOTS } from './i1CategoryScope'
import { I1_AMORT_FALLBACK, I1_GROSS_FALLBACK_STANDARD, I1_IMPAIR_FALLBACK } from './i1AccountScope'
import { roundCents } from '@/utils/decimal'

// ─── Types ───────────────────────────────────────────────────────────────────

/** 审定表从 I1-2 带入模式（对齐 H8/H9） */
export type I1FillMode = 'book' | 'full'

/** 审定表行 */
export interface I1AdjudicationRow {
  rowId: string
  category: string            // 项目名称/分类
  beginBalance: number        // 期初余额
  increase: number            // 本期增加
  decrease: number            // 本期减少
  endBalance: number          // 期末余额（公式列）
  unadjusted: number          // 未审数
  aje: number                 // AJE调整
  rje: number                 // RJE重分类
  audited: number             // 审定数（公式列）
  isSubtotal?: boolean        // 小计行标记
  isEditable?: boolean        // 可编辑标记
  /** 明细表 I1-2 关联字段（后端 formula_hub.table_linkage 写入，spec formula-hub-data-chain-closure R5）：只读、原样保留 */
  detailAudited?: number
  detailUnadjusted?: number
  detailBegin?: number
  detailDiff?: number
  detailMissing?: boolean
}

/** 后端关联写入、前端原样保留的字段（保存时不能丢） */
const LINKAGE_FIELDS = [
  'detailAudited', 'detailUnadjusted', 'detailBegin', 'detailIncrease', 'detailDecrease', 'detailDiff', 'detailMissing',
] as const

/** 四、净值（按分类 + 变动额/率，对齐 Excel） */
export interface I1NetValueRow {
  rowId: string
  category: string
  beginNet: number
  endNet: number
  changeAmount: number
  changeRate: number | null
  isSignificant: boolean
  explanation: string
  isSubtotal?: boolean
}

/** Excel 审计说明事项(1)(2)(3) */
export interface I1QualitativeNotes {
  /** (1) 净值重大变动原因（变动率≥30%） */
  fluctuation: string
  /** (2) 使用寿命不确定无形资产的判断依据 */
  indefiniteLife: string
  /** (3) 权属、抵押情况说明 */
  ownershipPledge: string
}

/** 三角勾稽校验结果 */
export interface I1ReconciliationResult {
  rowId: string
  layer: string               // '原值' | '累计摊销' | '减值准备'
  category: string            // 行项目名称
  difference: number          // 差额（0=平衡）
  isBalanced: boolean
}

/** TB差异行 */
export interface I1DifferenceRow {
  label: string
  accountCode: string
  audited: number
  tbAmount: number
  difference: number
}

/** 区块类型 */
export type I1BlockType = 'cost' | 'amort' | 'impairment'

// ─── Constants ───────────────────────────────────────────────────────────────

/**
 * 对齐 Excel 审定表分类（含住房使用权/矿产权/数据资源）。
 * 🔴 CD-1 收敛：从 i1CategoryScope.I1_DEFAULT_CATEGORIES 派生，不再独立维护字面量。
 * 保持 `as const` 语义兼容现有引用（导出名不变）。
 */
export const I1_DEFAULT_CATEGORIES = _I1_CATEGORY_SLOTS.map(c => c.label) as unknown as readonly string[]

const DEFAULT_COST_CATEGORIES = [...I1_DEFAULT_CATEGORIES]
const DEFAULT_AMORT_CATEGORIES = [...I1_DEFAULT_CATEGORIES]
const DEFAULT_IMPAIRMENT_CATEGORIES = [...I1_DEFAULT_CATEGORIES]

/** 净值变动率阈值（%），对齐 Excel「主要原因」提示 */
export const I1_CHANGE_RATE_THRESHOLD = 30

const ITEM_PREFIX = 'I1-adj'
const ITEM_ID_DETAIL = 'I1-2-rows'
const QUAL_KEY = `${ITEM_PREFIX}-qual-notes`
const NET_EXPLAIN_KEY = `${ITEM_PREFIX}-net-explanations`

// ─── Composable ──────────────────────────────────────────────────────────────

/**
 * I1 三段的科目码（本项目报表取数口径；宿主按 render 下发的 `tb_source_codes` 取）。
 * 某段本项目确实没有科目时传空数组；不传整个对象时三段都用标准码 1701 / 1702 / 1703。
 */
export interface I1SegmentAccountCodes {
  cost: readonly string[]
  amortization: readonly string[]
  impairment: readonly string[]
}

type I1Segment = keyof I1SegmentAccountCodes

export function useI1Adjudication(
  wpId: Ref<string>,
  projectId: Ref<string>,
  allResponses: Ref<Map<string, ChecklistItem>>,
  options?: {
    tbData?: Ref<TbData>
    crossSheetCostAudited?: Ref<number | undefined>
    crossSheetAmortAudited?: Ref<number | undefined>
    crossSheetImpairAudited?: Ref<number | undefined>
    onSave?: (itemId: string, value: any) => void
    /** 三段科目码（见 I1SegmentAccountCodes）；审定表各段只有合计数，每段恰好一个码才能发布该段 */
    accountCodes?: Ref<I1SegmentAccountCodes> | ComputedRef<I1SegmentAccountCodes>
  },
) {
  // ─── 三段科目口径 ──────────────────────────────────────────────────────────

  const segmentCodes = computed<Record<I1Segment, string[]>>(() => {
    const src = options?.accountCodes?.value
    const norm = (list: readonly string[] | undefined, fallback: string): string[] =>
      [...new Set((list ?? [fallback]).map((code) => String(code ?? '').trim()).filter(Boolean))]
    return {
      cost: norm(src?.cost, I1_GROSS_FALLBACK_STANDARD),
      amortization: norm(src?.amortization, I1_AMORT_FALLBACK),
      impairment: norm(src?.impairment, I1_IMPAIR_FALLBACK),
    }
  })

  /** 「科目名(码)」；该段没有科目时只显示科目名 */
  function _segmentLabel(name: string, codes: readonly string[]): string {
    return codes.length ? `${name}(${codes.join('、')})` : name
  }

  /** I1-3 分录行属于哪一段（按三段口径码前缀；都不属于返回 null） */
  function _segmentOfCode(code: string): I1Segment | null {
    const c = String(code || '').trim()
    if (!c) return null
    const codes = segmentCodes.value
    const hit = (list: readonly string[]) => list.some((p) => c === p || c.startsWith(p))
    if (hit(codes.cost)) return 'cost'
    if (hit(codes.amortization)) return 'amortization'
    if (hit(codes.impairment)) return 'impairment'
    return null
  }

  // ─── State ─────────────────────────────────────────────────────────────────

  /** 区块一：无形资产-原值（1701借方/资产类） */
  const costRows = ref<I1AdjudicationRow[]>([])
  /** 区块二：累计摊销（1702贷方/备抵类） */
  const amortRows = ref<I1AdjudicationRow[]>([])
  /** 区块三：减值准备（1703贷方/备抵类） */
  const impairmentRows = ref<I1AdjudicationRow[]>([])
  /** 审计说明 */
  const auditNote = ref('')
  /** 审计结论 */
  const auditConclusion = ref('')
  /** Excel 说明事项(1)(2)(3) */
  const qualitativeNotes = ref<I1QualitativeNotes>({
    fluctuation: '',
    indefiniteLife: '',
    ownershipPledge: '',
  })
  /** 净值分类变动说明 */
  const changeExplanations = ref<Record<string, string>>({})

  // ─── Load from allResponses ────────────────────────────────────────────────

  function _loadRows(): void {
    const costData = _getJson(`${ITEM_PREFIX}-cost-rows`)
    const amortData = _getJson(`${ITEM_PREFIX}-amort-rows`)
    const impairData = _getJson(`${ITEM_PREFIX}-impair-rows`)

    if (Array.isArray(costData) && costData.length > 0) {
      costRows.value = costData.map(_normalizeRow)
    } else {
      costRows.value = _buildDefaultRows(DEFAULT_COST_CATEGORIES, 'cost')
    }

    if (Array.isArray(amortData) && amortData.length > 0) {
      amortRows.value = amortData.map(_normalizeRow)
    } else {
      amortRows.value = _buildDefaultRows(DEFAULT_AMORT_CATEGORIES, 'amort')
    }

    if (Array.isArray(impairData) && impairData.length > 0) {
      impairmentRows.value = impairData.map(_normalizeRow)
    } else {
      impairmentRows.value = _buildDefaultRows(DEFAULT_IMPAIRMENT_CATEGORIES, 'impairment')
    }

    auditNote.value = _getString(`${ITEM_PREFIX}-audit-note`)
    auditConclusion.value = _getString(`${ITEM_PREFIX}-audit-conclusion`)

    const qual = _getJson(QUAL_KEY)
    if (qual && typeof qual === 'object') {
      qualitativeNotes.value = {
        fluctuation: String(qual.fluctuation ?? ''),
        indefiniteLife: String(qual.indefiniteLife ?? ''),
        ownershipPledge: String(qual.ownershipPledge ?? ''),
      }
    }
    const explains = _getJson(NET_EXPLAIN_KEY)
    changeExplanations.value =
      explains && typeof explains === 'object' && !Array.isArray(explains)
        ? { ...explains }
        : {}
  }

  function _getJson(itemId: string): any {
    const item = allResponses.value.get(itemId)
    if (!item) return null
    const raw = item.remark ?? item.conclusion
    if (!raw) return null
    try { return JSON.parse(raw) } catch { return null }
  }

  function _getString(itemId: string): string {
    const item = allResponses.value.get(itemId)
    return (item?.remark ?? item?.conclusion ?? '') as string
  }

  function _normalizeRow(raw: any): I1AdjudicationRow {
    const row = _baseRow(raw)
    for (const field of LINKAGE_FIELDS) {
      if (raw[field] !== undefined) (row as any)[field] = raw[field]
    }
    return row
  }

  function _baseRow(raw: any): I1AdjudicationRow {
    return {
      rowId: raw.rowId ?? `row-${Math.random().toString(36).slice(2, 10)}`,
      category: raw.category ?? '',
      beginBalance: Number(raw.beginBalance) || 0,
      increase: Number(raw.increase) || 0,
      decrease: Number(raw.decrease) || 0,
      endBalance: Number(raw.endBalance) || 0,
      unadjusted: Number(raw.unadjusted) || 0,
      aje: Number(raw.aje) || 0,
      rje: Number(raw.rje) || 0,
      audited: Number(raw.audited) || 0,
      isSubtotal: raw.isSubtotal ?? false,
      isEditable: raw.isEditable ?? true,
    }
  }

  function _buildDefaultRows(categories: string[], block: I1BlockType): I1AdjudicationRow[] {
    const prefix = block === 'cost' ? 'c' : block === 'amort' ? 'a' : 'i'
    const rows: I1AdjudicationRow[] = categories.map((cat) => ({
      rowId: `row-${prefix}-${cat}`,
      category: cat,
      beginBalance: 0, increase: 0, decrease: 0, endBalance: 0,
      unadjusted: 0, aje: 0, rje: 0, audited: 0,
      isSubtotal: false, isEditable: true,
    }))
    // 小计行
    const subtotalLabel = block === 'cost'
      ? '无形资产-原值小计'
      : block === 'amort'
        ? '累计摊销小计'
        : '减值准备小计'
    rows.push({
      rowId: `row-${prefix}-subtotal`,
      category: subtotalLabel,
      beginBalance: 0, increase: 0, decrease: 0, endBalance: 0,
      unadjusted: 0, aje: 0, rje: 0, audited: 0,
      isSubtotal: true, isEditable: false,
    })
    return rows
  }

  // ─── Computed: 小计行（三区块各一） ────────────────────────────────────────

  const costSubtotal = computed<I1AdjudicationRow>(() => {
    const detail = costRows.value.filter((r) => !r.isSubtotal)
    return {
      rowId: 'row-c-subtotal',
      category: '无形资产-原值小计',
      beginBalance: calcSubtotal(detail.map((r) => r.beginBalance)),
      increase: calcSubtotal(detail.map((r) => r.increase)),
      decrease: calcSubtotal(detail.map((r) => r.decrease)),
      endBalance: calcSubtotal(detail.map((r) => r.endBalance)),
      unadjusted: calcSubtotal(detail.map((r) => r.unadjusted)),
      aje: calcSubtotal(detail.map((r) => r.aje)),
      rje: calcSubtotal(detail.map((r) => r.rje)),
      audited: calcSubtotal(detail.map((r) => r.audited)),
      isSubtotal: true,
      isEditable: false,
    }
  })

  const amortSubtotal = computed<I1AdjudicationRow>(() => {
    const detail = amortRows.value.filter((r) => !r.isSubtotal)
    return {
      rowId: 'row-a-subtotal',
      category: '累计摊销小计',
      beginBalance: calcSubtotal(detail.map((r) => r.beginBalance)),
      increase: calcSubtotal(detail.map((r) => r.increase)),
      decrease: calcSubtotal(detail.map((r) => r.decrease)),
      endBalance: calcSubtotal(detail.map((r) => r.endBalance)),
      unadjusted: calcSubtotal(detail.map((r) => r.unadjusted)),
      aje: calcSubtotal(detail.map((r) => r.aje)),
      rje: calcSubtotal(detail.map((r) => r.rje)),
      audited: calcSubtotal(detail.map((r) => r.audited)),
      isSubtotal: true,
      isEditable: false,
    }
  })

  const impairmentSubtotal = computed<I1AdjudicationRow>(() => {
    const detail = impairmentRows.value.filter((r) => !r.isSubtotal)
    return {
      rowId: 'row-i-subtotal',
      category: '减值准备小计',
      beginBalance: calcSubtotal(detail.map((r) => r.beginBalance)),
      increase: calcSubtotal(detail.map((r) => r.increase)),
      decrease: calcSubtotal(detail.map((r) => r.decrease)),
      endBalance: calcSubtotal(detail.map((r) => r.endBalance)),
      unadjusted: calcSubtotal(detail.map((r) => r.unadjusted)),
      aje: calcSubtotal(detail.map((r) => r.aje)),
      rje: calcSubtotal(detail.map((r) => r.rje)),
      audited: calcSubtotal(detail.map((r) => r.audited)),
      isSubtotal: true,
      isEditable: false,
    }
  })

  /** 无形资产净值合计 = 原值小计审定 - 摊销小计审定 - 减值小计审定 */
  const netValueAudited = computed(() =>
    calcNetValue(costSubtotal.value.audited, amortSubtotal.value.audited, impairmentSubtotal.value.audited),
  )

  const netValueBegin = computed(() =>
    calcNetValue(
      costSubtotal.value.beginBalance,
      amortSubtotal.value.beginBalance,
      impairmentSubtotal.value.beginBalance,
    ),
  )

  /** 净值行对象（用于渲染合计行） */
  const netValueRow = computed<I1AdjudicationRow>(() => ({
    rowId: 'row-net-value',
    category: '无形资产净值合计',
    beginBalance: netValueBegin.value,
    increase: calcNetValue(costSubtotal.value.increase, amortSubtotal.value.increase, impairmentSubtotal.value.increase),
    decrease: calcNetValue(costSubtotal.value.decrease, amortSubtotal.value.decrease, impairmentSubtotal.value.decrease),
    endBalance: calcNetValue(costSubtotal.value.endBalance, amortSubtotal.value.endBalance, impairmentSubtotal.value.endBalance),
    unadjusted: calcNetValue(costSubtotal.value.unadjusted, amortSubtotal.value.unadjusted, impairmentSubtotal.value.unadjusted),
    aje: calcNetValue(costSubtotal.value.aje, amortSubtotal.value.aje, impairmentSubtotal.value.aje),
    rje: calcNetValue(costSubtotal.value.rje, amortSubtotal.value.rje, impairmentSubtotal.value.rje),
    audited: netValueAudited.value,
    isSubtotal: true,
    isEditable: false,
  }))

  /**
   * 四、净值：按分类派生 + 变动额/率（对齐 Excel）
   *
   * @formula 期末净值审定 − 期初净值
   * @name 净值变动额
   * @category 计算
   * @sheet I1-1
   * @id i1-1.net-rows
   * @order 60
   * @source 四、净值按分类变动额（.）（netRows、changeAmount）
   */
  const netRows = computed<I1NetValueRow[]>(() => {
    const byCat = (rows: I1AdjudicationRow[]) => {
      const m = new Map<string, I1AdjudicationRow>()
      for (const r of rows.filter((x) => !x.isSubtotal)) m.set(r.category, r)
      return m
    }
    const costs = byCat(costRows.value)
    const amorts = byCat(amortRows.value)
    const impairs = byCat(impairmentRows.value)
    const cats = [
      ...new Set([
        ...costs.keys(),
        ...amorts.keys(),
        ...impairs.keys(),
        ...DEFAULT_COST_CATEGORIES,
      ]),
    ]

    const detail: I1NetValueRow[] = cats.map((cat) => {
      const c = costs.get(cat)
      const a = amorts.get(cat)
      const i = impairs.get(cat)
      const beginNet = calcNetValue(c?.beginBalance ?? 0, a?.beginBalance ?? 0, i?.beginBalance ?? 0)
      const endNet = calcNetValue(c?.audited ?? 0, a?.audited ?? 0, i?.audited ?? 0)
      const changeAmount = endNet - beginNet
      const changeRate = calcChangeRate(endNet, beginNet)
      return {
        rowId: `row-n-${cat}`,
        category: cat,
        beginNet,
        endNet,
        changeAmount,
        changeRate,
        isSignificant: changeRate != null && Math.abs(changeRate) >= I1_CHANGE_RATE_THRESHOLD,
        explanation: changeExplanations.value[cat] || '',
        isSubtotal: false,
      }
    })

    const beginNet = calcSubtotal(detail.map((r) => r.beginNet))
    const endNet = calcSubtotal(detail.map((r) => r.endNet))
    const changeAmount = endNet - beginNet
    const changeRate = calcChangeRate(endNet, beginNet)
    detail.push({
      rowId: 'row-n-subtotal',
      category: '净值合计',
      beginNet,
      endNet,
      changeAmount,
      changeRate,
      isSignificant: changeRate != null && Math.abs(changeRate) >= I1_CHANGE_RATE_THRESHOLD,
      explanation: '',
      isSubtotal: true,
    })
    return detail
  })

  const significantNetChanges = computed(() =>
    netRows.value.filter((r) => !r.isSubtotal && r.isSignificant),
  )

  // ─── Computed: 三角勾稽校验（每行+三区块小计） ─────────────────────────────

  /**
   * 三角勾稽校验：
   * - 原值(1701资产类)：期末 = 期初 + 增加 - 减少
   * - 摊销(1702备抵类)：期末 = 期初 + 贷方(增加) - 借方(减少)
   * - 减值(1703备抵类)：期末 = 期初 + 贷方(增加) - 借方(减少)
   *
   * 注意：对备抵类，increase列即贷方发生(计提/增加)，decrease列即借方发生(转回/减少)
   * 因此三角勾稽公式统一为：end - (begin + increase - decrease) === 0
   */
  const reconciliationResults = computed<I1ReconciliationResult[]>(() => {
    const results: I1ReconciliationResult[] = []

    // 原值区块各行校验
    for (const row of costRows.value.filter((r) => !r.isSubtotal)) {
      const diff = calcTriangleReconciliation(row.beginBalance, row.increase, row.decrease, row.endBalance)
      results.push({
        rowId: row.rowId,
        layer: '原值',
        category: row.category,
        difference: diff,
        isBalanced: Math.abs(diff) < 0.01,
      })
    }
    // 原值小计勾稽
    const cs = costSubtotal.value
    const csDiff = calcTriangleReconciliation(cs.beginBalance, cs.increase, cs.decrease, cs.endBalance)
    results.push({
      rowId: cs.rowId,
      layer: '原值',
      category: cs.category,
      difference: csDiff,
      isBalanced: Math.abs(csDiff) < 0.01,
    })

    // 摊销区块各行校验
    for (const row of amortRows.value.filter((r) => !r.isSubtotal)) {
      const diff = calcTriangleReconciliation(row.beginBalance, row.increase, row.decrease, row.endBalance)
      results.push({
        rowId: row.rowId,
        layer: '累计摊销',
        category: row.category,
        difference: diff,
        isBalanced: Math.abs(diff) < 0.01,
      })
    }
    // 摊销小计勾稽
    const as = amortSubtotal.value
    const asDiff = calcTriangleReconciliation(as.beginBalance, as.increase, as.decrease, as.endBalance)
    results.push({
      rowId: as.rowId,
      layer: '累计摊销',
      category: as.category,
      difference: asDiff,
      isBalanced: Math.abs(asDiff) < 0.01,
    })

    // 减值区块各行校验
    for (const row of impairmentRows.value.filter((r) => !r.isSubtotal)) {
      const diff = calcTriangleReconciliation(row.beginBalance, row.increase, row.decrease, row.endBalance)
      results.push({
        rowId: row.rowId,
        layer: '减值准备',
        category: row.category,
        difference: diff,
        isBalanced: Math.abs(diff) < 0.01,
      })
    }
    // 减值小计勾稽
    const is = impairmentSubtotal.value
    const isDiff = calcTriangleReconciliation(is.beginBalance, is.increase, is.decrease, is.endBalance)
    results.push({
      rowId: is.rowId,
      layer: '减值准备',
      category: is.category,
      difference: isDiff,
      isBalanced: Math.abs(isDiff) < 0.01,
    })

    return results
  })

  /** 三区块勾稽总体是否平衡 */
  const isAllReconciled = computed(() =>
    reconciliationResults.value.every((r) => r.isBalanced),
  )

  // ─── Computed: TB取数行 + 差异行（Req 2.9）────────────────────────────────

  /** TB取数行：从 tbData 读取各科目未审数/审定数 */
  const tbRow = computed(() => {
    const tb = options?.tbData?.value ?? {
      unadjusted1701: 0, audited1701: 0,
      unadjusted1702: 0, audited1702: 0,
      unadjusted1703: 0, audited1703: 0,
    }
    return {
      cost: { unadjusted: tb.unadjusted1701, audited: tb.audited1701 },
      amort: { unadjusted: tb.unadjusted1702, audited: tb.audited1702 },
      impairment: { unadjusted: tb.unadjusted1703, audited: tb.audited1703 },
    }
  })

  /**
   * 差异行：审定数 vs TB已有审定数
   *
   * @formula 各区块审定小计 − 试算平衡表数(1701/1702/1703)
   * @name 试算平衡表数核对
   * @category logic_check
   * @sheet I1-1
   * @id i1-1.difference-rows
   * @order 100
   * @source 审定数与 TB 各科目未审数核对（differenceRows）
   *
   * @formula TB('1701','期末余额')
   * @name 试算表1701原值期末(TB核对)
   * @category 取数
   * @sheet I1-1
   * @id i1-1.tb-check-1701
   * @order 120
   * @source 试算表 1701 原值期末与审定小计核对（differenceRows）
   *
   * @formula TB('1702','期末余额')
   * @name 试算表1702摊销期末(TB核对)
   * @category 取数
   * @sheet I1-1
   * @id i1-1.tb-check-1702
   * @order 130
   * @source 试算表 1702 摊销期末与审定小计核对（differenceRows）
   *
   * @formula TB('1703','期末余额')
   * @name 试算表1703减值期末(TB核对)
   * @category 取数
   * @sheet I1-1
   * @id i1-1.tb-check-1703
   * @order 140
   * @source 试算表 1703 减值期末与审定小计核对（differenceRows）
   */
  const differenceRows = computed<I1DifferenceRow[]>(() => {
    const tb = options?.tbData?.value ?? {
      unadjusted1701: 0, audited1701: 0,
      unadjusted1702: 0, audited1702: 0,
      unadjusted1703: 0, audited1703: 0,
    }
    const costAudited = costSubtotal.value.audited
    const amortAudited = amortSubtotal.value.audited
    const impairAudited = impairmentSubtotal.value.audited
    const codes = segmentCodes.value
    // 三段都比试算表审定数（与一致性门禁同口径；用户 2027-01-01 拍板，原先比未审数）
    return [
      { label: _segmentLabel('无形资产', codes.cost), accountCode: codes.cost[0] || '', audited: costAudited, tbAmount: tb.audited1701, difference: costAudited - tb.audited1701 },
      { label: _segmentLabel('累计摊销', codes.amortization), accountCode: codes.amortization[0] || '', audited: amortAudited, tbAmount: tb.audited1702, difference: amortAudited - tb.audited1702 },
      { label: _segmentLabel('减值准备', codes.impairment), accountCode: codes.impairment[0] || '', audited: impairAudited, tbAmount: tb.audited1703, difference: impairAudited - tb.audited1703 },
    ]
  })

  // ─── Computed: 交叉验证 I1-2 明细表（Req 2.4-2.7）─────────────────────────

  /**
   * @formula 原值/摊销/减值小计审定 − I1-2 明细各科目期末合计
   * @name 审定表 ↔ I1-2 明细交叉验证
   * @category logic_check
   * @sheet I1-1
   * @id i1-1.cross-validation
   * @order 110
   * @source 差异>0.01 黄色警告（crossValidation）
   */
  const crossValidation = computed(() => {
    const costFromDetail = options?.crossSheetCostAudited?.value ?? 0
    const amortFromDetail = options?.crossSheetAmortAudited?.value ?? 0
    const impairFromDetail = options?.crossSheetImpairAudited?.value ?? 0
    const costDiff = costSubtotal.value.audited - costFromDetail
    const amortDiff = amortSubtotal.value.audited - amortFromDetail
    const impairDiff = impairmentSubtotal.value.audited - impairFromDetail
    return {
      costDiff,
      amortDiff,
      impairDiff,
      hasCostWarning: Math.abs(costDiff) > 0.01,
      hasAmortWarning: Math.abs(amortDiff) > 0.01,
      hasImpairWarning: Math.abs(impairDiff) > 0.01,
    }
  })

  // ─── updateCell ────────────────────────────────────────────────────────────

  /**
   * 更新审定表某行某列值，自动重算公式列。
   * block: 'cost'=原值(1701) / 'amort'=摊销(1702) / 'impairment'=减值(1703)
   */
  function updateCell(
    block: I1BlockType,
    rowId: string,
    field: keyof I1AdjudicationRow,
    value: number,
  ): void {
    const rows = block === 'cost'
      ? costRows.value
      : block === 'amort'
        ? amortRows.value
        : impairmentRows.value
    const row = rows.find((r) => r.rowId === rowId)
    if (!row || row.isSubtotal) return

    ;(row as any)[field] = value

    // 自动重算期末余额
    if (block === 'cost') {
      // 资产类(1701)：期末 = 期初 + 增加(借方) - 减少(贷方)
      row.endBalance = calcAssetEndBalance(row.beginBalance, row.increase, row.decrease)
    } else {
      // 备抵类(1702/1703)：期末 = 期初 + 增加(贷方) - 减少(借方)
      row.endBalance = calcContraEndBalance(row.beginBalance, row.decrease, row.increase)
    }

    // 自动重算审定数
    row.audited = calcAuditedAmount(row.unadjusted, row.aje, row.rje)

    _persist()
  }

  // ─── 发布口径（每段恰好一个科目码才发布该段） ─────────────────────────────────

  /**
   * 某段有多个科目 → 整体不发布（审定表各段只有合计数，不能自动拆分）；
   * 某段本项目没有科目：该段审定额为 0 时跳过，不为 0 时整体不发布（没有可写的试算表科目）。
   */
  const publishPlan = computed<{ rows: Array<{ segment: I1Segment; code: string; label: string }>; error: string }>(() => {
    const codes = segmentCodes.value
    const segs: Array<{ segment: I1Segment; label: string; codes: string[]; amount: number }> = [
      { segment: 'cost', label: '原值', codes: codes.cost, amount: costSubtotal.value.audited },
      { segment: 'amortization', label: '累计摊销', codes: codes.amortization, amount: amortSubtotal.value.audited },
      { segment: 'impairment', label: '减值准备', codes: codes.impairment, amount: impairmentSubtotal.value.audited },
    ]
    const multi = segs.filter((s) => s.codes.length > 1)
    if (multi.length) {
      return {
        rows: [],
        error: `本项目${multi.map((s) => `${s.label}对应多个科目（${s.codes.join('、')}）`).join('；')}，`
          + '审定表各段只有合计数，不能自动拆分发布；请在试算表按科目处理',
      }
    }
    const missing = segs.filter((s) => !s.codes.length && Math.abs(s.amount) > 0.005)
    if (missing.length) {
      return { rows: [], error: `本项目报表取数口径中没有${missing.map((s) => s.label).join('、')}科目，但审定表该段有金额，无法发布` }
    }
    const rows = segs.filter((s) => s.codes.length === 1).map((s) => ({ segment: s.segment, code: s.codes[0], label: s.label }))
    return rows.length ? { rows, error: '' } : { rows, error: '本项目报表取数口径中没有无形资产科目，无法发布' }
  })
  const publishBlockedReason = computed(() => publishPlan.value.error)
  const publishAccountCodes = computed(() => publishPlan.value.rows.map((r) => r.code))

  // ─── 显式发布门状态（防重复提交，供发布按钮 :loading 绑定） ─────────────────
  const publishing = ref(false)

  /** 发布下游联动事件（保存/发布均可复用；仅 emit，不写 TB）。 */
  function _emitAdjudicated(): void {
    // 发布 'substantive:adjudicated' EventBus 事件（轻量通知，附注/报表等消费）
    window.dispatchEvent(new CustomEvent('substantive:adjudicated', {
      detail: {
        wpCode: 'I1',
        accountCodes: [...new Set([
          ...segmentCodes.value.cost, ...segmentCodes.value.amortization, ...segmentCodes.value.impairment,
        ])],
        auditedCost: costSubtotal.value.audited,
        auditedAmort: amortSubtotal.value.audited,
        auditedImpairment: impairmentSubtotal.value.audited,
        netValue: netValueAudited.value,
      },
    }))
  }

  // ─── saveAdjudication（普通保存不写 TB，Req 1）──────────────────────────────

  /**
   * 保存审定表（普通保存动作）：
   * 1. 持久化三区块行数据到 checklist_responses
   * 2. 持久化审定小计到独立 item_id（render策略回读seed）
   * 3. 发布 'substantive:adjudicated' EventBus事件（附注/报表刷新）
   *
   * spec: tb-writeback-explicit-publish-gate Task 13 / Req 1。
   * 此前该函数保存后**自动**回写 trial_balance（三科目 PUT 旧端点），且被
   * onCellChange 在每次数据变化时调用 → 违反 Req 1（普通保存/数据变化绝不写 TB）。
   * 现只保存 + emit；TB 回写收敛为用户显式确认动作（publishToTb）。
   *
   * 铁律：EventBus跨表值必须持久化到checklist_responses(独立item_id)+render策略回读seed
   */
  async function saveAdjudication(): Promise<void> {
    _persist()

    const auditedCost = costSubtotal.value.audited
    const auditedAmort = amortSubtotal.value.audited
    const auditedImpairment = impairmentSubtotal.value.audited

    // 持久化审定小计（独立item_id，供render策略回读seed + 跨session持久化）
    options?.onSave?.(`${ITEM_PREFIX}-audited-cost`, auditedCost)
    options?.onSave?.(`${ITEM_PREFIX}-audited-amort`, auditedAmort)
    options?.onSave?.(`${ITEM_PREFIX}-audited-impairment`, auditedImpairment)
    options?.onSave?.(`${ITEM_PREFIX}-audited-net`, netValueAudited.value)
    options?.onSave?.(`${ITEM_PREFIX}-cost-increase-total`, costSubtotal.value.increase)
    options?.onSave?.('I1-adjudication-cost-addition-total', costSubtotal.value.increase)
    // 摊销本期增加（贷方计提）合计 → I1-10/11 勾稽
    options?.onSave?.(`${ITEM_PREFIX}-amort-increase-total`, amortSubtotal.value.increase)
    options?.onSave?.('I1-1-amort-provision', amortSubtotal.value.increase)

    _emitAdjudicated()
  }

  // ─── 显式发布到试算表（显式确认门，复刻 D2/D4-1 范式） ────────────────────────

  /**
   * 确认发布审定数到试算表（原值 / 累计摊销 / 减值准备三段；科目按本项目报表取数口径，每段恰好一个）。
   *
   * spec: tb-writeback-explicit-publish-gate Task 13 / Req 2,5。
   * 二次确认（中文）→ 保存明细 → 单次 `POST /workpapers/{wpId}/audit-determination/publish-to-tb`
   * （审定表 sheet 名 I1-1 + writeback_rows 各段映射科目预算行，balance 口径，单次原子发布）。
   * 后端校验发布权限、发 publish_confirmed=True + token → 回写 handler 幂等回写
   * trial_balance。用户取消 → 无任何副作用（不写 TB、不 emit）。
   */
  async function publishToTb(): Promise<void> {
    if (publishing.value) return
    // 先确认科目口径再弹确认框：不让用户先确认、后告知不能发布
    const plan = publishPlan.value
    if (plan.error) {
      ElMessage.warning(plan.error)
      return
    }

    try {
      await ElMessageBox.confirm(
        `发布后将把无形资产审定数（科目 ${plan.rows.map((r) => `${r.code} ${r.label}`).join(' / ')}）`
        + '写入试算表（trial_balance），并触发报表/错报评价等下游重算。确认发布？',
        '发布到试算表确认',
        { confirmButtonText: '确认发布', cancelButtonText: '取消', type: 'warning' },
      )
    } catch {
      return // 用户取消 → 无任何副作用（不写 TB、不 emit）
    }

    if (!wpId.value) {
      ElMessage.error('缺少底稿标识，无法发布')
      return
    }

    // 持久化审定明细（普通保存路径，不写 TB）
    await saveAdjudication()

    const auditedCost = costSubtotal.value.audited
    const auditedAmort = amortSubtotal.value.audited
    const auditedImpairment = impairmentSubtotal.value.audited

    publishing.value = true
    try {
      // 多科目单次原子发布：各段一次 writeback_rows（余额类 balance）
      const amountOf: Record<I1Segment, number> = {
        cost: auditedCost,
        amortization: auditedAmort,
        impairment: auditedImpairment,
      }
      const resp: any = await api.post(
        `/api/workpapers/${wpId.value}/audit-determination/publish-to-tb`,
        {
          // sheet 名固定含审定表子码 I1-1，后端 extract_determination_wp_code 据此解出 I1-1
          sheet_name: '审定表I1-1',
          writeback_rows: plan.rows.map((r) => ({
            account_code: r.code,
            audited_amount: amountOf[r.segment],
            amount_kind: 'balance',
          })),
        },
      )
      ElMessage.success(resp?.message || '已发布到试算表')
      // 发布成功 → 通知下游附注/报表刷新（TB 回写已由后端确认门完成）
      _emitAdjudicated()
    } catch (err: any) {
      ElMessage.error(err?.response?.data?.detail || err?.message || '发布失败，请重试')
    } finally {
      publishing.value = false
    }
  }

  // ─── Persist ───────────────────────────────────────────────────────────────

  function _persist(): void {
    const save = options?.onSave
    if (!save) return
    save(`${ITEM_PREFIX}-cost-rows`, costRows.value.filter((r) => !r.isSubtotal))
    save(`${ITEM_PREFIX}-amort-rows`, amortRows.value.filter((r) => !r.isSubtotal))
    save(`${ITEM_PREFIX}-impair-rows`, impairmentRows.value.filter((r) => !r.isSubtotal))
    // 跨表 seed：原值本期增加合计 → I1-5 检查比例分母（及兼容旧 key）
    const costIncreaseTotal = costSubtotal.value.increase
    save(`${ITEM_PREFIX}-cost-increase-total`, costIncreaseTotal)
    save('I1-adjudication-cost-addition-total', costIncreaseTotal)
    // 摊销本期增加（贷方计提）→ I1-10/11 / I1-9 勾稽
    const amortIncreaseTotal = amortSubtotal.value.increase
    save(`${ITEM_PREFIX}-amort-increase-total`, amortIncreaseTotal)
    save('I1-1-amort-provision', amortIncreaseTotal)
  }

  function saveNote(note: string): void {
    auditNote.value = note
    options?.onSave?.(`${ITEM_PREFIX}-audit-note`, note)
  }

  function saveConclusion(conclusion: string): void {
    auditConclusion.value = conclusion
    options?.onSave?.(`${ITEM_PREFIX}-audit-conclusion`, conclusion)
  }

  function saveQualitativeNotes(): void {
    options?.onSave?.(QUAL_KEY, { ...qualitativeNotes.value })
  }

  function setNetExplanation(category: string, text: string): void {
    changeExplanations.value = { ...changeExplanations.value, [category]: text }
    options?.onSave?.(NET_EXPLAIN_KEY, { ...changeExplanations.value })
  }

  /** 行级变动额/率（期末审定 vs 期初，对齐 Excel 比较列） */
  function rowChange(row: I1AdjudicationRow): { amount: number; rate: number | null; significant: boolean } {
    const amount = row.audited - row.beginBalance
    const rate = calcChangeRate(row.audited, row.beginBalance)
    return {
      amount,
      rate,
      significant: rate != null && Math.abs(rate) >= I1_CHANGE_RATE_THRESHOLD,
    }
  }

/** 从 I1-2 按分类聚合带入期初/增加/减少/期末/未审 */
  /**
   * 从 I1-2 按分类聚合带入期初/增加/减少/期末/未审。
   * mode=book：写入未审数，保留已有 AJE/RJE（留给 I1-3）。
   * mode=full：写入明细审定数并清零 AJE/RJE。
   *
   * @formula 按分类聚合原值/摊销/减值各区块期初/增加/减少/期末/未审
   * @name 从 I1-2 按分类带入
   * @category 取数
   * @sheet I1-1
   * @id i1-1.fill-from-detail
   * @order 80
   * @source 账面模式带未审数并保留 AJE/RJE，完整模式带审定数并将调整清零（fillFromDetail）
   */
  function fillFromDetail(mode: I1FillMode = 'book'): { ok: boolean; message: string; count: number } {
    const item = allResponses.value.get(ITEM_ID_DETAIL)
    const raw = item?.remark ?? item?.conclusion
    if (!raw) return { ok: false, message: 'I1-2 明细表暂无数据', count: 0 }
    let detail: any[] = []
    try {
      const parsed = typeof raw === 'string' ? JSON.parse(raw) : raw
      detail = Array.isArray(parsed) ? parsed : []
    } catch {
      return { ok: false, message: 'I1-2 数据解析失败', count: 0 }
    }
    if (!detail.length) return { ok: false, message: 'I1-2 明细表暂无数据', count: 0 }

    type Agg = {
      costBegin: number; costInc: number; costDec: number; costEnd: number
      amortBegin: number; amortInc: number; amortDec: number; amortEnd: number
      impairBegin: number; impairInc: number; impairDec: number; impairEnd: number
    }
    const map = new Map<string, Agg>()
    const ensure = (cat: string) => {
      if (!map.has(cat)) {
        map.set(cat, {
          costBegin: 0, costInc: 0, costDec: 0, costEnd: 0,
          amortBegin: 0, amortInc: 0, amortDec: 0, amortEnd: 0,
          impairBegin: 0, impairInc: 0, impairDec: 0, impairEnd: 0,
        })
      }
      return map.get(cat)!
    }

    const useAudited = mode === 'full'
    for (const d of detail) {
      const cat = String(d.category || d.type || '其他').trim() || '其他'
      const a = ensure(cat)
      if (useAudited) {
        a.costBegin += Number(d.auditedCostBegin ?? d.costBegin) || 0
        a.costInc += Number(d.auditedCostIncrease ?? d.costIncrease) || 0
        a.costDec += Number(d.auditedCostDecrease ?? d.costDecrease) || 0
        a.costEnd += Number(d.auditedCostEnd ?? d.costEnd) || 0
        a.amortBegin += Number(d.auditedAccAmortBegin ?? d.accAmortBegin) || 0
        a.amortInc += Number(d.auditedAmortIncrease ?? d.amortProvision) || 0
        a.amortDec += Number(d.auditedAmortDecrease ?? d.amortTransferOut) || 0
        a.amortEnd += Number(d.auditedAccAmortEnd ?? d.accAmortEnd) || 0
        a.impairBegin += Number(d.auditedImpairmentBegin ?? d.impairmentBegin) || 0
        a.impairInc += Number(d.auditedImpairmentIncrease ?? d.impairmentProvision) || 0
        a.impairDec += Number(d.auditedImpairmentDecrease ?? d.impairmentReversal) || 0
        a.impairEnd += Number(d.auditedImpairmentEnd ?? d.impairmentEnd) || 0
      } else {
        a.costBegin += Number(d.costBegin) || 0
        a.costInc += Number(d.costIncrease) || 0
        a.costDec += Number(d.costDecrease) || 0
        a.costEnd += Number(d.costEnd) || 0
        a.amortBegin += Number(d.accAmortBegin) || 0
        a.amortInc += Number(d.amortProvision) || 0
        a.amortDec += Number(d.amortTransferOut) || 0
        a.amortEnd += Number(d.accAmortEnd) || 0
        a.impairBegin += Number(d.impairmentBegin) || 0
        a.impairInc += Number(d.impairmentProvision) || 0
        a.impairDec += Number(d.impairmentReversal) || 0
        a.impairEnd += Number(d.impairmentEnd) || 0
      }
    }

    const applyBlock = (
      block: I1BlockType,
      pick: (a: Agg) => { begin: number; inc: number; dec: number; end: number },
    ) => {
      const rows = block === 'cost' ? costRows : block === 'amort' ? amortRows : impairmentRows
      const byCat = new Map(rows.value.filter((r) => !r.isSubtotal).map((r) => [r.category, r]))
      for (const [cat, agg] of map) {
        const vals = pick(agg)
        let row = byCat.get(cat)
        if (!row) {
          const prefix = block === 'cost' ? 'c' : block === 'amort' ? 'a' : 'i'
          row = {
            rowId: `row-${prefix}-${cat}`,
            category: cat,
            beginBalance: 0, increase: 0, decrease: 0, endBalance: 0,
            unadjusted: 0, aje: 0, rje: 0, audited: 0,
            isSubtotal: false, isEditable: true,
          }
          rows.value = [...rows.value.filter((r) => !r.isSubtotal), row]
          byCat.set(cat, row)
        }
        row.beginBalance = vals.begin
        row.increase = vals.inc
        row.decrease = vals.dec
        row.endBalance = vals.end
        row.unadjusted = vals.end
        if (mode === 'full') {
          row.aje = 0
          row.rje = 0
        }
        row.audited = calcAuditedAmount(row.unadjusted, row.aje, row.rje)
      }
    }

    applyBlock('cost', (a) => ({ begin: a.costBegin, inc: a.costInc, dec: a.costDec, end: a.costEnd }))
    applyBlock('amort', (a) => ({ begin: a.amortBegin, inc: a.amortInc, dec: a.amortDec, end: a.amortEnd }))
    applyBlock('impairment', (a) => ({ begin: a.impairBegin, inc: a.impairInc, dec: a.impairDec, end: a.impairEnd }))

    _persist()
    const modeLabel = mode === 'full' ? '审定覆盖（已清零 AJE/RJE）' : '未审带入（保留 AJE/RJE）'
    return { ok: true, message: `已从 I1-2 按 ${map.size} 个分类${modeLabel}`, count: map.size }
  }

  /** @deprecated 请用 fillFromDetail('book') */
  function seedFromDetail(): { ok: boolean; message: string; count: number } {
    return fillFromDetail('book')
  }

  /** Excel 结论模板 A/B/C */
  function applyConclusionTemplate(kind: 'A' | 'B' | 'C'): string {
    const net = netValueAudited.value.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
    const templates: Record<'A' | 'B' | 'C', string> = {
      A: `经审计，无形资产及相关备抵科目（累计摊销、减值准备）在所有重大方面公允反映，三角勾稽与试算平衡表核对一致，审定净值 ${net} 元。未见重大异常。`,
      B: `经审计，无形资产及相关备抵科目在实施审计调整后，在所有重大方面公允反映。调整事项详见 I1-3；审定净值 ${net} 元。`,
      C: `经审计，无形资产及相关备抵科目存在尚未消除的重大错报/勾稽差异（详见本表勾稽校验与说明事项），审定净值 ${net} 元尚不能作为报表列报依据，须进一步追查并调整。`,
    }
    const text = templates[kind]
    saveConclusion(text)
    return text
  }

  function draftFluctuationNote(): string {
    const sig = significantNetChanges.value
    if (!sig.length) return '本期各分类净值变动率均未超过 30%，无重大波动须专项说明。'
    return sig
      .map((r) => `「${r.category}」变动额 ${r.changeAmount.toFixed(2)}、变动率 ${r.changeRate?.toFixed(1)}%${r.explanation ? `：${r.explanation}` : '（待补充原因）'}`)
      .join('；')
  }

  /** 从 I1-7 不确定寿命清单/检查行汇总说明事项(2)草稿 */
  function draftIndefiniteLifeNote(): string {
    const pubRaw = allResponses.value.get('I1-7-indefinite-list')?.remark
      ?? allResponses.value.get('I1-7-indefinite-list')?.conclusion
    if (pubRaw) {
      try {
        const parsed = typeof pubRaw === 'string' ? JSON.parse(pubRaw) : pubRaw
        const assets = Array.isArray(parsed?.assets) ? parsed.assets : []
        if (assets.length) {
          return assets
            .map((a: any) => {
              const name = String(a.name || '未命名')
              const basis = String(a.judgmentBasis || '').trim()
              const nbv = a.netBookValue != null ? Number(a.netBookValue) : null
              const nbvPart = nbv != null && Number.isFinite(nbv) ? `，账面净值 ${nbv.toFixed(2)}` : ''
              return basis
                ? `「${name}」${nbvPart}：${basis}`
                : `「${name}」${nbvPart}：判断依据待补充（详见 I1-7）`
            })
            .join('；')
        }
      } catch { /* fall through */ }
    }

    const rowsRaw = allResponses.value.get('I1-7-rows')?.remark
      ?? allResponses.value.get('I1-7-rows')?.conclusion
    if (rowsRaw) {
      try {
        const rows = typeof rowsRaw === 'string' ? JSON.parse(rowsRaw) : rowsRaw
        if (Array.isArray(rows)) {
          const indef = rows.filter((r: any) =>
            r.isIndefinite === 'Y' || r.isIndefinite === true || Number(r.usefulLifeMonths) <= 0,
          )
          if (indef.length) {
            return indef
              .map((r: any) => {
                const name = String(r.name || '未命名')
                const basis = String(r.indefiniteJudgmentBasis || r.judgmentBasis || '').trim()
                return basis
                  ? `「${name}」：${basis}`
                  : `「${name}」：判断依据待补充（详见 I1-7）`
              })
              .join('；')
          }
        }
      } catch { /* ignore */ }
    }
    return '本期未见使用寿命不确定的无形资产；如有，请在 I1-7 完成判定与询问后再带回。'
  }

  function _round2(n: number): number {
    return roundCents(n || 0)
  }

  /** 按未审权重分摊 AJE 或 RJE 到分类明细行 */
  function _allocateAdjField(
    details: I1AdjudicationRow[],
    field: 'aje' | 'rje',
    net: number,
  ): void {
    if (!details.length) return
    if (Math.abs(net) < 0.005) {
      for (const r of details) {
        r[field] = 0
        r.audited = calcAuditedAmount(r.unadjusted, r.aje, r.rje)
      }
      return
    }
    const weights = details.map((r) => Math.abs(r.unadjusted) || 0)
    const weightSum = weights.reduce((s, w) => s + w, 0)
    let allocated = 0
    details.forEach((r, i) => {
      if (i === details.length - 1) {
        r[field] = _round2(net - allocated)
      } else if (weightSum < 0.005) {
        const each = _round2(net / details.length)
        r[field] = each
        allocated = _round2(allocated + each)
      } else {
        const share = _round2((net * weights[i]) / weightSum)
        r[field] = share
        allocated = _round2(allocated + share)
      }
      r.audited = calcAuditedAmount(r.unadjusted, r.aje, r.rje)
    })
  }

  /**
   * 从 I1-3 回写 AJE/RJE 到三区块（按未审权重分摊）。
   * 原值(1701)：净额=借−贷；摊销/减值(1702/1703)备抵：写入 −(借−贷)，使贷方计提增加审定余额。
   */
  function syncAjeRjeFromI13(nets?: {
    costAje?: number
    costRje?: number
    amortAje?: number
    amortRje?: number
    impairAje?: number
    impairRje?: number
  }): { applied: boolean; message: string } {
    const readNum = (key: string) => Number(allResponses.value.get(key)?.remark) || 0
    let costAje = nets?.costAje
    let costRje = nets?.costRje
    let amortAje = nets?.amortAje
    let amortRje = nets?.amortRje
    let impairAje = nets?.impairAje
    let impairRje = nets?.impairRje

    const needRead = ![costAje, costRje, amortAje, amortRje, impairAje, impairRje]
      .every((n) => n != null && Number.isFinite(Number(n)))

    if (needRead) {
      costAje = readNum('I1-3-cost-aje-net')
      costRje = readNum('I1-3-cost-rje-net')
      amortAje = readNum('I1-3-amort-aje-net')
      amortRje = readNum('I1-3-amort-rje-net')
      impairAje = readNum('I1-3-impair-aje-net')
      impairRje = readNum('I1-3-impair-rje-net')

      const adjRowsRaw = allResponses.value.get('I1-3-rows')?.remark
      if (adjRowsRaw) {
        try {
          const adjRows = typeof adjRowsRaw === 'string' ? JSON.parse(adjRowsRaw) : adjRowsRaw
          if (Array.isArray(adjRows) && adjRows.length) {
            costAje = 0; costRje = 0; amortAje = 0; amortRje = 0; impairAje = 0; impairRje = 0
            for (const r of adjRows) {
              const code = String(r.accountCode || '')
              const debit = Number(r.debitAmount ?? r.debit) || 0
              const credit = Number(r.creditAmount ?? r.credit) || 0
              const net = debit - credit
              const isRje =
                r.category === '报表调整'
                || String(r.entryType || '').toUpperCase() === 'RJE'
              const segment = _segmentOfCode(code)
              if (segment === 'cost') {
                if (isRje) costRje += net
                else costAje += net
              } else if (segment === 'amortization') {
                if (isRje) amortRje += net
                else amortAje += net
              } else if (segment === 'impairment') {
                if (isRje) impairRje += net
                else impairAje += net
              }
            }
          }
        } catch { /* keep key values */ }
      }
    }

    const cA = Number(costAje) || 0
    const cR = Number(costRje) || 0
    // 备抵：分录净额借−贷；贷方计提应增加审定余额 → 取反
    const aA = -(Number(amortAje) || 0)
    const aR = -(Number(amortRje) || 0)
    const iA = -(Number(impairAje) || 0)
    const iR = -(Number(impairRje) || 0)

    const totalAbs = Math.abs(cA) + Math.abs(cR) + Math.abs(aA) + Math.abs(aR) + Math.abs(iA) + Math.abs(iR)
    if (totalAbs < 0.005) {
      return { applied: false, message: 'I1-3 暂无无形资产（原值 / 累计摊销 / 减值准备）调整净额' }
    }

    _allocateAdjField(costRows.value.filter((r) => !r.isSubtotal), 'aje', cA)
    _allocateAdjField(costRows.value.filter((r) => !r.isSubtotal), 'rje', cR)
    _allocateAdjField(amortRows.value.filter((r) => !r.isSubtotal), 'aje', aA)
    _allocateAdjField(amortRows.value.filter((r) => !r.isSubtotal), 'rje', aR)
    _allocateAdjField(impairmentRows.value.filter((r) => !r.isSubtotal), 'aje', iA)
    _allocateAdjField(impairmentRows.value.filter((r) => !r.isSubtotal), 'rje', iR)
    _persist()

    return {
      applied: true,
      message:
        `已从 I1-3 回写：原值 AJE ${cA.toLocaleString('zh-CN')} / RJE ${cR.toLocaleString('zh-CN')}；`
        + `累计摊销 AJE ${aA.toLocaleString('zh-CN')}；减值准备 AJE ${iA.toLocaleString('zh-CN')}`,
    }
  }

  // ─── Init ──────────────────────────────────────────────────────────────────

  watch(allResponses, () => _loadRows(), { immediate: true })

  // ─── Return ────────────────────────────────────────────────────────────────

  return {
    // State
    costRows,
    amortRows,
    impairmentRows,
    auditNote,
    auditConclusion,
    qualitativeNotes,
    // Computed — 小计行
    costSubtotal,
    amortSubtotal,
    impairmentSubtotal,
    // Computed — 净值
    netValueAudited,
    netValueBegin,
    netValueRow,
    netRows,
    significantNetChanges,
    // Computed — 三角勾稽
    reconciliationResults,
    isAllReconciled,
    // Computed — TB取数 + 差异
    tbRow,
    differenceRows,
    // Computed — 交叉验证
    crossValidation,
    // Actions
    updateCell,
    saveAdjudication,
    // 显式发布到试算表（二次确认门）
    publishToTb,
    publishing,
    /** 不能发布的原因（空串 = 可发布）；按钮禁用与提示用 */
    publishBlockedReason,
    /** 将要发布的科目码（按段顺序） */
    publishAccountCodes,
    saveNote,
    saveConclusion,
    saveQualitativeNotes,
    setNetExplanation,
    rowChange,
    seedFromDetail,
    fillFromDetail,
    applyConclusionTemplate,
    draftFluctuationNote,
    draftIndefiniteLifeNote,
    syncAjeRjeFromI13,
    CHANGE_RATE_THRESHOLD: I1_CHANGE_RATE_THRESHOLD,
  }
}

export default useI1Adjudication

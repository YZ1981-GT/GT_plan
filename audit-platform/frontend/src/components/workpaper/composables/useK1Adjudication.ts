/**
 * useK1Adjudication — K1-1 审定表逻辑
 *
 * Spec: .kiro/specs/k1-other-receivables/
 * Task: 3.4
 * Requirements: 2.1-2.10
 *
 * 职责：
 * - 双区块：其他应收款(1221资产类) + 坏账准备(备抵类) + 净值
 * - 89行 × 13列 × 47公式
 * - 三角勾稽 + TB回写 + AJE/RJE 管理
 * - 从 K1-4 回写 1221/1231 账项与报表调整净额（按未审数权重分摊）
 * - EventBus publish 'substantive:adjudicated'
 */
import { ref, computed, watch, type Ref, type ComputedRef } from 'vue'
import {
  calcAuditedAmount,
  calcAssetEndBalance,
  calcContraEndBalance,
  calcNetValue,
  calcTriangleReconciliation,
  calcChangeRate,
  calcSubtotal,
} from './useK1FormulaEngine'
import { readK14AdjustmentNets, type K14AdjustmentNets } from './useK1Adjustment'
import {
  K1_PORTFOLIO_ROW_DEFS,
  K1_AGING_ROW_DEFS,
  K1_NATURE_ROW_DEFS,
  K1_PORTFOLIO_COUNT,
  K1_NATURE_COUNT,
  buildK1AgingRowDefs,
  type K1AdjRowDef,
} from './k1AdjudicationModel'
import type { AgingSegment } from '@/composables/useAgingConfig'
import { aggregateK12ForK11, type K1DetailRowLike } from './k1AdjudicationSync'
import {
  computeK11ComboCrossCheck,
  draftVarianceReason,
  K1_VARIANCE_THRESHOLD,
} from './k1AdjudicationCross'
import {
  applyK14NetsToK11,
  type K14WritebackScope,
  type K14WritebackResult,
} from './k1AdjK11Writeback'
import { roundCents } from '@/utils/decimal'
import { useStagedPrefill } from '@/components/workpaper/sync/stagedPrefill'

export type { K14WritebackScope, K14WritebackResult }
export { applyK14NetsToK11 }

// ─── Types ───────────────────────────────────────────────────────────────────

export interface K1AdjRow {
  rowKey: string
  label: string
  begin: number
  debit: number
  credit: number
  end: number
  priorUnadjusted: number
  priorAje: number
  priorRje: number
  priorAudited: number
  unadjusted: number
  aje: number
  rje: number
  audited: number
  changeAmount: number
  changeRate: number | null
  remark: string
}

export interface K1AdjSection {
  sectionKey: 'receivable' | 'bad-debt' | 'net-value'
  sectionLabel: string
  rows: K1AdjRow[]
  subtotalRow: K1AdjRow
}

export interface K1AdjBlockSection {
  blockKey: string
  blockLabel: string
  grossRows: K1AdjRow[]
  provisionRows: K1AdjRow[]
  netRows: K1AdjRow[]
  grossSubtotal: K1AdjRow
  provisionSubtotal: K1AdjRow
  netSubtotal: K1AdjRow
}

export interface K1ReconciliationResult {
  diff: number
  isBalanced: boolean
}

export interface K1FsReconciliation {
  interestReceivable: number
  dividendReceivable: number
  fsOtherTotal: number
  k11NetAudited: number
  fsDiff: number
  isBalanced: boolean
}

export interface K1VarianceAlert {
  rowKey: string
  label: string
  prefix: string
  changeRate: number
  hasReason: boolean
}

export interface K1TbReconciliation {
  tbReceivable: number
  tbBadDebt: number
  auditedReceivable: number
  auditedBadDebt: number
  receivableDiff: number
  badDebtDiff: number
  isBalanced: boolean
}

/** render 策略注入的 tb_balance 预填（无持久化未审数时） */
export interface K1AdjudicationPrefillBucket {
  opening?: number
  closing?: number
  debit?: number
  credit?: number
}

/** 「与经审计的财务报表核对」区（应收利息 / 应收股利 / 报表数）四表预填 */
export interface K1FsReconciliationPrefill {
  interest?: number
  dividend?: number
  report_total?: number
}

export interface K1AdjudicationPrefill {
  receivable_total?: K1AdjudicationPrefillBucket
  bad_debt_total?: K1AdjudicationPrefillBucket
  nature?: Record<string, K1AdjudicationPrefillBucket>
  portfolio?: Record<string, K1AdjudicationPrefillBucket>
  portfolio_provision?: Record<string, K1AdjudicationPrefillBucket>
  fs_reconciliation?: K1FsReconciliationPrefill
}

export interface UseK1AdjudicationOpts {
  wpId: Ref<string>
  projectId: Ref<string>
  allResponses: Ref<Map<string, any>>
  tbData?: Ref<{ unadjusted1221: number; audited1221: number; unadjustedBadDebt: number; auditedBadDebt: number }>
  /**
   * 项目账龄段（`useAgingConfig(projectId,'K1').segments`）。
   * 缺省回退 K1 默认 5 年段 —— 但**宿主应当传**，否则项目配 3 年段时
   * K1-1 与 K1-2 档位不一致（R5 / Property 5）。
   */
  agingSegments?: Ref<AgingSegment[]> | ComputedRef<AgingSegment[]>
  /** 只读时「保存带入的数据」不写（标题栏提示仍显示） */
  isReadonly?: Readonly<Ref<boolean>>
  onSave?: (itemId: string, value: any) => void
}

// ─── Helpers ─────────────────────────────────────────────────────────────────

function getVal(allResponses: Map<string, any>, itemId: string): string {
  return allResponses.get(itemId)?.remark ?? ''
}

function num(allResponses: Map<string, any>, itemId: string): number {
  const v = getVal(allResponses, itemId)
  const n = Number(v)
  return Number.isFinite(n) ? n : 0
}

function _round2(n: number): number {
  return roundCents(n)
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useK1Adjudication(opts: UseK1AdjudicationOpts) {
  const { allResponses, onSave: rawOnSave, tbData, agingSegments } = opts

  // ─── 打开底稿不写库（spec page-4xx-and-open-without-write R2）──────────────
  // 打开时的默认组合名称 / 四表预填只写本地 Map 并登记，本表第一次用户写时补存（取 Map 当前值）。
  const stagedIds = new Set<string>()
  let staging = false
  /** 四表预填只进了内存：标题栏提示「有带入数据未保存」，点「保存带入的数据」或切在线编辑前补存（R4.4） */
  const staged = useStagedPrefill({
    wpId: () => opts.wpId.value,
    label: 'K1 审定表',
    flush: () => { if (!opts.isReadonly?.value) flushStaged() },
  })
  function flushStaged(): void {
    if (!stagedIds.size || !rawOnSave) return
    const ids = [...stagedIds]
    stagedIds.clear()
    staged.clear()
    for (const id of ids) {
      const r = allResponses.value.get(id)
      if (r) rawOnSave(id, { remark: r.remark })
    }
  }
  const onSave = rawOnSave && ((itemId: string, value: any): void => {
    if (staging) {
      stagedIds.add(itemId)
      return
    }
    flushStaged()
    rawOnSave(itemId, value)
  })
  function withoutSaving<T>(fn: () => T): T {
    staging = true
    try { return fn() } finally { staging = false }
  }

  const auditNote = ref('')
  const auditConclusion = ref('')

  /** 账龄行定义 —— 跟随项目账龄配置（3年段 / 5年段 / 自定义），缺省 5 年段 */
  const agingRowDefs: ComputedRef<K1AdjRowDef[]> = computed(() =>
    buildK1AgingRowDefs(agingSegments?.value),
  )
  const agingDataDefs: ComputedRef<K1AdjRowDef[]> = computed(() =>
    agingRowDefs.value.filter((d) => !d.isSubtotal),
  )

  // ─── 构建行数据 ────────────────────────────────────────────────────────────

  /**
   * @formula 期初 + 借方 − 贷方
   * @name 其他应收款原值期末
   * @category 计算
   * @sheet K1-1
   * @id k1-1.build-row
   * @order 20
   * @source 资产类期末（buildRow / calcAssetEndBalance）
   *
   * @formula 期初 + 贷方 − 借方
   * @name 坏账准备期末
   * @category 计算
   * @sheet K1-1
   * @id k1-1.build-row-2
   * @order 30
   * @source 备抵类期末（buildRow / calcContraEndBalance）
   */
  function buildRow(prefix: string, rowKey: string, label: string, isAssetType: boolean): K1AdjRow {
    const id = `K1-1-${prefix}-${rowKey}`
    const begin = num(allResponses.value, `${id}-begin`)
    const debit = num(allResponses.value, `${id}-debit`)
    const credit = num(allResponses.value, `${id}-credit`)
    const end = isAssetType
      ? calcAssetEndBalance(begin, debit, credit)
      : calcContraEndBalance(begin, credit, debit)
    const priorUnadjusted = num(allResponses.value, `${id}-prior-unadj`) || begin
    const priorAje = num(allResponses.value, `${id}-prior-aje`)
    const priorRje = num(allResponses.value, `${id}-prior-rje`)
    const priorAudited = num(allResponses.value, `${id}-prior-audited`) ||
      calcAuditedAmount(priorUnadjusted, priorAje, priorRje)
    const unadjusted = num(allResponses.value, `${id}-unadj`)
    const aje = num(allResponses.value, `${id}-aje`)
    const rje = num(allResponses.value, `${id}-rje`)
    const audited = calcAuditedAmount(unadjusted, aje, rje)
    /**
     * @formula 本期审定 − 上期审定
     * @name 变动额
     * @category 计算
     * @sheet K1-1
     * @id k1-1.change-amount
     * @order 60
     * @source （changeAmount、_round2）
     */
    const changeAmount = _round2(audited - priorAudited)
    /**
     * @formula (本期审定 − 上期审定) ÷ |上期审定|
     * @name 变动率
     * @category 计算
     * @sheet K1-1
     * @id k1-1.change-rate
     * @order 70
     * @source （changeRate、calcChangeRate）
     */
    const changeRate = calcChangeRate(audited, priorAudited)
    const remark = getVal(allResponses.value, `${id}-remark`)
    return {
      rowKey, label, begin, debit, credit, end,
      priorUnadjusted, priorAje, priorRje, priorAudited,
      unadjusted, aje, rje, audited, changeAmount, changeRate, remark,
    }
  }

  /**
   * @formula Σ 各分类行
   * @name 合计
   * @category 计算
   * @sheet K1-1
   * @id k1-1.build-subtotal
   * @order 50
   * @source 组合/账龄/性质区块合计（buildSubtotal / calcSubtotal）
   */
  function buildSubtotal(label: string, rows: K1AdjRow[]): K1AdjRow {
    const sum = (fn: (r: K1AdjRow) => number) => calcSubtotal(rows.map(fn))
    const audited = sum(r => r.audited)
    const priorAudited = sum(r => r.priorAudited)
    return {
      rowKey: 'subtotal', label,
      begin: sum(r => r.begin), debit: sum(r => r.debit), credit: sum(r => r.credit),
      end: sum(r => r.end),
      priorUnadjusted: sum(r => r.priorUnadjusted), priorAje: sum(r => r.priorAje),
      priorRje: sum(r => r.priorRje), priorAudited,
      unadjusted: sum(r => r.unadjusted),
      aje: sum(r => r.aje), rje: sum(r => r.rje), audited,
      changeAmount: _round2(audited - priorAudited),
      changeRate: calcChangeRate(audited, priorAudited), remark: '',
    }
  }

  /**
   * @formula 应收原值审定 − 坏账准备审定
   * @name 其他应收款净值
   * @category 计算
   * @sheet K1-1
   * @id k1-1.build-net-rows
   * @order 40
   * @source 净值行（buildNetRows / calcNetValue）
   */
  function buildNetRows(grossRows: K1AdjRow[], provRows: K1AdjRow[]): K1AdjRow[] {
    return grossRows.map((g, i) => {
      const p = provRows[i]
      const priorAudited = calcNetValue(g.priorAudited, p?.priorAudited ?? 0)
      const audited = calcNetValue(g.audited, p?.audited ?? 0)
      return {
        rowKey: `net-${g.rowKey}`,
        label: g.label,
        begin: calcNetValue(g.begin, p?.begin ?? 0),
        debit: 0,
        credit: 0,
        end: calcNetValue(g.end, p?.end ?? 0),
        priorUnadjusted: calcNetValue(g.priorUnadjusted, p?.priorUnadjusted ?? 0),
        priorAje: calcNetValue(g.priorAje, p?.priorAje ?? 0),
        priorRje: calcNetValue(g.priorRje, p?.priorRje ?? 0),
        priorAudited,
        unadjusted: calcNetValue(g.unadjusted, p?.unadjusted ?? 0),
        aje: calcNetValue(g.aje, p?.aje ?? 0),
        rje: calcNetValue(g.rje, p?.rje ?? 0),
        audited,
        changeAmount: _round2(audited - priorAudited),
        changeRate: calcChangeRate(audited, priorAudited),
        remark: '',
      }
    })
  }

  function buildDistributionBlock(
    blockKey: string,
    blockLabel: string,
    defs: readonly K1AdjRowDef[],
    grossPrefix: string,
    provPrefix: string,
  ): K1AdjBlockSection {
    const dataDefs = defs.filter((d) => !d.isSubtotal)
    const grossRows = dataDefs.map((d) =>
      buildRow(grossPrefix, d.rowKey, d.label, true),
    )
    const provisionRows = dataDefs.map((d) =>
      buildRow(provPrefix, d.rowKey, d.label, false),
    )
    const netRows = buildNetRows(grossRows, provisionRows)
    return {
      blockKey,
      blockLabel,
      grossRows,
      provisionRows,
      netRows,
      grossSubtotal: buildSubtotal('小计', grossRows),
      provisionSubtotal: buildSubtotal('小计', provisionRows),
      netSubtotal: buildSubtotal('小计', netRows),
    }
  }

  function _writeUnadj(prefix: string, rowKey: string, amount: number): void {
    const itemId = `K1-1-${prefix}-${rowKey}-unadj`
    const val = String(_round2(amount))
    allResponses.value.set(itemId, { item_id: itemId, conclusion: null, remark: val })
    onSave?.(itemId, { remark: val })
  }

  function _writeBegin(prefix: string, rowKey: string, amount: number): void {
    const itemId = `K1-1-${prefix}-${rowKey}-begin`
    const val = String(_round2(amount))
    allResponses.value.set(itemId, { item_id: itemId, conclusion: null, remark: val })
    onSave?.(itemId, { remark: val })
  }

  function _writeDebitCredit(
    prefix: string,
    rowKey: string,
    debit: number,
    credit: number,
  ): void {
    const dId = `K1-1-${prefix}-${rowKey}-debit`
    const cId = `K1-1-${prefix}-${rowKey}-credit`
    allResponses.value.set(dId, { item_id: dId, conclusion: null, remark: String(_round2(debit)) })
    allResponses.value.set(cId, { item_id: cId, conclusion: null, remark: String(_round2(credit)) })
    onSave?.(dId, { remark: String(_round2(debit)) })
    onSave?.(cId, { remark: String(_round2(credit)) })
  }

  /** 是否已有非零未审数（避免覆盖用户已编辑数据） */
  function hasPersistedUnadj(): boolean {
    for (const key of allResponses.value.keys()) {
      if (!/^K1-1-.+-unadj$/.test(key)) continue
      if (Math.abs(num(allResponses.value, key)) >= 0.005) return true
    }
    return false
  }

  function _parseK12Rows(): K1DetailRowLike[] {
    const raw = allResponses.value.get('K1-2-detail-rows')?.remark
    if (!raw) return []
    try {
      const parsed = JSON.parse(raw)
      if (!Array.isArray(parsed)) return []
      return parsed.map((r: any) => ({
        endBalance: Number(r.endBalance) || 0,
        badDebtProvision: Number(r.badDebtProvision) || 0,
        stage: Number(r.stage) || 1,
        nature: String(r.nature || ''),
        agingAudited: r.agingAudited && typeof r.agingAudited === 'object' ? r.agingAudited : {},
      }))
    } catch {
      return []
    }
  }

  function ensurePortfolioLabels(): void {
    const count = num(allResponses.value, 'K1-1-receivable-count')
    if (count <= 0) {
      const cId = 'K1-1-receivable-count'
      allResponses.value.set(cId, { item_id: cId, conclusion: null, remark: String(K1_PORTFOLIO_COUNT) })
      onSave?.(cId, { remark: String(K1_PORTFOLIO_COUNT) })
    }
    K1_PORTFOLIO_ROW_DEFS.forEach((def, i) => {
      const labelId = `K1-1-receivable-r${i}-label`
      if (!getVal(allResponses.value, labelId)) {
        allResponses.value.set(labelId, { item_id: labelId, conclusion: null, remark: def.label })
        onSave?.(labelId, { remark: def.label })
      }
      const bdLabelId = `K1-1-baddebt-r${i}-label`
      if (!getVal(allResponses.value, bdLabelId)) {
        allResponses.value.set(bdLabelId, { item_id: bdLabelId, conclusion: null, remark: def.label })
        onSave?.(bdLabelId, { remark: def.label })
      }
    })
  }

  // ─── Adjudication Sections ─────────────────────────────────────────────────

  const adjudicationSections: ComputedRef<K1AdjSection[]> = computed(() => {
    const recRows: K1AdjRow[] = []
    const recCount = num(allResponses.value, 'K1-1-receivable-count') || K1_PORTFOLIO_COUNT
    for (let i = 0; i < recCount; i++) {
      const def = K1_PORTFOLIO_ROW_DEFS[i]
      const label = getVal(allResponses.value, `K1-1-receivable-r${i}-label`) || def?.label || `项目${i + 1}`
      recRows.push(buildRow('receivable', `r${i}`, label, true))
    }
    const recSubtotal = buildSubtotal('合计', recRows)

    const bdRows: K1AdjRow[] = []
    const bdCount = num(allResponses.value, 'K1-1-baddebt-count') || K1_PORTFOLIO_COUNT
    for (let i = 0; i < bdCount; i++) {
      const def = K1_PORTFOLIO_ROW_DEFS[i]
      const label = getVal(allResponses.value, `K1-1-baddebt-r${i}-label`) || def?.label || `项目${i + 1}`
      bdRows.push(buildRow('baddebt', `r${i}`, label, false))
    }
    const bdSubtotal = buildSubtotal('合计', bdRows)

    const netRows = buildNetRows(recRows, bdRows)
    const netSubtotal = buildSubtotal('合计', netRows)

    return [
      { sectionKey: 'receivable', sectionLabel: '（一）其他应收款原值', rows: recRows, subtotalRow: recSubtotal },
      { sectionKey: 'bad-debt', sectionLabel: '（二）其他应收款坏账准备', rows: bdRows, subtotalRow: bdSubtotal },
      { sectionKey: 'net-value', sectionLabel: '（三）其他应收款净值', rows: netRows, subtotalRow: netSubtotal },
    ] as K1AdjSection[]
  })

  const agingDistribution: ComputedRef<K1AdjBlockSection> = computed(() =>
    buildDistributionBlock('aging', '二、其他应收款账龄分布', agingRowDefs.value, 'aging-gross', 'aging-prov'),
  )

  const natureDistribution: ComputedRef<K1AdjBlockSection> = computed(() =>
    buildDistributionBlock('nature', '三、其他应收款项性质分布', K1_NATURE_ROW_DEFS, 'nature-gross', 'nature-prov'),
  )

  const portfolioRowDefs = K1_PORTFOLIO_ROW_DEFS

  /**
   * @formula 审定合计 − TB 审定数(1221 / 坏账准备 1231)
   * @name 试算平衡表数核对
   * @category logic_check
   * @sheet K1-1
   * @id k1-1.tb-reconciliation
   * @order 90
   * @source （tbReconciliation、receivableDiff、badDebtDiff）
   */
  const tbReconciliation: ComputedRef<K1TbReconciliation> = computed(() => {
    const recSec = adjudicationSections.value[0]
    const bdSec = adjudicationSections.value[1]
    const auditedReceivable = recSec?.subtotalRow.audited ?? 0
    const auditedBadDebt = bdSec?.subtotalRow.audited ?? 0
    const tbReceivable = tbData?.value?.audited1221 ?? num(allResponses.value, 'K1-1-tb-receivable')
    const tbBadDebt = tbData?.value?.auditedBadDebt ?? num(allResponses.value, 'K1-1-tb-baddebt')
    const receivableDiff = auditedReceivable - tbReceivable
    const badDebtDiff = auditedBadDebt - tbBadDebt
    return {
      tbReceivable,
      tbBadDebt,
      auditedReceivable,
      auditedBadDebt,
      receivableDiff,
      badDebtDiff,
      isBalanced: Math.abs(receivableDiff) < 0.01 && Math.abs(badDebtDiff) < 0.01,
    }
  })

  /**
   * @formula 其他应收款净值审定 − (应收利息 + 应收股利 + 其他)
   * @name 与经审计财报核对
   * @category logic_check
   * @sheet K1-1
   * @id k1-1.fs-reconciliation
   * @order 100
   * @source （fsReconciliation）
   */
  const fsReconciliation: ComputedRef<K1FsReconciliation> = computed(() => {
    const netSec = adjudicationSections.value[2]
    const k11NetAudited = netSec?.subtotalRow.audited ?? 0
    const interestReceivable = num(allResponses.value, 'K1-1-fs-interest')
    const dividendReceivable = num(allResponses.value, 'K1-1-fs-dividend')
    const fsOtherTotal = num(allResponses.value, 'K1-1-fs-other-total')
    const fsDiff = k11NetAudited - fsOtherTotal
    return {
      interestReceivable,
      dividendReceivable,
      fsOtherTotal,
      k11NetAudited,
      fsDiff,
      isBalanced: fsOtherTotal <= 0 || Math.abs(fsDiff) < 0.01,
    }
  })

  /**
   * @formula 组合区块与明细一致性核对
   * @name 组合交叉验证
   * @category logic_check
   * @sheet K1-1
   * @id k1-1.combo-cross-check
   * @order 120
   * @source （comboCrossCheck、computeK11ComboCrossCheck）
   */
  const comboCrossCheck = computed(() => {
    const labels = adjudicationSections.value[0]?.rows.map((r) => r.label) ?? []
    return computeK11ComboCrossCheck(allResponses.value, labels)
  })

  /**
   * @formula |变动率| ≥ 30% 且未填原因
   * @name 变动率阈值告警
   * @category logic_check
   * @sheet K1-1
   * @id k1-1.variance-alerts
   * @order 110
   * @source （varianceAlerts、K1_VARIANCE_THRESHOLD）
   */
  const varianceAlerts: ComputedRef<K1VarianceAlert[]> = computed(() => {
    const alerts: K1VarianceAlert[] = []
    for (const sec of adjudicationSections.value.slice(0, 2)) {
      const prefix = sec.sectionKey === 'receivable' ? 'receivable' : 'baddebt'
      for (const row of sec.rows) {
        if (row.changeRate != null && Math.abs(row.changeRate) >= K1_VARIANCE_THRESHOLD) {
          alerts.push({
            rowKey: row.rowKey,
            label: row.label,
            prefix,
            changeRate: row.changeRate,
            hasReason: !!row.remark?.trim(),
          })
        }
      }
    }
    return alerts
  })

  const k14AdjustmentSync: ComputedRef<K14AdjustmentNets> = computed(() =>
    readK14AdjustmentNets(allResponses.value),
  )

  // ─── 三角勾稽 ──────────────────────────────────────────────────────────────

  const reconciliation: ComputedRef<K1ReconciliationResult> = computed(() => {
    const sec = adjudicationSections.value[0]
    if (!sec) return { diff: 0, isBalanced: true }
    const row = sec.subtotalRow
    const diff = calcTriangleReconciliation(row.begin, row.debit, row.credit, row.end)
    return { diff, isBalanced: Math.abs(diff) < 0.01 }
  })

  // ─── AJE/RJE 管理 ─────────────────────────────────────────────────────────

  function _writeField(block: 'receivable' | 'baddebt', rowKey: string, field: 'aje' | 'rje', amount: number): void {
    const itemId = `K1-1-${block}-${rowKey}-${field}`
    const val = String(_round2(amount))
    allResponses.value.set(itemId, { item_id: itemId, conclusion: null, remark: val })
    onSave?.(itemId, { remark: val })
  }

  function applyAdjustment(
    block: 'receivable' | 'baddebt',
    rowKey: string,
    type: 'aje' | 'rje',
    amount: number,
  ): void {
    _writeField(block, rowKey, type, amount)
  }

  /** @deprecated 兼容旧签名，默认写入 receivable 区块 */
  function applyAdjustmentLegacy(rowKey: string, type: 'aje' | 'rje', amount: number): void {
    const itemId = `K1-1-receivable-${rowKey}-${type}`
    const existing = num(allResponses.value, itemId)
    _writeField('receivable', rowKey, type, existing + amount)
  }

  /**
   * 从 K1-4 回写 AJE/RJE：1221→组合原值行，1231→组合坏账行（按未审数权重分摊）
   * @param scope all | receivable(1221) | baddebt(1231)
   *
   * @formula 1221→原值行、1231→坏账行，按未审数权重分摊
   * @name 从K1-4回写AJE/RJE
   * @category 取数
   * @sheet K1-1
   * @id k1-1.sync-end-adj-from-k14
   * @order 150
   * @source （syncEndAdjFromK14、applyK14NetsToK11）
   */
  function syncEndAdjFromK14(
    recAjeNet?: number,
    recRjeNet?: number,
    bdAjeNet?: number,
    bdRjeNet?: number,
    scope: K14WritebackScope = 'all',
  ): K14WritebackResult {
    const netsOverride: Partial<K14AdjustmentNets> = {}
    if (Number.isFinite(Number(recAjeNet))) netsOverride.receivableAjeNet = Number(recAjeNet)
    if (Number.isFinite(Number(recRjeNet))) netsOverride.receivableRjeNet = Number(recRjeNet)
    if (Number.isFinite(Number(bdAjeNet))) netsOverride.badDebtAjeNet = Number(bdAjeNet)
    if (Number.isFinite(Number(bdRjeNet))) netsOverride.badDebtRjeNet = Number(bdRjeNet)

    const hasExplicit =
      Object.keys(netsOverride).length === 4 &&
      [recAjeNet, recRjeNet, bdAjeNet, bdRjeNet].every((n) => Number.isFinite(Number(n)))

    return applyK14NetsToK11(allResponses.value, onSave, {
      scope,
      nets: hasExplicit ? (netsOverride as K14AdjustmentNets) : netsOverride,
    })
  }

  /**
   * 从 K1-2 明细同步未审数至组合/账龄/性质分布
   *
   * @formula 按组合/账龄/性质对 K1-2 明细 SUMIF 聚合
   * @name 从明细带入未审数
   * @category 取数
   * @sheet K1-1
   * @id k1-1.sync-unadj-from-k12
   * @order 130
   * @source （syncUnadjFromK12、aggregateK12ForK11）
   */
  function syncUnadjFromK12(): { applied: boolean; message: string; rowCount: number } {
    const rows = _parseK12Rows()
    if (!rows.length) {
      return { applied: false, message: 'K1-2 明细表暂无数据', rowCount: 0 }
    }
    ensurePortfolioLabels()
    // 🔴 按项目账龄段聚合（按段 key 取值），否则 3 年段的 over3 会丢
    const agg = aggregateK12ForK11(rows, agingSegments?.value)
    // K1-2 一户坏账准备都没填（辅助余额导入的占位 0）⇒ 不拿 0 覆盖 K1-1 的坏账准备与账龄 / 性质坏账分布
    // （后端统一刷新此时按试算表 1231-03 列示，spec trim-review-residual-fixes R2.3）
    const hasProvision = rows.some((r) => r.badDebtProvision !== 0)

    K1_PORTFOLIO_ROW_DEFS.forEach((_, i) => {
      _writeUnadj('receivable', `r${i}`, agg.portfolioGross[i] ?? 0)
      if (hasProvision) _writeUnadj('baddebt', `r${i}`, agg.portfolioProvision[i] ?? 0)
    })

    agingDataDefs.value.forEach((def, i) => {
      _writeUnadj('aging-gross', def.rowKey, agg.agingGross[i] ?? 0)
      if (hasProvision) _writeUnadj('aging-prov', def.rowKey, _round2(agg.agingProvision[i] ?? 0))
    })

    K1_NATURE_ROW_DEFS.filter((d) => !d.isSubtotal).forEach((def, i) => {
      _writeUnadj('nature-gross', def.rowKey, agg.natureGross[i] ?? 0)
      if (hasProvision) _writeUnadj('nature-prov', def.rowKey, agg.natureProvision[i] ?? 0)
    })

    const recTotal = String(_round2(agg.detailSubtotal))
    allResponses.value.set('K1-1-audited-receivable', { item_id: 'K1-1-audited-receivable', conclusion: null, remark: recTotal })
    onSave?.('K1-1-audited-receivable', { remark: recTotal })

    return {
      applied: true,
      message: `已从 K1-2 同步 ${rows.length} 户明细：原值合计 ${recTotal}`
        + (hasProvision ? '' : '；K1-2 没填坏账准备，坏账准备未审数保持原值'),
      rowCount: rows.length,
    }
  }

  function persistAuditedTotals(): void {
    const rec = adjudicationSections.value[0]?.subtotalRow.audited ?? 0
    const bd = adjudicationSections.value[1]?.subtotalRow.audited ?? 0
    const net = adjudicationSections.value[2]?.subtotalRow.audited ?? 0
    const recId = 'K1-1-audited-receivable'
    const bdId = 'K1-1-audited-baddebt'
    allResponses.value.set(recId, { item_id: recId, conclusion: null, remark: String(_round2(rec)) })
    allResponses.value.set(bdId, { item_id: bdId, conclusion: null, remark: String(_round2(bd)) })
    allResponses.value.set('K1-1-audited-net', { item_id: 'K1-1-audited-net', conclusion: null, remark: String(_round2(net)) })
    onSave?.(recId, { remark: String(_round2(rec)) })
    onSave?.(bdId, { remark: String(_round2(bd)) })
    onSave?.('K1-1-audited-net', { remark: String(_round2(net)) })
  }

  /** 该 FS 项已有非零持久值 → 不覆盖（逐项手工优先） */
  function _hasPersistedFs(field: 'interest' | 'dividend' | 'other-total'): boolean {
    return Math.abs(num(allResponses.value, `K1-1-fs-${field}`)) >= 0.005
  }

  /**
   * 「与经审计的财务报表核对」区三项四表预填（应收利息 1132 / 应收股利 1131 /
   * 报表数 BS-009 口径合计）。
   *
   * 与未审数是否已录**互相独立** —— 审计师可能先录了未审数但 FS 三行仍空，
   * 那三行原本只能手工敲，是四表链路的断点。
   */
  function applyFsReconciliationPrefill(
    fs?: K1FsReconciliationPrefill | null,
  ): boolean {
    if (!fs) return false
    const pairs: Array<['interest' | 'dividend' | 'other-total', number]> = [
      ['interest', Number(fs.interest) || 0],
      ['dividend', Number(fs.dividend) || 0],
      ['other-total', Number(fs.report_total) || 0],
    ]
    let wrote = false
    for (const [field, val] of pairs) {
      if (Math.abs(val) < 0.005) continue
      if (_hasPersistedFs(field)) continue
      writeFsField(field, val)
      wrote = true
    }
    return wrote
  }

  /**
   * 从 render adjudication_prefill 写入期初/未审数。
   * 未审数部分仅在无持久化未审数时生效；性质行按 syncKey 映射，组合默认写入账龄组合。
   * FS 三行独立按项判定（见 `applyFsReconciliationPrefill`）。
   *
   * @formula 从 tb_balance 子科目按分类预填期初/期末未审
   * @name TB预填未审数
   * @category 取数
   * @sheet K1-1
   * @id k1-1.apply-adjudication-prefill
   * @order 140
   * @source 审定数预填渲染（applyAdjudicationPrefill、adjudication_prefill）
   */
  function applyAdjudicationPrefill(prefill?: K1AdjudicationPrefill | null): boolean {
    if (!prefill) return false

    const fsWrote = applyFsReconciliationPrefill(prefill.fs_reconciliation)
    if (hasPersistedUnadj()) return fsWrote

    ensurePortfolioLabels()
    // 🔴 `wrote` 只跟踪**未审数**是否写入 —— 下方「无组合拆分时总额兜底」分支靠它判定，
    // 若把 fsWrote 混进来会让「只写了 FS 三行」的场景跳过兜底。
    let wrote = false

    const natureMap = prefill.nature ?? {}
    for (const def of K1_NATURE_ROW_DEFS.filter((d) => !d.isSubtotal)) {
      const bucket = def.syncKey ? natureMap[def.syncKey] : undefined
      if (!bucket) continue
      const opening = Number(bucket.opening) || 0
      const closing = Number(bucket.closing) || 0
      if (Math.abs(opening) < 0.005 && Math.abs(closing) < 0.005) continue
      _writeBegin('nature-gross', def.rowKey, opening)
      _writeUnadj('nature-gross', def.rowKey, closing)
      wrote = true
    }

    const portfolioMap = prefill.portfolio ?? {}
    const portfolioProv = prefill.portfolio_provision ?? {}
    for (const def of K1_PORTFOLIO_ROW_DEFS) {
      const key = def.syncKey || def.rowKey
      const gross = portfolioMap[key]
      const prov = portfolioProv[key]
      if (gross) {
        const opening = Number(gross.opening) || 0
        const closing = Number(gross.closing) || 0
        if (Math.abs(opening) >= 0.005 || Math.abs(closing) >= 0.005) {
          _writeBegin('receivable', def.rowKey, opening)
          _writeUnadj('receivable', def.rowKey, closing)
          const debit = Number(gross.debit) || 0
          const credit = Number(gross.credit) || 0
          if (Math.abs(debit) >= 0.005 || Math.abs(credit) >= 0.005) {
            _writeDebitCredit('receivable', def.rowKey, debit, credit)
          }
          wrote = true
        }
      }
      if (prov) {
        const opening = Number(prov.opening) || 0
        const closing = Number(prov.closing) || 0
        if (Math.abs(opening) >= 0.005 || Math.abs(closing) >= 0.005) {
          _writeBegin('baddebt', def.rowKey, opening)
          _writeUnadj('baddebt', def.rowKey, closing)
          wrote = true
        }
      }
    }

    // 无组合拆分时：总额兜底写入账龄组合 r1
    if (!wrote) {
      const rec = prefill.receivable_total
      const bd = prefill.bad_debt_total
      if (rec && (Math.abs(Number(rec.opening) || 0) >= 0.005 || Math.abs(Number(rec.closing) || 0) >= 0.005)) {
        _writeBegin('receivable', 'r1', Number(rec.opening) || 0)
        _writeUnadj('receivable', 'r1', Number(rec.closing) || 0)
        _writeDebitCredit('receivable', 'r1', Number(rec.debit) || 0, Number(rec.credit) || 0)
        wrote = true
      }
      if (bd && (Math.abs(Number(bd.opening) || 0) >= 0.005 || Math.abs(Number(bd.closing) || 0) >= 0.005)) {
        _writeBegin('baddebt', 'r1', Number(bd.opening) || 0)
        _writeUnadj('baddebt', 'r1', Number(bd.closing) || 0)
        wrote = true
      }
    }

    if (wrote) persistAuditedTotals()
    return wrote || fsWrote
  }

  function writeRemark(prefix: string, rowKey: string, text: string): void {
    const itemId = `K1-1-${prefix}-${rowKey}-remark`
    allResponses.value.set(itemId, { item_id: itemId, conclusion: null, remark: text })
    onSave?.(itemId, { remark: text })
  }

  function writeRowField(prefix: string, rowKey: string, field: string, value: string | number): void {
    const itemId = `K1-1-${prefix}-${rowKey}-${field}`
    const val = String(value)
    allResponses.value.set(itemId, { item_id: itemId, conclusion: null, remark: val })
    onSave?.(itemId, { remark: val })
  }

  function writeFsField(field: 'interest' | 'dividend' | 'other-total', value: number): void {
    const itemId = `K1-1-fs-${field}`
    const val = String(_round2(value))
    allResponses.value.set(itemId, { item_id: itemId, conclusion: null, remark: val })
    onSave?.(itemId, { remark: val })
  }

  function generateVarianceReasonDrafts(): { filled: number; skipped: number } {
    let filled = 0
    let skipped = 0
    for (const sec of adjudicationSections.value.slice(0, 2)) {
      const prefix = sec.sectionKey === 'receivable' ? 'receivable' : 'baddebt'
      for (const row of sec.rows) {
        const draft = draftVarianceReason(row.label, row.changeRate)
        if (!draft) continue
        if (row.remark?.trim()) {
          skipped++
          continue
        }
        writeRemark(prefix, row.rowKey, draft)
        filled++
      }
    }
    return { filled, skipped }
  }

  /** 打开审定表：补默认组合名称、套用四表预填，只写内存（第一次用户写时随之保存） */
  function prefillOnOpen(prefill?: K1AdjudicationPrefill | null): void {
    const wrote = withoutSaving(() => {
      ensurePortfolioLabels()
      return prefill ? applyAdjudicationPrefill(prefill) : false
    })
    // 只补了默认组合名称不提示（下游读不到时本就回退默认名）；四表预填写了数才算「带入未保存」
    if (wrote && stagedIds.size > 0) staged.mark()
  }

  // ─── Audit Note/Conclusion ─────────────────────────────────────────────────

  watch(() => allResponses.value.get('K1-1-audit-note')?.remark, (v) => {
    auditNote.value = v || ''
  }, { immediate: true })

  watch(() => allResponses.value.get('K1-1-audit-conclusion')?.remark, (v) => {
    auditConclusion.value = v || ''
  }, { immediate: true })

  // ─── Return ────────────────────────────────────────────────────────────────

  return {
    adjudicationSections,
    agingDistribution,
    natureDistribution,
    portfolioRowDefs,
    agingRowDefs,
    agingDataDefs,
    reconciliation,
    tbReconciliation,
    fsReconciliation,
    comboCrossCheck,
    varianceAlerts,
    auditNote,
    auditConclusion,
    k14AdjustmentSync,
    applyAdjustment,
    applyAdjustmentLegacy,
    syncEndAdjFromK14,
    syncUnadjFromK12,
    applyAdjudicationPrefill,
    applyFsReconciliationPrefill,
    hasPersistedUnadj,
    ensurePortfolioLabels,
    prefillOnOpen,
    flushStaged,
    persistAuditedTotals,
    writeRemark,
    writeRowField,
    writeFsField,
    generateVarianceReasonDrafts,
  }
}

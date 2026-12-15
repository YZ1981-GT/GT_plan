/**
 * D1 公式元数据 B 类值 · 前后端对拍夹具（前端侧生成器）
 *
 * spec: formula-center-generalization-and-coverage 任务 8.3（R8.3，design C9「B 类证据规则」）
 *
 * 任务 8.1 给后端写入方新增了 B 类值来源记录（`d1_value_sources.summary_records` / `detail_total_records`、
 * `checklist_d1_totals`、D1-13 已核对笔数 / 金额、`d1_note_value_sources`），任务 8.2 把它们登记进
 * `d1_value_bindings.BINDINGS`。本文件把同一批输入装进 allResponses，**挂载页面真 composable**（与页面同一段代码：
 * useD1Adjudication 先挂载并把明细同步进审定表行，再挂其余各页），按后端值键逐值取出页面显示的数，写进
 * `backend/tests/fixtures/formula_meta_value_parity_d1.json`；后端 `tests/formula_hub/test_d1_meta_value_parity.py`
 * 用同一输入跑写入方，按值键断言相等。**任一侧改口径，另一侧必红。**
 *
 * 只在表里有行时取该表的值（与后端「宁缺勿造」同口径：页面在没有行时显示默认空行 / 0，后端不记）；
 * 逐行值只取库里存了的行（页面补的默认固定行不算）。附注两版用 `d1_disclosure_extract_contract.json`
 * 的源数据与公式推送写进 `D1-disc-*` 的行（后端测试同时断言这些行仍等于推送构建函数的产出）。
 *
 * 重新生成夹具（仅在有意改动上述函数或输入后）：
 *   $env:UPDATE_FORMULA_META_PARITY='1'; npx vitest run src/components/workpaper/composables/__tests__/generateFormulaMetaParityFixture.spec.ts
 */
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { effectScope, ref } from 'vue'
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest'

import { d1CategorySlug } from '../d1AdjudicationModel'
import { d1InspectionRatios } from '../d1DetailCrossChecks'
import { buildD1SoeAgingRows } from '../d1DisclosureSnapshot'
import { calcSourceEclProfitLoss } from '../gCycleSourceEcl'
import { useD1Adjudication } from '../useD1Adjudication'
import { useD1BadDebt } from '../useD1BadDebt'
import { useD1CrossSheet } from '../useD1CrossSheet'
import { useD1DetailCategory } from '../useD1DetailCategory'
import { useD1DetailCustomer } from '../useD1DetailCustomer'
import { useD1Disclosure } from '../useD1Disclosure'
import { useD1EclCalc } from '../useD1EclCalc'
import { useD1EndorsementDetail } from '../useD1EndorsementDetail'
import { calcDisclosureBadDebtEnd } from '../useD1FormulaEngine'
import { useD1InterestCheck } from '../useD1InterestCheck'
import { useD1InventoryCount } from '../useD1InventoryCount'
import { useD1RelatedPartyCheck } from '../useD1RelatedPartyCheck'
import { useD1SamplingVouching } from '../useD1SamplingVouching'
import { useD1WriteoffCheck } from '../useD1WriteoffCheck'

function repoRoot(): string {
  let dir = __dirname
  for (let i = 0; i < 12; i += 1) {
    try {
      readFileSync(resolve(dir, 'backend/app/services/formula_hub/d1_value_sources.py'))
      readFileSync(resolve(dir, 'audit-platform/frontend/package.json'))
      return dir
    } catch {
      dir = resolve(dir, '..')
    }
  }
  throw new Error('定位不到仓库根（双哨兵均未命中）')
}

const ROOT = repoRoot()
const FIXTURE = resolve(ROOT, 'backend/tests/fixtures/formula_meta_value_parity_d1.json')
const CONTRACT = resolve(ROOT, 'backend/tests/fixtures/d1_disclosure_extract_contract.json')
const UPDATE = process.env.UPDATE_FORMULA_META_PARITY === '1'

type Variant = 'soe' | 'listed'
type Remarks = Record<string, string | null>
interface Entry { key: string; meta: string | null; value: number; digits: 2 | 4 }
interface Case { name: string; variant: Variant | null; responses: Remarks; extracted?: Remarks }

const j = (v: unknown) => JSON.stringify(v)

// ─── 输入 ────────────────────────────────────────────────────────────────────
// 金额带第三位小数（两位取整边界），D1-2 含三个固定种类 + 动态信用证，D1-4 含显式种类 / 行名种类 / 找不到种类，
// 审定表行含人工覆盖（S2）与手工调整，D1-9 含 0 利率 / 缺日期，D1-13 含「不适用」，D1-8 含未填终止确认。
const MAIN: Remarks = {
  'D1-cat-rows': j([
    { rowId: 'fixed-bank', category: '银行承兑汇票', isFixed: true, priorUnadjusted: 1000.004, priorAje: 1.5, priorRje: 0, currentIncrease: 805.555, currentDecrease: 300.1, currentAje: 5.25, currentRje: -2 },
    { rowId: 'fixed-finance', category: '财务公司承兑汇票', isFixed: true, priorUnadjusted: 0, currentIncrease: 0, currentDecrease: 0 },
    { rowId: 'fixed-commercial', category: '商业承兑汇票', isFixed: true, priorUnadjusted: 200.333, priorRje: 10, currentIncrease: 0, currentDecrease: 50.004 },
    { rowId: 'dynamic-tb-1', category: '信用证', isFixed: false, priorUnadjusted: 55021577.23, currentIncrease: 0.1, currentDecrease: 0.2 },
  ]),
  'D1-bd-individual-rows': j([
    { rowId: 'fixed-individual', label: '按单项计提', isSubRow: false, priorUnadjusted: 5, currentWriteOff: 1, currentOther: 0.25 },
  ]),
  'D1-bd-portfolio-rows': j([
    { rowId: 'fixed-portfolio', label: '按组合计提', isSubRow: false, priorUnadjusted: 0 },
    { rowId: 'sub-1', label: '银行承兑汇票组合', isSubRow: true, priorUnadjusted: 10.111, currentProvision: 4.5, currentReversal: 1.2, currentRecovery: 0.3, currentAje: 0.3 },
    { rowId: 'sub-2', label: '应收A公司', noteType: '信用证', isSubRow: true, priorUnadjusted: 2, priorAje: 0.4, currentProvision: 1, currentRecovery: 0.5, currentReversal: -2.7, currentRje: -0.1 },
  ]),
  'D1-adj-rows': j([
    { rowId: 'gross-bank', label: '银行承兑汇票', source: 'tb', 'current-aje': 7, derivedSnapshot: { 'current-aje': 5.25 } },
    { rowId: 'bd-commercial', label: '商业承兑汇票', source: 'manual', 'current-rje': -0.55 },
  ]),
  'D1-interest-rows': j([
    { rowId: 'i1', faceValue: 1000, discountRate: 0.0365, discountDate: '2025-01-01', maturityDate: '2025-03-02', bookedInterest: 6 },
    { rowId: 'i2', faceValue: 2333.33, discountRate: 0.041, discountDate: '2025-02-10', maturityDate: '2025-05-20', bookedInterest: 25.123 },
    { rowId: 'i3', faceValue: 500, discountRate: 0, bookedInterest: 0 },
    // 差异 0.004：不足一分也算「有差异」（页面 difference !== 0）
    { rowId: 'i4', faceValue: 365, discountRate: 0.01, discountDate: '2025-01-01', maturityDate: '2025-01-02', bookedInterest: 0.006 },
  ]),
  'D1-ecl-portfolio-rows': j([
    { id: 'e1', debtor: '组合一', balance: 1000.55, lossRate: 0.05, actualProvision: 40.123 },
    { id: 'e2', debtor: '组合二', balance: 333.33, lossRate: 0.123, actualProvision: 41 },
    // 2026-12-15：「从 D1-4 取数」按债务人名（去首尾空白）匹配 D1-4 同区行 —— e5 匹配组合区 sub-1
    { id: 'e5', debtor: ' 银行承兑汇票组合 ', balance: 10, lossRate: 0.1, actualProvision: 1 },
  ]),
  'D1-ecl-individual-rows': j([{ id: 'e3', debtor: '甲公司', balance: 200, lossRate: 0.5, actualProvision: 100.004 }]),
  'D1-writeoff-reversal-rows': j([
    { id: 'r1', reversalAmount: 10.555, priorProvisionAmount: 20 },
    { id: 'r2', reversalAmount: 5 },
  ]),
  'D1-writeoff-writeoff-rows': j([{ id: 'w1', writeoffAmount: 7.777 }]),
  'D1-endorse-discount-rows': j([
    { rowId: 'd1', billAmount: 300.333, isDerecognized: '否' },
    { rowId: 'd2', billAmount: 100, isDerecognized: '是' },
    { rowId: 'd3', billAmount: 55.5, isDerecognized: '' },
  ]),
  'D1-endorse-transfer-rows': j([{ rowId: 't1', billAmount: 200.004 }, { rowId: 't2', billAmount: 0.996 }]),
  'D1-sampling-vouching-rows': j([
    { id: 's1', amount: 100.105, existenceCheck: '未核实' },
    { id: 's2', amount: 50, existenceCheck: '不适用' },
    { id: 's3', amount: 30.333, creditAmount: 7.5, accuracyCheck: '一致' },
    { id: 's4', amount: 12, appropriatenessCheck: '不恰当' },
  ]),
  // ── 2026-12-15：原「只在页面算」、后端补值的 D1-3 / D1-10 / D1-11 / D1-13 检查比例 ──
  'D1-sampling-specific-samples': j([{ id: 'sp1', description: '大额票据', amount: 500.505, reason: '超重要性' }]),
  'D1-cust-rows': j([
    { rowId: 'c1', customerName: '甲医院', priorUnadjusted: 100.005, priorAje: 1.5, priorRje: 0, currentIncrease: 80.333, currentDecrease: 30.1, reclassification: -2.25, currentAje: 5, currentRje: 0.004 },
    { rowId: 'c2', customerName: '乙药房', priorUnadjusted: 0, currentIncrease: 10, currentDecrease: 0 },
  ]),
  'D1-inventory-rows': j([{ id: 'v1', noteType: '银行承兑汇票', amount: 1000.555 }, { id: 'v2', amount: 200 }]),
  'D1-rp-rows': j([
    { id: 'rp1', partyName: '关联甲', openingBalance: 100.004, debitOccurrence: 50.5, creditOccurrence: 20.333, badDebtProvision: 5.555, postHonored: 10 },
    { id: 'rp2', partyName: '关联乙', openingBalance: 0, debitOccurrence: 0, creditOccurrence: 0, badDebtProvision: 0 },
  ]),
}

function buildCases(): Case[] {
  const contract = JSON.parse(readFileSync(CONTRACT, 'utf-8')) as { responses: Remarks; extracted: Record<Variant, Remarks> }
  return [
    { name: 'main', variant: null, responses: MAIN },
    ...(['soe', 'listed'] as const).map((variant) => ({
      name: `note_${variant}`, variant, responses: contract.responses, extracted: contract.extracted[variant],
    })),
  ]
}

// ─── 取值 ────────────────────────────────────────────────────────────────────

const AMOUNT_FIELDS = [
  ['prior-unadj', 'priorUnadjusted'], ['prior-aje', 'priorAje'], ['prior-rje', 'priorRje'], ['prior-aud', 'priorAudited'],
  ['current-unadj', 'currentUnadjusted'], ['current-aje', 'currentAje'], ['current-rje', 'currentRje'], ['current-aud', 'currentAudited'],
] as const
/** 合计 / 小计在公式中心登记的三段（d1_value_bindings._TOTAL_PARTS），其余字段写入方也记、但未绑定元数据 */
const TOTAL_PARTS = new Set(['prior-unadj', 'current-unadj', 'current-aud'])

function hasRows(map: Map<string, any>, key: string): boolean {
  try {
    const parsed = JSON.parse(map.get(key)?.remark ?? '')
    return Array.isArray(parsed) && parsed.some((r) => r !== null && typeof r === 'object' && !Array.isArray(r))
  } catch {
    return false
  }
}

function storedRowIds(map: Map<string, any>, key: string): Set<string> {
  try {
    const parsed = JSON.parse(map.get(key)?.remark ?? '')
    return new Set((Array.isArray(parsed) ? parsed : []).map((r: any) => String(r?.rowId ?? '').trim()).filter(Boolean))
  } catch {
    return new Set()
  }
}

function compute(c: Case): Entry[] {
  const all: Remarks = { ...c.responses, ...(c.extracted ?? {}) }
  const map = new Map<string, any>()
  for (const [k, v] of Object.entries(all)) if (v !== null) map.set(k, { item_id: k, remark: v, conclusion: null })
  const allResponses = ref(map)
  const base = { allResponses, wpId: ref('wp'), projectId: ref('p'), isReadonly: ref(false) }
  const save = async () => {}
  const out: Entry[] = []
  const add = (key: string, meta: string | null, value: number, digits: 2 | 4 = 2) => out.push({ key, meta, value, digits })
  const amounts = (prefix: string, row: Record<string, any>, meta: (field: string) => string | null) => {
    for (const [field, camel] of AMOUNT_FIELDS) add(`${prefix}:${field}`, meta(field), Number(row[camel]))
  }

  const scope = effectScope()
  scope.run(() => {
    // D1-1 先挂：immediate watch 把 D1-2 / D1-4 派生值同步进 D1-adj-rows（与打开页面同序）
    const adj = useD1Adjudication({ ...base, saveImmediate: save, loadSubWorkpaperData: async () => ({}) })
    const sectionSlug: Record<string, string> = { gross: 'gross', 'bad-debt': 'bd', 'net-value': 'net' }
    for (const section of adj.adjudicationSections.value) {
      const sec = sectionSlug[section.sectionKey]
      // 变动率：页面 '' / 'N/A'（期初为 0 等）不显示数值 ⇒ 后端不记，这里也只取数值
      const rate = (key: string, value: unknown) => {
        if (typeof value === 'number') add(key, 'd1-1.change-rate', value, 4)
      }
      for (const row of section.rows) {
        if (sec === 'net') {
          amounts(`D1-adj-summary:${row.rowKey}`, row, (f) => (f.endsWith('-aud') ? 'd1-1.net-value' : null))
          add(`D1-adj-summary:${row.rowKey}:change`, 'd1-1.change-amount', row.change)
          rate(`D1-adj-summary:${row.rowKey}:change-rate`, row.changeRate)
        } else {
          add(`D1-adj-rows:${row.rowKey}:change`, 'd1-1.change-amount', row.change)
          rate(`D1-adj-rows:${row.rowKey}:change-rate`, row.changeRate)
        }
      }
      amounts(`D1-adj-summary:total-${sec}`, section.subtotalRow, () => 'd1-1.section-subtotal')
      add(`D1-adj-summary:total-${sec}:change`, 'd1-1.change-amount', section.subtotalRow.change)
      rate(`D1-adj-summary:total-${sec}:change-rate`, section.subtotalRow.changeRate)
    }
    const inventory = useD1InventoryCount({ ...base, saveImmediate: save, saveDebouncedText: () => {} })
    add('D1-adj-summary:total-gross:current-aud', 'd1-10.book-balance', inventory.bookBalance.value)
    if (hasRows(map, 'D1-inventory-rows')) {
      add('D1-inventory-rows:_aggregate:sumAmount', 'd1-10.count-total', inventory.sumAmount.value)
    }
    // D1-3（未搜索：小计 = 全部行）
    if (hasRows(map, 'D1-cust-rows')) {
      const cust = useD1DetailCustomer({ ...base, saveImmediate: save, relatedParties: ref([]) })
      const ids = storedRowIds(map, 'D1-cust-rows')
      const fields = [['prior-aud', 'priorAudited', 'd1-3.prior-audited'], ['current-balance', 'currentBalance', 'd1-3.closing-balance'],
        ['current-unadj', 'currentUnadjusted', 'd1-3.current-unadjusted'], ['current-aud', 'currentAudited', 'd1-3.current-audited']] as const
      for (const row of cust.rows.value) {
        if (!ids.has(row.rowId)) continue
        for (const [field, camel, meta] of fields) add(`D1-cust-rows:${row.rowId}:${field}`, meta, row[camel])
      }
      for (const [field, camel] of fields) add(`D1-cust-rows:_aggregate:${field}`, 'd1-3.subtotal', cust.subtotalRow.value[camel])
    }
    // D1-11
    if (hasRows(map, 'D1-rp-rows')) {
      const rp = useD1RelatedPartyCheck({ ...base, saveImmediate: save, saveDebouncedText: () => {} })
      for (const row of rp.rows.value) {
        add(`D1-rp-rows:${row.id}:closingBalance`, 'd1-11.closing-balance', row.closingBalance)
        add(`D1-rp-rows:${row.id}:bookValue`, 'd1-11.book-value', row.bookValue)
      }
      const s = rp.summaryRow.value
      for (const f of ['openingBalance', 'debitOccurrence', 'creditOccurrence', 'closingBalance', 'badDebtProvision', 'bookValue', 'postHonored'] as const) {
        add(`D1-rp-rows:_aggregate:${f}`, 'd1-11.total', s[f])
      }
    }

    // D1-2
    if (hasRows(map, 'D1-cat-rows')) {
      const cat = useD1DetailCategory({ ...base, saveImmediate: save })
      const ids = storedRowIds(map, 'D1-cat-rows')
      for (const row of cat.rows.value) {
        if (!ids.has(row.rowId)) continue
        add(`D1-cat-rows:${row.rowId}:prior-aud`, 'd1-2.prior-audited', row.priorAudited)
        add(`D1-cat-rows:${row.rowId}:current-aud`, 'd1-2.current-audited', row.currentAudited)
      }
      amounts('D1-cat-rows:_aggregate', cat.subtotalRow.value, (f) => (TOTAL_PARTS.has(f) ? 'd1-2.total' : null))
    }

    // D1-4
    if (hasRows(map, 'D1-bd-individual-rows') || hasRows(map, 'D1-bd-portfolio-rows')) {
      const bd = useD1BadDebt({ ...base, saveImmediate: save, eclTestTotal: ref(null) })
      for (const [item, rows] of [['D1-bd-individual-rows', bd.individualRows.value], ['D1-bd-portfolio-rows', bd.portfolioRows.value]] as const) {
        const ids = storedRowIds(map, item)
        for (const row of rows) {
          if (!ids.has(row.rowId)) continue
          add(`${item}:${row.rowId}:prior-aud`, 'd1-4.prior-audited', row.priorAudited)
          add(`${item}:${row.rowId}:current-aud`, 'd1-4.current-audited', row.currentAudited)
        }
      }
      const sub = bd.subtotalRow.value
      amounts('D1-bd-total:_aggregate', sub, (f) => (TOTAL_PARTS.has(f) ? 'd1-4.subtotal' : null))
      add('D1-bd-total:_aggregate:net-provision', 'd1-4.net-provision', calcSourceEclProfitLoss(sub.currentProvision, sub.currentReversal))
      for (const row of bd.noteTypeRows.value) {
        const slug = d1CategorySlug(row.rowId, row.noteType)
        if (!slug) continue
        amounts(`D1-bd-notetype:${slug}`, row, (f) => (TOTAL_PARTS.has(f) ? 'd1-4.note-type-subtotal' : null))
      }
    }

    // D1-8
    if (hasRows(map, 'D1-endorse-discount-rows') || hasRows(map, 'D1-endorse-transfer-rows')) {
      const endorse = useD1EndorsementDetail({ ...base, saveImmediate: save })
      const cross = useD1CrossSheet({ allResponses })
      const agg = 'D1-endorse-total:_aggregate'
      add(`${agg}:discountTotal`, 'd1-8.section-totals', endorse.discountTotal.value.billAmount)
      add(`${agg}:endorseTransferTotal`, 'd1-8.section-totals', endorse.endorseTotal.value.billAmount)
      add(`${agg}:discountNotDerecognized`, 'd1-8.discount-not-derecognized', cross.discountNotDerecognizedTotal.value)
      add(`${agg}:endorseTransferTotal`, 'd1-8.endorsed-transfer-total', cross.endorsedTransferTotal.value)
    }

    // D1-9
    if (hasRows(map, 'D1-interest-rows')) {
      const it = useD1InterestCheck({ ...base, saveImmediate: save })
      const agg = 'D1-interest-rows:_aggregate'
      add(`${agg}:noteAmountTotal`, 'd1-9.totals', it.totalRow.value.faceValue)
      add(`${agg}:interestTotal`, 'd1-9.totals', it.totalRow.value.calculatedInterest)
      add(`${agg}:bookInterestTotal`, 'd1-9.totals', it.totalRow.value.bookedInterest)
      add(`${agg}:differenceTotal`, 'd1-9.totals', it.totalDifference.value)
      add(`${agg}:diffCount`, 'd1-9.totals', it.differenceCount.value)
      add(`${agg}:maxAbsDiff`, 'd1-9.totals', it.maxDifference.value)
    }

    // D1-13
    if (hasRows(map, 'D1-sampling-vouching-rows')) {
      const sv = useD1SamplingVouching({ ...base, saveImmediate: save, saveDebouncedText: () => {} })
      add('D1-sampling-vouching-rows:_aggregate:checkedCount', 'd1-13.checked', sv.checkedCount.value)
      add('D1-sampling-vouching-rows:_aggregate:checkedAmountTotal', 'd1-13.checked', sv.checkedAmountTotal.value)
    }
    // D1-13 检查比例（同 D1TabVoucherCheck.inspectionRatios：借 / 贷 = 凭证检查行合计，期末 = 特定样本合计）
    if (hasRows(map, 'D1-sampling-vouching-rows') || hasRows(map, 'D1-sampling-specific-samples')) {
      const sv = useD1SamplingVouching({ ...base, saveImmediate: save, saveDebouncedText: () => {} })
      const ratios = d1InspectionRatios(allResponses.value, {
        debit: sv.vouchingRows.value.reduce((s, r) => s + (Number(r.amount) || 0), 0),
        credit: sv.vouchingRows.value.reduce((s, r) => s + (Number(r.creditAmount) || 0), 0),
        ending: sv.specificSamples.value.reduce((s, r) => s + (Number(r.amount) || 0), 0),
      })
      for (const r of ratios) {
        if (r.ratio !== null) add(`D1-sampling-vouching-rows:_aggregate:${r.key}InspectionRatio`, 'd1-13.inspection-ratios', r.ratio, 4)
      }
    }

    // D1-15（页面 onMounted 调 hydrate）
    if (hasRows(map, 'D1-ecl-portfolio-rows') || hasRows(map, 'D1-ecl-individual-rows')) {
      const ecl = useD1EclCalc({ ...base, saveImmediate: save, debouncedSave: save, isReadonly: ref(true) })
      ecl.hydrate()
      const g = ecl.grandTotalRow.value
      for (const f of ['shouldProvision', 'actualProvision', 'difference'] as const) {
        add(`D1-ecl-total:_aggregate:${f}`, 'd1-15.total', g[f])
      }
      // 「从 D1-4 取数」：另起一份数据点按钮（会改 ④ 与落库），按钮填进 ④ 的数 = 后端记的取数值
      const pullMap = ref(new Map(map))
      const pull = useD1EclCalc({ ...base, allResponses: pullMap, saveImmediate: save, debouncedSave: save, isReadonly: ref(false) })
      pull.hydrate()
      pull.pullFromD1_4()
      for (const [item, rows] of [['D1-ecl-portfolio-rows', pull.portfolioRows.value], ['D1-ecl-individual-rows', pull.individualRows.value]] as const) {
        for (const row of rows) if (row.autoPulled) add(`${item}:${row.id}:pulledFromD14`, 'd1-15.pull-from-d1-4', row.actualProvision)
      }
    }

    // D1-16
    if (hasRows(map, 'D1-writeoff-reversal-rows') || hasRows(map, 'D1-writeoff-writeoff-rows')) {
      const wo = useD1WriteoffCheck({ ...base, saveImmediate: save, saveDebouncedText: () => {}, ooSessionActive: ref(false) })
      add('D1-writeoff-total:_aggregate:reversalTotal', 'd1-16.totals', wo.reversalTotalE.value)
      add('D1-writeoff-total:_aggregate:priorProvisionTotal', 'd1-16.totals', wo.reversalTotalF.value)
      add('D1-writeoff-total:_aggregate:writeoffTotal', 'd1-16.totals', wo.writeoffTotalC.value)
    }

    // 附注（本项目模板那一版）
    if (c.variant) {
      const v = c.variant
      const extracted = c.extracted ?? {}
      const present = (table: string) => extracted[`D1-disc-${v}-${table}`] != null
      const d = useD1Disclosure({ ...base, variant: v, saveImmediate: save, isReadonly: ref(true) })
      const sumFields = ['endBalance', 'endProvision', 'endBookValue', 'priorBalance', 'priorProvision', 'priorBookValue'] as const
      for (const row of d.categorySummaryRows.value) {
        for (const f of sumFields) add(`D1-note-category-summary:${row.rowId}:${f}`, 'note.category-summary', row[f])
      }
      for (const [period, rows] of [['end', d.classEndRows.value], ['prior', d.classPriorRows.value]] as const) {
        if (!present(`class-${period}-rows`)) continue
        for (const row of rows) {
          const item = `D1-note-class-${period}-rows:${row.rowId}`
          add(`${item}:ratio`, 'note.class-derived-columns', row.ratio, 4)
          add(`${item}:lossRate`, 'note.class-derived-columns', row.lossRate, 4)
          add(`${item}:bookValue`, 'note.class-derived-columns', row.bookValue)
        }
      }
      if (present('movement-rows')) {
        for (const r of d.movementRows.value) {
          add(`D1-note-movement-rows:${r.rowId}:endBalance`, 'note.movement-ending',
            calcDisclosureBadDebtEnd(r.priorBalance, r.provision, r.reversal, r.writeOff, r.transfer, r.other))
        }
      }
      if (present('pledged-rows')) add('D1-note-pledged-rows:_aggregate:pledgedAmount', 'note.subtotals', d.pledgedTotal.value.pledgedAmount)
      if (present('endorsed-rows')) {
        add('D1-note-endorsed-rows:_aggregate:derecognizedAmount', 'note.subtotals', d.endorsedTotal.value.derecognizedAmount)
        add('D1-note-endorsed-rows:_aggregate:notDerecognizedAmount', 'note.subtotals', d.endorsedTotal.value.notDerecognizedAmount)
      }
      if (present('transfer-rows')) add('D1-note-transfer-rows:_aggregate:transferAmount', 'note.subtotals', d.transferTotal.value.transferAmount)
      // 国企④组合计提明细小计与合计（分类表或账龄明细有存表时才有数，后端同口径）
      if (v === 'soe' && (present('class-end-rows') || hasRows(map, 'D1-disc-soe-bank-portfolio-end-rows')
        || hasRows(map, 'D1-disc-soe-commercial-portfolio-end-rows'))) {
        for (const r of buildD1SoeAgingRows(d)) {
          if (r.rowKind === 'detail') continue
          const item = `D1-note-soe-portfolio-rows:${r.rowId}`
          add(`${item}:balance`, 'note.soe-portfolio-subtotals', r.balance)
          add(`${item}:provision`, 'note.soe-portfolio-subtotals', r.provision)
          add(`${item}:lossRate`, 'note.soe-portfolio-subtotals', r.lossRate, 4)
        }
      }
    }
  })
  scope.stop()
  const order = (e: Entry) => `${e.key}\u0000${e.meta ?? ''}`
  return out.sort((a, b) => (order(a) < order(b) ? -1 : order(a) > order(b) ? 1 : 0))
}

function buildFixture() {
  return {
    _comment: 'vitest generateFormulaMetaParityFixture.spec.ts 用页面真 composable 生成（UPDATE_FORMULA_META_PARITY=1 写盘）；'
      + 'pytest tests/formula_hub/test_d1_meta_value_parity.py 用同一输入跑写入方，按 key 断言 round(value, digits) 相等。'
      + 'meta 为 null 的是写入方也记、但公式中心没有绑定的字段',
    cases: buildCases().map((c) => ({ ...c, expected: compute(c) })),
  }
}

describe('D1 公式元数据 B 类值对拍夹具', () => {
  // composable 在组件外挂载：onBeforeUnmount / inject 的「无组件实例」告警与取值无关，静音
  beforeAll(() => { vi.spyOn(console, 'warn').mockImplementation(() => {}) })
  afterAll(() => { vi.restoreAllMocks() })

  it('与后端夹具逐值一致', () => {
    const fresh = JSON.parse(JSON.stringify(buildFixture()))
    if (UPDATE) writeFileSync(FIXTURE, JSON.stringify(fresh, null, 2) + '\n', 'utf-8')
    const stored = JSON.parse(readFileSync(FIXTURE, 'utf-8'))
    expect(stored).toEqual(fresh)
  })

  it('夹具覆盖 36 个 B 类元数据 id（23 个原有 + 2026-12-15 补后端值的 13 个），数值有限', () => {
    const entries = buildFixture().cases.flatMap((c) => c.expected)
    const metas = new Set(entries.map((e) => e.meta).filter(Boolean))
    expect([...metas].sort()).toEqual([
      'd1-1.change-amount', 'd1-1.change-rate', 'd1-1.net-value', 'd1-1.section-subtotal', 'd1-10.book-balance',
      'd1-10.count-total', 'd1-11.book-value', 'd1-11.closing-balance', 'd1-11.total', 'd1-13.checked',
      'd1-13.inspection-ratios', 'd1-15.pull-from-d1-4', 'd1-15.total', 'd1-16.totals', 'd1-2.current-audited',
      'd1-2.prior-audited', 'd1-2.total', 'd1-3.closing-balance', 'd1-3.current-audited', 'd1-3.current-unadjusted',
      'd1-3.prior-audited', 'd1-3.subtotal',
      'd1-4.current-audited', 'd1-4.net-provision', 'd1-4.note-type-subtotal', 'd1-4.prior-audited', 'd1-4.subtotal',
      'd1-8.discount-not-derecognized', 'd1-8.endorsed-transfer-total', 'd1-8.section-totals', 'd1-9.totals',
      'note.category-summary', 'note.class-derived-columns', 'note.movement-ending', 'note.soe-portfolio-subtotals',
      'note.subtotals',
    ])
    expect(entries.every((e) => Number.isFinite(e.value))).toBe(true)
  })
})

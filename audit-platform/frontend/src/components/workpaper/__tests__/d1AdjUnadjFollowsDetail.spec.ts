/**
 * D-3：D1-1 审定表有明细的票据种类，未审数跟随明细（spec consol-note-d1-refresh-integrity 待决策 D-3）。
 *
 * 用户 2026-12-15 拍板：有明细的种类（原值 = D1-2 有该种类的行；坏账 = D1-4 有归入该种类的非零明细行），
 * 未审数只读、取明细；人工只能改审计调整 / 重分类调整，以及没有明细的种类。存量人工值改为跟随明细，
 * 旧值留在 `replacedManual`，页面悬浮提示。前后端同口径（后端 linkage_d1，对拍夹具见 d1AdjudicationSyncParity）。
 *
 * 三层：真调 `useD1Adjudication`（同步器把旧值记下、行带 followFields）/ 模板源码守卫（未审数格只读、
 * 调整列仍可编辑）/ `D1CellFollowBadge` 挂载（标明跟随哪张表、旧值悬浮文字）。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

import { mount } from '@vue/test-utils'
import { ref } from 'vue'
import { describe, expect, it, vi } from 'vitest'

import D1CellFollowBadge from '../d1/D1CellFollowBadge.vue'
import {
  D1_ADJ_ROWS_KEY,
  readD1AdjudicationTotals,
  readD1DetailSlugs,
} from '../composables/d1AdjudicationModel'
import { useD1Adjudication, type AdjudicationDetailRow } from '../composables/useD1Adjudication'

type Resp = { item_id: string; conclusion: string | null; remark: string | null }

const CAT_ROWS = [
  { rowId: 'fixed-bank', category: '银行承兑汇票', priorUnadjusted: 100, currentIncrease: 50, currentDecrease: 30 },
]
/** D1-4 只有商业承兑明细 ⇒ 坏账银承没有明细（全 0 小计不算），仍可人工 */
const BD_PORTFOLIO = [{ rowId: 'sub-c', label: '商业承兑汇票组合', priorUnadjusted: 2, currentProvision: 3 }]
const ADJ_ROWS = [
  { rowId: 'gross-bank', label: '银行承兑汇票', source: 'manual', 'current-unadj': 999, 'current-aje': 7 },
  { rowId: 'bd-bank', label: '银行承兑汇票', source: 'manual', 'current-unadj': 45 },
  { rowId: 'bd-commercial', label: '商业承兑汇票', source: 'legacy', 'current-unadj': 9 },
]

function seedMap(adj: unknown[] = ADJ_ROWS): Map<string, Resp> {
  const seed: Record<string, unknown> = {
    'D1-cat-rows': CAT_ROWS, 'D1-bd-portfolio-rows': BD_PORTFOLIO, [D1_ADJ_ROWS_KEY]: adj,
  }
  return new Map(Object.entries(seed).map(([k, v]) => [k, { item_id: k, conclusion: null, remark: JSON.stringify(v) }]))
}

function setup(map = seedMap()) {
  const allResponses = ref(map)
  const api = useD1Adjudication({
    allResponses,
    wpId: ref('wp-1'),
    projectId: ref('proj-1'),
    saveImmediate: vi.fn(async () => undefined),
    loadSubWorkpaperData: vi.fn(async () => ({})),
    isReadonly: ref(false),
    openReviewDialog: vi.fn(),
    tbSeedAmount: ref(0),
  } as unknown as Parameters<typeof useD1Adjudication>[0])
  return { api, allResponses }
}

function rowsOf(api: ReturnType<typeof useD1Adjudication>): Record<string, AdjudicationDetailRow> {
  return Object.fromEntries(api.adjudicationSections.value.flatMap((s) => s.rows).map((r) => [r.rowKey, r]))
}

describe('有明细的种类：未审数跟随明细', () => {
  it('有明细判定：原值看 D1-2 行、坏账看 D1-4 非零明细行', () => {
    const slugs = readD1DetailSlugs(seedMap() as never)
    expect([...slugs.gross]).toEqual(['bank'])
    expect([...slugs.bd]).toEqual(['commercial'])
  })

  it('读取入口按明细显示（同步前），没有明细的种类照用人工值', () => {
    const t = readD1AdjudicationTotals(seedMap() as never)
    expect(t.gross.bank.currentUnadjusted).toBe(120)
    expect(t.gross.bank.currentAje).toBe(7)
    expect(t.provision.commercial.currentUnadjusted).toBe(5)
    expect(t.provision.bank.currentUnadjusted).toBe(45)
    expect([t.grossFollowsDetail.bank, t.provisionFollowsDetail.commercial, t.provisionFollowsDetail.bank]).toEqual([true, true, false])
    // 跟随的格不再出现 S2 / S4（覆盖标记与「恢复取数」不显示）
    expect(t.grossCellStates.bank['current-unadj']).toBe('S3')
    expect(t.grossCellStates.bank['current-aje']).toBe('S2')
  })

  it('🔴 打开页面同步：旧人工值记进 replacedManual，行带 followFields；人工 AJE 与无明细种类不动', () => {
    const { api, allResponses } = setup()
    const stored = JSON.parse(allResponses.value.get(D1_ADJ_ROWS_KEY)!.remark!) as Array<Record<string, unknown>>
    const byId = Object.fromEntries(stored.map((r) => [r.rowId, r]))
    expect([byId['gross-bank']['current-unadj'], byId['gross-bank']['current-aje']]).toEqual([120, 7])
    expect(byId['gross-bank'].replacedManual).toEqual({ 'current-unadj': 999 })
    expect(byId['bd-commercial'].replacedManual).toEqual({ 'current-unadj': 9 })
    expect(byId['bd-bank']['current-unadj']).toBe(45)
    expect(byId['bd-bank'].replacedManual).toBeUndefined()

    const rows = rowsOf(api)
    expect(rows['gross-bank'].followFields).toEqual(['prior-unadj', 'current-unadj'])
    expect(rows['gross-bank'].replacedManual).toEqual({ 'current-unadj': 999 })
    expect(rows['bd-commercial'].followFields).toEqual(['prior-unadj', 'current-unadj'])
    expect(rows['bd-bank'].followFields).toEqual([])
    expect(rows['net-bank'].followFields).toEqual([])
  })

  it('🔴 页面再编辑别的格（AJE）后，旧值仍随行落库（不被整清单写入丢掉）', () => {
    const { api, allResponses } = setup()
    api.updateCell('gross-bank', 'current-aje', 8)
    const stored = JSON.parse(allResponses.value.get(D1_ADJ_ROWS_KEY)!.remark!) as Array<Record<string, unknown>>
    const bank = stored.find((r) => r.rowId === 'gross-bank')!
    expect(bank['current-aje']).toBe(8)
    expect(bank.replacedManual).toEqual({ 'current-unadj': 999 })
  })
})

// ─── 模板源码守卫 ───────────────────────────────────────────────────────────

const TAB_SRC = readFileSync(resolve(__dirname, '../d1/D1TabAdjudication.vue'), 'utf-8')

function inputGuardOf(field: string): string {
  const at = TAB_SRC.indexOf(`updateCell(row.rowKey, '${field}'`)
  expect(at, `找不到 ${field} 的编辑入口`).toBeGreaterThan(0)
  const head = TAB_SRC.slice(0, at)
  const vIf = head.slice(head.lastIndexOf('v-if="'))
  return vIf.slice(0, vIf.indexOf('"', 6) + 1)
}

describe('D1TabAdjudication 模板', () => {
  it.each(['prior-unadj', 'current-unadj'])('🔴 %s 输入框在跟随明细时不出现（只读）', (field) => {
    expect(inputGuardOf(field)).toBe(`v-if="row.isEditable && !isReadonly && !followsDetail(row, '${field}')"`)
    expect(TAB_SRC).toContain(`<D1CellFollowBadge :row="row" field="${field}" />`)
  })

  it.each(['prior-aje', 'prior-rje', 'current-aje', 'current-rje'])('%s 仍可编辑（不看跟随明细）', (field) => {
    expect(inputGuardOf(field)).toBe('v-if="row.isEditable && !isReadonly"')
  })
})

// ─── 跟随标记挂载 ───────────────────────────────────────────────────────────

const STUBS = {
  'el-tooltip': { props: ['content'], template: '<span class="stub-tip" :data-tip="content"><slot /></span>' },
  'el-tag': { template: '<span class="stub-tag"><slot /></span>' },
}

function badgeRow(rowKey: string, followFields: string[], replacedManual: Record<string, number> = {}) {
  return { rowKey, label: '银行承兑汇票', followFields, replacedManual, cellStates: {} } as unknown as AdjudicationDetailRow
}

describe('D1CellFollowBadge', () => {
  it('不跟随的格不显示', () => {
    const w = mount(D1CellFollowBadge, { props: { row: badgeRow('bd-bank', []), field: 'current-unadj' }, global: { stubs: STUBS } })
    expect(w.find('.stub-tag').exists()).toBe(false)
  })

  it('原值标明「跟随 D1-2」，坏账标明「跟随 D1-4」', () => {
    const gross = mount(D1CellFollowBadge, { props: { row: badgeRow('gross-bank', ['current-unadj']), field: 'current-unadj' }, global: { stubs: STUBS } })
    expect(gross.find('.stub-tag').text()).toBe('跟随 D1-2')
    const bd = mount(D1CellFollowBadge, { props: { row: badgeRow('bd-commercial', ['prior-unadj']), field: 'prior-unadj' }, global: { stubs: STUBS } })
    expect(bd.find('.stub-tag').text()).toBe('跟随 D1-4')
    expect(bd.find('.stub-tip').attributes('data-tip')).toContain('不能手工修改')
  })

  it('🔴 有被替换的旧人工值：标记区分，悬浮写明原人工值', () => {
    const w = mount(D1CellFollowBadge, {
      props: { row: badgeRow('gross-bank', ['current-unadj'], { 'current-unadj': 12345 }), field: 'current-unadj' },
      global: { stubs: STUBS },
    })
    expect(w.find('.stub-tag').text()).toBe('跟随 D1-2·有旧值')
    expect(w.find('.stub-tip').attributes('data-tip')).toMatch(/^原人工值 12,345\.00，已改为跟随明细。/)
  })
})

/**
 * D-2 / D-3 收尾（spec consol-note-d1-refresh-integrity）：
 * ① D1-2 金额全 0 的骨架行不算「有明细」：审定表人工未审数不被清零，改为提示不一致；
 * ② 已勾选「本期确认无业务」⇒ 审定表算已取到数（loaded），D1-10/11/12、披露主表不再显示「未加载」；
 * ③ 打开页面时同步器替换人工未审数 ⇒ 弹一次提示，同一批不重复弹。
 * 后端同口径：linkage_d1.gross_detail_slugs / d1_disclosure_extract.skeleton_manual_conflicts / adjudication_totals.loaded。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

import { ref } from 'vue'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const notify = vi.fn()
vi.mock('element-plus', async (orig) => ({ ...(await orig<typeof import('element-plus')>()), ElNotification: (o: unknown) => notify(o) }))

import {
  D1_ADJ_ROWS_KEY,
  diffD1ReplacedManual,
  readD1AdjudicationTotals,
  readD1DetailSlugs,
} from '../composables/d1AdjudicationModel'
import { d1SkeletonConflictText, readD1SkeletonManualConflicts } from '../composables/d1SkeletonConflicts'
import { D1_ZERO_CONFIRMED_KEY } from '../composables/d1ZeroConfirmation'
import { useD1Adjudication } from '../composables/useD1Adjudication'
import { useD1InventoryCount } from '../composables/useD1InventoryCount'
import { notifyD1ReplacedManual } from '../d1/d1ReplacedManualNotice'

type Resp = { item_id: string; conclusion: string | null; remark: string | null }

const ZERO_BANK = { rowId: 'fixed-bank', category: '银行承兑汇票', isFixed: true, priorUnadjusted: 0, priorAje: 0, priorRje: 0, currentIncrease: 0, currentDecrease: 0, currentAje: 0, currentRje: 0 }
const ZERO_COMMERCIAL = { ...ZERO_BANK, rowId: 'fixed-commercial', category: '商业承兑汇票' }
const MANUAL_BANK = { rowId: 'gross-bank', label: '银行承兑汇票', source: 'manual', 'prior-unadj': 12345, 'current-unadj': 12345 }

function mapOf(seed: Record<string, unknown>): Map<string, Resp> {
  return new Map(Object.entries(seed).map(([k, v]) => [k, { item_id: k, conclusion: null, remark: typeof v === 'string' ? v : JSON.stringify(v) }]))
}

function setup(map: Map<string, Resp>) {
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

function storedRows(allResponses: { value: Map<string, Resp> }): Record<string, Record<string, unknown>> {
  const raw = allResponses.value.get(D1_ADJ_ROWS_KEY)?.remark
  return Object.fromEntries((raw ? JSON.parse(raw) : []).map((r: Record<string, unknown>) => [r.rowId, r]))
}

describe('D1-2 全 0 骨架行不算有明细', () => {
  it('只有全 0 行 ⇒ 不算；同一种类任一行非零 ⇒ 算', () => {
    expect([...readD1DetailSlugs(mapOf({ 'D1-cat-rows': [ZERO_BANK, ZERO_COMMERCIAL] }) as never).gross]).toEqual([])
    const mixed = mapOf({ 'D1-cat-rows': [ZERO_BANK, { ...ZERO_BANK, rowId: '', category: '银行承兑', currentAje: 3 }] })
    expect([...readD1DetailSlugs(mixed as never).gross]).toEqual(['bank'])
  })

  it('🔴 打开页面：人工未审数保留、不记旧值、不弹替换提示，改为列出不一致', () => {
    const { api, allResponses } = setup(mapOf({ 'D1-cat-rows': [ZERO_BANK, ZERO_COMMERCIAL], [D1_ADJ_ROWS_KEY]: [MANUAL_BANK] }))
    const bank = storedRows(allResponses)['gross-bank']
    expect([bank['prior-unadj'], bank['current-unadj'], bank.replacedManual]).toEqual([12345, 12345, undefined])
    expect(api.replacedManualNotice.value).toEqual([])
    expect(api.skeletonManualConflicts.value).toEqual([{ slug: 'bank', label: '银行承兑汇票', prior: 12345, current: 12345 }])
    expect(d1SkeletonConflictText(api.skeletonManualConflicts.value)).toBe(
      '银行承兑汇票在 D1-2 只有金额全为 0 的行，审定表未审数期初 12,345.00、期末 12,345.00未跟随明细，请在 D1-2 补录该种类金额或核对审定表')
    const t = readD1AdjudicationTotals(allResponses.value as never)
    expect([t.gross.bank.currentUnadjusted, t.grossFollowsDetail.bank]).toEqual([12345, false])
  })

  it('审定表该种类未审数为 0 ⇒ 不列不一致；D1-2 有非零行 ⇒ 跟随、不列', () => {
    expect(readD1SkeletonManualConflicts(mapOf({ 'D1-cat-rows': [ZERO_BANK] }) as never)).toEqual([])
    const filled = mapOf({ 'D1-cat-rows': [{ ...ZERO_BANK, priorUnadjusted: 5 }], [D1_ADJ_ROWS_KEY]: [MANUAL_BANK] })
    expect(readD1SkeletonManualConflicts(filled as never)).toEqual([])
  })
})

describe('确认无业务 ⇒ loaded', () => {
  const zero = { 'D1-cat-rows': [ZERO_BANK] }
  const confirm = JSON.stringify({ confirmed: true, confirmedBy: '甲', confirmedAt: '2026-12-15T10:00:00Z' })

  it('全零未确认 ⇒ 未加载；已确认 ⇒ 已加载、hasData 仍为假（矛盾判定照旧）', () => {
    const t0 = readD1AdjudicationTotals(mapOf(zero) as never)
    expect([t0.hasData, t0.zeroConfirmed, t0.loaded]).toEqual([false, false, false])
    const t1 = readD1AdjudicationTotals(mapOf({ ...zero, [D1_ZERO_CONFIRMED_KEY]: confirm }) as never)
    expect([t1.hasData, t1.zeroConfirmed, t1.loaded]).toEqual([false, true, true])
    const cancelled = JSON.stringify({ confirmed: false, confirmedBy: '甲', confirmedAt: '' })
    expect(readD1AdjudicationTotals(mapOf({ ...zero, [D1_ZERO_CONFIRMED_KEY]: cancelled }) as never).loaded).toBe(false)
  })

  it('🔴 D1-10 监盘：已确认 ⇒ 账面余额按 0 显示（不再「未加载」）', () => {
    const run = (seed: Record<string, unknown>) => useD1InventoryCount({
      allResponses: ref(mapOf(seed)),
      wpId: ref('wp-1'),
      projectId: ref('proj-1'),
      saveImmediate: vi.fn(async () => undefined),
      saveDebouncedText: vi.fn(),
      isReadonly: ref(false),
    } as unknown as Parameters<typeof useD1InventoryCount>[0])
    expect(run(zero).bookBalanceLoaded.value).toBe(false)
    const confirmed = run({ ...zero, [D1_ZERO_CONFIRMED_KEY]: confirm })
    expect([confirmed.bookBalanceLoaded.value, confirmed.bookBalance.value]).toEqual([true, 0])
  })

  it.each([
    ['composables/useD1InventoryCount.ts', 'bookBalanceLoaded: ComputedRef<boolean> = computed(() => adjTotals.value.loaded)'],
    ['composables/useD1RelatedPartyCheck.ts', 'adjDataLoaded: ComputedRef<boolean> = computed(() => adjTotals.value.loaded)'],
    ['composables/useD1PledgeCheck.ts', 'adjDataLoaded: ComputedRef<boolean> = computed(() => adjTotals.value.loaded)'],
    ['composables/useD1PledgeCheck.ts', 'adjTotals.value.loaded ? adjTotals.value.netTotal.currentAudited : null'],
    ['composables/useD1Disclosure.ts', "adjTotals.value.loaded ? 'loaded' : 'empty'"],
    ['composables/useD1Disclosure.ts', 'if (!t.loaded && importedTopSummaryRows.value.length > 0)'],
  ])('🔴 %s「未加载」判据看 loaded', (file, snippet) => {
    expect(readFileSync(resolve(__dirname, '..', file), 'utf-8')).toContain(snippet)
  })
})

describe('打开页面替换提示', () => {
  beforeEach(() => { notify.mockReset() })

  const CAT = [{ rowId: 'fixed-bank', category: '银行承兑汇票', priorUnadjusted: 100, currentIncrease: 50, currentDecrease: 30 }]

  it('🔴 同步替换人工未审数 ⇒ 列出被替换的格', () => {
    const { api } = setup(mapOf({ 'D1-cat-rows': CAT, [D1_ADJ_ROWS_KEY]: [{ rowId: 'gross-bank', label: '银行承兑汇票', source: 'manual', 'current-unadj': 999 }] }))
    expect(api.replacedManualNotice.value).toEqual([{ rowId: 'gross-bank', field: 'current-unadj', old: 999, now: 120 }])
  })

  it('diffD1ReplacedManual：已跟随、旧值早已记下 ⇒ 不再列出', () => {
    const before = mapOf({ [D1_ADJ_ROWS_KEY]: [{ rowId: 'gross-bank', label: 'x', source: 'tb', 'current-unadj': 120, replacedManual: { 'current-unadj': 999 } }] })
    const after = JSON.stringify([{ rowId: 'gross-bank', label: 'x', source: 'tb', 'current-unadj': 120, replacedManual: { 'current-unadj': 999 } }])
    expect(diffD1ReplacedManual(before as never, after)).toEqual([])
    // 明细变了、跟随值随之变（120 → 150），旧值还是早先记的 999 ⇒ 不是本次替换人工值，不列
    const followed = JSON.stringify([{ rowId: 'gross-bank', label: 'x', source: 'tb', 'current-unadj': 150, replacedManual: { 'current-unadj': 999 } }])
    expect(diffD1ReplacedManual(before as never, followed)).toEqual([])
    const reentered = mapOf({ [D1_ADJ_ROWS_KEY]: [{ rowId: 'gross-bank', label: 'x', source: 'tb', 'current-unadj': 777, replacedManual: { 'current-unadj': 999 } }] })
    const replaced = JSON.stringify([{ rowId: 'gross-bank', label: 'x', source: 'tb', 'current-unadj': 120, replacedManual: { 'current-unadj': 777 } }])
    expect(diffD1ReplacedManual(reentered as never, replaced)).toEqual([{ rowId: 'gross-bank', field: 'current-unadj', old: 777, now: 120 }])
  })

  it('🔴 弹一次中文提示（格数 + 悬浮查看原值），同一批不重复弹', () => {
    const shown = new Set<string>()
    const changes = [
      { rowId: 'gross-bank', field: 'current-unadj', old: 12345, now: 0 },
      { rowId: 'bd-commercial', field: 'prior-unadj', old: 1, now: 5 },
    ]
    // eslint-disable-next-line gt-audit/no-amount-toFixed -- 测试替身格式化，只为断言文字
    const fmt = (v: number) => v.toFixed(2)
    expect(notifyD1ReplacedManual(changes, shown, () => '银行承兑汇票', fmt)).toBe(2)
    expect(notify).toHaveBeenCalledTimes(1)
    const arg = notify.mock.calls[0][0] as { title: string; message: { children: string } }
    expect(arg.title).toBe('审定表有 2 格人工未审数已改为跟随明细')
    expect(arg.message.children).toContain('原值·银行承兑汇票·期末未审：12345.00 → 0.00（跟随 D1-2）')
    expect(arg.message.children).toContain('坏账准备·银行承兑汇票·期初未审：1.00 → 5.00（跟随 D1-4）')
    expect(arg.message.children).toContain('可在格子悬浮查看原值')
    expect(notifyD1ReplacedManual(changes, shown, () => '', fmt)).toBe(0)
    expect(notify).toHaveBeenCalledTimes(1)
  })

  it('页面接线：watch replacedManualNotice（immediate）交 notifyD1ReplacedManual，并显示不一致提示', () => {
    const src = readFileSync(resolve(__dirname, '../d1/D1TabAdjudication.vue'), 'utf-8')
    expect(src).toMatch(/watch\(replacedManualNotice, \(changes\) => \{\s*notifyD1ReplacedManual\(changes, shownReplacements,/)
    expect(src).toContain('}, { immediate: true })')
    expect(src).toContain('v-if="skeletonManualConflicts.length"')
    expect(src).toContain(':description="d1SkeletonConflictText(skeletonManualConflicts)"')
  })
})

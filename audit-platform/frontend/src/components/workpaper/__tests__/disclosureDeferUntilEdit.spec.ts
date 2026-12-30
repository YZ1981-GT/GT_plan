/**
 * 披露页签「打开不写库」（spec page-4xx-and-open-without-write R2）。
 *
 * 披露页签的自动同步大多由深度 watch 驱动：挂载回填、宿主重载、两阶段加载同样会让 watch 触发，
 * 于是打开底稿就 POST `sync-from-workpaper`、挂载回填还会 PUT 披露键（和平药房实测 G14 / I3）。
 * 现在：①挂载回填只改内存 ②`useDisclosureAutoSync({ deferUntilEdit: true })` 在用户第一次编辑前只挂起调度
 * ③用户保存入口包 `autoSync.trackEdit`，第一次编辑补排同步。
 *
 * 行为判据（G12 / G13 / G14 两版）：打开 5 秒内 0 次保存、0 次同步；改附注说明后整块保存（含回填值）并同步一次。
 * 结构判据：凡在 watch 回调里调 `scheduleAutoSync` 的文件，必须开 `deferUntilEdit: true`，且有用户编辑入口
 * （`trackEdit(` / `noteUserEdit(`），没有编辑入口的纯派生页签登记在 `NO_EDIT_PATH` 并写原因。
 */
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, nextTick, ref } from 'vue'
import { parse as parseSfc } from '@vue/compiler-sfc'
import ts from 'typescript'

const h = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), apiGet: vi.fn(), apiPost: vi.fn(), apiPut: vi.fn() }))
vi.mock('@/utils/http', () => ({ default: { get: h.get, post: h.post, put: h.put } }))
vi.mock('@/services/apiProxy', () => ({ api: { get: h.apiGet, post: h.apiPost, put: h.apiPut } }))
vi.mock('vue-router', () => ({
  useRouter: () => ({ push: vi.fn(() => Promise.resolve()) }),
  useRoute: () => ({ params: {}, query: {}, path: '/', name: 'wp' }),
}))
vi.mock('element-plus', async () => ({
  ...(await vi.importActual<Record<string, unknown>>('element-plus')),
  ElMessage: { success: vi.fn(), warning: vi.fn(), error: vi.fn(), info: vi.fn() },
}))

import G12TabDisclosureListed from '../g12-net-hedge-gains/core/G12TabDisclosureListed.vue'
import G12TabDisclosureSOE from '../g12-net-hedge-gains/core/G12TabDisclosureSOE.vue'
import G13TabDisclosureListed from '../g13-fair-value-changes/G13TabDisclosureListed.vue'
import G13TabDisclosureSOE from '../g13-fair-value-changes/G13TabDisclosureSOE.vue'
import G14TabDisclosureListed from '../g14-credit-impairment-loss/G14TabDisclosureListed.vue'
import G14TabDisclosureSOE from '../g14-credit-impairment-loss/G14TabDisclosureSOE.vue'
import K12TabDisclosureListed from '../k12/core/K12TabDisclosureListed.vue'
import K12TabDisclosureSoe from '../k12/core/K12TabDisclosureSoe.vue'
import K13TabDisclosureListed from '../k13/core/K13TabDisclosureListed.vue'
import K13TabDisclosureSoe from '../k13/core/K13TabDisclosureSoe.vue'
import I3TabDisclosureListed from '../i3/core/I3TabDisclosureListed.vue'
import I3TabDisclosureSoe from '../i3/core/I3TabDisclosureSoe.vue'
import F3TabDisclosureListed from '../f3-notes-payable/F3TabDisclosureListed.vue'
import F3TabDisclosureSOE from '../f3-notes-payable/F3TabDisclosureSOE.vue'
import { useG1DisclosureSoe } from '../composables/useG1DisclosureSoe'
import { useG2DisclosureListed } from '../composables/useG2DisclosureListed'
import { useG2DisclosureSoe } from '../composables/useG2DisclosureSoe'
import { D5_PLEDGED_ITEM, defaultD5PledgedRows } from '../composables/d5DisclosureSnapshot'
import { useD5CrossSheet } from '../composables/useD5CrossSheet'
import D5TabDisclosure from '../d5/D5TabDisclosure.vue'
import G3TabDisclosureListed from '../g3-dividend-receivable/G3TabDisclosureListed.vue'
import G3TabDisclosureSOE from '../g3-dividend-receivable/G3TabDisclosureSOE.vue'
import L2TabDisclosureListed from '../l2/core/L2TabDisclosureListed.vue'
import L2TabDisclosureSoe from '../l2/core/L2TabDisclosureSoe.vue'
import { noteL2DetailWritten, resetL2DetailWriteSignal } from '../composables/l2DetailEditSignal'

const J = JSON.stringify
const SYNC_URL = '/api/projects/p1/disclosure-notes/sync-from-workpaper'

const RESP: Record<'G12' | 'G13' | 'G14', Array<{ item_id: string; remark: string | null; conclusion: string | null }>> = {
  G12: [
    { item_id: 'G12-1-adjudicated-amount', conclusion: '1500', remark: null },
    { item_id: 'G12-adj-prior', remark: J({ net_hedge: { priorAudited: 800 }, item_fv: { priorAudited: 120 }, cf_reserve: { priorAudited: 30 } }), conclusion: null },
    {
      item_id: 'G12-hedge-detail-rows',
      remark: J([
        { rowKind: 'fv_allocation', instrumentFvCumulative: 100, salesPortion: 60, purchasePortion: 40 },
        { rowKind: 'amortization', hedgeAdjAmortization: 15 },
      ]),
      conclusion: null,
    },
  ],
  G13: [
    {
      item_id: 'G13-detail-rows',
      remark: J([{ belongAccount: 'G1', instrumentType: '股票', currentAudited: 300 }, { belongAccount: 'G9', instrumentType: '利率互换', currentAudited: -20 }]),
      conclusion: null,
    },
    { item_id: 'G13-adj-prior', remark: J({ trading_assets: { priorAudited: 200 } }), conclusion: null },
  ],
  G14: [
    { item_id: 'G14-detail-rows', remark: J([{ rowKey: 'ar', currentAudited: -500 }, { rowKey: 'other', currentAudited: -10 }]), conclusion: null },
    { item_id: 'G14-adj-prior', remark: J({ ar: { priorAudited: -300 } }), conclusion: null },
    { item_id: 'G14-1-adjudicated-amount', conclusion: '-510', remark: null },
  ],
}

const STUBS = {
  'el-button': { template: '<button class="el-button" @click="$emit(\'click\')"><slot /></button>', emits: ['click'] },
  'el-input': {
    props: ['modelValue', 'type'],
    emits: ['update:modelValue', 'change'],
    template: '<textarea v-if="type === \'textarea\'" class="stub-textarea" :value="modelValue" @input="$emit(\'update:modelValue\', $event.target.value)" /><span v-else />',
  },
  'el-card': { template: '<div><slot name="header" /><slot /></div>' },
  'el-alert': true, 'el-table': true, 'el-table-column': true, 'el-switch': true, 'el-tag': true,
  GtIndexChip: true, GtReviewTrigger: true, GCycleDisclosureExtras: true, GCycleGuideStrip: true,
  G12CoreWorkflowChecklist: true, WpAmountInput: true,
}

const CASES = [
  ['G12', 'listed', G12TabDisclosureListed, ['listed_standalone']],
  ['G12', 'soe', G12TabDisclosureSOE, ['soe_standalone']],
  ['G13', 'listed', G13TabDisclosureListed, ['listed_standalone']],
  ['G13', 'soe', G13TabDisclosureSOE, ['soe_standalone']],
  ['G14', 'listed', G14TabDisclosureListed, ['listed_standalone']],
  ['G14', 'soe', G14TabDisclosureSOE, ['soe_standalone']],
] as const

describe('披露页签打开不写库：G12 / G13 / G14', () => {
  beforeEach(() => {
    for (const fn of Object.values(h)) fn.mockReset()
    h.apiPost.mockResolvedValue({ rows_synced: 3 })
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  })
  afterEach(() => {
    vi.clearAllTimers()
    vi.useRealTimers()
  })

  it.each(CASES)('%s %s：打开 0 保存 0 同步；改附注说明后整块保存（含回填值）并同步一次', async (code, variant, Comp, stds) => {
    const debouncedSave = vi.fn()
    const allResponses = new Map(RESP[code].map((x) => [x.item_id, { ...x }]))
    const w = mount(Comp as any, {
      props: { wpId: `wp-${code}`, projectId: 'p1', allResponses, isReadonly: false, debouncedSave, applicableStandards: stds },
      global: { stubs: STUBS },
    })
    await flushPromises()
    vi.advanceTimersByTime(5000)
    await flushPromises()
    expect(debouncedSave, '打开即保存').not.toHaveBeenCalled()
    expect(h.apiPost, '打开即同步附注').not.toHaveBeenCalled()

    const note = w.find('textarea.stub-textarea')
    expect(note.exists(), '找不到附注说明输入框').toBe(true)
    await note.setValue('用户改的说明')
    await flushPromises()
    const rowsKey = `${code}-disclosure-${variant}`
    const rowsCall = debouncedSave.mock.calls.find(([id]) => id === rowsKey)
    expect(rowsCall, '用户编辑后未保存披露行').toBeDefined()
    // 挂载回填（内存）随这次编辑整块落库：行里带来源值而不是空模板
    const saved = JSON.parse(String(rowsCall![1]?.remark)) as Array<{ currentAmount: number; priorAmount: number }>
    expect(saved.some((r) => r.currentAmount !== 0 || r.priorAmount !== 0)).toBe(true)
    expect(debouncedSave).toHaveBeenCalledWith(`${rowsKey}-note`, expect.objectContaining({ remark: '用户改的说明' }))

    vi.advanceTimersByTime(800)
    await flushPromises()
    const syncs = h.apiPost.mock.calls.filter(([url]) => url === SYNC_URL)
    expect(syncs.length, '用户编辑后未自动同步附注').toBe(1)
    w.unmount()
  })
})

// ── K12 / K13：保存后调度型，挂载取数逐行回调 → 暂存，第一次用户保存时补存 ──────────

const K_STUBS = {
  'el-button': { template: '<button class="el-button" @click="$emit(\'click\')"><slot /></button>', emits: ['click'] },
  'el-card': { template: '<div><slot name="header" /><slot /></div>' },
  'el-input': {
    props: ['modelValue', 'type'],
    emits: ['update:modelValue', 'change'],
    template: '<textarea v-if="type === \'textarea\'" class="stub-textarea" :value="modelValue" '
      + '@input="$emit(\'update:modelValue\', $event.target.value)" @change="$emit(\'change\', $event.target.value)" /><span v-else />',
  },
  'el-table': true, 'el-table-column': true, 'el-icon': true, 'el-tooltip': true, 'el-tag': true, 'el-alert': true,
  WpAmountInput: true, GtIndexChip: true, GtReviewTrigger: true,
}

const K_CASES = [
  ['K12', 'listed', K12TabDisclosureListed, 'K12-1-rows', [{ name: '捐赠利得', audited: 800, priorAudited: 300 }], 'K12-disclosure-listed-narrative', 1],
  ['K12', 'soe', K12TabDisclosureSoe, 'K12-1-rows', [{ name: '捐赠利得', audited: 800, priorAudited: 300 }], 'K12-disclosure-soe-narrative', 1],
  ['K13', 'listed', K13TabDisclosureListed, 'K13-1-rows', [{ name: '罚款滞纳金支出', audited: 300 }, { name: '对外赔偿支出', audited: 10 }], 'K13-disclosure-listed-narrative', 2],
  ['K13', 'soe', K13TabDisclosureSoe, 'K13-1-rows', [{ name: '罚款滞纳金支出', audited: 300 }, { name: '对外赔偿支出', audited: 10 }], 'K13-disclosure-soe-narrative', 2],
] as const

describe('披露页签打开不写库：K12 / K13（暂存回填行）', () => {
  beforeEach(() => {
    for (const fn of Object.values(h)) fn.mockReset()
    h.post.mockResolvedValue({ rows_synced: 2 })
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  })
  afterEach(() => {
    vi.clearAllTimers()
    vi.useRealTimers()
  })

  it.each(K_CASES)('%s %s：打开 0 保存 0 同步；改附注说明后先补存回填行再存说明，并同步一次', async (code, variant, Comp, srcKey, srcRows, narrativeKey, staged) => {
    const allResponses = new Map([[srcKey, { item_id: srcKey, remark: J(srcRows), conclusion: null }]])
    const w = mount(Comp as any, {
      props: { wpId: `wp-${code}`, projectId: 'p1', allResponses, isReadonly: false, applicableStandards: [`${variant}_standalone`] },
      global: { stubs: K_STUBS },
    })
    await flushPromises()
    vi.advanceTimersByTime(5000)
    await flushPromises()
    expect(w.emitted('save') ?? [], '打开即保存').toEqual([])
    expect(h.post, '打开即同步附注').not.toHaveBeenCalled()

    const note = w.find('textarea.stub-textarea')
    expect(note.exists(), '找不到附注说明输入框').toBe(true)
    await note.setValue('用户改的说明')
    await flushPromises()
    const saves = (w.emitted('save') ?? []).map((args) => String(args[0]))
    expect(saves.at(-1)).toBe(narrativeKey)
    // 挂载取数命中的行（K13 含动态去向行）随这次编辑一并保存，且只存一次
    expect(saves.filter((k) => k === narrativeKey).length, saves.join(', ')).toBe(1)
    const rowSaves = saves.filter((k) => k !== narrativeKey)
    expect(rowSaves.length, `回填行未补存：${saves.join(', ')}`).toBe(staged)
    expect(new Set(rowSaves).size).toBe(rowSaves.length)

    vi.advanceTimersByTime(800)
    await flushPromises()
    expect(h.post.mock.calls.filter(([url]) => url === SYNC_URL).length).toBe(1)
    w.unmount()
  })
})

// ── I3：emit 型；挂载 applyAutoFill 只改内存并暂存，第一次用户保存时补存 ──────────

describe('披露页签打开不写库：I3（暂存回填矩阵）', () => {
  beforeEach(() => {
    for (const fn of Object.values(h)) fn.mockReset()
    h.apiPost.mockResolvedValue({ rows_synced: 2 })
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  })
  afterEach(() => {
    vi.clearAllTimers()
    vi.useRealTimers()
  })

  it.each([
    ['listed', I3TabDisclosureListed],
    ['soe', I3TabDisclosureSoe],
  ] as const)('I3 %s：打开 0 保存 0 同步；改一段说明后先补存回填矩阵再存说明，并同步一次', async (variant, Comp) => {
    const w = mount(Comp as any, {
      props: {
        wpId: 'wp-i3', projectId: 'p1', allResponses: new Map(), isReadonly: false,
        applicableStandards: [`${variant}_standalone`],
        crossSheetAutoFill: { disc_goodwill_original: 1000, disc_goodwill_impairment: 100, disc_goodwill_current_impairment: 20 },
      },
      global: { stubs: { ...K_STUBS, 'el-divider': true, 'el-collapse': false, 'el-collapse-item': false } },
    })
    await flushPromises()
    vi.advanceTimersByTime(5000)
    await flushPromises()
    expect(w.emitted('save') ?? [], '打开即保存').toEqual([])
    expect(h.apiPost, '打开即同步附注').not.toHaveBeenCalled()

    const note = w.find('textarea.stub-textarea')
    expect(note.exists(), '找不到说明输入框').toBe(true)
    await note.setValue('用户写的说明')
    await flushPromises()
    const saves = (w.emitted('save') ?? []).map((args) => String(args[0]))
    expect(saves).toContain(`I3-disc-${variant}-book-value-matrix`)
    expect(saves).toContain(`I3-disc-${variant}-impairment-matrix`)
    expect(saves.at(-1)).toMatch(new RegExp(`^I3-disc-${variant}-.+-note$`))
    expect(new Set(saves).size, saves.join(', ')).toBe(saves.length)

    vi.advanceTimersByTime(800)
    await flushPromises()
    expect(h.apiPost.mock.calls.filter(([url]) => url === SYNC_URL).length).toBe(1)
    w.unmount()
  })
})

// ── F3：保存经窗口事件交给宿主，页签收到 `f3:save-items` 才记编辑 ──────────────

describe('披露页签打开不写库：F3（保存事件记编辑）', () => {
  beforeEach(() => {
    for (const fn of Object.values(h)) fn.mockReset()
    h.apiPost.mockResolvedValue({ rows_synced: 1 })
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  })
  afterEach(() => {
    vi.clearAllTimers()
    vi.useRealTimers()
  })

  it.each([
    ['listed', F3TabDisclosureListed],
    ['soe', F3TabDisclosureSOE],
  ] as const)('F3 %s：宿主重载触发 watch 也不同步；改说明后等页内保存事件发出再同步一次', async (variant, Comp) => {
    const saved: unknown[] = []
    const onSave = (e: Event) => saved.push((e as CustomEvent).detail)
    window.addEventListener('f3:save-items', onSave)
    try {
      const key = `F3-note-${variant}-note`
      const props = {
        wpId: 'wp-f3', projectId: 'p1', isReadonly: false, applicableStandards: [`${variant}_standalone`],
        allResponses: new Map([[key, { item_id: key, conclusion: null, remark: '原说明' }]]),
      }
      const w = mount(Comp as any, { props, global: { stubs: K_STUBS } })
      await flushPromises()
      // 宿主重载：换一个内容相同的新 Map —— 深度 watch 会触发，但不得同步
      await w.setProps({ allResponses: new Map(props.allResponses) })
      await flushPromises()
      vi.advanceTimersByTime(5000)
      await flushPromises()
      expect(saved, '打开即保存').toEqual([])
      expect(h.apiPost, '打开 / 重载即同步附注').not.toHaveBeenCalled()

      const note = w.find('textarea.stub-textarea')
      expect(note.exists(), '找不到说明输入框').toBe(true)
      await note.setValue('用户改的说明')
      await flushPromises()
      vi.advanceTimersByTime(1999)
      await flushPromises()
      expect(saved.length, '页内保存尚未发出').toBe(0)
      expect(h.apiPost, '保存发出前不应同步').not.toHaveBeenCalled()
      vi.advanceTimersByTime(1)
      await flushPromises()
      expect(saved.length).toBe(1)
      vi.advanceTimersByTime(800)
      await flushPromises()
      expect(h.apiPost.mock.calls.filter(([url]) => url === SYNC_URL).length).toBe(1)
      w.unmount()
    } finally {
      window.removeEventListener('f3:save-items', onSave)
    }
  })
})

// ── G1 国企 / G2：没有已存行时挂载灌数只改内存 ──────────────────────────────

describe('披露组合式函数打开不写库：G1 国企 / G2（首次灌数不保存）', () => {
  const G2_SOURCES = [
    ['G2-1-rows', J({ 'gross-collective': { closingUnadjusted: 1500, openingUnadjusted: 800 }, 'provision-collective': { closingUnadjusted: 30, openingUnadjusted: 10 } })],
    ['G2-2-detail-rows', J([{ investType: '定期存款', closingAudited: 1000, openingAudited: 600 }])],
  ] as const

  it.each([
    ['G1 国企', useG1DisclosureSoe, [] as ReadonlyArray<readonly [string, string]>],
    ['G2 上市', useG2DisclosureListed, G2_SOURCES],
    ['G2 国企', useG2DisclosureSoe, G2_SOURCES],
  ] as const)('%s：挂载 0 保存；用户改行后整表保存一次', async (_name, useDis, sources) => {
    const save = vi.fn()
    const map = new Map(sources.map(([id, remark]) => [id, { item_id: id, remark, conclusion: null }]))
    let dis!: any
    const w = mount(defineComponent({
      setup() {
        dis = (useDis as any)({ allResponses: ref(map), debouncedSave: save, isReadonly: ref(false) })
        return () => null
      },
    }))
    await nextTick()
    expect(save, '打开即保存').not.toHaveBeenCalled()
    // 「从审定表 / 明细刷新」按钮（用户动作）照常保存
    if (typeof dis.refreshFromSources === 'function') dis.refreshFromSources()
    else dis.refreshFromAdjudication()
    expect(save).toHaveBeenCalledTimes(1)
    w.unmount()
  })
})

// ── D5 / G3：「数据变了就保存」的 watch，宿主重载重读出新已存值时不得回写 ──────────

describe('披露页签宿主重载不回写：D5 已质押/已背书表、G3 审计说明', () => {
  beforeEach(() => {
    for (const fn of Object.values(h)) fn.mockReset()
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  })
  afterEach(() => {
    vi.clearAllTimers()
    vi.useRealTimers()
  })

  it('D5：重载后已存行变化（他处改过）只重读、不保存', async () => {
    const save = vi.fn()
    const rows = defaultD5PledgedRows()
    const first = new Map([[D5_PLEDGED_ITEM, { item_id: D5_PLEDGED_ITEM, remark: J(rows), conclusion: null }]])
    const crossSheet = useD5CrossSheet({ allResponses: ref(first) as any })
    const w = mount(D5TabDisclosure as any, {
      props: { wpId: 'wp-d5', projectId: 'p1', allResponses: first, isReadonly: false, debouncedSave: save, crossSheet, applicableStandards: ['listed_standalone'] },
      global: { stubs: K_STUBS },
    })
    await flushPromises()
    const changed = rows.map((r, i) => (i === 0 ? { ...r, pledgedAmount: 123 } : r))
    await w.setProps({ allResponses: new Map([[D5_PLEDGED_ITEM, { item_id: D5_PLEDGED_ITEM, remark: J(changed), conclusion: null }]]) })
    await flushPromises()
    expect(save.mock.calls.filter(([id]) => id === D5_PLEDGED_ITEM), '重载重读后回写').toEqual([])
    w.unmount()
  })

  it.each([
    ['listed', G3TabDisclosureListed, 'G3-disclosure-listed-text'],
    ['soe', G3TabDisclosureSOE, 'G3-disclosure-soe-text'],
  ] as const)('G3 %s：重载带来新的审计说明只重读、不保存', async (variant, Comp, key) => {
    const save = vi.fn()
    const mk = (text: string) => new Map([[key, { item_id: key, remark: text, conclusion: null }]])
    const w = mount(Comp as any, {
      props: { wpId: 'wp-g3', projectId: 'p1', allResponses: mk('原说明'), isReadonly: false, debouncedSave: save, applicableStandards: [`${variant}_standalone`] },
      global: { stubs: K_STUBS },
    })
    await flushPromises()
    await w.setProps({ allResponses: mk('他处改过的说明') })
    await flushPromises()
    expect(save.mock.calls.filter(([id]) => id === key), '重载重读后回写').toEqual([])
    w.unmount()
  })
})

// ── 结构守卫 ──────────────────────────────────────────────────────────────

const WP_ROOT = resolve(__dirname, '..')

/**
 * 没有用户编辑入口的纯派生页签：只挂起、永不自动同步，须写原因。
 * L2 两版原先登记在此；现以「L2-2 明细在本窗口被用户写过」为编辑信号（l2DetailEditSignal，R4.3），已移出。
 */
const NO_EDIT_PATH: Record<string, string> = {}

function walk(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    const p = join(dir, entry)
    if (statSync(p).isDirectory()) {
      if (entry === '__tests__' || entry === 'node_modules') continue
      walk(p, out)
    } else if (entry.endsWith('.vue')) {
      out.push(p)
    }
  }
  return out
}

function callName(node: ts.CallExpression): string | null {
  if (ts.isIdentifier(node.expression)) return node.expression.text
  if (ts.isPropertyAccessExpression(node.expression)) return node.expression.name.text
  return null
}

export interface DeferFacts {
  scheduleInWatch: number
  deferOptionTrue: boolean
  editEntry: number
}

/** 按 SFC script AST：watch 回调里的 scheduleAutoSync 次数、useDisclosureAutoSync 是否带 deferUntilEdit: true、编辑入口调用数 */
export function deferFacts(file: string, source: string): DeferFacts {
  const descriptor = parseSfc(source, { filename: file }).descriptor
  const script = [descriptor.script?.content, descriptor.scriptSetup?.content].filter(Boolean).join('\n')
  const sf = ts.createSourceFile(file, script, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
  const facts: DeferFacts = { scheduleInWatch: 0, deferOptionTrue: false, editEntry: 0 }
  const visit = (node: ts.Node, inWatch: boolean): void => {
    let nextInWatch = inWatch
    if (ts.isCallExpression(node)) {
      const name = callName(node)
      if (name === 'watch' || name === 'watchEffect') nextInWatch = true
      if (name === 'scheduleAutoSync' && inWatch) facts.scheduleInWatch += 1
      if (name === 'trackEdit' || name === 'noteUserEdit') facts.editEntry += 1
      if (name === 'useDisclosureAutoSync') {
        const arg = node.arguments[0]
        if (arg && ts.isObjectLiteralExpression(arg)) {
          for (const prop of arg.properties) {
            if (ts.isPropertyAssignment(prop) && ts.isIdentifier(prop.name) && prop.name.text === 'deferUntilEdit'
              && prop.initializer.kind === ts.SyntaxKind.TrueKeyword) {
              facts.deferOptionTrue = true
            }
          }
        }
      }
    }
    ts.forEachChild(node, (child) => visit(child, nextInWatch))
  }
  visit(sf, false)
  return facts
}

const FILES = walk(WP_ROOT)
  .map((p) => ({ p, src: readFileSync(p, 'utf8') }))
  .filter(({ src }) => src.includes('scheduleAutoSync'))
  .map(({ p, src }) => ({ name: p.slice(WP_ROOT.length + 1).replace(/\\/g, '/'), facts: deferFacts(p, src) }))

describe('结构守卫：watch 驱动的自动同步必须等用户编辑', () => {
  it('扫描面非空（防守卫空转）', () => {
    expect(FILES.length).toBeGreaterThan(100)
    expect(FILES.filter((f) => f.facts.scheduleInWatch > 0).length).toBeGreaterThan(40)
  })

  it('watch 回调里调 scheduleAutoSync 的文件必须开 deferUntilEdit: true', () => {
    const offenders = FILES.filter((f) => f.facts.scheduleInWatch > 0 && !f.facts.deferOptionTrue).map((f) => f.name)
    expect(offenders, `以下文件打开 / 加载即会同步附注：${offenders.join(', ')}`).toEqual([])
  })

  it('开了 deferUntilEdit 的文件必须有用户编辑入口（trackEdit / noteUserEdit），纯派生页签登记 NO_EDIT_PATH', () => {
    const offenders = FILES.filter((f) => f.facts.deferOptionTrue && f.facts.editEntry === 0 && !(f.name in NO_EDIT_PATH))
      .map((f) => f.name)
    expect(offenders, `以下文件用户编辑后永远不会自动同步：${offenders.join(', ')}`).toEqual([])
  })

  it('NO_EDIT_PATH 每条有原因、文件存在且确实没有编辑入口', () => {
    for (const [name, reason] of Object.entries(NO_EDIT_PATH)) {
      expect(reason.trim(), name).not.toBe('')
      const f = FILES.find((x) => x.name === name)
      expect(f, `${name} 不存在`).toBeDefined()
      expect(f!.facts.editEntry, `${name} 已有编辑入口，请移出 NO_EDIT_PATH`).toBe(0)
    }
  })

  it('自检：AST 判据认得 watch 内调度、选项与编辑入口，注释骗不过', () => {
    const bad = deferFacts('bad.vue', `<script setup lang="ts">
      const autoSync = useDisclosureAutoSync({ isReadonly: () => false })
      watch(rows, () => autoSync.scheduleAutoSync(sync), { deep: true })
      // autoSync.trackEdit(save)  deferUntilEdit: true
    </script>`)
    expect(bad).toEqual({ scheduleInWatch: 1, deferOptionTrue: false, editEntry: 0 })
    const good = deferFacts('good.vue', `<script setup lang="ts">
      const autoSync = useDisclosureAutoSync({ isReadonly: () => false, deferUntilEdit: true })
      const dis = useX({ debouncedSave: autoSync.trackEdit(props.debouncedSave) })
      watch([a, b], () => { autoSync.scheduleAutoSync(sync) })
      function onSave() { autoSync.scheduleAutoSync(sync) }
    </script>`)
    expect(good).toEqual({ scheduleInWatch: 1, deferOptionTrue: true, editEntry: 1 })
  })
})

// ── L2：本页无录入控件，以「L2-2 明细在本窗口被用户写过」为编辑信号（R4.3） ──────────

const L2_RESP = [
  { item_id: 'L2-L2-2-rows', remark: J([{ source: '短期借款', audited: 1000, adjustedBegin: 400 }]), conclusion: null },
]

describe('L2 披露页签：只打开不同步，明细被用户写过后打开同步一次', () => {
  beforeEach(() => {
    for (const fn of Object.values(h)) fn.mockReset()
    resetL2DetailWriteSignal()
    h.apiGet.mockImplementation(async (url: string) => (url.includes('checklist-responses') ? L2_RESP : {}))
    h.apiPost.mockResolvedValue({ rows_synced: 2 })
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  })
  afterEach(() => {
    vi.clearAllTimers()
    vi.useRealTimers()
  })

  const syncCount = () => h.apiPost.mock.calls.filter(([url]) => url === SYNC_URL).length
  async function openAndWait(Comp: unknown): Promise<void> {
    const w = mount(Comp as any, {
      props: { wpId: 'wp-L2', projectId: 'p1', isReadonly: false },
      global: { stubs: { 'el-button': true, 'el-table': true, 'el-table-column': true, 'el-empty': true } },
    })
    await flushPromises()
    vi.advanceTimersByTime(5000)
    await flushPromises()
    w.unmount()
  }

  it.each([['listed', L2TabDisclosureListed], ['soe', L2TabDisclosureSoe]] as const)('%s', async (_variant, Comp) => {
    await openAndWait(Comp)
    expect(syncCount(), '只打开就同步附注').toBe(0)

    noteL2DetailWritten('wp-L2')
    await openAndWait(Comp)
    expect(syncCount(), '明细被用户写过后打开应同步一次').toBe(1)

    await openAndWait(Comp)
    expect(syncCount(), '没有新的明细写入，再打开不应再同步').toBe(1)
  })

  it('另一版本的页签各自消费一次；别的底稿的写入不放行', async () => {
    noteL2DetailWritten('wp-other')
    await openAndWait(L2TabDisclosureListed)
    expect(syncCount()).toBe(0)
    noteL2DetailWritten('wp-L2')
    await openAndWait(L2TabDisclosureListed)
    await openAndWait(L2TabDisclosureSoe)
    expect(syncCount()).toBe(2)
  })
})

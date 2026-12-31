/**
 * G6 附注（国企）打开时从 G6-1 / G6-2 灌进的披露行只放内存：登记「保存带入的数据」，
 * 点保存后整表存一次、提示消失；只读不登记；没有可带入的变化不登记（spec page-4xx-and-open-without-write R5）。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'

const h = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }))
vi.mock('@/utils/http', () => ({ default: { get: h.get, post: h.post, put: h.put } }))
vi.mock('@/services/apiProxy', () => ({ api: { get: h.get, post: h.post, put: h.put } }))
vi.mock('vue-router', () => ({
  useRouter: () => ({ push: vi.fn(() => Promise.resolve()) }),
  useRoute: () => ({ params: {}, query: {}, path: '/', name: 'wp' }),
}))
vi.mock('element-plus', async () => ({
  ...(await vi.importActual<Record<string, unknown>>('element-plus')),
  ElMessage: { success: vi.fn(), warning: vi.fn(), error: vi.fn(), info: vi.fn() },
  ElMessageBox: { confirm: vi.fn() },
}))

import G6TabDisclosureSOE from '../../g6-other-bond-investment-main/core/G6TabDisclosureSOE.vue'
import { _clearStagedPrefill, saveStagedPrefill, stagedPrefillLabels } from '../../sync/stagedPrefill'
import type { ChecklistResponse } from '../useF1FormData'

const G6_1_ROWS = JSON.stringify({
  'fv-item-1': { itemLabel: '国债甲', closingUnadjusted: 1200, closingAdjustment: 30, openingUnadjusted: 480, openingAdjustment: 20 },
})
const STUBS = {
  'el-button': { template: '<button class="el-button" @click="$emit(\'click\')"><slot /></button>', emits: ['click'] },
  'el-alert': true, 'el-card': true, 'el-input': true, 'el-input-number': true, 'el-option': true, 'el-select': true,
  'el-table': true, 'el-table-column': true, 'el-tag': true, 'el-tooltip': true,
  GtIndexChip: true, GtReviewTrigger: true, WpAmountInput: true,
}
const resp = (item_id: string, remark: string): ChecklistResponse => ({ item_id, conclusion: null, remark } as ChecklistResponse)

const saves: Array<{ wpId: string; items: Array<{ item_id: string; remark?: string | null }> }> = []
const onSave = (e: Event) => { saves.push((e as CustomEvent).detail) }
const wrappers: Array<{ unmount: () => void }> = []

async function open(wpId: string, responses: ChecklistResponse[], isReadonly = false) {
  const w = mount(G6TabDisclosureSOE, {
    props: {
      htmlData: { checklist_responses: {} }, wpId, projectId: 'p1', isReadonly,
      allResponses: new Map(responses.map((r) => [r.item_id, r])),
    },
    global: { stubs: STUBS, plugins: [createPinia()] },
  })
  wrappers.push(w)
  await flushPromises()
  return w
}

beforeEach(() => {
  setActivePinia(createPinia())
  for (const fn of Object.values(h)) fn.mockReset().mockResolvedValue({})
  saves.length = 0
  window.addEventListener('g6:save-items', onSave)
})
afterEach(() => {
  for (const w of wrappers.splice(0)) w.unmount()
  window.removeEventListener('g6:save-items', onSave)
  _clearStagedPrefill()
})

describe('G6 附注（国企）带入数据', () => {
  it('打开：0 次保存、登记「G6 附注（国企）」；保存带入的数据整表存一次后提示消失', async () => {
    await open('wp-g6', [resp('G6-1-rows', G6_1_ROWS)])
    expect(saves).toEqual([])
    expect(stagedPrefillLabels('wp-g6')).toEqual(['G6 附注（国企）'])
    await saveStagedPrefill('wp-g6')
    expect(saves.map((s) => s.items.map((i) => i.item_id))).toEqual([['G6-disclosure-soe-rows']])
    const saved = JSON.parse(saves[0].items[0].remark ?? '')
    expect(saved.balanceRows[0]).toMatchObject({ item: '国债甲', endingBalance: 1230, openingBalance: 500 })
    expect(stagedPrefillLabels('wp-g6')).toEqual([])
  })

  it('只读查看者：照常显示带入值，不登记', async () => {
    await open('wp-g6-ro', [resp('G6-1-rows', G6_1_ROWS)], true)
    expect(stagedPrefillLabels('wp-g6-ro')).toEqual([])
    expect(saves).toEqual([])
  })

  it.each(['GtG6OtherBondMain.vue', 'GtG6OtherBondSppi.vue', 'GtG6OtherBondInvestmentEcl.vue'])(
    '%s：g6:save-items 监听器接住保存失败（不留未处理 rejection、失败不建快照）',
    async (file) => {
      const { readFileSync } = await import('node:fs')
      const { resolve } = await import('node:path')
      const src = readFileSync(resolve(__dirname, '../..', file), 'utf-8')
      expect(src).toMatch(
        /try \{\s*await formData\.saveItemsFromEvent\(items as ChecklistResponse\[\]\)\s*\} catch \{\s*return\s*\}\s*scheduleAutoSnapshot\(\)/,
      )
    },
  )

  it('没有可带入的变化（已存行与 G6-1 一致）不登记', async () => {
    const savedRows = JSON.stringify({
      version: 2,
      balanceRows: [{ item: '国债甲', endingBalance: 1230, openingBalance: 500 }],
      importantRows: [],
      movementRows: [],
    })
    await open('wp-g6-saved', [resp('G6-disclosure-soe-rows', savedRows), resp('G6-1-rows', G6_1_ROWS)])
    expect(stagedPrefillLabels('wp-g6-saved')).toEqual([])
  })
})

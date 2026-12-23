/**
 * useD7Detail — D7-2 核对行（合计 − 试算平衡表数）的试算表数来源
 *
 * 2026-12-22 门禁巡检查出：核对行原读 `D7-2-tb-priorAudited` / `D7-2-tb-currentAudited`，这两个键
 * 全仓没有写入方、页面也没有输入框 ⇒ 试算表数恒为 0，核对差异恒等于合计；后端同款拦截勾稽
 * `d7.detail_tb_check` 照抄后，D7-2 一有明细就恒判不一致。改读 D7-1 审定表的试算表锚点
 * （公式推送写入 TB('2205','年初余额') / TB('2205','期末余额')），与后端同源。
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { defineComponent, h, ref, nextTick } from 'vue'
import { mount, flushPromises } from '@vue/test-utils'

vi.mock('element-plus', () => ({
  ElMessage: Object.assign(vi.fn(), { success: vi.fn(), info: vi.fn(), error: vi.fn(), warning: vi.fn() }),
}))

const { mockGet } = vi.hoisted(() => ({ mockGet: vi.fn() }))
vi.mock('@/services/apiProxy', () => ({ api: { get: mockGet } }))

import { useD7Detail } from '../useD7Detail'
import { D7_TB_CURRENT, D7_TB_PRIOR } from '../d7AdjudicationModel'
import { PRESET_SEGMENTS, clearAgingConfigCache } from '@/composables/useAgingConfig'
import type { ChecklistResponse } from '../useD7FormData'

/** 期初未审 100；贷方 80、借方 30 ⇒ 期末审定 150 */
const DETAIL_ROW = {
  rowId: 'r1', companyName: '甲', contractName: '合同一', natureType: '预收货款',
  priorUnadjusted: 100, priorAje: 0, priorRje: 0, creditAmount: 80, debitAmount: 30,
  entityReclass: 0, endAje: 0, endRje: 0,
  agingPrior: { within1: 100 }, agingAudited: { within1: 150 },
}

async function setup(extra: Record<string, string> = {}) {
  const map = new Map<string, ChecklistResponse>()
  for (const [k, v] of Object.entries({ 'D7-2-rows': JSON.stringify([DETAIL_ROW]), ...extra })) {
    map.set(k, { item_id: k, conclusion: null, remark: v })
  }
  let api!: ReturnType<typeof useD7Detail>
  const Comp = defineComponent({
    setup() {
      api = useD7Detail({
        allResponses: ref(map),
        saveImmediate: async () => {},
        debouncedSave: () => {},
        wpId: ref('wp-d7'),
        projectId: ref('p-d7-verification'),
      })
      return () => h('div')
    },
  })
  const wrapper = mount(Comp)
  await flushPromises()
  await nextTick()
  return { api, wrapper }
}

describe('useD7Detail verificationRow 的试算平衡表数来源', () => {
  beforeEach(() => {
    clearAgingConfigCache()
    mockGet.mockReset()
    mockGet.mockResolvedValue({
      preset: 'THREE_YEAR', effective_segments: PRESET_SEGMENTS.THREE_YEAR, subject_overrides: {},
    })
  })

  it('读 D7-1 审定表的试算表锚点：一致时核对差异为 0', async () => {
    const { api, wrapper } = await setup({ [D7_TB_PRIOR]: '100', [D7_TB_CURRENT]: '150' })
    expect(api.totalRow.value.endAudited).toBe(150)
    expect(api.totalRow.value.priorAudited).toBe(100)
    expect(api.verificationRow.value.endAudited).toBe(0)
    expect(api.verificationRow.value.priorAudited).toBe(0)
    wrapper.unmount()
  })

  it('不一致时核对差异 = 合计 − 锚点', async () => {
    const { api, wrapper } = await setup({ [D7_TB_PRIOR]: '90', [D7_TB_CURRENT]: '130' })
    expect(api.verificationRow.value.endAudited).toBe(20)
    expect(api.verificationRow.value.priorAudited).toBe(10)
    wrapper.unmount()
  })

  it('没有写入方的 D7-2-tb-* 键不再当试算平衡表数', async () => {
    const { api, wrapper } = await setup({ 'D7-2-tb-priorAudited': '100', 'D7-2-tb-currentAudited': '150' })
    expect(api.verificationRow.value.endAudited).toBe(150)
    expect(api.verificationRow.value.priorAudited).toBe(100)
    wrapper.unmount()
  })
})

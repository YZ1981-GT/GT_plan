/**
 * VoucherRowMetaCell — 截止表单据侧「填入」（spec voucher-evidence-recognition-ai R8.4）
 *
 * 跨期结论由页面按两侧日期算，AI 只给识别出的单据日期 / 号码 / 金额；人点「填入」，服务端写库成功后
 * 才改本地行并通知宿主重算。字段已有值时不给按钮。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, shallowMount } from '@vue/test-utils'
import { reactive, ref } from 'vue'

vi.mock('@/utils/http', () => ({ default: { post: vi.fn(), get: vi.fn() } }))
vi.mock('@/utils/errorHandler', () => ({ handleApiError: vi.fn() }))

import http from '@/utils/http'
import { WorkpaperRuntimeContextKey } from '../../composables/useWorkpaperScaffold'
import { metaOf } from '../../composables/shared/voucherCheckFill'
import { createChecklistCasClient } from '@/composables/workpaper/checklistCas'
import VoucherRowMetaCell from '../VoucherRowMetaCell.vue'

const stubs = {
  'el-tag': { template: '<span class="stub-tag" v-bind="$attrs"><slot /></span>' },
  'el-button': { template: '<button v-bind="$attrs"><slot /></button>' },
}
const runtime = { wpId: ref('wp-1'), projectId: ref('p1') }
const AT = '2026-01-01T00:00:00+00:00'
const fillRow = (over: Record<string, unknown> = {}) => reactive<Record<string, unknown>>({
  rowKey: 'r-1', sourceDate: '', sourceAmount: 0,
  _gt: { vk: 'vk', lfp: 'fp-1', ai: {
    sourceDate: { v: 'fill', value: '2026-01-05', why: '识别出发票日期：2026-01-05', at: AT },
  } },
  ...over,
})
const mountWith = (row: Record<string, unknown>) => shallowMount(VoucherRowMetaCell, {
  props: { row, projectId: 'p1' },
  global: { stubs, provide: { [WorkpaperRuntimeContextKey as symbol]: runtime } },
})

describe('截止表「填入」', () => {
  beforeEach(() => {
    vi.mocked(http.post).mockReset()
  })

  it('显示识别值和「填入」，写库成功后改本地行并通知宿主', async () => {
    vi.mocked(http.post).mockResolvedValue({
      data: { adopted: 1, by: '张三', at: AT, written: { sourceDate: '2026-01-05' }, skipped: [],
        versions: [{ wp_id: 'wp-1', item_id: 'K8-6-rows', previous: 'v1', version: 'v2' }] },
    } as never)
    // 页面的保存基线：服务端写了这一条目，基线要从 v1 前移到 v2，否则页面下一次保存 409
    const cas = createChecklistCasClient(vi.fn())
    cas.remember([{ item_id: 'K8-6-rows', version: 'v1' }])
    const row = fillRow()
    const w = mountWith(row)
    expect(w.text()).toContain('AI识别：2026-01-05')
    expect(w.find('[data-testid="voucher-row-ai-adopt"]').exists()).toBe(false)
    await w.get('[data-testid="voucher-row-ai-fill"]').trigger('click')
    await flushPromises()
    expect(http.post).toHaveBeenCalledWith('/api/projects/p1/sampling/ledger/adopt', {
      mode: 'one', rows: [{ wp_id: 'wp-1', line_fp: 'fp-1', row_id: 'r-1', keys: ['sourceDate'] }],
    }, expect.anything())
    expect(row.sourceDate).toBe('2026-01-05')
    expect(w.emitted('filled')).toEqual([['sourceDate', '2026-01-05']])
    expect(cas.version('K8-6-rows')).toBe('v2')
    expect(w.find('[data-testid="voucher-row-ai-adopted"]').text()).toBe('已填入')
  })

  it('字段已有值时不给「填入」', () => {
    const w = mountWith(fillRow({ sourceDate: '2026-01-02' }))
    expect(w.find('[data-testid="voucher-row-ai-fill"]').exists()).toBe(false)
  })

  it('服务端没写入时不改本地行、不通知宿主', async () => {
    vi.mocked(http.post).mockResolvedValue({
      data: { adopted: 0, written: {}, skipped: [{ reason: '该字段已有值，不覆盖' }] },
    } as never)
    const row = fillRow()
    const w = mountWith(row)
    await w.get('[data-testid="voucher-row-ai-fill"]').trigger('click')
    await flushPromises()
    expect(row.sourceDate).toBe('')
    expect(w.emitted('filled')).toBeUndefined()
  })

  it('行元数据读回时保留带值的「填入」建议，丢掉没值的', () => {
    const meta = metaOf({ _gt: { vk: 'vk', ai: {
      sourceDate: { v: 'fill', value: '2026-01-05', why: 'x', at: AT },
      sourceAmount: { v: 'fill', value: '', why: 'x', at: AT },
      'checks.0': { v: 'yes', why: 'y', at: AT },
    } } })
    expect(meta?.ai).toEqual({
      sourceDate: { v: 'fill', value: '2026-01-05', why: 'x', at: AT },
      'checks.0': { v: 'yes', why: 'y', at: AT },
    })
  })
})

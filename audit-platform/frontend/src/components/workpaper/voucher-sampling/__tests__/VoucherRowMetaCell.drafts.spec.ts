/**
 * VoucherRowMetaCell — 检查记录 AI 草稿入口（spec voucher-evidence-recognition-ai R4.1）
 *
 * 先由服务端做事实校验并写库，成功后才按返回的 changes 改本地行；失败时行不动；没有底稿上下文不发请求。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, shallowMount } from '@vue/test-utils'
import { reactive, ref } from 'vue'

vi.mock('@/utils/http', () => ({ default: { post: vi.fn(), get: vi.fn() } }))
vi.mock('@/utils/errorHandler', () => ({ handleApiError: vi.fn() }))

import http from '@/utils/http'
import { WorkpaperRuntimeContextKey } from '../../composables/useWorkpaperScaffold'
import VoucherRowMetaCell from '../VoucherRowMetaCell.vue'

const stubs = {
  'el-tag': { template: '<span class="stub-tag" v-bind="$attrs"><slot /></span>' },
  'el-button': { template: '<button v-bind="$attrs"><slot /></button>' },
}
const runtime = { wpId: ref('wp-1'), projectId: ref('p1') }
// 宿主的行来自响应式数组；这里同样用 reactive，草稿前缀出现 / 去掉后按钮才会跟着变
const draftRow = (over: Record<string, unknown> = {}) => reactive<Record<string, unknown>>({
  voucherNo: '12', voucherDate: '2025-03-01', rowId: 'r-12', abnormalDesc: '', isAbnormal: '否',
  _gt: { vk: 'vk', lfp: 'fp-12' },
  ...over,
})
const mountWith = (row: Record<string, unknown>, opts: { locked?: boolean; provide?: Record<symbol, unknown> } = {}) =>
  shallowMount(VoucherRowMetaCell, {
    props: { row, projectId: 'p1', locked: opts.locked },
    global: { stubs, provide: opts.provide ?? { [WorkpaperRuntimeContextKey as symbol]: runtime } },
  })

describe('检查记录 AI 草稿', () => {
  beforeEach(() => {
    vi.mocked(http.post).mockReset()
  })

  it('先调接口，服务端写入后才按返回的 changes 改本地行', async () => {
    const text = '【AI 草稿】凭证 12，差额 200.00 元'
    vi.mocked(http.post).mockResolvedValue({
      data: { written: true, field: 'abnormalDesc', text, disposition: { available: true },
        changes: { abnormalDesc: text } },
    } as never)
    const row = draftRow()
    const w = mountWith(row)
    expect(w.find('[data-testid="voucher-row-draft-confirm"]').exists()).toBe(false)
    await w.get('[data-testid="voucher-row-draft-note"]').trigger('click')
    await flushPromises()
    expect(http.post).toHaveBeenCalledWith('/api/projects/p1/sampling/ledger/drafts/check-note',
      { wp_id: 'wp-1', line_fp: 'fp-12', row_id: 'r-12' }, expect.anything())
    expect(row.abnormalDesc).toBe(text)
    expect(row.isAbnormal).toBe('否') // 草稿不代判异常
    // 行上有草稿前缀时出「确认草稿」
    expect(w.find('[data-testid="voucher-row-draft-confirm"]').exists()).toBe(true)
  })

  it('事实校验不过（未写入）时本地行不变', async () => {
    vi.mocked(http.post).mockResolvedValue({
      data: { written: false, reason: '草稿里的笔数或金额不在本次样本与账面中：9999.00', changes: {} },
    } as never)
    const row = draftRow()
    const w = mountWith(row)
    await w.get('[data-testid="voucher-row-draft-note"]').trigger('click')
    await flushPromises()
    expect(row.abnormalDesc).toBe('')
    expect(row.isAbnormal).toBe('否')
  })

  it('请求失败时本地行不变', async () => {
    vi.mocked(http.post).mockRejectedValue(new Error('500'))
    const row = draftRow()
    const w = mountWith(row)
    await w.get('[data-testid="voucher-row-draft-note"]').trigger('click')
    await flushPromises()
    expect(row.abnormalDesc).toBe('')
  })

  it('确认草稿：调确认接口，按返回值去掉前缀', async () => {
    vi.mocked(http.post).mockResolvedValue({
      data: { written: true, field: 'abnormalDesc', text: '凭证 12，差额 200.00 元', changes: { abnormalDesc: '凭证 12，差额 200.00 元' } },
    } as never)
    const row = draftRow({ abnormalDesc: '【AI 草稿】凭证 12，差额 200.00 元' })
    const w = mountWith(row)
    await w.get('[data-testid="voucher-row-draft-confirm"]').trigger('click')
    await flushPromises()
    expect(http.post).toHaveBeenCalledWith('/api/projects/p1/sampling/ledger/drafts/check-note/confirm',
      { wp_id: 'wp-1', line_fp: 'fp-12', row_id: 'r-12' }, expect.anything())
    expect(row.abnormalDesc).toBe('凭证 12，差额 200.00 元')
    expect(w.find('[data-testid="voucher-row-draft-confirm"]').exists()).toBe(false)
  })

  it('没有底稿上下文时不发请求、不改行', async () => {
    const row = draftRow()
    const w = mountWith(row, { provide: {} })
    await w.get('[data-testid="voucher-row-draft-note"]').trigger('click')
    await flushPromises()
    expect(http.post).not.toHaveBeenCalled()
    expect(row.abnormalDesc).toBe('')
  })

  it('锁定的预审行不出草稿按钮', () => {
    const w = mountWith(draftRow({ abnormalDesc: '【AI 草稿】x' }), { locked: true })
    expect(w.find('[data-testid="voucher-row-draft-note"]').exists()).toBe(false)
    expect(w.find('[data-testid="voucher-row-draft-confirm"]').exists()).toBe(false)
  })
})

/**
 * VoucherRowMetaCell — 凭证检查表「来源」列挂他稿结论与异常处置（spec voucher-workflow-linkage-lineage-closure R6 / R7）
 *
 * 两个组件各有行为用例（VoucherConclusionTag.spec / VoucherDispositionButton.spec）；这里钉住来源列把它们挂上、
 * 传对行与项目（处置另传锁定：年审阶段锁定的预审行不出处置）。78 个凭证检查宿主都经这一列拿到这两项。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, shallowMount } from '@vue/test-utils'
import { ref } from 'vue'

vi.mock('@/utils/http', () => ({ default: { post: vi.fn(), get: vi.fn() } }))
vi.mock('@/utils/errorHandler', () => ({ handleApiError: vi.fn() }))

import http from '@/utils/http'
import { WorkpaperRuntimeContextKey } from '../../composables/useWorkpaperScaffold'
import VoucherRowMetaCell from '../VoucherRowMetaCell.vue'

const ROW = { voucherNo: '0003', voucherDate: '2025-01-07', _gt: { vk: JSON.stringify(['2025', '001', '2025-01-07', 'FY', '0003']) } }

describe('来源列', () => {
  it('挂他稿结论：传行与项目', () => {
    const w = shallowMount(VoucherRowMetaCell, { props: { row: ROW, projectId: 'p1', locked: false, year: 2025 } })
    const tag = w.findComponent({ name: 'VoucherConclusionTag' })
    expect(tag.exists()).toBe(true)
    expect(tag.props()).toMatchObject({ row: ROW, projectId: 'p1' })
  })

  it('显示一键抽凭写的选取原因（中文），没有原因的行不显示（spec voucher-sampling-subject-rules R3.2）', () => {
    const tagStub = { 'el-tag': { template: '<span class="stub-tag" v-bind="$attrs"><slot /></span>' } }
    for (const [why, label] of [['key', '关键项目'], ['mus', 'MUS 命中'], ['cutoff', '截止窗口'], ['full', '全查']]) {
      const row = { ...ROW, _gt: { ...ROW._gt, why } }
      const w = shallowMount(VoucherRowMetaCell, { props: { row, projectId: 'p1' }, global: { stubs: tagStub } })
      expect(w.find('[data-testid="voucher-row-reason"]').text()).toBe(label)
    }
    const plain = shallowMount(VoucherRowMetaCell, { props: { row: ROW, projectId: 'p1' }, global: { stubs: tagStub } })
    expect(plain.find('[data-testid="voucher-row-reason"]').exists()).toBe(false)
  })

  it('显示 AI 核对建议和依据，没有建议不显示', () => {
    const tagStub = { 'el-tag': { template: '<span class="stub-tag" v-bind="$attrs"><slot /></span>' } }
    const row = {
      ...ROW,
      _gt: {
        ...ROW._gt,
        ai: {
          check1: { v: 'no', why: '附件里没有发票或银行回单', at: '2026-01-01T00:00:00+00:00' },
        },
      },
    }
    const w = shallowMount(VoucherRowMetaCell, { props: { row, projectId: 'p1' }, global: { stubs: tagStub } })
    const badge = w.get('[data-testid="voucher-row-ai"]')
    expect(badge.text()).toContain('AI建议：否')
    expect(badge.text()).toContain('附件里没有发票或银行回单')
    const plain = shallowMount(VoucherRowMetaCell, { props: { row: ROW, projectId: 'p1' }, global: { stubs: tagStub } })
    expect(plain.find('[data-testid="voucher-row-ai"]').exists()).toBe(false)
  })

  describe('采纳先由服务端写库（2026-12-29 浏览器实测：只改本地行不落库）', () => {
    const stubs = {
      'el-tag': { template: '<span class="stub-tag" v-bind="$attrs"><slot /></span>' },
      'el-button': { template: '<button v-bind="$attrs"><slot /></button>' },
    }
    const aiRow = () => ({
      ...ROW,
      rowId: 'r-1',
      _gt: { ...ROW._gt, lfp: 'fp-1', ai: { check1: { v: 'yes', why: '有审批', at: '2026-01-01T00:00:00+00:00' } } },
    })
    const runtime = { wpId: ref('wp-1'), projectId: ref('p1') }
    const mountWith = (row: Record<string, unknown>, provide: Record<symbol, unknown> = { [WorkpaperRuntimeContextKey as symbol]: runtime }) =>
      shallowMount(VoucherRowMetaCell, { props: { row, projectId: 'p1' }, global: { stubs, provide } })

    beforeEach(() => {
      vi.mocked(http.post).mockReset()
    })

    it('服务端返回采纳人后才改本地行，请求带底稿与分录指纹', async () => {
      vi.mocked(http.post).mockResolvedValue({
        data: { adopted: 1, by: '张三', at: '2026-02-01T00:00:00+00:00', written: { check1: '√' } },
      } as never)
      const row = aiRow()
      const w = mountWith(row)
      await w.get('[data-testid="voucher-row-ai-adopt"]').trigger('click')
      await flushPromises()
      expect(http.post).toHaveBeenCalledWith('/api/projects/p1/sampling/ledger/adopt', {
        mode: 'one', rows: [{ wp_id: 'wp-1', line_fp: 'fp-1', row_id: 'r-1', keys: ['check1'] }],
      }, expect.anything())
      // 写的是服务端给的页面选项，不是建议的英文 v
      expect((row as { check1?: string }).check1).toBe('√')
      expect((row as any)._gt.ai_adopt.check1.by).toBe('张三')
      expect(w.find('[data-testid="voucher-row-ai-adopted"]').exists()).toBe(true)
    })

    it('服务端没采纳时本地核对列不动', async () => {
      vi.mocked(http.post).mockResolvedValue({ data: { adopted: 0, skipped: [{ reason: '底稿里这一行已变化' }] } } as never)
      const row = aiRow()
      const w = mountWith(row)
      await w.get('[data-testid="voucher-row-ai-adopt"]').trigger('click')
      await flushPromises()
      expect((row as { check1?: string }).check1).toBeUndefined()
      expect((row as any)._gt.ai_adopt).toBeUndefined()
    })

    it('没有底稿上下文时不发请求、不改行', async () => {
      const row = aiRow()
      const w = mountWith(row, {})
      await w.get('[data-testid="voucher-row-ai-adopt"]').trigger('click')
      await flushPromises()
      expect(http.post).not.toHaveBeenCalled()
      expect((row as { check1?: string }).check1).toBeUndefined()
    })
  })

  it('挂异常处置：传行、项目与锁定', () => {
    const w = shallowMount(VoucherRowMetaCell, { props: { row: ROW, projectId: 'p1', locked: true, year: 2025 } })
    const btn = w.findComponent({ name: 'VoucherDispositionButton' })
    expect(btn.exists()).toBe(true)
    expect(btn.props()).toMatchObject({ row: ROW, projectId: 'p1', locked: true })
  })
})

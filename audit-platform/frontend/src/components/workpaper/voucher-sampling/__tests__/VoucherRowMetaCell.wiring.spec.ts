/**
 * VoucherRowMetaCell — 凭证检查表「来源」列挂他稿结论与异常处置（spec voucher-workflow-linkage-lineage-closure R6 / R7）
 *
 * 两个组件各有行为用例（VoucherConclusionTag.spec / VoucherDispositionButton.spec）；这里钉住来源列把它们挂上、
 * 传对行与项目（处置另传锁定：年审阶段锁定的预审行不出处置）。78 个凭证检查宿主都经这一列拿到这两项。
 */
import { describe, expect, it } from 'vitest'
import { shallowMount } from '@vue/test-utils'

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

  it('有建议时给出采纳，采纳后显示已采纳', async () => {
    const stubs = {
      'el-tag': { template: '<span class="stub-tag" v-bind="$attrs"><slot /></span>' },
      'el-button': { template: '<button v-bind="$attrs"><slot /></button>' },
    }
    const row = {
      ...ROW,
      _gt: {
        ...ROW._gt,
        ai: { check1: { v: 'yes', why: '有审批', at: '2026-01-01T00:00:00+00:00' } },
      },
    }
    sessionStorage.setItem('user', JSON.stringify({ full_name: '张三', username: 'zhang' }))
    const w = shallowMount(VoucherRowMetaCell, { props: { row, projectId: 'p1' }, global: { stubs } })
    await w.get('[data-testid="voucher-row-ai-adopt"]').trigger('click')
    expect((row as { approvalOk?: string }).approvalOk).toBeUndefined()
    expect((row as { check1?: string }).check1).toBe('yes')
    expect(w.find('[data-testid="voucher-row-ai-adopted"]').exists()).toBe(true)
    sessionStorage.removeItem('user')
  })

  it('挂异常处置：传行、项目与锁定', () => {
    const w = shallowMount(VoucherRowMetaCell, { props: { row: ROW, projectId: 'p1', locked: true, year: 2025 } })
    const btn = w.findComponent({ name: 'VoucherDispositionButton' })
    expect(btn.exists()).toBe(true)
    expect(btn.props()).toMatchObject({ row: ROW, projectId: 'p1', locked: true })
  })
})

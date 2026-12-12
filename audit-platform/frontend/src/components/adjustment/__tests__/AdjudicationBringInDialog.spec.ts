/**
 * 审定表「带入调整」弹窗（spec formula-hub-data-chain-closure §8.11）：
 * 明细客户行（noFallbackGuess）只按名称猜目标，猜不到留空；合计只算选了目标的分录，没选的点名「本次不带入」；
 * 带入只回传选了目标的分录组。
 */
import { afterEach, describe, expect, it } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import ElementPlus from 'element-plus'

import AdjudicationBringInDialog from '../AdjudicationBringInDialog.vue'

const MATCHES = [
  { entry_group_id: 'g1', adjustment_no: 'AJE-01', description: '补记收入', adjustment_type: 'aje' as const, net: 100,
    accountNames: ['应收账款-阜阳市人民医院'] },
  { entry_group_id: 'g2', adjustment_no: 'RJE-02', description: '重分类预收', adjustment_type: 'rje' as const, net: 50,
    accountNames: ['应收账款'] },
]
const ROWS = [{ rowKey: 'r1', name: '人民医院' }, { rowKey: 'r2', name: '阜阳市人民医院' }, { rowKey: 'r3', name: '其他客户' }]
const mounted: VueWrapper[] = []

function mountDialog(props: Record<string, unknown> = {}) {
  const w = mount(AdjudicationBringInDialog, {
    props: { modelValue: true, matches: MATCHES, rowOptions: ROWS, ...props },
    global: { plugins: [ElementPlus] },
    attachTo: document.body,
  })
  mounted.push(w)
  return w
}
const summary = () => document.querySelector('.gt-abi-summary')?.textContent || ''
const button = (text: string) =>
  [...document.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === text)!

afterEach(() => {
  while (mounted.length) mounted.pop()!.unmount()
  document.body.innerHTML = ''
})

describe('AdjudicationBringInDialog', () => {
  it('明细客户行：最长名命中，猜不到留空；合计不含没选目标的，并点名不带入', async () => {
    const w = mountDialog({ noFallbackGuess: true })
    await flushPromises()
    expect(summary()).toContain('AJE 合计 100.00')
    expect(summary()).toContain('RJE 合计 0.00')
    expect(document.querySelector('[data-testid="abi-unassigned"]')?.textContent).toContain('1 笔还没选目标行')
    button('带入').click()
    await flushPromises()
    const payload = w.emitted('apply')![0][0] as { allocations: unknown[]; groupIds: string[] }
    expect(payload.groupIds).toEqual(['g1'])
    expect(payload.allocations).toEqual([{ rowKey: 'r2', aje: 100, rje: 0 }])
  })

  it('分类行（默认兜底）：猜不到落到「其他」行，全部带入、不出不带入提示', async () => {
    const w = mountDialog()
    await flushPromises()
    expect(summary()).toContain('RJE 合计 50.00')
    expect(document.querySelector('[data-testid="abi-unassigned"]')).toBeNull()
    button('带入').click()
    await flushPromises()
    const payload = w.emitted('apply')![0][0] as { groupIds: string[] }
    expect(payload.groupIds).toEqual(['g1', 'g2'])
  })

  // spec adjustment-detail-dimensions：分录行带明细维度时按维度精确定目标，显示「按明细维度」
  it('带明细维度：按往来单位精确定目标（不被摘要里更长的名字带偏），显示维度与定位方式', async () => {
    const w = mountDialog({
      noFallbackGuess: true,
      matches: [{ entry_group_id: 'g1', adjustment_no: 'AJE-01', description: '阜阳市人民医院对账差异', adjustment_type: 'aje',
        net: 80, accountNames: ['应收账款'], dims: { counterparty: '人民医院', aging: '1年以内' } }],
    })
    await flushPromises()
    expect(document.querySelector('[data-testid="abi-dims"]')?.textContent).toBe('人民医院 · 1年以内')
    expect(document.querySelector('[data-testid="abi-by-dims"]')?.textContent).toBe('按明细维度')
    button('带入').click()
    await flushPromises()
    const payload = w.emitted('apply')![0][0] as { allocations: unknown[]; groupIds: string[] }
    expect(payload.allocations).toEqual([{ rowKey: 'r1', aje: 80, rje: 0 }])
    expect(payload.groupIds).toEqual(['g1'])
  })

  it('一个分录组按维度拆成两项：只定了一项的目标 ⇒ 整组不带入（只带一半借贷不平）', async () => {
    const w = mountDialog({
      noFallbackGuess: true,
      matches: [
        { entry_group_id: 'g1', key: 'g1#1', adjustment_no: 'AJE-01', description: '', adjustment_type: 'aje', net: 30,
          accountNames: [], dims: { counterparty: '人民医院' } },
        { entry_group_id: 'g1', key: 'g1#2', adjustment_no: 'AJE-01', description: '', adjustment_type: 'aje', net: 20,
          accountNames: [], dims: { counterparty: '不存在的客户' } },
        { entry_group_id: 'g2', adjustment_no: 'AJE-02', description: '', adjustment_type: 'aje', net: 5,
          accountNames: [], dims: { counterparty: '阜阳市人民医院' } },
      ],
    })
    await flushPromises()
    // g1 两项各自一格：第一项按维度定到 r1，第二项定不到留空
    expect(document.querySelectorAll('[data-testid="abi-by-dims"]').length).toBe(2)
    expect(summary()).toContain('AJE 合计 5.00')
    expect(document.querySelector('[data-testid="abi-unassigned"]')?.textContent).toContain('2 笔还没选目标行')
    button('带入').click()
    await flushPromises()
    const payload = w.emitted('apply')![0][0] as { allocations: unknown[]; groupIds: string[] }
    expect(payload.groupIds).toEqual(['g2'])
    expect(payload.allocations).toEqual([{ rowKey: 'r2', aje: 5, rje: 0 }])
  })

  it('没带维度按摘要猜中时显示「按摘要猜」，兜底到其他行显示「默认行」', async () => {
    mountDialog()
    await flushPromises()
    expect(document.querySelector('[data-testid="abi-by-name"]')).not.toBeNull()
    expect(document.querySelector('[data-testid="abi-by-fallback"]')).not.toBeNull()
  })
})

/**
 * FormulaHubPanel「本底稿值来源」按键前缀筛选（spec d1-formula-center-value-and-binding-closure 任务 9.3，R4.6）。
 *
 * 公式中心点击「N 行」计算值时传入 sourcePrefixes：列表只显示 key 以任一前缀开头的条目，
 * 并提示「已按所选公式的值来源筛选」；点「显示全部」恢复全部；前缀变化后重新筛选；不传时显示全部。
 * mock 方式同 FormulaHubPanel.spec.ts。
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))
vi.mock('@/services/apiProxy', () => ({ api: { get: (...a: any[]) => get(...a), post: (...a: any[]) => post(...a) } }))
vi.mock('vue-router', () => ({ useRouter: () => ({ push: vi.fn() }) }))

import ElementPlus from 'element-plus'
import FormulaHubPanel from '../panels/FormulaHubPanel.vue'

const WP = 'wp-1'
const ITEMS = [
  { domain: 'wp', key: `wp:${WP}:D1-bd-ind-rows:r1:end`, label: 'D1-4 单项 · 甲公司', value: 100, group: '底稿表间关联' },
  { domain: 'wp', key: `wp:${WP}:D1-bd-ind-rows:r2:end`, label: 'D1-4 单项 · 乙公司', value: 200, group: '底稿表间关联' },
  { domain: 'wp', key: `wp:${WP}:D1-bd-pf-rows:p1:end`, label: 'D1-4 组合 · 银行承兑汇票', value: 300, group: '底稿表间关联' },
  { domain: 'wp', key: `wp:${WP}:D1-adj-rows:gross-bank:current-aud`, label: 'D1-1 审定表 · 原值 · 银行承兑汇票', value: 150,
    group: '底稿表间关联' },
  { domain: 'push', key: 'note://八、4/应收票据分类/银行承兑汇票.end', label: '附注 八、4 · 银行承兑汇票（期末）', value: 150,
    group: '推送到附注' },
]

function route(url: string) {
  if (url.endsWith('/chain-status')) return { stages: [] }
  if (url.endsWith('/refresh/steps')) return { steps: [] }
  if (url.endsWith('/refresh/active')) return { job: null }
  if (url.includes('/refresh-scopes')) return { items: [] }
  if (url.endsWith('/formula-hub/sources')) return { wp_id: WP, wp_code: 'D1', items: ITEMS }
  throw new Error(`未预期请求 ${url}`)
}

beforeEach(() => {
  get.mockReset().mockImplementation(async (url: string) => route(url))
  post.mockReset()
})

function mountPanel(props: Record<string, unknown> = {}) {
  return mount(FormulaHubPanel, {
    props: { projectId: 'p1', year: 2025, canEdit: true, wpId: WP, wpCode: 'D1', ...props },
    global: { plugins: [ElementPlus] },
  })
}

function rowTexts(w: ReturnType<typeof mountPanel>): string[] {
  return w.find('[data-testid="hub-wp-sources"]').findAll('.el-table__row').map(r => r.text())
}

describe('FormulaHubPanel：本底稿值来源按键前缀筛选', () => {
  it('不传 sourcePrefixes：显示全部，无筛选提示', async () => {
    const w = mountPanel()
    await flushPromises()
    const call = get.mock.calls.find(([u]) => String(u).endsWith('/formula-hub/sources'))!
    expect(call[1].params).toEqual({ wp_id: WP, year: 2025 })
    expect(rowTexts(w)).toHaveLength(ITEMS.length)
    expect(w.find('[data-testid="hub-wp-sources-prefix-filter"]').exists()).toBe(false)
    w.unmount()
  })

  it('传 sourcePrefixes：只显示 key 以任一前缀开头的条目；「显示全部」恢复全部；前缀变化后重新筛选', async () => {
    const w = mountPanel({ sourcePrefixes: [`wp:${WP}:D1-bd-ind-rows:`, `wp:${WP}:D1-bd-pf-rows:`] })
    await flushPromises()
    const rows = rowTexts(w)
    expect(rows).toHaveLength(3)
    expect(rows.join('|')).toContain('甲公司')
    expect(rows.join('|')).toContain('乙公司')
    expect(rows.join('|')).toContain('D1-4 组合 · 银行承兑汇票')
    expect(rows.join('|')).not.toContain('D1-1 审定表')
    expect(rows.join('|')).not.toContain('附注 八、4')
    const hint = w.find('[data-testid="hub-wp-sources-prefix-filter"]')
    expect(hint.text()).toContain('已按所选公式的值来源筛选')
    expect(w.find('[data-testid="hub-wp-sources"]').text()).toContain('共 3 项')

    const showAll = hint.findAll('button').find(b => b.text() === '显示全部')!
    await showAll.trigger('click')
    await flushPromises()
    expect(rowTexts(w)).toHaveLength(ITEMS.length)
    expect(w.find('[data-testid="hub-wp-sources-prefix-filter"]').exists()).toBe(false)

    await w.setProps({ sourcePrefixes: [`wp:${WP}:D1-bd-pf-rows:`] })
    await flushPromises()
    expect(rowTexts(w)).toHaveLength(1)
    expect(rowTexts(w)[0]).toContain('D1-4 组合 · 银行承兑汇票')
    expect(w.find('[data-testid="hub-wp-sources-prefix-filter"]').exists()).toBe(true)
    w.unmount()
  })

  it('sourcePrefixes 为空数组：按不筛处理', async () => {
    const w = mountPanel({ sourcePrefixes: [] })
    await flushPromises()
    expect(rowTexts(w)).toHaveLength(ITEMS.length)
    expect(w.find('[data-testid="hub-wp-sources-prefix-filter"]').exists()).toBe(false)
    w.unmount()
  })
})

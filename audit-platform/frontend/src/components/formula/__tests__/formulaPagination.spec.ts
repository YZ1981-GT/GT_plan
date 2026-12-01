/**
 * 发布记录与公式历史的「加载更多」（spec formula-explainability-and-operability-closure R7）
 *
 * 行为级判据（真挂载 + 真点击 + 断言请求参数），不是源码文本匹配 —— 文本匹配抓不到
 * 「@click 绑函数名把事件对象当成了 append 实参」这类真实缺陷。
 *
 * 改造前两处都只能看最近一页（发布记录 100 条、公式历史 200 条），没有任何「还有更早的」
 * 提示：更早的记录在界面上完全不存在，而用户看到的是一张「完整」的表。
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import ElementPlus from 'element-plus'

const { settingsApi, proxy } = vi.hoisted(() => ({
  settingsApi: { publishes: vi.fn(), candidatePreview: vi.fn() },
  proxy: { get: vi.fn(), post: vi.fn() },
}))
vi.mock('@/services/formulaSettingsApi', () => ({ formulaSettingsApi: settingsApi }))
vi.mock('@/services/apiProxy', () => ({ api: proxy, apiProxy: proxy }))

import FormulaPublishRecords from '../settings/FormulaPublishRecords.vue'
import FormulaHistoryTab from '../FormulaHistoryTab.vue'

function publishRow(id: string, at = '2026-12-01T08:00:00+00:00') {
  return {
    id, domain: 'report', scope: 'soe_standalone', target: 'global', source: 'global_edit',
    status: 'published', template_id: null, source_project_id: null, change_set: [], summary: {},
    note: null, published_by: null, published_at: at, reviewed_by: null, reviewed_at: null,
  }
}

function historyRow(i: number) {
  return {
    id: `h${i}`, module: 'report', row_code: `BS-${i}`, action: 'update',
    old_formula: '', new_formula: `TB('100${i}')`, result_value: null, trace: null,
    created_at: '2026-12-01T08:00:00', rollbackable: false, current_version: null,
  }
}

beforeEach(() => {
  setActivePinia(createPinia())
  settingsApi.publishes.mockReset()
  proxy.get.mockReset()
  proxy.post.mockReset()
})

describe('发布记录分页（R7.1 游标）', () => {
  function mountIt() {
    return mount(FormulaPublishRecords, {
      props: { domains: [{ key: 'report', label: '报表' } as any], isAdmin: false },
      global: { plugins: [ElementPlus] },
    })
  }

  it('首页拿到 next_cursor：显示「加载更早的记录」，点击后带游标续取并追加', async () => {
    settingsApi.publishes
      .mockResolvedValueOnce({ items: [publishRow('a')], next_cursor: 'cur-1' })
      .mockResolvedValueOnce({ items: [publishRow('b')], next_cursor: null })
    const w = mountIt()
    await flushPromises()
    const more = w.find('[data-testid="fpr-load-more"]')
    expect(more.exists()).toBe(true)
    expect(w.find('[data-testid="fpr-count"]').text()).toContain('还有更早的')

    await more.trigger('click')
    await flushPromises()
    expect(settingsApi.publishes.mock.calls[1][0]).toMatchObject({ cursor: 'cur-1' })
    expect(w.findAll('.el-table__row').length).toBe(2)
    // 到底了：按钮消失、提示去掉
    expect(w.find('[data-testid="fpr-load-more"]').exists()).toBe(false)
    expect(w.find('[data-testid="fpr-count"]').text()).not.toContain('还有更早的')
  })

  it('next_cursor 为空：不给「加载更多」按钮（不给点了没反应的入口）', async () => {
    settingsApi.publishes.mockResolvedValue({ items: [publishRow('a')], next_cursor: null })
    const w = mountIt()
    await flushPromises()
    expect(w.find('[data-testid="fpr-load-more"]').exists()).toBe(false)
  })

  it('首次加载不带 cursor', async () => {
    settingsApi.publishes.mockResolvedValue({ items: [], next_cursor: null })
    mountIt()
    await flushPromises()
    expect(settingsApi.publishes.mock.calls[0][0].cursor).toBeUndefined()
  })

  it('换筛选条件时重新从第一页取：不带游标、不追加', async () => {
    settingsApi.publishes
      .mockResolvedValueOnce({ items: [publishRow('a')], next_cursor: 'cur-1' })
      .mockResolvedValueOnce({ items: [publishRow('b')], next_cursor: 'cur-2' })
    const w = mountIt()
    await flushPromises()
    // 🔴 el-select 的 change 会把新值当第一个实参传进去；模板必须写 load() 而不是 load。
    //    绑成 load 时这里 append 收到 'pending'（真值）⇒ 变成「追加 + 用旧游标」。
    const select = w.findAllComponents({ name: 'ElSelect' })[0]
    select.vm.$emit('change', 'pending')
    await flushPromises()
    expect(settingsApi.publishes.mock.calls[1][0].cursor).toBeUndefined()
    expect(w.findAll('.el-table__row').length).toBe(1)
  })

  it('点「刷新」同样是重取第一页，不追加', async () => {
    settingsApi.publishes
      .mockResolvedValueOnce({ items: [publishRow('a')], next_cursor: 'cur-1' })
      .mockResolvedValueOnce({ items: [publishRow('b')], next_cursor: 'cur-2' })
    const w = mountIt()
    await flushPromises()
    const refresh = w.findAll('button').find((b) => b.text().includes('刷新'))!
    await refresh.trigger('click')
    await flushPromises()
    expect(settingsApi.publishes.mock.calls[1][0].cursor).toBeUndefined()
    expect(w.findAll('.el-table__row').length).toBe(1)
  })
})

describe('公式历史分页（R7.2 offset）', () => {
  const PAGE = 200

  function mountIt() {
    return mount(FormulaHistoryTab, {
      props: { projectId: 'p1', year: 2025, readOnly: true },
      global: { plugins: [ElementPlus] },
    })
  }

  it('拿满一页：显示「加载更早的变更」，点击后带 offset 续取并追加', async () => {
    proxy.get
      .mockResolvedValueOnce(Array.from({ length: PAGE }, (_, i) => historyRow(i)))
      .mockResolvedValueOnce([historyRow(999)])
    const w = mountIt()
    await flushPromises()
    const more = w.find('[data-testid="fh-load-more"]')
    expect(more.exists()).toBe(true)
    expect(w.find('.gt-fh-count').text()).toContain('还有更早的未加载')

    await more.trigger('click')
    await flushPromises()
    expect(proxy.get.mock.calls[1][1].params).toEqual({ limit: PAGE, offset: PAGE })
    expect(w.find('.gt-fh-count').text()).toContain(`共 ${PAGE + 1} 条记录`)
    expect(w.find('[data-testid="fh-load-more"]').exists()).toBe(false)
  })

  it('不足一页：没有「加载更多」入口', async () => {
    proxy.get.mockResolvedValue([historyRow(0)])
    const w = mountIt()
    await flushPromises()
    expect(w.find('[data-testid="fh-load-more"]').exists()).toBe(false)
    expect(proxy.get.mock.calls[0][1].params).toEqual({ limit: PAGE, offset: 0 })
  })

  it('点「刷新」是重取第一页：offset 归零且不追加', async () => {
    proxy.get.mockResolvedValue(Array.from({ length: PAGE }, (_, i) => historyRow(i)))
    const w = mountIt()
    await flushPromises()
    const refresh = w.findAll('button').find((b) => b.text().includes('刷新'))!
    await refresh.trigger('click')
    await flushPromises()
    // 🔴 @click 会传 PointerEvent；模板绑成 `loadHistory` 时 append 为真值 ⇒ offset=200 且列表翻倍
    expect(proxy.get.mock.calls[1][1].params).toEqual({ limit: PAGE, offset: 0 })
    expect(w.find('.gt-fh-count').text()).toContain(`共 ${PAGE} 条记录`)
  })

  it('续取失败：保留已加载的记录，只显示错误', async () => {
    proxy.get
      .mockResolvedValueOnce(Array.from({ length: PAGE }, (_, i) => historyRow(i)))
      .mockRejectedValueOnce({ response: { status: 500, data: { detail: '库挂了' } } })
    const w = mountIt()
    await flushPromises()
    await w.find('[data-testid="fh-load-more"]').trigger('click')
    await flushPromises()
    expect(w.find('.gt-fh-load-error').text()).toContain('库挂了')
    expect(w.find('.gt-fh-count').text()).toContain(`共 ${PAGE} 条记录`)
  })
})

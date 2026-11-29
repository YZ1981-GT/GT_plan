/**
 * GtVirtualTable 接入 C1 交互契约的集成用例（挂真组件）。
 *
 * 判据：不传 rowKey 时行为不变；传 rowKey 后选区按稳定 key 记账、
 * 数据重排后选区跟行走、读屏文案取自契约、键盘走契约键位表。
 */
import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import ElementPlus from 'element-plus'
import GtVirtualTable from '../GtVirtualTable.vue'

interface Row { id: string; name: string; amount: number }

function rows(n: number): Row[] {
  return Array.from({ length: n }, (_, i) => ({ id: `r${i}`, name: `项目${i}`, amount: i * 10 }))
}

const columns = [
  { key: 'name', prop: 'name', label: '名称', width: 200 },
  { key: 'amount', prop: 'amount', label: '金额', width: 120, align: 'right' as const },
]

function mountTable(data: Row[], withKey: boolean) {
  return mount(GtVirtualTable, {
    props: { data, columns, height: 400, width: 600, ...(withKey ? { rowKey: (r: Row) => r.id } : {}) },
    global: { plugins: [ElementPlus] },
    attachTo: document.body,
  })
}

describe('GtVirtualTable 接入交互契约', () => {
  it('不传 rowKey：不启用契约（无 grid 角色、无 adapter）', () => {
    const w = mountTable(rows(600), false)
    expect(w.attributes('role')).toBeUndefined()
    expect((w.vm as any).getAdapter()).toBeNull()
    w.unmount()
  })

  it('传 rowKey：启用 grid 角色与 aria 行列数', () => {
    const w = mountTable(rows(600), true)
    expect(w.attributes('role')).toBe('grid')
    expect(w.attributes('aria-rowcount')).toBe('600')
    expect(w.attributes('aria-colcount')).toBe('2')
    w.unmount()
  })

  it('点击渲染窗口内的格：选区落在稳定 key 上并发出 cell-selection-change', async () => {
    const w = mountTable(rows(600), true)
    await nextTick()
    const cell = w.find('[data-row-key="r2"][data-col-key="amount"]')
    expect(cell.exists()).toBe(true)
    await cell.trigger('click')
    const adapter = (w.vm as any).getAdapter()
    expect(adapter.selection.selection.active).toEqual({ rowKey: 'r2', colKey: 'amount' })
    const emitted = w.emitted('cell-selection-change')!
    expect(emitted[emitted.length - 1][0]).toEqual([{ rowKey: 'r2', colKey: 'amount' }])
    w.unmount()
  })

  it('数据重排后选区跟着行 key 走，而不是停在原下标', async () => {
    const data = rows(600)
    const w = mountTable(data, true)
    await nextTick()
    await w.find('[data-row-key="r1"][data-col-key="name"]').trigger('click')
    await w.setProps({ data: [...data].reverse() })
    const adapter = (w.vm as any).getAdapter()
    expect(adapter.selection.selection.active.rowKey).toBe('r1')
    expect(adapter.selection.rowIndex('r1')).toBe(598)
    w.unmount()
  })

  it('键盘：方向键走契约 moveBy，Escape 清选区，Ctrl+A 全选', async () => {
    const w = mountTable(rows(600), true)
    await nextTick()
    await w.find('[data-row-key="r0"][data-col-key="name"]').trigger('click')
    await w.trigger('keydown', { key: 'ArrowDown' })
    await w.trigger('keydown', { key: 'ArrowRight' })
    const adapter = (w.vm as any).getAdapter()
    expect(adapter.selection.selection.active).toEqual({ rowKey: 'r1', colKey: 'amount' })
    await w.trigger('keydown', { key: 'a', ctrlKey: true })
    expect(adapter.selection.selection.rect).toEqual({ r1: 0, c1: 0, r2: 599, c2: 1 })
    await w.trigger('keydown', { key: 'Escape' })
    expect(adapter.selection.selection).toBeNull()
    w.unmount()
  })

  it('读屏文案取自契约：列标题 + 行号 + 显示值', async () => {
    const w = mountTable(rows(600), true)
    await nextTick()
    await w.find('[data-row-key="r2"][data-col-key="amount"]').trigger('click')
    await nextTick()
    expect(w.find('[aria-live="polite"]').text()).toBe('金额，第 3 行：20')
    w.unmount()
  })
})

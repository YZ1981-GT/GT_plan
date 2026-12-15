/**
 * D1-1「本期确认无业务（金额为 0）」勾选（spec consol-note-d1-refresh-integrity D-2）。
 * 写入走宿主写入口（键 D1-1-zero-confirmed、remark JSON 带确认人与时间）；勾了却有金额 ⇒ 矛盾提示，不自动清除。
 */
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { describe, expect, it, vi } from 'vitest'

import D1ZeroConfirmBar from '../D1ZeroConfirmBar.vue'
import {
  D1_ZERO_CONFIRMED_KEY,
  buildD1ZeroConfirmationItem,
  readD1ZeroConfirmation,
} from '../../composables/d1ZeroConfirmation'
import { D1_PERSISTENCE_KEY } from '../../composables/useD1FormData'

vi.mock('@/stores/auth', () => ({
  useAuthStore: () => ({ user: { full_name: '张三', username: 'zhangsan' }, username: 'zhangsan' }),
}))

type Resp = { item_id: string; conclusion: string | null; remark: string | null }

function responses(opts: { confirmed?: boolean; amount?: number } = {}): Map<string, Resp> {
  const map = new Map<string, Resp>()
  if (opts.amount) {
    map.set('D1-adj-rows', {
      item_id: 'D1-adj-rows', conclusion: null,
      remark: JSON.stringify([{ rowId: 'gross-bank', label: '银行承兑汇票', source: 'manual', 'current-unadj': opts.amount }]),
    })
  }
  if (opts.confirmed !== undefined) {
    map.set(D1_ZERO_CONFIRMED_KEY, buildD1ZeroConfirmationItem(opts.confirmed, '李四', '2026-12-15T02:00:00Z'))
  }
  return map
}

function mountBar(map: Map<string, Resp>, readonly = false) {
  const save = vi.fn(async () => true)
  const wrapper = mount(D1ZeroConfirmBar, {
    props: { allResponses: map, isReadonly: readonly },
    global: { plugins: [ElementPlus], provide: { [D1_PERSISTENCE_KEY as symbol]: { save, saveDebounced: vi.fn() } } },
  })
  return { wrapper, save }
}

describe('readD1ZeroConfirmation', () => {
  it('没有条目 / 解析不了 / confirmed 非 true ⇒ 未确认', () => {
    expect(readD1ZeroConfirmation(new Map()).confirmed).toBe(false)
    const bad = new Map([[D1_ZERO_CONFIRMED_KEY, { remark: '{broken' }]])
    expect(readD1ZeroConfirmation(bad).confirmed).toBe(false)
    const str = new Map([[D1_ZERO_CONFIRMED_KEY, { remark: JSON.stringify({ confirmed: 'true' }) }]])
    expect(readD1ZeroConfirmation(str).confirmed).toBe(false)
    expect(readD1ZeroConfirmation(responses({ confirmed: true }))).toEqual({
      confirmed: true, confirmedBy: '李四', confirmedAt: '2026-12-15T02:00:00Z',
    })
  })
})

describe('D1ZeroConfirmBar', () => {
  it('勾选 ⇒ 经宿主写入口写一条，带确认人与时间', async () => {
    const { wrapper, save } = mountBar(responses())
    expect(wrapper.text()).toContain('本期确认无业务（金额为 0）')
    await wrapper.find('[data-testid="d1-zero-confirm-checkbox"] input').setValue(true)
    expect(save).toHaveBeenCalledTimes(1)
    const [[items]] = save.mock.calls as unknown as [[Resp[]]]
    expect(items).toHaveLength(1)
    expect(items[0].item_id).toBe('D1-1-zero-confirmed')
    expect(items[0].conclusion).toBeNull()
    const remark = JSON.parse(items[0].remark!)
    expect(remark.confirmed).toBe(true)
    expect(remark.confirmedBy).toBe('张三')
    expect(Number.isNaN(Date.parse(remark.confirmedAt))).toBe(false)
  })

  it('取消勾选也写一条 confirmed=false', async () => {
    const { wrapper, save } = mountBar(responses({ confirmed: true }))
    expect(wrapper.text()).toContain('李四')
    await wrapper.find('[data-testid="d1-zero-confirm-checkbox"] input').setValue(false)
    expect(JSON.parse((save.mock.calls[0] as unknown as [Resp[]])[0][0].remark!).confirmed).toBe(false)
  })

  it('只读 ⇒ 不可勾选、不写', async () => {
    const { wrapper, save } = mountBar(responses(), true)
    expect(wrapper.find('[data-testid="d1-zero-confirm-checkbox"] input').attributes('disabled')).toBeDefined()
    expect(save).not.toHaveBeenCalled()
  })

  it('勾了无业务但审定表有金额 ⇒ 矛盾提示，标记不被清除', () => {
    const { wrapper, save } = mountBar(responses({ confirmed: true, amount: 1000 }))
    const alert = wrapper.find('[data-testid="d1-zero-confirm-conflict"]')
    expect(alert.exists()).toBe(true)
    expect(alert.text()).toContain('审定表有金额')
    expect(save).not.toHaveBeenCalled()
  })

  it('未勾选有金额、已勾选全零 ⇒ 都不提示矛盾', () => {
    expect(mountBar(responses({ amount: 1000 })).wrapper.find('[data-testid="d1-zero-confirm-conflict"]').exists())
      .toBe(false)
    expect(mountBar(responses({ confirmed: true })).wrapper.find('[data-testid="d1-zero-confirm-conflict"]').exists())
      .toBe(false)
  })
})

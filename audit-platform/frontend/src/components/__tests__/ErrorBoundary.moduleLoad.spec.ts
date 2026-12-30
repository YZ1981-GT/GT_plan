/**
 * 错误边界遇到「页面文件没下载成功」（Failed to fetch dynamically imported module）时必须整页重载。
 *
 * 实测（2026-12-30 和平物流 E1）：开发服务器热更新期间宿主模块拉取失败，浏览器记住了失败的模块地址，
 * 之后点任何页签都用同一地址重试 ⇒ 一直「页面渲染出错」；原地「重试」同样失败。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'

const rec = vi.hoisted(() => ({
  recover: vi.fn(() => ({ reloading: true, message: '页面文件已更新，正在重新加载…' })),
  reload: vi.fn(),
}))
vi.mock('@/utils/routeLoadRecovery', async () => ({
  ...(await vi.importActual<Record<string, unknown>>('@/utils/routeLoadRecovery')),
  recoverComponentLoadError: rec.recover,
  reloadPage: rec.reload,
}))
vi.mock('vue-router', () => ({ useRouter: () => ({ push: vi.fn() }) }))

import ErrorBoundary from '../ErrorBoundary.vue'

const MODULE_ERR = 'Failed to fetch dynamically imported module: http://localhost:3030/src/components/workpaper/GtE1MonetaryFund.vue?t=1798622752513'

let throwOnRender = true
const Child = (msg: string) => defineComponent({
  setup() {
    return () => {
      if (throwOnRender) throw new TypeError(msg)
      return h('div', { class: 'child-ok' }, 'ok')
    }
  },
})

function mountWith(msg: string) {
  return mount(ErrorBoundary, {
    slots: { default: () => h(Child(msg)) },
    global: { stubs: { 'el-button': { template: '<button class="eb-btn" @click="$emit(\'click\')"><slot /></button>', emits: ['click'] } } },
  })
}

describe('ErrorBoundary：页面文件加载失败', () => {
  beforeEach(() => {
    throwOnRender = true
    rec.recover.mockClear()
    rec.reload.mockClear()
    vi.spyOn(console, 'error').mockImplementation(() => {})
    vi.spyOn(console, 'warn').mockImplementation(() => {})
  })

  it('捕获后走整页重载恢复，并显示恢复提示而不是原始报错', async () => {
    const w = mountWith(MODULE_ERR)
    await flushPromises()
    expect(rec.recover).toHaveBeenCalledTimes(1)
    expect(String((rec.recover.mock.calls[0] as unknown[])[0])).toContain('GtE1MonetaryFund.vue')
    expect(w.text()).toContain('页面文件已更新，正在重新加载')
  })

  it('「重试」整页重载（原地重渲染会用同一失败地址再失败）', async () => {
    const w = mountWith(MODULE_ERR)
    await flushPromises()
    throwOnRender = false
    await w.findAll('button.eb-btn').find((b) => b.text() === '重试')!.trigger('click')
    expect(rec.reload).toHaveBeenCalledTimes(1)
    expect(w.find('.child-ok').exists()).toBe(false)
  })

  it('其他渲染错误：不重载，「重试」原地重渲染', async () => {
    const w = mountWith('Cannot read properties of undefined')
    await flushPromises()
    expect(rec.recover).not.toHaveBeenCalled()
    expect(w.text()).toContain('Cannot read properties of undefined')
    throwOnRender = false
    await w.findAll('button.eb-btn').find((b) => b.text() === '重试')!.trigger('click')
    await flushPromises()
    expect(rec.reload).not.toHaveBeenCalled()
    expect(w.find('.child-ok').exists()).toBe(true)
  })
})

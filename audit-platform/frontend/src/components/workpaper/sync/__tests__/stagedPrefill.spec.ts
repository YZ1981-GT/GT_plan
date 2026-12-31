/**
 * 未保存的带入数据登记表与标题栏提示（spec page-4xx-and-open-without-write R4.4）。
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { effectScope } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'

const msg = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))
vi.mock('element-plus', async () => ({
  ...(await vi.importActual<Record<string, unknown>>('element-plus')),
  ElMessage: msg,
}))

import {
  StagedPrefillSaveError,
  _clearStagedPrefill,
  saveStagedPrefill,
  stagedPrefillLabels,
  useStagedPrefill,
} from '../stagedPrefill'
import { flushPendingWrites, registerPendingFlusher } from '../pendingWrites'
import StagedPrefillBanner from '@/views/workpaper-editor/StagedPrefillBanner.vue'

const scopes: Array<ReturnType<typeof effectScope>> = []

function host(wpId: string, label: string, flush = vi.fn()) {
  const scope = effectScope()
  scopes.push(scope)
  const handle = scope.run(() => useStagedPrefill({ wpId: () => wpId, label, flush }))!
  return { handle, flush, stop: () => scope.stop() }
}

afterEach(() => {
  // 用例中途失败时 scope 不会停 ⇒ 屏障里残留 flusher 会污染后续用例
  for (const s of scopes.splice(0)) s.stop()
  _clearStagedPrefill()
  msg.success.mockReset()
  msg.error.mockReset()
})

describe('stagedPrefill 登记表', () => {
  it('mark / clear 驱动标签；按底稿过滤、同名去重；scope 结束即注销', () => {
    const a = host('wp1', 'K1 审定表')
    const b = host('wp1', 'K1 审定表')
    const c = host('wp2', 'D4 审定表')
    expect(stagedPrefillLabels('wp1')).toEqual([])
    a.handle.mark(); b.handle.mark(); c.handle.mark()
    expect(stagedPrefillLabels('wp1')).toEqual(['K1 审定表'])
    expect(stagedPrefillLabels('wp2')).toEqual(['D4 审定表'])
    a.handle.clear()
    expect(stagedPrefillLabels('wp1')).toEqual(['K1 审定表'])
    b.stop()
    expect(stagedPrefillLabels('wp1')).toEqual([])
    a.stop(); c.stop()
  })

  it('保存只调本底稿有暂存的补存函数，成功后清掉，并等防抖写入', async () => {
    const a = host('wp1', 'K1 审定表')
    const idle = host('wp1', 'K2 审定表')
    const other = host('wp2', 'D4 审定表')
    a.handle.mark(); other.handle.mark()
    const scope = effectScope()
    scopes.push(scope)
    const debounced = vi.fn()
    scope.run(() => registerPendingFlusher(debounced))
    await saveStagedPrefill('wp1')
    expect(a.flush).toHaveBeenCalledTimes(1)
    expect(idle.flush).not.toHaveBeenCalled()
    expect(other.flush).not.toHaveBeenCalled()
    expect(debounced).toHaveBeenCalled()
    expect(stagedPrefillLabels('wp1')).toEqual([])
    expect(stagedPrefillLabels('wp2')).toEqual(['D4 审定表'])
    scope.stop(); a.stop(); idle.stop(); other.stop()
  })

  it('某处补存失败：其余照常保存，末尾汇总带标签的原因；失败的仍留在提示里', async () => {
    const bad = host('wp1', 'K3 审定表', vi.fn(() => { throw new Error('网络错误') }))
    const good = host('wp1', 'K1 审定表')
    bad.handle.mark(); good.handle.mark()
    const err = await saveStagedPrefill('wp1').catch((e) => e)
    expect(err).toBeInstanceOf(StagedPrefillSaveError)
    expect((err as StagedPrefillSaveError).reasons).toEqual(['K3 审定表：网络错误'])
    expect(good.flush).toHaveBeenCalledTimes(1)
    expect(stagedPrefillLabels('wp1')).toEqual(['K3 审定表'])
    bad.stop(); good.stop()
  })

  it('补存只排了防抖、随后的写入失败：提示保留，原因带出（R5）', async () => {
    const a = host('wp1', 'K1 审定表')
    a.handle.mark()
    const scope = effectScope()
    scopes.push(scope)
    scope.run(() => registerPendingFlusher(() => { throw new Error('后端 422') }))
    const err = await saveStagedPrefill('wp1').catch((e) => e)
    expect(err).toBeInstanceOf(StagedPrefillSaveError)
    expect((err as StagedPrefillSaveError).reasons).toEqual(['后端 422'])
    expect(a.flush).toHaveBeenCalledTimes(1)
    expect(stagedPrefillLabels('wp1')).toEqual(['K1 审定表'])
    scope.stop(); a.stop()
  })

  it('切在线编辑的写入屏障：有暂存才补存，没有不调', async () => {
    const a = host('wp1', 'K1 审定表')
    await flushPendingWrites()
    expect(a.flush).not.toHaveBeenCalled()
    a.handle.mark()
    await flushPendingWrites()
    expect(a.flush).toHaveBeenCalledTimes(1)
    expect(a.handle.active.value).toBe(false)
    a.stop()
  })
})

describe('StagedPrefillBanner', () => {
  const stubs = {
    'el-alert': { template: '<div class="alert"><slot name="title" /><slot /></div>' },
    'el-button': { template: '<button @click="$emit(\'click\')"><slot /></button>', emits: ['click'] },
  }

  it('没有暂存不显示；有暂存显示标签；只读不显示；点保存调补存并提示', async () => {
    const a = host('wp1', 'K1 审定表')
    const w = mount(StagedPrefillBanner, { props: { wpId: 'wp1', readonly: false }, global: { stubs } })
    expect(w.find('[data-testid="staged-prefill-banner"]').exists()).toBe(false)
    a.handle.mark()
    await flushPromises()
    expect(w.text()).toContain('K1 审定表')
    await w.setProps({ readonly: true })
    expect(w.find('[data-testid="staged-prefill-banner"]').exists()).toBe(false)
    await w.setProps({ readonly: false })
    await w.find('[data-testid="staged-prefill-save"]').trigger('click')
    await flushPromises()
    expect(a.flush).toHaveBeenCalledTimes(1)
    expect(msg.success).toHaveBeenCalled()
    expect(w.find('[data-testid="staged-prefill-banner"]').exists()).toBe(false)
    w.unmount(); a.stop()
  })

  it('保存失败显示汇总原因', async () => {
    const a = host('wp1', 'K3 审定表', vi.fn(() => { throw new Error('网络错误') }))
    a.handle.mark()
    const w = mount(StagedPrefillBanner, { props: { wpId: 'wp1', readonly: false }, global: { stubs } })
    await flushPromises()
    await w.find('[data-testid="staged-prefill-save"]').trigger('click')
    await flushPromises()
    expect(msg.error).toHaveBeenCalledWith(expect.stringContaining('K3 审定表：网络错误'))
    w.unmount(); a.stop()
  })
})

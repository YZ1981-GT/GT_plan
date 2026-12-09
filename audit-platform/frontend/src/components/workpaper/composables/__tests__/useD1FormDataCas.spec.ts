/**
 * useD1FormData 写入层行为（spec d1-formula-management-and-save-integrity-closure R3）
 *
 * 钉住：严格版本校验载荷、推送独占键不回写、确定性拒绝冻结队列 + 横幅、
 * 「载入最新数据」放弃本地并重挂、切表只在版本变了且无待存时才重载。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, nextTick, ref } from 'vue'
import { mount } from '@vue/test-utils'

const apiMock = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }))
vi.mock('@/services/apiProxy', () => ({ api: apiMock, default: apiMock }))
vi.mock('@/services/workpaperApi', () => ({ getWpIndex: vi.fn().mockResolvedValue([]) }))
const msg = vi.hoisted(() => ({ error: vi.fn(), warning: vi.fn(), success: vi.fn(), info: vi.fn() }))
vi.mock('element-plus', () => ({ ElMessage: msg }))

import { useD1FormData } from '../useD1FormData'
import { useD1EclCalc } from '../useD1EclCalc'
import { flushPendingWrites } from '../../sync/pendingWrites'

type FormData = ReturnType<typeof useD1FormData>

const mounted: Array<() => void> = []

function setup(): { fd: FormData } {
  let fd!: FormData
  const wrapper = mount(defineComponent({
    setup() {
      fd = useD1FormData(ref('wp-1'), ref('p-1'))
      return () => h('div')
    },
  }))
  mounted.push(() => wrapper.unmount())
  return { fd }
}

// 屏障的登记表是全局的：每例卸载，免得上一例冻结的队列让下一例的屏障报错
afterEach(() => {
  while (mounted.length) mounted.pop()!()
})

function conflict(status = 409) {
  return Object.assign(new Error('版本冲突'), { response: { status, data: { detail: '版本冲突' } } })
}

beforeEach(() => {
  apiMock.get.mockReset()
  apiMock.put.mockReset()
  for (const fn of Object.values(msg)) fn.mockReset()
})

describe('useD1FormData 严格版本保存', () => {
  it('render 快照带的版本随保存发出（require_if_match + if_match）', async () => {
    apiMock.put.mockResolvedValue({ data: [{ item_id: 'D1-adj-rows', version: 'v2' }] })
    const { fd } = setup()
    fd.hydrate({ 'D1-adj-rows': { remark: '[]', conclusion: null, version: 'v1' } })

    const ok = await fd.saveImmediate([{ item_id: 'D1-adj-rows', remark: '[1]', conclusion: null }])

    expect(ok).toBe(true)
    expect(apiMock.put).toHaveBeenCalledTimes(1)
    const [url, body, config] = apiMock.put.mock.calls[0]
    expect(url).toBe('/api/workpapers/wp-1/checklist-responses')
    // 提示由写入层统一给，全局拦截器不再重复弹
    expect(config._silent).toBe(true)
    expect(body.require_if_match).toBe(true)
    expect(body.project_id).toBe('p-1')
    expect(body.items).toEqual([{ item_id: 'D1-adj-rows', conclusion: null, remark: '[1]', if_match: 'v1' }])
  })

  it('推送独占键（试算平衡表数）不随页面保存回写', async () => {
    apiMock.put.mockResolvedValue({ data: [] })
    const { fd } = setup()

    await fd.saveImmediate([
      { item_id: 'D1-adj-tb-amount', remark: '123', conclusion: null },
      { item_id: 'D1-1-note', remark: '说明', conclusion: null },
    ])
    expect(apiMock.put).toHaveBeenCalledTimes(1)
    expect(apiMock.put.mock.calls[0][1].items.map((i: any) => i.item_id)).toEqual(['D1-1-note'])

    apiMock.put.mockClear()
    await fd.saveImmediate([{ item_id: 'D1-adj-tb-amount-prior', remark: '1', conclusion: null }])
    expect(apiMock.put).not.toHaveBeenCalled()
  })

  it('409 ⇒ 横幅 + 队列冻结：之后的保存不再发请求，返回 false', async () => {
    apiMock.put.mockRejectedValueOnce(conflict(409))
    const { fd } = setup()
    fd.hydrate({ 'D1-adj-rows': { remark: '[]', version: 'v1' } })

    const ok = await fd.saveImmediate([{ item_id: 'D1-adj-rows', remark: '[1]', conclusion: null }])
    expect(ok).toBe(false)
    expect(fd.blocked.value?.message).toContain('载入最新数据')
    expect(msg.error).not.toHaveBeenCalled()

    apiMock.put.mockClear()
    const again = await fd.saveImmediate([{ item_id: 'D1-1-note', remark: 'x', conclusion: null }])
    expect(again).toBe(false)
    expect(apiMock.put).not.toHaveBeenCalled()
    // 屏障（切在线编辑前）也要知道写入失败
    await expect(fd.flushPendingSave()).rejects.toBeTruthy()
  })

  it('网络错误不冻结：提示后可再次保存', async () => {
    apiMock.put.mockRejectedValue(new Error('Network Error'))
    const { fd } = setup()
    vi.useFakeTimers()
    try {
      const p = fd.saveImmediate([{ item_id: 'D1-1-note', remark: 'x', conclusion: null }])
      await vi.runAllTimersAsync()
      expect(await p).toBe(false)
    } finally {
      vi.useRealTimers()
    }
    expect(fd.blocked.value).toBeNull()
    expect(msg.error).toHaveBeenCalled()
    apiMock.put.mockReset()
    apiMock.put.mockResolvedValue({ data: [] })
    expect(await fd.saveImmediate([{ item_id: 'D1-1-note', remark: 'y', conclusion: null }])).toBe(true)
  })

  it('载入最新数据：放弃本地、换成服务端数据、页面代际 +1、记住新版本、解除冻结', async () => {
    apiMock.put.mockRejectedValueOnce(conflict(409))
    const { fd } = setup()
    fd.hydrate({ 'D1-adj-rows': { remark: '[]', version: 'v1' } })
    await fd.saveImmediate([{ item_id: 'D1-adj-rows', remark: '[1]', conclusion: null }])
    expect(fd.blocked.value).not.toBeNull()

    apiMock.get.mockResolvedValue([{ item_id: 'D1-adj-rows', remark: '[50000]', conclusion: null, version: 'v9' }])
    const epoch = fd.dataEpoch.value
    expect(await fd.reload()).toBe(true)
    expect(fd.blocked.value).toBeNull()
    expect(fd.dataEpoch.value).toBe(epoch + 1)
    expect(fd.allResponses.value.get('D1-adj-rows')?.remark).toBe('[50000]')

    apiMock.put.mockReset()
    apiMock.put.mockResolvedValue({ data: [] })
    await fd.saveImmediate([{ item_id: 'D1-adj-rows', remark: '[50000,1]', conclusion: null }])
    expect(apiMock.put.mock.calls[0][1].items[0].if_match).toBe('v9')
  })

  it('重载期间（旧页面卸载时 flush 旧数据）的保存被丢弃，不发请求', async () => {
    const { fd } = setup()
    let release!: (v: unknown) => void
    apiMock.get.mockReturnValue(new Promise((r) => { release = r }))
    const reloading = fd.reload()
    release([{ item_id: 'D1-1-note', remark: 'server', version: 'v2' }])
    await Promise.resolve()
    await Promise.resolve()
    // reload 在两次 nextTick 期间保持 reloading：此时的保存是旧页面的旧数据
    const dropped = await fd.saveImmediate([{ item_id: 'D1-1-note', remark: 'old', conclusion: null }])
    await reloading
    expect(dropped).toBe(false)
    expect(apiMock.put).not.toHaveBeenCalled()
    expect(fd.allResponses.value.get('D1-1-note')?.remark).toBe('server')
  })

  it('切表重载（onlyIfChanged）：版本没变 / 有待存 ⇒ 不重载；版本变了 ⇒ 重载', async () => {
    const { fd } = setup()
    fd.hydrate({ 'D1-adj-rows': { remark: '[]', version: 'v1' } })

    apiMock.get.mockResolvedValue([{ item_id: 'D1-adj-rows', remark: '[]', version: 'v1' }])
    expect(await fd.reload({ onlyIfChanged: true })).toBe(false)

    vi.useFakeTimers()
    try {
      fd.saveDebouncedText({ item_id: 'D1-1-note', remark: '编辑中', conclusion: null })
      apiMock.get.mockResolvedValue([{ item_id: 'D1-adj-rows', remark: '[1]', version: 'v2' }])
      expect(await fd.reload({ onlyIfChanged: true })).toBe(false)
      expect(fd.allResponses.value.get('D1-1-note')?.remark).toBe('编辑中')
      apiMock.put.mockResolvedValue({ data: [] })
      await vi.runAllTimersAsync()
    } finally {
      vi.useRealTimers()
    }
    await nextTick()

    const epoch = fd.dataEpoch.value
    expect(await fd.reload({ onlyIfChanged: true })).toBe(true)
    expect(fd.dataEpoch.value).toBe(epoch + 1)
    expect(fd.allResponses.value.get('D1-adj-rows')?.remark).toBe('[1]')
  })

  it('D1-15 测算表：同一防抖窗口内改组合与单项，两段都存；屏障与卸载都会立即落库', async () => {
    const saved: string[][] = []
    const saveImmediate = vi.fn(async (items: any[]) => { saved.push(items.map((i) => i.item_id)) })
    let ecl!: ReturnType<typeof useD1EclCalc>
    const wrapper = mount(defineComponent({
      setup() {
        ecl = useD1EclCalc({
          allResponses: ref(new Map()), wpId: ref('wp-1'), projectId: ref('p-1'),
          saveImmediate, debouncedSave: vi.fn(), isReadonly: ref(false),
        })
        return () => h('div')
      },
    }))
    mounted.push(() => wrapper.unmount())
    await nextTick()
    await flushPendingWrites() // 清掉挂载时合计变化排的那一次
    saved.length = 0

    ecl.addPortfolioRow()
    ecl.addIndividualRow()
    await flushPendingWrites()
    const rows = saved.flat()
    expect(rows).toContain('D1-ecl-portfolio-rows')
    expect(rows).toContain('D1-ecl-individual-rows')

    saved.length = 0
    ecl.addIndividualRow()
    wrapper.unmount()
    mounted.pop()
    expect(saved.flat()).toContain('D1-ecl-individual-rows')
  })

  it('D1-15 测算表：打开页面合计没变就不回写（原先每次打开都写三条同值记录）', async () => {
    const saveImmediate = vi.fn(async () => undefined)
    const stored = new Map<string, any>([
      ['D1-ecl-total-should-provision', { item_id: 'D1-ecl-total-should-provision', remark: '0', conclusion: null }],
      ['D1-ecl-total-actual-provision', { item_id: 'D1-ecl-total-actual-provision', remark: '0', conclusion: null }],
      ['D1-ecl-total-difference', { item_id: 'D1-ecl-total-difference', remark: '0', conclusion: null }],
    ])
    let ecl!: ReturnType<typeof useD1EclCalc>
    const wrapper = mount(defineComponent({
      setup() {
        ecl = useD1EclCalc({
          allResponses: ref(stored), wpId: ref('wp-1'), projectId: ref('p-1'),
          saveImmediate, debouncedSave: vi.fn(), isReadonly: ref(false),
        })
        return () => h('div')
      },
    }))
    mounted.push(() => wrapper.unmount())
    ecl.hydrate()
    await nextTick()
    await flushPendingWrites()
    expect(saveImmediate).not.toHaveBeenCalled()
  })

  it('文本防抖登记进屏障：2 秒内切在线编辑也会先落库', async () => {
    apiMock.put.mockResolvedValue({ data: [] })
    const { fd } = setup()
    fd.saveDebouncedText({ item_id: 'D1-1-note', remark: '刚输入', conclusion: null })
    expect(apiMock.put).not.toHaveBeenCalled()
    await flushPendingWrites()
    expect(apiMock.put).toHaveBeenCalledTimes(1)
    expect(apiMock.put.mock.calls[0][1].items[0].remark).toBe('刚输入')
  })
})

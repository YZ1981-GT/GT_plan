/**
 * M5-4 计提检查：打开时恢复已存值不写库；不再调不存在的 m6-net-profit 接口
 * （spec page-4xx-and-open-without-write）。
 */
import { describe, expect, it, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

vi.mock('@/services/apiProxy', () => ({ api: { get: vi.fn(), put: vi.fn(), post: vi.fn() } }))

import { useM5AccrualTest } from '../useM5AccrualTest'

function setup() {
  const debouncedSave = vi.fn()
  const saveField = vi.fn(async () => {})
  const api = useM5AccrualTest({ debouncedSave, saveField } as any)
  return { api, debouncedSave }
}

describe('M5-4 打开时恢复已存值', () => {
  it('restoreStored 只赋值、不保存', () => {
    const { api, debouncedSave } = setup()
    api.restoreStored({
      netProfit: 1000,
      priorLossOffset: 50,
      statutoryBooked: 95,
      discretionaryBooked: 1,
      accumulatedStatutory: 200,
      registeredCapital: 9000,
      discretionaryRate: 0.05,
    })
    expect(api.netProfit.value).toBe(1000)
    expect(api.m6DataReady.value).toBe(true)
    expect(api.accrualBase.value).toBe(950)
    expect(api.discretionaryRate.value).toBe(0.05)
    expect(debouncedSave).not.toHaveBeenCalled()
  })

  it('零值不置「M6 已就绪」', () => {
    const { api } = setup()
    api.restoreStored({ netProfit: 0 })
    expect(api.m6DataReady.value).toBe(false)
  })

  it('用户改值照常保存', () => {
    const { api, debouncedSave } = setup()
    api.setNetProfit(1)
    expect(debouncedSave).toHaveBeenCalledWith('M5-4-net-profit', { remark: '1' })
  })

  it('M5TabAccrualTest 挂载只调 restoreStored，不调 setXxx、不再拉 m6-net-profit', () => {
    const src = readFileSync(resolve(__dirname, '../../m5/calc/M5TabAccrualTest.vue'), 'utf-8')
    const mounted = src.slice(src.indexOf('onMounted(async () => {'))
    const body = mounted.slice(0, mounted.indexOf('\n})'))
    expect(body).toContain('accrualTest.restoreStored(')
    expect(body).not.toMatch(/accrualTest\.set\w+\(/)
    expect(src).not.toContain('fetchM6NetProfit')
  })
})

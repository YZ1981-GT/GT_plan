/**
 * 读执行重要性必须带审计年度（spec page-4xx-and-open-without-write R1.3）。
 *
 * 端点 `GET /api/projects/{项目}/materiality` 的 `year` 必填；G6/G8/G9/G10 共用的取数函数和截止测试的
 * 重要性提示原先不带 ⇒ 恒 422 ⇒ 执行重要性恒取 0、超重要性预警与门槛建议全部失效（真实项目巡检 G9-4 实测）。
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { effectScope, ref } from 'vue'

const h = vi.hoisted(() => ({ httpGet: vi.fn(), apiGet: vi.fn() }))
vi.mock('@/utils/http', () => ({ default: { get: h.httpGet } }))
vi.mock('@/services/apiProxy', () => ({ api: { get: h.apiGet } }))
vi.mock('element-plus', () => ({ ElMessage: { warning: vi.fn() } }))

import { fetchPerformanceMateriality } from '../g6CrossHelpers'
import { useCutoffMaterialityHint } from '../useCutoffMaterialityHint'

const URL = '/api/projects/p1/materiality'

afterEach(() => { vi.clearAllMocks() })

describe('fetchPerformanceMateriality', () => {
  it('给了年度就按年度请求', async () => {
    h.httpGet.mockResolvedValue({ data: { performance_materiality: '12345.678' } })
    expect(await fetchPerformanceMateriality('p1', 2025)).toBe(12345.68)
    expect(h.httpGet).toHaveBeenCalledWith(URL, expect.objectContaining({ params: { year: 2025 } }))
    expect(h.apiGet).not.toHaveBeenCalled()
  })

  it('没给年度取项目审计年度', async () => {
    h.apiGet.mockResolvedValue({ audit_year: 2024 })
    h.httpGet.mockResolvedValue({ data: { performance_materiality: 100 } })
    expect(await fetchPerformanceMateriality('p1')).toBe(100)
    expect(h.httpGet).toHaveBeenCalledWith(URL, expect.objectContaining({ params: { year: 2024 } }))
  })

  it('项目没有审计年度 ⇒ 不发请求、返回 null', async () => {
    h.apiGet.mockResolvedValue({ audit_year: null, audit_period_end: null })
    expect(await fetchPerformanceMateriality('p1')).toBeNull()
    expect(h.httpGet).not.toHaveBeenCalled()
  })
})

describe('useCutoffMaterialityHint', () => {
  function hint(year?: number | null) {
    const scope = effectScope()
    const api = scope.run(() => useCutoffMaterialityHint(ref('p1'), year === undefined ? undefined : ref(year)))!
    return { api, stop: () => scope.stop() }
  }

  it('按页签年度请求，门槛 = 执行重要性 × 5%', async () => {
    h.httpGet.mockResolvedValue({ data: { performance_materiality: 2000 } })
    const { api, stop } = hint(2025)
    expect(await api.fetchHint()).toBe(100)
    expect(h.httpGet).toHaveBeenCalledWith(URL, expect.objectContaining({ params: { year: 2025 } }))
    stop()
  })

  it('页签没有年度、项目也没有 ⇒ 不发请求', async () => {
    h.apiGet.mockResolvedValue({})
    const { api, stop } = hint(null)
    expect(await api.fetchHint()).toBeNull()
    expect(h.httpGet).not.toHaveBeenCalled()
    stop()
  })
})

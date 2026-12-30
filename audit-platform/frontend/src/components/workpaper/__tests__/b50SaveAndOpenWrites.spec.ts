/**
 * B50 保存与打开写入（spec page-4xx-and-open-without-write R1.1 / R1.2 / R2.2）。
 *
 * 缺陷：①保存请求体把底稿 id 当项目 id ⇒ 门禁判跨项目，所有保存 404 ②打开就按现铸的行身份保存
 * 预置科目默认循环、科目清单却不存 ⇒ 每开一次多两条对不上的循环 ③矩阵在 setup 时用空数据建好预置行，
 * 载入后 `accounts` 非空不再重建 ⇒ 已存风险显示不出来 ④重要性调不存在的 `/api/materiality`。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { effectScope, nextTick, ref } from 'vue'

const mockGet = vi.fn()
const mockPut = vi.fn()
vi.mock('@/services/apiProxy', () => ({
  api: {
    get: (...args: any[]) => mockGet(...args),
    put: (...args: any[]) => mockPut(...args),
  },
}))
vi.mock('element-plus', () => ({ ElMessage: { error: vi.fn(), warning: vi.fn() } }))

import { useB50FormData } from '../composables/useB50FormData'
import { useB50RiskMatrix } from '../composables/useB50RiskMatrix'
import { B50_ACCOUNTS_ITEM_ID, b50CellItemId, b50RowItemId } from '../composables/b50RowIdentity'

const item = (item_id: string, conclusion: string | null = null, remark: string | null = null) =>
  ({ item_id, conclusion, remark, wp_ref: null })

function run<T>(fn: () => T): { value: T; stop: () => void } {
  const scope = effectScope()
  const value = scope.run(fn) as T
  return { value, stop: () => scope.stop() }
}

describe('B50 保存请求体', () => {
  beforeEach(() => { mockPut.mockResolvedValue([]) })
  afterEach(() => { vi.clearAllMocks() })

  it('带真实项目 id，不再带底稿 id', async () => {
    const { value: form, stop } = run(() => useB50FormData(ref('wp-1'), ref('proj-1')))
    await form.saveImmediate([item('B50-T2-fs-1-level', 'H')])
    const [url, body] = mockPut.mock.calls[0]
    expect(url).toBe('/api/workpapers/wp-1/checklist-responses')
    expect(body.project_id).toBe('proj-1')
    stop()
  })

  it('没有项目 id 时不传（由后端按底稿反查），绝不回退成底稿 id', async () => {
    const { value: form, stop } = run(() => useB50FormData(ref('wp-1')))
    await form.saveImmediate([item('B50-T2-fs-1-level', 'H')])
    expect(mockPut.mock.calls[0][1].project_id).toBeUndefined()
    stop()
  })
})

describe('B50 打开时只暂存、第一次用户写一起保存', () => {
  beforeEach(() => { mockPut.mockResolvedValue([]) })
  afterEach(() => { vi.clearAllMocks() })

  it('ensurePresetCycleDefaults 暂存默认循环与现铸身份的科目清单，不发请求', () => {
    const tab3Data = ref({ items: new Map() })
    const saveFn = vi.fn().mockResolvedValue(undefined)
    const stage = vi.fn()
    const { value: matrix, stop } = run(() => useB50RiskMatrix(tab3Data as any, saveFn, stage))
    matrix.ensurePresetCycleDefaults()
    expect(saveFn).not.toHaveBeenCalled()
    const staged = stage.mock.calls[0][0] as Array<{ item_id: string; conclusion: string | null; remark: string | null }>
    const byId = new Map(staged.map((s) => [s.item_id, s]))
    const revenue = matrix.accounts.value.find((a) => a.name === '收入确认')!
    expect(byId.get(b50RowItemId('cycle', revenue.rowKey))?.conclusion).toBe('D')
    // 科目清单随同暂存 ⇒ 下次打开按同一身份读回默认循环
    const list = JSON.parse(byId.get(B50_ACCOUNTS_ITEM_ID)!.remark!) as Array<{ rowKey: string; name: string }>
    expect(list.find((r) => r.name === '收入确认')?.rowKey).toBe(revenue.rowKey)
    stop()
  })

  it('暂存值并进第一次用户写的同一批；保存成功后不再重复带', async () => {
    const { value: form, stop } = run(() => useB50FormData(ref('wp-1'), ref('proj-1')))
    form.stage([item('B50-T3-cycle-acct-1', 'D'), item(B50_ACCOUNTS_ITEM_ID, null, '[]')])
    await nextTick()
    expect(mockPut).not.toHaveBeenCalled()
    expect(form.allResponses.value.get('B50-T3-cycle-acct-1')?.conclusion).toBe('D')

    await form.saveImmediate([item('B50-T2-fs-1-level', 'H')])
    const ids = (mockPut.mock.calls[0][1].items as Array<{ item_id: string }>).map((i) => i.item_id).sort()
    expect(ids).toEqual(['B50-T2-fs-1-level', 'B50-T3-cycle-acct-1', B50_ACCOUNTS_ITEM_ID].sort())

    await form.saveImmediate([item('B50-T2-fs-1-level', 'M')])
    expect((mockPut.mock.calls[1][1].items as unknown[]).length).toBe(1)
    stop()
  })

  it('保存失败时暂存值保留，下次用户写再带上', async () => {
    const { value: form, stop } = run(() => useB50FormData(ref('wp-1'), ref('proj-1')))
    form.stage([item('B50-T3-cycle-acct-1', 'D')])
    mockPut.mockRejectedValueOnce(new Error('网络'))
    await form.saveImmediate([item('B50-T2-fs-1-level', 'H')])
    await form.saveImmediate([item('B50-T2-fs-1-level', 'M')])
    const ids = (mockPut.mock.calls[1][1].items as Array<{ item_id: string }>).map((i) => i.item_id)
    expect(ids).toContain('B50-T3-cycle-acct-1')
    stop()
  })
})

describe('B50 矩阵按载入数据重建', () => {
  it('setup 时数据为空、载入后调 reloadFromData ⇒ 显示已存身份与风险', () => {
    const tab3Data = ref<{ items: Map<string, any> }>({ items: new Map() })
    const { value: matrix, stop } = run(() => useB50RiskMatrix(tab3Data as any, vi.fn()))
    const stored = new Map<string, any>()
    stored.set(B50_ACCOUNTS_ITEM_ID, item(B50_ACCOUNTS_ITEM_ID, null, JSON.stringify([
      { rowKey: 'acct-rev', name: '收入确认' }, { rowKey: 'acct-mgmt', name: '管理层凌驾控制' },
    ])))
    stored.set(b50CellItemId('acct-rev', 'existence', 'IR'), item(b50CellItemId('acct-rev', 'existence', 'IR'), 'H'))
    tab3Data.value = { items: stored }
    matrix.reloadFromData()
    const revenue = matrix.accounts.value.find((a) => a.name === '收入确认')!
    expect(revenue.rowKey).toBe('acct-rev')
    expect(revenue.cells.existence.inherentRisk).toBe('H')
    stop()
  })
})

describe('GtB50RiskAssessment 接线', () => {
  const src = readFileSync(resolve(__dirname, '../GtB50RiskAssessment.vue'), 'utf-8')

  it('重要性走项目接口 + 年度 + 静默；「前往设置」跳项目下的重要性页', () => {
    expect(src).not.toMatch(/['"]\/api\/materiality['"]/)
    expect(src).toMatch(/materialityPaths\.get\(props\.projectId\)[\s\S]{0,80}year: props\.year[\s\S]{0,40}_silent: true/)
    expect(src).toContain('`/projects/${props.projectId}/materiality`')
  })

  it('载入后先按已存数据重建矩阵，再暂存预置默认值；保存带项目 id', () => {
    expect(src).toMatch(/await loadAll\(\)\s*\n\s*reloadFromData\(\)\s*\n\s*ensurePresetCycleDefaults\(\)/)
    // 第三个参数：只读判定（含已审批），「带入未保存」提示据此登记（R4.4）
    expect(src).toContain("useB50FormData(wpIdRef, toRef(props, 'projectId'), () => isReadonly.value)")
    expect(src).toContain('useB50RiskMatrix(tab3Data, saveImmediate, stage)')
  })
})

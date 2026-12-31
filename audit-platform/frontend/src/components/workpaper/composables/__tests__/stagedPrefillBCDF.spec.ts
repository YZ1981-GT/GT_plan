/**
 * 底稿标题栏「有带入数据未保存」登记：B / C / D / F 组宿主（spec page-4xx-and-open-without-write R4.4）。
 *
 * 打开底稿不写库之后，预填 / 回填 / 迁移的值只在内存里，随该区块第一次用户写保存。各宿主把暂存点登记进
 * stagedPrefill：打开（带预填）后标签出现、期间 0 次保存；点「保存带入的数据」发出含暂存值的保存、标签消失；
 * 第一次用户写把暂存值带走后标签也消失。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { effectScope, nextTick, ref } from 'vue'

const h = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn(), post: vi.fn() }))
vi.mock('@/services/apiProxy', () => ({ api: { get: h.get, put: h.put, post: h.post } }))
vi.mock('@/utils/http', () => ({ default: { get: vi.fn(), post: vi.fn(), put: vi.fn() } }))
vi.mock('element-plus', () => ({
  ElMessage: { success: vi.fn(), warning: vi.fn(), info: vi.fn(), error: vi.fn() },
  ElMessageBox: { confirm: vi.fn() },
}))

import { StagedPrefillSaveError, _clearStagedPrefill, saveStagedPrefill, stagedPrefillLabels } from '../../sync/stagedPrefill'
import { flushPendingWrites } from '../../sync/pendingWrites'
import { useD1EclCalc } from '../useD1EclCalc'
import { useB22AFormData } from '../useB22AFormData'
import { useB22AControlMatrix } from '../useB22AControlMatrix'
import { useB50FormData } from '../useB50FormData'
import { useB50RiskMatrix } from '../useB50RiskMatrix'
import { B50_ACCOUNTS_ITEM_ID, b50RowItemId } from '../b50RowIdentity'
import { useF1Analysis } from '../useF1Analysis'
import { useCControlTestData } from '@/composables/useCControlTestData'

const scopes: Array<ReturnType<typeof effectScope>> = []
function run<T>(fn: () => T): T {
  const scope = effectScope()
  scopes.push(scope)
  return scope.run(fn) as T
}

/** 第 n 次 PUT 的条目 id */
const putIds = (call: number): string[] =>
  (h.put.mock.calls[call][1].items as Array<{ item_id: string }>).map((it) => it.item_id)
const putItem = (call: number, itemId: string) =>
  (h.put.mock.calls[call][1].items as Array<{ item_id: string; conclusion: string | null; remark: string | null }>)
    .find((it) => it.item_id === itemId)

beforeEach(() => {
  h.get.mockReset().mockResolvedValue([])
  h.put.mockReset().mockResolvedValue({})
  h.post.mockReset()
  vi.useFakeTimers()
})
afterEach(() => {
  for (const scope of scopes.splice(0)) scope.stop()
  _clearStagedPrefill()
  vi.useRealTimers()
})

// ─── D1-15 坏账准备测算（三条合计） ─────────────────────────────────────────

describe('D1-15 坏账准备测算：打开时的合计只记在内存', () => {
  const TOTAL_IDS = ['D1-ecl-total-should-provision', 'D1-ecl-total-actual-provision', 'D1-ecl-total-difference']
  const savedIds = (fn: ReturnType<typeof vi.fn>) =>
    fn.mock.calls.flatMap((c: any[]) => (c[0] as Array<{ item_id: string }>).map((it) => it.item_id))

  async function setup(rows: unknown[] | null) {
    const saveImmediate = vi.fn(async (_items: unknown[]) => {})
    const debouncedSave = vi.fn(async (_items: unknown[]) => {})
    const map = new Map<string, any>()
    if (rows) map.set('D1-ecl-portfolio-rows', { item_id: 'D1-ecl-portfolio-rows', remark: JSON.stringify(rows), conclusion: null })
    const ecl = run(() => useD1EclCalc({
      allResponses: ref(map), wpId: ref('wp-d1'), projectId: ref('p1'), saveImmediate, debouncedSave, isReadonly: ref(false),
    }))
    ecl.hydrate()
    await nextTick()
    await vi.advanceTimersByTimeAsync(3000)
    return { ecl, saveImmediate, debouncedSave }
  }
  const ROWS = [{ id: 'r1', debtor: '甲', balance: 1000, lossRate: 0.1, actualProvision: 50 }]

  it('打开：登记「D1-15 坏账准备测算」，期间不保存', async () => {
    const { saveImmediate, debouncedSave } = await setup(ROWS)
    expect(stagedPrefillLabels('wp-d1')).toEqual(['D1-15 坏账准备测算'])
    expect(stagedPrefillLabels('wp-other')).toEqual([])
    expect(saveImmediate).not.toHaveBeenCalled()
    expect(debouncedSave).not.toHaveBeenCalled()
  })

  it('保存带入的数据：存下三条合计，标签消失', async () => {
    const { saveImmediate } = await setup(ROWS)
    await saveStagedPrefill('wp-d1')
    expect(saveImmediate).toHaveBeenCalledTimes(1)
    const items = saveImmediate.mock.calls[0][0] as Array<{ item_id: string; remark: string }>
    expect(items.map((it) => it.item_id)).toEqual(TOTAL_IDS)
    expect(items.map((it) => it.remark)).toEqual(['100', '50', '50'])
    expect(stagedPrefillLabels('wp-d1')).toEqual([])
  })

  it('第一次用户写（改审计说明）：合计随之保存，标签消失', async () => {
    const { ecl, saveImmediate } = await setup(ROWS)
    ecl.auditNote.value = '说明'
    ecl.saveAuditNote()
    await vi.advanceTimersByTimeAsync(3000)
    expect(savedIds(saveImmediate)).toEqual(expect.arrayContaining(TOTAL_IDS))
    expect(stagedPrefillLabels('wp-d1')).toEqual([])
  })

  it('空白页（合计全 0、库里没有）：不提示', async () => {
    await setup(null)
    expect(stagedPrefillLabels('wp-d1')).toEqual([])
  })

  it('页签卸载后登记注销', async () => {
    await setup(ROWS)
    scopes.splice(0).forEach((s) => s.stop())
    expect(stagedPrefillLabels('wp-d1')).toEqual([])
  })
})

// ─── B22A 控制矩阵（旧 IT 数据迁移） ────────────────────────────────────────

describe('B22A 控制矩阵：打开时的旧 IT 数据迁移暂存', () => {
  function openBlank() {
    return run(() => {
      const fd = useB22AFormData(ref('wp-b22a'))
      // 宿主 GtB22AControlMatrix 的接线：迁移经 stage 只放内存
      useB22AControlMatrix(fd.allResponses, fd.saveImmediate, fd.saveDebouncedText, fd.stage).migrateLegacyItData()
      return fd
    })
  }
  const item = (item_id: string, conclusion: string | null = null) => ({ item_id, conclusion, remark: null, wp_ref: null })

  it('打开：登记「B22A 控制矩阵」，期间不保存', async () => {
    openBlank()
    await vi.advanceTimersByTimeAsync(5000)
    expect(stagedPrefillLabels('wp-b22a')).toEqual(['B22A 控制矩阵'])
    expect(h.put).not.toHaveBeenCalled()
  })

  it('保存带入的数据：只存暂存条目（含迁移标记），标签消失', async () => {
    openBlank()
    await saveStagedPrefill('wp-b22a')
    expect(h.put).toHaveBeenCalledTimes(1)
    expect(putItem(0, 'B22A-it-migrated')?.conclusion).toBe('Y')
    expect(stagedPrefillLabels('wp-b22a')).toEqual([])
    await vi.advanceTimersByTimeAsync(5000)
    expect(h.put).toHaveBeenCalledTimes(1)
  })

  it('保存失败：报错、标签保留，下一次用户写仍带上暂存条目', async () => {
    const fd = openBlank()
    h.put.mockRejectedValueOnce(new Error('网络'))
    await expect(saveStagedPrefill('wp-b22a')).rejects.toBeInstanceOf(StagedPrefillSaveError)
    expect(stagedPrefillLabels('wp-b22a')).toEqual(['B22A 控制矩阵'])
    await fd.saveImmediate([item('B22A-T1-conclusion', '有效')])
    expect(putIds(1)).toEqual(expect.arrayContaining(['B22A-it-migrated', 'B22A-T1-conclusion']))
    expect(stagedPrefillLabels('wp-b22a')).toEqual([])
  })

  it('第一次用户写（立即保存）带走暂存条目，标签消失', async () => {
    const fd = openBlank()
    await fd.saveImmediate([item('B22A-T1-conclusion', '有效')])
    expect(putIds(0)).toEqual(expect.arrayContaining(['B22A-it-migrated', 'B22A-T1-conclusion']))
    expect(stagedPrefillLabels('wp-b22a')).toEqual([])
  })

  it('第一次用户写（防抖整表保存）到点后标签消失', async () => {
    const fd = openBlank()
    fd.saveDebouncedText({ item_id: 'B22A-T1-desc', conclusion: null, remark: '用户输入', wp_ref: null })
    expect(stagedPrefillLabels('wp-b22a')).toEqual(['B22A 控制矩阵'])
    await vi.advanceTimersByTimeAsync(2000)
    expect(putIds(0)).toEqual(expect.arrayContaining(['B22A-it-migrated', 'B22A-T1-desc']))
    expect(stagedPrefillLabels('wp-b22a')).toEqual([])
  })
})

// ─── B50 风险矩阵（预置科目默认循环 + 科目清单） ───────────────────────────

describe('B50 风险矩阵：打开时的预置默认值暂存', () => {
  async function open(readonly = false, passReadonly = true) {
    const form = run(() => useB50FormData(ref('wp-b50'), ref('p1'), passReadonly ? () => readonly : undefined))
    const matrix = run(() => useB50RiskMatrix(form.tab3Data, form.saveImmediate, form.stage))
    // 宿主 GtB50RiskAssessment.onMounted 的顺序：载入 → 按已存数据重建 → 暂存预置默认值
    await form.loadAll()
    matrix.reloadFromData()
    matrix.ensurePresetCycleDefaults()
    await nextTick()
    return { form, matrix }
  }
  const item = (item_id: string, conclusion: string | null) => ({ item_id, conclusion, remark: null, wp_ref: null })

  it('打开：登记「B50 风险矩阵」，期间不保存', async () => {
    await open()
    await vi.advanceTimersByTimeAsync(5000)
    expect(stagedPrefillLabels('wp-b50')).toEqual(['B50 风险矩阵'])
    expect(h.put).not.toHaveBeenCalled()
  })

  it('保存带入的数据：存下默认循环与科目清单，标签消失', async () => {
    const { matrix } = await open()
    await saveStagedPrefill('wp-b50')
    expect(h.put).toHaveBeenCalledTimes(1)
    const revenue = matrix.accounts.value.find((a) => a.name === '收入确认')!
    expect(putItem(0, b50RowItemId('cycle', revenue.rowKey))?.conclusion).toBe('D')
    expect(putIds(0)).toContain(B50_ACCOUNTS_ITEM_ID)
    expect(stagedPrefillLabels('wp-b50')).toEqual([])
  })

  it('第一次用户写把暂存值并进同一批，标签消失', async () => {
    const { form } = await open()
    await form.saveImmediate([item('B50-T2-fs-1-level', 'H')])
    expect(putIds(0)).toEqual(expect.arrayContaining(['B50-T2-fs-1-level', B50_ACCOUNTS_ITEM_ID]))
    expect(stagedPrefillLabels('wp-b50')).toEqual([])
  })

  it('只读：不提示；切在线编辑前的屏障也不写', async () => {
    await open(true)
    expect(stagedPrefillLabels('wp-b50')).toEqual([])
    await flushPendingWrites()
    expect(h.put).not.toHaveBeenCalled()
  })

  it('宿主没传只读判定：不登记（不知道只读就不补存）', async () => {
    await open(false, false)
    expect(stagedPrefillLabels('wp-b50')).toEqual([])
    await flushPendingWrites()
    expect(h.put).not.toHaveBeenCalled()
  })
})

// ─── C 循环偏差评价（打开 / 切到 Cx-2 补的槽位与默认控制点） ───────────────

describe('C 循环偏差评价：补的槽位与默认控制点暂存', () => {
  async function open(responses: unknown[] = []) {
    h.get.mockResolvedValue(responses)
    const c = run(() => useCControlTestData(ref('wp-c'), ref('p1'), ref('C10'), ref(false)))
    await c.selfLoad()
    c.ensureDeviationSlots()
    return c
  }

  it('空白底稿切到偏差页：登记「C 循环偏差评价」，期间不保存', async () => {
    await open()
    await vi.advanceTimersByTimeAsync(5000)
    expect(stagedPrefillLabels('wp-c')).toEqual(['C 循环偏差评价'])
    expect(h.put).not.toHaveBeenCalled()
  })

  it('保存带入的数据：整表保存（含默认控制点），标签消失', async () => {
    await open()
    await saveStagedPrefill('wp-c')
    expect(h.put).toHaveBeenCalledTimes(1)
    expect(putItem(0, 'C10-sum-1-controlName')?.remark).toBe('控制点1')
    expect(putIds(0)).toContain('C10-dev-1-step1')
    expect(stagedPrefillLabels('wp-c')).toEqual([])
  })

  it('第一次用户写（改控制名称，防抖）到点后标签消失', async () => {
    const c = await open()
    c.updateSummaryText(0, 'controlName', '销售审批')
    await vi.advanceTimersByTimeAsync(3000)
    expect(putItem(0, 'C10-sum-1-controlName')?.remark).toBe('销售审批')
    expect(stagedPrefillLabels('wp-c')).toEqual([])
  })

  it('已有控制点（槽位齐全）：不提示', async () => {
    await open([{ item_id: 'C10-sum-1-controlName', conclusion: null, remark: '销售审批' }])
    expect(stagedPrefillLabels('wp-c')).toEqual([])
  })
})

// ─── F1-4 分析表（打开时从试算表带入的锚点） ───────────────────────────────

describe('F1-4 分析表：打开时从试算表带入的锚点', () => {
  function open() {
    const saveImmediate = vi.fn(async (_id: string, _data: any) => {})
    const debouncedSave = vi.fn((_id: string, _data: any) => {})
    const api = run(() => useF1Analysis({
      allResponses: ref(new Map()) as any,
      wpId: ref('wp-f1'),
      projectId: ref('p1'),
      saveImmediate,
      debouncedSave,
      crossSheet: {} as any,
      isReadonly: ref(false),
    }))
    // 宿主 F1TabAnalysis.onMounted：静默带入，只进内存
    api.fillCrossCycleFromTb({ inventoryBalance: 1000, payableBalance: 500 }, { persist: false })
    return { api, saveImmediate, debouncedSave }
  }

  it('打开：登记「F1-4 分析表」，期间不保存', async () => {
    const { saveImmediate, debouncedSave } = open()
    await vi.advanceTimersByTimeAsync(5000)
    expect(stagedPrefillLabels('wp-f1')).toEqual(['F1-4 分析表'])
    expect(saveImmediate).not.toHaveBeenCalled()
    expect(debouncedSave).not.toHaveBeenCalled()
  })

  it('保存带入的数据：立即存一次整包（含带入锚点），标签消失', async () => {
    const { saveImmediate } = open()
    await saveStagedPrefill('wp-f1')
    expect(saveImmediate).toHaveBeenCalledTimes(1)
    const [itemId, data] = saveImmediate.mock.calls[0]
    expect(itemId).toBe('F1-ana-pack')
    const pack = JSON.parse(data.remark)
    expect(pack.inventoryBalance.current).toBe(1000)
    expect(pack.payableBalance.current).toBe(500)
    expect(stagedPrefillLabels('wp-f1')).toEqual([])
  })

  it('切在线编辑前（屏障）：立即存一次，之后不再重复', async () => {
    const { saveImmediate } = open()
    await flushPendingWrites()
    expect(saveImmediate).toHaveBeenCalledTimes(1)
    await flushPendingWrites()
    expect(saveImmediate).toHaveBeenCalledTimes(1)
  })

  it('第一次用户写：带入值随整包保存，标签消失', () => {
    const { api, debouncedSave } = open()
    api.updateInventoryPurchase('current', 7)
    expect(debouncedSave).toHaveBeenCalledTimes(1)
    expect(JSON.parse(debouncedSave.mock.calls[0][1].remark).payableBalance.current).toBe(500)
    expect(stagedPrefillLabels('wp-f1')).toEqual([])
  })

  it('传了严格保存：失败时提示保留、带入值不丢，重试成功才消失（R5）', async () => {
    const saveImmediate = vi.fn(async (_id: string, _data: any) => {})
    const saveImmediateStrict = vi.fn(async (_id: string, _data: any) => {})
    saveImmediateStrict.mockRejectedValueOnce(new Error('保存失败'))
    const api = run(() => useF1Analysis({
      allResponses: ref(new Map()) as any,
      wpId: ref('wp-f1s'),
      projectId: ref('p1'),
      saveImmediate,
      saveImmediateStrict,
      debouncedSave: vi.fn(),
      crossSheet: {} as any,
      isReadonly: ref(false),
    }))
    api.fillCrossCycleFromTb({ inventoryBalance: 1000, payableBalance: 500 }, { persist: false })
    const err = await saveStagedPrefill('wp-f1s').catch((e) => e)
    expect(err).toBeInstanceOf(Error)
    expect(stagedPrefillLabels('wp-f1s')).toEqual(['F1-4 分析表'])
    await saveStagedPrefill('wp-f1s')
    expect(saveImmediateStrict).toHaveBeenCalledTimes(2)
    expect(saveImmediate).not.toHaveBeenCalled()
    expect(stagedPrefillLabels('wp-f1s')).toEqual([])
  })
})

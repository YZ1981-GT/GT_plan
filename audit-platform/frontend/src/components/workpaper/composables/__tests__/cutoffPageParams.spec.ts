/**
 * 截止页签参数（spec voucher-sampling-subject-rules 任务 8；R4.3 / R4.13 / R4.14）
 *
 * - I2 / I6（useCycleCutoff）：没保存过时账到单据取截止日前、单据到账取截止日后；criteria 带结转排除与取侧，
 *   取侧只存本表键（共享键两表共用）；自动提取按取侧取数并经 cutoff-fill 留痕（带本表 item_id）
 * - K8-6 / K8-7（useK8Cutoff）：自动抽样按前后两个天数与取侧取数，截止日用项目审计期末（不再写死 2025-12-31）
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ref } from 'vue'

const post = vi.hoisted(() => vi.fn())
vi.mock('@/utils/http', () => ({ default: { post, get: vi.fn() } }))
vi.mock('element-plus', () => ({
  ElMessage: { success: vi.fn(), warning: vi.fn(), error: vi.fn(), info: vi.fn() },
  ElMessageBox: { confirm: vi.fn() },
}))

import { useI2Cutoff } from '../useI2Cutoff'
import { useK8Cutoff } from '../useK8Cutoff'

const ENTRY = {
  voucher_no: 'J-1', voucher_date: '2025-12-29', debit_amount: 100, credit_amount: 0,
  voucher_key: 'vk-1', line_fp: 'fp-1',
}

function callsTo(path: string) {
  return post.mock.calls.filter(c => String(c[0]).includes(path))
}

describe('useCycleCutoff（I2 / I6）截止参数', () => {
  beforeEach(() => {
    post.mockReset()
  })

  it('没保存过：账到单据 pre、单据到账 post，前后 5 天、排除结转凭证', () => {
    const api = useI2Cutoff({ allResponses: ref(new Map()), saveResponses: vi.fn(async () => {}), projectId: ref('p1'), autoSaveMs: 0 })
    expect(api.forwardCriteria.value).toMatchObject({ windowSide: 'pre', excludeClosing: true, daysBefore: 5, daysAfter: 5 })
    expect(api.backwardCriteria.value).toMatchObject({ windowSide: 'post', excludeClosing: true })
  })

  it('读本表键的取侧；只有共享键时取侧仍用本表默认（共享键不带取侧）', () => {
    const responses = new Map<string, any>([
      ['I2-13-sample-criteria', { remark: JSON.stringify({ cutoffDate: '2025-12-31', daysBefore: 3, daysAfter: 4, windowSide: 'both', excludeClosing: false }) }],
      ['I2-cutoff-shared-criteria', { remark: JSON.stringify({ cutoffDate: '2025-12-31', daysBefore: 6, daysAfter: 6, windowSide: 'pre' }) }],
    ])
    const api = useI2Cutoff({ allResponses: ref(responses), saveResponses: vi.fn(async () => {}), projectId: ref('p1'), autoSaveMs: 0 })
    expect(api.forwardCriteria.value).toMatchObject({ windowSide: 'both', excludeClosing: false, daysBefore: 3 })
    expect(api.backwardCriteria.value).toMatchObject({ windowSide: 'post', daysBefore: 6 })
  })

  it('保存：本表键带取侧与结转排除，共享键不带取侧；结转排除随对向同步、取侧不同步', async () => {
    const saveResponses = vi.fn(async (..._args: any[]) => {})
    const api = useI2Cutoff({ allResponses: ref(new Map()), saveResponses, projectId: ref('p1'), autoSaveMs: 0 })
    api.updateForwardCriteria({ cutoffDate: '2025-12-31', excludeClosing: false, windowSide: 'both' })
    expect(api.backwardCriteria.value).toMatchObject({ excludeClosing: false, windowSide: 'post' })
    await api.save('forward')
    const payload = saveResponses.mock.calls[0][1] as Record<string, any>
    expect(payload['I2-13-sample-criteria']).toMatchObject({ windowSide: 'both', excludeClosing: false })
    expect(payload['I2-cutoff-shared-criteria']).not.toHaveProperty('windowSide')
    expect(payload['I2-cutoff-shared-criteria']).toMatchObject({ excludeClosing: false })
  })

  it('自动提取：按取侧 / 结转排除取数，按本表排除已抽，导入后经 cutoff-fill 留痕（带 item_id）', async () => {
    post.mockImplementation(async (url: string) =>
      String(url).includes('cutoff-test') ? { data: { entries: [ENTRY], window: '2025-12-26 ~ 2025-12-31' } } : { data: {} })
    const api = useI2Cutoff({
      allResponses: ref(new Map()), saveResponses: vi.fn(async () => {}), projectId: ref('p1'), autoSaveMs: 0,
      workpaperId: () => 'wp-1',
    })
    api.updateForwardCriteria({ cutoffDate: '2025-12-31' })
    await api.loadFromAutoSampling('forward')
    expect(callsTo('cutoff-test')[0][1]).toMatchObject({
      window_side: 'pre', exclude_closing: true, workpaper_id: 'wp-1', item_id: 'I2-13-rows', exclude_extracted: true,
    })
    expect(api.forwardRows.value).toHaveLength(1)
    const fill = callsTo('cutoff-fill')[0][1] as Record<string, any>
    expect(fill).toMatchObject({
      workpaper_id: 'wp-1', extraction_type: 'cutoff', filled_count: 1,
      filled_voucher_keys: ['vk-1'], filled_line_fps: ['fp-1'],
    })
    expect(fill.extraction_criteria).toMatchObject({ item_id: 'I2-13-rows', windowSide: 'pre', excludeClosing: true })
  })

  it('没给底稿 id：不发 workpaper_id、不留痕（旧调用方行为不变）', async () => {
    post.mockResolvedValue({ data: { entries: [ENTRY] } })
    const api = useI2Cutoff({ allResponses: ref(new Map()), saveResponses: vi.fn(async () => {}), projectId: ref('p1'), autoSaveMs: 0 })
    api.updateBackwardCriteria({ cutoffDate: '2025-12-31' })
    await api.loadFromAutoSampling('backward')
    expect(callsTo('cutoff-test')[0][1]).toMatchObject({ window_side: 'post' })
    expect(callsTo('cutoff-test')[0][1]).not.toHaveProperty('workpaper_id')
    expect(callsTo('cutoff-fill')).toHaveLength(0)
  })
})

describe('useK8Cutoff（K8-6 / K8-7）自动抽样窗口', () => {
  beforeEach(() => {
    post.mockReset()
  })

  it('按前后两个天数与取侧取数，截止日用项目审计期末，留痕带本表 item_id', async () => {
    post.mockImplementation(async (url: string) =>
      String(url).includes('cutoff-test') ? { data: { entries: [ENTRY] } } : { data: {} })
    const api = useK8Cutoff({
      direction: 'S2V', allResponses: ref(new Map()), projectId: ref('p1'), wpId: ref('wp-k8'),
      periodEnd: ref('2025-06-30'), isReadonly: ref(false), onSave: vi.fn(),
      criteria: ref({ daysBefore: 3, daysAfter: 8, windowSide: 'post' as const, excludeClosing: false }),
    })
    await api.autoSample()
    expect(callsTo('cutoff-test')[0][1]).toMatchObject({
      year: 2025, cutoff_date: '2025-06-30', days_before: 3, days_after: 8, window_side: 'post',
      exclude_closing: false, workpaper_id: 'wp-k8', item_id: 'K8-7-rows',
    })
    expect(api.samples.value).toHaveLength(1)
    expect((callsTo('cutoff-fill')[0][1] as any).extraction_criteria).toMatchObject({ item_id: 'K8-7-rows', daysAfter: 8 })
  })

  it('项目没有审计期末 ⇒ 不取数（不再按 2025-12-31 兜底）', async () => {
    const api = useK8Cutoff({
      direction: 'V2S', allResponses: ref(new Map()), projectId: ref('p1'), wpId: ref('wp-k8'),
      periodEnd: ref(''), isReadonly: ref(false), onSave: vi.fn(),
    })
    await api.autoSample()
    expect(post).not.toHaveBeenCalled()
  })
})

/**
 * useChainExecution：一键生成链路（spec formula-hub-data-chain-closure R1.5 起改为公式管理数据中枢的耐久刷新任务）。
 *
 * 1. 提交 `execute-full-chain` 只建任务，进度按 job_id 轮询 `/formula-hub/refresh/{job_id}`，直到终态才结束
 *    （原 SSE 进度流在 execution_id 赋值前就丢事件，前端只能靠轮询，现在轮询是唯一通路）。
 * 2. 结束时按「公式推送」「生成底稿」步结果单独提示（只报「写入 0 项」会让人以为推送坏了）。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'

const { post, get } = vi.hoisted(() => ({ post: vi.fn(), get: vi.fn() }))
vi.mock('@/services/apiProxy', () => ({ api: { post: (...a: any[]) => post(...a), get: (...a: any[]) => get(...a) } }))
vi.mock('element-plus', () => ({ ElMessage: { success: vi.fn(), warning: vi.fn(), error: vi.fn(), info: vi.fn() } }))

import { ElMessage } from 'element-plus'
import { refreshReviewText, resolveChainSteps, summarizeLinkageStep, summarizeNotesStep, summarizePushStep, summarizeSkipCategories, useChainExecution } from '../useChainExecution'

const PUSH_SUMMARY = {
  written: 0, unchanged: 131, kept: 0, skipped: 126, note_sections: 0,
  top_skip_reasons: [{ reason: '附注尚未生成「八、9 其他应收款」章节', count: 80 }],
}

function job(status: string, steps: Record<string, any> = {}, extra: Record<string, any> = {}) {
  return { job: { job_id: 'job-1', status, stage: extra.stage ?? null, error_message: extra.error ?? null,
    result_ref: status === 'running' ? null : { status: extra.chain ?? 'completed', steps, total_duration_ms: 99 } } }
}

beforeEach(() => {
  post.mockReset().mockResolvedValue({ execution_id: 'job-1', job_id: 'job-1', status: 'queued', steps: {} })
  get.mockReset()
  for (const k of ['success', 'warning', 'error', 'info'] as const) vi.mocked(ElMessage[k]).mockClear()
})
afterEach(() => { vi.useRealTimers() })

describe('总览常驻回执', () => {
  const completed = { status: 'completed' }
  const steps = {
    recalc_tb: completed, generate_reports: completed, link_workpapers: completed,
    push_formulas: { ...completed, summary: { ...PUSH_SUMMARY, kept: 3 } },
    refresh_notes: { ...completed, summary: { synced_sections: 12 } },
  }

  it('显示真实零值、保护保留和附注章数，不再堆叠逐步通知', async () => {
    const c = useChainExecution(ref('p1'), { inlineReceipt: true })
    get.mockResolvedValueOnce(job('succeeded', steps))
    await c.executeFullChain(2025)
    await vi.waitFor(() => expect(c.executing.value).toBe(false))
    expect(c.receipt.value?.summary).toContain('一键刷新完成 · 5/5 步 · 公式写入 0 项 · 未变化 131 项 · 保护保留 3 项 · 跳过 126 项 · 附注写入 12 章')
    expect(c.receipt.value?.details).toHaveLength(5)
    expect(c.receipt.value?.details.join('')).toContain('其他应收款')
    expect(ElMessage.info).not.toHaveBeenCalled()
    c.resetSteps()
    expect(c.receipt.value).toBeNull()
  })

  it('部分回执分母仍是五步，跳过与缺失摘要不补零', async () => {
    const c = useChainExecution(ref('p1'), { inlineReceipt: true })
    get.mockResolvedValueOnce(job('failed', {
      recalc_tb: completed, generate_reports: { status: 'failed', error: '报表被锁定' },
      push_formulas: { status: 'skipped', reason: '依赖失败', summary: { skipped: true } },
      refresh_notes: completed,
    }))
    await c.executeFullChain(2025)
    await vi.waitFor(() => expect(c.executing.value).toBe(false))
    expect(c.receipt.value?.summary).toContain('部分完成 · 2/5 步 · 失败 1 步 · 跳过 1 步')
    expect(c.receipt.value?.summary).not.toContain('写入')
    expect(c.receipt.value?.details.join('')).toContain('报表被锁定')
    expect(c.receipt.value?.details.join('')).toContain('依赖失败')
    expect(c.receipt.value?.warning).toBe(true)
  })

  it('只把公式数据和配置缺口列为待核对，旧任务也能分层', async () => {
    const c = useChainExecution(ref('p1'), { inlineReceipt: true })
    const summary = { skipped: 95, skip_categories: { design: 75, data: 19, config: 1 },
      top_skip_reasons: [{ reason: '国企模板', count: 10 }] }
    get.mockResolvedValueOnce(job('succeeded', { ...steps, push_formulas: { ...completed, summary } }))
    await c.executeFullChain(2025)
    await vi.waitFor(() => expect(c.executing.value).toBe(false))
    expect(c.receipt.value?.summary).toContain('公式待核对 20 项（数据 19、配置 1）')
    expect(c.receipt.value?.warning).toBe(true)
    expect(c.receipt.value?.details.join('')).toContain('设计性跳过 75 项')
    expect(c.receipt.value?.details.join('')).not.toContain('跳过最多')
  })

  it('保留结构化定位信息（底稿编码、缺失年度、附注章节）', async () => {
    const c = useChainExecution(ref('p1'), { inlineReceipt: true })
    const summary = { skipped: 2, skip_categories: { data: 2 }, skip_review: [
      { category: 'data', reason: '没有 2024 年试算表', count: 2, rules: ['D4.note.main'], wp_codes: ['D4'], missing_year: 2024,
        targets: [{ rule_id: 'D4.note.main', wp_code: 'D4', sections: ['八、64'], tables: ['营业收入、营业成本'] }] },
    ] }
    get.mockResolvedValueOnce(job('succeeded', { ...steps, push_formulas: { ...completed, summary } }))
    await c.executeFullChain(2025)
    await vi.waitFor(() => expect(c.executing.value).toBe(false))
    expect(c.receipt.value?.review?.[0].wp_codes).toEqual(['D4'])
    expect(c.receipt.value?.review?.[0].missing_year).toBe(2024)
    expect(c.receipt.value?.review?.[0].targets?.[0].sections).toEqual(['八、64'])
  })

  it('失败回执可重试失败步骤：调用 retry 接口并继续轮询新任务', async () => {
    const c = useChainExecution(ref('p1'), { inlineReceipt: true })
    get.mockResolvedValueOnce(job('failed', {
      recalc_tb: completed, generate_reports: { status: 'failed', error: '报表被锁定' },
      link_workpapers: completed, push_formulas: completed, refresh_notes: completed,
    }))
    await c.executeFullChain(2025)
    await vi.waitFor(() => expect(c.executing.value).toBe(false))
    expect(c.receipt.value?.retryable).toBe(true)
    post.mockResolvedValueOnce({ execution_id: 'retry-1', job_id: 'retry-1', status: 'queued', steps: {} })
    get.mockResolvedValueOnce(job('succeeded', steps))
    await c.retryFailed()
    await vi.waitFor(() => expect(c.executing.value).toBe(false))
    expect(post).toHaveBeenLastCalledWith(expect.stringContaining('/workflow/retry/job-1'))
    expect(c.receipt.value?.retryable).toBe(false)
    expect(c.receipt.value?.summary).toContain('一键刷新完成 · 5/5 步')
  })

  it('切换项目后迟到的结果不能更新当前回执', async () => {
    const pid = ref('p1')
    const c = useChainExecution(pid, { inlineReceipt: true })
    let resolve!: (value: unknown) => void
    get.mockReturnValueOnce(new Promise(r => { resolve = r }))
    await c.executeFullChain(2025)
    pid.value = 'p2'
    resolve(job('succeeded', steps))
    await vi.waitFor(() => expect(c.executing.value).toBe(false))
    expect(c.receipt.value).toBeNull()
  })
})

describe('公式推送步', () => {
  it('缺省步骤与后端一键刷新一致，不含没跑的生成底稿和生成附注', () => {
    const keys = useChainExecution(ref('p1')).stepStates.value.map((s) => s.key)
    expect(keys).toEqual(['recalc_tb', 'generate_reports', 'link_workpapers', 'push_formulas', 'refresh_notes'])
    expect(resolveChainSteps(['generate_workpapers', 'generate_notes'])).toEqual([
      'recalc_tb', 'generate_workpapers', 'generate_reports', 'generate_notes',
    ])
  })

  it('任务回执里没有的步骤不留在等待；关联和附注刷新有回执', async () => {
    const steps = {
      recalc_tb: { status: 'completed', summary: { recalculated: true } },
      generate_reports: { status: 'completed', summary: { coverage: 50.8 } },
      link_workpapers: { status: 'completed', summary: { counts: { unchanged: 6, skipped: 3 }, results: [
        { status: 'skipped', reason: '项目没有该底稿' },
        { status: 'skipped', reason: '项目没有该底稿' },
        { status: 'skipped', reason: '未登记关联' },
      ] } },
      push_formulas: { status: 'completed', summary: PUSH_SUMMARY },
      refresh_notes: { status: 'completed', summary: { provider_count: 80, pending_count: 1, synced_sections: 12, skip_categories: { design: 4, config: 1 } } },
    }
    get.mockResolvedValueOnce(job('succeeded', steps, { chain: 'completed' }))
    const c = useChainExecution(ref('p1'))
    await c.executeFullChain(2025)
    await vi.waitFor(() => expect(c.executing.value).toBe(false))
    expect(c.stepStates.value.map((s) => s.key)).toEqual(Object.keys(steps))
    expect(c.stepStates.value.every((s) => s.status === 'completed')).toBe(true)
    expect(ElMessage.success).not.toHaveBeenCalled()
    expect(ElMessage.warning).toHaveBeenCalledWith(expect.stringMatching(/5\/5.*待检查.*数据缺口 2 项.*配置缺口 1 项/))
    const infos = vi.mocked(ElMessage.info).mock.calls.map(([a]) => String((a as any)?.message ?? a))
    expect(infos.some((m) => m.includes('未变化 6 个科目'))).toBe(true)
    expect(infos.some((m) => m.includes('数据缺口 2 项'))).toBe(true)
    expect(infos.some((m) => m.includes('写入 12 章'))).toBe(true)
    expect(infos.some((m) => m.includes('设计性跳过 4 项'))).toBe(true)
    expect(summarizeLinkageStep({ skipped: true })).toBe('')
    expect(summarizeNotesStep(null)).toBe('')
  })

  it('摘要写明未变化、跳过数与最主要的跳过原因', () => {
    const text = summarizePushStep(PUSH_SUMMARY)
    expect(text).toContain('写入 0 项')
    expect(text).toContain('未变化 131 项')
    expect(text).toContain('跳过 126 项')
    expect(text).toContain('附注尚未生成「八、9 其他应收款」章节（80 项）')
    expect(summarizePushStep(null)).toBe('')
  })

  it('跳过原因分层摘要：设计性跳过 / 数据缺口 / 配置缺口', () => {
    const text = summarizeSkipCategories({ skip_categories: { design: 10, data: 2, config: 3 } })
    expect(text).toBe('设计性跳过 10 项，数据缺口 2 项，配置缺口 3 项')
    expect(summarizeSkipCategories({})).toBe('')
    expect(summarizeSkipCategories(null)).toBe('')
    expect(summarizeSkipCategories({ skip_categories: {} })).toBe('')
  })

  it('冲突与归属拒写有独立标签，且计入待检查摘要（设计性跳过不提示）', () => {
    expect(summarizeSkipCategories({ skip_categories: { design: 4, conflict: 1, blocked: 2 } }))
      .toBe('设计性跳过 4 项，并发冲突 1 项，归属拒写 2 项')
    const text = refreshReviewText([
      { status: 'completed', summary: { skip_categories: { design: 9, data: 1, config: 2, conflict: 1, blocked: 1, other: 1 } } },
    ])
    expect(text).toBe('数据缺口 1 项，配置缺口 2 项，并发冲突 1 项，归属拒写 1 项，其他 1 项')
  })

  it('任务结束时按推送步结果单独提示', async () => {
    get.mockResolvedValueOnce(job('succeeded', { push_formulas: { status: 'completed', summary: PUSH_SUMMARY } }))
    const c = useChainExecution(ref('p1'))
    await c.executeFullChain(2025)
    await vi.waitFor(() => expect(c.executing.value).toBe(false))
    const [arg] = vi.mocked(ElMessage.info).mock.calls.at(-1)!
    expect(String((arg as any).message)).toContain('公式推送：写入 0 项，未变化 131 项')
    expect(get.mock.calls[0][0]).toBe('/api/projects/p1/formula-hub/refresh/job-1')
  })
})

describe('刷新任务轮询', () => {
  it('任务仍在跑时持续轮询、保持执行中，直到拿到终态', async () => {
    vi.useFakeTimers()
    get
      .mockResolvedValueOnce(job('queued'))
      .mockResolvedValueOnce(job('running', {}, { stage: 'recalc_tb' }))
      .mockResolvedValueOnce(job('succeeded', { recalc_tb: { status: 'completed', duration_ms: 12 },
        push_formulas: { status: 'completed', summary: PUSH_SUMMARY } }))
    const c = useChainExecution(ref('p1'))
    await c.executeFullChain(2025)
    await vi.advanceTimersByTimeAsync(0)
    expect(c.executing.value).toBe(true)
    await vi.advanceTimersByTimeAsync(3000)
    expect(c.stepStates.value.find((s) => s.key === 'recalc_tb')?.status).toBe('running')
    await vi.advanceTimersByTimeAsync(3000)
    expect(c.executing.value).toBe(false)
    expect(get).toHaveBeenCalledTimes(3)
    expect(c.stepStates.value.find((s) => s.key === 'recalc_tb')?.durationMs).toBe(12)
    expect(c.totalDurationMs.value).toBe(99)
  })

  it('任务整体失败：未结束的步骤标失败并带原因', async () => {
    get.mockResolvedValueOnce({ job: { job_id: 'job-1', status: 'failed', error_message: '本项目本年度正在刷新', result_ref: null } })
    const c = useChainExecution(ref('p1'))
    await c.executeFullChain(2025)
    await vi.waitFor(() => expect(c.executing.value).toBe(false))
    expect(c.stepStates.value.every((s) => s.status === 'failed' && s.error === '本项目本年度正在刷新')).toBe(true)
    expect(ElMessage.error).toHaveBeenCalled()
  })

  it('「生成底稿」步的回执单独提示，失败的编码与原因写进提示', async () => {
    const summary = { created: 1, created_codes: ['E1'], failures: [{ wp_code: 'A1', error: '模板文件被占用' }], header_unfilled: 1 }
    get.mockResolvedValueOnce(job('succeeded', { generate_workpapers: { status: 'completed', summary } }))
    const c = useChainExecution(ref('p1'))
    await c.executeFullChain(2025)
    await vi.waitFor(() => expect(c.executing.value).toBe(false))
    const messages = vi.mocked(ElMessage.warning).mock.calls.map(([a]) => String((a as any)?.message ?? a))
    const receipt = messages.find((m) => m.startsWith('生成底稿：'))
    expect(receipt).toContain('1 个编码生成失败：A1（模板文件被占用）')
  })

  it('组件卸载（cleanup）后不再继续轮询', async () => {
    vi.useFakeTimers()
    get.mockResolvedValue(job('running'))
    const c = useChainExecution(ref('p1'))
    await c.executeFullChain(2025)
    await vi.advanceTimersByTimeAsync(3000)
    const calls = get.mock.calls.length
    c.cleanup()
    await vi.advanceTimersByTimeAsync(30000)
    expect(get.mock.calls.length).toBe(calls)
  })
})

describe('合并项目（缺陷 6.1：单体步骤按设计跳过）', () => {
  it('步骤带跳过原因；结束时提示改用合并模块全量刷新，不报「执行完成」、不出推送回执', async () => {
    const notice = '合并项目的报表由合并模块生成，请用合并模块的全量刷新（POST /api/consolidation/p1/2025/refresh-all）'
    const skip = (r: string) => ({ status: 'skipped', reason: `${r}；${notice}`, skip_code: 'consolidated_project',
      duration_ms: 0, summary: { skipped: true, reason: `${r}；${notice}`, report_scope: 'consolidated' } })
    const steps = {
      recalc_tb: skip('合并项目的试算表是合并试算'),
      generate_reports: skip('单体报表生成按本项目试算表取数'),
      push_formulas: skip('公式推送只服务单体项目'),
    }
    get.mockResolvedValueOnce({ job: { job_id: 'job-1', status: 'succeeded', stage: null, error_message: null,
      result_ref: { status: 'completed', steps, total_duration_ms: 5, report_scope: 'consolidated',
        consolidated_notice: notice } } })
    const c = useChainExecution(ref('p1'))
    await c.executeFullChain(2025)
    await vi.waitFor(() => expect(c.executing.value).toBe(false))
    const gen = c.stepStates.value.find((s) => s.key === 'generate_reports')!
    expect(gen.status).toBe('skipped')
    expect(gen.reason).toContain('/api/consolidation/p1/2025/refresh-all')
    expect(c.consolidatedNotice.value).toBe(notice)
    const [arg] = vi.mocked(ElMessage.warning).mock.calls.at(-1)!
    expect((arg as any).message).toBe(notice)
    expect(ElMessage.success).not.toHaveBeenCalled()
    expect(ElMessage.info).not.toHaveBeenCalled()
  })
})

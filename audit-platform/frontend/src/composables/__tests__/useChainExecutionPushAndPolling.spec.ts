/**
 * useChainExecution：一键生成链路的「公式推送」步与断线后的轮询。
 *
 * 1. 链路末尾加了公式推送：完成后提示写入 / 未变化 / 跳过与最主要的跳过原因（只报「写入 0 项」像是推送坏了）。
 * 2. SSE 断开后链路仍在跑：原实现查一次没结束就把 executing 置 false（按钮恢复、进度消失），现在持续轮询到结束。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'

class FakeConn {
  static all: FakeConn[] = []
  msg: ((d: any, e?: string) => void) | null = null
  err: ((e: any) => void) | null = null
  closed = false
  constructor(public url: string) { FakeConn.all.push(this) }
  onMessage(h: (d: any, e?: string) => void) { this.msg = h }
  onError(h: (e: any) => void) { this.err = h }
  close() { this.closed = true }
}
vi.mock('@/utils/sse', () => ({ createSSE: (url: string) => new FakeConn(url) }))

const { post, get } = vi.hoisted(() => ({ post: vi.fn(), get: vi.fn() }))
vi.mock('@/services/apiProxy', () => ({ api: { post: (...a: any[]) => post(...a), get: (...a: any[]) => get(...a) } }))
vi.mock('element-plus', () => ({ ElMessage: { success: vi.fn(), warning: vi.fn(), error: vi.fn(), info: vi.fn() } }))

import { ElMessage } from 'element-plus'
import { summarizePushStep, useChainExecution } from '../useChainExecution'

const PUSH_SUMMARY = {
  written: 0, unchanged: 131, kept: 0, skipped: 126, note_sections: 0,
  top_skip_reasons: [{ reason: '附注尚未生成「八、9 其他应收款」章节', count: 80 }],
}

beforeEach(() => {
  FakeConn.all = []
  post.mockReset().mockResolvedValue({ execution_id: 'exec-1', status: 'running', steps: {} })
  get.mockReset()
  for (const k of ['success', 'warning', 'error', 'info'] as const) vi.mocked(ElMessage[k]).mockClear()
})
afterEach(() => { vi.useRealTimers() })

describe('公式推送步', () => {
  it('步骤列表含「公式推送」且排在生成附注之后', () => {
    const keys = useChainExecution(ref('p1')).stepStates.value.map((s) => s.key)
    expect(keys).toEqual(['recalc_tb', 'generate_workpapers', 'generate_reports', 'generate_notes', 'push_formulas'])
  })

  it('摘要写明未变化、跳过数与最主要的跳过原因', () => {
    const text = summarizePushStep(PUSH_SUMMARY)
    expect(text).toContain('写入 0 项')
    expect(text).toContain('未变化 131 项')
    expect(text).toContain('跳过 126 项')
    expect(text).toContain('附注尚未生成「八、9 其他应收款」章节（80 项）')
    expect(summarizePushStep(null)).toBe('')
  })

  it('链路结束时按推送步结果单独提示', async () => {
    const c = useChainExecution(ref('p1'))
    await c.executeFullChain(2025)
    FakeConn.all[0].msg!({ step: 'push_formulas', status: 'completed', summary: PUSH_SUMMARY }, 'step_completed')
    FakeConn.all[0].msg!({ results: { push_formulas: { summary: PUSH_SUMMARY } } }, 'chain_completed')
    const [arg] = vi.mocked(ElMessage.info).mock.calls.at(-1)!
    expect(String((arg as any).message)).toContain('公式推送：写入 0 项，未变化 131 项')
  })
})

describe('SSE 断开后的轮询', () => {
  it('链路仍在跑时持续轮询、保持执行中，直到拿到终态', async () => {
    vi.useFakeTimers()
    get
      .mockResolvedValueOnce([])  // 执行记录还没落库
      .mockResolvedValueOnce([{ id: 'exec-1', status: 'running' }])
      .mockResolvedValueOnce([{ id: 'exec-1', status: 'completed', steps: { push_formulas: { status: 'completed', summary: PUSH_SUMMARY } } }])
    const c = useChainExecution(ref('p1'))
    await c.executeFullChain(2025)
    FakeConn.all[0].err!(new Error('断开'))

    await vi.advanceTimersByTimeAsync(2000)   // 第一次查：没落库
    expect(c.executing.value).toBe(true)
    await vi.advanceTimersByTimeAsync(3000)   // 第二次查：running
    expect(c.executing.value).toBe(true)
    await vi.advanceTimersByTimeAsync(3000)   // 第三次查：completed
    expect(c.executing.value).toBe(false)
    expect(get).toHaveBeenCalledTimes(3)
    expect(c.stepStates.value.find((s) => s.key === 'push_formulas')?.status).toBe('completed')
  })

  it('组件卸载（cleanup）后不再继续轮询', async () => {
    vi.useFakeTimers()
    get.mockResolvedValue([{ id: 'exec-1', status: 'running' }])
    const c = useChainExecution(ref('p1'))
    await c.executeFullChain(2025)
    FakeConn.all[0].err!(new Error('断开'))
    await vi.advanceTimersByTimeAsync(2000)
    const calls = get.mock.calls.length
    c.cleanup()
    await vi.advanceTimersByTimeAsync(30000)
    expect(get.mock.calls.length).toBe(calls)
  })
})

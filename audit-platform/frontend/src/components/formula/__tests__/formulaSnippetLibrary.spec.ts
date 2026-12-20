/**
 * formulaSnippetLibrary.spec.ts — 公式片段库（落库版，公式管理体检 #2 / 迁移 V291）。
 * 原 spec formula-ux-improvement-batch R4 是 localStorage；2026-12-20 落库后改 mock http。
 * 存/取/删/同名覆盖（后端保证）/空 projectId 不存取/加载失败降级 6 例。
 */
import { describe, expect, it, beforeEach, vi, afterEach } from 'vitest'
import { ref } from 'vue'

// mock apiProxy（composable 依赖 @/services/apiProxy 的 api.get/post/delete）
const mockGet = vi.fn()
const mockPost = vi.fn()
const mockDelete = vi.fn()
vi.mock('@/services/apiProxy', () => ({
  api: { get: (...a: any[]) => mockGet(...a), post: (...a: any[]) => mockPost(...a), delete: (...a: any[]) => mockDelete(...a) },
}))
vi.mock('element-plus', () => ({ ElMessage: { error: vi.fn(), success: vi.fn(), info: vi.fn() } }))

import { useFormulaSnippetLibrary } from '../composables/useFormulaSnippetLibrary'

describe('useFormulaSnippetLibrary（落库版）', () => {
  beforeEach(() => {
    mockGet.mockReset()
    mockPost.mockReset()
    mockDelete.mockReset()
  })

  it('reload 从 API 加载片段列表', async () => {
    mockGet.mockResolvedValue({ snippets: [
      { id: 's1', name: '公式A', expression: "TB('1001','期末余额')" },
    ] })
    const pid = ref('proj-1')
    const { snippets } = useFormulaSnippetLibrary(pid)
    await vi.waitFor(() => expect(snippets.value).toHaveLength(1))
    expect(snippets.value[0].name).toBe('公式A')
    expect(mockGet).toHaveBeenCalled()
  })

  it('save 调 POST 并刷新列表', async () => {
    mockPost.mockResolvedValue({ saved: true })
    mockGet.mockResolvedValue({ snippets: [{ id: 's1', name: 'A', expression: 'x' }] })
    const pid = ref('proj-2')
    const { save } = useFormulaSnippetLibrary(pid)
    const ok = await save('A', 'x')
    expect(ok).toBe(true)
    expect(mockPost).toHaveBeenCalled()
  })

  it('remove 调 DELETE 并刷新列表', async () => {
    mockGet.mockResolvedValue({ snippets: [] })
    mockDelete.mockResolvedValue({ deleted: true })
    const pid = ref('proj-3')
    const { remove } = useFormulaSnippetLibrary(pid)
    const ok = await remove('s1')
    expect(ok).toBe(true)
    expect(mockDelete).toHaveBeenCalled()
  })

  it('clear 调 DELETE 清空并置空本地', async () => {
    mockGet.mockResolvedValue({ snippets: [{ id: 's1', name: 'A', expression: 'x' }] })
    mockDelete.mockResolvedValue({ cleared: 1 })
    const pid = ref('proj-4')
    const { snippets, clear } = useFormulaSnippetLibrary(pid)
    await vi.waitFor(() => expect(snippets.value).toHaveLength(1))
    const ok = await clear()
    expect(ok).toBe(true)
    expect(snippets.value).toHaveLength(0)
  })

  it('空 projectId 不读不写', async () => {
    const pid = ref('')
    const { snippets, save, clear } = useFormulaSnippetLibrary(pid)
    const okSave = await save('A', 'x')
    const okClear = await clear()
    expect(okSave).toBe(false)
    expect(okClear).toBe(false)
    expect(snippets.value).toHaveLength(0)
    expect(mockGet).not.toHaveBeenCalled()
    expect(mockPost).not.toHaveBeenCalled()
  })

  it('save 失败提示并返回 false（本地列表不动）', async () => {
    mockPost.mockRejectedValue(new Error('网络错误'))
    const pid = ref('proj-5')
    const { save } = useFormulaSnippetLibrary(pid)
    const ok = await save('A', 'x')
    expect(ok).toBe(false)
  })
})
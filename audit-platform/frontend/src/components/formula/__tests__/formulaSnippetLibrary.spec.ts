/**
 * formulaSnippetLibrary.spec.ts — 公式片段库（spec formula-ux-improvement-batch R4）。
 * 存/取/删/同名覆盖/空 projectId 不存取 5 例。
 */
import { describe, expect, it, beforeEach, vi } from 'vitest'
import { ref } from 'vue'
import { useFormulaSnippetLibrary } from '../composables/useFormulaSnippetLibrary'

// 简易内存 localStorage mock
function createMockStorage() {
  const store: Record<string, string> = {}
  return {
    getItem: vi.fn((key: string) => store[key] ?? null),
    setItem: vi.fn((key: string, val: string) => { store[key] = val }),
    removeItem: vi.fn((key: string) => { delete store[key] }),
    clear: vi.fn(() => { Object.keys(store).forEach(k => delete store[k]) }),
    _store: store,
  }
}

describe('useFormulaSnippetLibrary', () => {
  let storage: ReturnType<typeof createMockStorage>

  beforeEach(() => {
    storage = createMockStorage()
    vi.stubGlobal('window', { localStorage: storage })
    vi.stubGlobal('crypto', { randomUUID: () => 'test-uuid-' + Math.random().toString(36).slice(2, 8) })
  })

  it('save 写入 localStorage 并可读回', () => {
    const pid = ref('proj-1')
    const { snippets, save } = useFormulaSnippetLibrary(pid)
    save('公式A', "TB('1001','期末余额')")
    expect(snippets.value).toHaveLength(1)
    expect(snippets.value[0].name).toBe('公式A')
    expect(snippets.value[0].expression).toBe("TB('1001','期末余额')")
    // localStorage 里也有
    const raw = storage._store['gt-formula-snippets:proj-1']
    expect(raw).toBeTruthy()
    const parsed = JSON.parse(raw)
    expect(parsed).toHaveLength(1)
  })

  it('remove 删除片段', () => {
    const pid = ref('proj-2')
    const { snippets, save, remove } = useFormulaSnippetLibrary(pid)
    save('A', 'expr1')
    save('B', 'expr2')
    expect(snippets.value).toHaveLength(2)
    remove(snippets.value[0].id)
    expect(snippets.value).toHaveLength(1)
    expect(snippets.value[0].name).toBe('B')
  })

  it('clear 清空全部片段', () => {
    const pid = ref('proj-3')
    const { snippets, save, clear } = useFormulaSnippetLibrary(pid)
    save('A', 'x')
    save('B', 'y')
    clear()
    expect(snippets.value).toHaveLength(0)
  })

  it('save 同名覆盖（按 name）', () => {
    const pid = ref('proj-4')
    const { snippets, save } = useFormulaSnippetLibrary(pid)
    save('同名', '旧表达式')
    save('同名', '新表达式')
    expect(snippets.value).toHaveLength(1)
    expect(snippets.value[0].expression).toBe('新表达式')
  })

  it('空 projectId 不存取', () => {
    const pid = ref('')
    const { snippets, save, clear } = useFormulaSnippetLibrary(pid)
    save('A', 'expr')
    expect(snippets.value).toHaveLength(0)
    // 不应往 storage 写
    expect(storage.setItem).not.toHaveBeenCalled()
  })
})
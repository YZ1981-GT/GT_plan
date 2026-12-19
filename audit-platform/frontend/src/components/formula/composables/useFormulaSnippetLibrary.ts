/**
 * useFormulaSnippetLibrary.ts — 公式片段库（spec formula-ux-improvement-batch R4 / D4）。
 *
 * 纯前端 localStorage 存储，key = `gt-formula-snippets:{projectId}`，项目级隔离。
 * 同名（name）保存时覆盖；projectId 为空一律不读不写；localStorage 不可用时静默降级。
 */
import { ref, watch, type Ref } from 'vue'

export interface FormulaSnippet {
  id: string
  name: string
  expression: string
  createdAt: number
}

const KEY_PREFIX = 'gt-formula-snippets:'

function storageKey(projectId: string): string {
  return `${KEY_PREFIX}${projectId}`
}

function loadRaw(key: string): FormulaSnippet[] {
  try {
    const raw = window.localStorage.getItem(key)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed : []
  } catch {
    return []
  }
}

function persistRaw(key: string, list: FormulaSnippet[]): void {
  try {
    window.localStorage.setItem(key, JSON.stringify(list))
  } catch {
    // localStorage 不可用（隐私模式 / 配额）：静默降级，不抛
  }
}

function newId(): string {
  try {
    return `snip-${crypto.randomUUID()}`
  } catch {
    return `snip-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
  }
}

export function useFormulaSnippetLibrary(projectId: Ref<string> | string) {
  const pid = ref(typeof projectId === 'string' ? projectId : projectId.value)
  if (typeof projectId !== 'string') watch(projectId, (v) => { pid.value = v || '' })

  const snippets = ref<FormulaSnippet[]>([])

  function reload() {
    snippets.value = pid.value ? loadRaw(storageKey(pid.value)) : []
  }
  reload()
  if (typeof projectId !== 'string') watch(pid, reload)

  function save(name: string, expression: string): void {
    if (!pid.value) return
    const key = storageKey(pid.value)
    const list = loadRaw(key)
    const trimmed = name.trim()
    const existing = list.find((s) => s.name === trimmed)
    if (existing) {
      existing.expression = expression
      existing.createdAt = Date.now()
    } else {
      list.push({ id: newId(), name: trimmed, expression, createdAt: Date.now() })
    }
    persistRaw(key, list)
    snippets.value = list
  }

  function remove(id: string): void {
    if (!pid.value) return
    const key = storageKey(pid.value)
    const list = loadRaw(key).filter((s) => s.id !== id)
    persistRaw(key, list)
    snippets.value = list
  }

  function clear(): void {
    if (!pid.value) return
    persistRaw(storageKey(pid.value), [])
    snippets.value = []
  }

  return { snippets, save, remove, clear }
}
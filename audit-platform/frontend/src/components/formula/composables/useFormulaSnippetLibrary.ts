/**
 * useFormulaSnippetLibrary.ts — 公式片段库（落库版）。
 *
 * 演进：原 spec formula-ux-improvement-batch R4/D4 是纯前端 localStorage
 * （key=`gt-formula-snippets:{projectId}`）；公式管理体检 #2（2026-12-20）落库为
 * 项目级 + 用户级持久化（迁移 V291，端点 `/api/formula/snippets/{projectId}`）。
 * 落库后换浏览器/清缓存不丢、跨设备同步。
 *
 * 对外接口保持兼容：``snippets`` ref + ``save`` / ``remove`` / ``clear``。
 * 区别：save/remove/clear 现为异步（返回 Promise），调用方需 await；
 * projectId 为空时不读不写（与旧版一致）。API 失败时 ElMessage 提示、本地 ref 不动。
 */
import { ref, watch, type Ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/services/apiProxy'
import { formulaSnippets } from '@/services/apiPaths/formula'

export interface FormulaSnippet {
  id: string
  name: string
  expression: string
  createdAt?: number
  updatedAt?: number
}

export function useFormulaSnippetLibrary(projectId: Ref<string> | string) {
  const pid = ref(typeof projectId === 'string' ? projectId : projectId.value)
  if (typeof projectId !== 'string') watch(projectId, (v) => { pid.value = v || '' })

  const snippets = ref<FormulaSnippet[]>([])
  const loading = ref(false)

  async function reload() {
    if (!pid.value) {
      snippets.value = []
      return
    }
    loading.value = true
    try {
      const res = await api.get(formulaSnippets.list(pid.value)) as any
      const list = res?.snippets ?? []
      snippets.value = Array.isArray(list) ? list : []
    } catch {
      // 加载失败不阻塞编辑器：片段下拉空着即可，保存/删除失败再提示
      snippets.value = []
    } finally {
      loading.value = false
    }
  }
  reload()
  if (typeof projectId !== 'string') watch(pid, reload)

  /** 保存片段（同名覆盖由后端保证）；成功后刷新本地列表。失败提示并返回 false。 */
  async function save(name: string, expression: string): Promise<boolean> {
    if (!pid.value) return false
    const trimmed = name.trim()
    if (!trimmed) return false
    try {
      await api.post(formulaSnippets.save(pid.value), { name: trimmed, expression })
      await reload()
      return true
    } catch (e: any) {
      ElMessage.error(`片段保存失败：${e?.message || '未知原因'}`)
      return false
    }
  }

  /** 删除本人某片段；成功后刷新本地列表。 */
  async function remove(id: string): Promise<boolean> {
    if (!pid.value) return false
    try {
      await api.delete(formulaSnippets.remove(pid.value, id))
      await reload()
      return true
    } catch (e: any) {
      ElMessage.error(`片段删除失败：${e?.message || '未知原因'}`)
      return false
    }
  }

  /** 清空本人在本项目的全部片段；成功后清空本地列表。 */
  async function clear(): Promise<boolean> {
    if (!pid.value) return false
    try {
      await api.delete(formulaSnippets.clear(pid.value))
      snippets.value = []
      return true
    } catch (e: any) {
      ElMessage.error(`片段清空失败：${e?.message || '未知原因'}`)
      return false
    }
  }

  return { snippets, loading, save, remove, clear, reload }
}
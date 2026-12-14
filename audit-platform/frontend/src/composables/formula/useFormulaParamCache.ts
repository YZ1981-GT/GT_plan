/**
 * 公式参数值补全——动态数据缓存（科目列表 / 底稿编码列表）。
 * spec: formula-input-param-completion · Task 2
 */
import { fetchTrialBalanceRows } from '@/services/trialBalanceRows'
import api from '@/services/apiProxy'
import type { CandidateItem } from './formulaParamCandidates'

/** 按 projectId 缓存的科目列表 */
const accountCache = new Map<string, CandidateItem[]>()

/** 正在加载的请求（防并发重复） */
const pendingRequests = new Map<string, Promise<CandidateItem[]>>()

/**
 * 获取项目的科目代码列表（带缓存）。
 * 从 GET /api/projects/{id}/trial-balance 提取 standard_account_code + account_name。
 */
export async function loadAccountCodes(projectId: string): Promise<CandidateItem[]> {
  if (!projectId) return []

  // 命中缓存
  const cached = accountCache.get(projectId)
  if (cached) return cached

  // 防并发重复请求
  const pending = pendingRequests.get(projectId)
  if (pending) return pending

  const promise = (async () => {
    try {
      // 年度省略 ⇒ 后端按项目审计年度取（原先不带年度恒 422、候选为空）
      const { rows } = await fetchTrialBalanceRows(projectId)
      const items: CandidateItem[] = rows
        .filter((r) => r.standard_account_code)
        .map((r) => ({
          value: r.standard_account_code,
          label: `${r.standard_account_code} - ${r.account_name || ''}`.trim(),
        }))
      // 去重（同科目可能多行）
      const seen = new Set<string>()
      const unique = items.filter(it => {
        if (seen.has(it.value)) return false
        seen.add(it.value)
        return true
      })
      accountCache.set(projectId, unique)
      return unique
    } catch {
      return []
    } finally {
      pendingRequests.delete(projectId)
    }
  })()

  pendingRequests.set(projectId, promise)
  return promise
}

/** 清除缓存（项目切换时调用） */
export function clearParamCache(projectId?: string) {
  if (projectId) {
    accountCache.delete(projectId)
  } else {
    accountCache.clear()
  }
}


// ── P1-5：附注章节编号补全缓存 ──────────────────────────────────────────────

const noteSectionCache = new Map<string, CandidateItem[]>()
const noteSectionPending = new Map<string, Promise<CandidateItem[]>>()

/**
 * 获取项目的附注章节编号列表（带缓存）。
 * 从 GET /api/disclosure-notes/{projectId}/{year} 提取 note_section + section_title。
 * year 从项目 store 或调用参数取；缓存按 projectId 粒度。
 */
export async function loadNoteSections(projectId: string, year?: number): Promise<CandidateItem[]> {
  if (!projectId) return []

  const cached = noteSectionCache.get(projectId)
  if (cached) return cached

  const pending = noteSectionPending.get(projectId)
  if (pending) return pending

  const promise = (async () => {
    try {
      // year 未传时不取数（附注目录 API 必须要年度，猜今年可能取到错误数据）
      if (!year) return []
      const y = year
      const res = await api.get(`/api/disclosure-notes/${projectId}/${y}`)
      const notes = Array.isArray(res) ? res : (res?.items || res?.notes || [])
      const items: CandidateItem[] = notes
        .filter((n: any) => n.note_section)
        .map((n: any) => ({
          value: n.note_section,
          label: `${n.note_section} ${n.section_title || ''}`.trim(),
        }))
      // 去重
      const seen = new Set<string>()
      const unique = items.filter(it => {
        if (seen.has(it.value)) return false
        seen.add(it.value)
        return true
      })
      noteSectionCache.set(projectId, unique)
      return unique
    } catch {
      return []
    } finally {
      noteSectionPending.delete(projectId)
    }
  })()

  noteSectionPending.set(projectId, promise)
  return promise
}

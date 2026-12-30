/**
 * useB50FormData — B50 重大错报风险评估 数据加载/debounce保存/即时保存/tab数据视图
 *
 * Spec: .kiro/specs/b50-risk-assessment/
 * Task: 2.1
 *
 * 职责：
 * - 从 GET /api/workpapers/:wpId/checklist-responses 加载已有数据（B50- 前缀）
 * - debounce 2s 文本字段保存 / 风险等级变更立即保存
 * - 组件卸载时 flush 未保存数据（onScopeDispose）
 * - 保存 via PUT /api/workpapers/:wpId/checklist-responses
 * - 按 item_id 前缀分发到 4 个 tab 计算属性
 */
import { ref, computed, onScopeDispose, type Ref, type ComputedRef } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/services/apiProxy'
import { useStagedPrefill } from '../sync/stagedPrefill'

// ─── Types ───────────────────────────────────────────────────────────────────

export interface ChecklistItem {
  item_id: string
  conclusion: string | null
  remark: string | null
  wp_ref: string | null
}

/** 单个 checklist response 数据 */
export type ChecklistResponse = ChecklistItem

/** Tab 1 数据视图：B50-T1- 前缀 */
export interface Tab1State {
  items: Map<string, ChecklistResponse>
}

/** Tab 2 数据视图：B50-T2- 前缀 */
export interface Tab2State {
  items: Map<string, ChecklistResponse>
}

/** Tab 3 数据视图：B50-T3- 前缀 */
export interface Tab3State {
  items: Map<string, ChecklistResponse>
}

/** Tab 4 数据视图：B50-T4- + B50-rebuttal- + B50-approval- + B50-amend- 前缀 */
export interface Tab4State {
  items: Map<string, ChecklistResponse>
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useB50FormData(
  wpId: Ref<string>,
  projectId?: Ref<string | undefined>,
  /**
   * 只读判定（含已审批）。传了才登记「带入未保存」提示：宿主打开时不论只读都会暂存预置默认值，
   * 不知道只读就补存，只读查看者切在线编辑时会写库。
   */
  isReadonly?: () => boolean,
) {
  const allResponses = ref<Map<string, ChecklistResponse>>(new Map())
  const loading = ref(false)
  const saving = ref(false)
  /** 保存成功次数：宿主据此建版本快照（只看 saving 由真变假会把失败的保存也算上） */
  const savedCount = ref(0)

  let saveTimer: ReturnType<typeof setTimeout> | null = null
  let pendingSave = false
  /**
   * 打开时算出来、还没存的值（预置科目默认循环、现铸身份的科目清单）：只放内存，
   * 第一次用户写时并进同一批保存（spec page-4xx-and-open-without-write R2.2）。
   */
  const staged = new Map<string, ChecklistItem>()
  /** 标题栏提示「有带入数据未保存」，点「保存带入的数据」或切在线编辑前只存暂存值（R4.4） */
  const presetStaged = isReadonly
    ? useStagedPrefill({ wpId: () => wpId.value, label: 'B50 风险矩阵', flush: saveStagedOnly })
    : null

  // ─── Load ────────────────────────────────────────────────────────────────

  async function loadAll(): Promise<void> {
    if (!wpId.value) return
    loading.value = true
    try {
      const res = await api.get(`/api/workpapers/${wpId.value}/checklist-responses`)
      const responses: any[] = Array.isArray(res) ? res : (res?.data ?? [])
      const map = new Map<string, ChecklistResponse>()
      for (const r of responses) {
        if (r.item_id?.startsWith('B50-')) {
          map.set(r.item_id, {
            item_id: r.item_id,
            conclusion: r.conclusion ?? null,
            remark: r.remark ?? null,
            wp_ref: r.wp_ref ?? null,
          })
        }
      }
      allResponses.value = map
    } catch {
      ElMessage.warning('数据加载失败，可手动填写')
    } finally {
      loading.value = false
    }
  }

  // ─── Save ────────────────────────────────────────────────────────────────

  /** 暂存打开时算出的值：写进内存供页面显示，不发请求。 */
  function stage(items: ChecklistItem[]): void {
    for (const item of items) {
      staged.set(item.item_id, item)
      allResponses.value.set(item.item_id, { ...item })
    }
    if (items.length > 0 && !isReadonly?.()) presetStaged?.mark()
  }

  /** 只存暂存值（不动防抖：防抖到点整表保存照常）；只读不写；没存上抛错，提示条保留 */
  async function saveStagedOnly(): Promise<void> {
    if (isReadonly?.() || staged.size === 0) return
    if (!(await doSave([]))) throw new Error('保存失败')
  }

  /** 保存（暂存值一并带上）；成功（或没有可存的）返回 true，失败已提示、返回 false */
  async function doSave(items: ChecklistItem[]): Promise<boolean> {
    if (items.length === 0 && staged.size === 0) return true
    if (!wpId.value) return false
    // 暂存值先并进来；同一条目以本次用户写为准
    const stagedIds = [...staged.keys()]
    const batch = new Map<string, ChecklistItem>(staged)
    for (const item of items) batch.set(item.item_id, item)
    saving.value = true
    try {
      await api.put(`/api/workpapers/${wpId.value}/checklist-responses`, {
        // 原先写成底稿 id：门禁按底稿反查出真实项目后判跨项目，所有保存都 404。没有项目 id 时不传，由后端反查
        project_id: projectId?.value || undefined,
        items: [...batch.values()].map((item) => ({
          item_id: item.item_id,
          conclusion: item.conclusion || null,
          remark: item.remark || null,
          wp_ref: item.wp_ref || null,
        })),
      })
      savedCount.value += 1
      for (const id of stagedIds) staged.delete(id)
      if (staged.size === 0) presetStaged?.clear()
      return true
    } catch (err: any) {
      const msg = err?.message || ''
      if (msg !== 'canceled' && err?.code !== 'ERR_CANCELED') {
        ElMessage.error('保存失败')
      }
      return false
    } finally {
      saving.value = false
    }
  }

  /** 立即保存指定 items（风险等级变更、签字操作用） */
  async function saveImmediate(items: ChecklistItem[]): Promise<void> {
    // 取消 pending debounce，避免重复保存
    if (saveTimer) {
      clearTimeout(saveTimer)
      saveTimer = null
    }
    pendingSave = false
    await doSave(items)
  }

  /** debounce 2000ms 文本字段保存 */
  function saveDebouncedText(item: ChecklistItem): void {
    // 更新到 allResponses
    allResponses.value.set(item.item_id, { ...item })
    pendingSave = true

    if (saveTimer) clearTimeout(saveTimer)
    saveTimer = setTimeout(() => {
      saveTimer = null
      pendingSave = false
      // 保存全部 B50 数据
      const items = Array.from(allResponses.value.values())
      doSave(items)
    }, 2000)
  }

  /** flush 未保存数据（组件卸载时调用） */
  function flushPendingSave(): void {
    if (saveTimer) {
      clearTimeout(saveTimer)
      saveTimer = null
    }
    if (pendingSave) {
      pendingSave = false
      const items = Array.from(allResponses.value.values())
      doSave(items)
    }
  }

  // ─── Tab 数据视图 ────────────────────────────────────────────────────────

  const tab1Data: ComputedRef<Tab1State> = computed(() => {
    const items = new Map<string, ChecklistResponse>()
    for (const [key, val] of allResponses.value) {
      if (key.startsWith('B50-T1-')) {
        items.set(key, val)
      }
    }
    return { items }
  })

  const tab2Data: ComputedRef<Tab2State> = computed(() => {
    const items = new Map<string, ChecklistResponse>()
    for (const [key, val] of allResponses.value) {
      if (key.startsWith('B50-T2-')) {
        items.set(key, val)
      }
    }
    return { items }
  })

  const tab3Data: ComputedRef<Tab3State> = computed(() => {
    const items = new Map<string, ChecklistResponse>()
    for (const [key, val] of allResponses.value) {
      if (key.startsWith('B50-T3-')) {
        items.set(key, val)
      }
    }
    return { items }
  })

  const tab4Data: ComputedRef<Tab4State> = computed(() => {
    const items = new Map<string, ChecklistResponse>()
    for (const [key, val] of allResponses.value) {
      if (
        key.startsWith('B50-T4-') ||
        key.startsWith('B50-rebuttal-') ||
        key.startsWith('B50-approval-') ||
        key.startsWith('B50-amend-')
      ) {
        items.set(key, val)
      }
    }
    return { items }
  })

  // ─── Helper 方法 ─────────────────────────────────────────────────────────

  /** 获取单个字段 */
  function getField(itemId: string): ChecklistResponse {
    return allResponses.value.get(itemId) || { item_id: itemId, conclusion: null, remark: null, wp_ref: null }
  }

  /** 设置字段 + 立即保存（风险等级变更、签字操作） */
  function setFieldImmediate(itemId: string, data: Partial<Omit<ChecklistResponse, 'item_id'>>): void {
    const existing = allResponses.value.get(itemId) || { item_id: itemId, conclusion: null, remark: null, wp_ref: null }
    const updated: ChecklistResponse = {
      ...existing,
      ...(data.conclusion !== undefined ? { conclusion: data.conclusion } : {}),
      ...(data.remark !== undefined ? { remark: data.remark } : {}),
      ...(data.wp_ref !== undefined ? { wp_ref: data.wp_ref } : {}),
    }
    allResponses.value.set(itemId, updated)
    saveImmediate([updated])
  }

  // ─── Lifecycle ───────────────────────────────────────────────────────────

  onScopeDispose(() => {
    flushPendingSave()
  })

  return {
    // 响应式数据
    allResponses,
    loading,
    saving,
    savedCount,
    // 方法
    loadAll,
    saveImmediate,
    saveDebouncedText,
    flushPendingSave,
    stage,
    // Tab 数据视图
    tab1Data,
    tab2Data,
    tab3Data,
    tab4Data,
    // Helper
    getField,
    setFieldImmediate,
  }
}

export default useB50FormData

/**
 * useB22AFormData — B22A 内部控制了解程序表 数据加载/debounce保存/即时保存/tab数据视图/续审加载
 *
 * Spec: .kiro/specs/b22a-control-matrix/
 * Task: 2.1
 *
 * 职责：
 * - 从 GET /api/workpapers/:wpId/checklist-responses 加载已有数据（B22A- 前缀）
 * - debounce 2s 文本字段保存 / Conclusion/Element_Score 变更立即保存
 * - 组件卸载时 flush 未保存数据（onScopeDispose）
 * - 保存 via PUT /api/workpapers/:wpId/checklist-responses
 * - 按 item_id 前缀分发到 6 个 tab 计算属性
 * - 续审加载：从上年 wp_id 加载历史 B22A-* 数据作为初始值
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

/** Tab 数据视图（通用） */
export interface TabState {
  items: Map<string, ChecklistResponse>
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useB22AFormData(wpId: Ref<string>) {
  const allResponses = ref<Map<string, ChecklistResponse>>(new Map())
  const loading = ref(false)
  const saving = ref(false)
  /** 保存成功次数：宿主据此建版本快照（只看 saving 由真变假会把失败的保存也算上） */
  const savedCount = ref(0)

  let saveTimer: ReturnType<typeof setTimeout> | null = null
  let pendingSave = false

  // ─── Load ────────────────────────────────────────────────────────────────

  async function loadAll(): Promise<void> {
    if (!wpId.value) return
    loading.value = true
    try {
      const res = await api.get(`/api/workpapers/${wpId.value}/checklist-responses`)
      const responses: any[] = Array.isArray(res) ? res : (res?.data ?? [])
      const map = new Map<string, ChecklistResponse>()
      for (const r of responses) {
        if (r.item_id?.startsWith('B22A-')) {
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

  // ─── Prior Year Load ─────────────────────────────────────────────────────

  async function loadPriorYear(priorWpId: string): Promise<void> {
    if (!priorWpId) return
    try {
      const res = await api.get(`/api/workpapers/${priorWpId}/checklist-responses`)
      const responses: any[] = Array.isArray(res) ? res : (res?.data ?? [])
      for (const r of responses) {
        if (r.item_id?.startsWith('B22A-')) {
          // Only fill empty items — do not overwrite existing edits
          if (!allResponses.value.has(r.item_id)) {
            allResponses.value.set(r.item_id, {
              item_id: r.item_id,
              conclusion: r.conclusion ?? null,
              remark: r.remark ?? null,
              wp_ref: r.wp_ref ?? null,
            })
          }
        }
      }
    } catch {
      ElMessage.warning('上年数据加载失败，不影响当前底稿使用')
    }
  }

  // ─── Save ────────────────────────────────────────────────────────────────

  /** 保存；成功（或没有可存的）返回 true，失败已提示、返回 false */
  async function doSave(items: ChecklistItem[]): Promise<boolean> {
    if (items.length === 0) return true
    if (!wpId.value) return false
    saving.value = true
    try {
      // 注意：不要传 project_id（wpId 不是 project_id，传错会触发 422 project_mismatch）。
      // 省略后端会从 wp_id 反查真实 project_id。
      await api.put(`/api/workpapers/${wpId.value}/checklist-responses`, {
        items: items.map((item) => ({
          item_id: item.item_id,
          conclusion: item.conclusion || null,
          remark: item.remark || null,
          wp_ref: item.wp_ref || null,
        })),
      })
      savedCount.value += 1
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

  /**
   * 打开时生成、还没保存的条目（旧 IT 数据迁移结果等）。只写 Map 并登记，
   * 本底稿第一次用户写时一起保存（spec page-4xx-and-open-without-write R2）。
   * 只在可编辑时产生（宿主打开时 `!isReadonly` 才迁移；签字复核本身是一次立即保存，会先带走暂存）。
   */
  const staged = new Map<string, ChecklistItem>()
  /** 标题栏提示「有带入数据未保存」，点「保存带入的数据」或切在线编辑前只存暂存条目（R4.4） */
  const migrationStaged = useStagedPrefill({
    wpId: () => wpId.value,
    label: 'B22A 控制矩阵',
    flush: saveStagedOnly,
  })
  function stage(items: ChecklistItem[]): void {
    for (const it of items) {
      allResponses.value.set(it.item_id, { ...it })
      staged.set(it.item_id, it)
    }
    if (items.length > 0) migrationStaged.mark()
  }
  /** 暂存已随保存带走（整表保存 / 取出） */
  function dropStaged(): void {
    staged.clear()
    migrationStaged.clear()
  }
  /** 取出暂存条目（取 Map 当前值），排除本次已带上的 */
  function takeStaged(exclude: Set<string>): ChecklistItem[] {
    const out: ChecklistItem[] = []
    for (const id of staged.keys()) {
      if (exclude.has(id)) continue
      const cur = allResponses.value.get(id)
      if (cur) out.push(cur)
    }
    dropStaged()
    return out
  }
  /** 只存暂存条目（不动防抖：防抖到点整表保存照常）；没存上就放回并抛错，提示条保留 */
  async function saveStagedOnly(): Promise<void> {
    const items = takeStaged(new Set())
    if (await doSave(items)) return
    for (const it of items) staged.set(it.item_id, it)
    migrationStaged.mark()
    throw new Error('保存失败')
  }

  /** 立即保存指定 items（Conclusion/Element_Score 变更、签字操作用） */
  async function saveImmediate(items: ChecklistItem[]): Promise<void> {
    if (saveTimer) {
      clearTimeout(saveTimer)
      saveTimer = null
    }
    pendingSave = false
    await doSave([...takeStaged(new Set(items.map((it) => it.item_id))), ...items])
  }

  /** debounce 2000ms 文本字段保存（整份 Map 保存，暂存条目随之落库） */
  function saveDebouncedText(item: ChecklistItem): void {
    allResponses.value.set(item.item_id, { ...item })
    pendingSave = true

    if (saveTimer) clearTimeout(saveTimer)
    saveTimer = setTimeout(() => {
      saveTimer = null
      pendingSave = false
      dropStaged()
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
      dropStaged()
      const items = Array.from(allResponses.value.values())
      doSave(items)
    }
  }

  // ─── Tab 数据视图 ────────────────────────────────────────────────────────

  const tab1Data: ComputedRef<TabState> = computed(() => {
    const items = new Map<string, ChecklistResponse>()
    for (const [key, val] of allResponses.value) {
      if (key.startsWith('B22A-T1-')) {
        items.set(key, val)
      }
    }
    return { items }
  })

  const tab2Data: ComputedRef<TabState> = computed(() => {
    const items = new Map<string, ChecklistResponse>()
    for (const [key, val] of allResponses.value) {
      if (key.startsWith('B22A-T2-')) {
        items.set(key, val)
      }
    }
    return { items }
  })

  const tab3Data: ComputedRef<TabState> = computed(() => {
    const items = new Map<string, ChecklistResponse>()
    for (const [key, val] of allResponses.value) {
      if (key.startsWith('B22A-T3-')) {
        items.set(key, val)
      }
    }
    return { items }
  })

  const tab4Data: ComputedRef<TabState> = computed(() => {
    const items = new Map<string, ChecklistResponse>()
    for (const [key, val] of allResponses.value) {
      if (key.startsWith('B22A-T4-')) {
        items.set(key, val)
      }
    }
    return { items }
  })

  const tab5Data: ComputedRef<TabState> = computed(() => {
    const items = new Map<string, ChecklistResponse>()
    for (const [key, val] of allResponses.value) {
      if (key.startsWith('B22A-T5-')) {
        items.set(key, val)
      }
    }
    return { items }
  })

  const summaryData: ComputedRef<TabState> = computed(() => {
    const items = new Map<string, ChecklistResponse>()
    for (const [key, val] of allResponses.value) {
      if (
        key.startsWith('B22A-SUM-') ||
        key.startsWith('B22A-review-') ||
        key.startsWith('B22A-amend-')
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

  /** 设置字段 + 立即保存（Conclusion/Element_Score 变更、签字操作） */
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
    loadPriorYear,
    saveImmediate,
    saveDebouncedText,
    stage,
    flushPendingSave,
    // Tab 数据视图
    tab1Data,
    tab2Data,
    tab3Data,
    tab4Data,
    tab5Data,
    summaryData,
    // Helper
    getField,
    setFieldImmediate,
  }
}

export default useB22AFormData

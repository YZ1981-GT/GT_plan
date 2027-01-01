/**
 * useI5FormData — I5 其他非流动资产底稿数据加载/保存/selfLoad/writebackTB
 *
 * Spec: .kiro/specs/i5-other-noncurrent-assets/
 * Task: 3.1
 * Requirements: 1.9, 1.10, 2.5
 *
 * 职责：
 * - allResponses Map 加载 + saveImmediate + debouncedSave(2s) + saveBatch
 * - TB 回写走审定表显式发布门（科目来自本项目报表取数口径）
 * - selfLoad逻辑（render-config?force_component_type=i5-other-noncurrent-assets）
 * - projectContext加载（含business_category/applicable_standards）
 * - TB自动取数 unadjusted_amount → 审定表未审数（报表取数口径科目，取不到时不猜码）
 * - setTbValues → 从render策略seed或TB手动设置未审数
 */
import { fetchTrialBalanceRows, tbSumUnder, type TrialBalanceRow } from '@/services/trialBalanceRows'
import { ref, onScopeDispose, type Ref } from 'vue'
import { ElMessage } from 'element-plus'
import http from '@/utils/http'
import { api } from '@/services/apiProxy'
import { iCycleQueryCodes, pickITbSourceCodes } from './iCycleAccountScope'

// ─── Types ───────────────────────────────────────────────────────────────────

export interface ChecklistItem {
  item_id: string
  conclusion: string | null
  remark: string | null
}

export interface ProjectContext {
  business_category?: string
  applicable_standards?: string[]
}

/** 字段名沿用旧契约；值是本项目报表取数口径里「其他非流动资产」的科目合计。 */
export interface TbUnadjusted {
  otherNoncurrent1911: number
}

// ─── Constants ───────────────────────────────────────────────────────────────

const DEBOUNCE_MS = 2000

/** TB 数据（bundle 子组件契约；字段名沿用旧契约，不代表科目码为 1911）。 */
export interface I5TbData {
  unadjusted1911: number
  audited1911: number
  priorAudited1911: number
}

export interface UseI5FormDataOptions {
  /** GtWpRenderer 透传 htmlData 时优先使用 */
  htmlData?: Ref<any>
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useI5FormData(
  wpId: Ref<string>,
  projectId: Ref<string>,
  options?: UseI5FormDataOptions,
) {
  // ─── Reactive state ────────────────────────────────────────────────────────
  const isLoading = ref(false)
  const allResponses = ref<Map<string, ChecklistItem>>(new Map())
  const projectContext = ref<ProjectContext>({})
  const tbUnadjusted = ref<TbUnadjusted>({ otherNoncurrent1911: 0 })
  const tbData = ref<I5TbData>({ unadjusted1911: 0, audited1911: 0, priorAudited1911: 0 })
  const renderMeta = ref<Record<string, any>>({})

  // Per-item debounce timers
  const _debounceTimers = new Map<string, ReturnType<typeof setTimeout>>()
  const _pendingItems = new Set<string>()

  // ─── getValue / setValue ────────────────────────────────────────────────────

  /** 从 allResponses Map 中获取指定 item 的 remark 值 */
  function getValue(itemId: string): any {
    const item = allResponses.value.get(itemId)
    if (!item) return undefined
    // 尝试 JSON 解析，失败则返回原始字符串
    const raw = item.remark ?? item.conclusion
    if (raw == null) return undefined
    try {
      return JSON.parse(raw)
    } catch {
      return raw
    }
  }

  /** 设置 allResponses Map 中的值，并触发 debouncedSave */
  function setValue(itemId: string, value: any): void {
    const strVal = value != null ? (typeof value === 'string' ? value : JSON.stringify(value)) : null
    const existing = allResponses.value.get(itemId)
    const updated: ChecklistItem = {
      item_id: itemId,
      conclusion: existing?.conclusion ?? null,
      remark: strVal,
    }
    allResponses.value.set(itemId, updated)
    debouncedSave(itemId, updated)
  }

  // ─── Save: core ────────────────────────────────────────────────────────────

  async function _doSave(items: ChecklistItem[]): Promise<boolean> {
    if (!wpId.value || items.length === 0) return true
    try {
      await http.put(`/api/workpapers/${wpId.value}/checklist-responses`, {
        project_id: projectId.value,
        items: items.map((item) => ({
          item_id: item.item_id,
          conclusion: item.conclusion || null,
          remark: item.remark || null,
        })),
      })
      return true
    } catch (err: any) {
      const msg = err?.message || ''
      if (msg !== 'canceled' && err?.code !== 'ERR_CANCELED') {
        ElMessage.error('保存失败，数据已保留在本地，请稍后重试')
      }
      return false
    }
  }

  // ─── saveImmediate ─────────────────────────────────────────────────────────

  /**
   * 立即保存指定 item（结论/状态/选择类字段触发）。
   * 乐观更新：先更新本地 Map，保存失败不回滚（保留本地数据）。
   */
  async function saveImmediate(itemId: string, value: any): Promise<void> {
    // 取消已有 debounce
    const timer = _debounceTimers.get(itemId)
    if (timer) {
      clearTimeout(timer)
      _debounceTimers.delete(itemId)
    }
    _pendingItems.delete(itemId)

    const strVal = value != null ? (typeof value === 'string' ? value : JSON.stringify(value)) : null
    const existing = allResponses.value.get(itemId)
    const updated: ChecklistItem = {
      item_id: itemId,
      conclusion: existing?.conclusion ?? null,
      remark: strVal,
    }
    allResponses.value.set(itemId, updated)
    await _doSave([updated])
  }

  // ─── debouncedSave (2s) ────────────────────────────────────────────────────

  /**
   * debounce 2s 保存，per-item 独立计时器。
   * 输入变更后 debounce 2秒自动保存。
   */
  function debouncedSave(itemId: string, data: ChecklistItem): void {
    allResponses.value.set(itemId, data)
    _pendingItems.add(itemId)

    const prev = _debounceTimers.get(itemId)
    if (prev) clearTimeout(prev)

    _debounceTimers.set(itemId, setTimeout(() => {
      _debounceTimers.delete(itemId)
      _pendingItems.delete(itemId)
      void _doSave([data])
    }, DEBOUNCE_MS))
  }

  // ─── saveBatch (原子性批量保存) ────────────────────────────────────────────

  /**
   * 批量原子性保存多个 item。
   * 用于跨字段同时变更场景（如审定表回写多行）。
   */
  async function saveBatch(items: { itemId: string; value: any }[]): Promise<void> {
    const checklistItems: ChecklistItem[] = items.map(({ itemId, value }) => {
      const strVal = value != null ? (typeof value === 'string' ? value : JSON.stringify(value)) : null
      const existing = allResponses.value.get(itemId)
      const updated: ChecklistItem = {
        item_id: itemId,
        conclusion: existing?.conclusion ?? null,
        remark: strVal,
      }
      // 乐观更新本地 Map
      allResponses.value.set(itemId, updated)
      // 取消已有 debounce
      const timer = _debounceTimers.get(itemId)
      if (timer) {
        clearTimeout(timer)
        _debounceTimers.delete(itemId)
      }
      _pendingItems.delete(itemId)
      return updated
    })

    await _doSave(checklistItems)
  }

  // ─── setTbValues（外部设置TB值，render策略seed回读） ────────────────────────

  /**
   * 外部手动设置 TB 未审数（从 render 策略 seed 或组件 watch 调用）。
   * 当 render 策略后端已查 tb_balance 并放入 html_data.tb_values 时，
   * 组件初始化后调用此方法设置本地 state，不再重复请求 TB 端点。
   */
  function setTbValues(values: Partial<TbUnadjusted>): void {
    if (values.otherNoncurrent1911 != null) {
      tbUnadjusted.value.otherNoncurrent1911 = values.otherNoncurrent1911
    }
  }

  // 注：原 writebackTrialBalance（PUT /api/projects/.../trial-balance/writeback，科目 1911）为零消费死代码，已移除；
  // TB 回写走显式发布门 publish-to-tb（活路径在 useI5Adjudication.writeback，M9/task13 改造）。
  // spec: tb-writeback-explicit-publish-gate Task 17

  // ─── selfLoad（render-config + checklist_responses） ────────────────────────

  /**
   * 从 render-config 加载 allResponses 数据。
   * 当 htmlData prop 为 null 时（bundle内嵌场景）自行调用。
   * 404 静默处理（_silent:true）。
   */
  function _applyTbFromList(list: readonly TrialBalanceRow[], codes: readonly string[]): void {
    const unadjusted = tbSumUnder(list, codes, 'unadjusted_amount') ?? 0
    const audited = tbSumUnder(list, codes, 'audited_amount') ?? 0
    // 资产负债类上年审定数 = 本年期初余额（端点没有 prior_* 字段，原先上年数恒 0）
    const prior = tbSumUnder(list, codes, 'opening_balance') ?? 0
    tbData.value = { unadjusted1911: unadjusted, audited1911: audited, priorAudited1911: prior }
    tbUnadjusted.value = { otherNoncurrent1911: unadjusted }
  }

  function _sheetHtmlValue(data: any, key: string): unknown {
    for (const sheet of Array.isArray(data?.sheets) ? data.sheets : []) {
      const value = sheet?.html_data?.[key]
      if (value != null) return value
    }
    return undefined
  }

  function _projectMappedCodes(): string[] {
    const source = pickITbSourceCodes(renderMeta.value) ?? pickITbSourceCodes(options?.htmlData?.value)
    return source ? iCycleQueryCodes(source, 'I5') : []
  }

  /** 合并一个 responses 对象（{item_id: {...}}）到目标 Map —— 与 H 类宿主同款 */
  function _mergeResponses(map: Map<string, ChecklistItem>, src: any): void {
    if (!src || typeof src !== 'object') return
    for (const [k, v] of Object.entries(src)) map.set(k, (v && typeof v === 'object' && !Array.isArray(v)) ? { item_id: k, ...v } as ChecklistItem : { item_id: k, remark: v } as ChecklistItem)
  }

  async function selfLoad(force = false): Promise<void> {
    if (!wpId.value) {
      isLoading.value = false
      return
    }
    isLoading.value = true
    try {
      const html = force ? null : options?.htmlData?.value
      if (html) {
        // 🔴 后端 render 把数据放在 responses_snapshot，allResponses 可能为空；
        //    先合并 allResponses 再合并 responses_snapshot（后写胜出，与 H 类同款）。
        const map = new Map<string, ChecklistItem>()
        _mergeResponses(map, html.allResponses)
        _mergeResponses(map, html.responses_snapshot)
        if (map.size > 0) allResponses.value = map
        renderMeta.value = html
      } else {
        const res = await http.get(`/api/workpapers/${wpId.value}/render-config`, {
          params: { force_component_type: 'i5-other-noncurrent-assets' },
          _silent: true,
        } as any)
        const data = res.data?.data || res.data
        const meta = data?.html_data ?? data ?? {}
        renderMeta.value = {
          ...meta,
          tb_values: meta?.tb_values ?? _sheetHtmlValue(data, 'tb_values'),
          tb_source_codes: meta?.tb_source_codes ?? _sheetHtmlValue(data, 'tb_source_codes'),
        }
        const map = new Map<string, ChecklistItem>()
        if (data?.sheets && Array.isArray(data.sheets)) {
          for (const sheet of data.sheets) {
            _mergeResponses(map, sheet.html_data?.allResponses)
            _mergeResponses(map, sheet.html_data?.responses_snapshot)
          }
        }
        allResponses.value = map
      }
      await Promise.all([_loadProjectContext(), _loadTbData()])
    } catch {
      // selfLoad 404 静默处理
    } finally {
      isLoading.value = false
    }
  }

  // ─── loadData（兼容别名，供子组件调用） ─────────────────────────────────────

  /** selfLoad 别名，统一接口命名 */
  async function loadData(): Promise<void> {
    return selfLoad()
  }

  // ─── projectContext 加载 ───────────────────────────────────────────────────

  /**
   * 加载项目上下文：business_category / applicable_standards
   * 用于附注显示判断（上市/国企）。
   */
  async function _loadProjectContext(): Promise<void> {
    if (!projectId.value) return
    try {
      const res = await api.get(`/api/projects/${projectId.value}`, {
        _silent: true,
      } as any)
      const data = res?.data ?? res
      projectContext.value = {
        business_category: data?.business_category ?? undefined,
        applicable_standards: data?.applicable_standards ?? undefined,
      }
    } catch {
      // 静默失败，projectContext 保持空
    }
  }

  // ─── TB自动取数 unadjusted_amount ──────────────────────────────────────────

  /**
   * 按本项目报表取数口径的其他非流动资产科目取试算表未审 / 审定 / 期初数。
   *
   * 后端 render 的 `tb_values` 是同一映射口径的种子；试算表取数失败时才退回种子。
   * 项目没有映射科目时不查不存在的科目码，金额保持 0，来源面板负责说明「本项目无此科目」。
   */
  async function _loadTbData(): Promise<void> {
    if (!projectId.value) return

    const seeds = renderMeta.value?.tb_values ?? {}
    const seededUnadjusted = seeds.other_noncurrent_assets_unadjusted
    const seededAudited = seeds.other_noncurrent_assets_audited
    const applySeeds = (): boolean => {
      if (seededUnadjusted == null && seededAudited == null) return false
      const unadjusted = Number(seededUnadjusted) || 0
      tbData.value = {
        unadjusted1911: unadjusted,
        audited1911: Number(seededAudited) || 0,
        priorAudited1911: 0,
      }
      tbUnadjusted.value = { otherNoncurrent1911: unadjusted }
      return true
    }

    const codes = _projectMappedCodes()
    if (!codes.length) {
      if (!applySeeds()) {
        tbData.value = { unadjusted1911: 0, audited1911: 0, priorAudited1911: 0 }
        tbUnadjusted.value = { otherNoncurrent1911: 0 }
      }
      return
    }

    try {
      const { rows } = await fetchTrialBalanceRows(projectId.value, { accountPrefix: codes })
      _applyTbFromList(rows, codes)
    } catch {
      if (!applySeeds()) {
        tbData.value = { unadjusted1911: 0, audited1911: 0, priorAudited1911: 0 }
        tbUnadjusted.value = { otherNoncurrent1911: 0 }
      }
    }
  }

  /** @deprecated 使用 _loadTbData */
  async function _loadTbUnadjusted(): Promise<void> {
    await _loadTbData()
  }

  // ─── Flush (组件卸载时确保无数据丢失) ──────────────────────────────────────

  function _flushPending(): void {
    for (const timer of _debounceTimers.values()) {
      clearTimeout(timer)
    }
    _debounceTimers.clear()

    if (_pendingItems.size > 0) {
      const items: ChecklistItem[] = []
      for (const itemId of _pendingItems) {
        const resp = allResponses.value.get(itemId)
        if (resp) items.push(resp)
      }
      _pendingItems.clear()
      if (items.length > 0) {
        void _doSave(items)
      }
    }
  }

  // ─── Lifecycle ─────────────────────────────────────────────────────────────

  onScopeDispose(() => {
    _flushPending()
  })

  // ─── Return ────────────────────────────────────────────────────────────────

  return {
    // State
    isLoading,
    allResponses,
    projectContext,
    tbUnadjusted,
    tbData,
    renderMeta,
    // Accessors
    getValue,
    setValue,
    // Save actions
    saveImmediate,
    debouncedSave,
    saveBatch,
    // TB values setter
    setTbValues,
    // Load
    selfLoad,
    loadData,
  }
}

export default useI5FormData

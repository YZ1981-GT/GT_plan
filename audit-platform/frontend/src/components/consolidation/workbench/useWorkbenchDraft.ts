/**
 * 明细对应工作台草稿（spec consol-note-mapping-workbench 任务 9）：载入、撤销、表 / 行对应操作、草稿 CAS 保存、确认。
 * 所有改动先进前端草稿；「保存草稿」落库为草稿，「确认映射」才走后端闭合校验并生效。
 */
import { computed, ref, shallowRef } from 'vue'
import { ElMessage } from 'element-plus'
import {
  confirmWorkbench, loadWorkbench, saveWorkbenchDraft, suggestRowMappings,
  type WbAggOption, type WbDraftPayload, type WbScope, type WbTableMapping, type WorkbenchData,
} from '@/services/consolNoteWorkbenchApi'
import {
  assignRows, buildLinks, clearRows, CrossTableError, floatRows, ignoreRows, pendingRowCount, removeTableMapping,
  replaceRowsForPairs, setTableMapping, type DraftState, type SourceRowRef,
} from './workbenchModel'

const UNDO_LIMIT = 50

export function errorMessage(err: unknown, fallback: string): string {
  const detail = (err as any)?.response?.data?.detail ?? (err as any)?.detail
  if (detail && typeof detail === 'object' && detail.message) return String(detail.message)
  if (typeof detail === 'string') return detail
  return fallback
}

export function useWorkbenchDraft(projectId: () => string, baseScope: () => WbScope, sectionId: () => string = () => '') {
  const data = shallowRef<WorkbenchData | null>(null)
  /** 打开时可只给章节号，科目由后端换算并回带；之后的调用都用回带的科目 */
  const scope = (): WbScope => ({ ...baseScope(), consol_parent: data.value?.consol_parent || baseScope().consol_parent })
  const state = ref<DraftState>({ tables: [], rows: [] })
  const undoStack = ref<DraftState[]>([])
  const draftVersion = ref<number | null>(null)
  const dirty = ref(false)
  const loading = ref(false)
  const saving = ref(false)
  const templateId = ref<string | null>(null)
  /** 表粒度汇总选项（三档规则 spec 任务 3/4）：草稿载入回带、保存/确认原样带回；不撤销（改动即存） */
  const aggOptions = ref<Record<string, WbAggOption>>({})
  const links = computed(() => buildLinks(state.value))
  const pending = computed(() => (data.value ? pendingRowCount(data.value, state.value) : 0))

  async function load(opts: { useDraft?: boolean; template?: string | null } = {}) {
    loading.value = true
    const loadScope = baseScope()
    try {
      if (opts.template !== undefined) templateId.value = opts.template
      const res = await loadWorkbench(projectId(), loadScope, templateId.value, sectionId())
      data.value = res
      draftVersion.value = res.draft?.version ?? null
      const fromDraft = opts.useDraft !== false && res.draft
      // unmatched 预设条目（后端逐表匹配不遗漏的展示性条目）不是草稿对应 ⇒ 不进草稿状态；
      // 未匹配徽标由外壳从 data.table_mappings 读取，不依赖这里。
      const realTables = (list: WbTableMapping[]) => list.filter((t) => t.match_type !== 'unmatched')
      state.value = fromDraft
        ? { tables: realTables(res.draft!.payload.table_mappings ?? res.table_mappings), rows: res.draft!.payload.row_mappings ?? res.row_mappings }
        : { tables: realTables(res.table_mappings), rows: res.row_mappings }
      aggOptions.value = { ...res.confirmed_agg_options, ...(fromDraft ? fromDraft.payload.agg_options : {}) }
      undoStack.value = []
      dirty.value = false
    } catch (err) {
      ElMessage.error(errorMessage(err, '加载明细对应工作台失败'))
    } finally {
      loading.value = false
    }
  }

  function commit(next: DraftState) {
    if (next === state.value) return
    undoStack.value = [...undoStack.value.slice(-(UNDO_LIMIT - 1)), state.value]
    state.value = next
    dirty.value = true
  }

  function undo() {
    const prev = undoStack.value[undoStack.value.length - 1]
    if (!prev) return
    undoStack.value = undoStack.value.slice(0, -1)
    state.value = prev
    dirty.value = true
  }

  /** 改表对应后向后端要这一对的行建议（建议里已有模板 / 历史 / 精确匹配），替换该对的行对应。 */
  async function refreshRows(pairs: Array<[string, string]>) {
    const wanted = state.value.tables.filter((t) => pairs.some(([e, s]) => t.entity_node_key === e && t.consol_section_id === s))
    if (!wanted.length) return
    try {
      const res = await suggestRowMappings(projectId(), scope(), wanted, templateId.value)
      state.value = replaceRowsForPairs(state.value, pairs, res.row_mappings)
    } catch (err) {
      ElMessage.warning(errorMessage(err, '行对应建议获取失败，请手工对应'))
    }
  }

  async function linkTable(entity: string, sid: string, tableKey: string, ordinal: number, tableName = '') {
    const next = setTableMapping(state.value, entity, sid, tableKey, ordinal, tableName)
    if (next === state.value) return
    commit(next)
    await refreshRows([[entity, sid]])
  }

  function unlinkTable(entity: string, sid: string) {
    commit(removeTableMapping(state.value, entity, sid))
  }

  function guarded(fn: () => DraftState): boolean {
    try {
      commit(fn())
      return true
    } catch (err) {
      if (err instanceof CrossTableError) {
        ElMessage.warning(err.message)
        return false
      }
      throw err
    }
  }

  const linkRows = (refs: SourceRowRef[], sid: string, target: string) => guarded(() => assignRows(state.value, refs, sid, target))
  const float = (refs: SourceRowRef[], sid: string) => guarded(() => floatRows(state.value, refs, sid))
  const ignore = (refs: SourceRowRef[], sid: string) => guarded(() => ignoreRows(state.value, refs, sid))
  const clear = (refs: SourceRowRef[], sid: string) => guarded(() => clearRows(state.value, refs, sid))

  function payload(): WbDraftPayload {
    const base: WbDraftPayload = { table_mappings: state.value.tables, row_mappings: state.value.rows }
    return Object.keys(aggOptions.value).length ? { ...base, agg_options: aggOptions.value } : base
  }

  /** 改某张合并表的汇总选项（任务 4 的设置弹层调用）；置 undefined 删除该表条目。 */
  function setAggOption(consolSectionId: string, option: WbAggOption | undefined) {
    const next = { ...aggOptions.value }
    if (option) next[consolSectionId] = option
    else delete next[consolSectionId]
    aggOptions.value = next
    dirty.value = true
  }

  /** 草稿 CAS：版本对不上（他人改过）给中文提示，不覆盖。 */
  async function saveDraft(): Promise<boolean> {
    saving.value = true
    try {
      const res = await saveWorkbenchDraft(projectId(), scope(), payload(), draftVersion.value)
      draftVersion.value = res.version
      dirty.value = false
      ElMessage.success('草稿已保存')
      return true
    } catch (err) {
      ElMessage.error(errorMessage(err, '保存草稿失败'))
      return false
    } finally {
      saving.value = false
    }
  }

  async function confirm(apply: boolean) {
    saving.value = true
    const current = payload()
    const mapped = new Set(current.table_mappings.map((table) => table.consol_section_id))
    const agg_options = Object.fromEntries(Object.entries(current.agg_options || {}).filter(([sid]) => mapped.has(sid)))
    try {
      const res = await confirmWorkbench(projectId(), scope(), { ...current, agg_options }, apply)
      dirty.value = false
      draftVersion.value = null
      return res
    } catch (err) {
      const detail = (err as any)?.response?.data?.detail
      const problems = (detail?.detail?.problems || []) as Array<{ reason: string; entity_node_key?: string }>
      ElMessage.error({ message: [errorMessage(err, '确认失败'), ...problems.slice(0, 5).map((p) => p.reason)].join('；'),
        duration: 8000 })
      return null
    } finally {
      saving.value = false
    }
  }

  /** 导入结果放进草稿（可撤销）。 */
  function adoptImport(next: WbDraftPayload) {
    commit({ tables: next.table_mappings, rows: next.row_mappings })
  }

  return {
    data, state, links, pending, dirty, loading, saving, templateId, draftVersion, scope, aggOptions, setAggOption,
    canUndo: computed(() => undoStack.value.length > 0),
    load, undo, linkTable, unlinkTable, linkRows, float, ignore, clear, saveDraft, confirm, adoptImport, payload,
  }
}

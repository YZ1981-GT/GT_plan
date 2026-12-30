/**
 * useG2DisclosureListed — 应收利息附注披露（上市公司）
 *
 * 对齐 Excel「附注披露信息（上市公司）」+ note_template_listed §五、8：
 * ① 应收利息分类  ② 重要逾期利息  ③ 坏账准备计提情况（ECL 三阶段）
 * - 从 G2-1 / G2-2 自动取数；表③期末合计应与表①「减：坏账准备」勾稽
 * - Excel「详见 M1-1」→ 平台 wp:K1-1 + Note:五、8
 * - 发布 disclosure:note-text-updated；支持 sync-from-workpaper 写入附注模块
 */
import { ref, computed, watch, onMounted, onBeforeUnmount, getCurrentInstance, inject, type Ref } from 'vue'
import type { ChecklistResponse } from './useF1FormData'
import { G2_ACCOUNT_CODE } from './g2NoteSectionMap'
import { useStagedPrefill } from '@/components/workpaper/sync/stagedPrefill'
import { WorkpaperRuntimeContextKey } from './useWorkpaperScaffold'
import {
  buildDefaultClassRows,
  buildDefaultEclRows,
  classifyDetailAmounts,
  createEmptyOverdueRow,
  eclRowTotal,
  extractAdjAmounts,
  extractOverdueFromG26,
  overdueTotal,
  parseSoeDisclosure,
  recomputeClassDerived,
  recomputeEclClosing,
  serializeSoeDisclosure,
  type G2SoeClassRow,
  type G2SoeEclRow,
  type G2SoeOverdueRow,
} from './g2SoeDisclosureRows'
import type { G2SoeSyncSnapshot } from './g2DisclosureSyncPayload'
import { G2_ITEM_IDS } from './g2StorageContract'
import { roundCents } from '@/utils/decimal'

const ITEM_ROWS = 'G2-note-listed-rows'
const ITEM_NOTE = 'G2-note-listed-note'
/** 兼容旧 stub 文本持久化 */
const ITEM_NOTE_LEGACY = 'G2-disclosure-listed-text'
// 🔴 以下四个派生自单一真源 `g2StorageContract.G2_ITEM_IDS`（Task 13 / BP-10）
const ITEM_ADJ = G2_ITEM_IDS.G2_1_ROWS
const ITEM_ADJ_LEGACY = G2_ITEM_IDS.G2_1_ROWS_LEGACY
const ITEM_DETAIL = G2_ITEM_IDS.G2_2_DETAIL_ROWS
const ITEM_OVERDUE = G2_ITEM_IDS.G2_6_OVERDUE_ROWS

/**
 * @formula 取自 G2-1 审定表（原值/坏账/净值审定数）
 * @name 附注披露金额
 * @category 取数
 * @sheet 附注上市
 * @id g2-note.listed-disclosure
 * @order 10
 * @source 附注取审定数
 */
export function useG2DisclosureListed(opts: {
  allResponses: Ref<Map<string, ChecklistResponse>>
  debouncedSave: (itemId: string, data: Partial<ChecklistResponse>) => void
  isReadonly: Ref<boolean>
}) {
  const { allResponses, debouncedSave, isReadonly } = opts

  const classRows = ref<G2SoeClassRow[]>(buildDefaultClassRows())
  const overdueRows = ref<G2SoeOverdueRow[]>([])
  const eclRows = ref<G2SoeEclRow[]>(buildDefaultEclRows())
  const noteText = ref('')
  const adjudicatedAmount = ref<number | null>(null)
  const adjudicatedPrior = ref<number | null>(null)
  const lastSyncHint = ref('')

  /**
   * 打开页签时由 G2-1 / G2-2 灌进、还没保存的披露行（initFromResponses 只改内存）。登记在 stagedPrefill：
   * 标题栏提示「有带入数据未保存」，点「保存带入的数据」整表保存（spec page-4xx-and-open-without-write R4.4）。
   * 本组合式函数不收 wpId ⇒ 取 Runtime Boundary（GtWpRenderer）提供的底稿 id；离屏实例没有组件实例，不 inject。
   */
  const runtime = getCurrentInstance() ? inject(WorkpaperRuntimeContextKey, null) : null
  const staged = useStagedPrefill({
    wpId: () => runtime?.wpId.value,
    label: 'G2 附注（上市）',
    flush: () => persistRows(),
  })

  function rowsPayload(): string {
    return serializeSoeDisclosure({
      classRows: classRows.value,
      overdueRows: overdueRows.value,
      eclRows: eclRows.value,
    })
  }

  function persistRows() {
    if (isReadonly.value) return
    staged.clear()
    debouncedSave(ITEM_ROWS, { remark: rowsPayload() })
  }

  function loadPersisted() {
    const parsed = parseSoeDisclosure(allResponses.value.get(ITEM_ROWS)?.remark)
    if (parsed) {
      // 已存行覆盖了内存里的灌数 ⇒ 不再算暂存
      staged.clear()
      classRows.value = parsed.classRows
      overdueRows.value = parsed.overdueRows
      eclRows.value = parsed.eclRows
    }
    const note =
      allResponses.value.get(ITEM_NOTE)?.remark
      ?? allResponses.value.get(ITEM_NOTE_LEGACY)?.remark
    if (note != null) noteText.value = note
  }

  watch(
    () => allResponses.value.get(ITEM_ROWS)?.remark,
    () => loadPersisted(),
    { immediate: true },
  )
  watch(
    () => [
      allResponses.value.get(ITEM_NOTE)?.remark,
      allResponses.value.get(ITEM_NOTE_LEGACY)?.remark,
    ],
    () => {
      const note =
        allResponses.value.get(ITEM_NOTE)?.remark
        ?? allResponses.value.get(ITEM_NOTE_LEGACY)?.remark
      if (note != null && note !== noteText.value) noteText.value = note
    },
  )

  watch(noteText, (val) => {
    if (isReadonly.value) return
    debouncedSave(ITEM_NOTE, { remark: val })
    try {
      window.dispatchEvent(
        new CustomEvent('disclosure:note-text-updated', {
          detail: { accountCode: G2_ACCOUNT_CODE, section: 'listed', text: val },
        }),
      )
    } catch {
      /* silent */
    }
  })

  const classDisplayRows = computed(() => recomputeClassDerived(classRows.value))
  const eclDisplayRows = computed(() => recomputeEclClosing(eclRows.value))

  const overdueEndTotal = computed(() => overdueTotal(overdueRows.value))

  const eclClosingTotal = computed(() => {
    const closing = eclDisplayRows.value.find((r) => r.rowKey === 'closing')
    return closing ? eclRowTotal(closing) : 0
  })

  const classProvisionEnd = computed(() => {
    const row = classDisplayRows.value.find((r) => r.rowKey === 'provision')
    return Number(row?.endAmount) || 0
  })

  /** 表③期末坏账合计 vs 表①「减：坏账准备」 */
  const provisionTieOut = computed(() => {
    const a = classProvisionEnd.value
    const b = eclClosingTotal.value
    const diff = roundCents(a - b)
    return { classProvision: a, eclClosing: b, diff, matched: Math.abs(diff) < 0.01 }
  })

  function updateClassAmount(
    rowKey: string,
    field: 'endAmount' | 'priorAmount',
    value: number | null | undefined,
  ) {
    if (isReadonly.value) return
    const v = Number(value) || 0
    classRows.value = recomputeClassDerived(
      classRows.value.map((r) => (r.rowKey === rowKey && r.editable ? { ...r, [field]: v } : r)),
    )
    persistRows()
  }

  function updateEclAmount(
    rowKey: string,
    stage: 'stage1' | 'stage2' | 'stage3',
    value: number | null | undefined,
  ) {
    if (isReadonly.value) return
    const v = Number(value) || 0
    eclRows.value = recomputeEclClosing(
      eclRows.value.map((r) => (r.rowKey === rowKey && r.editable ? { ...r, [stage]: v } : r)),
    )
    persistRows()
  }

  function addOverdueRow() {
    if (isReadonly.value) return
    overdueRows.value = [...overdueRows.value, createEmptyOverdueRow()]
    persistRows()
  }

  function removeOverdueRow(id: string) {
    if (isReadonly.value) return
    overdueRows.value = overdueRows.value.filter((r) => r.id !== id)
    persistRows()
  }

  function updateOverdueField(
    id: string,
    field: keyof G2SoeOverdueRow,
    value: string | number,
  ) {
    if (isReadonly.value) return
    overdueRows.value = overdueRows.value.map((r) =>
      r.id === id ? { ...r, [field]: value } : r,
    )
    persistRows()
  }

  /** 从 G2-6 长期未收回灌入②重要逾期（默认覆盖） */
  function pullOverdueFromG26(replace = true): { pulled: number } {
    if (isReadonly.value) return { pulled: 0 }
    const pulled = extractOverdueFromG26(allResponses.value.get(ITEM_OVERDUE)?.remark)
    if (!pulled.length) return { pulled: 0 }
    if (replace || overdueRows.value.length === 0) {
      overdueRows.value = pulled
    } else {
      const existing = new Set(overdueRows.value.map((r) => r.borrower))
      overdueRows.value = [
        ...overdueRows.value,
        ...pulled.filter((r) => !existing.has(r.borrower)),
      ]
    }
    persistRows()
    return { pulled: pulled.length }
  }

  /** 从 G2-1 / G2-2 取数填充分类与坏账 */
  function refreshFromSources(force = false, persist = true) {
    if (isReadonly.value && !force) return
    const before = persist ? null : rowsPayload()
    const adjRaw =
      allResponses.value.get(ITEM_ADJ)?.remark
      ?? allResponses.value.get(ITEM_ADJ_LEGACY)?.remark
    const adj = extractAdjAmounts(adjRaw)
    adjudicatedAmount.value = adj.netEnd
    adjudicatedPrior.value = adj.netPrior

    const classified = classifyDetailAmounts(allResponses.value.get(ITEM_DETAIL)?.remark)
    const hasDetail = Object.values(classified).some((v) => v.endAmount !== 0)

    classRows.value = recomputeClassDerived(
      classRows.value.map((r) => {
        if (r.rowKey === 'provision') {
          return {
            ...r,
            endAmount: adj.provisionEnd,
            priorAmount: adj.provisionPrior,
            autoFilled: true,
          }
        }
        if (r.kind === 'data' && hasDetail) {
          const amt = classified[r.rowKey]
          if (!amt) return r
          return {
            ...r,
            endAmount: amt.endAmount,
            priorAmount: force || r.priorAmount === 0 ? amt.priorAmount : r.priorAmount,
            autoFilled: true,
          }
        }
        if (r.rowKey === 'other' && !hasDetail && (adj.grossEnd || adj.grossPrior)) {
          return {
            ...r,
            endAmount: adj.grossEnd,
            priorAmount: adj.grossPrior,
            autoFilled: true,
          }
        }
        return r
      }),
    )

    const eclEmpty = eclRows.value
      .filter((r) => r.editable)
      .every((r) => !r.stage1 && !r.stage2 && !r.stage3)
    if (eclEmpty && (adj.provisionEnd || adj.provisionPrior)) {
      eclRows.value = recomputeEclClosing(
        eclRows.value.map((r) => {
          if (r.rowKey === 'opening') {
            return { ...r, stage1: adj.provisionPrior, stage2: 0, stage3: 0 }
          }
          if (r.rowKey === 'provision' && adj.provisionEnd !== adj.provisionPrior) {
            const delta = adj.provisionEnd - adj.provisionPrior
            return {
              ...r,
              stage1: delta > 0 ? delta : 0,
              stage2: 0,
              stage3: 0,
            }
          }
          if (r.rowKey === 'reversal' && adj.provisionEnd < adj.provisionPrior) {
            return {
              ...r,
              stage1: adj.provisionPrior - adj.provisionEnd,
              stage2: 0,
              stage3: 0,
            }
          }
          return r
        }),
      )
    }

    lastSyncHint.value = new Date().toLocaleTimeString('zh-CN', { hour12: false })
    if (persist) persistRows()
    // 只改内存且确实改了行 ⇒ 登记暂存
    else if (rowsPayload() !== before) staged.mark()
  }

  function handleAdjudicated(e: Event): void {
    const d = (e as CustomEvent<{ accountCode: string; adjudicatedAmount?: number }>).detail
    if (d?.accountCode !== G2_ACCOUNT_CODE) return
    if (typeof d.adjudicatedAmount === 'number') {
      adjudicatedAmount.value = d.adjudicatedAmount
    }
    refreshFromSources(false)
  }

  function getSyncSnapshot(): G2SoeSyncSnapshot {
    return {
      classRows: classDisplayRows.value,
      overdueRows: overdueRows.value,
      eclRows: eclDisplayRows.value,
      auditNote: noteText.value,
    }
  }

  /** 首次进入的初始化（Tab 挂载与附注页离屏同步共用，spec note-pull-followup-closure R1）：若无持久化数据，尝试从审定/明细灌数 */
  function initFromResponses() {
    const hasRows = !!allResponses.value.get(ITEM_ROWS)?.remark
    // 打开即写库改为只改内存（spec page-4xx-and-open-without-write R2）：挂载初始化灌数不保存，随用户第一次编辑整块保存
    if (!hasRows) refreshFromSources(true, false)
  }

  // 离屏实例化（effectScope 里、没有组件实例）不挂生命周期钩子、不监听审定事件：初始化由离屏同步
  // 自己调 initFromResponses。组件内行为不变。
  if (getCurrentInstance()) {
    onMounted(() => {
      window.addEventListener('substantive:adjudicated', handleAdjudicated)
      initFromResponses()
    })
    onBeforeUnmount(() => {
      window.removeEventListener('substantive:adjudicated', handleAdjudicated)
    })
  }

  return {
    classRows,
    classDisplayRows,
    overdueRows,
    eclRows,
    eclDisplayRows,
    noteText,
    adjudicatedAmount,
    adjudicatedPrior,
    lastSyncHint,
    overdueEndTotal,
    eclClosingTotal,
    provisionTieOut,
    updateClassAmount,
    updateEclAmount,
    addOverdueRow,
    removeOverdueRow,
    updateOverdueField,
    pullOverdueFromG26,
    refreshFromSources,
    initFromResponses,
    getSyncSnapshot,
    eclRowTotal,
  }
}

/**
 * useK2Adjudication — K2-1 其他流动资产审定表 composable（**动态明细行**）
 *
 * 科目：其他流动资产（报表行 `BS-014` → `TB('1901','期末余额')`）。
 * 🔴 历史实现把科目写成 `1231`（那是应收款项坏账准备），且明细行**硬编码 8 行**
 * —— 详见 `k2AdjudicationRows.ts` 与后端 `_k2_other_current_assets.py` 的说明。
 *
 * 行模型：源模板「根据实际情况列示；不存在的项目请删除」→ 行清单持久化在
 * `K2-1-rows`，各列值仍在 `K2-1-{rowId}-{field}`。历史固定行按旧 rowKey 迁移，
 * 既有金额零丢失（`migrateLegacyFixedRows`）。
 *
 * 公式（`useK2FormulaEngine` 纯函数）：
 * - 资产类期末 = 期初 + 借方 − 贷方
 * - 审定数 = 未审 + AJE + RJE
 * - 合计 = Σ 全部动态行（不是 Σ 固定 8 行）
 * - 三角勾稽差额 = 期末 − (期初 + 借 − 贷)
 *
 * Spec: .kiro/specs/k2-four-table-extraction-and-dynamic-rows/ Task 3.2
 * Requirements: 2.1, 2.2, 2.3, 2.6, 2.7, 2.8
 */
import { ref, computed, watch, type Ref, type ComputedRef } from 'vue'
import {
  calcAuditedAmount,
  calcAssetEndBalance,
  calcTriangleReconciliation,
  calcSubtotal,
  calcChangeRate,
} from './useK2FormulaEngine'
import { K2_ADJ_ROWS_SPEC } from './k2AdjudicationRows'
import {
  appendManualRow,
  collectRowItemIds,
  deserializeRows,
  dropRow,
  findDuplicateLabel,
  labelKey,
  normalizeLabel,
  readNum,
  readRaw,
  readRowFieldWithFallback,
  renameRowLabel,
  resolveInitialRows,
  scanOrphanRowKeys,
  rowFieldItemId,
  rowsItemId,
  seedRowsFromPrefill,
  serializeRows,
  type DynamicAdjRow,
  type DynamicRowPrefillItem,
} from './shared/dynamicAdjudicationRows'
import { useStagedPrefill } from '@/components/workpaper/sync/stagedPrefill'

// ─── Types ───────────────────────────────────────────────────────────────────

export interface K2AdjRow {
  /** 行标识（动态行的 `rowId`；合计行为 `subtotal`） */
  rowKey: string
  label: string
  begin: number
  debit: number
  credit: number
  end: number
  unadjusted: number
  aje: number
  rje: number
  audited: number
  changeRate: number | null
  remark: string
  /** 行来源（合计行为 `undefined`） */
  source?: DynamicAdjRow['source']
}

export interface K2ReconciliationResult {
  diff: number
  isBalanced: boolean
}

/** 增删改的结果（供 UI 提示） */
export interface K2RowMutationResult {
  ok: boolean
  message?: string
  rowId?: string
}

/** 「从 K2-2 明细带入」结果 */
export interface K2PullFromDetailResult {
  /** 已写入未审数的行数 */
  filled: number
  /** 因审定表原无该项目而新建的行数 */
  created: number
  /** 明细表有该项目但金额为 0 且审定表无对应行 → 不建空行（宁缺勿造） */
  unmatched: string[]
}

const SPEC = K2_ADJ_ROWS_SPEC
const ROWS_ITEM_ID = rowsItemId(SPEC)

// ─── Composable ──────────────────────────────────────────────────────────────

export function useK2Adjudication(
  allResponses: Ref<Map<string, any>>,
  options?: {
    prefill?: Ref<DynamicRowPrefillItem[] | undefined>
    onSave?: (itemId: string, value: any) => void
    /** 删除行时清理该行全部字段键（未提供则只从本地 Map 移除） */
    onRemove?: (itemIds: string[]) => void
    /** 所属底稿（标题栏「有带入数据未保存」提示按它归属） */
    wpId?: Readonly<Ref<string>>
    /** 只读时「保存带入的数据」不写 */
    isReadonly?: Readonly<Ref<boolean>>
  },
) {
  // ─── State ─────────────────────────────────────────────────────────────────

  const auditNote = ref('')
  const auditConclusion = ref('')

  /** 动态行清单（唯一行集真源） */
  const rowDefs = ref<DynamicAdjRow[]>([])

  /** 🔴 孤儿但**有值**的 per-row 键（不自动删，交人工确认） */
  const orphanKeysWithValue = ref<string[]>([])

  // ─── 打开时的改动只进内存（随本页签第一次用户写一起保存） ─────────────────
  // 打开底稿 / 重新载入时的迁移与四表预填只写本地 Map；用户第一次真正改动时
  // `flushSeed()` 把它们补存。换了 Map（重新载入）时暂存随旧 Map 作废，由 watch 重放。

  /** 已写进本地 Map、还没保存的字段键 */
  const pendingSeedIds = new Set<string>()
  /** 行清单已改进本地 Map、还没保存 */
  let pendingRowDefs = false
  /** 暂存对应的那张 Map */
  let stagedMap: Map<string, any> | null = null
  /** 标题栏提示「有带入数据未保存」；点「保存带入的数据」或切在线编辑前走 flushSeed 补存（R4.4） */
  const staged = useStagedPrefill({
    wpId: () => options?.wpId?.value,
    label: 'K2 审定表',
    flush: () => { if (!options?.isReadonly?.value) flushSeed() },
  })

  // ─── 行清单加载 / 持久化 ───────────────────────────────────────────────────

  function writeRowDefs(stage: boolean): void {
    const payload = serializeRows(rowDefs.value)
    allResponses.value.set(ROWS_ITEM_ID, {
      item_id: ROWS_ITEM_ID,
      conclusion: null,
      remark: payload,
    })
    if (stage) {
      pendingRowDefs = true
      staged.mark()
      return
    }
    pendingRowDefs = false
    options?.onSave?.(ROWS_ITEM_ID, payload)
  }

  function persistRowDefs(): void {
    writeRowDefs(false)
  }

  /** 用户第一次写之前调用：把打开时只进了内存的改动补存（取 Map 里的当前值） */
  function flushSeed(): void {
    staged.clear()
    if (pendingRowDefs) persistRowDefs()
    if (pendingSeedIds.size === 0) return
    const ids = [...pendingSeedIds]
    pendingSeedIds.clear()
    for (const itemId of ids) {
      const remark = allResponses.value.get(itemId)?.remark
      if (remark !== undefined && remark !== null) options?.onSave?.(itemId, remark)
    }
  }

  /**
   * 加载行清单：持久化清单优先，其次迁移历史固定行（**只迁有数据的行**）。
   * 迁移结果只进内存，随第一次用户写保存（打开底稿不写库）。
   */
  function loadRowDefs(): void {
    if (allResponses.value !== stagedMap) {
      stagedMap = allResponses.value
      pendingSeedIds.clear()
      pendingRowDefs = false
      // 暂存随旧 Map 作废；新 Map 上的迁移 / 预填重放时再登记
      staged.clear()
    }
    const stored = deserializeRows(readRaw(allResponses.value, ROWS_ITEM_ID))
    if (stored.length > 0) {
      rowDefs.value = stored
      pruneOrphanRowKeys()
      return
    }
    const { rows, migrated } = resolveInitialRows(SPEC, allResponses.value)
    rowDefs.value = rows
    if (migrated) writeRowDefs(true)
    pruneOrphanRowKeys()
  }

  /**
   * 孤儿 per-row 键清理（KC-20）——「行已不在清单里，字段键却还留着」的残渣。
   *
   * 🔴 **只删值为空的**。孤儿但**有值**的键一律保留并记进 `orphanKeysWithValue`，
   * 由调用方提示人工确认 —— 静默删除有值的键是不可逆的数据丢失。
   *
   * 只从本地 Map 移除、不写库：这些键在库里本来就是空值，打开底稿时再写一遍空值
   * 不改变任何数据（还会让每次打开都产生写入）。
   *
   * 幂等：清完再调恒为空。
   */
  function pruneOrphanRowKeys(): void {
    const scan = scanOrphanRowKeys(SPEC, rowDefs.value, allResponses.value)
    orphanKeysWithValue.value = scan.retainedWithValue
    if (scan.prunable.length === 0) return
    for (const id of scan.prunable) allResponses.value.delete(id)
  }

  // ─── 四表库预填 / 刷新取数（宁缺勿造：无科目 → 不建行、不塞「其他」兜底行） ──

  /**
   * 「刷新取数」预演 —— 不写任何值，只回答「点下去会发生什么」。
   *
   * 供 UI 决定要不要弹覆盖确认框：四表库明细子科目新增时补行，
   * 已有的四表行金额有变化时才需要用户确认覆盖。
   */
  function previewSeedFromPrefill(): {
    createdCount: number
    changedCount: number
    total: number
  } {
    const pf = options?.prefill?.value
    if (!pf || pf.length === 0) return { createdCount: 0, changedCount: 0, total: 0 }
    const { rows, values, createdRowIds } = seedRowsFromPrefill(SPEC, pf, rowDefs.value, {
      opening: 'begin',
      closing: 'unadj',
    })
    const created = new Set(createdRowIds)
    let changed = 0
    for (const [itemId, value] of Object.entries(values)) {
      const rowId = rowIdOfItemId(rows, itemId)
      if (!rowId || created.has(rowId)) continue
      const current = readNum(allResponses.value, itemId)
      if (current !== 0 && current !== Number(value)) changed++
    }
    return { createdCount: created.size, changedCount: changed, total: pf.length }
  }

  /** 由字段 itemId 反查 rowId（`{prefix}-{rowId}-{field}`；rowId 自身含 `-`，故按清单反查） */
  function rowIdOfItemId(rows: readonly DynamicAdjRow[], itemId: string): string | null {
    for (const r of rows) {
      if (itemId.startsWith(`${SPEC.prefix}-${r.rowId}-`)) return r.rowId
    }
    return null
  }

  /**
   * 从四表库带入 / 刷新未审数。
   *
   * - **动态插行**：四表库出现新的明细子科目 → 自动补行（`source='tb'`）
   * - **改名不失联**：已有行按**科目码**优先匹配（`findRowForPrefill`），不重复建行
   * - **手工优先**：`overwrite=false`（默认，含自动 watch 触发）只补空值；
   *   `overwrite=true`（用户显式点「刷新」并确认）才覆盖，且**只覆盖 `source='tb'` 的行**，
   *   手工/历史行的已录值永不被冲掉
   * - `stage=true`（打开 / 重新载入时的自动 watch）：只写本地 Map，随第一次用户写保存
   */
  function seedFromPrefill(opts?: { overwrite?: boolean; stage?: boolean }): boolean {
    const pf = options?.prefill?.value
    if (!pf || pf.length === 0) return false
    const overwrite = !!opts?.overwrite
    const stage = !!opts?.stage
    if (!stage) flushSeed()
    const { rows, values, createdRowIds } = seedRowsFromPrefill(SPEC, pf, rowDefs.value, {
      opening: 'begin',
      closing: 'unadj',
    })
    const created = new Set(createdRowIds)
    const rowById = new Map(rows.map((r) => [r.rowId, r]))
    let touched = false

    // 行清单先落库（新增行 / 回填科目码），否则下面写值的行在 UI 上没有落点
    if (serializeRows(rows) !== serializeRows(rowDefs.value)) {
      rowDefs.value = rows
      writeRowDefs(stage)
      touched = true
    }

    for (const [itemId, value] of Object.entries(values)) {
      const rowId = rowIdOfItemId(rows, itemId)
      const current = readNum(allResponses.value, itemId)
      if (current !== 0) {
        const isTbRow = !!rowId && rowById.get(rowId)?.source === 'tb'
        const isNewRow = !!rowId && created.has(rowId)
        if (!(isNewRow || (overwrite && isTbRow))) continue
        if (current === Number(value)) continue
      }
      allResponses.value.set(itemId, { item_id: itemId, conclusion: null, remark: value })
      if (stage) {
        pendingSeedIds.add(itemId)
        staged.mark()
      } else options?.onSave?.(itemId, value)
      touched = true
    }
    return touched
  }

  // ─── Row Builder ───────────────────────────────────────────────────────────

  /**
   * @formula 未审数 + 账项调整(AJE) + 重分类调整(RJE)
   * @name 审定数
   * @category 计算
   * @sheet K2-1
   * @id k2-1.build-row
   * @order 30
   * @source （buildRow、calcAuditedAmount）
   *
   * @formula (本期审定 − 上期审定) ÷ |上期审定| × 100
   * @name 变动率
   * @category 计算
   * @sheet K2-1
   * @id k2-1.build-row-2
   * @order 70
   * @source （buildRow、calcChangeRate）
   */
  function buildRow(def: DynamicAdjRow): K2AdjRow {
    // 🔴 单源读（Task 9）：行对象顶层值优先、缺则回落 per-field item（需求 4.1 —— K2 与 D4-1
    //    共用同一套读实现）。K2 当前不写行对象金额，故实际全走 per-field 回落、行为不变；
    //    将来 K2 若接双向回写也自动继承正确的读侧优先级。
    const at = (field: string) =>
      readRowFieldWithFallback(def, allResponses.value, SPEC, field)
    const begin = at('begin')
    const debit = at('debit')
    const credit = at('credit')
    const unadjusted = at('unadj')
    const aje = at('aje')
    const rje = at('rje')
    const audited = calcAuditedAmount(unadjusted, aje, rje)
    return {
      rowKey: def.rowId,
      label: def.label,
      begin,
      debit,
      credit,
      end: calcAssetEndBalance(begin, debit, credit),
      unadjusted,
      aje,
      rje,
      audited,
      changeRate: calcChangeRate(audited, at('prior-audited')),
      remark: readRaw(allResponses.value, rowFieldItemId(SPEC, def.rowId, 'remark')),
      source: def.source,
    }
  }

  // ─── Computed Rows ─────────────────────────────────────────────────────────

  const rows: ComputedRef<K2AdjRow[]> = computed(() => rowDefs.value.map(buildRow))

  /**
   * 合计行 —— 覆盖**全部**动态行（Property 9）
   *
   * @formula Σ 全部动态明细行
   * @name 合计
   * @category 计算
   * @sheet K2-1
   * @id k2-1.subtotal-row
   * @order 50
   * @source 明细项目行按客户实际情况增删（源模板：不存在的项目请删除）（subtotalRow、calcSubtotal）
   */
  const subtotalRow: ComputedRef<K2AdjRow> = computed(() => {
    const r = rows.value
    const audited = calcSubtotal(r.map((x) => x.audited))
    const priorSum = calcSubtotal(
      rowDefs.value.map((d) =>
        readNum(allResponses.value, rowFieldItemId(SPEC, d.rowId, 'prior-audited')),
      ),
    )
    return {
      rowKey: 'subtotal',
      label: '合计',
      begin: calcSubtotal(r.map((x) => x.begin)),
      debit: calcSubtotal(r.map((x) => x.debit)),
      credit: calcSubtotal(r.map((x) => x.credit)),
      end: calcSubtotal(r.map((x) => x.end)),
      unadjusted: calcSubtotal(r.map((x) => x.unadjusted)),
      aje: calcSubtotal(r.map((x) => x.aje)),
      rje: calcSubtotal(r.map((x) => x.rje)),
      audited,
      changeRate: calcChangeRate(audited, priorSum),
      remark: '',
    }
  })

  // ─── Triangle Reconciliation ───────────────────────────────────────────────

  const reconciliation: ComputedRef<K2ReconciliationResult> = computed(() => {
    const st = subtotalRow.value
    const diff = calcTriangleReconciliation(st.begin, st.debit, st.credit, st.end)
    return { diff, isBalanced: Math.abs(diff) < 0.01 }
  })

  // ─── 单元格更新 ────────────────────────────────────────────────────────────

  function updateField(rowKey: string, field: string, value: number | string): void {
    const itemId = rowFieldItemId(SPEC, rowKey, field)
    allResponses.value.set(itemId, { item_id: itemId, conclusion: null, remark: String(value) })
    pendingSeedIds.delete(itemId)
    flushSeed()
    options?.onSave?.(itemId, String(value))
  }

  // ─── 动态行增 / 改名 / 删 ──────────────────────────────────────────────────

  /** 新增项目行（调用方负责先取到行名，如 `ElMessageBox.prompt`） */
  function addRow(label: string): K2RowMutationResult {
    const name = normalizeLabel(label)
    if (!name) return { ok: false, message: '项目名称不能为空' }
    const dup = findDuplicateLabel(rowDefs.value, name)
    if (dup) return { ok: false, message: `已存在同名项目行「${dup.label}」` }
    const { rows: next, row } = appendManualRow(rowDefs.value, name)
    rowDefs.value = next
    persistRowDefs()
    flushSeed()
    return { ok: true, rowId: row.rowId }
  }

  /** 行名改写（撞名拒绝；行名是附注/明细带入的匹配键，必须唯一） */
  function renameRow(rowId: string, label: string): K2RowMutationResult {
    const name = normalizeLabel(label)
    if (!name) return { ok: false, message: '项目名称不能为空' }
    const dup = findDuplicateLabel(rowDefs.value, name, rowId)
    if (dup) return { ok: false, message: `已存在同名项目行「${dup.label}」` }
    const before = rowDefs.value.find((r) => r.rowId === rowId)?.label
    if (before === name) return { ok: true, rowId }
    rowDefs.value = renameRowLabel(rowDefs.value, rowId, name)
    persistRowDefs()
    flushSeed()
    return { ok: true, rowId }
  }

  /** 删除行 + 清理该行全部字段键（其它行不受影响） */
  function removeRow(rowId: string): K2RowMutationResult {
    const { rows: next, removedItemIds } = dropRow(
      SPEC,
      rowDefs.value,
      allResponses.value,
      rowId,
    )
    if (next.length === rowDefs.value.length) return { ok: false, message: '该行不存在' }
    rowDefs.value = next
    // 被删行暂存的预填值不在 Map 里了，flushSeed 会跳过
    for (const id of removedItemIds) allResponses.value.delete(id)
    options?.onRemove?.(removedItemIds)
    persistRowDefs()
    flushSeed()
    return { ok: true, rowId }
  }

  /** 该行在 `allResponses` 中的全部字段键（供 UI 展示删除影响面） */
  function rowItemIds(rowId: string): string[] {
    return collectRowItemIds(SPEC, allResponses.value, rowId)
  }

  // ─── 从 K2-2 明细表带入（按**行名**聚合，不做模糊包含匹配） ─────────────────

  /**
   * 从 K2-2 明细表按项目名称聚合期末余额 → 写入审定表未审数。
   *
   * 与旧实现的差别：旧实现按「性质」模糊包含匹配固定行、匹配不上就丢弃；
   * 现在按**行名精确匹配**（规范化后），审定表没有该项目时**自动建行**
   * —— 明细表本就是动态行，审定表跟着它长才是「按实际情况列示」。
   *
   * @formula 按项目名称聚合 K2-2 期末余额 → 审定表未审数
   * @name 从 K2-2 明细带入
   * @category 取数
   * @sheet K2-1
   * @id k2-1.pull-from-detail
   * @order 60
   * @source 行名精确匹配，审定表无该项目时自动建行（pullFromDetail）
   */
  function pullFromDetail(): K2PullFromDetailResult {
    const raw = readRaw(allResponses.value, 'K2-2-rows')
    const out: K2PullFromDetailResult = { filled: 0, created: 0, unmatched: [] }
    if (!raw) return out
    let parsed: unknown
    try {
      parsed = JSON.parse(raw)
    } catch {
      return out
    }
    if (!Array.isArray(parsed) || parsed.length === 0) return out

    // 按项目名归集期末余额 —— 归集键用 `labelKey`（忽略空白差异），
    // 否则源模板式的「待摊费用」与「待 摊 费用」会被当两个项目、后者覆盖前者
    const byName = new Map<string, { label: string; amount: number }>()
    for (const item of parsed) {
      if (!item || typeof item !== 'object') continue
      const rec = item as Record<string, unknown>
      const name = normalizeLabel(rec.name as string)
      if (!name) continue
      const key = labelKey(name)
      const end = Number(rec.endBalance ?? 0)
      const prev = byName.get(key)
      byName.set(key, {
        label: prev?.label ?? name,
        amount: (prev?.amount ?? 0) + (Number.isFinite(end) ? end : 0),
      })
    }

    for (const { label: name, amount } of byName.values()) {
      let row = findDuplicateLabel(rowDefs.value, name)
      if (!row) {
        if (amount === 0) { out.unmatched.push(name); continue }
        const { rows: next, row: created } = appendManualRow(rowDefs.value, name)
        rowDefs.value = next
        row = created
        out.created++
      }
      updateField(row.rowId, 'unadj', amount)
      out.filled++
    }
    if (out.created > 0) persistRowDefs()
    return out
  }

  // ─── Audit Note / Conclusion ───────────────────────────────────────────────

  watch(
    () => allResponses.value.get(`${SPEC.prefix}-audit-note`)?.remark,
    (v) => { auditNote.value = v || '' },
    { immediate: true },
  )

  watch(
    () => allResponses.value.get(`${SPEC.prefix}-audit-conclusion`)?.remark,
    (v) => { auditConclusion.value = v || '' },
    { immediate: true },
  )

  // ─── Init ──────────────────────────────────────────────────────────────────

  watch(allResponses, () => loadRowDefs(), { immediate: true, deep: false })
  // 预填到达 / 重新载入（换了 Map，内存预填随旧 Map 作废）时放进内存，不写库
  watch([() => options?.prefill?.value, allResponses], () => seedFromPrefill({ stage: true }), { immediate: true })

  // ─── Return ────────────────────────────────────────────────────────────────

  return {
    rows,
    rowDefs,
    subtotalRow,
    reconciliation,
    auditNote,
    auditConclusion,
    updateField,
    addRow,
    renameRow,
    removeRow,
    rowItemIds,
    pullFromDetail,
    seedFromPrefill,
    previewSeedFromPrefill,
    flushSeed,
    loadRowDefs,
    orphanKeysWithValue,
    pruneOrphanRowKeys,
  }
}

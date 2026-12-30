/**
 * useK9Adjudication — K9-1 审定表逻辑（44行×14列，73公式，损益类！取发生额）
 *
 * Spec: .kiro/specs/k9-admin-expenses/
 * Task: 3.4
 * Requirements: 2.1-2.7, 7.1-7.4, 9.1-9.2
 *
 * 职责：
 * - 管理审定表行数据（按费用明细项目分行，44行）
 * - 每行: { projectName, unadjustedDebit, unadjustedCredit, unadjusted, aje, rje, audited, priorAmount, yoyChange }
 * - 使用 calcAuditedAmount / calcIncomeStatementOccurrence / calcSubtotal
 * - 合计行计算 + 与K9-2明细交叉验证
 * - TB回写（6602发生额！）+ 发布 'substantive:adjudicated' EventBus事件
 *
 * 科目：6602管理费用（**损益类！取发生额**）
 * ⚠️ 损益类！从tb_ledger取借方发生额累计，非tb_balance期末余额
 *
 * Item IDs: "K9-1-row-{idx}-{field}"
 */
import { ref, computed, watch, type Ref, type ComputedRef } from 'vue'
import { useStagedPrefill } from '@/components/workpaper/sync/stagedPrefill'
import { ElMessage, ElMessageBox } from 'element-plus'
import { eventBus } from '@/utils/eventBus'
import {
  parseNum,
  calcAuditedAmount,
  calcIncomeStatementOccurrence,
  calcSubtotal,
} from './useK9FormulaEngine'
import { K9_FEE_NATURES } from './k9FeeNatures'
import { newRowIdentity } from './shared/rowIdentity'

// ─── Types ───────────────────────────────────────────────────────────────────

export interface K9AdjRow {
  rowKey: string
  /** 费用项目名称 */
  projectName: string
  /** 本期借方发生（从tb_ledger取） */
  unadjustedDebit: number
  /** 本期贷方发生（红冲） */
  unadjustedCredit: number
  /** 本期未审数（净额：借方-贷方，公式列） */
  unadjusted: number
  /** AJE调整 */
  aje: number
  /** RJE重分类 */
  rje: number
  /** 审定数（公式：未审+AJE+RJE） */
  audited: number
  /** 上期审定数 */
  priorAmount: number
  /** 同比变动额（公式：审定-上期审定） */
  yoyChange: number
  /** 同比变动率（公式：变动额/|上期|） */
  yoyChangeRate: number | null
  /** 备注 */
  remark: string
  /** 可编辑标记 */
  isEditable: boolean
}

export interface K9AdjSubtotalRow {
  label: string
  unadjustedDebit: number
  unadjustedCredit: number
  unadjusted: number
  aje: number
  rje: number
  audited: number
  priorAmount: number
  yoyChange: number
  yoyChangeRate: number | null
}

export interface K9AdjPrefillRow {
  name: string
  unadjustedDebit: number
  unadjustedCredit: number
}

export interface UseK9AdjudicationParams {
  allResponses: Ref<Map<string, any>>
  projectId: Ref<string>
  wpId: Ref<string>
  isReadonly?: Ref<boolean>
  /** tb_balance 6602 明细子科目预填（无持久化行时据此建行，对齐 J1 审定表预填铁律） */
  prefill?: Ref<K9AdjPrefillRow[]>
  onSave?: (itemId: string, value: any) => void
}

// ─── Constants ───────────────────────────────────────────────────────────────

const ITEM_PREFIX = 'K9-1'
const ROWS_KEY = `${ITEM_PREFIX}-rows`
const ACCOUNT_CODE_6602 = '6602'

/** 默认费用明细项目 — 统一使用单一枚举源，与附注命名一致（精确匹配） */
const DEFAULT_PROJECTS = [...K9_FEE_NATURES]

// ─── Helpers ─────────────────────────────────────────────────────────────────

/**
 * @formula 同比变动额 ÷ |上期审定数|
 * @name 同比变动率
 * @category 计算
 * @sheet K9-1
 * @id k9-1.change-rate
 * @order 40
 * @source 上期为 0 返空（calcChangeRate）
 */
function calcChangeRate(current: number, prior: number): number | null {
  const pri = parseNum(prior)
  if (pri === 0) return null
  return (parseNum(current) - pri) / Math.abs(pri)
}

// ─── Composable ──────────────────────────────────────────────────────────────

/**
 * @formula 未审(净发生额) + AJE 账项调整 + RJE 重分类调整
 * @name 审定数
 * @category 计算
 * @sheet K9-1
 * @id k9-1.audited-amount
 * @order 20
 * @source 各费用项目审定金额（calcAuditedAmount）
 * @symbol calcAuditedAmount
 *
 * @formula 本期审定数 − 上期审定数
 * @name 同比变动额
 * @category 计算
 * @sheet K9-1
 * @id k9-1.yoy-change
 * @order 30
 * @source 审定表同比变动列
 * @symbol yoyChange
 *
 * @formula 无持久化行时按 6602 明细子科目建行(未审借/贷)
 * @name tb_balance明细预填
 * @category 取数
 * @sheet K9-1
 * @id k9-1.prefill
 * @order 60
 * @source 对齐应付职工薪酬审定表预填铁律：无持久化行时按 6602 明细子科目建行（未审借/贷）
 * @symbol prefill
 */
export function useK9Adjudication(params: UseK9AdjudicationParams) {
  const { allResponses, projectId, wpId, isReadonly, prefill, onSave } = params

  // ─── State ─────────────────────────────────────────────────────────────────

  const rows = ref<K9AdjRow[]>([])
  const auditNote = ref('')
  const auditConclusion = ref('')
  const isChanged = ref(false)
  /** 是否已从预填 seed 并落库一次（避免重复/循环 persist） */
  const hasSeededPrefill = ref(false)
  /** 打开时按预填建了行、还没保存过：第一次 _persist 时补存审定合计 */
  let seededUnsaved = false
  /** 标题栏提示「有带入数据未保存」；点「保存带入的数据」或切在线编辑前走 _persist 补存（R4.4） */
  const staged = useStagedPrefill({
    wpId: () => wpId.value,
    label: 'K9 审定表',
    flush: () => { if (!isReadonly?.value) _persist() },
  })

  // ─── Load ──────────────────────────────────────────────────────────────────

  function initFromResponses(): void {
    const raw = _getJson(ROWS_KEY)
    if (Array.isArray(raw) && raw.length > 0) {
      rows.value = raw.map(_normalizeRow)
    } else if (prefill?.value && prefill.value.length > 0) {
      // 无持久化行 → 从 tb_balance 6602 明细子科目预填
      rows.value = prefill.value.map((p) => _normalizeRow({
        projectName: p.name,
        unadjustedDebit: p.unadjustedDebit,
        unadjustedCredit: p.unadjustedCredit,
        isEditable: true,
      }))
      // 预填落库：首次 seed 后一次性持久化行 + 审定合计 + by-item，
      // 让附注自动取数/TB 勾稽在用户动手前即有数（seed 的是 TB 真实发生额，非臆造）。
      // 预填只放内存：打开不写库，第一次编辑时随行清单一起保存审定合计（spec page-4xx-and-open-without-write R2）
      if (!hasSeededPrefill.value && onSave && !isReadonly?.value) {
        hasSeededPrefill.value = true
        seededUnsaved = true
        staged.mark()
      }
    } else {
      rows.value = _buildDefaultRows()
    }
    auditNote.value = _getString(`${ITEM_PREFIX}-audit-note`)
    auditConclusion.value = _getString(`${ITEM_PREFIX}-audit-conclusion`)
  }

  function _getJson(itemId: string): any {
    const item = allResponses.value.get(itemId)
    if (!item) return null
    const raw = item.remark ?? item.conclusion
    if (!raw) return null
    try { return JSON.parse(raw) } catch { return raw }
  }

  function _getString(itemId: string): string {
    const item = allResponses.value.get(itemId)
    return (item?.remark ?? item?.conclusion ?? '') as string
  }

  function _normalizeRow(raw: any): K9AdjRow {
    const unadjustedDebit = parseNum(raw.unadjustedDebit)
    const unadjustedCredit = parseNum(raw.unadjustedCredit)
    const unadjusted = calcIncomeStatementOccurrence(unadjustedDebit, unadjustedCredit)
    const aje = parseNum(raw.aje)
    const rje = parseNum(raw.rje)
    const audited = calcAuditedAmount(unadjusted, aje, rje)
    const priorAmount = parseNum(raw.priorAmount)
    const yoyChange = audited - priorAmount
    const yoyChangeRate = calcChangeRate(audited, priorAmount)

    return {
      rowKey: raw.rowKey ?? `row-${Math.random().toString(36).slice(2, 10)}`,
      projectName: raw.projectName ?? '',
      unadjustedDebit, unadjustedCredit, unadjusted,
      aje, rje, audited, priorAmount, yoyChange, yoyChangeRate,
      remark: raw.remark ?? '',
      isEditable: raw.isEditable ?? true,
    }
  }

  function _buildDefaultRows(): K9AdjRow[] {
    return DEFAULT_PROJECTS.map((name) => ({
      rowKey: `row-${name}`,
      projectName: name,
      unadjustedDebit: 0, unadjustedCredit: 0, unadjusted: 0,
      aje: 0, rje: 0, audited: 0,
      priorAmount: 0, yoyChange: 0, yoyChangeRate: null,
      remark: '', isEditable: true,
    }))
  }

  // ─── Computed: 带公式列完整行 ──────────────────────────────────────────────

  const computedRows: ComputedRef<K9AdjRow[]> = computed(() => {
    return rows.value.map((row) => {
      const unadjusted = calcIncomeStatementOccurrence(row.unadjustedDebit, row.unadjustedCredit)
      const audited = calcAuditedAmount(unadjusted, row.aje, row.rje)
      const yoyChange = audited - row.priorAmount
      const yoyChangeRate = calcChangeRate(audited, row.priorAmount)
      return { ...row, unadjusted, audited, yoyChange, yoyChangeRate }
    })
  })

  // ─── Computed: 合计行 ──────────────────────────────────────────────────────

  const totalRow: ComputedRef<K9AdjSubtotalRow> = computed(() => {
    const detail = computedRows.value
    const unadjustedDebit = calcSubtotal(detail.map(r => r.unadjustedDebit))
    const unadjustedCredit = calcSubtotal(detail.map(r => r.unadjustedCredit))
    const unadjusted = calcIncomeStatementOccurrence(unadjustedDebit, unadjustedCredit)
    const aje = calcSubtotal(detail.map(r => r.aje))
    const rje = calcSubtotal(detail.map(r => r.rje))
    const audited = calcAuditedAmount(unadjusted, aje, rje)
    const priorAmount = calcSubtotal(detail.map(r => r.priorAmount))
    const yoyChange = audited - priorAmount
    const yoyChangeRate = calcChangeRate(audited, priorAmount)
    return { label: '合  计', unadjustedDebit, unadjustedCredit, unadjusted, aje, rje, audited, priorAmount, yoyChange, yoyChangeRate }
  })

  // ─── 与K9-2明细合计交叉验证 ────────────────────────────────────────────────

  /**
   * @formula K9-1 审定合计 − K9-2 明细审定合计(K9-2-detail-audited-total)
   * @name 审定↔明细勾稽
   * @category logic_check
   * @sheet K9-1
   * @id k9-1.detail-cross-validation
   * @order 80
   * @source 差异<0.01 一致（detailCrossValidation）
   */
  const detailCrossValidation: ComputedRef<{ diff: number; isBalanced: boolean }> = computed(() => {
    const adjTotal = totalRow.value.audited
    const detailTotalRaw = allResponses.value.get('K9-2-detail-audited-total')
    const detailTotal = parseNum(detailTotalRaw?.remark ?? detailTotalRaw?.conclusion ?? 0)
    const diff = adjTotal - detailTotal
    return { diff, isBalanced: Math.abs(diff) < 0.01 }
  })

  // ─── 与K9-3调整分录汇总勾稽（读 K9-3 写入的 aje/rje 合计） ──────────────────
  // K9-3(K9TabAdjustment) 保存回写时写 K9-1-aje-total / K9-1-rje-total，
  // 此处与 K9-1 逐行 AJE/RJE 合计对比，surface 差异（不双加，仅勾稽提示）。
  /**
   * @formula K9-1 逐行 AJE/RJE 合计 − K9-3 回写的 K9-1-aje-total/rje-total
   * @name 审定↔K9-3调整勾稽
   * @category logic_check
   * @sheet K9-1
   * @id k9-1.adjustment-reconcile
   * @order 90
   * @source 不双加仅勾稽提示（adjustmentReconcile）
   */
  const adjustmentReconcile: ComputedRef<{
    k93Aje: number; k93Rje: number; rowAje: number; rowRje: number
    ajeDiff: number; rjeDiff: number; hasK93: boolean; isBalanced: boolean
  }> = computed(() => {
    const k93Aje = parseNum(_getString('K9-1-aje-total'))
    const k93Rje = parseNum(_getString('K9-1-rje-total'))
    const rowAje = totalRow.value.aje
    const rowRje = totalRow.value.rje
    const ajeDiff = rowAje - k93Aje
    const rjeDiff = rowRje - k93Rje
    return {
      k93Aje, k93Rje, rowAje, rowRje, ajeDiff, rjeDiff,
      hasK93: Math.abs(k93Aje) > 0.005 || Math.abs(k93Rje) > 0.005,
      isBalanced: Math.abs(ajeDiff) < 0.01 && Math.abs(rjeDiff) < 0.01,
    }
  })

  // ─── Cell Update ───────────────────────────────────────────────────────────

  function updateCell(rowKey: string, field: keyof K9AdjRow, value: number | string): void {
    if (isReadonly?.value) return
    const row = rows.value.find(r => r.rowKey === rowKey)
    if (!row || !row.isEditable) return
    ;(row as any)[field] = value
    _recalcRow(row)
    isChanged.value = true
    _persist()
  }

  function _recalcRow(row: K9AdjRow): void {
    row.unadjusted = calcIncomeStatementOccurrence(row.unadjustedDebit, row.unadjustedCredit)
    row.audited = calcAuditedAmount(row.unadjusted, row.aje, row.rje)
    row.yoyChange = row.audited - row.priorAmount
    row.yoyChangeRate = calcChangeRate(row.audited, row.priorAmount)
  }

  // ─── 动态行操作 ────────────────────────────────────────────────────────────

  function addRow(projectName: string): void {
    if (isReadonly?.value) return
    rows.value.push({
      rowKey: `row-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
      projectName,
      unadjustedDebit: 0, unadjustedCredit: 0, unadjusted: 0,
      aje: 0, rje: 0, audited: 0,
      priorAmount: 0, yoyChange: 0, yoyChangeRate: null,
      remark: '', isEditable: true,
    })
    isChanged.value = true
    _persist()
  }

  function removeRow(rowKey: string): void {
    if (isReadonly?.value) return
    const idx = rows.value.findIndex(r => r.rowKey === rowKey)
    if (idx >= 0) {
      rows.value.splice(idx, 1)
      isChanged.value = true
      _persist()
    }
  }

  // ─── 从K9-2明细表带入（按明细科目建行，保留已编辑的AJE/RJE） ────────────────
  /**
   * @formula 按明细科目建行：未审借=K9-2 本期发生额，保留已编辑 AJE/RJE
   * @name 从K9-2明细带入
   * @category 取数
   * @sheet K9-1
   * @id k9-1.fill-from-detail
   * @order 70
   * @source 读 K9-2 明细行（fillFromDetail）
   */
  function fillFromDetail(): { ok: boolean; message: string } {
    if (isReadonly?.value) return { ok: false, message: '只读模式，无法带入' }
    const item = allResponses.value.get('K9-2-detail-rows')
    const raw = item?.remark ?? item?.conclusion
    if (!raw) return { ok: false, message: '未找到 K9-2 明细数据，请先在 K9-2 登记明细' }
    let detail: any[]
    try {
      detail = typeof raw === 'string' ? JSON.parse(raw) : raw
    } catch {
      return { ok: false, message: 'K9-2 明细数据解析失败' }
    }
    if (!Array.isArray(detail) || detail.length === 0) {
      return { ok: false, message: 'K9-2 明细为空' }
    }
    const existingByName = new Map(rows.value.map(r => [r.projectName, r]))
    rows.value = detail
      .filter((d: any) => (d.accountName ?? d.projectName ?? '').trim())
      .map((d: any) => {
        const name = String(d.accountName ?? d.projectName ?? '').trim()
        const ex = existingByName.get(name)
        return _normalizeRow({
          rowKey: ex?.rowKey ?? `row-${name}`,
          projectName: name,
          // K9-2 本期发生额（unadjTotal）→ K9-1 未审借方；保留已编辑 AJE/RJE
          unadjustedDebit: parseNum(d.unadjTotal ?? d.unadjusted ?? 0),
          unadjustedCredit: 0,
          aje: ex?.aje ?? parseNum(d.aje ?? 0),
          rje: ex?.rje ?? parseNum(d.rje ?? 0),
          priorAmount: parseNum(d.priorAmount ?? ex?.priorAmount ?? 0),
          remark: ex?.remark ?? '',
          isEditable: true,
        })
      })
    isChanged.value = true
    _persist()
    return { ok: true, message: `已从 K9-2 带入 ${rows.value.length} 项明细` }
  }

  // ─── 从四表库刷新未审数（覆盖模式，保留 AJE/RJE/备注） ─────────────────────

  function refreshFromPrefill(): void {
    if (!prefill?.value || prefill.value.length === 0) return
    // 用 prefill 覆盖各行的未审借/贷（保留 AJE/RJE/remark/priorAmount）
    const existing = rows.value
    const newRows = prefill.value.map((p, i) => {
      const old = existing.find(r => r.projectName === p.name) || existing[i]
      return _normalizeRow({
        rowKey: old?.rowKey ?? newRowIdentity('pf'),
        projectName: p.name,
        unadjustedDebit: p.unadjustedDebit,
        unadjustedCredit: p.unadjustedCredit,
        aje: old?.aje ?? 0,
        rje: old?.rje ?? 0,
        priorAmount: old?.priorAmount ?? 0,
        remark: old?.remark ?? '',
      })
    })
    rows.value = newRows
    hasSeededPrefill.value = true
    isChanged.value = true
    _persist()
  }

  // ─── TB回写 + EventBus（损益类发生额！）────────────────────────────────────

  /**
   * 发布审定发生额到试算表（显式发布门，损益类 occurrence 口径）。
   *
   * spec: tb-writeback-explicit-publish-gate Task 7 / Req 1,2,6,8。
   * 此前 writeback() 直调旧端点绕过确认门。现改为二次确认（中文）→
   * `POST /workpapers/{wpId}/audit-determination/publish-to-tb`（6602，amount_kind='occurrence'）。
   * 保留 substantive:adjudicated emit。用户取消 → 无任何副作用。
   *
   * @formula 审定合计 回写 trial-balance(6602, is_occurrence=true)
   * @name 试算平衡表数核对(6602)
   * @category logic_check
   * @sheet K9-1
   * @id k9-1.writeback
   * @order 100
   * @source 损益类回写发生额（writeback）
   */
  async function writeback(): Promise<void> {
    if (isReadonly?.value) return

    try {
      await ElMessageBox.confirm(
        '发布后将把管理费用审定数（科目 6602，本期发生额）写入试算表（trial_balance），'
        + '并触发报表/错报评价等下游重算。确认发布？',
        '发布到试算表确认',
        { confirmButtonText: '确认发布', cancelButtonText: '取消', type: 'warning' },
      )
    } catch {
      return // 用户取消 → 无任何副作用
    }

    _persist()
    const auditedTotal = totalRow.value.audited

    // 持久化审定合计（独立item_id，供CrossSheet+render策略回读）
    onSave?.(`${ITEM_PREFIX}-audited-total`, auditedTotal)
    // 同步 by-item 供附注自动取数（确保发事件前已写入）
    _persistAuditedByItem()

    if (!wpId.value) {
      ElMessage.error('缺少底稿标识，无法发布')
      return
    }

    // TB回写（科目6602，**发生额！** occurrence）
    try {
      const { api } = await import('@/services/apiProxy')
      const resp: any = await api.post(
        `/api/workpapers/${wpId.value}/audit-determination/publish-to-tb`,
        {
          sheet_name: '审定表K9-1',
          writeback_rows: [
            { account_code: ACCOUNT_CODE_6602, audited_amount: auditedTotal, amount_kind: 'occurrence' },
          ],
        },
      )
      ElMessage.success(resp?.message || '已发布到试算表(6602发生额)')
    } catch (err: any) {
      ElMessage.error(err?.response?.data?.detail || err?.message || '发布失败，请重试')
      return
    }

    // 发布 'substantive:adjudicated' EventBus事件（mitt eventBus，附注组件 subscribe 刷新）
    eventBus.emit('substantive:adjudicated', {
      wpCode: 'K9',
      accountCode: ACCOUNT_CODE_6602,
      auditedAmount: auditedTotal,
      timestamp: Date.now(),
    })

    isChanged.value = false
  }

  // ─── Persist ───────────────────────────────────────────────────────────────

  function _persist(): void {
    if (!onSave) return
    staged.clear()
    onSave(ROWS_KEY, rows.value)
    if (seededUnsaved) {
      seededUnsaved = false
      onSave(`${ITEM_PREFIX}-audited-total`, totalRow.value.audited)
    }
    _persistAuditedByItem()
  }

  /**
   * 写 K9-1-audited-by-item（按 projectName keyed）供附注上市/国企 applyAutoFill 消费。
   * 修复原「附注读 K9-1-audited-by-item 但无人写」死链。
   */
  function _persistAuditedByItem(): void {
    if (!onSave) return
    const map: Record<string, { currentAmount: number; priorAmount: number; audited: number; prior: number }> = {}
    for (const r of computedRows.value) {
      if (!r.projectName) continue
      // 同时提供 currentAmount/priorAmount 与 audited/prior 两组别名，兼容附注两种读法
      map[r.projectName] = {
        currentAmount: r.audited,
        priorAmount: r.priorAmount,
        audited: r.audited,
        prior: r.priorAmount,
      }
    }
    onSave(`${ITEM_PREFIX}-audited-by-item`, map)
  }

  function saveNote(note: string): void {
    auditNote.value = note
    onSave?.(`${ITEM_PREFIX}-audit-note`, note)
  }

  function saveConclusion(conclusion: string): void {
    auditConclusion.value = conclusion
    onSave?.(`${ITEM_PREFIX}-audit-conclusion`, conclusion)
  }

  function getAuditedTotal(): number {
    return totalRow.value.audited
  }

  // ─── Watch init ────────────────────────────────────────────────────────────
  // 同时监听 prefill（防御：htmlData 异步到达时也能重新 seed；有持久化行时 prefill 被忽略）
  watch(
    [allResponses, () => prefill?.value],
    () => initFromResponses(),
    { immediate: true },
  )

  // ─── Return ────────────────────────────────────────────────────────────────

  return {
    rows: computedRows,
    totalRow,
    auditNote,
    auditConclusion,
    isChanged,
    detailCrossValidation,
    adjustmentReconcile,
    updateCell,
    addRow,
    removeRow,
    fillFromDetail,
    refreshFromPrefill,
    writeback,
    saveNote,
    saveConclusion,
    getAuditedTotal,
    initFromResponses,
  }
}

export default useK9Adjudication

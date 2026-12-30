/**
 * useN4Adjudication — N4-1 审定表逻辑（损益类83公式+发生额取数+10税种行+TB回写）
 *
 * Spec: .kiro/specs/n4-taxes-and-surcharges/
 * Task: 3.3
 * Requirements: 2~5 全部
 *
 * 职责：
 * - 管理审定表行数据（10个税种行：消费税/城建税/教育费附加/地方教育附加/房产税/土地使用税/车船税/印花税/资源税/其他）
 * - 每行: { taxType, unadjusted, aje, rje, audited(computed), prior, yoyChange(computed) }
 * - 使用 calcAuditedAmount / calcYoyChange / calcSubtotal from useN4FormulaEngine
 * - 合计行计算 + 与N4-2明细合计交叉验证
 * - TB回写（6403发生额！）+ 发布 'substantive:adjudicated' EventBus事件
 * - 审计结论/说明状态
 *
 * 科目：6403 税金及附加（**损益类/借方科目**）
 * ⚠️ 损益类！取发生额非余额！6403借方科目：借方=费用增加，贷方=费用冲回
 *
 * Item IDs: "N4-1-rows", "N4-1-audited-total", "N4-1-audit-note", "N4-1-audit-conclusion"
 */
import { ref, computed, watch, type Ref, type ComputedRef } from 'vue'
import { useStagedPrefill } from '@/components/workpaper/sync/stagedPrefill'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  parseNum,
  calcAuditedAmount,
  calcYoyChange,
  calcSubtotal,
} from './useN4FormulaEngine'
import {
  adoptRowKey,
  findRowByKey,
  generatedRowKey,
  removeRowByKey,
  semanticRowKey,
} from './shared/stableRowIdentity'
import { payloadJson, payloadText } from './shared/checklistPayload'
import { roundCents } from '@/utils/decimal'

// ─── Types ───────────────────────────────────────────────────────────────────

export interface N4AdjRow {
  rowKey: string
  /** 税种名称 */
  taxType: string
  /** 本期未审数（发生额） */
  unadjusted: number
  /** 本期AJE调整 */
  aje: number
  /** 本期RJE重分类 */
  rje: number
  /** 本期审定数（公式：未审+AJE+RJE） */
  audited: number
  /** 上期审定数 */
  prior: number
  /** 同比变动率（公式：(本期审定-上期审定)/|上期审定|）*/
  yoyChange: number | null
  /** 备注 */
  remark: string
  /** 可编辑标记 */
  isEditable: boolean
}

export interface N4AdjSubtotalRow {
  label: string
  unadjusted: number
  aje: number
  rje: number
  audited: number
  prior: number
  yoyChange: number | null
}

export interface UseN4AdjudicationParams {
  allResponses: Ref<Map<string, any>>
  projectId: Ref<string>
  wpId: Ref<string>
  isReadonly?: Ref<boolean>
  onSave?: (itemId: string, value: any) => void
  /** writebackTB from useN4FormData */
  writebackTB?: (auditedAmount: number) => Promise<void>
}

// ─── Constants ───────────────────────────────────────────────────────────────

const ITEM_PREFIX = 'N4-1'
const ROWS_KEY = `${ITEM_PREFIX}-rows`

/** 默认审定表10税种行 */
// 默认审定表税种行。命名与顺序沿用 N4 模块全局约定（城镇土地使用税/车船税），
// 须与 useN4Detail / useN4CrossSheet(N2 勾稽按名匹配) / 附注三处保持一致，切勿单独改名或改序。
// 覆盖源模板 N4-1 全部税种（消费税/城市维护建设税/教育费附加/资源税/房产税/土地使用税/车船使用税/印花税）+ 地方教育附加。
const DEFAULT_TAX_TYPES: Array<{ taxType: string }> = [
  { taxType: '消费税' },
  { taxType: '城市维护建设税' },
  { taxType: '教育费附加' },
  { taxType: '地方教育附加' },
  { taxType: '房产税' },
  { taxType: '城镇土地使用税' },
  { taxType: '车船税' },
  { taxType: '印花税' },
  { taxType: '资源税' },
  { taxType: '其他' },
]

// ─── Composable ──────────────────────────────────────────────────────────────

/** 四表带入的来源：按税种的子科目发生额，没有子科目时用总额落「其他」行。 */
export interface TbSeedSource {
  prefill?: Record<string, number> | null
  totalAmount?: number
}

export function useN4Adjudication(params: UseN4AdjudicationParams) {
  const { allResponses, projectId, wpId, isReadonly, onSave, writebackTB } = params

  // ─── State ─────────────────────────────────────────────────────────────────

  const rows = ref<N4AdjRow[]>([])
  const auditNote = ref('')
  const auditConclusion = ref('')
  const isChanged = ref(false)

  // ─── Load ──────────────────────────────────────────────────────────────────

  /**
   * 打开时静默带入的四表来源（只放内存、未保存）。`allResponses` 一变就会按库里数据重建行，
   * 没存过行清单时要把它再填回去，否则用户保存别的字段时预填数会消失。
   */
  let memorySeed: TbSeedSource | null = null
  /** 静默带入的数只进了内存：标题栏提示，点「保存带入的数据」或切在线编辑前走 _persist 保存行清单（R4.4） */
  const staged = useStagedPrefill({
    wpId: () => wpId.value,
    label: 'N4 审定表',
    flush: () => { if (!isReadonly?.value) _persist() },
  })

  function initFromResponses(): void {
    const raw = _getJson(ROWS_KEY)
    if (Array.isArray(raw) && raw.length > 0) {
      rows.value = raw.map(_normalizeRow)
    } else {
      rows.value = _buildDefaultRows()
      if (memorySeed && _fillFromTb(memorySeed).filled > 0) {
        for (const r of rows.value) _recalcRow(r)
        staged.mark()
      }
    }
    auditNote.value = _getString(`${ITEM_PREFIX}-audit-note`)
    auditConclusion.value = _getString(`${ITEM_PREFIX}-audit-conclusion`)
  }

  // 🔴 原写法 `item.remark ?? item.conclusion`：remark 为空串时返回 ''，
  //    载荷在 conclusion 的整表会被静默丢弃（NC-34）。统一走双列取列规则。
  function _getJson(itemId: string): any {
    return payloadJson(itemId, allResponses.value.get(itemId))
  }

  function _getString(itemId: string): string {
    return payloadText(itemId, allResponses.value.get(itemId))
  }

  function _normalizeRow(raw: any): N4AdjRow {
    const unadjusted = parseNum(raw.unadjusted)
    const aje = parseNum(raw.aje)
    const rje = parseNum(raw.rje)
    const audited = calcAuditedAmount(unadjusted, aje, rje)
    const prior = parseNum(raw.prior)
    const yoyChange = calcYoyChange(audited, prior)

    return {
      // 已落库身份优先；缺失时用税种语义键（与默认行 `row-${taxType}` 同形）
      rowKey: adoptRowKey(raw, raw.taxType),
      taxType: raw.taxType ?? '',
      unadjusted,
      aje,
      rje,
      audited,
      prior,
      yoyChange,
      remark: raw.remark ?? '',
      isEditable: raw.isEditable ?? true,
    }
  }

  function _buildDefaultRows(): N4AdjRow[] {
    return DEFAULT_TAX_TYPES.map((item) => ({
      rowKey: semanticRowKey(item.taxType),
      taxType: item.taxType,
      unadjusted: 0,
      aje: 0,
      rje: 0,
      audited: 0,
      prior: 0,
      yoyChange: null,
      remark: '',
      isEditable: true,
    }))
  }

  // ─── 四表库带入未审数 ──────────────────────────────────────────────────────

  /**
   * 从四表库带入未审数（本期发生额）。
   *
   * 数据来源优先级：
   * 1. `adjudication_prefill`（后端按 6403 **叶子子科目名称**归入 10 个税种行）——
   *    活体实测编码语义在客户间冲突（`6403.01` 某客户是印花税），故按名称判据。
   * 2. 无子科目时用 `tb_values.audited_amount` 总额落「其他」行，并由界面提示需人工分配。
   *
   * 🔴 只填空不覆盖：目标行 `unadjusted` 已非 0 时一律保留（手工优先）。
   *
   * @returns `{ filled, total, byTaxType }` 供调用方提示
   */
  function pullFromTB(
    source: TbSeedSource,
    /** `persist: false` = 打开时静默带入：只改内存，第一次编辑时随行清单保存（spec page-4xx-and-open-without-write R2） */
    opts: { persist?: boolean } = {},
  ): { filled: number; total: number; byTaxType: boolean } {
    const result = _fillFromTb(source)
    if (result.filled > 0) {
      for (const r of rows.value) _recalcRow(r)
      if (opts.persist === false) {
        memorySeed = source
        staged.mark()
      } else {
        isChanged.value = true
        _persist()
      }
    }
    return result
  }

  /** 按四表来源填空行（不保存）。 */
  function _fillFromTb(source: TbSeedSource): { filled: number; total: number; byTaxType: boolean } {
    const prefill = source.prefill || {}
    const hasPrefill = Object.keys(prefill).length > 0
    let filled = 0
    let total = 0

    if (hasPrefill) {
      rows.value = rows.value.map((r) => {
        const amount = parseNum(prefill[r.taxType])
        if (!amount) return r
        total += amount
        if (parseNum(r.unadjusted) !== 0) return r // 手工优先
        filled += 1
        return { ...r, unadjusted: amount }
      })
    } else {
      const amount = parseNum(source.totalAmount)
      if (amount) {
        total = amount
        const idx = rows.value.findIndex((r) => r.taxType === '其他')
        if (idx >= 0 && parseNum(rows.value[idx].unadjusted) === 0) {
          const next = [...rows.value]
          next[idx] = { ...next[idx], unadjusted: amount }
          rows.value = next
          filled = 1
        }
      }
    }

    return { filled, total: roundCents(total), byTaxType: hasPrefill }
  }

  /** 审定表是否已有任何录入（供 seed 守卫；避免覆盖已编制内容） */
  function hasAnyInput(): boolean {
    return rows.value.some(
      (r) => parseNum(r.unadjusted) !== 0 || parseNum(r.aje) !== 0 || parseNum(r.rje) !== 0,
    )
  }

  // ─── Computed: 带公式列完整行 ──────────────────────────────────────────────

  const computedRows: ComputedRef<N4AdjRow[]> = computed(() => {
    return rows.value.map((row) => {
      const audited = calcAuditedAmount(row.unadjusted, row.aje, row.rje)
      const yoyChange = calcYoyChange(audited, row.prior)
      return { ...row, audited, yoyChange }
    })
  })

  // ─── Computed: 合计行 ──────────────────────────────────────────────────────

  const totalRow: ComputedRef<N4AdjSubtotalRow> = computed(() => {
    const detail = computedRows.value
    const unadjusted = calcSubtotal(detail.map(r => r.unadjusted))
    const aje = calcSubtotal(detail.map(r => r.aje))
    const rje = calcSubtotal(detail.map(r => r.rje))
    const audited = calcAuditedAmount(unadjusted, aje, rje)
    const prior = calcSubtotal(detail.map(r => r.prior))
    const yoyChange = calcYoyChange(audited, prior)
    return { label: '合  计', unadjusted, aje, rje, audited, prior, yoyChange }
  })

  // ─── 与N4-2明细合计交叉验证 ────────────────────────────────────────────────

  /**
   * @formula N4-1 审定合计 − N4-2 明细本期合计
   * @name 审定表 ↔ N4-2 明细表勾稽
   * @category logic_check
   * @sheet N4-1
   * @id n4-1.detail-cross-validation
   * @order 40
   * @source 审定表与明细表同源两视图应一致，差异绝对值小于 0.01（detailCrossValidation）
   */
  const detailCrossValidation: ComputedRef<{ diff: number; isBalanced: boolean }> = computed(() => {
    const adjTotal = totalRow.value.audited
    const detailTotalRaw = allResponses.value.get('N4-2-subtotal')
    const detailTotal = parseNum(detailTotalRaw?.remark ?? detailTotalRaw?.conclusion ?? 0)
    const diff = adjTotal - detailTotal
    return { diff, isBalanced: Math.abs(diff) < 0.01 }
  })

  // ─── Cell Update ───────────────────────────────────────────────────────────

  function updateCell(rowKey: string, field: keyof N4AdjRow, value: number | string): void {
    if (isReadonly?.value) return
    const row = findRowByKey(rows.value, rowKey)
    if (!row || !row.isEditable) return
    ;(row as any)[field] = value
    _recalcRow(row)
    isChanged.value = true
    _persist()
  }

  function _recalcRow(row: N4AdjRow): void {
    row.audited = calcAuditedAmount(row.unadjusted, row.aje, row.rje)
    row.yoyChange = calcYoyChange(row.audited, row.prior)
  }

  // ─── 动态行操作 ────────────────────────────────────────────────────────────

  function addRow(taxType: string): void {
    if (isReadonly?.value) return
    rows.value.push({
      // 语义键优先（`row-消费税`）：删掉后重新新增同一税种仍能对上历史载荷；
      // 税种名为空才退熵键。见 composables/shared/stableRowIdentity.ts
      // 🔴 语义键已被占用（同税种第二行）时必须退熵键，否则两行共用一份历史数据
      rowKey: ((k) => (k && !findRowByKey(rows.value, k) ? k : generatedRowKey()))(
        semanticRowKey(taxType),
      ),
      taxType,
      unadjusted: 0,
      aje: 0,
      rje: 0,
      audited: 0,
      prior: 0,
      yoyChange: null,
      remark: '',
      isEditable: true,
    })
    isChanged.value = true
    _persist()
  }

  function removeRow(rowKey: string): void {
    if (isReadonly?.value) return
    const next = removeRowByKey(rows.value, rowKey)
    if (next.length !== rows.value.length) {
      rows.value = next
      isChanged.value = true
      _persist()
    }
  }

  // ─── TB回写 + EventBus（损益类发生额！6403）────────────────────────────────

  /** 发布中状态（防重复提交，供发布按钮 :loading 绑定） */
  const publishing = ref(false)

  /**
   * 执行 TB 回写（持久化审定合计 → formData.writebackTB 发生额回写 6403）。
   * spec: tb-writeback-explicit-publish-gate Task 6。**仅由 publishToTb 显式确认后调用**，
   * 不再作为普通保存的自动动作。
   */
  async function writeback(): Promise<void> {
    _persist()
    const auditedTotal = totalRow.value.audited

    // 持久化审定合计（独立item_id，供CrossSheet+render策略回读）
    onSave?.(`${ITEM_PREFIX}-audited-total`, auditedTotal)

    // 调用 useN4FormData 的 writebackTB（走 publish-to-tb 发生额回写6403）
    if (writebackTB) {
      await writebackTB(auditedTotal)
    }

    isChanged.value = false
  }

  /**
   * 确认发布审定数到试算表（科目 6403 税金及附加本期发生额）。
   *
   * spec: tb-writeback-explicit-publish-gate Task 6 / Req 2。
   * 二次确认（中文）→ writeback 走
   * `POST /workpapers/{wpId}/audit-determination/publish-to-tb`（amount_kind='occurrence'）。
   * 用户取消 → 无副作用。返回是否已发布（供调用方决定是否触发 A 类利润表勾稽联动）。
   */
  async function publishToTb(): Promise<boolean> {
    if (isReadonly?.value || publishing.value) return false

    try {
      await ElMessageBox.confirm(
        '发布后将把税金及附加本期审定发生额（科目 6403）写入试算表（trial_balance），'
        + '并触发报表/错报评价/利润表勾稽等下游重算。确认发布？',
        '发布到试算表确认',
        { confirmButtonText: '确认发布', cancelButtonText: '取消', type: 'warning' },
      )
    } catch {
      return false // 用户取消 → 无任何副作用
    }

    publishing.value = true
    try {
      await writeback()
      ElMessage.success('已发布到试算表')
      return true
    } catch (err: any) {
      ElMessage.error(err?.response?.data?.detail || err?.message || '发布失败，请重试')
      return false
    } finally {
      publishing.value = false
    }
  }

  // ─── Persist ───────────────────────────────────────────────────────────────

  function _persist(): void {
    if (!onSave) return
    staged.clear()
    onSave(ROWS_KEY, rows.value)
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

  watch(allResponses, () => initFromResponses(), { immediate: true })

  // ─── Return ────────────────────────────────────────────────────────────────

  return {
    rows: computedRows,
    totalRow,
    auditNote,
    auditConclusion,
    isChanged,
    detailCrossValidation,
    updateCell,
    addRow,
    removeRow,
    writeback,
    // 显式发布到试算表（二次确认门）
    publishToTb,
    publishing,
    saveNote,
    saveConclusion,
    getAuditedTotal,
    initFromResponses,
    pullFromTB,
    hasAnyInput,
    DEFAULT_TAX_TYPES,
  }
}

export { DEFAULT_TAX_TYPES as N4_DEFAULT_TAX_TYPES }

export default useN4Adjudication

/**
 * useF1LongTerm — F1-5 账龄1年及以上大额预付账款检查表
 *
 * 对齐 Excel 13 列：债务人|期末余额|账龄|业务说明|未结转原因|计划供货/退款|
 * 是否诉讼|是否转其他应收|坏账准备|审定余额(自动)|期后供货退款|支持性证据|备注
 */
import { newUuid } from '@/utils/uuid'
import { ref, computed, watch, type Ref, type ComputedRef } from 'vue'
import { parseNum, calcSubtotal } from './useF1FormulaEngine'
import type { ChecklistResponse } from './useF1FormData'
import type { LongTermImportRow } from './useF1CrossSheet'

// ─── Types ───────────────────────────────────────────────────────────────────

export interface LongTermRow {
  rowId: string
  customerName: string              // A: 债务人名称
  endBalance: number                // B: 期末余额
  aging: string                     // C: 账龄
  businessDescription: string       // D: 经济业务说明
  reason: string                    // E: 未偿还或未结转的原因
  plan: string                      // F: 计划供货还是退款
  isLitigation: string              // G: 是否诉讼 Y/N
  transferToOtherReceivable: string // H: 是否转入其他应收款 Y/N
  badDebtProvision: number          // I: 计提坏账准备金额
  auditedBalance: number            // J: 审定余额 = B − I（自动）
  postSettlementAmount: number      // K: 期后供货或退款金额
  supportingEvidence: string        // L: 支持性证据
  remark: string                    // M: 备注
}

export interface UseF1LongTermOptions {
  allResponses: Ref<Map<string, ChecklistResponse>>
  wpId: Ref<string>
  projectId: Ref<string>
  saveImmediate: (itemId: string, data: Partial<ChecklistResponse>) => Promise<void>
  debouncedSave: (itemId: string, data: Partial<ChecklistResponse>) => void
  isReadonly: Ref<boolean>
}

// ─── Constants ───────────────────────────────────────────────────────────────

const ITEM_ID_ROWS = 'F1-lt-rows'
const ITEM_ID_NOTE = 'F1-lt-note'
const ITEM_ID_CONCLUSION = 'F1-lt-conclusion'

const YES_NO = ['Y', 'N'] as const

// ─── Pure helpers ────────────────────────────────────────────────────────────

function generateRowId(): string {
  return `row-${newUuid()}`
}

/**
 * 审定余额 = 期末余额 − 坏账准备
 *
 * @formula 期末余额 − 坏账准备
 * @name 审定余额
 * @category 计算
 * @sheet F1-5
 * @id f1-5.audited-balance
 * @order 20
 * @source 长期挂账检查表审定余额，逐行现算（calcAuditedBalance）
 */
export function calcAuditedBalance(endBalance: number, badDebtProvision: number): number {
  return parseNum(endBalance) - parseNum(badDebtProvision)
}

export function recalcLongTermRow(row: LongTermRow): LongTermRow {
  return {
    ...row,
    auditedBalance: calcAuditedBalance(row.endBalance, row.badDebtProvision),
  }
}

export function normalizeLongTermRow(raw: any): LongTermRow {
  const endBalance = parseNum(raw.endBalance)
  const badDebtProvision = parseNum(raw.badDebtProvision)
  return recalcLongTermRow({
    rowId: raw.rowId || generateRowId(),
    customerName: raw.customerName || '',
    endBalance,
    aging: raw.aging || '',
    businessDescription: raw.businessDescription || '',
    reason: raw.reason || raw.unsettledReason || '',
    plan: raw.plan || '',
    isLitigation: normalizeYn(raw.isLitigation),
    transferToOtherReceivable: normalizeYn(raw.transferToOtherReceivable),
    badDebtProvision,
    auditedBalance: parseNum(raw.auditedBalance),
    postSettlementAmount: parseNum(
      raw.postSettlementAmount ?? raw.settlementAmount ?? raw.settledAmount,
    ),
    supportingEvidence: raw.supportingEvidence || '',
    remark: raw.remark || '',
  })
}

function normalizeYn(val: any): string {
  if (val == null || val === '') return ''
  const s = String(val).trim().toUpperCase()
  if (s === 'Y' || s === '是' || s === 'TRUE' || s === '1') return 'Y'
  if (s === 'N' || s === '否' || s === 'FALSE' || s === '0') return 'N'
  return YES_NO.includes(s as any) ? s : ''
}

export function createEmptyLongTermRow(): LongTermRow {
  return {
    rowId: generateRowId(),
    customerName: '',
    endBalance: 0,
    aging: '',
    businessDescription: '',
    reason: '',
    plan: '',
    isLitigation: '',
    transferToOtherReceivable: '',
    badDebtProvision: 0,
    auditedBalance: 0,
    postSettlementAmount: 0,
    supportingEvidence: '',
    remark: '',
  }
}

function safeParseRows(jsonStr: string | null | undefined): LongTermRow[] {
  if (!jsonStr) return []
  try {
    const parsed = JSON.parse(jsonStr)
    return Array.isArray(parsed) ? parsed.map(normalizeLongTermRow) : []
  } catch {
    return []
  }
}

/** 从 F1-2 超1年行合并导入（同名更新余额/账龄，保留已填说明） */
export function mergeLongTermFromImport(
  existing: LongTermRow[],
  imported: LongTermImportRow[],
): LongTermRow[] {
  const map = new Map(existing.map(r => [r.customerName, r]))
  for (const src of imported) {
    const name = src.customerName || ''
    if (!name) continue
    const prev = map.get(name)
    if (prev) {
      map.set(
        name,
        recalcLongTermRow({
          ...prev,
          endBalance: src.endAudited,
          aging: src.agingDescription || prev.aging,
        }),
      )
    } else {
      map.set(
        name,
        recalcLongTermRow({
          ...createEmptyLongTermRow(),
          customerName: name,
          endBalance: src.endAudited,
          aging: src.agingDescription || '',
        }),
      )
    }
  }
  return Array.from(map.values())
}

/**
 * 从长期挂款行生成拟调整分录（减值 AJE + 转其他应收 RJE）
 *
 * @formula 坏账准备 > 0 → 减值调整（金额 = 坏账准备）；转其他应收 = 是且期末余额 > 0 → 重分类调整（金额 = 审定余额，为 0 时取期末余额）
 * @name 拟调整分录
 * @category 计算
 * @sheet F1-5
 * @id f1-5.suggested-adjustments
 * @order 30
 * @source 按长期挂账行生成拟调整，推送到 F1-3 时按调整事项说明去重（buildSuggestedAdjustmentRows）
 */
export function buildSuggestedAdjustmentRows(ltRows: LongTermRow[]): Array<{
  description: string
  category: string
  reportItem: string
  accountName: string
  noteItem: string
  debitAmount: number
  creditAmount: number
  indexRef: string
  remark: string
}> {
  const out: Array<{
    description: string
    category: string
    reportItem: string
    accountName: string
    noteItem: string
    debitAmount: number
    creditAmount: number
    indexRef: string
    remark: string
  }> = []

  for (const r of ltRows) {
    const name = (r.customerName || '').trim()
    if (!name) continue
    const provision = parseNum(r.badDebtProvision)
    if (provision > 0) {
      out.push({
        description: `F1-5 长期挂款减值—${name}`,
        category: '账项调整',
        reportItem: '资产减值损失/信用减值损失',
        accountName: '坏账准备-预付账款(1231-04)',
        noteItem: '预付账款',
        debitAmount: provision,
        creditAmount: provision,
        indexRef: 'wp:F1-5',
        remark: `期末余额 ${parseNum(r.endBalance)}；原因：${r.reason || '长期挂账'}`,
      })
    }
    if (r.transferToOtherReceivable === 'Y' && parseNum(r.endBalance) > 0) {
      const amt = parseNum(r.auditedBalance) || parseNum(r.endBalance)
      out.push({
        description: `F1-5 重分类至其他应收—${name}`,
        category: '重分类调整',
        reportItem: '其他应收款',
        accountName: '预付账款(1123)→其他应收款(1221)',
        noteItem: '预付账款/其他应收款',
        debitAmount: amt,
        creditAmount: amt,
        indexRef: 'wp:F1-5',
        remark: r.reason || '实质为往来占用，重分类',
      })
    }
  }
  return out
}

export function mergeSuggestedIntoAje(
  existingJson: string | null | undefined,
  suggested: ReturnType<typeof buildSuggestedAdjustmentRows>,
): string {
  let existing: any[] = []
  try {
    const parsed = existingJson ? JSON.parse(existingJson) : []
    existing = Array.isArray(parsed) ? parsed : []
  } catch {
    existing = []
  }
  const existingDesc = new Set(existing.map((r: any) => String(r.description || '')))
  const toAdd = suggested.filter(s => !existingDesc.has(s.description)).map(s => ({
    rowId: `row-${newUuid()}`,
    placeholder: '',
    ...s,
  }))
  return JSON.stringify([...existing, ...toAdd])
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useF1LongTerm(options: UseF1LongTermOptions) {
  const { allResponses, debouncedSave, saveImmediate, isReadonly } = options

  const rows = ref<LongTermRow[]>([])

  watch(
    () => allResponses.value.get(ITEM_ID_ROWS)?.remark,
    (jsonStr) => { rows.value = safeParseRows(jsonStr) },
    { immediate: true },
  )

  function persistRows(): void {
    debouncedSave(ITEM_ID_ROWS, { remark: JSON.stringify(rows.value) })
  }

  const subtotalRow = computed(() => ({
    endBalance: calcSubtotal(rows.value.map(r => r.endBalance)),
    badDebtProvision: calcSubtotal(rows.value.map(r => r.badDebtProvision)),
    auditedBalance: calcSubtotal(rows.value.map(r => r.auditedBalance)),
    postSettlementAmount: calcSubtotal(rows.value.map(r => r.postSettlementAmount)),
  }))

  function importFromCrossSheet(longTermRows: LongTermImportRow[]): void {
    if (isReadonly.value) return
    if (longTermRows.length === 0) return
    rows.value = mergeLongTermFromImport(rows.value, longTermRows)
    persistRows()
  }

  function addRow(): void {
    if (isReadonly.value) return
    rows.value = [...rows.value, createEmptyLongTermRow()]
    persistRows()
  }

  function removeRow(rowId: string): void {
    if (isReadonly.value) return
    rows.value = rows.value.filter(r => r.rowId !== rowId)
    persistRows()
  }

  const NUMERIC_FIELDS = new Set([
    'endBalance',
    'badDebtProvision',
    'postSettlementAmount',
  ])

  function updateCell(rowId: string, field: string, value: any): void {
    if (isReadonly.value) return
    const idx = rows.value.findIndex(r => r.rowId === rowId)
    if (idx === -1) return

    const row = { ...rows.value[idx] }
    if (NUMERIC_FIELDS.has(field)) {
      ;(row as any)[field] = parseNum(value)
    } else if (field === 'isLitigation' || field === 'transferToOtherReceivable') {
      ;(row as any)[field] = normalizeYn(value)
    } else {
      ;(row as any)[field] = value
    }

    const newRows = [...rows.value]
    newRows[idx] = recalcLongTermRow(row)
    rows.value = newRows
    persistRows()
  }

  const auditNote = ref('')
  const conclusion = ref('')

  watch(
    () => allResponses.value.get(ITEM_ID_NOTE)?.remark,
    (val) => { auditNote.value = val || '' },
    { immediate: true },
  )
  watch(
    () => allResponses.value.get(ITEM_ID_CONCLUSION)?.remark,
    (val) => { conclusion.value = val || '' },
    { immediate: true },
  )
  watch(() => auditNote.value, (val) => { if (!isReadonly.value) debouncedSave(ITEM_ID_NOTE, { remark: val }) })
  watch(() => conclusion.value, (val) => { if (!isReadonly.value) debouncedSave(ITEM_ID_CONCLUSION, { remark: val }) })

  const suggestedAdjustmentCount = computed(
    () => buildSuggestedAdjustmentRows(rows.value).length,
  )

  /** 将减值/重分类拟调整合并写入 F1-3（F1-aje-rows），并 emit adjustment:created */
  async function pushSuggestedAdjustmentsToF13(): Promise<number> {
    if (isReadonly.value) return 0
    const suggested = buildSuggestedAdjustmentRows(rows.value)
    if (suggested.length === 0) return 0
    const existing = allResponses.value.get('F1-aje-rows')?.remark
    const beforeCount = (() => {
      try {
        const p = existing ? JSON.parse(existing) : []
        return Array.isArray(p) ? p.length : 0
      } catch {
        return 0
      }
    })()
    const merged = mergeSuggestedIntoAje(existing, suggested)
    const after = JSON.parse(merged) as any[]
    const added = after.length - beforeCount
    if (added <= 0) return 0
    await saveImmediate('F1-aje-rows', { remark: merged })
    for (const row of after.slice(beforeCount)) {
      try {
        window.dispatchEvent(
          new CustomEvent('adjustment:created', {
            detail: {
              wpCode: 'F1',
              entryType: row.category?.includes('重分类') ? 'RJE' : 'AJE',
              amount: parseNum(row.debitAmount) || parseNum(row.creditAmount),
              accountCode: '1123',
              description: row.description,
            },
          }),
        )
      } catch {
        /* ignore */
      }
    }
    return added
  }

  return {
    rows,
    subtotalRow,
    auditNote,
    conclusion,
    suggestedAdjustmentCount,
    addRow,
    removeRow,
    updateCell,
    importFromCrossSheet,
    pushSuggestedAdjustmentsToF13,
  }
}

export default useF1LongTerm

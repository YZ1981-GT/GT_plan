/**
 * useI5Adjustment — I5-3 其他非流动资产调整分录汇总
 *
 * 对齐致同 Excel「其他非流动资产调整分录汇总表 I5-3」：
 * 调整事项说明 / 类别(账项·报表·其他) / 报表项目 / 科目名称 / 附注项目 /
 * 借方调整金额 / 贷方调整金额 / 索引 / 备注
 * + 明细项目（供 I5-1/I5-2 精确匹配）
 *
 * 联动：保存 → i5:adjustments-changed → I5-1 AJE/RJE；账项可推送 A13
 */
import {
  ref,
  computed,
  watch,
  type Ref,
  type ComputedRef,
} from 'vue'
import { api } from '@/services/apiProxy'
import { adjustments as adjPaths } from '@/services/apiPaths/accounting'
import { eventBus } from '@/utils/eventBus'
import { extractI5CurrentPortionCandidates, isI5PrimaryAdjustmentLine } from './i5AdjudicationModel'
import { I5_LEGACY_PLACEHOLDER_ACCOUNT } from './i5AccountScope'

export type I5AdjCategory = '账项调整' | '报表调整' | '其他'

export interface I5AdjustmentRow {
  rowId: string
  seq: number
  description: string
  category: I5AdjCategory | string
  entryType: 'AJE' | 'RJE' | ''
  reportItem: string
  accountCode: string
  accountName: string
  noteItem: string
  debitAmount: number
  creditAmount: number
  indexRef: string
  remark: string
  /** 明细项目名（供 I5-1 / I5-2 精确匹配） */
  projectName: string
  summary?: string
  debit?: number
  credit?: number
  sourceGroupId?: string
}

const ROWS_KEY = 'I5-3-rows'
const NOTE_KEY = 'I5-3-audit-note'
const CONCLUSION_KEY = 'I5-3-audit-conclusion'
const LEGACY_NOTE_KEY = 'I5-adjustment-audit-note'
const LEGACY_CONCLUSION_KEY = 'I5-adjustment-audit-conclusion'
const AJE_NET_KEY = 'I5-3-aje-net'
const RJE_NET_KEY = 'I5-3-rje-net'
const WP_CODE = 'I5'
const BALANCE_TOLERANCE = 0.01

const I5_RELATED_PREFIXES = ['1461', '6602', '5602', '6401', '1002', '2202', '1123', '1221']

export const I5_CATEGORY_OPTIONS: readonly I5AdjCategory[] = ['账项调整', '报表调整', '其他']

const I5_ADJ_BASE_ACCOUNT_OPTIONS = [
  { code: '1461', name: '一年内到期的非流动资产' },
  { code: '1123', name: '预付账款' },
  { code: '1221', name: '其他应收款' },
  { code: '6602', name: '管理费用' },
  { code: '5602', name: '管理费用（小企业）' },
  { code: '6401', name: '主营业务成本' },
  { code: '1002', name: '银行存款' },
  { code: '2202', name: '应付账款' },
] as const

function generateRowId(): string {
  return `i5-adj-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
}

function parseAmt(v: any): number {
  const n = Number(v)
  return Number.isFinite(n) ? n : 0
}

export function entryTypeFromCategory(category: string): 'AJE' | 'RJE' {
  return category === '报表调整' ? 'RJE' : 'AJE'
}

export function categoryFromLegacy(raw: any): I5AdjCategory {
  const c = String(raw?.category ?? '')
  if (c === '报表调整' || c === '账项调整' || c === '其他') return c
  if (raw?.entryType === 'RJE') return '报表调整'
  return '账项调整'
}

function isOnaAccount(code: string, primaryCodes: readonly string[]): boolean {
  const value = String(code || '')
  return primaryCodes.some((prefix) => value === prefix || value.startsWith(prefix))
}

function isI5RelatedAccount(code: string, primaryCodes: readonly string[]): boolean {
  const c = String(code || '')
  return [...primaryCodes, ...I5_RELATED_PREFIXES].some((p) => c === p || c.startsWith(p))
}

function reportItemForAccount(code: string, primaryCodes: readonly string[] = []): string {
  if (isOnaAccount(code, primaryCodes)) return '其他非流动资产'
  if (String(code).startsWith('1461')) return '一年内到期的非流动资产'
  if (String(code).startsWith('6602') || String(code).startsWith('5602')) return '管理费用'
  if (String(code).startsWith('6401')) return '营业成本'
  if (String(code).startsWith('1123')) return '预付款项'
  return ''
}

/** 一年内到期重分类 RJE：借 1461 / 贷报表取数口径的其他非流动资产科目 */
export function buildI5CurrentPortionReclassDraft(opts: {
  projectName: string
  amount: number
  primaryAccountCode?: string
  indexRef?: string
}): I5AdjustmentRow[] {
  const primaryAccountCode = String(opts.primaryAccountCode || '').trim()
  if (!primaryAccountCode) return []
  const amt = Math.round((opts.amount || 0) * 100) / 100
  if (amt <= 0.005) return []
  const desc = `一年内到期重分类-${opts.projectName || '未命名项目'}`
  const idx = opts.indexRef || 'I5-2'
  const projectName = String(opts.projectName || '').trim()
  return [
    {
      rowId: generateRowId(),
      seq: 1,
      description: desc,
      projectName,
      category: '报表调整',
      entryType: 'RJE',
      reportItem: '一年内到期的非流动资产',
      accountCode: '1461',
      accountName: '一年内到期的非流动资产',
      noteItem: '其他非流动资产',
      debitAmount: amt,
      creditAmount: 0,
      indexRef: idx,
      remark: '预计一年内变现/耗用，重分类至流动资产',
    },
    {
      rowId: generateRowId(),
      seq: 2,
      description: desc,
      projectName,
      category: '报表调整',
      entryType: 'RJE',
      reportItem: '其他非流动资产',
      accountCode: primaryAccountCode,
      accountName: '其他非流动资产',
      noteItem: '其他非流动资产',
      debitAmount: 0,
      creditAmount: amt,
      indexRef: idx,
      remark: '贷记其他非流动资产（报表重分类转出）',
    },
  ]
}

/** 费用化/冲减：借费用 / 贷报表取数口径的其他非流动资产科目 */
export function buildI5ExpenseReclassDraft(opts: {
  projectName: string
  amount: number
  primaryAccountCode?: string
  expenseAccountCode?: string
  expenseAccountName?: string
  indexRef?: string
}): I5AdjustmentRow[] {
  const primaryAccountCode = String(opts.primaryAccountCode || '').trim()
  if (!primaryAccountCode) return []
  const amt = Math.round((opts.amount || 0) * 100) / 100
  if (amt <= 0.005) return []
  const desc = `其他非流动资产费用化-${opts.projectName || '未命名项目'}`
  const idx = opts.indexRef || 'I5-4'
  const expCode = opts.expenseAccountCode || '6602'
  const known = I5_ADJ_BASE_ACCOUNT_OPTIONS.find((o) => o.code === expCode)
  const expName = opts.expenseAccountName || known?.name || '管理费用'
  const projectName = String(opts.projectName || '').trim()
  return [
    {
      rowId: generateRowId(),
      seq: 1,
      description: desc,
      projectName,
      category: '账项调整',
      entryType: 'AJE',
      reportItem: reportItemForAccount(expCode) || '管理费用',
      accountCode: expCode,
      accountName: expName,
      noteItem: '其他非流动资产',
      debitAmount: amt,
      creditAmount: 0,
      indexRef: idx,
      remark: '不应资本化/长期挂账项目费用化',
    },
    {
      rowId: generateRowId(),
      seq: 2,
      description: desc,
      projectName,
      category: '账项调整',
      entryType: 'AJE',
      reportItem: '其他非流动资产',
      accountCode: primaryAccountCode,
      accountName: '其他非流动资产',
      noteItem: '其他非流动资产',
      debitAmount: 0,
      creditAmount: amt,
      indexRef: idx,
      remark: '冲减其他非流动资产账面',
    },
  ]
}

export function useI5Adjustment(params: {
  wpId: Ref<string>
  projectId: Ref<string>
  allResponses: Ref<Map<string, any>>
  primaryAccountCodes?: Ref<readonly string[]> | ComputedRef<readonly string[]>
  isReadonly?: Ref<boolean>
  auditYear?: Ref<number | null | undefined> | ComputedRef<number | null | undefined>
  onSave?: (itemId: string, value: any) => void
}) {
  const { allResponses, onSave } = params
  const isReadonly = params.isReadonly ?? ref(false)
  const primaryCodes = computed(() =>
    [...new Set((params.primaryAccountCodes?.value || []).map((code) => String(code || '').trim()).filter(Boolean))],
  )
  const primaryCode = computed(() => primaryCodes.value[0] || '')
  const accountOptions = computed(() => {
    const dynamic = primaryCodes.value.map((code) => ({ code, name: '其他非流动资产' }))
    const seen = new Set(dynamic.map((item) => item.code))
    return [...dynamic, ...I5_ADJ_BASE_ACCOUNT_OPTIONS.filter((item) => !seen.has(item.code))]
  })

  const rows = ref<I5AdjustmentRow[]>([])
  const auditNote = ref('')
  const auditConclusion = ref('')
  const syncing = ref(false)
  const lastSyncMsg = ref('')
  const lastPushMsg = ref('')

  function _getJson(itemId: string): any {
    const item = allResponses.value.get(itemId)
    if (!item) return null
    const raw = item.remark ?? item.conclusion
    if (!raw) return null
    try {
      return typeof raw === 'string' ? JSON.parse(raw) : raw
    } catch {
      return null
    }
  }

  function _getString(itemId: string): string {
    const item = allResponses.value.get(itemId)
    return String(item?.remark ?? item?.conclusion ?? '')
  }

  /**
   * 行的科目码：没存码时用报表口径码。旧版本地新增行的默认码 1911 全库不存在 ⇒ 换成口径码
   * （没有映射时留空，推送调整分录模块时拦下）；从调整分录模块同步来的行（带 sourceGroupId）照原样。
   */
  function _resolveAccountCode(raw: any): string {
    if (raw.accountCode == null) return primaryCode.value
    const stored = String(raw.accountCode)
    if (stored.trim() === I5_LEGACY_PLACEHOLDER_ACCOUNT && !raw.sourceGroupId) return primaryCode.value
    return stored
  }

  function _normalizeRow(raw: any, idx: number): I5AdjustmentRow {
    const category = categoryFromLegacy(raw)
    const entryType = entryTypeFromCategory(category)
    const accountCode = _resolveAccountCode(raw)
    const known = accountOptions.value.find((o) => o.code === accountCode)
    const debitAmount = parseAmt(raw.debitAmount ?? raw.debit)
    const creditAmount = parseAmt(raw.creditAmount ?? raw.credit)
    const description = String(raw.description ?? raw.summary ?? '')
    return {
      rowId: raw.rowId || generateRowId(),
      seq: idx + 1,
      description,
      category,
      entryType,
      reportItem: String(raw.reportItem ?? reportItemForAccount(accountCode, primaryCodes.value)),
      accountCode,
      accountName: String(raw.accountName || known?.name || ''),
      noteItem: String(raw.noteItem ?? (isOnaAccount(accountCode, primaryCodes.value) ? '其他非流动资产' : '')),
      debitAmount,
      creditAmount,
      indexRef: String(raw.indexRef ?? raw.refIndex ?? ''),
      remark: String(raw.remark ?? ''),
      projectName: String(raw.projectName ?? raw.investee ?? ''),
      summary: description,
      debit: debitAmount,
      credit: creditAmount,
      sourceGroupId: raw.sourceGroupId ? String(raw.sourceGroupId) : undefined,
    }
  }

  function _toPersistShape(list: I5AdjustmentRow[]) {
    return list.map((r, i) => ({
      ...r,
      seq: i + 1,
      debit: r.debitAmount,
      credit: r.creditAmount,
      debitAmount: r.debitAmount,
      creditAmount: r.creditAmount,
      summary: r.description,
      entryType: entryTypeFromCategory(String(r.category)),
    }))
  }

  function load(): void {
    const parsed = _getJson(ROWS_KEY)
    if (Array.isArray(parsed)) {
      rows.value = parsed.map((r, i) => _normalizeRow(r, i))
    } else {
      rows.value = []
    }
    auditNote.value = _getString(NOTE_KEY) || _getString(LEGACY_NOTE_KEY)
    auditConclusion.value = _getString(CONCLUSION_KEY) || _getString(LEGACY_CONCLUSION_KEY)
  }

  watch(allResponses, () => load(), { immediate: true })

  const debitTotal = computed(() => rows.value.reduce((s, r) => s + r.debitAmount, 0))
  const creditTotal = computed(() => rows.value.reduce((s, r) => s + r.creditAmount, 0))
  const balanceDiff = computed(() => debitTotal.value - creditTotal.value)
  /**
   * @formula Σ 借方金额 = Σ 贷方金额
   * @name 借贷平衡校验
   * @category logic_check
   * @sheet I5-3
   * @id i5-3.is-balanced
   * @order 10
   * @source 调整分录借贷平衡（借方合计与贷方合计差额小于 0.005 为平衡）
   */
  const isBalanced = computed(() => Math.abs(balanceDiff.value) < BALANCE_TOLERANCE)

  const groupBalanceIssues = computed(() => {
    const groups = new Map<string, {
      key: string
      description: string
      entryType: string
      debit: number
      credit: number
      rowCount: number
    }>()
    for (const r of rows.value) {
      const et = r.entryType || entryTypeFromCategory(String(r.category))
      const desc = String(r.description || '').trim() || r.rowId
      const key = `${et}||${desc}`
      const g = groups.get(key) || {
        key, description: desc, entryType: et, debit: 0, credit: 0, rowCount: 0,
      }
      g.debit += r.debitAmount
      g.credit += r.creditAmount
      g.rowCount += 1
      groups.set(key, g)
    }
    return [...groups.values()]
      .map((g) => {
        const diff = g.debit - g.credit
        return { ...g, diff, isBalanced: Math.abs(diff) < BALANCE_TOLERANCE }
      })
      .filter((g) =>
        !g.isBalanced && (Math.abs(g.debit) > 0.005 || Math.abs(g.credit) > 0.005),
      )
  })

  function _netsFromList(list: I5AdjustmentRow[]) {
    let ajeNet = 0
    let rjeNet = 0
    let onaAje = 0
    let onaRje = 0
    for (const r of list) {
      const net = r.debitAmount - r.creditAmount
      const isRje = r.category === '报表调整' || r.entryType === 'RJE'
      if (isRje) rjeNet += net
      else ajeNet += net
      // 与 I5-1 同步 AJE/RJE（applyAjeFromI53）同一判定：口径码 / 旧版默认码 / 科目名为其他非流动资产
      if (isI5PrimaryAdjustmentLine(r, primaryCodes.value)) {
        if (isRje) onaRje += net
        else onaAje += net
      }
    }
    return { ajeNet, rjeNet, onaAje, onaRje }
  }

  const ajeNet = computed(() => _netsFromList(rows.value).ajeNet)
  const rjeNet = computed(() => _netsFromList(rows.value).rjeNet)
  const onaAjeNet = computed(() => _netsFromList(rows.value).onaAje)
  const onaRjeNet = computed(() => _netsFromList(rows.value).onaRje)

  const projectNameOptions = computed(() => {
    const names = new Set<string>()
    for (const r of rows.value) {
      if (r.projectName?.trim()) names.add(r.projectName.trim())
    }
    const detail = _getJson('I5-2-rows')
    if (Array.isArray(detail)) {
      for (const d of detail) {
        const n = String(d.projectName ?? d.name ?? '').trim()
        if (n && n !== '合计') names.add(n)
      }
    }
    const adj = _getJson('I5-adj-rows')
    if (Array.isArray(adj)) {
      for (const d of adj) {
        const n = String(d.projectName ?? '').trim()
        if (n && n !== '合计') names.add(n)
      }
    }
    return [...names]
  })

  function _writeNets(n: ReturnType<typeof _netsFromList>) {
    if (!onSave) return
    onSave(AJE_NET_KEY, n.onaAje)
    onSave(RJE_NET_KEY, n.onaRje)
    for (const [key, val] of [[AJE_NET_KEY, n.onaAje], [RJE_NET_KEY, n.onaRje]] as const) {
      const existing = allResponses.value.get(key) || { item_id: key, conclusion: null, remark: null }
      allResponses.value.set(key, { ...existing, item_id: key, remark: String(val) })
    }
  }

  function _persist(list?: I5AdjustmentRow[]): void {
    if (!onSave) return
    const next = list ?? rows.value
    const shaped = _toPersistShape(next)
    const normalized = shaped.map((r, i) => _normalizeRow(r, i))
    rows.value = normalized
    onSave(ROWS_KEY, shaped)
    const existing = allResponses.value.get(ROWS_KEY) || { item_id: ROWS_KEY, conclusion: null, remark: null }
    allResponses.value.set(ROWS_KEY, {
      ...existing,
      item_id: ROWS_KEY,
      remark: JSON.stringify(shaped),
    })
    _writeNets(_netsFromList(normalized))
    try {
      window.dispatchEvent(new CustomEvent('i5:adjustments-changed', {
        detail: { source: 'I5-3', rowCount: normalized.length },
      }))
    } catch { /* silent */ }
  }

  function addRow(partial?: Partial<I5AdjustmentRow>): void {
    if (isReadonly.value) return
    const category = (partial?.category as I5AdjCategory) || '账项调整'
    const accountCode = partial?.accountCode || primaryCode.value
    const known = accountOptions.value.find((o) => o.code === accountCode)
    rows.value.push(_normalizeRow({
      rowId: generateRowId(),
      description: partial?.description || '',
      projectName: partial?.projectName || '',
      category,
      entryType: entryTypeFromCategory(category),
      reportItem: partial?.reportItem || reportItemForAccount(accountCode, primaryCodes.value),
      accountCode,
      accountName: partial?.accountName || known?.name || '其他非流动资产',
      noteItem: partial?.noteItem || '其他非流动资产',
      debitAmount: partial?.debitAmount ?? 0,
      creditAmount: partial?.creditAmount ?? 0,
      indexRef: partial?.indexRef || '',
      remark: partial?.remark || '',
    }, rows.value.length))
    _persist()
  }

  function removeRow(rowId: string): void {
    if (isReadonly.value) return
    rows.value = rows.value.filter((r) => r.rowId !== rowId)
    _persist()
  }

  function updateCell(rowId: string, field: string, value: any): void {
    if (isReadonly.value) return
    const row = rows.value.find((r) => r.rowId === rowId)
    if (!row) return
    if (field === 'category') {
      row.category = String(value ?? '账项调整')
      row.entryType = entryTypeFromCategory(String(row.category))
    } else if (field === 'accountCode') {
      row.accountCode = String(value ?? '')
      const known = accountOptions.value.find((o) => o.code === row.accountCode)
      if (known) row.accountName = known.name
      if (!row.reportItem) row.reportItem = reportItemForAccount(row.accountCode, primaryCodes.value)
      if (isOnaAccount(row.accountCode, primaryCodes.value) && !row.noteItem) row.noteItem = '其他非流动资产'
    } else if (field === 'description' || field === 'summary') {
      row.description = String(value ?? '')
    } else if (field === 'debitAmount' || field === 'creditAmount') {
      ;(row as any)[field] = parseAmt(value)
    } else if (field in row) {
      ;(row as any)[field] = value
    }
    _persist()
  }

  function publishAdjustment(): void {
    const nets = _netsFromList(rows.value)
    const payload = {
      wp_code: WP_CODE,
      wpCode: WP_CODE,
      source: 'I5-3',
      rows: rows.value,
      debitTotal: debitTotal.value,
      creditTotal: creditTotal.value,
      isBalanced: isBalanced.value,
      ajeNet: nets.onaAje,
      rjeNet: nets.onaRje,
      totalAje: nets.ajeNet,
      totalRje: nets.rjeNet,
    }
    try {
      eventBus.emit('adjustment:created', {
        wpCode: WP_CODE,
        entryType: 'AJE',
        amount: Math.abs(nets.onaAje),
        accountCode: primaryCode.value,
        accountName: '其他非流动资产',
        description: `I5-3 其他非流动资产账项净额 ${nets.onaAje}`,
        ...payload,
      } as any)
      window.dispatchEvent(new CustomEvent('adjustment:created', { detail: payload }))
    } catch { /* silent */ }
  }

  function saveNote(): void {
    if (!onSave) return
    onSave(NOTE_KEY, auditNote.value)
  }

  function saveConclusion(): void {
    if (!onSave) return
    onSave(CONCLUSION_KEY, auditConclusion.value)
  }

  function saveAndSync(): void {
    _persist()
    saveNote()
    saveConclusion()
    publishAdjustment()
  }

  function pushToA13(rowIds?: string[]): void {
    const targets = rowIds?.length
      ? rows.value.filter((r) => rowIds.includes(r.rowId))
      : rows.value.filter(
          (r) => r.category !== '报表调整' && (r.debitAmount || r.creditAmount),
        )
    if (!targets.length) {
      lastPushMsg.value = '无可推送行（报表调整默认不推，或未填金额）'
      return
    }
    const items = targets.map((r) => ({
      wpCode: WP_CODE,
      entryType: entryTypeFromCategory(String(r.category)),
      description: r.description,
      reportItem: r.reportItem,
      accountCode: r.accountCode,
      accountName: r.accountName,
      debitAmount: r.debitAmount,
      creditAmount: r.creditAmount,
      debit: r.debitAmount,
      credit: r.creditAmount,
      indexRef: r.indexRef || 'I5-3',
    }))
    try {
      eventBus.emit('a13:push-misstatement', {
        items,
        wpCode: WP_CODE,
        source: 'I5-3',
        timestamp: Date.now(),
      })
      window.dispatchEvent(new CustomEvent('a13:push-misstatement', {
        detail: { wpCode: WP_CODE, source: 'I5-3', entries: items },
      }))
      lastPushMsg.value = `已推送 ${targets.length} 行至 A13`
    } catch {
      lastPushMsg.value = '推送失败'
    }
  }

  function resolveAuditYear(): number | null {
    const prop = params.auditYear?.value
    if (prop != null && Number.isFinite(Number(prop)) && Number(prop) >= 1900) {
      return Number(prop)
    }
    return null
  }

  async function pushToAdjustmentModule(): Promise<number> {
    const projectId = params.projectId.value
    if (!projectId || isReadonly.value) return 0
    if (!isBalanced.value) {
      lastSyncMsg.value = '借贷不平衡，无法推送至调整分录模块'
      return 0
    }
    const year = resolveAuditYear()
    if (year == null) {
      lastSyncMsg.value = '未设置审计年度，无法推送调整分录'
      return 0
    }
    const pending = rows.value.filter(
      (r) =>
        !r.sourceGroupId
        && (Math.abs(r.debitAmount) > 0.005 || Math.abs(r.creditAmount) > 0.005),
    )
    if (!pending.length) {
      lastSyncMsg.value = '无可推送分录（可能已同步或未填金额）'
      return 0
    }

    const groups = new Map<string, I5AdjustmentRow[]>()
    for (const row of pending) {
      const key = `${row.entryType || entryTypeFromCategory(String(row.category))}||${row.description || row.rowId}`
      groups.set(key, [...(groups.get(key) || []), row])
    }

    let pushed = 0
    let missingAccountGroups = 0
    let list = [...rows.value]
    for (const lines of groups.values()) {
      const debit = lines.reduce((s, r) => s + r.debitAmount, 0)
      const credit = lines.reduce((s, r) => s + r.creditAmount, 0)
      if (Math.abs(debit - credit) >= BALANCE_TOLERANCE) continue
      // 科目必须来自本行或本项目报表取数口径；不能再用不存在的 1911 补位。
      if (lines.some((r) => !String(r.accountCode || primaryCode.value || '').trim())) {
        missingAccountGroups++
        continue
      }
      try {
        const et = entryTypeFromCategory(String(lines[0].category))
        const res: any = await api.post(
          adjPaths.create(projectId),
          {
            adjustment_type: et === 'RJE' ? 'rje' : 'aje',
            year,
            company_code: 'default',
            description: `[I5] ${lines[0].description || '其他非流动资产调整'}`,
            line_items: lines.map((r) => ({
              standard_account_code: r.accountCode || primaryCode.value,
              account_name: r.accountName || undefined,
              debit_amount: r.debitAmount,
              credit_amount: r.creditAmount,
            })),
          },
          { _silent: true } as any,
        )
        const groupId = res?.entry_group_id ?? res?.data?.entry_group_id ?? res?.id
        if (!groupId) continue
        const id = String(groupId)
        list = list.map((r) =>
          lines.some((l) => l.rowId === r.rowId) ? { ...r, sourceGroupId: id } : r,
        )
        pushed++
      } catch {
        lastSyncMsg.value = '底稿已保存，但部分分录未能同步至集中模块'
      }
    }
    if (pushed > 0) {
      _persist(list)
      publishAdjustment()
      eventBus.emit('adjustment:updated')
      const skipped = groupBalanceIssues.value.length
      lastSyncMsg.value = skipped
        ? `已推送 ${pushed} 笔；另有 ${skipped} 组「调整事项」组内不平衡已跳过`
        : `已推送 ${pushed} 笔至调整分录模块`
    } else if (groupBalanceIssues.value.length) {
      lastSyncMsg.value = `无可推送：有 ${groupBalanceIssues.value.length} 组「调整事项」组内借贷不平衡`
    } else if (missingAccountGroups) {
      lastSyncMsg.value = `无可推送：有 ${missingAccountGroups} 组分录缺少科目，且本项目报表取数口径中没有其他非流动资产科目`
    }
    if (pushed > 0 && missingAccountGroups) {
      lastSyncMsg.value = `${lastSyncMsg.value}；另有 ${missingAccountGroups} 组缺少科目已跳过`
    }
    return pushed
  }

  async function syncFromAdjustmentModule(): Promise<number> {
    const projectId = params.projectId.value
    if (!projectId || isReadonly.value) return 0
    syncing.value = true
    lastSyncMsg.value = ''
    try {
      const year = resolveAuditYear()
    if (year == null) {
      lastSyncMsg.value = '未设置审计年度，无法推送调整分录'
      return 0
    }
      const res: any = await api.get(adjPaths.list(projectId), {
        params: { year, page: 1, page_size: 200 },
        _silent: true,
      } as any)
      const items = res?.data?.data?.items ?? res?.data?.items ?? res?.items ?? []
      if (!Array.isArray(items)) {
        lastSyncMsg.value = '未获取到调整分录'
        return 0
      }

      const imported: I5AdjustmentRow[] = []
      const existingGroupIds = new Set(
        rows.value.map((r) => r.sourceGroupId).filter(Boolean) as string[],
      )

      for (const item of items) {
        const lines = item.line_items || item.lines || []
        const hasRelated = lines.some((li: any) =>
          isI5RelatedAccount(li.standard_account_code || li.account_code, primaryCodes.value),
        )
        if (!hasRelated) continue
        const hasCore = lines.some((li: any) =>
          isOnaAccount(String(li.standard_account_code || li.account_code || ''), primaryCodes.value),
        )
        if (!hasCore) continue

        const groupId = String(item.entry_group_id || item.id || '')
        if (groupId && existingGroupIds.has(groupId)) continue

        const et = String(item.adjustment_type || item.type || '').toLowerCase().includes('rje')
          ? 'RJE'
          : 'AJE'
        const desc = String(item.description || item.adjustment_no || '调整分录模块同步').replace(
          /^\[I5\]\s*/,
          '',
        )
        for (const li of lines) {
          const code = String(li.standard_account_code || li.account_code || '')
          imported.push(_normalizeRow({
            description: desc,
            category: et === 'RJE' ? '报表调整' : '账项调整',
            entryType: et,
            accountCode: code,
            accountName: li.account_name || '',
            debitAmount: parseAmt(li.debit_amount ?? li.debit),
            creditAmount: parseAmt(li.credit_amount ?? li.credit),
            indexRef: '调整分录模块',
            remark: '来自调整分录模块',
            sourceGroupId: groupId || undefined,
            reportItem: reportItemForAccount(code, primaryCodes.value),
            noteItem: '其他非流动资产',
          }, imported.length))
        }
      }

      if (!imported.length) {
        lastSyncMsg.value = primaryCodes.value.length
          ? `调整分录模块中无含 ${primaryCodes.value.join('、')} 其他非流动资产的相关分录`
          : '本项目报表取数口径中没有其他非流动资产科目，无法从调整分录模块识别相关分录'
        return 0
      }
      _persist([...rows.value, ...imported])
      publishAdjustment()
      lastSyncMsg.value = `已从模块同步 ${imported.length} 行`
      return imported.length
    } catch {
      lastSyncMsg.value = '同步失败'
      return 0
    } finally {
      syncing.value = false
    }
  }

  function seedCurrentPortionReclass(
    candidates: Array<{ projectName: string; amount: number; indexRef?: string; remainingMonths?: number }>,
  ): number {
    if (isReadonly.value) return 0
    let added = 0
    const existingDescs = new Set(rows.value.map((r) => r.description))
    for (const c of candidates) {
      const lines = buildI5CurrentPortionReclassDraft({ ...c, primaryAccountCode: primaryCode.value })
      if (!lines.length) continue
      if (existingDescs.has(lines[0].description)) continue
      const monthsHint = c.remainingMonths != null ? `剩余${c.remainingMonths}月` : ''
      rows.value.push(...lines.map((l, i) => _normalizeRow({
        ...l,
        remark: monthsHint ? `${l.remark}；${monthsHint}` : l.remark,
      }, rows.value.length + i)))
      existingDescs.add(lines[0].description)
      added += lines.length
    }
    if (added) _persist()
    return added
  }

  /** 从 I5-2 明细按到期日/剩余月数筛选一年内到期候选并生成 RJE 草稿 */
  function seedCurrentPortionFromDetail(
    detailRows: any[],
    asOfYear?: number | null,
  ): number {
    if (isReadonly.value) return 0
    const candidates = extractI5CurrentPortionCandidates(detailRows, asOfYear)
    if (!candidates.length) return 0
    return seedCurrentPortionReclass(
      candidates.map((c) => ({
        projectName: c.projectName,
        amount: c.amount,
        remainingMonths: c.remainingMonths,
        indexRef: 'I5-2',
      })),
    )
  }

  function seedExpenseReclass(opts: {
    projectName: string
    amount: number
    indexRef?: string
  }): number {
    if (isReadonly.value) return 0
    const lines = buildI5ExpenseReclassDraft({ ...opts, primaryAccountCode: primaryCode.value })
    if (!lines.length) return 0
    if (rows.value.some((r) => r.description === lines[0].description)) return 0
    rows.value.push(...lines.map((l, i) => _normalizeRow(l, rows.value.length + i)))
    _persist()
    return lines.length
  }

  function suggestConclusionTemplate(): string {
    if (!rows.value.length) {
      return '本期其他非流动资产未见需调整事项，调整分录汇总表无分录。'
    }
    if (!isBalanced.value) {
      return '调整分录尚未借贷平衡，请先修正后再形成结论。'
    }
    const aje = onaAjeNet.value
    const rje = onaRjeNet.value
    const label = primaryCodes.value.length ? `${primaryCodes.value.join('、')} ` : ''
    return `上述其他非流动资产相关调整分录依据充分、整表借贷平衡；${label}账项净额 ${aje.toLocaleString('zh-CN')}、报表重分类净额 ${rje.toLocaleString('zh-CN')}，已回写 I5-1 / 可推送 A13。`
  }

  return {
    rows,
    auditNote,
    auditConclusion,
    syncing,
    lastSyncMsg,
    lastPushMsg,
    debitTotal,
    creditTotal,
    balanceDiff,
    isBalanced,
    groupBalanceIssues,
    ajeNet,
    rjeNet,
    onaAjeNet,
    onaRjeNet,
    projectNameOptions,
    categoryOptions: I5_CATEGORY_OPTIONS,
    accountOptions,
    primaryAccountCodes: primaryCodes,
    addRow,
    removeRow,
    updateCell,
    saveNote,
    saveConclusion,
    saveAndSync,
    publishAdjustment,
    pushToA13,
    pushToAdjustmentModule,
    syncFromAdjustmentModule,
    seedCurrentPortionReclass,
    seedCurrentPortionFromDetail,
    seedExpenseReclass,
    suggestConclusionTemplate,
    load,
  }
}

export default useI5Adjustment

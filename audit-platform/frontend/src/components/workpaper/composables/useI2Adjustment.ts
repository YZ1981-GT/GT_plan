/**
 * useI2Adjustment — I2-3 开发支出调整分录汇总
 *
 * 对齐源 xlsx「开发支出调整分录汇总表 I2-3」：
 * 调整事项说明 / 类别(账项·报表·其他) / 报表项目 / 科目名称 / 附注项目 /
 * 借方调整金额 / 贷方调整金额 / 索引 / 备注
 *
 * 联动：
 * - EventBus adjustment:created → I2 审定表 AJE/RJE（开发支出科目）
 * - 中央调整分录模块双向同步（含开发支出科目的完整分录组）
 * - a13:push-misstatement（账项调整）
 * - 兼容旧存档 I2-3-entries（date/account/debit/credit/summary/entryType）
 *
 * 开发支出的科目码来自本项目报表取数口径（`primaryAccountCodes`，宿主从 render 下发的
 * `tb_source_codes` 取）；未下发时用标准码 1704（account_chart 实证）。
 */
import {
  ref,
  computed,
  watch,
  onMounted,
  onBeforeUnmount,
  getCurrentInstance,
  type Ref,
  type ComputedRef,
} from 'vue'
import { api } from '@/services/apiProxy'
import { adjustments as adjPaths } from '@/services/apiPaths/accounting'
import { eventBus } from '@/utils/eventBus'
import { I2_GROSS_FALLBACK_STANDARD, I2_WRONG_LEGACY_ACCOUNT } from './i2AccountScope'

export type I2AdjCategory = '账项调整' | '报表调整' | '其他'

export interface I2AdjustmentRow {
  rowId: string
  seq: number
  description: string
  category: I2AdjCategory | string
  entryType: 'AJE' | 'RJE' | ''
  reportItem: string
  accountCode: string
  accountName: string
  noteItem: string
  debitAmount: number
  creditAmount: number
  indexRef: string
  remark: string
  /** 兼容旧字段 */
  summary?: string
  debit?: number
  credit?: number
  account?: string
  date?: string
  sourceGroupId?: string
}

const ROWS_KEY = 'I2-3-rows'
const LEGACY_ENTRIES_KEY = 'I2-3-entries'
const NOTE_KEY = 'I2-3-audit-note'
const CONCLUSION_KEY = 'I2-3-audit-conclusion'
const AJE_NET_KEY = 'I2-3-aje-net'
const RJE_NET_KEY = 'I2-3-rje-net'
const WP_CODE = 'I2'
const BALANCE_TOLERANCE = 0.01

/**
 * 中央模块：开发支出的常见对方科目（只作预筛；是否导入还要看分录里有没有开发支出科目）。
 * 名称按 account_chart：5301 研发支出、6604 研发费用、6602 / 5602 管理费用。
 */
const I2_RELATED_PREFIXES = [
  '1701', // 转入无形资产
  '5301', // 研发支出
  '6604', // 研发费用（费用化转出）
  '6602', // 管理费用
  '5602', // 管理费用（小企业会计准则科目表）
  '1002',
  '2202',
  '2211',
]

export const I2_CATEGORY_OPTIONS: readonly I2AdjCategory[] = ['账项调整', '报表调整', '其他']

/** 对方科目选项；开发支出本身的选项按报表口径码在组合函数里补在最前面 */
const I2_ADJ_BASE_ACCOUNT_OPTIONS = [
  { code: '1701', name: '无形资产' },
  { code: '5301', name: '研发支出' },
  { code: '6604', name: '研发费用' },
  { code: '6602', name: '管理费用' },
  { code: '5602', name: '管理费用' },
  { code: '1002', name: '银行存款' },
  { code: '2202', name: '应付账款' },
  { code: '2211', name: '应付职工薪酬' },
  { code: '1221', name: '其他应收款' },
  { code: '4104', name: '利润分配' },
] as const

/** 科目下拉：开发支出（报表口径码）在前，其后是常见对方科目 */
export function buildI2AdjAccountOptions(primaryCodes: readonly string[]): Array<{ code: string; name: string }> {
  const dynamic = primaryCodes.map((code) => ({ code, name: '开发支出' }))
  const seen = new Set(dynamic.map((item) => item.code))
  return [...dynamic, ...I2_ADJ_BASE_ACCOUNT_OPTIONS.filter((item) => !seen.has(item.code))]
}

export function yearFromI2Responses(allResponses?: Map<string, any> | null): number | null {
  if (!allResponses) return null
  for (const key of ['I2-cutoff-date', 'I2-3-cutoff', 'I2-bs-date']) {
    const item = allResponses.get(key)
    const raw = item?.remark ?? item?.conclusion ?? item
    if (!raw) continue
    const text = typeof raw === 'string' ? raw : String(raw)
    const m = text.match(/(\d{4})/)
    if (m) {
      const y = Number(m[1])
      if (Number.isFinite(y) && y >= 1900) return y
    }
  }
  return null
}

export function resolveI2AuditYear(opts: {
  propYear?: number | null | undefined
  runtimeYear?: number | string | null | undefined
  allResponses?: Map<string, any> | null
  now?: Date
}): number {
  const prop = Number(opts.propYear)
  if (Number.isFinite(prop) && prop >= 1900) return Math.trunc(prop)
  const runtime = Number(opts.runtimeYear)
  if (Number.isFinite(runtime) && runtime >= 1900) return Math.trunc(runtime)
  const fromResp = yearFromI2Responses(opts.allResponses)
  if (fromResp != null) return fromResp
  return (opts.now ?? new Date()).getFullYear()
}

function generateRowId(): string {
  return `i2a-${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`
}

export function categoryFromLegacy(raw: {
  category?: string
  entryType?: string
}): I2AdjCategory {
  const cat = String(raw.category || '').trim()
  if ((I2_CATEGORY_OPTIONS as readonly string[]).includes(cat)) return cat as I2AdjCategory
  if (cat === '重分类调整') return '报表调整'
  const legacy = String(raw.entryType || '').toUpperCase()
  if (legacy === 'RJE' || cat.includes('报表') || cat.includes('重分类')) return '报表调整'
  if (cat.includes('其他')) return '其他'
  return '账项调整'
}

export function entryTypeFromCategory(category: string): 'AJE' | 'RJE' {
  return category === '报表调整' ? 'RJE' : 'AJE'
}

function parseAmt(v: unknown): number {
  if (v == null || v === '') return 0
  const n = Number(v)
  return Number.isFinite(n) ? n : 0
}

function isI2RelatedAccount(code: string, primaryCodes: readonly string[]): boolean {
  const c = String(code || '')
  return [...primaryCodes, ...I2_RELATED_PREFIXES].some((p) => c === p || c.startsWith(p))
}

function isDevExAccount(code: string, primaryCodes: readonly string[]): boolean {
  const c = String(code || '')
  return primaryCodes.some((p) => c === p || c.startsWith(p)) || c.includes('开发支出')
}

function entryTypeFromModule(t: string | undefined): 'AJE' | 'RJE' {
  const text = String(t || '').toLowerCase()
  if (text.includes('rje') || text.includes('报表') || text.includes('重分类')) return 'RJE'
  return 'AJE'
}

function categoryFromEntryType(et: 'AJE' | 'RJE'): I2AdjCategory {
  return et === 'RJE' ? '报表调整' : '账项调整'
}

function reportItemForAccount(code: string, primaryCodes: readonly string[]): string {
  if (isDevExAccount(code, primaryCodes)) return '开发支出'
  if (code.startsWith('1701')) return '无形资产'
  if (code.startsWith('6604')) return '研发费用'
  if (code.startsWith('6602') || code.startsWith('5602')) return '管理费用'
  return ''
}

export function useI2Adjustment(params: {
  wpId: Ref<string>
  projectId: Ref<string>
  allResponses: Ref<Map<string, any>>
  /** 本项目报表取数口径里「开发支出」的标准科目码；不传时用标准码 1704 */
  primaryAccountCodes?: Ref<readonly string[]> | ComputedRef<readonly string[]>
  isReadonly?: Ref<boolean>
  auditYear?: Ref<number | null | undefined> | ComputedRef<number | null | undefined>
  onSave?: (itemId: string, value: any) => void
}) {
  const { allResponses, onSave } = params
  const isReadonly = params.isReadonly ?? ref(false)
  const primaryCodes = computed(() => {
    const list = params.primaryAccountCodes ? params.primaryAccountCodes.value : [I2_GROSS_FALLBACK_STANDARD]
    return [...new Set((list || []).map((code) => String(code ?? '').trim()).filter(Boolean))]
  })
  const primaryCode = computed(() => primaryCodes.value[0] || '')
  const accountOptions = computed(() => buildI2AdjAccountOptions(primaryCodes.value))
  const codesLabel = computed(() => primaryCodes.value.join('、'))

  function resolveAccountCode(raw: any): string {
    const stored = String(raw.accountCode ?? '').trim()
    // 旧版本地新增行的默认码 1717 不存在：换成本项目开发支出科目（没有口径码时留空，由推送时拦下）。
    // 从调整分录模块同步来的行（带 sourceGroupId）照原样显示，那是模块里的真实科目。
    if (stored === I2_WRONG_LEGACY_ACCOUNT && !raw.sourceGroupId) return primaryCode.value
    if (stored) return stored
    const name = String(raw.accountName || raw.account || '')
    const known = accountOptions.value.find((o) => o.name === name || name.includes(o.name))
    return known?.code || ''
  }

  const rows = ref<I2AdjustmentRow[]>([])
  const auditNote = ref('')
  const auditConclusion = ref('')
  const syncing = ref(false)
  const lastSyncMsg = ref('')
  const lastPushMsg = ref('')

  function _getJson(itemId: string): any {
    const item = allResponses.value.get(itemId)
    if (!item) return null
    const raw = item.remark ?? item.conclusion ?? item
    if (!raw) return null
    if (typeof raw === 'object') return raw
    try {
      return JSON.parse(raw as string)
    } catch {
      return null
    }
  }

  function _getString(itemId: string): string {
    const item = allResponses.value.get(itemId)
    return String(item?.remark ?? item?.conclusion ?? (typeof item === 'string' ? item : '') ?? '')
  }

  function _normalizeRow(raw: any, idx: number): I2AdjustmentRow {
    const category = categoryFromLegacy(raw)
    const entryType = entryTypeFromCategory(category)
    const accountCode = resolveAccountCode(raw)
    const known = accountOptions.value.find((o) => o.code === accountCode)
    const debitAmount = parseAmt(raw.debitAmount ?? raw.debit)
    const creditAmount = parseAmt(raw.creditAmount ?? raw.credit)
    const description = String(raw.description ?? raw.summary ?? '')
    const accountName = String(raw.accountName || raw.account || known?.name || '')
    return {
      rowId: raw.rowId || generateRowId(),
      seq: idx + 1,
      description,
      category,
      entryType,
      reportItem: String(raw.reportItem ?? (reportItemForAccount(accountCode, primaryCodes.value) || '开发支出')),
      accountCode,
      accountName,
      noteItem: String(raw.noteItem ?? ''),
      debitAmount,
      creditAmount,
      indexRef: String(raw.indexRef ?? raw.refIndex ?? 'I2-3'),
      remark: String(raw.remark ?? ''),
      summary: description,
      debit: debitAmount,
      credit: creditAmount,
      account: accountName,
      date: String(raw.date ?? ''),
      sourceGroupId: raw.sourceGroupId ? String(raw.sourceGroupId) : undefined,
    }
  }

  function _toPersistShape(list: I2AdjustmentRow[]) {
    return list.map((r, i) => ({
      ...r,
      seq: i + 1,
      debit: r.debitAmount,
      credit: r.creditAmount,
      summary: r.description,
      account: r.accountName,
      entryType: entryTypeFromCategory(String(r.category)),
    }))
  }

  function load(): void {
    let parsed = _getJson(ROWS_KEY)
    if (!Array.isArray(parsed)) parsed = _getJson(LEGACY_ENTRIES_KEY)
    if (Array.isArray(parsed)) {
      rows.value = parsed.map((r, i) => _normalizeRow(r, i))
    } else {
      rows.value = []
    }
    auditNote.value = _getString(NOTE_KEY)
    auditConclusion.value = _getString(CONCLUSION_KEY)
  }

  watch(allResponses, () => load(), { immediate: true })

  const debitTotal = computed(() => rows.value.reduce((s, r) => s + r.debitAmount, 0))
  const creditTotal = computed(() => rows.value.reduce((s, r) => s + r.creditAmount, 0))
  const balanceDiff = computed(() => debitTotal.value - creditTotal.value)
  /**
   * @formula Σ 借方合计 = Σ 贷方合计（容差 0.01）
   * @name 借贷平衡校验
   * @category logic_check
   * @sheet I2-3
   * @id i2-3.debit-credit-balance
   * @order 10
   * @source 调整分录借贷平衡（isBalanced）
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

  function _netsFromList(list: I2AdjustmentRow[]) {
    let ajeNet = 0
    let rjeNet = 0
    for (const r of list) {
      if (!isDevExAccount(r.accountCode, primaryCodes.value) && r.accountName !== '开发支出') continue
      const net = r.debitAmount - r.creditAmount
      if (r.category === '报表调整' || r.entryType === 'RJE') rjeNet += net
      else ajeNet += net
    }
    return { ajeNet, rjeNet }
  }

  const ajeNet = computed(() => _netsFromList(rows.value).ajeNet)
  const rjeNet = computed(() => _netsFromList(rows.value).rjeNet)

  function _writeNets(n: ReturnType<typeof _netsFromList>) {
    if (!onSave) return
    for (const [key, val] of [[AJE_NET_KEY, n.ajeNet], [RJE_NET_KEY, n.rjeNet]] as const) {
      onSave(key, val)
      const existing = allResponses.value.get(key) || { item_id: key, conclusion: null, remark: null }
      allResponses.value.set(key, { ...existing, item_id: key, remark: String(val) })
    }
  }

  function _persist(list?: I2AdjustmentRow[]): void {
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
  }

  function addRow(adjustType: 'AJE' | 'RJE' = 'AJE'): void {
    if (isReadonly.value) return
    const category = categoryFromEntryType(adjustType)
    rows.value.push({
      rowId: generateRowId(),
      seq: rows.value.length + 1,
      description: '',
      category,
      entryType: adjustType,
      reportItem: '开发支出',
      accountCode: primaryCode.value,
      accountName: '开发支出',
      noteItem: '',
      debitAmount: 0,
      creditAmount: 0,
      indexRef: 'I2-3',
      remark: '',
    })
    _persist()
  }

  /** 从其他检查表一键生成调整草稿 */
  function addDraftRow(partial: Partial<I2AdjustmentRow> & { description: string }): void {
    if (isReadonly.value) return
    const entryType = partial.entryType === 'RJE' ? 'RJE' : 'AJE'
    rows.value.push({
      rowId: generateRowId(),
      seq: rows.value.length + 1,
      description: partial.description,
      category: partial.category || categoryFromEntryType(entryType),
      entryType,
      reportItem: partial.reportItem || '开发支出',
      accountCode: resolveAccountCode({ accountCode: partial.accountCode || primaryCode.value }),
      accountName: partial.accountName || '开发支出',
      noteItem: partial.noteItem || '',
      debitAmount: Number(partial.debitAmount) || 0,
      creditAmount: Number(partial.creditAmount) || 0,
      indexRef: partial.indexRef || 'I2',
      remark: partial.remark || '来源:检查异常一键生成',
      sourceGroupId: partial.sourceGroupId,
    })
    _persist()
  }

  function removeRow(rowId: string): void {
    if (isReadonly.value) return
    const idx = rows.value.findIndex((r) => r.rowId === rowId)
    if (idx < 0) return
    rows.value.splice(idx, 1)
    _persist()
  }

  function updateCell(rowId: string, field: string, value: any): void {
    if (isReadonly.value) return
    const row = rows.value.find((r) => r.rowId === rowId)
    if (!row) return
    if (field === 'debit' || field === 'debitAmount') {
      row.debitAmount = parseAmt(value)
    } else if (field === 'credit' || field === 'creditAmount') {
      row.creditAmount = parseAmt(value)
    } else if (field === 'category') {
      row.category = String(value)
      row.entryType = entryTypeFromCategory(String(value))
    } else if (field === 'entryType') {
      row.entryType = value === 'RJE' ? 'RJE' : 'AJE'
      row.category = categoryFromEntryType(row.entryType)
    } else if (field === 'accountCode') {
      row.accountCode = String(value ?? '')
      const known = accountOptions.value.find((o) => o.code === row.accountCode)
      if (known) row.accountName = known.name
      if (!row.reportItem) row.reportItem = reportItemForAccount(row.accountCode, primaryCodes.value)
    } else if (field === 'description' || field === 'summary') {
      row.description = String(value ?? '')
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
      source: 'I2-3',
      rows: rows.value,
      debitTotal: debitTotal.value,
      creditTotal: creditTotal.value,
      isBalanced: isBalanced.value,
      ajeNet: nets.ajeNet,
      rjeNet: nets.rjeNet,
    }
    try {
      eventBus.emit('adjustment:created', {
        wpCode: WP_CODE,
        entryType: 'AJE',
        amount: Math.abs(nets.ajeNet),
        accountCode: primaryCode.value,
        accountName: '开发支出',
        description: `I2-3 开发支出账项净额 ${nets.ajeNet}`,
        ...payload,
      } as any)
      window.dispatchEvent(new CustomEvent('adjustment:created', { detail: payload }))
    } catch {
      /* silent */
    }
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
      indexRef: r.indexRef || 'I2-3',
    }))
    try {
      eventBus.emit('a13:push-misstatement', {
        items,
        wpCode: WP_CODE,
        source: 'I2-3',
        timestamp: Date.now(),
      })
      window.dispatchEvent(new CustomEvent('a13:push-misstatement', {
        detail: { wpCode: WP_CODE, source: 'I2-3', entries: items },
      }))
      lastPushMsg.value = `已推送 ${targets.length} 行至 A13`
    } catch {
      lastPushMsg.value = '推送失败'
    }
  }

  async function pushToAdjustmentModule(): Promise<number> {
    const projectId = params.projectId.value
    if (!projectId || isReadonly.value) return 0
    if (!isBalanced.value) {
      lastSyncMsg.value = '借贷不平衡，无法推送至调整分录模块'
      return 0
    }
    const year = resolveI2AuditYear({
      propYear: params.auditYear?.value,
      allResponses: allResponses.value,
    })
    if (!Number.isFinite(year) || year < 1900) {
      lastSyncMsg.value = '缺少审计年度，无法推送至调整分录模块'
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

    const groups = new Map<string, I2AdjustmentRow[]>()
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
      // 科目必须来自本行或本项目开发支出科目；旧版占位码 1717 已在读回时换掉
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
            description: `[I2] ${lines[0].description || '开发支出调整'}`,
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
      lastSyncMsg.value = `无可推送：有 ${missingAccountGroups} 组分录缺少科目，且本项目报表取数口径中没有开发支出科目`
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
      const year = resolveI2AuditYear({
        propYear: params.auditYear?.value,
        allResponses: allResponses.value,
      })
      const res: any = await api.get(adjPaths.list(projectId), {
        params: { year, page: 1, page_size: 200 },
        _silent: true,
      } as any)
      const items = res?.data?.data?.items ?? res?.data?.items ?? res?.items ?? []
      if (!Array.isArray(items)) {
        lastSyncMsg.value = '未获取到调整分录'
        return 0
      }

      const imported: I2AdjustmentRow[] = []
      for (const item of items) {
        const lines = item.line_items || item.lines || []
        const hasRelated = lines.some((li: any) =>
          isI2RelatedAccount(li.standard_account_code || li.account_code, primaryCodes.value),
        )
        if (!hasRelated) continue
        const hasCore = lines.some((li: any) => {
          const c = String(li.standard_account_code || li.account_code || '')
          return isDevExAccount(c, primaryCodes.value)
        })
        if (!hasCore) continue

        const groupId = String(item.entry_group_id || item.id || '')
        const et = entryTypeFromModule(item.adjustment_type || item.type)
        const desc = String(item.description || item.adjustment_no || '调整分录模块同步').replace(
          /^\[I2\]\s*/,
          '',
        )
        for (const li of lines) {
          const accountCode = String(li.standard_account_code || li.account_code || '')
          imported.push(
            _normalizeRow(
              {
                rowId: `${groupId}-${imported.length}`,
                description: desc,
                category: categoryFromEntryType(et),
                entryType: et,
                reportItem: reportItemForAccount(accountCode, primaryCodes.value),
                accountCode,
                accountName: li.account_name || accountCode,
                debitAmount: li.debit_amount,
                creditAmount: li.credit_amount,
                indexRef: '调整分录模块',
                remark: '来自调整分录模块',
                sourceGroupId: groupId,
              },
              imported.length,
            ),
          )
        }
      }

      const manual = rows.value.filter((r) => !r.sourceGroupId)
      _persist([...manual, ...imported])
      lastSyncMsg.value = imported.length
        ? `已同步 ${imported.length} 行`
        : primaryCodes.value.length
          ? `调整分录模块中无含 ${codesLabel.value} 开发支出的相关分录`
          : '本项目报表取数口径中没有开发支出科目，无法从调整分录模块识别相关分录'
      return imported.length
    } catch {
      lastSyncMsg.value = '同步失败，请稍后重试'
      return 0
    } finally {
      syncing.value = false
    }
  }

  function saveNote(note: string): void {
    auditNote.value = note
    onSave?.(NOTE_KEY, note)
  }

  function saveConclusion(text: string): void {
    auditConclusion.value = text
    onSave?.(CONCLUSION_KEY, text)
  }

  function saveAndPublish(): void {
    _persist()
    publishAdjustment()
  }

  function onModuleUpdated() {
    if (!isReadonly.value && params.projectId.value) {
      void syncFromAdjustmentModule()
    }
  }

  if (getCurrentInstance()) {
    onMounted(() => {
      eventBus.on('adjustment:updated', onModuleUpdated)
    })
    onBeforeUnmount(() => {
      eventBus.off('adjustment:updated', onModuleUpdated)
    })
  }

  return {
    rows,
    auditNote,
    auditConclusion,
    debitTotal,
    creditTotal,
    balanceDiff,
    isBalanced,
    groupBalanceIssues,
    ajeNet,
    rjeNet,
    syncing,
    lastSyncMsg,
    lastPushMsg,
    categoryOptions: I2_CATEGORY_OPTIONS,
    accountOptions,
    primaryAccountCodes: primaryCodes,
    addRow,
    addDraftRow,
    removeRow,
    updateCell,
    load,
    saveAndPublish,
    publishAdjustment,
    pushToA13,
    pushToAdjustmentModule,
    syncFromAdjustmentModule,
    saveNote,
    saveConclusion,
  }
}

export default useI2Adjustment

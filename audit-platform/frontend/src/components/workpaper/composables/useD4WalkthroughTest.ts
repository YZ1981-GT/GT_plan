/**
 * useD4WalkthroughTest — D4-14 营业收入发生检查表（穿行测试）composable
 *
 * 多维穿行测试矩阵：每笔交易 × 7个证据链维度
 * 支持维度级OCR、自动一致性校验、D4-12联动、序时账导入、AI穿行分析
 *
 * Spec: .kiro/specs/d4-14-walkthrough-test/
 *
 * 抽凭回填 / 挂凭导入 / 撤销 / 年审阶段预审行只读走共享回填函数 `useVoucherCheckFill`：一个样本一个事项，
 * 按分录指纹去重，行元数据 `_gt` 随事项 JSON 落库（spec voucher-identity-writeback-and-audit-phase 任务 10）。
 */
import { ref, computed, watch, onBeforeUnmount, type Ref } from 'vue'
import { registerPendingFlusher } from '@/components/workpaper/sync/pendingWrites'
import { parseNum } from './useD4FormulaEngine'
import { legacyIdentity, useVoucherCheckFill, withRowMeta, type PreparedItem } from './shared/voucherCheckFill'

// ═══════════════════════════════════════════════════════════════════════════════
// 1.1.1 — Types
// ═══════════════════════════════════════════════════════════════════════════════

export interface VoucherDimension {
  month: string
  customerName: string  // D4-14 物理列 B（路线A受管补字段）
  date: string
  number: string
  productName: string
  quantity: string
  amount: number
  accountingDate: string
  attachmentId?: string
  attachmentName?: string
  ocrStatus?: 'none' | 'processing' | 'done' | 'failed'
}

export interface ContractDimension {
  date: string  // D4-14 物理列 H 合同日期（路线A受管补字段）
  number: string
  productName: string
  amount: number
  approver: string
  confirmor: string
  refD4ContractId?: string
  attachmentId?: string
  attachmentName?: string
  ocrStatus?: 'none' | 'processing' | 'done' | 'failed'
}

export interface DeliveryDimension {
  date: string
  number: string  // D4-14 物理列 K 出库编号（路线A受管补字段）
  productName: string
  quantity: string  // D4-14 物理列 M 出库数量（路线A受管补字段）
  amount: number
  warehouseKeeper: string
  shippingApprover: string  // D4-14 物理列 O 发货审批人（路线A受管补字段）
  attachmentId?: string
  attachmentName?: string
  ocrStatus?: 'none' | 'processing' | 'done' | 'failed'
}

export interface ShippingDimension {
  date: string
  number: string  // D4-14 物理列 Q 运输编号（路线A受管补字段）
  productName: string
  quantity: string  // D4-14 物理列 R 运输数量（路线A受管补字段）
  amount: number
  company: string  // D4-14 物理列 S 运输公司（路线A受管补字段）
  address: string  // D4-14 物理列 T 运输地址（路线A受管补字段）
  attachmentId?: string
  attachmentName?: string
  ocrStatus?: 'none' | 'processing' | 'done' | 'failed'
}

export interface ReceiptDimension {
  date: string
  productName: string
  quantity: string  // D4-14 物理列 W 签收数量（路线A受管补字段）
  amount: number
  signer: string  // D4-14 物理列 Y 签收人（路线A受管补字段）
  sealType: string  // D4-14 物理列 Z 盖章类型（路线A受管补字段）
  sealEntity: string  // D4-14 物理列 AA 盖章单位（路线A受管补字段）
  attachmentId?: string
  attachmentName?: string
  ocrStatus?: 'none' | 'processing' | 'done' | 'failed'
}

export interface InvoiceDimension {
  date: string
  number: string
  productName: string  // D4-14 物理列 AD 发票品名（路线A受管补字段）
  quantity: string  // D4-14 物理列 AE 发票数量（路线A受管补字段）
  amount: number
  attachmentId?: string
  attachmentName?: string
  ocrStatus?: 'none' | 'processing' | 'done' | 'failed'
}

export interface OtherDimension {
  description: string
  indexNo: string
  anomalyNote: string  // D4-14 物理列 AK 是否异常（路线A受管补字段，人工录入；可选，不参与完整性判定）
  attachmentId?: string
  attachmentName?: string
  ocrStatus?: 'none' | 'processing' | 'done' | 'failed'
}

export interface FieldMatchStatus {
  isConsistent: boolean
  values: { dimension: string; value: string | number }[]
  mismatchDimensions: string[]
}

export interface ConsistencyResult {
  amountMatch: FieldMatchStatus
  productNameMatch: FieldMatchStatus
  dateMatch: FieldMatchStatus
  score: number
}

export interface TransactionItem {
  id: string
  indexNo: string
  label: string
  voucher: VoucherDimension
  contract: ContractDimension
  delivery: DeliveryDimension
  shipping: ShippingDimension
  receipt: ReceiptDimension
  invoice: InvoiceDimension
  other: OtherDimension
  consistencyScore: number
  consistencyDetails: ConsistencyResult | null
  conclusion: '无异常' | '存在差异已解释' | '存在重大异常' | ''
  isAnomalous: boolean
  aiAnalysis?: string
}

export interface SamplingParams {
  testPopulation: string
  specificItems: string
  samplingPopulation: string
  samplingMethod: string
  targetSampleSize: number
}

export interface UseD4WalkthroughTestOptions {
  wpId: Ref<string>
  projectId: Ref<string>
  allResponses: Ref<Map<string, any>>
  isReadonly: Ref<boolean>
}

// ═══════════════════════════════════════════════════════════════════════════════
// 1.1.2 — DIMENSION_GROUPS 常量
// ═══════════════════════════════════════════════════════════════════════════════

export const DIMENSION_GROUPS = [
  {
    key: 'voucher',
    label: '记账凭证',
    fields: [
      { key: 'month', label: '月份', type: 'text' },
      { key: 'customerName', label: '客户名称', type: 'text' },
      { key: 'date', label: '日期', type: 'date' },
      { key: 'number', label: '编号', type: 'text' },
      { key: 'productName', label: '品名', type: 'text' },
      { key: 'quantity', label: '数量', type: 'text' },
      { key: 'amount', label: '金额', type: 'number' },
      { key: 'accountingDate', label: '记账日期', type: 'date' },
    ],
  },
  {
    key: 'contract',
    label: '销售合同',
    fields: [
      { key: 'date', label: '日期', type: 'date' },
      { key: 'number', label: '编号', type: 'text' },
      { key: 'productName', label: '品名', type: 'text' },
      { key: 'amount', label: '金额', type: 'number' },
      { key: 'approver', label: '签发审批', type: 'text' },
      { key: 'confirmor', label: '签收确认', type: 'text' },
    ],
  },
  {
    key: 'delivery',
    label: '出库单',
    fields: [
      { key: 'date', label: '日期', type: 'date' },
      { key: 'number', label: '编号', type: 'text' },
      { key: 'productName', label: '品名', type: 'text' },
      { key: 'quantity', label: '数量', type: 'text' },
      { key: 'amount', label: '金额', type: 'number' },
      { key: 'warehouseKeeper', label: '仓库保管员', type: 'text' },
      { key: 'shippingApprover', label: '发货审批人', type: 'text' },
    ],
  },

  {
    key: 'shipping',
    label: '运输单',
    fields: [
      { key: 'date', label: '日期', type: 'date' },
      { key: 'number', label: '编号', type: 'text' },
      { key: 'productName', label: '品名', type: 'text' },
      { key: 'quantity', label: '运输数量', type: 'text' },
      { key: 'amount', label: '金额', type: 'number' },
      { key: 'company', label: '运输公司', type: 'text' },
      { key: 'address', label: '运输地址', type: 'text' },
    ],
  },
  {
    key: 'receipt',
    label: '签收单',
    fields: [
      { key: 'date', label: '日期', type: 'date' },
      { key: 'productName', label: '品名', type: 'text' },
      { key: 'quantity', label: '数量', type: 'text' },
      { key: 'amount', label: '金额', type: 'number' },
      { key: 'signer', label: '签收人', type: 'text' },
      { key: 'sealType', label: '盖章类型', type: 'text' },
      { key: 'sealEntity', label: '盖章单位', type: 'text' },
    ],
  },
  {
    key: 'invoice',
    label: '发票',
    fields: [
      { key: 'date', label: '日期', type: 'date' },
      { key: 'number', label: '编号', type: 'text' },
      { key: 'productName', label: '品名', type: 'text' },
      { key: 'quantity', label: '数量', type: 'text' },
      { key: 'amount', label: '金额', type: 'number' },
    ],
  },
  {
    key: 'other',
    label: '其他支持性文件',
    fields: [
      { key: 'description', label: '文件描述', type: 'textarea' },
      { key: 'indexNo', label: '索引号', type: 'text' },
      { key: 'anomalyNote', label: '是否异常', type: 'text', optional: true },
    ],
  },
] as const


// ═══════════════════════════════════════════════════════════════════════════════
// 1.1.5 — 一致性引擎纯函数
// ═══════════════════════════════════════════════════════════════════════════════

/** 维度 key 与金额字段的映射（other 无 amount） */
const AMOUNT_DIMENSIONS: { key: keyof TransactionItem; label: string }[] = [
  { key: 'voucher', label: '记账凭证' },
  { key: 'contract', label: '销售合同' },
  { key: 'delivery', label: '出库单' },
  { key: 'shipping', label: '运输单' },
  { key: 'receipt', label: '签收单' },
  { key: 'invoice', label: '发票' },
]

/** 维度 key 与品名字段的映射（路线A补 invoice.productName 后纳入比对） */
const PRODUCT_NAME_DIMENSIONS: { key: keyof TransactionItem; label: string }[] = [
  { key: 'voucher', label: '记账凭证' },
  { key: 'contract', label: '销售合同' },
  { key: 'delivery', label: '出库单' },
  { key: 'shipping', label: '运输单' },
  { key: 'receipt', label: '签收单' },
  { key: 'invoice', label: '发票' },
]

/** 维度 key 与日期字段的映射 */
const DATE_DIMENSIONS: { key: keyof TransactionItem; dimDateField: string; label: string }[] = [
  { key: 'voucher', dimDateField: 'date', label: '记账凭证' },
  { key: 'delivery', dimDateField: 'date', label: '出库单' },
  { key: 'shipping', dimDateField: 'date', label: '运输单' },
  { key: 'receipt', dimDateField: 'date', label: '签收单' },
  { key: 'invoice', dimDateField: 'date', label: '发票' },
]

/**
 * 比较各维度的金额字段。只比较已填充（amount > 0）的维度。
 * 需要 2+ 个维度有金额才进行比对。
 */
export function compareAmounts(item: TransactionItem): FieldMatchStatus {
  const values: { dimension: string; value: number }[] = []
  for (const dim of AMOUNT_DIMENSIONS) {
    const amount = (item[dim.key] as any).amount as number
    if (amount && amount !== 0) {
      values.push({ dimension: dim.label, value: amount })
    }
  }
  if (values.length < 2) {
    return { isConsistent: true, values, mismatchDimensions: [] }
  }
  const baseValue = values[0].value
  const mismatchDimensions: string[] = []
  for (const v of values) {
    if (v.value !== baseValue) {
      mismatchDimensions.push(v.dimension)
    }
  }

  // 如果有不一致的维度，把第一个维度也加入（因为不确定谁是"正确的"）
  if (mismatchDimensions.length > 0 && !mismatchDimensions.includes(values[0].dimension)) {
    // 检查是否所有非第一个值都相同但与第一个不同
    const otherValues = values.slice(1)
    const allOthersSame = otherValues.every(v => v.value === otherValues[0].value)
    if (allOthersSame && otherValues[0].value !== baseValue) {
      mismatchDimensions.unshift(values[0].dimension)
    }
  }
  return {
    isConsistent: mismatchDimensions.length === 0,
    values: values as { dimension: string; value: string | number }[],
    mismatchDimensions,
  }
}

/**
 * 比较各维度的品名字段。只比较已填充（非空字符串）的维度。
 */
export function compareProductNames(item: TransactionItem): FieldMatchStatus {
  const values: { dimension: string; value: string }[] = []
  for (const dim of PRODUCT_NAME_DIMENSIONS) {
    const productName = (item[dim.key] as any).productName as string
    if (productName && productName.trim() !== '') {
      values.push({ dimension: dim.label, value: productName.trim() })
    }
  }
  if (values.length < 2) {
    return { isConsistent: true, values, mismatchDimensions: [] }
  }
  const baseValue = values[0].value
  const mismatchDimensions: string[] = []
  for (const v of values) {
    if (v.value !== baseValue) {
      mismatchDimensions.push(v.dimension)
    }
  }
  if (mismatchDimensions.length > 0 && !mismatchDimensions.includes(values[0].dimension)) {
    const otherValues = values.slice(1)
    const allOthersSame = otherValues.every(v => v.value === otherValues[0].value)
    if (allOthersSame && otherValues[0].value !== baseValue) {
      mismatchDimensions.unshift(values[0].dimension)
    }
  }
  return {
    isConsistent: mismatchDimensions.length === 0,
    values: values as { dimension: string; value: string | number }[],
    mismatchDimensions,
  }
}


/**
 * 比较各维度的日期字段。只比较已填充（非空字符串）的维度。
 */
export function compareDates(item: TransactionItem): FieldMatchStatus {
  const values: { dimension: string; value: string }[] = []
  for (const dim of DATE_DIMENSIONS) {
    const dateVal = (item[dim.key] as any)[dim.dimDateField] as string
    if (dateVal && dateVal.trim() !== '') {
      values.push({ dimension: dim.label, value: dateVal.trim() })
    }
  }
  if (values.length < 2) {
    return { isConsistent: true, values, mismatchDimensions: [] }
  }
  const baseValue = values[0].value
  const mismatchDimensions: string[] = []
  for (const v of values) {
    if (v.value !== baseValue) {
      mismatchDimensions.push(v.dimension)
    }
  }
  if (mismatchDimensions.length > 0 && !mismatchDimensions.includes(values[0].dimension)) {
    const otherValues = values.slice(1)
    const allOthersSame = otherValues.every(v => v.value === otherValues[0].value)
    if (allOthersSame && otherValues[0].value !== baseValue) {
      mismatchDimensions.unshift(values[0].dimension)
    }
  }
  return {
    isConsistent: mismatchDimensions.length === 0,
    values: values as { dimension: string; value: string | number }[],
    mismatchDimensions,
  }
}

/**
 * 综合计算一致性结果。分数 = (匹配的字段类型数 / 可比较的字段类型总数) * 100
 * 字段类型共3种：amount, productName, date
 */
export function computeConsistency(item: TransactionItem): ConsistencyResult {
  const amountMatch = compareAmounts(item)
  const productNameMatch = compareProductNames(item)
  const dateMatch = compareDates(item)

  let comparableCount = 0
  let matchingCount = 0

  // 只有有2+维度有值的字段类型才参与评分
  if (amountMatch.values.length >= 2) {
    comparableCount++
    if (amountMatch.isConsistent) matchingCount++
  }
  if (productNameMatch.values.length >= 2) {
    comparableCount++
    if (productNameMatch.isConsistent) matchingCount++
  }
  if (dateMatch.values.length >= 2) {
    comparableCount++
    if (dateMatch.isConsistent) matchingCount++
  }

  const score = comparableCount === 0 ? 0 : Math.round((matchingCount / comparableCount) * 100)

  return { amountMatch, productNameMatch, dateMatch, score }
}


// ═══════════════════════════════════════════════════════════════════════════════
// 1.1.6 — isDimensionComplete 纯函数
// ═══════════════════════════════════════════════════════════════════════════════

/**
 * 判断维度是否已填完所有必填字段（排除附件字段）。
 * 字符串类型字段：非空
 * 数字类型字段：非零
 */
export function isDimensionComplete(dimension: any, dimensionKey: string): boolean {
  const group = DIMENSION_GROUPS.find(g => g.key === dimensionKey)
  if (!group) return false

  for (const field of group.fields) {
    // 可选字段（如 other.anomalyNote 人工录入的异常标记）不参与完整性判定
    if ((field as { optional?: boolean }).optional) continue
    const val = dimension[field.key]
    if (field.type === 'number') {
      if (!val || val === 0) return false
    } else {
      if (!val || (typeof val === 'string' && val.trim() === '')) return false
    }
  }
  return true
}

// ═══════════════════════════════════════════════════════════════════════════════
// 1.1.10 — mapD4ContractToDimension（D4-12 合同 → 销售合同维度映射）
// ═══════════════════════════════════════════════════════════════════════════════

/**
 * 从 D4-12 ContractInspectionItem 映射到销售合同维度字段。
 * 只填充 number, productName, amount，不影响其他字段。
 */
export function mapD4ContractToDimension(contract: {
  id?: string
  contractNo?: string
  serviceContent?: string
  contractAmount?: number
}): Partial<ContractDimension> {
  return {
    number: contract.contractNo || '',
    productName: contract.serviceContent || '',
    amount: parseNum(contract.contractAmount),
    refD4ContractId: contract.id || '',
  }
}


// ═══════════════════════════════════════════════════════════════════════════════
// 1.1.11 — mapLedgerToTransaction（序时账条目 → TransactionItem 映射）
// ═══════════════════════════════════════════════════════════════════════════════

/**
 * 序时账穿透接口（`GET /ledger/entries/{科目}*`）的分录 → 导入弹窗行。收入确认在贷方：只列贷方有发生额的分录，
 * 金额取贷方发生额（借方冲回不列，避免把退货 / 结转当成收入凭证）。
 */
export function ledgerEntriesForImport(items: unknown): Array<{ date: string; voucherNo: string; summary: string; amount: number }> {
  if (!Array.isArray(items)) return []
  return items
    .filter((it: any) => parseNum(it?.credit_amount) > 0)
    .map((it: any) => ({
      date: String(it.voucher_date ?? '').slice(0, 10),
      voucherNo: String(it.voucher_no ?? ''),
      summary: String(it.summary ?? ''),
      amount: parseNum(it.credit_amount),
    }))
}

/**
 * 从序时账条目创建 TransactionItem，预填充记账凭证维度。
 * 其他维度保持默认空值。
 */
export function mapLedgerToTransaction(entry: {
  date?: string
  voucherNo?: string
  summary?: string
  amount?: number
}): TransactionItem {
  return {
    id: `t-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`,
    indexNo: '',  // 由 reindexItems 统一编号
    label: entry.summary || '',
    voucher: {
      month: '',
      customerName: '',
      date: entry.date || '',
      number: entry.voucherNo || '',
      productName: '',
      quantity: '',
      amount: parseNum(entry.amount),
      accountingDate: '',
    },
    contract: { date: '', number: '', productName: '', amount: 0, approver: '', confirmor: '' },
    delivery: { date: '', number: '', productName: '', quantity: '', amount: 0, warehouseKeeper: '', shippingApprover: '' },
    shipping: { date: '', number: '', productName: '', quantity: '', amount: 0, company: '', address: '' },
    receipt: { date: '', productName: '', quantity: '', amount: 0, signer: '', sealType: '', sealEntity: '' },
    invoice: { date: '', number: '', productName: '', quantity: '', amount: 0 },
    other: { description: '', indexNo: '', anomalyNote: '' },
    consistencyScore: 0,
    consistencyDetails: null,
    conclusion: '',
    isAnomalous: false,
  }
}

// ═══════════════════════════════════════════════════════════════════════════════
// 1.1.12 — mapOcrToDimension（OCR extracted_fields → 指定维度字段映射）
// ═══════════════════════════════════════════════════════════════════════════════

/**
 * 将 OCR 提取的字段映射到指定维度，只填属于该维度的字段。
 * 不属于目标维度的字段被忽略。
 */
export function mapOcrToDimension(
  extractedFields: Record<string, any>,
  dimensionKey: string,
): Record<string, any> {
  const group = DIMENSION_GROUPS.find(g => g.key === dimensionKey)
  if (!group) return {}

  const validKeys = new Set<string>(group.fields.map(f => f.key))
  const result: Record<string, any> = {}

  for (const [key, val] of Object.entries(extractedFields)) {
    if (validKeys.has(key) && val != null && val !== '') {
      result[key] = val
    }
  }
  return result
}


// ═══════════════════════════════════════════════════════════════════════════════
// 1.1.13 — collectAiContext（收集所有已填维度数据用于 AI 分析）
// ═══════════════════════════════════════════════════════════════════════════════

/**
 * 收集 TransactionItem 中所有已填充维度的数据用于 AI 分析。
 * 一个维度被视为"已填充"当至少有一个非附件字段有值。
 */
export function collectAiContext(item: TransactionItem): Record<string, any> {
  const context: Record<string, any> = {
    indexNo: item.indexNo,
    label: item.label,
    dimensions: {} as Record<string, any>,
  }

  for (const group of DIMENSION_GROUPS) {
    const dim = item[group.key as keyof TransactionItem] as any
    if (!dim) continue

    // 检查维度是否有任何已填充的非附件字段
    let hasData = false
    const dimData: Record<string, any> = {}

    for (const field of group.fields) {
      const val = dim[field.key]
      if (field.type === 'number') {
        if (val && val !== 0) {
          hasData = true
          dimData[field.key] = val
        }
      } else {
        if (val && typeof val === 'string' && val.trim() !== '') {
          hasData = true
          dimData[field.key] = val
        }
      }
    }

    if (hasData) {
      context.dimensions[group.key] = {
        label: group.label,
        ...dimData,
      }
    }
  }

  // 附加一致性结果（如果有）
  if (item.consistencyDetails) {
    context.consistency = {
      score: item.consistencyScore,
      amountConsistent: item.consistencyDetails.amountMatch.isConsistent,
      productNameConsistent: item.consistencyDetails.productNameMatch.isConsistent,
      dateConsistent: item.consistencyDetails.dateMatch.isConsistent,
    }
  }

  if (item.conclusion) {
    context.conclusion = item.conclusion
  }

  return context
}


// ═══════════════════════════════════════════════════════════════════════════════
// 抽凭回填 / 挂凭导入（共享回填函数，spec voucher-identity-writeback-and-audit-phase 任务 10）
// ═══════════════════════════════════════════════════════════════════════════════

/** 空事项（新增事项与抽凭回填共用） */
function emptyTransaction(label: string): TransactionItem {
  return {
      id: `t-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`,
      indexNo: '',
      label,
      voucher: { month: '', customerName: '', date: '', number: '', productName: '', quantity: '', amount: 0, accountingDate: '' },
      contract: { date: '', number: '', productName: '', amount: 0, approver: '', confirmor: '' },
      delivery: { date: '', number: '', productName: '', quantity: '', amount: 0, warehouseKeeper: '', shippingApprover: '' },
      shipping: { date: '', number: '', productName: '', quantity: '', amount: 0, company: '', address: '' },
      receipt: { date: '', productName: '', quantity: '', amount: 0, signer: '', sealType: '', sealEntity: '' },
      invoice: { date: '', number: '', productName: '', quantity: '', amount: 0 },
      other: { description: '', indexNo: '', anomalyNote: '' },
      consistencyScore: 0,
      consistencyDetails: null,
      conclusion: '',
      isAnomalous: false,
  }
}

/** 旧事项（没有 `_gt`）的身份：记账凭证维度的编号 + 日期 + 金额 */
export function transactionLegacyKey(t: TransactionItem): string | null {
  return legacyIdentity({ voucherNo: t.voucher?.number, voucherDate: t.voucher?.date, amount: t.voucher?.amount })
}

function dimensionFilled(dim: unknown, skip: readonly string[] = []): boolean {
  if (!dim || typeof dim !== 'object') return false
  return Object.entries(dim as Record<string, unknown>)
    .some(([k, v]) => !skip.includes(k) && v !== '' && v !== 0 && v != null && v !== 'none')
}

/** 事项上是否已填了核对内容（替换 / 撤销前先确认）；回填只写记账凭证的编号 / 日期 / 金额与对方科目说明 */
export function hasWalkthroughContent(t: TransactionItem): boolean {
  return !!String(t.conclusion ?? '').trim()
    || (['contract', 'delivery', 'shipping', 'receipt', 'invoice'] as const).some(k => dimensionFilled(t[k]))
    || dimensionFilled(t.voucher, ['number', 'date', 'amount'])
    || dimensionFilled(t.other, ['description'])
}

/**
 * 共享回填函数的待写入项 → 穿行测试事项：一个样本一个事项（对方科目按后端配对拼接，policy=join），
 * 收入类以贷方发生额为发生额优先；引擎标异常 → 事项异常。
 */
export function mapSampleToTransaction(item: PreparedItem): TransactionItem {
  const s = item.sample as PreparedItem['sample'] & { summary?: string | null; abnormal?: boolean }
  const t = emptyTransaction(String(s.voucherNo || s.summary || '抽样凭证'))
  t.isAnomalous = !!s.abnormal
  t.voucher.number = String(s.voucherNo ?? '')
  t.voucher.date = String(s.voucherDate ?? '')
  t.voucher.amount = parseNum(item.creditAmount) || parseNum(item.debitAmount)
  if (item.counterpartAccount) {
    const name = item.counterpartAccountName && item.counterpartAccountName !== item.counterpartAccount
      ? ` ${item.counterpartAccountName}` : ''
    t.other.description = `对方科目：${item.counterpartAccount}${name}`
  }
  const result = computeConsistency(t)
  t.consistencyScore = result.score
  t.consistencyDetails = result
  return t
}

/** 读入事项列表：行元数据 `_gt` 按共享回填函数的形状透传（不合法的丢弃） */
function parseTransactions(remark: string | null | undefined): TransactionItem[] {
  if (!remark) return []
  try {
    const parsed = JSON.parse(remark)
    if (!Array.isArray(parsed)) return []
    return parsed.map(({ _gt, ...rest }: any) => withRowMeta(rest as TransactionItem, { _gt }))
  } catch {
    return []
  }
}

// ═══════════════════════════════════════════════════════════════════════════════
// Composable 主体
// ═══════════════════════════════════════════════════════════════════════════════

export function useD4WalkthroughTest(options: UseD4WalkthroughTestOptions) {
  const { wpId, projectId, allResponses, isReadonly } = options

  const transactions = ref<TransactionItem[]>([])
  const samplingParams = ref<SamplingParams>({
    testPopulation: '',
    specificItems: '',
    samplingPopulation: '',
    samplingMethod: '',
    targetSampleSize: 0,
  })
  const auditNote = ref('')
  const auditConclusion = ref('')

  let debounceTimer: ReturnType<typeof setTimeout> | null = null

  // 抽凭回填 / 挂凭导入 / 撤销 / 年审阶段预审行只读：共享回填函数（一个样本一个事项）
  const voucherFill = useVoucherCheckFill<TransactionItem>({
    projectId,
    tables: transactions,
    policy: 'join',
    readonly: isReadonly,
    mapSampleToRow: item => mapSampleToTransaction(item),
    persist: () => persistNow(),
    hasUserContent: hasWalkthroughContent,
    afterChange: (_key, rows) => rows.forEach((t, i) => { t.indexNo = `D4-14-${i + 1}` }),
    legacy: transactionLegacyKey,
  })

  // ─── 1.1.3 Load ────────────────────────────────────────────────────────

  function loadTransactions() {
    transactions.value = parseTransactions(allResponses.value.get('D4-14-transactions')?.remark)
    voucherFill.markLoaded()
  }

  function loadSampling() {
    const resp = allResponses.value.get('D4-14-sampling')
    if (resp?.remark) {
      try {
        const parsed = JSON.parse(resp.remark)
        if (parsed && typeof parsed === 'object') {
          samplingParams.value = { ...samplingParams.value, ...parsed }
          return
        }
      } catch { /* ignore */ }
    }
  }

  // ─── 1.1.9 Audit Note / Conclusion ─────────────────────────────────────

  function loadNoteConclusion() {
    auditNote.value = allResponses.value.get('D4-14-note')?.remark || ''
    auditConclusion.value = allResponses.value.get('D4-14-conclusion')?.remark || ''
  }


  watch(() => allResponses.value.get('D4-14-transactions')?.remark, () => loadTransactions(), { immediate: true })
  watch(() => allResponses.value.get('D4-14-sampling')?.remark, () => loadSampling(), { immediate: true })
  watch(() => allResponses.value.get('D4-14-note')?.remark, () => loadNoteConclusion(), { immediate: true })

  // ─── 1.1.4 reindexItems ────────────────────────────────────────────────

  function reindexItems() {
    transactions.value.forEach((item, i) => {
      item.indexNo = `D4-14-${i + 1}`
    })
  }

  // ─── 1.1.3 CRUD ────────────────────────────────────────────────────────

  function addTransaction(label: string): TransactionItem {
    const item = emptyTransaction(label)
    transactions.value.push(item)
    reindexItems()
    persistAll()
    return item
  }

  function removeTransaction(id: string) {
    if (isReadonly.value) return
    // 年审阶段的预审事项只读（不可删）
    const target = transactions.value.find(t => t.id === id)
    if (target && voucherFill.isRowLocked(target)) return
    transactions.value = transactions.value.filter(t => t.id !== id)
    reindexItems()
    persistAll()
  }

  function updateDimension(id: string, dimKey: string, field: string, value: any) {
    if (isReadonly.value) return
    const item = transactions.value.find(t => t.id === id)
    // 年审阶段的预审事项只读（不可改）
    if (!item || voucherFill.isRowLocked(item)) return
    const dim = item[dimKey as keyof TransactionItem] as any
    if (!dim) return
    dim[field] = value

    // 重新计算一致性
    const result = computeConsistency(item)
    item.consistencyScore = result.score
    item.consistencyDetails = result

    persistAll()
  }


  // ─── 1.1.9 Audit note/conclusion update ────────────────────────────────

  function updateAuditNote(val: string) {
    if (isReadonly.value) return
    auditNote.value = val
    persistMeta()
  }

  function updateAuditConclusion(val: string) {
    if (isReadonly.value) return
    auditConclusion.value = val
    persistMeta()
  }

  function updateSamplingParams(params: Partial<SamplingParams>) {
    if (isReadonly.value) return
    Object.assign(samplingParams.value, params)
    persistAll()
  }

  // ─── 1.1.7 Computed stats ──────────────────────────────────────────────

  /**
   * @formula Σ 各事项凭证金额
   * @name 检查金额合计
   * @category 计算
   * @sheet D4-14
   * @id d4-14.total-voucher-amount
   * @order 20
   * @source 穿行测试已检查事项的凭证金额合计（totalVoucherAmount）
   */
  const totalVoucherAmount = computed(() =>
    transactions.value.reduce((sum, t) => sum + parseNum(t.voucher.amount), 0),
  )

  /** 营业收入审定合计：从 D4-2(主营)+D4-3(其他) 聚合，与 D4-12 合同检查 totalRevenueAudited 同口径 */
  const totalRevenueAudited = computed(() => {
    let total = 0
    // D4-2 主营：SUM(months) + auditAdjustment
    const d2resp = allResponses.value.get('D4-2-rows')
    if (d2resp?.remark) {
      try {
        const rows = JSON.parse(d2resp.remark)
        if (Array.isArray(rows)) {
          for (const r of rows) {
            const months = Array.isArray(r.months) ? r.months.map(parseNum) : []
            total += months.reduce((s: number, v: number) => s + v, 0) + parseNum(r.auditAdjustment)
          }
        }
      } catch { /* silent */ }
    }
    // D4-3 其他：currentAudited 优先，否则 currentUnadjusted + currentAdjustment
    const d3resp = allResponses.value.get('D4-3-rows')
    if (d3resp?.remark) {
      try {
        const rows = JSON.parse(d3resp.remark)
        if (Array.isArray(rows)) {
          for (const r of rows) {
            total += r.currentAudited != null
              ? parseNum(r.currentAudited)
              : parseNum(r.currentUnadjusted) + parseNum(r.currentAdjustment)
          }
        }
      } catch { /* silent */ }
    }
    return total
  })

  /**
   * @formula 检查金额合计 ÷ 营业收入审定合计 × 100%（最高 100%）
   * @name 检查比例
   * @category 计算
   * @sheet D4-14
   * @id d4-14.coverage-rate
   * @order 30
   * @source 分母为 D4-2 主营与 D4-3 其他业务审定合计，为 0 时记 0，低于 60% 标红（coverageRate、totalRevenueAudited）
   */
  const coverageRate = computed(() => {
    const periodRevenue = totalRevenueAudited.value
    if (periodRevenue <= 0) return 0
    return Math.min((totalVoucherAmount.value / periodRevenue) * 100, 100)
  })

  /**
   * @formula 异常笔数 ÷ 已检查笔数 × 100%
   * @name 异常率
   * @category 计算
   * @sheet D4-14
   * @id d4-14.anomaly-rate
   * @order 10
   * @source 穿行测试标记异常的事项笔数除以已检查事项笔数，没有事项时为 0（anomalyRate）
   * @owner useD4WalkthroughTest
   */
  const anomalyRate = computed(() => {
    const total = transactions.value.length
    if (total === 0) return 0
    const anomalous = transactions.value.filter(t => t.isAnomalous).length
    return (anomalous / total) * 100
  })

  /**
   * @formula 已检查事项笔数 ÷ 目标样本量 × 100%（最高 100%）
   * @name 抽样进度
   * @category 计算
   * @sheet D4-14
   * @id d4-14.sampling-progress
   * @order 40
   * @source 未设目标样本量时为 0（samplingProgress）
   */
  const samplingProgress = computed(() => {
    const target = samplingParams.value.targetSampleSize
    if (!target || target <= 0) return 0
    return Math.min((transactions.value.length / target) * 100, 100)
  })


  // ─── 1.1.8 Persistence (debounce 2s) ───────────────────────────────────

  function persistAll() {
    allResponses.value.set('D4-14-transactions', {
      item_id: 'D4-14-transactions',
      conclusion: null,
      remark: JSON.stringify(voucherFill.guardPersist(transactions.value)),
    })
    allResponses.value.set('D4-14-sampling', {
      item_id: 'D4-14-sampling',
      conclusion: null,
      remark: JSON.stringify(samplingParams.value),
    })
    persistMeta()
  }

  function persistMeta() {
    allResponses.value.set('D4-14-note', {
      item_id: 'D4-14-note',
      conclusion: null,
      remark: auditNote.value,
    })
    allResponses.value.set('D4-14-conclusion', {
      item_id: 'D4-14-conclusion',
      conclusion: null,
      remark: auditConclusion.value,
    })
    debounceSave()
  }

  function debounceSave() {
    if (debounceTimer) clearTimeout(debounceTimer)
    debounceTimer = setTimeout(() => { debounceTimer = null; flushSave() }, 2000)
  }

  function flushSave() {
    const keys = ['D4-14-transactions', 'D4-14-sampling', 'D4-14-note', 'D4-14-conclusion']
    const items = keys.map(k => allResponses.value.get(k)).filter(Boolean)
    window.dispatchEvent(new CustomEvent('d4:save-items', { detail: { items } }))
  }

  function flushPendingSave() {
    if (!debounceTimer) return
    clearTimeout(debounceTimer)
    debounceTimer = null
    flushSave()
  }

  registerPendingFlusher(flushPendingSave)

  /** 立即落库（抽凭回填 / 挂凭导入 / 撤销这类一次性操作，不等防抖） */
  function persistNow() {
    persistAll()
    if (debounceTimer) { clearTimeout(debounceTimer); debounceTimer = null }
    flushSave()
  }

  onBeforeUnmount(flushPendingSave)

  // ─── Return ────────────────────────────────────────────────────────────

  return {
    transactions,
    samplingParams,
    auditNote,
    auditConclusion,
    totalVoucherAmount,
    coverageRate,
    anomalyRate,
    samplingProgress,
    addTransaction,
    removeTransaction,
    updateDimension,
    updateAuditNote,
    updateAuditConclusion,
    updateSamplingParams,
    reindexItems,
    loadTransactions,
    flushSave: flushPendingSave, // 保持父宿主 API；仅有待存 debounce 时写盘并先清 timer
    // 抽凭回填 / 挂凭导入 / 撤销 / 年审阶段预审行只读（共享回填函数）
    onEngineFilled: voucherFill.onEngineFilled,
    onAttachImported: voucherFill.onAttachImported,
    onUndoRequest: voucherFill.onUndoRequest,
    isVoucherRowLocked: voucherFill.isRowLocked,
    voucherFillReady: voucherFill.ready,
  }
}

export default useD4WalkthroughTest

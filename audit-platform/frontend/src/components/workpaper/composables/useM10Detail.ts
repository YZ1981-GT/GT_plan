/**
 * useM10Detail — M10-2 明细表 composable
 *
 * Spec: .kiro/specs/m10-other-equity-instruments/
 * Task: 3.4
 * Requirements: 3.1-3.5
 *
 * 职责：
 * - 动态行管理：按工具类型（永续债/优先股/转股特征）分组，每组可动态增行
 * - 30列宽表拆分为3个区段Tab：工具信息/发行赎回/分派
 * - 权益类贷方期末：期末=期初+本期发行(净额)-本期赎回/转换
 * - 使用 calcDetailEndBalance, calcNetIssuance from useM10FormulaEngine
 * - 与M10-1审定表合计交叉验证
 *
 * 科目：4401 其他权益工具（**贷方/权益类！期末=期初+贷方-借方**）
 * 45×30结构，13公式
 */
import { computed, ref, type ComputedRef } from 'vue'
import { ElMessageBox } from 'element-plus'
import {
  calcDetailEndBalance,
  calcNetIssuance,
  calcSubtotal,
} from './useM10FormulaEngine'
import type { useM10FormData } from './useM10FormData'

// ─── Types ───────────────────────────────────────────────────────────────────

/** 明细表区段Tab */
export type M10DetailTab = 'instrumentInfo' | 'issuanceRedemption' | 'distribution'

/** 工具类型分组 */
export type M10InstrumentType = 'perpetualBond' | 'preferredStock' | 'convertible'

/** M10-2 明细表行数据（30列结构） */
export interface M10DetailRow {
  /** 行唯一标识 */
  key: string
  /** 工具类型分组 */
  instrumentType: M10InstrumentType

  // ─── 区段1: 工具信息（10列） ───
  /** 工具名称 */
  instrumentName: string
  /** 发行日期 */
  issueDate: string
  /** 票面金额/面值 */
  faceValue: number
  /** 票面利率/股息率(%) */
  couponRate: number
  /** 存续期限/到期日 */
  maturityDate: string
  /** 是否可赎回 */
  isRedeemable: boolean
  /** 是否可转股 */
  isConvertible: boolean
  /** 转股价格 */
  conversionPrice: number
  /** 付息/分派方式 */
  distributionMethod: string
  /** 备注 */
  remark: string

  // ─── 区段2: 发行赎回（10列） ───
  /** 期初余额（贷方余额） */
  beginning: number
  /** 本期发行总额 */
  grossIssuance: number
  /** 发行费用 */
  issuanceCost: number
  /** 本期发行净额（公式=总额-费用） */
  netIssuance: number
  /** 本期赎回金额 */
  redemption: number
  /** 本期转换金额 */
  conversion: number
  /** 本期减少合计（赎回+转换） */
  totalReduction: number
  /** 期末余额（公式=期初+净发行-减少合计，权益类贷方！） */
  endBalance: number
  /** 未审期末 */
  unadjustedEnd: number
  /** 审定期末（=未审+AJE+RJE） */
  auditedEnd: number

  // ─── 区段3: 分派（10列） ───
  /** AJE净影响 */
  ajeAmount: number
  /** RJE净影响 */
  rjeAmount: number
  /** 本期应付利息/股息 */
  interestDue: number
  /** 本期已付利息/股息 */
  interestPaid: number
  /** 累计未付利息/股息 */
  accruedUnpaid: number
  /** 递延利息标记 */
  isDeferrable: boolean
  /** 是否已递延 */
  isDeferred: boolean
  /** 递延期数 */
  deferralPeriods: number
  /** 权益/负债分类（CAS37判定结果） */
  classification: 'equity' | 'liability' | ''
  /** 分派备注 */
  distributionRemark: string
}

/** 分组小计 */
export interface M10DetailSubtotal {
  beginning: number
  grossIssuance: number
  issuanceCost: number
  netIssuance: number
  redemption: number
  conversion: number
  totalReduction: number
  endBalance: number
  auditedEnd: number
}

// ─── Constants ───────────────────────────────────────────────────────────────

/** 区段Tab定义 */
export const M10_DETAIL_TABS = [
  { key: 'instrumentInfo' as const, label: '工具信息' },
  { key: 'issuanceRedemption' as const, label: '发行赎回' },
  { key: 'distribution' as const, label: '分派' },
] as const

/** 工具类型分组定义 */
export const M10_INSTRUMENT_TYPES = [
  { key: 'perpetualBond' as const, label: '永续债' },
  { key: 'preferredStock' as const, label: '优先股' },
  { key: 'convertible' as const, label: '转股特征工具' },
] as const

/**
 * 明细行落库的键（`M10-2-row-{n}-data` 条目 remark 里的 JSON），顺序固定。
 * 后端 `app/services/m10_detail_rows.STORED_FIELDS` 必须逐项相同（两侧对同一份样例断言）。
 */
export const M10_DETAIL_STORED_FIELDS = [
  'key', 'instrumentType', 'instrumentName', 'issueDate', 'faceValue', 'couponRate',
  'maturityDate', 'isRedeemable', 'isConvertible', 'conversionPrice', 'distributionMethod',
  'beginning', 'grossIssuance', 'issuanceCost', 'redemption', 'conversion',
  'unadjustedEnd', 'ajeAmount', 'rjeAmount', 'interestDue', 'interestPaid',
  'accruedUnpaid', 'isDeferrable', 'isDeferred', 'deferralPeriods', 'classification',
  'remark', 'distributionRemark',
] as const satisfies readonly (keyof M10DetailRow)[]

const ROW_ITEM_PREFIX = 'M10-2-row-'
const PAGE_ROW_ITEM = /^M10-2-row-([0-9]+)-data$/
const LEGACY_ROW_ITEM = /^M10-2-row-([0-9]+)$/

/** 第 position 行（从 1 起）的条目键。 */
export function m10DetailItemId(position: number): string {
  return `M10-2-row-${position}-data`
}

/** 页面行 → 落库 JSON 对象（只含 M10_DETAIL_STORED_FIELDS，公式列不存）。 */
export function toStoredM10DetailRow(row: M10DetailRow): Record<string, unknown> {
  return Object.fromEntries(M10_DETAIL_STORED_FIELDS.map(field => [field, row[field]]))
}

function storedNumber(value: unknown): number {
  const normalized = typeof value === 'string' ? value.replace(/[%,]/g, '').trim() : value
  const parsed = Number(normalized)
  return Number.isFinite(parsed) ? parsed : 0
}

function storedBoolean(value: unknown): boolean {
  return value === true || value === 1 || ['1', 'true', 'yes', '是'].includes(String(value).toLowerCase())
}

function storedInstrumentType(value: unknown): M10InstrumentType {
  const text = String(value ?? '')
  if (text === 'preferredStock' || text.includes('优先股')) return 'preferredStock'
  if (text === 'convertible' || text.includes('转股') || text.includes('可转换')) return 'convertible'
  return 'perpetualBond'
}

/** 将页面原生 remark/camelCase 与旧导入 conclusion/snake_case 统一为页面行。 */
export function normalizeM10StoredDetailRow(raw: unknown, fallbackKey: string): M10DetailRow | null {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null
  const source = raw as Record<string, unknown>
  const instrumentType = storedInstrumentType(source.instrumentType ?? source.instrument_type)
  const beginning = storedNumber(source.beginning ?? source.period_begin)
  const grossIssuance = storedNumber(source.grossIssuance ?? source.issued_this_period)
  const issuanceCost = storedNumber(source.issuanceCost)
  const redemption = storedNumber(source.redemption ?? source.redeemed_this_period)
  const conversion = storedNumber(source.conversion)
  const netIssuance = calcNetIssuance(grossIssuance, issuanceCost)
  const totalReduction = redemption + conversion
  const importedEnd = source.endBalance ?? source.period_end
  const endBalance = importedEnd == null
    ? calcDetailEndBalance(beginning, netIssuance, totalReduction)
    : storedNumber(importedEnd)
  const ajeAmount = storedNumber(source.ajeAmount)
  const rjeAmount = storedNumber(source.rjeAmount)
  const unadjustedEnd = storedNumber(source.unadjustedEnd ?? source.period_end ?? endBalance)
  const classificationText = String(source.classification ?? '')
  const classification = classificationText === 'equity' || classificationText.includes('权益')
    ? 'equity'
    : classificationText === 'liability' || classificationText.includes('负债')
      ? 'liability'
      : ''

  return {
    key: String(source.key ?? fallbackKey),
    instrumentType,
    instrumentName: String(source.instrumentName ?? source.instrument_name ?? ''),
    issueDate: String(source.issueDate ?? source.issue_date ?? ''),
    faceValue: storedNumber(source.faceValue ?? source.issue_amount),
    couponRate: storedNumber(source.couponRate ?? source.coupon_rate),
    maturityDate: String(source.maturityDate ?? source.maturity ?? ''),
    isRedeemable: storedBoolean(source.isRedeemable),
    isConvertible: storedBoolean(source.isConvertible) || instrumentType === 'convertible',
    conversionPrice: storedNumber(source.conversionPrice),
    distributionMethod: String(source.distributionMethod ?? ''),
    remark: String(source.remark ?? ''),
    beginning,
    grossIssuance,
    issuanceCost,
    netIssuance,
    redemption,
    conversion,
    totalReduction,
    endBalance,
    unadjustedEnd,
    auditedEnd: storedNumber(source.auditedEnd ?? (unadjustedEnd + ajeAmount + rjeAmount)),
    ajeAmount,
    rjeAmount,
    interestDue: storedNumber(source.interestDue ?? source.interest_dividend),
    interestPaid: storedNumber(source.interestPaid),
    accruedUnpaid: storedNumber(source.accruedUnpaid),
    isDeferrable: storedBoolean(source.isDeferrable),
    isDeferred: storedBoolean(source.isDeferred),
    deferralPeriods: storedNumber(source.deferralPeriods),
    classification,
    distributionRemark: String(source.distributionRemark ?? ''),
  }
}

/** 已存条目（`{ remark, conclusion }`）还原所需的最小形状。 */
export interface M10StoredDetailItem {
  remark: string | null
  conclusion: string | null
}

/**
 * 从 checklist_responses 还原页面行。
 *
 * 旧导入形态 `M10-2-row-{NNNN}` 按编号依次占第 1..L 行，页面形态 `M10-2-row-{n}-data` 按自身行序
 * 覆盖或追加；行序按数字排（`row-10` 在 `row-2` 之后）。后端 `m10_detail_rows.restore_rows` 规则相同。
 *
 * `needsRewrite`：有行不在自己的条目上（回显了旧形态 `legacyItemIds`，或页面行序不连续），
 * 下一次保存要整体改写成第 1..N 行并清空其余条目，否则逐行保存会让旧条目刷新后重复出现。
 */
export function restoreM10DetailRows(
  responses: Iterable<[string, M10StoredDetailItem]>,
): { rows: M10DetailRow[]; legacyItemIds: string[]; needsRewrite: boolean } {
  const legacy: Array<{ position: number; itemId: string; row: M10DetailRow }> = []
  const page = new Map<number, M10DetailRow>()
  for (const [itemId, item] of responses) {
    const pageMatch = PAGE_ROW_ITEM.exec(itemId)
    const legacyMatch = pageMatch ? null : LEGACY_ROW_ITEM.exec(itemId)
    if (!pageMatch && !legacyMatch) continue
    const raw = item.remark || item.conclusion
    if (!raw) continue
    let row: M10DetailRow | null = null
    try {
      row = normalizeM10StoredDetailRow(JSON.parse(raw), `m10-import-${itemId.slice(ROW_ITEM_PREFIX.length)}`)
    } catch { /* 坏 JSON 不回显 */ }
    if (!row) continue
    if (pageMatch) page.set(Number(pageMatch[1]), row)
    else if (legacyMatch) legacy.push({ position: Number(legacyMatch[1]), itemId, row })
  }
  legacy.sort((a, b) => a.position - b.position)
  const positioned = new Map<number, M10DetailRow>()
  legacy.forEach((entry, index) => positioned.set(index + 1, entry.row))
  for (const [position, row] of page) positioned.set(position, row)
  const ordered = [...positioned.entries()].sort((a, b) => a[0] - b[0])
  const legacyItemIds = legacy.map(entry => entry.itemId)
  return {
    rows: ordered.map(([, row]) => row),
    legacyItemIds,
    needsRewrite: legacyItemIds.length > 0 || ordered.some(([position], index) => position !== index + 1),
  }
}

// ─── Composable ──────────────────────────────────────────────────────────────

/**
 * M10-2 明细表业务逻辑（30列3区段Tab+动态行+13公式）
 *
 * @param formData 由调用方传入的 useM10FormData 实例
 * @param detailRows reactive ref of detail rows
 */
export function useM10Detail(
  formData: ReturnType<typeof useM10FormData>,
  detailRows: { value: M10DetailRow[] },
) {
  const { debouncedSave } = formData

  // ─── 1. Tab区段状态（行同步：切换Tab不影响行数据，仅影响列显示） ────

  const activeTab = ref<M10DetailTab>('instrumentInfo')

  function switchTab(tab: M10DetailTab): void {
    activeTab.value = tab
  }

  // ─── 2. 计算属性：公式列自动计算（13公式） ────────────────────────────

  /** 各行公式列自动计算 */
  const computedRows: ComputedRef<M10DetailRow[]> = computed(() => {
    return detailRows.value.map(row => {
      // 净发行额=发行总额-发行费用
      const netIssuance = calcNetIssuance(row.grossIssuance, row.issuanceCost)
      // 减少合计=赎回+转换
      const totalReduction = row.redemption + row.conversion
      // 权益类贷方：期末=期初+净发行-减少合计
      const endBalance = calcDetailEndBalance(row.beginning, netIssuance, totalReduction)
      // 审定期末=未审+AJE+RJE
      const auditedEnd = row.unadjustedEnd + row.ajeAmount + row.rjeAmount
      return { ...row, netIssuance, totalReduction, endBalance, auditedEnd }
    })
  })

  // ─── 3. 按工具类型分组视图 ────────────────────────────────────────────

  /** 永续债行 */
  const perpetualBondRows: ComputedRef<M10DetailRow[]> = computed(() => {
    return computedRows.value.filter(r => r.instrumentType === 'perpetualBond')
  })

  /** 优先股行 */
  const preferredStockRows: ComputedRef<M10DetailRow[]> = computed(() => {
    return computedRows.value.filter(r => r.instrumentType === 'preferredStock')
  })

  /** 转股特征工具行 */
  const convertibleRows: ComputedRef<M10DetailRow[]> = computed(() => {
    return computedRows.value.filter(r => r.instrumentType === 'convertible')
  })

  // ─── 4. 分组小计（供M10-1交叉验证） ──────────────────────────────────

  /** 永续债小计 */
  const perpetualBondSubtotal: ComputedRef<M10DetailSubtotal> = computed(() => {
    return _calcTypeSubtotal('perpetualBond')
  })

  /** 优先股小计 */
  const preferredStockSubtotal: ComputedRef<M10DetailSubtotal> = computed(() => {
    return _calcTypeSubtotal('preferredStock')
  })

  /** 转股特征工具小计 */
  const convertibleSubtotal: ComputedRef<M10DetailSubtotal> = computed(() => {
    return _calcTypeSubtotal('convertible')
  })

  /** 全部合计 */
  const grandTotal: ComputedRef<M10DetailSubtotal> = computed(() => {
    const r = computedRows.value
    const beginning = calcSubtotal(r.map(x => x.beginning))
    const grossIssuance = calcSubtotal(r.map(x => x.grossIssuance))
    const issuanceCost = calcSubtotal(r.map(x => x.issuanceCost))
    const netIssuance = calcNetIssuance(grossIssuance, issuanceCost)
    const redemption = calcSubtotal(r.map(x => x.redemption))
    const conversion = calcSubtotal(r.map(x => x.conversion))
    const totalReduction = redemption + conversion
    const endBalance = calcDetailEndBalance(beginning, netIssuance, totalReduction)
    const auditedEnd = calcSubtotal(r.map(x => x.auditedEnd))
    return { beginning, grossIssuance, issuanceCost, netIssuance, redemption, conversion, totalReduction, endBalance, auditedEnd }
  })

  function _calcTypeSubtotal(type: M10InstrumentType): M10DetailSubtotal {
    const r = computedRows.value.filter(x => x.instrumentType === type)
    const beginning = calcSubtotal(r.map(x => x.beginning))
    const grossIssuance = calcSubtotal(r.map(x => x.grossIssuance))
    const issuanceCost = calcSubtotal(r.map(x => x.issuanceCost))
    const netIssuance = calcNetIssuance(grossIssuance, issuanceCost)
    const redemption = calcSubtotal(r.map(x => x.redemption))
    const conversion = calcSubtotal(r.map(x => x.conversion))
    const totalReduction = redemption + conversion
    const endBalance = calcDetailEndBalance(beginning, netIssuance, totalReduction)
    const auditedEnd = calcSubtotal(r.map(x => x.auditedEnd))
    return { beginning, grossIssuance, issuanceCost, netIssuance, redemption, conversion, totalReduction, endBalance, auditedEnd }
  }

  // ─── 5. 动态行增删 ────────────────────────────────────────────────────

  /**
   * 新增明细行（先弹 ElMessageBox.prompt 输入工具名称）
   */
  async function addRow(instrumentType?: M10InstrumentType): Promise<void> {
    const targetType = instrumentType || 'perpetualBond'
    const typeLabel = M10_INSTRUMENT_TYPES.find(t => t.key === targetType)?.label || '工具'

    try {
      const { value: instrumentName } = await ElMessageBox.prompt(
        `请输入${typeLabel}名称`,
        '新增明细行',
        {
          confirmButtonText: '确定',
          cancelButtonText: '取消',
          inputPlaceholder: targetType === 'perpetualBond'
            ? '如：2024年第一期永续债'
            : targetType === 'preferredStock'
              ? '如：A系列优先股'
              : '如：可转换优先股',
          inputValidator: (val) => {
            if (!val || !val.trim()) return '工具名称不能为空'
            return true
          },
        },
      )

      const key = `m10-det-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
      const newRow: M10DetailRow = {
        key,
        instrumentType: targetType,
        instrumentName: instrumentName?.trim() || '',
        issueDate: '',
        faceValue: 0,
        couponRate: 0,
        maturityDate: '',
        isRedeemable: false,
        isConvertible: targetType === 'convertible',
        conversionPrice: 0,
        distributionMethod: '',
        remark: '',
        beginning: 0,
        grossIssuance: 0,
        issuanceCost: 0,
        netIssuance: 0,
        redemption: 0,
        conversion: 0,
        totalReduction: 0,
        endBalance: 0,
        unadjustedEnd: 0,
        auditedEnd: 0,
        ajeAmount: 0,
        rjeAmount: 0,
        interestDue: 0,
        interestPaid: 0,
        accruedUnpaid: 0,
        isDeferrable: false,
        isDeferred: false,
        deferralPeriods: 0,
        classification: '',
        distributionRemark: '',
      }

      detailRows.value.push(newRow)
      _triggerSave(detailRows.value.length - 1)
    } catch {
      // 用户取消
    }
  }

  /** 删除指定行（后续行前移一位，原末行条目清空，否则刷新后末行重复出现） */
  function removeRow(index: number): void {
    if (index < 0 || index >= detailRows.value.length) return
    detailRows.value.splice(index, 1)
    _persistAll()
  }

  /** 更新某行某字段 */
  function updateRow(index: number, field: keyof M10DetailRow, value: string | number | boolean): void {
    if (index < 0 || index >= detailRows.value.length) return
    const row = detailRows.value[index] as any
    row[field] = value

    // 金额字段变动→重算公式列
    if (['grossIssuance', 'issuanceCost'].includes(field as string)) {
      row.netIssuance = calcNetIssuance(row.grossIssuance, row.issuanceCost)
    }
    if (['redemption', 'conversion'].includes(field as string)) {
      row.totalReduction = row.redemption + row.conversion
    }
    if (['beginning', 'grossIssuance', 'issuanceCost', 'redemption', 'conversion'].includes(field as string)) {
      row.netIssuance = calcNetIssuance(row.grossIssuance, row.issuanceCost)
      row.totalReduction = row.redemption + row.conversion
      row.endBalance = calcDetailEndBalance(row.beginning, row.netIssuance, row.totalReduction)
    }
    if (['unadjustedEnd', 'ajeAmount', 'rjeAmount'].includes(field as string)) {
      row.auditedEnd = row.unadjustedEnd + row.ajeAmount + row.rjeAmount
    }

    _triggerSave(index)
  }

  // ─── 6. 与M10-1审定表交叉验证 ────────────────────────────────────────

  /**
   * 与M10-1审定表合计交叉验证
   */
  function crossValidateWithAdjudication(
    adjTotal: number,
  ): { diff: number; isMatch: boolean } {
    const diff = grandTotal.value.auditedEnd - adjTotal
    const isMatch = Math.abs(diff) < 0.01
    return { diff, isMatch }
  }

  // ─── 7. 还原与保存 ────────────────────────────────────────────────────

  /** 回显出来、尚未改写成页面形态的旧导入条目 */
  let pendingLegacyItemIds: string[] = []
  /** 有行不在自己的条目上，下一次保存要整体改写 */
  let needsRewrite = false

  /** 从已加载的 checklist_responses 还原明细行 */
  function restoreRows(): void {
    const restored = restoreM10DetailRows(formData.allResponses.value)
    detailRows.value = restored.rows
    pendingLegacyItemIds = restored.legacyItemIds
    needsRewrite = restored.needsRewrite
  }

  function _saveRow(rowIndex: number): void {
    const row = detailRows.value[rowIndex]
    if (!row) return
    debouncedSave(m10DetailItemId(rowIndex + 1), { remark: JSON.stringify(toStoredM10DetailRow(row)) })
  }

  /** 清空条目内容（remark/conclusion 置空；writer 契约下不删行） */
  function _blank(itemId: string): void {
    debouncedSave(itemId, { remark: '', conclusion: '' })
  }

  function _triggerSave(rowIndex: number): void {
    // 行还不在自己的条目上（旧导入形态、行序不连续）时整体改写，避免新旧条目并存
    if (needsRewrite) {
      _persistAll()
      return
    }
    _saveRow(rowIndex)
  }

  /** 按当前行序整体写回：逐行写页面形态，多出的页面行与旧导入形态条目清空 */
  function _persistAll(): void {
    const count = detailRows.value.length
    for (let i = 0; i < count; i++) _saveRow(i)
    const stale = [...formData.allResponses.value]
      .filter(([itemId, item]) => {
        const match = PAGE_ROW_ITEM.exec(itemId)
        return match !== null && Number(match[1]) > count && Boolean(item.remark || item.conclusion)
      })
      .map(([itemId]) => itemId)
    for (const itemId of [...stale, ...pendingLegacyItemIds]) _blank(itemId)
    pendingLegacyItemIds = []
    needsRewrite = false
  }

  // ─── Return ────────────────────────────────────────────────────────────

  return {
    // Tab区段
    activeTab,
    switchTab,

    // 计算属性
    computedRows,
    perpetualBondRows,
    preferredStockRows,
    convertibleRows,

    // 分组小计
    perpetualBondSubtotal,
    preferredStockSubtotal,
    convertibleSubtotal,
    grandTotal,

    // 行操作
    restoreRows,
    addRow,
    removeRow,
    updateRow,

    // 交叉验证
    crossValidateWithAdjudication,
  }
}

export default useM10Detail

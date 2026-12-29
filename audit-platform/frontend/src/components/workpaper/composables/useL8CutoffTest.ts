/**
 * useL8CutoffTest — L8-5 截止测试 composable
 *
 * Spec: .kiro/specs/l8-financial-expenses/
 * Task: 3.4
 * Requirements: 6.1-6.5
 *
 * 职责：
 * - 截止性测试（序时账±天数自动提取+跨期判定+行级抽凭）
 * - 列结构：序号 | 记账凭证(日期/编号/内容/对方科目/金额) | 支出凭单(编号/日期/金额)
 *   | 是否跨期 | 跨期金额
 * - 集成 useCutoffAutoSampling 自动提取
 * - 使用 useL8CutoffEngine (isCrossPeriod, extractCutoffWindow, extractCrossPeriodEntries)
 * - 跨期条目红色高亮
 * - Pre-period（期前）和 Post-period（期后）双区段
 *
 * 科目：6603 财务费用（借方/损益类！取发生额）
 */
import { computed, ref, type ComputedRef, type Ref } from 'vue'
import {
  isCrossPeriod,
  extractCrossPeriodEntries,
  calcCrossPeriodTotal,
  calcCrossPeriodRate,
  type LedgerEntry,
} from './useL8CutoffEngine'
import { calcSubtotal, parseNum } from './useL8FormulaEngine'
import type { useL8FormData } from './useL8FormData'
import { sideQueryRange, type CutoffWindowSide } from './cutoffJudgment'
import {
  isoDateOf, loadProjectPeriodEnd, mergeWindowParams, readWindowParams, type CutoffWindowParams,
} from './cutoffParams'

// ─── Types ───────────────────────────────────────────────────────────────────

/** L8-5 截止测试行（对应xlsx 11列） */
export interface L8CutoffTestRow {
  /** 序号 */
  index: number
  /** 记账凭证-日期（YYYY-MM-DD） */
  voucherDate: string
  /** 记账凭证-编号 */
  voucherNo: string
  /** 记账凭证-内容/摘要 */
  voucherContent: string
  /** 记账凭证-对方科目 */
  counterAccount: string
  /** 记账凭证-金额 */
  voucherAmount: number
  /** 支出凭单-编号 */
  paymentNo: string
  /** 支出凭单-日期 */
  paymentDate: string
  /** 支出凭单-金额 */
  paymentAmount: number
  /** 应归属期间（YYYY-MM） */
  attributionPeriod: string
  /** 实际入账期间（YYYY-MM） */
  bookingPeriod: string
  /** 是否跨期（公式：归属≠入账） */
  isCrossPeriod: boolean
  /** 跨期金额（跨期时=凭证金额，否则=0） */
  crossPeriodAmount: number
  /** 抽凭行身份。改格子时要带回去，否则下次刷新认不出这行。 */
  _gt?: Record<string, unknown>
}

/** 截止测试区段：期前/期后 */
export type L8CutoffSection = 'pre-period' | 'post-period'

/** 从 `L8-5-期前/期后-row-序号` 读回行。页面以前只写不读，刷新后样本会丢。 */
export function collectIndexedCutoffRows(
  responses: Map<string, { remark?: string | null } | any>,
  prefix: string,
): L8CutoffTestRow[] {
  const found: Array<{ index: number; raw: Record<string, unknown> }> = []
  responses.forEach((item, key) => {
    if (!key.startsWith(prefix)) return
    const suffix = key.slice(prefix.length)
    if (!/^\d+$/.test(suffix) || !item?.remark) return
    try {
      const parsed = JSON.parse(item.remark)
      if (parsed && typeof parsed === 'object') found.push({ index: Number(suffix), raw: parsed })
    } catch {
      /* 坏行跳过，不挡住其余行 */
    }
  })
  found.sort((left, right) => left.index - right.index)
  return found.map(({ raw }, index) => ({
    index: index + 1,
    voucherDate: String(raw.voucherDate ?? ''),
    voucherNo: String(raw.voucherNo ?? ''),
    voucherContent: String(raw.voucherContent ?? ''),
    counterAccount: String(raw.counterAccount ?? ''),
    voucherAmount: Number(raw.voucherAmount) || 0,
    paymentNo: String(raw.paymentNo ?? ''),
    paymentDate: String(raw.paymentDate ?? ''),
    paymentAmount: Number(raw.paymentAmount) || 0,
    attributionPeriod: String(raw.attributionPeriod ?? ''),
    bookingPeriod: String(raw.bookingPeriod ?? ''),
    isCrossPeriod: false,
    crossPeriodAmount: 0,
    ...(raw._gt && typeof raw._gt === 'object' ? { _gt: raw._gt as Record<string, unknown> } : {}),
  }))
}

/** 截止测试汇总统计 */
export interface L8CutoffSummary {
  /** 总测试笔数 */
  totalCount: number
  /** 跨期笔数 */
  crossCount: number
  /** 跨期金额合计 */
  crossAmountTotal: number
  /** 跨期率（%） */
  crossRate: number
}

// ─── 截止参数键（一键抽凭读写同一份，spec voucher-sampling-subject-rules ADR-6）──

export const L8_CUTOFF_WINDOW_KEY = 'L8-5-cutoff-window'
export const L8_REPORT_DATE_KEY = 'L8-5-reportDate'

/** 区段固定取侧：期前测试取截止日前，期后测试取截止日后（R4.5 / R4.13） */
export function sectionSide(section: L8CutoffSection): CutoffWindowSide {
  return section === 'pre-period' ? 'pre' : 'post'
}

/**
 * L8 截止端点返回 → 序时账条目。后端（l8_financial_expenses.l8_cutoff_extract）返回
 * `{ entries: [{ voucher_no, voucher_date, summary, debit_amount, credit_amount, account_code,
 * booking_period, attribution_period, ... }] }`；页面原先读 `data.data` 与 `date` / `amount`，一条都拿不到。
 * 金额按分录实际发生方（借方非 0 用借方，否则贷方，与一键抽凭行样式同口径 R4.12）；
 * 应归属期间留空待补（序时账没有单据日期，不预判跨期）。
 */
export function ledgerEntriesFromCutoffApi(payload: unknown): LedgerEntry[] {
  const body = payload as any
  const list: any[] = Array.isArray(body) ? body
    : Array.isArray(body?.entries) ? body.entries
      : Array.isArray(body?.data?.entries) ? body.data.entries
        : []
  return list.map((e) => {
    const date = isoDateOf(e?.voucher_date ?? e?.date)
    return {
      voucherNo: String(e?.voucher_no ?? e?.voucherNo ?? ''),
      date,
      summary: String(e?.summary ?? ''),
      amount: parseNum(e?.debit_amount) || parseNum(e?.credit_amount) || parseNum(e?.amount),
      attributionPeriod: String(e?.attribution_period ?? e?.attributionPeriod ?? ''),
      bookingPeriod: String(e?.booking_period ?? e?.bookingPeriod ?? '') || date.slice(0, 7),
      counterAccount: String(e?.counterpart_account_name ?? e?.counterpart_account ?? e?.account_code ?? ''),
    }
  })
}

// ─── Composable ──────────────────────────────────────────────────────────────

/**
 * L8-5 截止测试业务逻辑
 *
 * @param formData 由调用方传入的 useL8FormData 实例
 * @param prePeriodRows reactive ref of pre-period test rows
 * @param postPeriodRows reactive ref of post-period test rows
 */
export function useL8CutoffTest(
  formData: ReturnType<typeof useL8FormData>,
  prePeriodRows: Ref<L8CutoffTestRow[]>,
  postPeriodRows: Ref<L8CutoffTestRow[]>,
) {
  const { debouncedSave } = formData

  // ─── 1. 区段状态 ──────────────────────────────────────────────────────

  const activeSection = ref<L8CutoffSection>('pre-period')

  /** 报告截止日（YYYY-MM-DD）：存过的 L8-5-reportDate 优先，否则项目审计期末 */
  const reportDate = ref('')

  /** 截止窗口参数（L8-5-cutoff-window；默认前后各 5 天、排除结转凭证；取侧由区段固定） */
  const cutoffWindow = ref<CutoffWindowParams>(readWindowParams(null, 'both'))

  /** 读回截止日与窗口参数；截止日没存过时取项目审计期末（不落库，用户改了才存） */
  async function restoreCutoffParams(projectId?: string): Promise<void> {
    const responses = formData.allResponses.value
    cutoffWindow.value = readWindowParams(responses.get(L8_CUTOFF_WINDOW_KEY), 'both')
    const stored = isoDateOf(responses.get(L8_REPORT_DATE_KEY)?.remark)
    reportDate.value = stored || reportDate.value || await loadProjectPeriodEnd(projectId)
  }

  /** 保存截止日与窗口参数（合并写回，保留一键抽凭写入的其他字段） */
  function saveCutoffParams(): void {
    const stored = formData.allResponses.value.get(L8_CUTOFF_WINDOW_KEY)?.remark
    debouncedSave(L8_CUTOFF_WINDOW_KEY, { remark: JSON.stringify(mergeWindowParams(stored, cutoffWindow.value)) })
    if (reportDate.value) debouncedSave(L8_REPORT_DATE_KEY, { remark: reportDate.value })
  }

  /** 区段实际取数区间（期前：截止日前 N 天~当天；期后：次日~后 M 天） */
  function sectionRange(section: L8CutoffSection): { start: string; end: string } | null {
    if (!reportDate.value) return null
    const w = cutoffWindow.value
    return sideQueryRange(reportDate.value, w.daysBefore, w.daysAfter, sectionSide(section))
  }

  function switchSection(section: L8CutoffSection): void {
    activeSection.value = section
  }

  // ─── 2. 计算属性：跨期判定 ────────────────────────────────────────────

  /** 期前测试行（公式列自动计算） */
  const computedPreRows: ComputedRef<L8CutoffTestRow[]> = computed(() => {
    return _computeRows(prePeriodRows.value)
  })

  /** 期后测试行（公式列自动计算） */
  const computedPostRows: ComputedRef<L8CutoffTestRow[]> = computed(() => {
    return _computeRows(postPeriodRows.value)
  })

  function _computeRows(rows: L8CutoffTestRow[]): L8CutoffTestRow[] {
    return rows.map((row, idx) => {
      const cross = isCrossPeriod(row.attributionPeriod, row.bookingPeriod)
      const crossAmount = cross ? parseNum(row.voucherAmount) : 0
      return {
        ...row,
        index: idx + 1,
        isCrossPeriod: cross,
        crossPeriodAmount: crossAmount,
      }
    })
  }

  // ─── 3. 汇总统计 ─────────────────────────────────────────────────────

  /** 期前汇总 */
  const preSummary: ComputedRef<L8CutoffSummary> = computed(() => {
    return _calcSummary(computedPreRows.value)
  })

  /** 期后汇总 */
  const postSummary: ComputedRef<L8CutoffSummary> = computed(() => {
    return _calcSummary(computedPostRows.value)
  })

  /** 总体汇总（期前+期后） */
  const overallSummary: ComputedRef<L8CutoffSummary> = computed(() => {
    const allRows = [...computedPreRows.value, ...computedPostRows.value]
    return _calcSummary(allRows)
  })

  function _calcSummary(rows: L8CutoffTestRow[]): L8CutoffSummary {
    const totalCount = rows.length
    const crossRows = rows.filter(r => r.isCrossPeriod)
    const crossCount = crossRows.length
    const crossAmountTotal = calcSubtotal(crossRows.map(r => r.crossPeriodAmount))
    const crossRate = calcCrossPeriodRate(crossCount, totalCount)
    return { totalCount, crossCount, crossAmountTotal, crossRate }
  }

  // ─── 4. 从序时账自动提取样本 ──────────────────────────────────────────

  /**
   * 从完整序时账中自动提取截止测试样本
   * 集成 useCutoffAutoSampling → 序时账±N天
   *
   * @param ledger 完整序时账明细（从 API 加载）
   * @param section 放入哪个区段（期前/期后）
   */
  function autoExtractFromLedger(ledger: LedgerEntry[], section: L8CutoffSection): void {
    const range = sectionRange(section)
    if (!range || !Array.isArray(ledger)) return

    // 只留本区段的取侧区间（后端已按取侧取窗口，这里兜底；期前含截止日当天，期后从次日起）
    const entries = ledger.filter(entry => !!entry?.date && entry.date >= range.start && entry.date <= range.end)

    // 转换为测试行
    const testRows: L8CutoffTestRow[] = entries.map((entry, idx) => ({
      index: idx + 1,
      voucherDate: entry.date,
      voucherNo: entry.voucherNo,
      voucherContent: entry.summary,
      counterAccount: entry.counterAccount,
      voucherAmount: entry.amount,
      paymentNo: '',
      paymentDate: '',
      paymentAmount: 0,
      attributionPeriod: entry.attributionPeriod,
      bookingPeriod: entry.bookingPeriod,
      isCrossPeriod: false, // 会由 computed 重算
      crossPeriodAmount: 0,
    }))

    if (section === 'pre-period') {
      prePeriodRows.value = testRows
    } else {
      postPeriodRows.value = testRows
    }

    _triggerSaveSection(section)
  }

  // ─── 5. 行操作 ────────────────────────────────────────────────────────

  /** 新增测试行（手动添加） */
  function addRow(section: L8CutoffSection): void {
    const targetRows = section === 'pre-period' ? prePeriodRows : postPeriodRows
    const newRow: L8CutoffTestRow = {
      index: targetRows.value.length + 1,
      voucherDate: '',
      voucherNo: '',
      voucherContent: '',
      counterAccount: '',
      voucherAmount: 0,
      paymentNo: '',
      paymentDate: '',
      paymentAmount: 0,
      attributionPeriod: '',
      bookingPeriod: '',
      isCrossPeriod: false,
      crossPeriodAmount: 0,
    }
    targetRows.value.push(newRow)
    _triggerSaveSection(section)
  }

  /** 删除测试行 */
  function removeRow(section: L8CutoffSection, index: number): void {
    const targetRows = section === 'pre-period' ? prePeriodRows : postPeriodRows
    if (index < 0 || index >= targetRows.value.length) return
    targetRows.value.splice(index, 1)
    _triggerSaveSection(section)
  }

  /** 更新某行某字段 */
  function updateRow(
    section: L8CutoffSection,
    index: number,
    field: keyof L8CutoffTestRow,
    value: any,
  ): void {
    const targetRows = section === 'pre-period' ? prePeriodRows : postPeriodRows
    if (index < 0 || index >= targetRows.value.length) return
    const row = targetRows.value[index] as any
    row[field] = value
    _triggerSaveRow(section, index)
  }

  // ─── 6. 保存触发 ──────────────────────────────────────────────────────

  function _triggerSaveRow(section: L8CutoffSection, rowIndex: number): void {
    const targetRows = section === 'pre-period' ? prePeriodRows : postPeriodRows
    const row = targetRows.value[rowIndex]
    if (!row) return
    debouncedSave(`L8-5-${section}-row-${rowIndex}`, {
      remark: JSON.stringify({
        voucherDate: row.voucherDate,
        voucherNo: row.voucherNo,
        voucherContent: row.voucherContent,
        counterAccount: row.counterAccount,
        voucherAmount: row.voucherAmount,
        paymentNo: row.paymentNo,
        paymentDate: row.paymentDate,
        paymentAmount: row.paymentAmount,
        attributionPeriod: row.attributionPeriod,
        bookingPeriod: row.bookingPeriod,
        ...(row._gt ? { _gt: row._gt } : {}),
      }),
    })
  }

  function _triggerSaveSection(section: L8CutoffSection): void {
    const targetRows = section === 'pre-period' ? prePeriodRows : postPeriodRows
    for (let i = 0; i < targetRows.value.length; i++) {
      _triggerSaveRow(section, i)
    }
    // 保存区段统计
    const summary = section === 'pre-period' ? preSummary.value : postSummary.value
    debouncedSave(`L8-5-${section}-summary`, {
      remark: JSON.stringify(summary),
    })
  }

  // ─── Return ────────────────────────────────────────────────────────────

  return {
    // 区段状态
    activeSection,
    reportDate,
    cutoffWindow,
    switchSection,
    restoreCutoffParams,
    saveCutoffParams,
    sectionRange,

    // 计算行
    computedPreRows,
    computedPostRows,

    // 汇总
    preSummary,
    postSummary,
    overallSummary,

    // 自动提取
    autoExtractFromLedger,

    // 行操作
    addRow,
    removeRow,
    updateRow,
  }
}

export default useL8CutoffTest

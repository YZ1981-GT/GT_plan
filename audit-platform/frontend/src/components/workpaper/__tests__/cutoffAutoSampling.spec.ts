/**
 * useCutoffAutoSampling — 单元测试
 *
 * Spec: .kiro/specs/cutoff-test-auto-sampling/
 * Task: 14.2
 *
 * 测试范围：
 * - 配置初始化：accountCode → accountCodes 数组
 * - 校验逻辑：缺 cutoffDate 失败、缺 accountCodes 失败
 * - 统计计算：选中/取消选中后金额合计变化
 * - 填充映射：tb_ledger 字段 → sample 字段对应关系（applyFillMode）
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { ref } from 'vue'

// ─── Mock http ───────────────────────────────────────────────────────────────
vi.mock('@/utils/http', () => ({
  default: {
    post: vi.fn(),
    get: vi.fn(),
  },
}))

// ─── Mock element-plus ───────────────────────────────────────────────────────
vi.mock('element-plus', () => ({
  ElMessage: { success: vi.fn(), warning: vi.fn(), error: vi.fn(), info: vi.fn() },
}))

import {
  useCutoffAutoSampling,
  applyFillMode,
  mergePanelParams,
  type CutoffConfig,
  type ExtractedVoucher,
  type CutoffAutoSamplingOptions,
} from '../composables/useCutoffAutoSampling'
import http from '@/utils/http'

const mockPost = vi.mocked(http.post)

// ─── Helpers ─────────────────────────────────────────────────────────────────

function makeOptions(overrides?: Partial<CutoffAutoSamplingOptions>): CutoffAutoSamplingOptions {
  return {
    projectId: ref('proj-001'),
    year: ref(2025),
    workpaperId: ref('wp-001'),
    accountCode: '1122',
    cutoffDirection: 'post_cutoff',
    // 截止日默认 = 项目审计期末（spec voucher-sampling-subject-rules R4.1，不再按年度拼 12-31）
    periodEnd: ref('2025-12-31'),
    ...overrides,
  }
}

function makeVoucher(partial: Partial<ExtractedVoucher> = {}): ExtractedVoucher {
  return {
    voucherNo: 'V-001',
    voucherDate: '2025-01-05',
    summary: '测试摘要',
    debitAmount: '1000.00',
    creditAmount: null,
    accountCode: '112201',
    accountName: '应收账款-客户A',
    counterpartAccount: '600101',
    voucherType: '记',
    cutoffStatus: '正常',
    remark: '',
    selected: true,
    ...partial,
  }
}

// ═══════════════════════════════════════════════════════════════════════════════
// 1. 配置初始化
// ═══════════════════════════════════════════════════════════════════════════════

describe('useCutoffAutoSampling - 配置初始化', () => {
  it('accountCode="1122" → config.accountCodes = ["1122"]', () => {
    const { config } = useCutoffAutoSampling(makeOptions({ accountCode: '1122' }))
    expect(config.value.accountCodes).toEqual(['1122'])
  })

  it('accountCode="1405,1403" → config.accountCodes = ["1405", "1403"]', () => {
    const { config } = useCutoffAutoSampling(makeOptions({ accountCode: '1405,1403' }))
    expect(config.value.accountCodes).toEqual(['1405', '1403'])
  })

  it('accountCode 含空格 "1405, 1403" → 自动 trim', () => {
    const { config } = useCutoffAutoSampling(makeOptions({ accountCode: '1405, 1403' }))
    expect(config.value.accountCodes).toEqual(['1405', '1403'])
  })

  // 用户 2026-12-29 拍板：截止日默认项目审计期末、前后各 5 天（原「年度-12-31」+ 前 5 后 10），R4.1 / R4.4
  it('截止日默认 = 项目审计期末（非自然年度项目取 6-30，不再拼年度-12-31）', () => {
    const { config } = useCutoffAutoSampling(makeOptions({ year: ref(2025), periodEnd: ref('2025-06-30') }))
    expect(config.value.cutoffDate).toBe('2025-06-30')
  })

  it('项目没有审计期末 → 截止日留空，由校验提示填写', () => {
    const { config } = useCutoffAutoSampling(makeOptions({ year: ref(2024), periodEnd: ref('') }))
    expect(config.value.cutoffDate).toBe('')
  })

  it('默认 daysBefore=5, daysAfter=5，取侧两侧，排除结转凭证', () => {
    const { config } = useCutoffAutoSampling(makeOptions())
    expect(config.value.daysBefore).toBe(5)
    expect(config.value.daysAfter).toBe(5)
    expect(config.value.windowSide).toBe('both')
    expect(config.value.excludeClosing).toBe(true)
  })

  it('默认 excludeExtracted=true', () => {
    const { config } = useCutoffAutoSampling(makeOptions())
    expect(config.value.excludeExtracted).toBe(true)
  })
})

// ═══════════════════════════════════════════════════════════════════════════════
// 2. 校验逻辑
// ═══════════════════════════════════════════════════════════════════════════════

describe('useCutoffAutoSampling - 校验逻辑', () => {
  it('validateConfig() 返回 false 当 cutoffDate 为空', () => {
    const { config, validateConfig, configErrors } = useCutoffAutoSampling(makeOptions())
    config.value.cutoffDate = ''

    expect(validateConfig()).toBe(false)
    expect(configErrors.value.cutoffDate).toBeDefined()
  })

  it('validateConfig() 返回 false 当 accountCodes 为空数组', () => {
    const { config, validateConfig, configErrors } = useCutoffAutoSampling(makeOptions())
    config.value.accountCodes = []

    expect(validateConfig()).toBe(false)
    expect(configErrors.value.accountCodes).toBeDefined()
  })

  it('validateConfig() 返回 true 当 cutoffDate 和 accountCodes 都有值', () => {
    const { validateConfig, configErrors } = useCutoffAutoSampling(makeOptions())

    expect(validateConfig()).toBe(true)
    expect(Object.keys(configErrors.value)).toHaveLength(0)
  })

  it('cutoffDate 和 accountCodes 同时为空 → 两个错误', () => {
    const { config, validateConfig, configErrors } = useCutoffAutoSampling(makeOptions())
    config.value.cutoffDate = ''
    config.value.accountCodes = []

    expect(validateConfig()).toBe(false)
    expect(configErrors.value.cutoffDate).toBeDefined()
    expect(configErrors.value.accountCodes).toBeDefined()
  })
})

// ═══════════════════════════════════════════════════════════════════════════════
// 3. 统计计算
// ═══════════════════════════════════════════════════════════════════════════════

describe('useCutoffAutoSampling - 统计计算', () => {
  it('selectedCount 正确统计已选中凭证数量', () => {
    const { extractedVouchers, selectedCount } = useCutoffAutoSampling(makeOptions())

    extractedVouchers.value = [
      makeVoucher({ voucherNo: 'V-001', selected: true }),
      makeVoucher({ voucherNo: 'V-002', selected: false }),
      makeVoucher({ voucherNo: 'V-003', selected: true }),
    ]

    expect(selectedCount.value).toBe(2)
  })

  it('selectedDebitTotal 仅合计选中项的借方金额', () => {
    const { extractedVouchers, selectedDebitTotal } = useCutoffAutoSampling(makeOptions())

    extractedVouchers.value = [
      makeVoucher({ voucherNo: 'V-001', selected: true, debitAmount: '100.50' }),
      makeVoucher({ voucherNo: 'V-002', selected: false, debitAmount: '200.00' }),
      makeVoucher({ voucherNo: 'V-003', selected: true, debitAmount: '300.25' }),
    ]

    expect(selectedDebitTotal.value).toBeCloseTo(400.75, 2)
  })

  it('selectedCreditTotal 仅合计选中项的贷方金额', () => {
    const { extractedVouchers, selectedCreditTotal } = useCutoffAutoSampling(makeOptions())

    extractedVouchers.value = [
      makeVoucher({ voucherNo: 'V-001', selected: true, creditAmount: '500.00', debitAmount: null }),
      makeVoucher({ voucherNo: 'V-002', selected: true, creditAmount: '250.50', debitAmount: null }),
      makeVoucher({ voucherNo: 'V-003', selected: false, creditAmount: '1000.00', debitAmount: null }),
    ]

    expect(selectedCreditTotal.value).toBeCloseTo(750.50, 2)
  })

  it('cutoffErrorCount 仅统计选中且 cutoffStatus="可能跨期" 的条目', () => {
    const { extractedVouchers, cutoffErrorCount } = useCutoffAutoSampling(makeOptions())

    extractedVouchers.value = [
      makeVoucher({ voucherNo: 'V-001', selected: true, cutoffStatus: '可能跨期' }),
      makeVoucher({ voucherNo: 'V-002', selected: true, cutoffStatus: '正常' }),
      makeVoucher({ voucherNo: 'V-003', selected: false, cutoffStatus: '可能跨期' }),
      makeVoucher({ voucherNo: 'V-004', selected: true, cutoffStatus: '可能跨期' }),
    ]

    expect(cutoffErrorCount.value).toBe(2)
  })

  it('取消选中后统计更新', () => {
    const { extractedVouchers, selectedCount, selectedDebitTotal } = useCutoffAutoSampling(makeOptions())

    extractedVouchers.value = [
      makeVoucher({ voucherNo: 'V-001', selected: true, debitAmount: '100.00' }),
      makeVoucher({ voucherNo: 'V-002', selected: true, debitAmount: '200.00' }),
    ]

    expect(selectedCount.value).toBe(2)
    expect(selectedDebitTotal.value).toBeCloseTo(300.00, 2)

    // 取消选中第一条
    extractedVouchers.value[0].selected = false

    expect(selectedCount.value).toBe(1)
    expect(selectedDebitTotal.value).toBeCloseTo(200.00, 2)
  })

  it('debitAmount 为 null 时按 0 处理', () => {
    const { extractedVouchers, selectedDebitTotal } = useCutoffAutoSampling(makeOptions())

    extractedVouchers.value = [
      makeVoucher({ voucherNo: 'V-001', selected: true, debitAmount: null }),
      makeVoucher({ voucherNo: 'V-002', selected: true, debitAmount: '50.00' }),
    ]

    expect(selectedDebitTotal.value).toBeCloseTo(50.00, 2)
  })
})

// ═══════════════════════════════════════════════════════════════════════════════
// 4. applyFillMode 纯函数
// ═══════════════════════════════════════════════════════════════════════════════

describe('applyFillMode - 填充策略', () => {
  const existing: ExtractedVoucher[] = [
    makeVoucher({ voucherNo: 'E-001', debitAmount: '100.00' }),
    makeVoucher({ voucherNo: 'E-002', debitAmount: '200.00' }),
  ]

  const selected: ExtractedVoucher[] = [
    makeVoucher({ voucherNo: 'S-001', debitAmount: '300.00' }),
    makeVoucher({ voucherNo: 'S-002', debitAmount: '400.00' }),
  ]

  describe('append 模式', () => {
    it('结果包含所有 existing + 所有 selected', () => {
      const result = applyFillMode(existing, selected, 'append')
      expect(result.length).toBe(4)
      expect(result[0].voucherNo).toBe('E-001')
      expect(result[1].voucherNo).toBe('E-002')
      expect(result[2].voucherNo).toBe('S-001')
      expect(result[3].voucherNo).toBe('S-002')
    })

    it('existing 为空时仅返回 selected', () => {
      const result = applyFillMode([], selected, 'append')
      expect(result.length).toBe(2)
      expect(result[0].voucherNo).toBe('S-001')
    })
  })

  describe('replace 模式', () => {
    it('结果仅包含 selected', () => {
      const result = applyFillMode(existing, selected, 'replace')
      expect(result.length).toBe(2)
      expect(result[0].voucherNo).toBe('S-001')
      expect(result[1].voucherNo).toBe('S-002')
    })

    it('selected 为空时返回空数组', () => {
      const result = applyFillMode(existing, [], 'replace')
      expect(result.length).toBe(0)
    })
  })

  describe('merge 模式', () => {
    it('按 voucherNo 去重，仅添加新凭证', () => {
      const existingWithOverlap = [
        makeVoucher({ voucherNo: 'V-001' }),
        makeVoucher({ voucherNo: 'V-002' }),
      ]
      const selectedWithOverlap = [
        makeVoucher({ voucherNo: 'V-002' }), // 重复
        makeVoucher({ voucherNo: 'V-003' }), // 新
      ]

      const result = applyFillMode(existingWithOverlap, selectedWithOverlap, 'merge')
      expect(result.length).toBe(3) // V-001, V-002, V-003
      const nos = result.map(v => v.voucherNo)
      expect(nos).toContain('V-001')
      expect(nos).toContain('V-002')
      expect(nos).toContain('V-003')
    })

    it('无重复时等同 append', () => {
      const result = applyFillMode(existing, selected, 'merge')
      expect(result.length).toBe(4) // no overlap between E-* and S-*
    })

    it('全部重复时长度不变', () => {
      const same = existing.map(v => ({ ...v }))
      const result = applyFillMode(existing, same, 'merge')
      expect(result.length).toBe(2)
    })

    // voucher-identity-writeback-and-audit-phase 任务 9：同一笔按分录指纹认，没有指纹按凭证号 + 日期 + 金额
    it('同号别日 / 同号别金额是别的分录，照样并入（以前按凭证号会被丢掉）', () => {
      const otherDay = makeVoucher({ voucherNo: 'E-001', debitAmount: '100.00', voucherDate: '2026-01-05' })
      const otherAmount = makeVoucher({ voucherNo: 'E-002', debitAmount: '999.00' })
      const result = applyFillMode(existing, [otherDay, otherAmount], 'merge')
      expect(result.length).toBe(4)
    })

    it('有分录指纹时按指纹认同一笔', () => {
      const a = makeVoucher({ voucherNo: 'F-1', lineFp: 'fp-a' })
      const sameFp = makeVoucher({ voucherNo: 'F-1', lineFp: 'fp-a', remark: '再次抽中' })
      const otherOccurrence = makeVoucher({ voucherNo: 'F-1', lineFp: 'fp-b' }) // 同凭证同科目同金额的第二笔
      const result = applyFillMode([a], [sameFp, otherOccurrence], 'merge')
      expect(result.map(v => v.lineFp)).toEqual(['fp-a', 'fp-b'])
      expect(result[0].remark).toBe(a.remark)
    })
  })
})

// ═══════════════════════════════════════════════════════════════════════════════
// 5. triggerCutoffFetch — 一键取数（四表库凭证库联动，Req 25）
// ═══════════════════════════════════════════════════════════════════════════════

describe('useCutoffAutoSampling - triggerCutoffFetch 一键取数', () => {
  beforeEach(() => {
    mockPost.mockReset()
  })

  it('只读态禁用一键取数，不调用后端（R25.6）', async () => {
    const { triggerCutoffFetch } = useCutoffAutoSampling(
      makeOptions({ readonly: ref(true) }),
    )
    await triggerCutoffFetch()
    expect(mockPost).not.toHaveBeenCalled()
  })

  it('调用 voucher-extract 并携带 filters.date_from/date_to 窗口边界（R25.1/R25.3）', async () => {
    mockPost.mockResolvedValueOnce({ data: { items: [], stats: {} } })
    const { triggerCutoffFetch } = useCutoffAutoSampling(
      makeOptions({ year: ref(2025), accountCode: '1122' }),
    )
    await triggerCutoffFetch()

    expect(mockPost).toHaveBeenCalledTimes(1)
    const [url, rawBody] = mockPost.mock.calls[0]
    // http.post 的载荷形参是 unknown；此处按 voucher-extract 请求体形状读取断言字段
    const body = rawBody as { filters: { date_from: string; date_to: string; account_codes: string[] } }
    expect(url).toContain('/sampling/voucher-extract')
    // 基准日 2025-12-31，默认前 5 后 5（原前 5 后 10，用户拍板改默认）→ 2025-12-26 至 2026-01-05
    expect(body.filters.date_from).toBe('2025-12-26')
    expect(body.filters.date_to).toBe('2026-01-05')
    expect(body.filters.account_codes).toEqual(['1122'])
  })

  it('取侧决定实际查询区间：pre = 截止日前 N 天~当天，post = 次日~后 M 天（R4.13）', async () => {
    mockPost.mockResolvedValue({ data: { items: [], stats: {} } })
    const pre = useCutoffAutoSampling(makeOptions({ defaultConditions: { windowSide: 'pre', daysBefore: 3 } }))
    await pre.triggerCutoffFetch()
    const post = useCutoffAutoSampling(makeOptions({ defaultConditions: { windowSide: 'post', daysAfter: 2 } }))
    await post.triggerCutoffFetch()
    const [pb, qb] = mockPost.mock.calls.map(c => (c[1] as { filters: Record<string, unknown> }).filters)
    expect([pb.date_from, pb.date_to]).toEqual(['2025-12-28', '2025-12-31'])
    expect([qb.date_from, qb.date_to]).toEqual(['2026-01-01', '2026-01-02'])
    expect(pb.exclude_closing).toBe(true)
  })

  it('开始提取：取侧 / 结转排除 / 本表 item_id 随请求发出', async () => {
    mockPost.mockResolvedValueOnce({ data: { items: [], stats: {} } })
    const s = useCutoffAutoSampling(makeOptions({
      itemId: 'I2-13-rows', defaultConditions: { windowSide: 'pre', excludeClosing: false },
    }))
    await s.triggerExtraction()
    const body = mockPost.mock.calls[0][1] as Record<string, unknown>
    expect(mockPost.mock.calls[0][0]).toContain('/sampling/cutoff-extract')
    expect(body).toMatchObject({
      window_side: 'pre', exclude_closing: false, item_id: 'I2-13-rows', days_before: 5, days_after: 5,
    })
  })

  it('映射返回项为 ExtractedVoucher，按双日期判定（R25.4 / R4.7）', async () => {
    mockPost.mockResolvedValueOnce({
      data: {
        items: [
          // 凭证与单据都在基准日之前 → 正常
          {
            voucher_no: 'V-100',
            voucher_date: '2025-12-28',
            business_date: '2025-12-27',
            summary: '期前入账',
            debit_amount: '1000.00',
            credit_amount: null,
            account_code: '112201',
            account_name: '应收账款',
            voucher_type: '记',
          },
          // 凭证在基准日后、单据在基准日前 → 可能跨期
          {
            voucher_no: 'V-200',
            voucher_date: '2026-01-05',
            business_date: '2025-12-30',
            summary: '期后入账',
            debit_amount: null,
            credit_amount: '2000.00',
            account_code: '112201',
            account_name: '应收账款',
            voucher_type: '转',
          },
          // 缺单据日期：原先按单日期降级判跨期疑点，现在标「待补单据日期」、不判跨期
          {
            voucher_no: 'V-300',
            voucher_date: '2026-01-03',
            debit_amount: '50.00',
            account_code: '112201',
          },
        ],
        stats: { population_count: 3 },
      },
    })

    const { triggerCutoffFetch, extractedVouchers, previewVisible, cutoffErrorCount } = useCutoffAutoSampling(
      makeOptions({ year: ref(2025) }),
    )
    await triggerCutoffFetch()

    expect(extractedVouchers.value.length).toBe(3)
    const byNo = (no: string) => extractedVouchers.value.find(v => v.voucherNo === no)!

    expect(byNo('V-100').cutoffStatus).toBe('正常')
    expect(byNo('V-100').remark).toBe('')
    expect(byNo('V-100').debitAmount).toBe('1000.00')

    expect(byNo('V-200').cutoffStatus).toBe('可能跨期')
    expect(byNo('V-200').remark).toBe('跨期疑点')
    expect(byNo('V-200').creditAmount).toBe('2000.00')

    expect(byNo('V-300').cutoffStatus).toBe('待补单据日期')
    expect(byNo('V-300').remark).toBe('')
    expect(cutoffErrorCount.value).toBe(1)

    expect(previewVisible.value).toBe(true)
  })

  it('开始提取与一键取数同一判定：序时账无单据日期 ⇒ 都是「待补单据日期」', async () => {
    const item = { voucher_no: 'V-1', voucher_date: '2026-01-02', debit_amount: '10', account_code: '112201' }
    mockPost.mockResolvedValueOnce({ data: { items: [item], stats: {} } })
    const a = useCutoffAutoSampling(makeOptions())
    await a.triggerExtraction()
    mockPost.mockResolvedValueOnce({ data: { items: [item], stats: {} } })
    const b = useCutoffAutoSampling(makeOptions())
    await b.triggerCutoffFetch()
    expect(a.extractedVouchers.value[0].cutoffStatus).toBe('待补单据日期')
    expect(b.extractedVouchers.value[0].cutoffStatus).toBe('待补单据日期')
  })

  it('窗口外凭证被 filterByCutoffWindow 兜底裁剪（R25.3）', async () => {
    mockPost.mockResolvedValueOnce({
      data: {
        items: [
          { voucher_no: 'IN', voucher_date: '2026-01-05', debit_amount: '1', account_code: '112201' },
          { voucher_no: 'OUT', voucher_date: '2026-03-01', debit_amount: '1', account_code: '112201' },
        ],
        stats: {},
      },
    })

    const { triggerCutoffFetch, extractedVouchers } = useCutoffAutoSampling(
      makeOptions({ year: ref(2025) }),
    )
    await triggerCutoffFetch()

    const nos = extractedVouchers.value.map(v => v.voucherNo)
    expect(nos).toContain('IN')
    expect(nos).not.toContain('OUT')
  })
})

// ═══════════════════════════════════════════════════════════════════════════════
// 6. 面板参数双向同步（cutoff-panel-params-persistence R1）
// ═══════════════════════════════════════════════════════════════════════════════

describe('useCutoffAutoSampling - 面板参数双向同步', () => {
  beforeEach(() => { vi.useFakeTimers() })
  afterEach(() => { vi.useRealTimers() })

  it('首次挂载不报告（默认截止日、前后天数都不算用户改动）', () => {
    const onConfigChange = vi.fn()
    useCutoffAutoSampling(makeOptions({ onConfigChange }))
    vi.advanceTimersByTime(500)
    expect(onConfigChange).not.toHaveBeenCalled()
  })

  it('宿主写入 persistedConfig 不报告，且只改不同字段、不覆盖科目', () => {
    const onConfigChange = vi.fn()
    const persisted = ref<Partial<CutoffConfig> | null>(null)
    const { config } = useCutoffAutoSampling(makeOptions({
      onConfigChange,
      persistedConfig: persisted,
      defaultConditions: { summaryKeyword: '原摘要', voucherTypeFilter: ['记'] },
    }))
    const codes = config.value.accountCodes
    const types = config.value.voucherTypeFilter
    persisted.value = {
      daysBefore: 5,
      daysAfter: 8,
      summaryKeyword: '原摘要',
      accountCodes: ['9999'],
    }
    vi.advanceTimersByTime(500)
    expect(onConfigChange).not.toHaveBeenCalled()
    expect(config.value.daysAfter).toBe(8)
    expect(config.value.daysBefore).toBe(5)
    expect(config.value.summaryKeyword).toBe('原摘要')
    expect(config.value.accountCodes).toBe(codes)
    expect(config.value.voucherTypeFilter).toBe(types)
  })

  it('用户连续改天数只报告一次，带上最后的值', () => {
    const onConfigChange = vi.fn()
    const { config } = useCutoffAutoSampling(makeOptions({ onConfigChange }))
    config.value.daysBefore = 3
    config.value.daysBefore = 4
    vi.advanceTimersByTime(499)
    expect(onConfigChange).not.toHaveBeenCalled()
    vi.advanceTimersByTime(1)
    expect(onConfigChange).toHaveBeenCalledTimes(1)
    expect(onConfigChange.mock.calls[0][0].daysBefore).toBe(4)
    vi.advanceTimersByTime(500)
    expect(onConfigChange).toHaveBeenCalledTimes(1)
  })

  it('只读时改参数不报告', () => {
    const onConfigChange = vi.fn()
    const { config } = useCutoffAutoSampling(makeOptions({ onConfigChange, readonly: ref(true) }))
    config.value.daysBefore = 9
    vi.advanceTimersByTime(500)
    expect(onConfigChange).not.toHaveBeenCalled()
    expect(config.value.daysBefore).toBe(9)
  })

  it('mergePanelParams 没有不同字段时返回 null', () => {
    const { config } = useCutoffAutoSampling(makeOptions())
    expect(mergePanelParams(config.value, { daysBefore: 5, accountCodes: ['1'] })).toBeNull()
  })
})

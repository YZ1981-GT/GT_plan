/**
 * Unit Tests — D1TabWriteoffCheck 组件逻辑验证
 *
 * Spec: .kiro/specs/d1-writeoff-check/
 * Task: 3.5
 *
 * 测试 composable 的响应式行为和纯函数逻辑，不挂载 Vue 组件。
 * 覆盖：双模式切换、转回/核销合计行、预警高亮、跨Spec差异计算。
 *
 * **Validates: Requirements 1.2, 4.2, 12.6**
 */
import { describe, it, expect, vi } from 'vitest'
import { ref, nextTick } from 'vue'
import {
  useD1WriteoffCheck,
  isReversalExceedsProvision,
  isWriteoffExceedsProvision,
  judgeWriteoffAgainstProvision,
  getMissingReversalFields,
  getMissingWriteoffFields,
  sumArray,
  parseNum,
  type ReversalRow,
  type WriteoffRow,
} from '../../composables/useD1WriteoffCheck'

// ─── Helper: 创建 composable 实例 ─────────────────────────────────────────────

function createComposable(
  initialResponses: Record<string, any> = {},
  opts: { ooSessionActive?: boolean; isReadonly?: boolean } = {},
) {
  const map = new Map<string, any>(Object.entries(initialResponses))
  const allResponses = ref(map)
  const saveImmediate = vi.fn().mockResolvedValue(undefined)
  const saveDebouncedText = vi.fn()
  // P17：`ooSessionActive` 是**必填**项 —— 本 helper 原先不传，改成必填后本文件立刻打红，
  // 那正是「必填逼出接线」的证据，不是要绕开的麻烦。
  const ooSessionActive = ref(opts.ooSessionActive ?? false)
  const isReadonly = ref(opts.isReadonly ?? false)

  const result = useD1WriteoffCheck({
    allResponses: allResponses as any,
    wpId: ref('wp-1'),
    projectId: ref('proj-1'),
    saveImmediate,
    saveDebouncedText,
    isReadonly,
    ooSessionActive,
  })

  return { ...result, allResponses, saveImmediate, saveDebouncedText, ooSessionActive, isReadonly }
}

// ═══════════════════════════════════════════════════════════════════════════════
// 1. 双模式切换逻辑
// ═══════════════════════════════════════════════════════════════════════════════

describe('双模式切换逻辑', () => {
  it('editorMode ref 默认 html，可切换到 oo', () => {
    // editorMode 是组件内 ref，这里测试纯逻辑：
    // ooHealthy=false 时 oo 选项 disabled
    const editorMode = ref<'html' | 'oo'>('html')
    const ooHealthy = ref(true)

    expect(editorMode.value).toBe('html')
    editorMode.value = 'oo'
    expect(editorMode.value).toBe('oo')

    // ooHealthy 控制禁用
    ooHealthy.value = false
    const modeOptions = [
      { label: '结构化视图', value: 'html' },
      { label: '在线编辑', value: 'oo', disabled: !ooHealthy.value },
    ]
    expect(modeOptions[1].disabled).toBe(true)
  })

  it('ooHealthy=true 时在线编辑不禁用', () => {
    const ooHealthy = ref(true)
    const modeOptions = [
      { label: '结构化视图', value: 'html' },
      { label: '在线编辑', value: 'oo', disabled: !ooHealthy.value },
    ]
    expect(modeOptions[1].disabled).toBe(false)
  })
})

// ═══════════════════════════════════════════════════════════════════════════════
// 2. 转回/核销合计行正确性
// ═══════════════════════════════════════════════════════════════════════════════

describe('转回/核销合计行正确性', () => {
  it('reversalTotalE/F 正确 SUM 多行', () => {
    const rows: ReversalRow[] = [
      { id: '1', unitName: 'A', reason: '', recoveryMethod: '', originalBasis: '', reversalAmount: 100, priorProvisionAmount: 200, reasonabilityAnalysis: '', indexRef: '' },
      { id: '2', unitName: 'B', reason: '', recoveryMethod: '', originalBasis: '', reversalAmount: 300, priorProvisionAmount: 500, reasonabilityAnalysis: '', indexRef: '' },
    ]

    const initial = { 'D1-writeoff-reversal-rows': { item_id: 'D1-writeoff-reversal-rows', conclusion: null, remark: JSON.stringify(rows) } }
    const { reversalTotalE, reversalTotalF } = createComposable(initial)

    expect(reversalTotalE.value).toBe(400)
    expect(reversalTotalF.value).toBe(700)
  })

  it('writeoffTotalC 正确 SUM 多行', () => {
    const rows: WriteoffRow[] = [
      { id: '1', unitName: 'X', noteNature: '', writeoffAmount: 1000, writeoffReason: '', writeoffProcedure: '', isRelatedPartyGenerated: '', reasonabilityAnalysis: '', indexRef: '' },
      { id: '2', unitName: 'Y', noteNature: '', writeoffAmount: 2500, writeoffReason: '', writeoffProcedure: '', isRelatedPartyGenerated: '', reasonabilityAnalysis: '', indexRef: '' },
      { id: '3', unitName: 'Z', noteNature: '', writeoffAmount: 500, writeoffReason: '', writeoffProcedure: '', isRelatedPartyGenerated: '', reasonabilityAnalysis: '', indexRef: '' },
    ]

    const initial = { 'D1-writeoff-writeoff-rows': { item_id: 'D1-writeoff-writeoff-rows', conclusion: null, remark: JSON.stringify(rows) } }
    const { writeoffTotalC } = createComposable(initial)

    expect(writeoffTotalC.value).toBe(4000)
  })

  it('空行时合计为 0', () => {
    const { reversalTotalE, reversalTotalF, writeoffTotalC } = createComposable()
    expect(reversalTotalE.value).toBe(0)
    expect(reversalTotalF.value).toBe(0)
    expect(writeoffTotalC.value).toBe(0)
  })
})

// ═══════════════════════════════════════════════════════════════════════════════
// 3. 预警高亮显示条件
// ═══════════════════════════════════════════════════════════════════════════════

describe('预警高亮显示条件', () => {
  it('reversalExceedsProvision: E > F 且 E > 0 时返回 true', () => {
    expect(isReversalExceedsProvision(500, 300)).toBe(true)
    expect(isReversalExceedsProvision(100, 100)).toBe(false)
    expect(isReversalExceedsProvision(0, 100)).toBe(false)
    expect(isReversalExceedsProvision(-10, -20)).toBe(false)
  })

  it('writeoffExceedsProvision: writeoffTotalC > d14ProvisionTotal 时返回 true', () => {
    expect(isWriteoffExceedsProvision(5000, 3000)).toBe(true)
    expect(isWriteoffExceedsProvision(1000, 3000)).toBe(false)
    expect(isWriteoffExceedsProvision(5000, null)).toBe(false)
    expect(isWriteoffExceedsProvision(5000, 0)).toBe(false)
  })

  it('missingReversalFields: amount>0 且字段为空时返回缺失字段', () => {
    const row: ReversalRow = { id: '1', unitName: '', reason: '', recoveryMethod: '', originalBasis: '', reversalAmount: 100, priorProvisionAmount: 0, reasonabilityAnalysis: '', indexRef: '' }
    expect(getMissingReversalFields(row)).toEqual(['reason', 'reasonabilityAnalysis'])
  })

  it('missingReversalFields: amount=0 时无必填要求', () => {
    const row: ReversalRow = { id: '1', unitName: '', reason: '', recoveryMethod: '', originalBasis: '', reversalAmount: 0, priorProvisionAmount: 0, reasonabilityAnalysis: '', indexRef: '' }
    expect(getMissingReversalFields(row)).toEqual([])
  })

  it('missingWriteoffFields: amount>0 且字段为空时返回缺失字段', () => {
    const row: WriteoffRow = { id: '1', unitName: '', noteNature: '', writeoffAmount: 200, writeoffReason: '', writeoffProcedure: '', isRelatedPartyGenerated: '', reasonabilityAnalysis: '', indexRef: '' }
    expect(getMissingWriteoffFields(row)).toEqual(['writeoffReason', 'writeoffProcedure', 'reasonabilityAnalysis'])
  })

  it('missingWriteoffFields: amount=0 时无必填要求', () => {
    const row: WriteoffRow = { id: '1', unitName: '', noteNature: '', writeoffAmount: 0, writeoffReason: '', writeoffProcedure: '', isRelatedPartyGenerated: '', reasonabilityAnalysis: '', indexRef: '' }
    expect(getMissingWriteoffFields(row)).toEqual([])
  })
})

// ═══════════════════════════════════════════════════════════════════════════════
// 4. 跨Spec差异计算
// ═══════════════════════════════════════════════════════════════════════════════

describe('跨Spec差异计算', () => {
  /**
   * 🔴 fixture 必须播种 **D1-4 真实行数据**（`D1-bd-portfolio-rows` 的变动列）。
   *
   * 改造前这两个用例播种的是 `D1-adj-bad-debt-reversal` / `-writeoff` —— 那两个键
   * 正是 D1-16 自己「同步到 D1-4」时写的，D1-4（`useD1BadDebt`）从不读也从不写，
   * 于是跨表核对退化为**自比自**，测试恒绿而真实场景下的差异永远看不出来。
   */
  const d14Rows = (patch: { currentReversal?: number; currentWriteOff?: number }) => ({
    'D1-bd-portfolio-rows': {
      item_id: 'D1-bd-portfolio-rows',
      conclusion: null,
      remark: JSON.stringify([
        {
          rowId: 'fixed-portfolio',
          category: 'portfolio',
          label: '按组合计提',
          isSubRow: false,
          priorUnadjusted: 0,
          priorAje: 0,
          priorRje: 0,
          currentProvision: 0,
          currentRecovery: 0,
          currentReversal: patch.currentReversal ?? 0,
          currentWriteOff: patch.currentWriteOff ?? 0,
          currentOther: 0,
          currentAje: 0,
          currentRje: 0,
        },
      ]),
    },
  })

  it('reversalDiff 正确计算本表合计 - D1-4合计', () => {
    const rows: ReversalRow[] = [
      { id: '1', unitName: '', reason: '', recoveryMethod: '', originalBasis: '', reversalAmount: 500, priorProvisionAmount: 800, reasonabilityAnalysis: '', indexRef: '' },
    ]
    const initial = {
      'D1-writeoff-reversal-rows': { item_id: 'D1-writeoff-reversal-rows', conclusion: null, remark: JSON.stringify(rows) },
      ...d14Rows({ currentReversal: 400 }),
    }
    const { reversalDiff } = createComposable(initial)
    // 本表500 - D1-4的400 = 100
    expect(reversalDiff.value).toBe(100)
  })

  it('writeoffDiff 正确计算', () => {
    const rows: WriteoffRow[] = [
      { id: '1', unitName: '', noteNature: '', writeoffAmount: 300, writeoffReason: '', writeoffProcedure: '', isRelatedPartyGenerated: '', reasonabilityAnalysis: '', indexRef: '' },
    ]
    const initial = {
      'D1-writeoff-writeoff-rows': { item_id: 'D1-writeoff-writeoff-rows', conclusion: null, remark: JSON.stringify(rows) },
      ...d14Rows({ currentWriteOff: 300 }),
    }
    const { writeoffDiff } = createComposable(initial)
    // 本表300 - D1-4的300 = 0
    expect(writeoffDiff.value).toBe(0)
  })

  it('🔴 同步到 D1-4 真正回写 D1-4 行（旧实现写的键 D1-4 从不读）', () => {
    const rows: ReversalRow[] = [
      { id: '1', unitName: '', reason: '', recoveryMethod: '', originalBasis: '', reversalAmount: 777, priorProvisionAmount: 900, reasonabilityAnalysis: '', indexRef: '' },
    ]
    const api = createComposable({
      'D1-writeoff-reversal-rows': { item_id: 'D1-writeoff-reversal-rows', conclusion: null, remark: JSON.stringify(rows) },
    })
    expect((api as any).syncReversalToD14()).toEqual({ ok: true })
    const written = (api as any).allResponses.value.get('D1-bd-portfolio-rows')
    expect(written).toBeTruthy()
    const parsed = JSON.parse(written.remark)
    expect(parsed[0].rowId).toBe('fixed-portfolio')
    expect(parsed[0].currentReversal).toBe(777)
    // 回写后跨表差异归零（现在是真实一致，不是自比自）
    expect(api.reversalDiff.value).toBe(0)
  })

  it('D1-4 未加载时 diff 为 null', () => {
    const { reversalDiff, writeoffDiff } = createComposable()
    expect(reversalDiff.value).toBeNull()
    expect(writeoffDiff.value).toBeNull()
  })
})

// ═══════════════════════════════════════════════════════════════════════════════
// D1 修复方案 F2：核销超计提三态判定（缺对比基准显示「未判定」，不静默 false）
// ═══════════════════════════════════════════════════════════════════════════════

describe('judgeWriteoffAgainstProvision 三态判定', () => {
  it('本期计提 null ⇒ 未判定，原因说明 D1-4 未填', () => {
    const j = judgeWriteoffAgainstProvision(50000, null)
    expect(j.status).toBe('undetermined')
    expect(j.status === 'undetermined' && j.reason).toContain('D1-4 坏账准备明细表未填')
  })

  it('本期计提 0 ⇒ 未判定，原因说明本期计提合计为 0', () => {
    const j = judgeWriteoffAgainstProvision(50000, 0)
    expect(j.status).toBe('undetermined')
    expect(j.status === 'undetermined' && j.reason).toContain('D1-4 本期计提合计为 0')
  })

  it('核销 ≤ 本期计提 ⇒ 未超', () => {
    expect(judgeWriteoffAgainstProvision(30000, 30000)).toEqual({ status: 'ok' })
    expect(judgeWriteoffAgainstProvision(10000, 30000)).toEqual({ status: 'ok' })
  })

  it('核销 > 本期计提 ⇒ 超计提，且与布尔判定一致', () => {
    expect(judgeWriteoffAgainstProvision(50000, 30000)).toEqual({ status: 'exceeds' })
    expect(isWriteoffExceedsProvision(50000, 30000)).toBe(true)
  })

  // 对比基准 = D1-4 本期计提合计（单项 + 组合；用户 2026-12-13 拍板，修复方案 F2 选项 a）
  const writeoff = (amount: number) => ({
    'D1-writeoff-writeoff-rows': {
      item_id: 'D1-writeoff-writeoff-rows', conclusion: null,
      remark: JSON.stringify([{ id: 'w1', unitName: '甲', writeoffAmount: amount }]),
    },
  })
  const d14Provision = (individual: number[], portfolio: number[]) => {
    const rows = (key: string, category: string, amounts: number[]) => ({
      [key]: {
        item_id: key, conclusion: null,
        remark: JSON.stringify(amounts.map((v, i) => ({
          rowId: `${category}-${i}`, category, label: `${category}-${i}`, isSubRow: i > 0,
          priorUnadjusted: 100000, currentProvision: v, currentWriteOff: 0,
        }))),
      },
    })
    return {
      ...(individual.length ? rows('D1-bd-individual-rows', 'individual', individual) : {}),
      ...(portfolio.length ? rows('D1-bd-portfolio-rows', 'portfolio', portfolio) : {}),
    }
  }

  it('composable：D1-4 无明细行 ⇒ 未判定（不是静默「未超」）', () => {
    const c = createComposable(writeoff(50000))
    expect(c.writeoffTotalC.value).toBe(50000)
    expect(c.d14ProvisionTotal.value).toBeNull()
    expect(c.writeoffExceedsProvision.value).toBe(false)
    expect(c.writeoffProvisionJudgement.value).toEqual({
      status: 'undetermined', reason: '核销是否超过本期计提：未判定（D1-4 坏账准备明细表未填）',
    })
  })

  it('composable：D1-4 有行但本期计提合计为 0 ⇒ 未判定', () => {
    const c = createComposable({ ...writeoff(50000), ...d14Provision([0], [0]) })
    expect(c.d14ProvisionTotal.value).toBe(0)
    expect(c.writeoffExceedsProvision.value).toBe(false)
    expect(c.writeoffProvisionJudgement.value).toEqual({
      status: 'undetermined', reason: '核销是否超过本期计提：未判定（D1-4 本期计提合计为 0）',
    })
  })

  it('验收：D1-4 计提 3 万、D1-16 核销 5 万 ⇒ 超计提', () => {
    const c = createComposable({ ...writeoff(50000), ...d14Provision([], [30000]) })
    expect(c.d14ProvisionTotal.value).toBe(30000)
    expect(c.writeoffProvisionJudgement.value).toEqual({ status: 'exceeds' })
    expect(c.writeoffExceedsProvision.value).toBe(true)
  })

  it('composable：本期计提合计 = 单项 + 组合各行之和；核销不超 ⇒ 未超', () => {
    // 单项 20,000 + 组合 25,000 + 组合子行 5,000 = 50,000；核销 50,000 不超（严格大于才报）
    const c = createComposable({ ...writeoff(50000), ...d14Provision([20000], [25000, 5000]) })
    expect(c.d14ProvisionTotal.value).toBe(50000)
    expect(c.writeoffProvisionJudgement.value).toEqual({ status: 'ok' })
    expect(c.writeoffExceedsProvision.value).toBe(false)
  })

  it('composable：单项 + 组合合计后仍不足 ⇒ 超计提（两部分都计入）', () => {
    // 只看组合（30,000）会判超，只看单项（30,000）也会判超，合计 60,000 才判未超 ⇒ 用 55,000 验两部分都算进去
    const ok = createComposable({ ...writeoff(55000), ...d14Provision([30000], [30000]) })
    expect(ok.writeoffProvisionJudgement.value).toEqual({ status: 'ok' })
    const exceeds = createComposable({ ...writeoff(65000), ...d14Provision([30000], [30000]) })
    expect(exceeds.writeoffProvisionJudgement.value).toEqual({ status: 'exceeds' })
  })
})

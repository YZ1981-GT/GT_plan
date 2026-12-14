/**
 * formulaSurfacedRowView — 前端行视图判定（spec d1-formula-center-value-and-binding-closure 任务 9.2）
 *
 * Property 8：随机组合 Instance_Entry 形状与执行结果映射，参考判定在本文件独立实现：
 *   - 计算值文本：执行结果有数值 → 执行结果；否则 current_value → current_values → value_summary 第一个存在的
 *   - degraded 为真 ⇔ 有降级标签；有 template_ref ⇔ 提示含「模板单元格：」
 *   - 徽标类型由 ok 决定（true→success / false→danger / null→info）
 *   - 分类 logic_check 且无 check_status ⇔ 有「页面实时计算」提示
 * 变异：执行结果优先级放到 current_value 之后 ⇒ checkValueText 抛错（保留为用例）。
 *
 * **Validates: Requirements 4.5, 6.6, 6.7, 7.1, 7.2, 7.3**
 */
import { describe, it, expect } from 'vitest'
import fc from 'fast-check'
import { fmtAmount } from '@/utils/formatters'
import {
  surfacedValueText,
  surfacedValueTitle,
  surfacedCheckBadge,
  surfacedRealtimeHint,
  surfacedDegradedTag,
  surfacedTemplateTip,
  surfacedIndent,
  SURFACED_DEGRADED_TAG,
  SURFACED_REALTIME_HINT,
  type SurfacedRow,
  type FormulaResults,
} from '../formulaSurfacedRowView'

type ValueTextFn = (row: SurfacedRow, results?: FormulaResults | null) => string | null

// ── 生成器：各可选字段存在 / 缺失 / 空值 ─────────────────────────────
const recordedValue = fc.oneof(
  fc.integer({ min: -1_000_000, max: 1_000_000 }),
  fc.constantFrom(0, 1, 0.0801, 12.345, '88.5', '非数值文本', true, false),
)

const unitArb = fc.constantFrom('ratio', 'bool', 'count', null)

const partArb = fc.record(
  {
    label: fc.constantFrom('期末', '期初', null),
    value: fc.oneof(recordedValue, fc.constantFrom(null, '')),
    value_key: fc.constantFrom('wp:x:D1-adj:a', 'wp:x:D1-adj:b', null),
    unit: unitArb,
  },
  { requiredKeys: [] },
)

const rowArb: fc.Arbitrary<SurfacedRow> = fc.record(
  {
    row_code: fc.constantFrom('r1', '', null),
    id: fc.constantFrom('i1', '', null),
    formula_category: fc.constantFrom('logic_check', 'calculation', 'validation', null),
    current_value: fc.oneof(recordedValue, fc.constantFrom(null, '')),
    value_key: fc.constantFrom('wp:x:D1-adj:total', null),
    value_unit: unitArb,
    current_values: fc.oneof(
      fc.constant(null),
      fc.array(fc.oneof(partArb, fc.constant(null as never)), { maxLength: 3 }),
    ),
    value_summary: fc.oneof(
      fc.constant(null),
      fc.record(
        {
          count: fc.oneof(fc.integer({ min: 0, max: 5 }), fc.constant(null)),
          value_key_prefixes: fc.constantFrom(['wp:x:D1-bd-ind-rows:'], [], null),
        },
        { requiredKeys: [] },
      ),
    ),
    check_status: fc.oneof(
      fc.constant(null),
      fc.record(
        {
          ok: fc.constantFrom(true, false, null),
          diff: fc.oneof(fc.integer({ min: -9999, max: 9999 }), fc.constant(null)),
        },
        { requiredKeys: ['ok'] },
      ),
    ),
    degraded: fc.constantFrom(true, false, null),
    template_ref: fc.constantFrom('D1-2!C5', '', null),
    instance_key: fc.constantFrom('bank', '', null),
  },
  { requiredKeys: [] },
) as fc.Arbitrary<SurfacedRow>

const resultEntryArb = fc.oneof(
  fc.constant(null),
  fc.constant(undefined),
  fc.record({ value: fc.oneof(fc.integer({ min: -500_000, max: 500_000 }), fc.constantFrom(null, '77')) }),
)

const resultsArb = fc.oneof(
  fc.constant(null),
  fc.dictionary(fc.constantFrom('r1', 'i1', '', 'other'), resultEntryArb),
) as fc.Arbitrary<FormulaResults | null>

// ── 参考判定（独立实现） ─────────────────────────────────────────────
const blank = (v: unknown) => v === undefined || v === null || v === ''

function refRecorded(v: unknown, unit?: string | null): string {
  const n = Number(v)
  if (unit === 'bool' && (v === true || v === false || n === 1 || n === 0)) return v === true || n === 1 ? '是' : '否'
  if (!Number.isFinite(n)) return String(v)
  if (unit === 'ratio') return `${Math.abs(n * 100) < 0.005 ? '0.00' : (n * 100).toFixed(2)}%`
  if (unit === 'count' && Number.isInteger(n)) return n === 0 ? '0' : n.toLocaleString('zh-CN', { maximumFractionDigits: 0 })
  return fmtAmount(n, 2, true)
}

function refValueText(row: SurfacedRow, results: FormulaResults | null): string | null {
  const key = row.row_code ? row.row_code : row.id ? row.id : ''
  const entry = results ? results[key] : undefined
  const rv = entry ? entry.value : undefined
  if (typeof rv === 'number') return fmtAmount(rv)
  if (!blank(row.current_value)) return refRecorded(row.current_value, row.value_unit)
  const parts = (Array.isArray(row.current_values) ? row.current_values : []).filter(p => p !== null && typeof p === 'object')
  if (parts.length > 0) return parts.map(p => (blank(p.value) ? '—' : refRecorded(p.value, p.unit))).join(' / ')
  const count = row.value_summary ? row.value_summary.count : undefined
  if (typeof count === 'number' && count >= 1) return `${count} 行`
  return null
}

/** 计算值文本判定；被测函数作为参数传入，便于对变异实现断言打红 */
function checkValueText(fn: ValueTextFn, examples: [SurfacedRow, FormulaResults | null][] = []): void {
  fc.assert(
    fc.property(rowArb, resultsArb, (row, results) => {
      expect(fn(row, results)).toBe(refValueText(row, results))
    }),
    { numRuns: 5, examples },
  )
}

/** 变异：先取 current_value 再取执行结果（执行结果优先级放到 current_value 之后） */
const mutantValueText: ValueTextFn = (row, results) => {
  if (!blank(row.current_value)) return refRecorded(row.current_value)
  const rv = results?.[row.row_code || row.id || '']?.value
  if (typeof rv === 'number') return fmtAmount(rv)
  return surfacedValueText(row, results)
}

const CONFLICT_EXAMPLE: [SurfacedRow, FormulaResults | null] = [
  { row_code: 'r1', current_value: 100 },
  { r1: { value: 250 } },
]

describe('formulaSurfacedRowView 性质测试', () => {
  // Feature: d1-formula-center-value-and-binding-closure, Property 8: 前端行视图判定
  it('Property 8: 前端行视图判定', () => {
    fc.assert(
      fc.property(rowArb, resultsArb, (row, results) => {
        // 计算值文本：来源优先级
        expect(surfacedValueText(row, results)).toBe(refValueText(row, results))

        // 降级标签 ⇔ degraded 为真
        const tag = surfacedDegradedTag(row)
        expect(tag !== null).toBe(row.degraded === true)
        if (tag !== null) expect(tag).toBe(SURFACED_DEGRADED_TAG)

        // 模板提示 ⇔ 有 template_ref
        const tip = surfacedTemplateTip(row)
        const hasRef = !blank(row.template_ref)
        expect(tip !== null && tip.includes('模板单元格：')).toBe(hasRef)
        if (!hasRef) expect(tip).toBeNull()

        // 徽标类型由 ok 决定；无 check_status 无徽标
        const badge = surfacedCheckBadge(row)
        const cs = row.check_status
        if (cs && typeof cs === 'object') {
          const expected = cs.ok === true ? 'success' : cs.ok === false ? 'danger' : 'info'
          expect(badge?.type).toBe(expected)
        } else {
          expect(badge).toBeNull()
        }

        // 实时计算提示 ⇔ logic_check 且无 check_status
        const hint = surfacedRealtimeHint(row)
        const expectHint = row.formula_category === 'logic_check' && !cs
        expect(hint).toBe(expectHint ? SURFACED_REALTIME_HINT : null)

        // 实例展开行缩进 ⇔ 有 instance_key
        expect(surfacedIndent(row)).toBe(!blank(row.instance_key))
      }),
      { numRuns: 5, examples: [[CONFLICT_EXAMPLE[0], CONFLICT_EXAMPLE[1]]] },
    )
  })

  it('计算值文本判定对生产实现成立', () => {
    expect(() => checkValueText(surfacedValueText, [CONFLICT_EXAMPLE])).not.toThrow()
  })

  it('变异：执行结果优先级放到 current_value 之后 ⇒ 判定打红', () => {
    expect(() => checkValueText(mutantValueText, [CONFLICT_EXAMPLE])).toThrow()
  })

  it('变异：忽略显示单位（比率 / 判定按金额显示）⇒ 判定打红', () => {
    const ignoreUnit: ValueTextFn = (row, results) => surfacedValueText({
      ...row, value_unit: null,
      current_values: Array.isArray(row.current_values) ? row.current_values.map(p => (p ? { ...p, unit: null } : p)) : row.current_values,
    }, results)
    const unitExample: [SurfacedRow, FormulaResults | null] = [{ current_value: 0.0801, value_unit: 'ratio' }, null]
    expect(() => checkValueText(surfacedValueText, [unitExample])).not.toThrow()
    expect(() => checkValueText(ignoreUnit, [unitExample])).toThrow()
  })
})

describe('formulaSurfacedRowView 固定例', () => {
  it('执行结果优先于 current_value', () => {
    expect(surfacedValueText(CONFLICT_EXAMPLE[0], CONFLICT_EXAMPLE[1])).toBe(fmtAmount(250))
  })

  it('执行结果键回退到 id；非数值执行结果不算有数值', () => {
    expect(surfacedValueText({ id: 'i1', current_value: 5 }, { i1: { value: 9 } })).toBe(fmtAmount(9))
    expect(surfacedValueText({ row_code: 'r1', current_value: 5 }, { r1: { value: '9' as never } })).toBe('5.00')
  })

  it('current_value=0 显示 0.00；current_value 为空串或 null 视为不存在', () => {
    expect(surfacedValueText({ row_code: 'r1', current_value: 0 }, {})).toBe('0.00')
    expect(surfacedValueText({ row_code: 'r1', current_value: '', value_summary: { count: 2 } }, {})).toBe('2 行')
    expect(surfacedValueText({ row_code: 'r1', current_value: null }, {})).toBeNull()
  })

  it('parts 含 null 段显示「—」', () => {
    const row: SurfacedRow = { current_values: [{ label: '期末', value: 1234.5 }, { label: '期初', value: null }] }
    expect(surfacedValueText(row, null)).toBe(`${fmtAmount(1234.5, 2, true)} / —`)
  })

  it('ratio 显示百分比两位小数，悬浮仍为原值', () => {
    const row: SurfacedRow = { current_value: 0.0801, value_unit: 'ratio', value_key: 'wp:x:D1-pledge-rows:_aggregate:pledgeRatio' }
    expect(surfacedValueText(row, null)).toBe('8.01%')
    expect(surfacedValueTitle(row)).toContain('当前值 0.0801')
    expect(surfacedValueText({ current_value: 0, value_unit: 'ratio' }, null)).toBe('0.00%')
    const parts: SurfacedRow = { current_values: [{ label: '存在性', value: 0.5, unit: 'ratio' }, { label: '准确性', value: null, unit: 'ratio' }] }
    expect(surfacedValueText(parts, null)).toBe('50.00% / —')
    expect(surfacedValueTitle(parts)).toContain('存在性：0.5')
  })

  it('bool 显示是 / 否（1/true→是，0/false→否），悬浮仍为原值', () => {
    expect(surfacedValueText({ current_value: 1, value_unit: 'bool' }, null)).toBe('是')
    expect(surfacedValueText({ current_value: true, value_unit: 'bool' }, null)).toBe('是')
    expect(surfacedValueText({ current_value: 0, value_unit: 'bool' }, null)).toBe('否')
    expect(surfacedValueText({ current_value: false, value_unit: 'bool' }, null)).toBe('否')
    expect(surfacedValueTitle({ current_value: 0, value_unit: 'bool' })).toContain('当前值 0')
    expect(surfacedValueText({ current_value: 0, value_unit: null }, null)).toBe('0.00')
  })

  it('count 显示整数千分位、不带小数；非整数不截断按金额显示；悬浮仍为原值', () => {
    expect(surfacedValueText({ current_value: 1, value_unit: 'count' }, null)).toBe('1')
    expect(surfacedValueText({ current_value: 0, value_unit: 'count' }, null)).toBe('0')
    expect(surfacedValueText({ current_value: -0, value_unit: 'count' }, null)).toBe('0')
    expect(surfacedValueText({ current_value: 12345, value_unit: 'count' }, null)).toBe('12,345')
    expect(surfacedValueText({ current_value: '3', value_unit: 'count' }, null)).toBe('3')
    expect(surfacedValueText({ current_value: 2.5, value_unit: 'count' }, null)).toBe('2.50')
    expect(surfacedValueTitle({ current_value: 3, value_unit: 'count' })).toContain('当前值 3')
    const parts: SurfacedRow = { current_values: [{ label: '已核对笔数', value: 3, unit: 'count' }, { label: '已核对金额', value: 1200.5 }] }
    expect(surfacedValueText(parts, null)).toBe(`3 / ${fmtAmount(1200.5, 2, true)}`)
  })

  it('rows：count=0 返回 null，count≥1 显示「N 行」', () => {
    expect(surfacedValueText({ value_summary: { count: 0, value_key_prefixes: ['p:'] } }, null)).toBeNull()
    expect(surfacedValueText({ value_summary: { count: 3 } }, null)).toBe('3 行')
  })
})

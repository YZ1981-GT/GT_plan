/**
 * formulaSurfacedRowView — 说明列 / 来源列拆分与判定型徽标
 * （spec formula-center-generalization-and-coverage 任务 11.1，design C11）
 *
 * **Validates: Requirements 11.1, 11.2, 11.3**
 */
import { describe, it, expect } from 'vitest'
import { fmtAmount } from '@/utils/formatters'
import {
  splitDescription,
  surfacedDescriptionText,
  surfacedDescriptionTitle,
  surfacedSourceText,
  surfacedSourceTitle,
  surfacedCheckBadge,
  surfacedSourceHealth,
  type SurfacedRow,
} from '../formulaSurfacedRowView'

const ro = (extra: SurfacedRow): SurfacedRow => ({ id: 'D1:D1-12:x', readonly: true, row_code: 'D1-12', ...extra })

describe('splitDescription', () => {
  it('结尾单个 / 多个 ASCII 标识符被拆出（顿号、全角逗号、斜杠分隔）', () => {
    expect(splitDescription('质押比例（computePledgeRatio）')).toEqual({ text: '质押比例', symbols: ['computePledgeRatio'] })
    expect(splitDescription('合计（debitTotal、creditTotal）')).toEqual({ text: '合计', symbols: ['debitTotal', 'creditTotal'] })
    expect(splitDescription('上游勾稽提示（crossCheckRows，readD1CategoryTotal）'))
      .toEqual({ text: '上游勾稽提示', symbols: ['crossCheckRows', 'readD1CategoryTotal'] })
    expect(splitDescription('抽样进度（sampleCount / targetSampleSize）'))
      .toEqual({ text: '抽样进度', symbols: ['sampleCount', 'targetSampleSize'] })
  })

  it('只有标识符的说明拆完为空串', () => {
    expect(splitDescription('（ajeTotal，rjeTotal）')).toEqual({ text: '', symbols: ['ajeTotal', 'rjeTotal'] })
  })

  it('括号内含中文 / 连字符 / 空段，或结尾不是括号：原样、symbols 为空', () => {
    for (const s of [
      '原值区块取自 D1-2（readD1CategoryAmounts，经 readD1AdjudicationTotals 合并）',
      '按账龄分类区块取数（aggregateAgingByKeys，segment-driven）',
      '合计（A、）',
      '本期较期初变动额',
      '期初=0 时 N/A（calcChangeRate）；|比例|>30% 高亮',
      '账项调整(AJE)',
      '',
    ]) {
      expect(splitDescription(s)).toEqual({ text: s, symbols: [] })
    }
  })

  it('只拆最后一个括号段，前面的括号段保留', () => {
    expect(splitDescription('模板 B21（嵌套）（determineBusinessMode）')).toEqual({ text: '模板 B21（嵌套）', symbols: ['determineBusinessMode'] })
  })
})

describe('说明列', () => {
  it('只读投影行：显示文字不含标识符，悬浮「实现：…」并带模板单元格提示', () => {
    const row = ro({ formula_description: '质押比例（computePledgeRatio）', template_ref: 'D1-12!H18' })
    expect(surfacedDescriptionText(row)).toBe('质押比例')
    expect(surfacedDescriptionText(row)).not.toContain('computePledgeRatio')
    expect(surfacedDescriptionTitle(row)).toBe('实现：computePledgeRatio\n模板单元格：D1-12!H18')
  })

  it('只读投影行无标识符无模板引用：原样，悬浮为 undefined', () => {
    const row = ro({ formula_description: '本期较期初变动额' })
    expect(surfacedDescriptionText(row)).toBe('本期较期初变动额')
    expect(surfacedDescriptionTitle(row)).toBeUndefined()
  })

  it('非只读行（用户公式）说明原样，不拆', () => {
    const row: SurfacedRow = { id: 'f-1', readonly: false, formula_description: '用户写的（myFn）' }
    expect(surfacedDescriptionText(row)).toBe('用户写的（myFn）')
    expect(surfacedDescriptionTitle(row)).toBeUndefined()
    expect(surfacedDescriptionText(null)).toBe('')
  })
})

describe('来源列', () => {
  it('来源全是模块名 ⇒「{所属表} 页面计算」，悬浮「模块：…」', () => {
    const row = ro({ formula_source: 'useD1PledgeCheck' })
    expect(surfacedSourceText(row)).toBe('D1-12 页面计算')
    expect(surfacedSourceTitle(row)).toBe('模块：useD1PledgeCheck')
    const two = ro({ row_code: 'D2-1', formula_source: 'useD2Adjudication / useD2CrossSheet' })
    expect(surfacedSourceText(two)).toBe('D2-1 页面计算')
    expect(surfacedSourceTitle(two)).toBe('模块：useD2Adjudication / useD2CrossSheet')
  })

  it('来源含中文 / 非标识符字符：原样，悬浮为 undefined', () => {
    for (const s of ['Tier B 溯源', '报表规则映射(report_config BS-002)', 'D6-6 检查表', '公式推送', '']) {
      const row = ro({ formula_source: s })
      expect(surfacedSourceText(row)).toBe(s)
      expect(surfacedSourceTitle(row)).toBeUndefined()
    }
  })

  it('非只读行不替换', () => {
    const row: SurfacedRow = { id: 'f-1', readonly: false, row_code: 'D1-12', formula_source: 'useD1PledgeCheck' }
    expect(surfacedSourceText(row)).toBe('useD1PledgeCheck')
    expect(surfacedSourceTitle(row)).toBeUndefined()
  })
})

describe('判定型勾稽徽标（diff 为 null）', () => {
  it('ok=false 且 diff=null 显示「不一致」，不显示差额；ok=true 显示「一致」', () => {
    expect(surfacedCheckBadge({ check_status: { ok: false, diff: null } })).toEqual({ type: 'danger', text: '不一致' })
    expect(surfacedCheckBadge({ check_status: { ok: true, diff: null } })).toEqual({ type: 'success', text: '一致' })
  })

  it('有差额时仍显示「差异 X」', () => {
    expect(surfacedCheckBadge({ check_status: { ok: false, diff: -5000 } })?.text).toBe(`差异 ${fmtAmount(-5000, 2, true)}`)
  })
})


describe('数据不足勾稽徽标', () => {
  it('显式 not_executed 显示数据不足和具体原因，不与未刷新混淆', () => {
    expect(surfacedCheckBadge({ check_status: {
      status: 'not_executed', ok: null, diff: null,
      reason_code: 'missing_tb_amount', reason: '尚无试算平衡表数',
    } })).toEqual({ type: 'info', text: '数据不足', detail: '尚无试算平衡表数' })
    expect(surfacedCheckBadge({ check_status: { ok: null, diff: null } })).toEqual({ type: 'info', text: '未刷新' })
  })
})


describe('E1 值来源健康提示', () => {
  it('同科目多行只取一份 health，并按五态映射告警类型', () => {
    expect(surfacedSourceHealth([{ source_health: {
      status: 'fresh', text: 'E1 值来源已同步', reason: '213 条一致',
    } }, { source_health: { status: 'stale', text: '不应取到', reason: 'x' } }])).toEqual({
      type: 'success', title: 'E1 值来源已同步', detail: '213 条一致',
    })
    expect(surfacedSourceHealth([{ source_health: {
      status: 'stale', text: 'E1 值来源待刷新', reason: '缺 2 条',
    } }])?.type).toBe('warning')
    expect(surfacedSourceHealth([{ source_health: {
      status: 'invalid', text: 'E1 行标识异常', reason: '重复 id',
    } }])?.type).toBe('error')
    expect(surfacedSourceHealth([{ source_health: {
      status: 'no_source', text: '暂无来源', reason: '未填写',
    } }])?.type).toBe('info')
    expect(surfacedSourceHealth([])).toBeNull()
  })
})

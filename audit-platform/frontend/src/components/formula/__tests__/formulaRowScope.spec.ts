import { describe, expect, it } from 'vitest'
import { isPresetFormulaSource, isProjectStandard, rowEditScopeOf } from '../formulaRowScope'

const baseCtx = { selectedNodeKey: 'report_balance_sheet', activeReportType: 'balance_sheet', projectId: 'p1', reportStandardByType: {} }

describe('formulaRowScope', () => {
  it('项目级标准与预设来源判定', () => {
    expect(isProjectStandard('project:abc')).toBe(true)
    expect(isProjectStandard('soe_standalone')).toBe(false)
    expect(isPresetFormulaSource({ formula_source: 'check_presets.x' })).toBe(true)
    expect(isPresetFormulaSource({ formula_source: '试算表审定数' })).toBe(true)
    expect(isPresetFormulaSource({ formula_source: '其他' })).toBe(false)
  })

  it('编辑范围按底稿/附注/项目报表/模板报表区分', () => {
    expect(rowEditScopeOf({}, { ...baseCtx, selectedNodeKey: 'tb_detail' })).toBe('本项目试算表')
    expect(rowEditScopeOf({ formula_source: '底稿公式(wp_formula)' }, baseCtx)).toBe('本底稿单元格')
    expect(rowEditScopeOf({ id: 'note_user_1' }, baseCtx)).toBe('本项目附注章节')
    expect(rowEditScopeOf({ row_code: 'BS-003', _slot_key: 'balance_sheet:BS-003' }, baseCtx)).toBe('本项目报表')
    expect(rowEditScopeOf({ row_code: 'BS-003', applicable_standard: 'project:x' }, baseCtx)).toBe('本项目报表')
    expect(rowEditScopeOf({ row_code: 'BS-003', applicable_standard: 'soe_standalone' }, baseCtx)).toBe('报表模板')
  })
})

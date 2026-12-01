/**
 * 项目报表行映射未采用原因的中文说明（`tbProjectMappingIssueTexts`）+ 溯源面板真实挂载。
 *
 * 后端与报表同口径：公式在用时映射只核对，不一致写 `project_mapping_differs_from_formula`；公式为空才用
 * 映射取数，遇到同名多行、同码既加又减、方向与段不符、归不到任何段时不猜，在 `tb_source_codes.diagnostics` 里写原因。
 * 实测（2026-12-01 只读）：重药控股安徽 I6 有 IS-006、IS-024 两行都叫「研发费用」⇒ 未采用项目映射。
 * 面板不显示这些原因，审计师看到的只是「报表规则映射」，不知道去科目映射里改哪一条。
 *
 * spec: .kiro/specs/i-cycle-runtime-wiring-and-disclosure-closure/ 任务 6
 */
import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'

import WpFourTableSourcePanel from '../../../shared/WpFourTableSourcePanel.vue'
import { tbProjectMappingIssueTexts, type TbSourceCodes } from '../tbSourceCodes'

const AMBIGUOUS: TbSourceCodes = {
  wp_code: 'I6',
  row_code: 'IS-006',
  row_name: '研发费用',
  resolved_from: 'report_config',
  gross: ['6604'],
  gross_standard: ['6604'],
  diagnostics: [
    {
      kind: 'ambiguous_project_report_lines',
      wp_code: 'I6',
      lines: [
        { report_line_code: 'IS-006', report_line_name: '研发费用' },
        { report_line_code: 'IS-024', report_line_name: '研发费用' },
      ],
    },
  ],
}

/** 宜宾实测形态：研发费用行映射多挂营业外收入 / 财务费用（6602 减项只为覆盖「公式里有」一侧） */
const DIFFERS = {
  kind: 'project_mapping_differs_from_formula',
  wp_code: 'I6',
  row_code: 'IS-006',
  mapping_only: [
    { code: '5301', chart_name: '营业外收入', mapping_sign: 'add' },
    { code: '5603', chart_name: '财务费用', mapping_sign: 'add' },
  ],
  formula_only: [{ code: '6602', chart_name: '', mapping_sign: 'subtract' }],
  lines: [{ report_line_code: 'IS-024', report_line_name: '研发费用', report_type: 'income_statement' }],
}

describe('tbProjectMappingIssueTexts', () => {
  it('同名多行：写明是哪几行、未采用项目映射、怎么改', () => {
    expect(tbProjectMappingIssueTexts(AMBIGUOUS)).toEqual([
      '本项目报表行映射里有 2 个报表行都对应本科目（IS-006 研发费用、IS-024 研发费用），无法确定取哪一行，'
        + '未采用项目映射；请在报表行映射中只保留一行',
    ])
  })

  it('同码既加又减、方向与段不符、归不到段、查询失败各给一句', () => {
    const texts = tbProjectMappingIssueTexts({
      diagnostics: [
        { kind: 'ambiguous_project_mapping_sign', standard_codes: ['1801'] },
        {
          kind: 'project_mapping_sign_mismatch',
          code: '1702',
          chart_name: '累计摊销',
          mapping_sign: 'add',
          expected_segment: 'amortization',
        },
        {
          kind: 'project_mapping_sign_mismatch',
          code: '1705',
          chart_name: '',
          mapping_sign: 'subtract',
          expected_segment: 'cost',
        },
        { kind: 'project_mapping_unclaimed', code: '1712', chart_name: '' },
        { kind: 'project_mapping_query_failed', message: 'boom' },
      ],
    })
    expect(texts).toEqual([
      '科目 1801 在本项目报表行映射里同时是加项和减项，方向无法判断，未采用',
      '科目 1702（累计摊销）在本项目报表行映射里是加项，与「累计摊销」的方向不符，未采用',
      '科目 1705 在本项目报表行映射里是减项，与「原值」的方向不符，未采用',
      '科目 1712 已映射到本报表行，但按科目名归不到本底稿的任何取数段，未采用',
      '读取本项目报表行映射失败，已改按报表规则取数',
    ])
  })

  it('映射与报表公式不一致：写明多出 / 缺少的科目与方向，说明按公式取数、去哪改', () => {
    expect(tbProjectMappingIssueTexts({ diagnostics: [DIFFERS] })).toEqual([
      '本项目报表行映射与报表公式（IS-006）不一致：映射里有、公式里没有 5301（营业外收入，加项）、'
        + '5603（财务费用，加项）；公式里有、映射里没有 6602（减项）。'
        + '底稿与报表一样按报表公式取数；若映射才是对的，请在公式管理里改本项目的报表公式',
    ])
  })

  it('其他诊断不归它管（chart_conflict / unclaimed 另有展示，重复映射已合并不用提示）', () => {
    expect(tbProjectMappingIssueTexts({
      diagnostics: [
        { kind: 'chart_conflict', code: '1703' },
        { kind: 'unclaimed', code: '1911' },
        { kind: 'duplicate_project_mapping', standard_code: '1922' },
      ],
    })).toEqual([])
    expect(tbProjectMappingIssueTexts(null)).toEqual([])
  })
})

describe('WpFourTableSourcePanel 显示项目映射未采用原因', () => {
  it('真实挂载：有项目映射诊断时出现告警条与逐条原因', () => {
    const wrapper = mount(WpFourTableSourcePanel, {
      props: { sourceCodes: AMBIGUOUS, grossLabel: '研发费用' },
      global: { plugins: [ElementPlus] },
    })
    const text = wrapper.text()
    expect(text).toContain('本项目报表行映射有需核对的地方（以下科目未按项目映射取数）')
    expect(text).toContain('IS-006 研发费用、IS-024 研发费用')
    wrapper.unmount()
  })

  it('真实挂载：映射与公式不一致的诊断同样出现在告警条里', () => {
    const wrapper = mount(WpFourTableSourcePanel, {
      props: { sourceCodes: { ...AMBIGUOUS, diagnostics: [DIFFERS] }, grossLabel: '研发费用' },
      global: { plugins: [ElementPlus] },
    })
    const text = wrapper.text()
    expect(text).toContain('本项目报表行映射有需核对的地方（以下科目未按项目映射取数）')
    expect(text).toContain('5301（营业外收入，加项）')
    wrapper.unmount()
  })

  it('没有项目映射诊断时不出现该告警条（其他循环零变化）', () => {
    const wrapper = mount(WpFourTableSourcePanel, {
      props: { sourceCodes: { ...AMBIGUOUS, diagnostics: [] }, grossLabel: '研发费用' },
      global: { plugins: [ElementPlus] },
    })
    expect(wrapper.text()).not.toContain('本项目报表行映射有需核对的地方')
    wrapper.unmount()
  })
})

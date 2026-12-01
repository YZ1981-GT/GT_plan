/**
 * 溯源面板原值 / 备抵两侧的来源标签（`tbSideSource`）+ 真实挂载。
 *
 * I 类段化信封（`segments`）不下发 `provision_resolved_from`：旧面板把 I1「累计摊销 + 减值准备」恒显示成
 * 「兜底科目」。2026-12-01 浏览器实测【测试】安徽页面链路 I1：后端三段都由报表公式
 * `TB('1701') − TB('1702') − TB('1703')` 认领（`resolved_from='report_config'`），面板却写「兜底科目」。
 *
 * spec: .kiro/specs/i-cycle-runtime-wiring-and-disclosure-closure/ 任务 6
 */
import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'

import WpFourTableSourcePanel from '../../../shared/WpFourTableSourcePanel.vue'
import { tbSideSource, type TbSegmentAccounts, type TbSourceCodes } from '../tbSourceCodes'

function seg(segment: string, label: string, code: string, resolvedFrom: string, absolute: boolean): TbSegmentAccounts {
  return { segment, label, standard: [code], original: [code], resolved_from: resolvedFrom as TbSegmentAccounts['resolved_from'], absolute }
}

/** 【测试】安徽页面链路 I1 的 render 下发形态（节选） */
const I1_FORMULA: TbSourceCodes = {
  wp_code: 'I1',
  row_code: 'BS-032',
  formula: "TB('1701','期末余额') - TB('1702','期末余额') - TB('1703','期末余额')",
  resolved_from: 'report_config',
  segments: [
    seg('cost', '账面原值', '1701', 'report_config', false),
    seg('amortization', '累计摊销', '1702', 'report_config', true),
    seg('impairment', '减值准备', '1703', 'report_config', true),
  ],
  gross: ['1701'],
  gross_standard: ['1701'],
  provision: ['1702', '1703'],
  provision_standard: ['1702', '1703'],
}

/** 旧项目公式只减累计摊销：减值准备段走段兜底码 */
const I1_MIXED: TbSourceCodes = {
  ...I1_FORMULA,
  formula: "TB('1701','期末余额') - TB('1702','期末余额')",
  segments: [
    seg('cost', '账面原值', '1701', 'report_config', false),
    seg('amortization', '累计摊销', '1702', 'report_config', true),
    seg('impairment', '减值准备', '1703', 'fallback', true),
  ],
}

describe('tbSideSource', () => {
  it('段化信封：各段同一来源 ⇒ 写该来源', () => {
    expect(tbSideSource(I1_FORMULA, 'gross')).toEqual({ label: '报表规则映射', tagType: 'success' })
    expect(tbSideSource(I1_FORMULA, 'provision')).toEqual({ label: '报表规则映射', tagType: 'success' })
  })

  it('段化信封：备抵各段来源不同 ⇒ 逐段写明，有兜底段时标黄', () => {
    expect(tbSideSource(I1_MIXED, 'provision')).toEqual({
      label: '累计摊销 报表规则映射、减值准备 兜底科目',
      tagType: 'warning',
    })
    expect(tbSideSource(I1_MIXED, 'gross')).toEqual({ label: '报表规则映射', tagType: 'success' })
  })

  it('公式为空、按项目报表行映射取数的段写「项目报表行映射」', () => {
    const i5: TbSourceCodes = {
      wp_code: 'I5',
      resolved_from: 'report_line_mapping',
      segments: [seg('cost', '其他非流动资产', '1922', 'report_line_mapping', false)],
    }
    expect(tbSideSource(i5, 'gross')).toEqual({ label: '项目报表行映射', tagType: 'success' })
  })

  it('二分 gross/provision 信封（无 segments）照旧读扁平字段', () => {
    const f1: TbSourceCodes = { resolved_from: 'report_config', provision_resolved_from: 'fallback' }
    expect(tbSideSource(f1, 'gross')).toEqual({ label: '报表规则映射', tagType: 'success' })
    expect(tbSideSource(f1, 'provision')).toEqual({ label: '兜底科目', tagType: 'warning' })
    expect(tbSideSource(null, 'provision')).toEqual({ label: '兜底科目', tagType: 'warning' })
  })
})

describe('WpFourTableSourcePanel 段化信封的来源标签', () => {
  it('真实挂载：I1 三段都由报表公式认领时，备抵侧不写「兜底科目」', () => {
    const wrapper = mount(WpFourTableSourcePanel, {
      props: {
        sourceCodes: I1_FORMULA,
        grossLabel: '无形资产原值（1701）',
        provisionLabel: '累计摊销（1702）+ 减值准备（1703）',
      },
      global: { plugins: [ElementPlus] },
    })
    const text = wrapper.text()
    expect(text).toContain('累计摊销（1702）+ 减值准备（1703） 报表规则映射')
    expect(text).not.toContain('兜底科目')
    wrapper.unmount()
  })

  it('真实挂载：来源不同时逐段写明', () => {
    const wrapper = mount(WpFourTableSourcePanel, {
      props: {
        sourceCodes: I1_MIXED,
        grossLabel: '无形资产原值（1701）',
        provisionLabel: '累计摊销（1702）+ 减值准备（1703）',
      },
      global: { plugins: [ElementPlus] },
    })
    expect(wrapper.text()).toContain('累计摊销 报表规则映射、减值准备 兜底科目')
    wrapper.unmount()
  })
})

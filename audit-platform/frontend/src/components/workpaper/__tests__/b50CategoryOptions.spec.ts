/**
 * B50 两套「类别」下拉不能串。
 *
 * 缺陷：GtB50RiskAssessment.vue 从 useB50RiskMatrix 导入了 B50-3 科目类别 CATEGORY_OPTIONS
 * （SCOT+ / 仅金额重大 / 其他），又在 setup 里声明了同名的报表层次风险因素类别（内控环境 / 管理层诚信 …）。
 * 局部常量遮住了导入，B50-3 重大账户表的「类别」下拉显示成风险因素类别，选出的 control_env 等值
 * computeSuggestedApproach 认不出，建议应对方案只剩「其他」能对上。
 */
import fs from 'node:fs'
import path from 'node:path'
import { describe, expect, it } from 'vitest'
import { CATEGORY_OPTIONS, computeSuggestedApproach } from '../composables/useB50RiskMatrix'

const SRC = fs.readFileSync(path.join(__dirname, '..', 'GtB50RiskAssessment.vue'), 'utf-8')

/** 取某个 update 处理器所在 el-select 里 el-option 的 v-for 数据源 */
function optionSourceNear(marker: string): string {
  const at = SRC.indexOf(marker)
  expect(at, `找不到 ${marker}`).toBeGreaterThan(-1)
  const tail = SRC.slice(at, at + 600)
  const m = tail.match(/<el-option v-for="opt in (\w+)"/)
  expect(m, `${marker} 后没有 el-option v-for`).not.toBeNull()
  return m![1]
}

describe('B50 类别下拉', () => {
  it('setup 里不再声明与导入同名的 CATEGORY_OPTIONS', () => {
    expect(SRC).not.toMatch(/\bconst CATEGORY_OPTIONS\b/)
    expect(SRC).toMatch(/import \{[^}]*\bCATEGORY_OPTIONS\b[^}]*\} from '\.\/composables\/useB50RiskMatrix'/)
  })

  it('B50-3 科目类别下拉用导入的 SCOT+ / 仅金额重大 / 其他', () => {
    expect(optionSourceNear("handleSetScopeField(row.name, 'category', v)")).toBe('CATEGORY_OPTIONS')
    expect(CATEGORY_OPTIONS.map((o) => o.value)).toEqual(['scot', 'amount_only', 'other'])
    // 这些值都能被建议应对方案识别
    expect(computeSuggestedApproach('scot', false)).toBe('combined')
    expect(computeSuggestedApproach('amount_only', false)).toBe('substantive')
  })

  it('Tab2 报表层次风险因素下拉用自己的风险因素类别', () => {
    expect(optionSourceNear("updateFsField(idx, 'category', v, true)")).toBe('FS_RISK_CATEGORY_OPTIONS')
    expect(SRC).toMatch(/const FS_RISK_CATEGORY_OPTIONS = \[\s*\{ value: 'control_env', label: '内控环境' \}/)
  })
})

/**
 * G6 ECL / G7 权益法 / G7 子公司三个宿主的模式开关：el-segmented 必须拿到选项数组。
 *
 * 三个 dual-mode composable 返回普通对象，`modeOptions` 是 ComputedRef；模板不会自动解包
 * 普通对象里的 ref。原来写 `:options="dualMode.modeOptions"`，el-segmented 收到 ComputedRef
 * 本身（`options.length` 为 undefined）⇒ 开关露出时一个选项都渲染不出来。
 * 同类已修先例：shared/__tests__/CycleStandaloneProcedureShell.modeOptions.spec.ts。
 */
import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const CASES = [
  { host: 'GtG6OtherBondInvestmentEcl.vue', composable: 'useG6EclDualMode.ts' },
  { host: 'GtG7EquityMethod.vue', composable: 'useG7EquityMethodDualMode.ts' },
  { host: 'GtG7EquitySubsidiary.vue', composable: 'useG7SubDualMode.ts' },
]

describe('G 循环宿主模式开关选项解包', () => {
  it.each(CASES)('$host 把 modeOptions.value 交给 el-segmented', ({ host, composable }) => {
    const composableSrc = readFileSync(resolve(__dirname, '../composables', composable), 'utf-8')
    // 前提：composable 返回的 modeOptions 是 computed（否则 `.value` 反而错）
    expect(composableSrc).toMatch(/const modeOptions = computed\(/)
    const hostSrc = readFileSync(resolve(__dirname, '..', host), 'utf-8')
    expect(hostSrc).toContain(':options="dualMode.modeOptions.value"')
    expect(hostSrc).not.toContain(':options="dualMode.modeOptions"')
  })
})

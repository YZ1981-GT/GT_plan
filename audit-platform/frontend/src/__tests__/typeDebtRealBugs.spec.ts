/**
 * 全量 vue-tsc 清零时查出的真缺陷（spec frontend-type-debt-zero 任务 1）。
 * CI 跑不了全量 vue-tsc（7GB runner 不够），这里逐条钉住，防止回退。
 */
import { describe, it, expect } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join, relative, resolve } from 'node:path'
import { useD4ReviewThreads } from '@/components/workpaper/composables/useD4ReviewThreads'
import * as formulaPaths from '@/services/apiPaths/formula'
import { createDefaultSoeLayers, h8SoeNoteCheckLocalTotal } from '@/components/workpaper/composables/h8SoeDisclosureModel'
import { ref } from 'vue'

const SRC = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const read = (rel: string) => readFileSync(resolve(SRC, rel), 'utf-8')

function sourceFiles(dir: string, base = dir): string[] {
  const out: string[] = []
  for (const name of readdirSync(dir)) {
    const full = join(dir, name)
    if (statSync(full).isDirectory()) {
      if (name !== '__tests__' && name !== 'node_modules') out.push(...sourceFiles(full, base))
    } else if (/\.(ts|vue)$/.test(name) && !/\.(spec|test)\.ts$/.test(name)) {
      out.push(relative(base, full).replace(/\\/g, '/'))
    }
  }
  return out
}

describe('模板 / 脚本标识符对得上', () => {
  it('H5 交叉验证显示折耗差异 deplDiff（旧模板写成 depDiff，金额显示为空）', () => {
    const src = read('components/workpaper/h5/core/H5TabAdjudication.vue')
    expect(src).toContain('crossValidation.value.deplDiff')
    expect(src).not.toMatch(/crossValidation\.value\.depDiff\b/)
  })

  it('H4「从四表库带入未审数」按钮的显示条件引用 script 里真实存在的计算属性', () => {
    const src = read('components/workpaper/h4/core/H4TabAdjudication.vue')
    expect(src).toContain('v-if="!props.isReadonly && hasH4FourTableSeed"')
    expect(src).toMatch(/const hasH4FourTableSeed = computed/)
  })

  it('B50 完成度徽标用到的两个常量都已导入（漏导入 ⇒ 渲染抛 TypeError）', () => {
    const src = read('components/workpaper/GtB50RiskAssessment.vue')
    const importBlock = src.slice(src.indexOf('resolveB50Completeness,'), src.indexOf("from './composables/b50Completeness'"))
    for (const name of ['B50_COMPLETENESS_LABEL', 'B50_COMPLETENESS_TAG_TYPE']) {
      if (src.includes(`${name}[`)) expect(importBlock, `${name} 模板在用却没导入`).toContain(name)
    }
  })

  it('K1-5 AI 说明取前 5 户债务人名称（行字段 debtorName，counterparty 不存在）', () => {
    const src = read('components/workpaper/k1/inspection/K1TabLargeAmount.vue')
    expect(src).toContain('topNames: dataRows.value.slice(0, 5).map((r) => r.debtorName)')
  })

  it('G1-6 推 A13 的名称键兜底用行主键 id（rowId 不存在）', () => {
    const src = read('components/workpaper/g1-trading-financial-assets/valuation/G1TabFairValueTest.vue')
    expect(src).toContain('nameKey: r.securityName || r.id,')
  })

  it('I1-9「回写 D5/K8/K9/I6」按钮不把点击事件当 silent 传入（否则手动点击不弹结果提示）', () => {
    const src = read('components/workpaper/i1/amortization/I1TabAmortizationAlloc.vue')
    expect(src).toContain('@click="handlePushToExpense()"')
    expect(src).not.toMatch(/@click="handlePushToExpense"/)
  })

  it('合并附注明细模板「按来源建议行」保留后端给的 category（丢了则「……」动态行区被当普通行保存）', () => {
    const src = read('components/consolidation/ConsolNoteDetailTemplateEditor.vue')
    const block = src.slice(src.indexOf('result.suggested_rows.map('), src.indexOf('已导入 ${result.suggested_rows.length} 行建议'))
    expect(block).toContain("category: r.category || 'required'")
  })

  it('M10 AI 生成的只读拦截读 props.isReadonly（裸 isReadonly 是 Vue 的 isReadonly() 函数）', () => {
    const src = read('components/workpaper/m10/core/M10TabAdjudication.vue')
    const fn = src.slice(src.indexOf('async function handleAI('))
    expect(fn.slice(0, 200)).toContain('if (props.isReadonly) return')
    expect(src).not.toMatch(/\bisReadonly\.value\b/)
  })
})

describe('D4 行级复核点', () => {
  it('useD4ReviewThreads 提供 getRowDot：同前缀有红点取红，否则取蓝', () => {
    const t = useD4ReviewThreads(ref(''))
    expect(typeof t.getRowDot).toBe('function')
    t.activeThreads.value = { 'D4-2-r1-amount': 'blue', 'D4-2-r1-note': 'red', 'D4-2-r2-amount': 'blue' }
    expect(t.getRowDot('D4-2', 'r1')).toBe('red')
    expect(t.getRowDot('D4-2', 'r2')).toBe('blue')
    expect(t.getRowDot('D4-2', 'r3')).toBeNull()
  })
})

describe('H8 国企「校对附注」本页比对值', () => {
  // 原实现遍历不存在的 block.items ⇒ 每次都落到「校对附注异常」
  it('取原值层期初合计（与附注首个合计行首列同口径），不抛错', () => {
    const layers = createDefaultSoeLayers()
    const cost = layers.find((l) => l.layer === 'cost')!
    cost.categories[0].begin = 100
    cost.categories[1].begin = 50.5
    cost.categories[1].increase = 999
    layers.find((l) => l.layer === 'dep')!.categories[0].begin = 30
    expect(h8SoeNoteCheckLocalTotal(layers)).toBe(150.5)
    expect(h8SoeNoteCheckLocalTotal([])).toBe(0)
  })
  it('页面不再遍历 block.items', () => {
    const src = read('components/workpaper/h8/core/H8TabDisclosureSoe.vue')
    expect(src).not.toMatch(/of block\.items\)/)
    expect(src).toContain('h8SoeNoteCheckLocalTotal(layers.value)')
  })
})

describe('公式端点表的引用都存在', () => {
  // 曾经 projectFormula.crossCheckByRow（实际登记在 formulaPanels）⇒ 每次 TypeError 被 catch 吞掉，标记恒空
  it('src 下 `<端点表>.<键>(` 的调用，键都在对应端点表里', () => {
    const tables = Object.fromEntries(
      Object.entries(formulaPaths).filter(([, v]) => v && typeof v === 'object'),
    ) as Record<string, Record<string, unknown>>
    const names = Object.keys(tables).filter((n) => n !== 'formulaApi')
    const pattern = new RegExp(`\\b(${names.join('|')})\\.(\\w+)\\b`, 'g')
    const files = sourceFiles(SRC).filter((f) => {
      const text = read(f)
      return /from '@\/services\/apiPaths\/formula'/.test(text)
    })
    expect(files.length).toBeGreaterThan(3)
    const bad: string[] = []
    for (const f of files) {
      for (const [, table, key] of read(f).matchAll(pattern)) {
        if (!(key in tables[table])) bad.push(`${f}: ${table}.${key}`)
      }
    }
    expect(bad).toEqual([])
  })
})

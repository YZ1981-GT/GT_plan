/**
 * 页签解析 · 前后端对拍夹具（多科目，前端侧生成器）
 *
 * spec: formula-center-subject-rollout 批 1（同 d3-formula-center-onboarding-pilot 任务 2.3 的做法，推广到多科目）
 *
 * 每个科目用 fast-check 生成页签名（中文前缀、可选编码、关键字、附注与上市 / 国企 / 国有、跳过页名、空白组合），
 * 用前端真函数 `resolve{C}SheetCode` 算结果，写 `backend/tests/fixtures/sheet_code_parity/{code}.json`；
 * 后端 `tests/formula_hub/test_sheet_code_parity.py` 用同一输入重放 `resolve_{code}_sheet_code` 断言相等。
 * **任一侧改判定顺序，另一侧必红。**
 *
 * 重新生成夹具（仅在有意改动路由或生成器后）：
 *   $env:UPDATE_SHEET_CODE_PARITY='1'; npx vitest run src/components/workpaper/composables/__tests__/generateSheetCodeParity.spec.ts
 */
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import fc from 'fast-check'
import { describe, expect, it } from 'vitest'

import { resolveD4SheetCode } from '../useD4SheetRouting'
import { resolveD5SheetCode } from '../useD5SheetRouting'
import { resolveD6SheetCode } from '../useD6SheetRouting'
import { resolveD7SheetCode } from '../useD7SheetRouting'
import { D4_FORMULA_SHEET_MAP } from '../d4FormulaSheets'
import { D5_FORMULA_SHEET_MAP } from '../d5FormulaSheets'
import { D6_FORMULA_SHEET_MAP } from '../d6FormulaSheets'
import { D7_FORMULA_SHEET_MAP } from '../d7FormulaSheets'

function repoRoot(): string {
  let dir = __dirname
  for (let i = 0; i < 12; i += 1) {
    try {
      readFileSync(resolve(dir, 'backend/app/services/formula_hub/formula_instance.py'))
      readFileSync(resolve(dir, 'audit-platform/frontend/package.json'))
      return dir
    } catch {
      dir = resolve(dir, '..')
    }
  }
  throw new Error('定位不到仓库根（双哨兵均未命中）')
}

const ROOT = repoRoot()
const FIXTURE_DIR = resolve(ROOT, 'backend/tests/fixtures/sheet_code_parity')
const UPDATE = process.env.UPDATE_SHEET_CODE_PARITY === '1'

interface SubjectRouting {
  resolver: (name: string) => string
  /** 页签清单（默认页签名必须回到自己的键） */
  roster: Record<string, string>
  codes: string[]
  keywords: string[]
  cjk: string
  /** 夹具必须覆盖的返回分支 */
  branches: string[]
}

const SUBJECTS: Record<string, SubjectRouting> = {
  D4: {
    resolver: resolveD4SheetCode,
    roster: D4_FORMULA_SHEET_MAP,
    codes: ['D4', 'D4A', 'D4-1', 'D4-2', 'D4-9', 'D4-22A', 'D4-22', 'D4-31', 'D4-31T', 'D4-36', 'D0-5', 'D4-01', 'D4a'],
    keywords: ['访谈记录与核对', '访谈记录', '上市', '国企', '国有', '附注', '审定表', '明细表'],
    cjk: '营业收入审定表主营业务其他明细调整分录会计政策重要指标毛利率分析客户访谈记录与核对示例附注披露信息上市公司国企国有',
    branches: ['skip', 'D4', 'D4A', 'D4-1', 'D4-22A', 'D4-31T', '附注上市', '附注国企'],
  },
  D5: {
    resolver: resolveD5SheetCode,
    roster: D5_FORMULA_SHEET_MAP,
    codes: ['D5', 'D5A', 'D5-1', 'D5-2', 'D5-3', 'D5-4', 'D5-5', 'D5-01'],
    keywords: ['目录', '底稿目录', '程序表', '审定', '明细', '调整分录', '公允价值', '附注', '上市', '国企'],
    cjk: '应收款项融资审定表明细调整分录公允价值测算程序附注披露信息上市公司国企国有',
    branches: ['skip', 'D5', 'D5A', 'D5-1', 'D5-2', 'D5-4', '附注上市', '附注国企'],
  },
  D6: {
    resolver: resolveD6SheetCode,
    roster: D6_FORMULA_SHEET_MAP,
    codes: ['D6', 'D6A', 'D6-1', 'D6-2', 'D6-3', 'D6-4', 'D6-5', 'D6-6', 'D6-7', 'D6-8', 'D6-9', 'D6-10', 'D6-01'],
    keywords: ['目录', '底稿目录', '程序表', '审定', '明细', '减值准备明细', '调整分录', '关联', '检查表', '减值政策',
      '减值准备测算', 'ECL', '转回', '核销', '附注', '上市', '国企'],
    cjk: '合同资产审定表明细减值准备调整分录关联方检查表政策测算转回核销附注披露信息上市公司国企国有',
    branches: ['skip', 'D6', 'D6A', 'D6-1', 'D6-2', 'D6-8', '附注上市', '附注国企'],
  },
  D7: {
    resolver: resolveD7SheetCode,
    roster: D7_FORMULA_SHEET_MAP,
    codes: ['D7', 'D7A', 'D7-1', 'D7-2', 'D7-3', 'D7-4', 'D7-5', 'D7-6', 'D7-7', 'D7-8', 'D7-01'],
    keywords: ['目录', '底稿目录', '程序表', '审定', '明细', '调整分录', '分析', '账龄', '关联方', '凭证', '附注', '上市', '国企'],
    cjk: '合同负债审定表明细调整分录汇总分析账龄年以上检查关联方凭证附注披露信息上市公司国企国有',
    branches: ['skip', 'D7', 'D7A', 'D7-1', 'D7-2', 'D7-5', '附注上市', '附注国企'],
  },
}

const skipArb = fc.constantFrom('GT_Custom', 'gt_custom', 'GT_CUSTOM')
const spaceArb = fc.constantFrom('', ' ', '  ', '\n', ' \n ')

function nameArb(s: SubjectRouting): fc.Arbitrary<string> {
  const prefixArb = fc.array(fc.constantFrom(...s.cjk), { minLength: 0, maxLength: 6 }).map((c) => c.join(''))
  const codeArb = fc.constantFrom(...s.codes)
  const keywordArb = fc.constantFrom(...s.keywords)
  return fc.oneof(
    { weight: 4, arbitrary: fc.tuple(prefixArb, codeArb).map(([p, c]) => p + c) },
    { weight: 3, arbitrary: fc.tuple(keywordArb, spaceArb).map(([k, sp]) => k + sp) },
    { weight: 2, arbitrary: fc.tuple(keywordArb, keywordArb).map(([a, b]) => a + b) },
    { weight: 1, arbitrary: skipArb },
    { weight: 1, arbitrary: fc.constant('') },
  ).chain((base) => fc.tuple(fc.constantFrom('', ' '), spaceArb).map(([pre, post]) => pre + base + post))
}

function fixedCases(code: string, s: SubjectRouting): string[] {
  return [
    '', code, `${code}A`, 'GT_Custom', '底稿目录',
    '附注披露信息（上市公司）', '附注披露信息（国企）', '附注披露信息（国有企业）',
    `${code}-2\n备注`, `审定表${code}-1\n审定`,  // 串中编码 + 尾随文字：区分 $\Z 与 MULTILINE $
    '附注披露信息（国企）审定表',               // 附注判定先于关键字兜底
    ...Object.values(s.roster),                 // 默认页签名都要回到自己的键（见下一个用例）
  ]
}

function buildFixture(code: string, s: SubjectRouting) {
  const arb = nameArb(s)
  fc.assert(fc.property(arb, (n) => typeof s.resolver(n) === 'string'), { numRuns: 5 })
  const seen = new Map<string, string>()
  const samples = Array.from({ length: 60 }, (_, i) => fc.sample(arb, { seed: 20261216 + i, numRuns: 1 })[0])
  for (const n of [...samples, ...fixedCases(code, s)]) {
    if (!seen.has(n)) seen.set(n, s.resolver(n))
  }
  const cases = [...seen.entries()]
    .map(([input, expected]) => ({ input, expected }))
    .sort((a, b) => (a.input < b.input ? -1 : a.input > b.input ? 1 : 0))
  return {
    _comment: `vitest generateSheetCodeParity.spec.ts 用前端真函数 resolve${code}SheetCode 生成（UPDATE_SHEET_CODE_PARITY=1 写盘）；`
      + `pytest tests/formula_hub/test_sheet_code_parity.py 重放后端 resolve_${code.toLowerCase()}_sheet_code 断言相等。`,
    cases,
  }
}

describe('页签解析对拍夹具（前后端一致）', () => {
  for (const [code, s] of Object.entries(SUBJECTS)) {
    it(`${code} 与后端夹具逐条一致`, () => {
      const fresh = JSON.parse(JSON.stringify(buildFixture(code, s)))
      const file = resolve(FIXTURE_DIR, `${code.toLowerCase()}.json`)
      if (UPDATE) {
        mkdirSync(FIXTURE_DIR, { recursive: true })
        writeFileSync(file, JSON.stringify(fresh, null, 2) + '\n', 'utf-8')
      }
      const stored = JSON.parse(readFileSync(file, 'utf-8'))
      expect(stored).toEqual(fresh)
    })

    it(`${code} 默认页签名经前端归一回到自己的键`, () => {
      for (const [key, label] of Object.entries(s.roster)) {
        expect(s.resolver(label), `${label} → ${key}`).toBe(key)
      }
    })

    it(`${code} 夹具覆盖主要返回分支`, () => {
      const { cases } = buildFixture(code, s)
      expect(cases.length).toBeGreaterThanOrEqual(40)
      const results = new Set(cases.map((c) => c.expected))
      for (const branch of s.branches) {
        expect(results.has(branch), `夹具应覆盖分支 ${branch}`).toBe(true)
      }
    })
  }
})

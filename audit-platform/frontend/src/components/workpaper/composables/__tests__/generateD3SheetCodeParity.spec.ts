/**
 * D3 页签解析 · 前后端对拍夹具（前端侧生成器，Property 1）
 *
 * spec: d3-formula-center-onboarding-pilot 任务 2.3（Requirements 1.4 / 1.5，design C1）
 *
 * fast-check 生成页签名（中文前缀、可选编码 D3A / D3-n、关键字、附注与上市 / 国企 / 国有、跳过页名、
 * 空白与尾随空格组合），用前端真函数 `resolveD3SheetCode` 算结果，写
 * `backend/tests/fixtures/d3_sheet_code_parity.json`；后端
 * `tests/formula_hub/test_d3_sheet_code_parity.py` 用同一输入重放断言相等。**任一侧改判定顺序，另一侧必红。**
 *
 * 重新生成夹具（仅在有意改动路由或生成器后）：
 *   $env:UPDATE_D3_SHEET_CODE_PARITY='1'; npx vitest run src/components/workpaper/composables/__tests__/generateD3SheetCodeParity.spec.ts
 */
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import fc from 'fast-check'
import { describe, expect, it } from 'vitest'

import { resolveD3SheetCode } from '../useD3SheetRouting'

function repoRoot(): string {
  let dir = __dirname
  for (let i = 0; i < 12; i += 1) {
    try {
      readFileSync(resolve(dir, 'backend/app/services/formula_hub/d3_formula_instance.py'))
      readFileSync(resolve(dir, 'audit-platform/frontend/package.json'))
      return dir
    } catch {
      dir = resolve(dir, '..')
    }
  }
  throw new Error('定位不到仓库根（双哨兵均未命中）')
}

const ROOT = repoRoot()
const FIXTURE = resolve(ROOT, 'backend/tests/fixtures/d3_sheet_code_parity.json')
const UPDATE = process.env.UPDATE_D3_SHEET_CODE_PARITY === '1'

// ─── 输入生成 ────────────────────────────────────────────────────────────────
const CJK = [...'预收账款审定表明细调整分录汇总分析账龄年以上检查关联方交易凭证披露信息公司上市公司国有企业长期往来款项性质']
const prefixArb = fc.array(fc.constantFrom(...CJK), { minLength: 0, maxLength: 6 }).map((chars) => chars.join(''))
const codeArb = fc.constantFrom('D3', 'D3A', 'D3-1', 'D3-2', 'D3-3', 'D3-4', 'D3-5', 'D3-6', 'D3-7', 'D3-8', 'D3-01')
const keywordArb = fc.constantFrom('目录', '底稿目录', '审定表', '明细表', '调整分录', '分析表', '账龄', '长期', '关联方', '关联关系', '检查表', '凭证', '附注')
const skipArb = fc.constantFrom('GT_Custom', 'gt_custom', 'GT_CUSTOM')
const spaceArb = fc.constantFrom('', ' ', '  ', '\n', ' \n ')

const nameArb = fc.oneof(
  { weight: 4, arbitrary: fc.tuple(prefixArb, codeArb).map(([p, c]) => p + c) },
  { weight: 3, arbitrary: fc.tuple(keywordArb, spaceArb).map(([k, s]) => k + s) },
  { weight: 2, arbitrary: fc.tuple(keywordArb, keywordArb).map(([a, b]) => a + b) },
  { weight: 1, arbitrary: skipArb },
  { weight: 1, arbitrary: fc.constant('') },
).chain((base) => fc.tuple(fc.constantFrom('', ' '), spaceArb).map(([pre, post]) => pre + base + post))

const FIXED = [
  '', 'D3', 'D3A',
  '附注披露信息（上市公司）', '附注披露信息（国企）', '附注披露信息（国有企业）',
  'GT_Custom', '底稿目录', '账龄1年以上的预收账款检查表D3-5',
  'D3-2\n备注', '审定表D3-1\n审定', '检查D3-7\nx',  // 串中编码 + 尾随文字：区分 $\Z 与 MULTILINE $
  // 附注判定先于关键字兜底（杀「附注挪到兜底之后」变异）：同时含附注+国企/国有与关键字
  '附注披露信息（国企）审定表', '附注披露信息（国有）明细表',
]

function buildFixture(): { _comment: string; cases: Array<{ input: string; expected: string }> } {
  // 性质自检：随机输入下前端函数必返字符串（numRuns=5，用户 2026-06 降速要求）
  fc.assert(
    fc.property(nameArb, (n) => typeof resolveD3SheetCode(n) === 'string'),
    { numRuns: 5 },
  )
  const seen = new Map<string, string>()
  // 随机采样逐条固定 seed（基于条目序号）——夹具必须可逐字节重现，否则「与后端夹具逐条一致」
  // 在每次 UPDATE 后复跑必红（fast-check 未固定 seed 时 fc.sample 每次结果不同）
  const samples = Array.from({ length: 60 }, (_, i) => fc.sample(nameArb, { seed: 20261214 + i, numRuns: 1 })[0])
  for (const n of [...samples, ...FIXED]) {
    if (!seen.has(n)) seen.set(n, resolveD3SheetCode(n))
  }
  const cases = [...seen.entries()]
    .map(([input, expected]) => ({ input, expected }))
    .sort((a, b) => (a.input < b.input ? -1 : a.input > b.input ? 1 : 0))
  return {
    _comment:
      'vitest generateD3SheetCodeParity.spec.ts 用前端真函数 resolveD3SheetCode 生成（UPDATE_D3_SHEET_CODE_PARITY=1 写盘）；'
      + 'pytest tests/formula_hub/test_d3_sheet_code_parity.py 重放后端 resolve_d3_sheet_code 断言相等。',
    cases,
  }
}

describe('D3 页签解析对拍夹具（Property 1: 页签解析前后端一致）', () => {
  it('与后端夹具逐条一致', () => {
    const fresh = JSON.parse(JSON.stringify(buildFixture()))
    if (UPDATE) writeFileSync(FIXTURE, JSON.stringify(fresh, null, 2) + '\n', 'utf-8')
    const stored = JSON.parse(readFileSync(FIXTURE, 'utf-8'))
    expect(stored).toEqual(fresh)
  })

  it('夹具覆盖主要返回分支且含固定例', () => {
    const { cases } = buildFixture()
    expect(cases.length).toBeGreaterThanOrEqual(40)
    const results = new Set(cases.map((c) => c.expected))
    for (const branch of ['skip', 'directory', 'D3', 'D3A', 'D3-1', 'D3-5', '附注上市', '附注国企']) {
      expect(results.has(branch), `夹具应覆盖分支 ${branch}`).toBe(true)
    }
    expect(cases.some((c) => c.input === '')).toBe(true)
  })
})
// @vitest-environment node
/**
 * Feature: formula-center-generalization-and-coverage, Property 12: 说明与来源拆分
 *
 * 说明列：结尾「（标识符[分隔标识符…]）」拆出后能还原原文、标识符全是 ASCII、显示文字不含标识符；
 * 括号内含中文（中文标识符）不拆。来源列：全是模块名 ⇒「{row_code} 页面计算」、悬浮含全部模块名；
 * 含中文的来源原样。变异（标识符正则放宽到含中文）在内存里重建同一段源码，性质必须打红。
 * esbuild 在 jsdom 下会因 TextEncoder 失败，本文件用 node 环境（被测函数不依赖 DOM）。
 *
 * **Validates: Requirements 11.1, 11.2**
 */
import { describe, it, expect } from 'vitest'
import fc from 'fast-check'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { transformSync } from 'esbuild'
import * as real from '../formulaSurfacedRowView'
import { isReadonlyProjectionRow } from '../formulaRowKind'
import type { SurfacedRow } from '../formulaSurfacedRowView'

type Api = Pick<typeof real,
  'splitDescription' | 'surfacedDescriptionText' | 'surfacedDescriptionTitle' | 'surfacedSourceText' | 'surfacedSourceTitle'>

const RUNS = { numRuns: 5 }
const ASCII_IDENT = /^[A-Za-z_$][A-Za-z0-9_$]*$/

// ── 生成器 ──
const CJK = [...'取数合计比例质押借贷账龄坏账核销']
/** 说明前缀：中文 / 数字 / 空格 / 标点（含全角括号），不含 ASCII 字母与 _ $，保证不会包含生成的标识符 */
const prefixArb = fc.string({ unit: fc.constantFrom(...CJK, ...'0123456789 =÷×+-：；%（）'), maxLength: 12 })
const identArb = fc.stringMatching(/^[A-Za-z_$][A-Za-z0-9_$]{0,10}$/)
/** 小写开头的模块名：不会是 row_code「D1-12」的子串 */
const moduleArb = fc.stringMatching(/^[a-z_$][A-Za-z0-9_$]{1,10}$/)
const sepArb = fc.constantFrom('、', '，', ',', '/', ' / ')
/** 中文标识符：放宽到含中文的正则下合法（至少一个中文字） */
const cjkIdentArb = fc.tuple(
  fc.string({ unit: fc.constantFrom(...CJK), minLength: 1, maxLength: 4 }),
  fc.stringMatching(/^[A-Za-z0-9_]{0,5}$/),
).map(([c, a]) => c + a)
/** 至少一个中文标识符、其余 ASCII 标识符的列表（顺序打乱） */
const mixedIdentsArb = fc.tuple(fc.array(identArb, { maxLength: 3 }), fc.array(cjkIdentArb, { minLength: 1, maxLength: 3 }), fc.nat())
  .map(([a, c, k]) => { const all = [...a, ...c]; const r = k % all.length; return [...all.slice(r), ...all.slice(0, r)] })
const rowCodeArb = fc.tuple(fc.constantFrom('D1', 'D2', 'E1', 'F2'), fc.integer({ min: 1, max: 20 })).map(([w, n]) => `${w}-${n}`)

const ro = (extra: SurfacedRow): SurfacedRow => ({ id: 'D1:x:y', readonly: true, ...extra })

// ── 性质 ──
function propRoundTrip(api: Api) {
  return fc.property(prefixArb, fc.array(identArb, { minLength: 1, maxLength: 4 }), sepArb, (t, S, sep) => {
    const original = `${t}（${S.join(sep)}）`
    const r = api.splitDescription(original)
    expect(r.text).toBe(t)
    expect(r.symbols).toEqual(S)
    expect(r.symbols.every(s => ASCII_IDENT.test(s))).toBe(true)
    expect(`${r.text}（${r.symbols.join(sep)}）`).toBe(original)
    const row = ro({ formula_description: original })
    const shown = api.surfacedDescriptionText(row)
    for (const s of S) expect(shown).not.toContain(s)
    expect(api.surfacedDescriptionTitle(row)).toBe(`实现：${S.join('、')}`)
  })
}

function propCjkNotSplit(api: Api) {
  return fc.property(prefixArb, mixedIdentsArb, sepArb, (t, S, sep) => {
    const original = `${t}（${S.join(sep)}）`
    expect(api.splitDescription(original)).toEqual({ text: original, symbols: [] })
    const row = ro({ formula_description: original })
    expect(api.surfacedDescriptionText(row)).toBe(original)
    expect(api.surfacedDescriptionTitle(row)).toBeUndefined()
  })
}

function propSourceModules(api: Api) {
  return fc.property(rowCodeArb, fc.array(moduleArb, { minLength: 1, maxLength: 3 }), fc.constantFrom('/', ' / '), (code, mods, sep) => {
    const row = ro({ row_code: code, formula_source: mods.join(sep) })
    const shown = api.surfacedSourceText(row)
    expect(shown).toBe(`${code} 页面计算`)
    for (const m of mods) expect(shown).not.toContain(m)
    const title = api.surfacedSourceTitle(row) ?? ''
    for (const m of mods) expect(title).toContain(m)
  })
}

function propSourceCjkKept(api: Api) {
  return fc.property(rowCodeArb, mixedIdentsArb, fc.constantFrom('/', ' / '), (code, parts, sep) => {
    const src = parts.join(sep)
    const row = ro({ row_code: code, formula_source: src })
    expect(api.surfacedSourceText(row)).toBe(src)
    expect(api.surfacedSourceTitle(row)).toBeUndefined()
  })
}

// ── 内存重建（变异用）：取「说明列 / 来源列」一节源码，esbuild 去类型后 new Function 执行，不写磁盘 ──
const SRC_PATH = fileURLToPath(new URL('../formulaSurfacedRowView.ts', import.meta.url))
const SECTION_START = 'const ASCII_IDENT_RE'
const SECTION_END = '/** 实例展开行'
const ORIGINAL_RE = 'const ASCII_IDENT_RE = /^[A-Za-z_$][A-Za-z0-9_$]*$/'
const MUTATED_RE = 'const ASCII_IDENT_RE = /^[A-Za-z_$\\u4e00-\\u9fff][A-Za-z0-9_$\\u4e00-\\u9fff]*$/'

function buildApi(mutate: (s: string) => string = s => s): Api {
  const raw = readFileSync(SRC_PATH, 'utf8')
  const start = raw.indexOf(SECTION_START)
  const end = raw.indexOf(SECTION_END)
  expect(start).toBeGreaterThan(0)
  expect(end).toBeGreaterThan(start)
  const section = mutate(raw.slice(start, end))
  const js = transformSync(section, { loader: 'ts', format: 'cjs' }).code
  const mod: { exports: Record<string, unknown> } = { exports: {} }
  new Function('module', 'exports', 'isReadonlyProjectionRow', 'surfacedTemplateTip', js)(
    mod, mod.exports, isReadonlyProjectionRow, real.surfacedTemplateTip)
  return mod.exports as unknown as Api
}

const allowCjk = (s: string) => {
  const out = s.replace(ORIGINAL_RE, MUTATED_RE)
  expect(out).not.toBe(s) // 靶点必须命中，否则变异是空操作
  return out
}

const PROPS = { propRoundTrip, propCjkNotSplit, propSourceModules, propSourceCjkKept }

describe('Property 12: 说明与来源拆分', () => {
  for (const [name, prop] of Object.entries(PROPS)) {
    it(`${name}（生产模块）`, () => { fc.assert(prop(real), RUNS) })
  }

  it('内存重建的原样源码同样满足全部性质（变异基线可信）', () => {
    const api = buildApi()
    for (const prop of Object.values(PROPS)) fc.assert(prop(api), RUNS)
  })

  it('变异：标识符正则放宽到含中文 ⇒ 中文不拆的两条性质打红', () => {
    const mutated = buildApi(allowCjk)
    expect(() => fc.assert(propCjkNotSplit(mutated), RUNS)).toThrow()
    expect(() => fc.assert(propSourceCjkKept(mutated), RUNS)).toThrow()
  })
})

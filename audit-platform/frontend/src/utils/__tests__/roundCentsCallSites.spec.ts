/**
 * 金额两位取整统一走 utils/decimal.ts 的 roundCents（frontend-type-debt-zero 任务 32）。
 *
 * 1. 调用点行为：改造过的公式引擎在 half-up 边界上与后端 Decimal ROUND_HALF_UP 一致。
 * 2. 源码守卫：生产代码不得再出现 `Math.round(x * 100) / 100`、`Math.round(x * 10000) / 100`
 *    与 `parseFloat(x.toFixed(2))` / `Number(x.toFixed(2))`（二进制先乘 100 / toFixed 按二进制值舍入，1.005 → 1.00）。
 */
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { calcFairValueAmount, calcFairValueDiff } from '@/components/workpaper/composables/useG8FormulaEngine'

const SRC = resolve(__dirname, '../..')

function sourceFiles(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) {
      if (name !== '__tests__' && name !== 'node_modules') sourceFiles(p, out)
    } else if (/\.(ts|vue)$/.test(name) && !/\.(spec|test)\.ts$/.test(name)) {
      out.push(p)
    }
  }
  return out
}

/** 去掉 // 与 /* *\/ 注释（够用：不处理字符串里的注释符） */
function stripComments(text: string): string {
  return text.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:'"`])\/\/.*$/gm, '$1')
}

/** text[i] === '(' → 配对 ')' 的下标 */
function matchParen(text: string, i: number): number {
  let depth = 0
  for (let j = i; j < text.length; j++) {
    if (text[j] === '(') depth++
    else if (text[j] === ')' && --depth === 0) return j
  }
  return -1
}

function offenders(text: string): string[] {
  const hits: string[] = []
  for (const m of text.matchAll(/Math\.round\s*\(/g)) {
    const lp = m.index! + m[0].length - 1
    const rp = matchParen(text, lp)
    if (rp < 0) continue
    const inner = text.slice(lp + 1, rp).replace(/,\s*$/, '').trim()
    if (/\*\s*100(00)?$/.test(inner) && /^\s*\/\s*100(?![\d.\w])/.test(text.slice(rp + 1))) {
      hits.push(text.slice(m.index!, rp + 8).replace(/\s+/g, ' '))
    }
  }
  for (const m of text.matchAll(/(?<![\w.$])(parseFloat|Number)\s*\(/g)) {
    const lp = m.index! + m[0].length - 1
    const rp = matchParen(text, lp)
    if (rp > 0 && text.slice(lp + 1, rp).trim().endsWith('.toFixed(2)')) {
      hits.push(text.slice(m.index!, rp + 1).replace(/\s+/g, ' '))
    }
  }
  return hits
}

describe('roundCents 调用点', () => {
  it('G8 公允价值金额 / 差额按十进制半分进位（原写法 0.03 × 5.5 = 0.16、1.005 → 1.00）', () => {
    expect(calcFairValueAmount(0.03, 5.5)).toBe(0.17)
    expect(calcFairValueAmount(1.005, 1)).toBe(1.01)
    expect(calcFairValueDiff(-1.005, 0)).toBe(-1.01)
  })
})

describe('源码守卫：金额两位取整只走 roundCents', () => {
  it('生产代码没有 Math.round(x*100)/100、Math.round(x*10000)/100、parseFloat/Number(x.toFixed(2))', () => {
    const bad: string[] = []
    for (const file of sourceFiles(SRC)) {
      for (const hit of offenders(stripComments(readFileSync(file, 'utf-8')))) {
        bad.push(`${relative(SRC, file).replace(/\\/g, '/')}: ${hit}`)
      }
    }
    expect(bad).toEqual([])
  })

  it('守卫本身能认出三种写法（防止判据失效后恒绿）', () => {
    expect(offenders('const a = Math.round(x * 100) / 100')).toHaveLength(1)
    expect(offenders('const b = Math.round((c / d) * 10000) / 100')).toHaveLength(1)
    expect(offenders('const c = Math.round(\n  (a - b) * 100,\n) / 100')).toHaveLength(1)
    expect(offenders('const d = parseFloat((a - b).toFixed(2))')).toHaveLength(1)
    expect(offenders('const e = Number(v.toFixed(2))')).toHaveLength(1)
    expect(offenders('const f = Math.round(x * 100)')).toHaveLength(0)
    expect(offenders('const g = Math.round(x * 100) / 1000')).toHaveLength(0)
    expect(offenders("const h = `${(a + b).toFixed(2)}`")).toHaveLength(0)
  })
})

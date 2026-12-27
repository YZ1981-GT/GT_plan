/**
 * roundCents — 按分 half-up 取整（与后端 Decimal ROUND_HALF_UP 同口径），替代 Math.round(x * 100) / 100。
 * 对照口径用 decimal.js 在十进制上精确计算，不复刻被测实现。
 * 后端 `_decimal_helpers.round_cents` 对同一份样例 backend/tests/fixtures/round_cents_cases.json 断言，任一侧改算法另一侧必红。
 */
import { readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, it, expect } from 'vitest'
import Decimal from 'decimal.js'
import fc from 'fast-check'
import { roundCents } from '../decimal'

// + 0：decimal.js 会给出 -0，被测函数约定不出 -0
const halfUp = (d: Decimal) => d.toDecimalPlaces(2, Decimal.ROUND_HALF_UP).toNumber() + 0

const CASES = JSON.parse(readFileSync(resolve(
  dirname(fileURLToPath(import.meta.url)),
  '../../../../../backend/tests/fixtures/round_cents_cases.json',
), 'utf-8')) as { cases: { x: number; expected: number; note: string }[] }

describe('roundCents', () => {
  it('前后端共用样例逐条一致', () => {
    expect(CASES.cases.length).toBeGreaterThan(300)
    const bad = CASES.cases.filter((c) => !Object.is(roundCents(c.x), c.expected))
    expect(bad).toEqual([])
  })

  it('二进制下略小于 .5 分的十进制数仍按 half-up 进位（原写法 1.005 → 1）', () => {
    expect(roundCents(1.005)).toBe(1.01)
    expect(roundCents(0.285)).toBe(0.29)
    expect(roundCents(2.675)).toBe(2.68)
    expect(roundCents(1.255)).toBe(1.26)
  })

  it('负数远离 0 进位，与 ROUND_HALF_UP 一致', () => {
    expect(roundCents(-1.005)).toBe(-1.01)
    expect(roundCents(-0.005)).toBe(-0.01)
    expect(roundCents(-2.344)).toBe(-2.34)
  })

  it('浮点运算尾差按 15 位有效数字消掉：0.03 * 5.5 = 0.16499999999999998 → 0.17', () => {
    expect(0.03 * 5.5).not.toBe(0.165)
    expect(roundCents(0.03 * 5.5)).toBe(0.17)
    expect(roundCents(0.05 * 0.7)).toBe(0.04)
    expect(roundCents(0.1 + 0.2)).toBe(0.3)
  })

  it('真实输入的 1.0049999999（未到 15 位）不被进位', () => {
    expect(roundCents(1.0049999999)).toBe(1)
  })

  it('大额：千亿级保留到分，超过 1e12 用最短表示', () => {
    expect(roundCents(123456789012.345)).toBe(123456789012.35)
    expect(roundCents(45000000000000.12)).toBe(45000000000000.12)
    expect(roundCents(1e21)).toBe(1e21)
    expect(roundCents(-1234567890123456)).toBe(-1234567890123456)
  })

  it('极小值归 0 且不出现 -0', () => {
    expect(roundCents(1e-7)).toBe(0)
    expect(Object.is(roundCents(-0.001), 0)).toBe(true)
    expect(Object.is(roundCents(-0), 0)).toBe(true)
  })

  it('非有限值原样返回', () => {
    expect(roundCents(NaN)).toBeNaN()
    expect(roundCents(Infinity)).toBe(Infinity)
    expect(roundCents(-Infinity)).toBe(-Infinity)
  })

  it('属性：三位小数的十进制输入与 decimal.js ROUND_HALF_UP 一致', () => {
    fc.assert(
      fc.property(fc.integer({ min: -999_999_999_999, max: 999_999_999_999 }), (k) => {
        expect(roundCents(k / 1000)).toBe(halfUp(new Decimal(k).div(1000)))
      }),
      { numRuns: 500 },
    )
  })

  it('属性：金额 × 四位小数比率（浮点相乘）与十进制精确乘积取整一致', () => {
    fc.assert(
      fc.property(
        fc.integer({ min: -1_000_000_000, max: 1_000_000_000 }),
        fc.integer({ min: 0, max: 10_000 }),
        (cents, bp) => {
          const amount = cents / 100
          const rate = bp / 10000
          expect(roundCents(amount * rate)).toBe(halfUp(new Decimal(cents).div(100).times(new Decimal(bp).div(10000))))
        },
      ),
      { numRuns: 500 },
    )
  })

  it('属性：结果已是两位小数，再取一次不变', () => {
    fc.assert(
      fc.property(fc.double({ min: -1e11, max: 1e11, noNaN: true }), (x) => {
        const r = roundCents(x)
        expect(roundCents(r)).toBe(r)
      }),
      { numRuns: 300 },
    )
  })
})

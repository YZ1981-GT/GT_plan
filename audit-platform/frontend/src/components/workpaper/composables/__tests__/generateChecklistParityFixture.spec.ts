/**
 * generateChecklistParityFixture — 用真实前端公式函数生成 parity fixture
 *
 * spec: checklist-value-provenance task 4.1
 * 输出: backend/tests/fixtures/checklist_value_parity_d1.json
 *
 * 用真实前端公式函数计算期望值；默认只与已落盘的夹具逐值比对（不写盘，跑测试不改仓库文件），
 * 后端 pytest 读此文件做跨语言对拍。夹具不带时间戳，内容不变时重新生成也不产生 diff。
 *
 * 重新生成夹具（仅在有意改动上述函数或输入后）：
 *   $env:UPDATE_CHECKLIST_PARITY_D1='1'; npx vitest run src/components/workpaper/composables/__tests__/generateChecklistParityFixture.spec.ts
 */
import { describe, it, expect } from 'vitest'
import { writeFileSync, mkdirSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { calcDiscountDays, calcDiscountInterest, calcInterestDifference } from '../useD1FormulaEngine'
import { calculateShouldProvision, calculateDifference } from '../useD1EclCalc'
import { roundCents } from '@/utils/decimal'

/** Walk up from process.cwd() to find the repo root (dual sentinel) */
function findRepoRoot(): string {
  let dir = process.cwd()
  for (let i = 0; i < 12; i++) {
    try {
      readFileSync(resolve(dir, 'backend/app/services/formula_hub/table_linkage.py'))
      readFileSync(resolve(dir, 'audit-platform/frontend/package.json'))
      return dir
    } catch {
      dir = resolve(dir, '..')
    }
  }
  throw new Error('Cannot locate repo root (dual sentinel not found)')
}

const UPDATE = process.env.UPDATE_CHECKLIST_PARITY_D1 === '1'

// ─── Sample rows (matching task 1.2 DB investigation) ───────────────────────────

interface InterestRow {
  rowId: string
  noteType: string
  faceValue: number
  faceRate: number
  issueDate: string
  maturityDate: string
  maturityValue: number
  discountDate: string
  discountRate: number
  bookedInterest: number
}

const interestRows: InterestRow[] = [
  {
    rowId: 'parity-i1', noteType: '银行承兑汇票', faceValue: 1000000, faceRate: 0.036,
    issueDate: '2025-01-01', maturityDate: '2025-07-02', maturityValue: 1036000,
    discountDate: '2025-04-02', discountRate: 0.036, bookedInterest: 8000,
  },
  {
    rowId: 'parity-i2', noteType: '商业承兑汇票', faceValue: 500000, faceRate: 0.04,
    issueDate: '2025-02-01', maturityDate: '2025-08-03', maturityValue: 510000,
    discountDate: '2025-05-03', discountRate: 0.04, bookedInterest: 5041.1,
  },
  // Boundary: days=0 (贴现日=到期日)
  {
    rowId: 'parity-i3-zero-days', noteType: '测试-零天数', faceValue: 100000, faceRate: 0.05,
    issueDate: '2025-01-01', maturityDate: '2025-06-01', maturityValue: 105000,
    discountDate: '2025-06-01', discountRate: 0.05, bookedInterest: 0,
  },
  // Boundary: rate=0
  {
    rowId: 'parity-i4-zero-rate', noteType: '测试-零利率', faceValue: 200000, faceRate: 0,
    issueDate: '2025-01-01', maturityDate: '2025-12-31', maturityValue: 200000,
    discountDate: '2025-03-01', discountRate: 0, bookedInterest: 0,
  },
  // Boundary: missing dates → calcDiscountDays returns 0
  {
    rowId: 'parity-i5-missing-date', noteType: '测试-缺日期', faceValue: 300000, faceRate: 0.06,
    issueDate: '', maturityDate: '', maturityValue: 300000,
    discountDate: '', discountRate: 0.06, bookedInterest: 1000,
  },
  // 第三位小数 ≥5（6177.162772... → round2=6177.16）：让后端 round(,2) 可被精确相等断言与变异检出
  {
    rowId: 'parity-i6-round3', noteType: '测试-第三位小数', faceValue: 333333, faceRate: 0.0445,
    issueDate: '2025-01-01', maturityDate: '2025-09-19', maturityValue: 348149,
    discountDate: '2025-04-20', discountRate: 0.0445, bookedInterest: 1234.56,
  },
]

interface EclRow {
  id: string
  debtor: string
  balance: number
  lossRate: number
  actualProvision: number
}

const eclIndividualRows: EclRow[] = [
  { id: 'parity-eci1', debtor: '单项-甲', balance: 500000, lossRate: 0.5, actualProvision: 200000 },
]

const eclPortfolioRows: EclRow[] = [
  { id: 'parity-ecp1', debtor: '组合-乙', balance: 2000000, lossRate: 0.05, actualProvision: 80000 },
  { id: 'parity-ecp2', debtor: '组合-丙', balance: 1000000, lossRate: 0.1, actualProvision: 100000 },
  // Boundary: balance=0
  { id: 'parity-ec-zero', debtor: '零余额', balance: 0, lossRate: 0.5, actualProvision: 0 },
]

// ─── Generator test ─────────────────────────────────────────────────────────────

describe('generateChecklistParityFixture', () => {
  it('generates checklist_value_parity_d1.json using real formula functions', () => {
    // ─── D1-9 interest rows ────────────────────────────────────────────────────
    const d1InterestOutput: Record<string, { discountDays: number; calculatedInterest: number; difference: number }> = {}

    for (const row of interestRows) {
      const days = calcDiscountDays(row.maturityDate, row.discountDate)
      const interest = calcDiscountInterest(row.faceValue, row.discountRate, days)
      const diff = calcInterestDifference(interest, row.bookedInterest)
      d1InterestOutput[row.rowId] = {
        discountDays: days,
        calculatedInterest: interest,
        difference: diff,
      }
    }

    // ─── D1-15 ECL individual rows ─────────────────────────────────────────────
    const d1EclIndividualOutput: Record<string, { shouldProvision: number; difference: number }> = {}

    for (const row of eclIndividualRows) {
      const shouldProv = calculateShouldProvision(row.balance, row.lossRate)
      const diff = calculateDifference(row.actualProvision, shouldProv)
      d1EclIndividualOutput[row.id] = {
        shouldProvision: shouldProv,
        difference: diff,
      }
    }

    // ─── D1-15 ECL portfolio rows ──────────────────────────────────────────────
    const d1EclPortfolioOutput: Record<string, { shouldProvision: number; difference: number }> = {}

    for (const row of eclPortfolioRows) {
      const shouldProv = calculateShouldProvision(row.balance, row.lossRate)
      const diff = calculateDifference(row.actualProvision, shouldProv)
      d1EclPortfolioOutput[row.id] = {
        shouldProvision: shouldProv,
        difference: diff,
      }
    }

    // ─── Assemble fixture ──────────────────────────────────────────────────────
    const fixture = {
      generated_by: 'vitest generateChecklistParityFixture',
      'D1-interest-rows': d1InterestOutput,
      'D1-ecl-individual-rows': d1EclIndividualOutput,
      'D1-ecl-portfolio-rows': d1EclPortfolioOutput,
    }

    // ─── 与 backend/tests/fixtures/ 下的夹具比对；UPDATE 时先写盘 ────────────────
    const root = findRepoRoot()
    const outDir = resolve(root, 'backend/tests/fixtures')
    const outPath = resolve(outDir, 'checklist_value_parity_d1.json')
    if (UPDATE) {
      mkdirSync(outDir, { recursive: true })
      writeFileSync(outPath, JSON.stringify(fixture, null, 2), 'utf-8')
    }
    expect(JSON.parse(readFileSync(outPath, 'utf-8'))).toEqual(JSON.parse(JSON.stringify(fixture)))

    // ─── Sanity assertions (minimal) ───────────────────────────────────────────
    expect(Object.keys(d1InterestOutput)).toHaveLength(interestRows.length)
    expect(Object.keys(d1EclIndividualOutput)).toHaveLength(eclIndividualRows.length)
    expect(Object.keys(d1EclPortfolioOutput)).toHaveLength(eclPortfolioRows.length)

    // Boundary: days=0 means interest=0
    expect(d1InterestOutput['parity-i3-zero-days']!.discountDays).toBe(0)
    expect(d1InterestOutput['parity-i3-zero-days']!.calculatedInterest).toBe(0)

    // Boundary: rate=0 means interest=0
    expect(d1InterestOutput['parity-i4-zero-rate']!.calculatedInterest).toBe(0)

    // Boundary: missing dates → days=0 → interest=0
    expect(d1InterestOutput['parity-i5-missing-date']!.discountDays).toBe(0)
    expect(d1InterestOutput['parity-i5-missing-date']!.calculatedInterest).toBe(0)

    // 第三位小数可观测：6177.162772... 的第三位是 2？不——6177.1627 第三位小数是 2。
    // 实际断言：round2 与全精度值必须有可检出差异（|v − round(v,2)| > 1e-6），且 round2 本身不整。
    const i6 = d1InterestOutput['parity-i6-round3']!.calculatedInterest
    expect(Math.abs(i6 - roundCents(i6))).toBeGreaterThan(1e-6)

    // ECL zero balance → shouldProvision=0
    expect(d1EclPortfolioOutput['parity-ec-zero']!.shouldProvision).toBe(0)

    // Normal case: parity-i1 days should be positive
    expect(d1InterestOutput['parity-i1']!.discountDays).toBeGreaterThan(0)
    expect(d1InterestOutput['parity-i1']!.calculatedInterest).toBeGreaterThan(0)
  })
})
/**
 * E1 明细种子行 · 前后端同式双侧夹具（前端侧）
 *
 * spec: e1-detail-backend-seed
 *
 * 后端 `app/services/e1_detail_seed.py` 逐函数移植了本目录的两个种子构造文件，供一键生成 /
 * 公式推送在不打开底稿时把明细落库。本 spec 用真构造函数算出期望值并与
 * `backend/tests/fixtures/e1_detail_seed_parity.json` 逐值比对；后端 `test_e1_detail_seed.py`
 * 用同一夹具断言 Python 输出相等。**任一侧改字段，另一侧必红。**
 *
 * 重新生成夹具（仅在有意改动构造函数后）：
 *   $env:UPDATE_E1_SEED_PARITY='1'; node node_modules/vitest/vitest.mjs run src/components/workpaper/composables/__tests__/e1DetailSeedParity.spec.ts
 */
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

import {
  buildAccountListSeedRows,
  buildBankSeedRows,
  buildCashSeedRows,
  normalizePrefill,
} from '../e1FourTablePrefill'
import {
  buildAccountListSeedRowsFromAccounts,
  buildBankSeedRowsFromAccounts,
  buildDigitalSeedRows,
  normalizeAccountPrefill,
  type E1BankVariant,
} from '../e1BankAccountPrefill'

function repoRoot(): string {
  let dir = __dirname
  for (let i = 0; i < 12; i += 1) {
    try {
      readFileSync(resolve(dir, 'backend/app/services/e1_detail_seed.py'))
      readFileSync(resolve(dir, 'audit-platform/frontend/package.json'))
      return dir
    } catch {
      dir = resolve(dir, '..')
    }
  }
  throw new Error('定位不到仓库根（双哨兵均未命中）')
}

const FIXTURE = resolve(repoRoot(), 'backend/tests/fixtures/e1_detail_seed_parity.json')
const UPDATE = process.env.UPDATE_E1_SEED_PARITY === '1'

type Json = Record<string, unknown>

const ACCOUNTS = {
  accounts: {
    bank: [
      { account_code: '1002.01', account_no: '6222001', bank_name: '工行城西支行', currency: 'CNY', opening: 1000.5, debit: 200, credit: 0.1, closing: 1200.4, slot: 'bank', source: 'aux', parsed_level: 1, row_count: 1 },
      { account_code: '1002.01', account_no: '6222001', bank_name: '工行城西支行', currency: '', opening: 1, debit: 0, credit: 0, closing: 1, slot: 'bank', source: 'aux', parsed_level: 2, row_count: 2 },
      { account_code: '1002.01', account_no: '6222001', bank_name: '工行城西支行', currency: 'CNY', opening: 2, debit: 0, credit: 0, closing: 2, slot: 'bank', source: 'aux', parsed_level: 1, row_count: 1 },
      { account_code: '1002.02', account_no: '', bank_name: '', currency: 'USD', opening: 700, debit: 30, credit: 20, closing: 710, slot: 'bank', source: 'aux', parsed_level: 3, row_count: 1 },
    ],
    other: [
      { account_code: '1012.01', account_no: 'BZJ01', bank_name: '建行', currency: 'RMB', opening: 0, debit: 0, credit: 0, closing: 0, slot: 'other', source: 'aux', parsed_level: 1, row_count: 1 },
    ],
    finance_co: [
      { account_code: '1002.09', account_no: 'CW01', bank_name: '集团财务公司', currency: '人民币', opening: 99.99, debit: 0.01, credit: 0, closing: 100, slot: 'finance_co', source: 'aux', parsed_level: 1, row_count: 1 },
    ],
    unassigned: [
      { account_code: '1002.99', account_no: 'X9', bank_name: '未知行', currency: 'CNY', opening: 5, debit: 0, credit: 0, closing: 5, slot: null, source: 'aux', parsed_level: 1, row_count: 1 },
    ],
  },
  reconcile: {},
  meta: { source: 'aux', account_count: 6, parsed_level_dist: {} },
}

const FOUR_TABLE = {
  cash: [
    { code: '1001.01', name: '人民币', currency: 'CNY', opening: 286.73, increase: 90, decrease: 0, ending: 376.73 },
    { code: '1001.02', name: '美元', currency: 'USD', opening: 100.5, increase: 20.25, decrease: 10, ending: 110.75 },
    { code: '1001.03', name: '备用金', currency: '', opening: 0.1, increase: 0.2, decrease: 0, ending: 0.3 },
  ],
  bank: [{ code: '1002.01', name: '工行', currency: '', opening: 22944619.45, increase: 1000000.1, decrease: 19241563.29, ending: 4703056.26 }],
  other: [{ code: '1012.02', name: '保证金', currency: 'CNY', opening: 6000001.09, increase: 0.1, decrease: 1520861.19, ending: 4479140 }],
  finance_co: [],
  digital: [
    { code: '1001.09', name: '数字人民币', currency: 'CNY', opening: 10, increase: 5, decrease: 1, ending: 14 },
    { code: '1001.10', name: '外币钱包', currency: 'HKD', opening: 3, increase: 0, decrease: 0, ending: 3 },
  ],
  account_list: [
    { code: '1002.01', name: '工行', ending: 4703056.26 },
    { code: '1012.02', name: '保证金', ending: 0 },
  ],
}

interface Case { name: string; fourTablePrefill: Json; accountPrefill: Json | null }

const CASES: Case[] = [
  { name: 'accounts_present', fourTablePrefill: FOUR_TABLE, accountPrefill: ACCOUNTS },
  { name: 'leaves_only', fourTablePrefill: FOUR_TABLE, accountPrefill: null },
  {
    name: 'empty',
    fourTablePrefill: { cash: [], bank: [], other: [], finance_co: [], digital: [], account_list: [] },
    accountPrefill: null,
  },
]

function compute(c: Case, variant: E1BankVariant): Json {
  const p = normalizePrefill(c.fourTablePrefill)
  const ap = normalizeAccountPrefill(c.accountPrefill)
  return {
    'E1-cash-detail-rows': buildCashSeedRows(p),
    'E1-bank-detail-rows': buildBankSeedRowsFromAccounts(ap, variant) ?? buildBankSeedRows(p),
    'E1-account-list-rows': buildAccountListSeedRowsFromAccounts(ap) ?? buildAccountListSeedRows(p),
    'E1-digital-rows': buildDigitalSeedRows(p.digital),
  }
}

function buildFixture(): Json {
  return {
    _comment: 'vitest e1DetailSeedParity.spec.ts 生成；pytest test_e1_detail_seed.py 断言 Python 输出逐值相等',
    cases: CASES.map(c => ({
      name: c.name,
      fourTablePrefill: c.fourTablePrefill,
      accountPrefill: c.accountPrefill,
      expected: { rmb: compute(c, 'rmb'), multi: compute(c, 'multi') },
    })),
  }
}

describe('E1 明细种子行双侧夹具', () => {
  it('与后端夹具逐值一致', () => {
    const fresh = buildFixture()
    if (UPDATE) writeFileSync(FIXTURE, JSON.stringify(fresh, null, 2) + '\n', 'utf-8')
    const stored = JSON.parse(readFileSync(FIXTURE, 'utf-8'))
    expect(stored).toEqual(JSON.parse(JSON.stringify(fresh)))
  })

  it('夹具覆盖账户级与叶子口径、外币、去重', () => {
    const multi = compute(CASES[0], 'multi')['E1-bank-detail-rows'] as Json[]
    expect(multi.map(r => r.id)).toContain('bank-principal-institution-acct-6222001-3')
    expect(multi.some(r => r.fxRate === 0)).toBe(true)
    const leaves = compute(CASES[1], 'multi')['E1-bank-detail-rows'] as Json[]
    expect(leaves[0].id).toBe('bank-principal-institution-ft-1002.01')
  })
})

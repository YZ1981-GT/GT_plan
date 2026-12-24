/**
 * E1-3 银行明细值来源前后端同式夹具。
 *
 * 这里挂真实 useE1BankDetail，产出 recalcRow、calcGroupTotal、crossSheetValues 的结果；
 * 后端 test_e1_bank_values_parity.py 用同一夹具逐值对拍 e1_bank_values。
 */
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import { mount } from '@vue/test-utils'

import { useE1BankDetail, type BankDetailVariant } from '../useE1BankDetail'
import type { ChecklistResponse } from '../useE1Adjudication'

const STORAGE_KEY = 'E1-bank-detail-rows'
const UPDATE = process.env.UPDATE_E1_BANK_VALUES_PARITY === '1'

function repoRoot(): string {
  let dir = __dirname
  for (let i = 0; i < 12; i += 1) {
    try {
      readFileSync(resolve(dir, 'backend/app/services/formula_hub/e1_bank_values.py'))
      readFileSync(resolve(dir, 'audit-platform/frontend/package.json'))
      return dir
    } catch { dir = resolve(dir, '..') }
  }
  throw new Error('定位不到仓库根（双哨兵均未命中）')
}

const FIXTURE = resolve(repoRoot(), 'backend/tests/fixtures/e1_bank_values_parity.json')
type JsonRow = Record<string, unknown>

const CASES: Array<{ name: string; variant: BankDetailVariant; rows: JsonRow[] }> = [
  {
    name: 'rmb-chain-and-missing-id', variant: 'rmb', rows: [
      { id: 'rmb-1', section: 'principal', group: 'institution', bankName: '人民币户',
        opening: 100, increase: 30, decrease: 10, adjustment: 5,
        openingFc: 900, increaseFc: 100, decreaseFc: 50, adjustmentFc: 7, fxRate: 6.5 },
      { section: 'principal', group: 'finance', bankName: '缺 id 户', opening: 20, increase: 3, decrease: 1 },
    ],
  },
  {
    name: 'multi-three-forms-duplicates-and-legacy', variant: 'multi', rows: [
      { id: 'base', section: 'principal', group: 'institution', bankName: '人民币户',
        opening: 100, increase: 30, decrease: 10, adjustment: 5, fxCurrency: 'CNY', fxRate: 1 },
      { id: 'fc', section: 'principal', group: 'finance', bankName: '美元户',
        opening: 1, increase: 2, decrease: 3, adjustment: 4, fxCurrency: 'USD', fxRate: 7.2,
        openingFc: 100, increaseFc: 20, decreaseFc: 5, adjustmentFc: 3 },
      { id: 'pending', section: 'principal', group: 'other', bankName: '待录汇率户',
        fxCurrency: 'USD', fxRate: 0 },
      { id: 'dup', section: 'accrued', group: 'institution', bankName: '重复一', opening: 11 },
      { id: 'dup', section: 'accrued', group: 'institution', bankName: '重复二', opening: 12 },
      { section: 'accrued', group: 'other', bankName: '缺 id 户', opening: 13 },
      { id: 'legacy', section: 'weird', group: 'bank', bankName: '历史行', opening: 14 },
    ],
  },
]

const VALUE_FIELDS = [
  'opening', 'increase', 'decrease', 'ending', 'adjustment', 'audited',
  'endingFc', 'auditedFc', 'fxRate',
] as const
const SECTIONS = ['principal', 'accrued'] as const
const GROUPS = ['institution', 'finance', 'other'] as const
const TOTAL_FIELDS = ['opening', 'increase', 'decrease', 'ending', 'adjustment', 'audited'] as const
const CROSS_KEYS = {
  principal: ['E1-bank-detail-principal-opening-unaudited', 'E1-bank-detail-principal-total-unaudited'],
  institution: ['E1-bank-detail-institution-opening-unaudited', 'E1-bank-detail-institution-total-unaudited'],
  finance: ['E1-bank-detail-finance-opening-unaudited', 'E1-bank-detail-finance-total-unaudited'],
  other: ['E1-bank-detail-other-opening-unaudited', 'E1-bank-detail-other-total-unaudited'],
} as const

function snapshot(variant: BankDetailVariant, inputRows: JsonRow[]) {
  const allResponses = ref(new Map<string, ChecklistResponse>())
  allResponses.value.set(STORAGE_KEY, {
    item_id: STORAGE_KEY, conclusion: null, remark: JSON.stringify(inputRows),
  })
  let captured: ReturnType<typeof useE1BankDetail> | null = null
  const wrapper = mount(defineComponent({
    setup() {
      captured = useE1BankDetail({
        wpId: ref('wp-e1-bank-parity'), projectId: ref('project-e1-bank-parity'),
        allResponses, saveImmediate: async () => {}, debouncedSave: async () => {},
        isReadonly: ref(false), variant: ref(variant),
      })
      return () => h('div')
    },
  }))
  if (!captured) throw new Error('useE1BankDetail 未在 setup 中执行')
  const api = captured as ReturnType<typeof useE1BankDetail>
  const rows = api.rows.value.map(row => ({
    section: row.section, group: row.group, fxCurrency: row.fxCurrency,
    ...Object.fromEntries(VALUE_FIELDS.map(field => [field, row[field]])),
  }))
  const groupTotals = Object.fromEntries(SECTIONS.map(section => [section,
    Object.fromEntries(GROUPS.map(group => [group,
      Object.fromEntries(TOTAL_FIELDS.map(field => [field, api.groupTotals.value[section][group][field]])),
    ])),
  ]))
  const cross = Object.fromEntries(Object.entries(CROSS_KEYS).map(([group, keys]) => [group, {
    opening: Number(allResponses.value.get(keys[0])?.remark ?? 0),
    ending: Number(allResponses.value.get(keys[1])?.remark ?? 0),
  }]))
  wrapper.unmount()
  return { rows, groupTotals, cross }
}

function buildFixture() {
  return CASES.map(item => ({
    name: item.name, variant: item.variant, inputRows: item.rows,
    expected: snapshot(item.variant, item.rows),
  }))
}

describe('E1-3 银行明细值来源前后端同式夹具', () => {
  it('真实 composable 的逐行、分组与跨表结果未漂移', () => {
    const actual = buildFixture()
    if (UPDATE) writeFileSync(FIXTURE, `${JSON.stringify(actual, null, 2)}\n`, 'utf8')
    const expected = JSON.parse(readFileSync(FIXTURE, 'utf8'))
    expect(actual).toEqual(expected)
  })
})

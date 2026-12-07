/**
 * D1 披露表子表「后端从底稿取数 → 前端披露表 → 附注载荷」契约（前端侧）
 *
 * spec: formula-hub-data-chain-closure R6
 *
 * 夹具 `backend/tests/fixtures/d1_disclosure_extract_contract.json` 由后端
 * `tests/formula_hub/test_d1_disclosure_extract.py` 用 `formula_hub/d1_disclosure_extract.py` 生成：
 * D1 各底稿的源数据 + 公式推送写进 `D1-disc-{soe|listed}-*` 的值。本 spec 把两者装进 allResponses，跑真实的
 * `useD1Disclosure` → `buildD1DisclosureSnapshot` → `buildD1SyncPayload`（与离屏刷新同一条代码），断言附注载荷里
 * 各子表的数 —— 后端写出的形态前端认不出时这里必红。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { ref } from 'vue'
import { describe, expect, it } from 'vitest'

import { useD1Disclosure } from '../useD1Disclosure'
import { buildD1DisclosureSnapshot } from '../d1DisclosureSnapshot'
import { buildD1SyncPayload } from '../d1NoteSectionMap'

function repoRoot(): string {
  let dir = __dirname
  for (let i = 0; i < 12; i += 1) {
    try {
      readFileSync(resolve(dir, 'backend/app/services/formula_hub/d1_disclosure_extract.py'))
      return dir
    } catch {
      dir = resolve(dir, '..')
    }
  }
  throw new Error('定位不到仓库根')
}

const fixture = JSON.parse(readFileSync(
  resolve(repoRoot(), 'backend/tests/fixtures/d1_disclosure_extract_contract.json'), 'utf-8'))

type Variant = 'soe' | 'listed'
type Row = Record<string, any>

function payloadFor(variant: Variant): Record<string, Row[]> {
  const map = new Map<string, any>()
  for (const [k, v] of Object.entries({ ...fixture.responses, ...fixture.extracted[variant] })) {
    if (v !== null) map.set(k, { item_id: k, remark: v as string, conclusion: null })
  }
  const d = useD1Disclosure({
    allResponses: ref(map), wpId: ref('wp'), projectId: ref('p'), variant,
    saveImmediate: async () => {}, isReadonly: ref(true),
  })
  return buildD1SyncPayload(variant, 'wp', null, buildD1DisclosureSnapshot(variant, d, {})).sub_table_data as any
}

const pick = (rows: Row[], keys: string[]) => rows.map((r) => keys.map((k) => r[k]))

describe('D1 披露子表后端取数 → 前端载荷', () => {
  it('国企 八、4：12 张子表都带上底稿取来的数', () => {
    const p = payloadFor('soe')
    expect(pick(p['应收票据分类'].filter((r) => !r.is_total), ['label', 'end_balance', 'end_provision']))
      .toEqual([['银行承兑汇票', 1000, 0], ['商业承兑汇票', 300, 15]])
    expect(pick(p['期末已质押的应收票据'], ['label', 'pledged_amount']))
      .toEqual([['银行承兑票据', 350], ['商业承兑票据', 40], ['财务公司承兑汇票', 7], ['合计', 397]])
    expect(pick(p['期末已背书或贴现但尚未到期的应收票据'], ['label', 'derecognized', 'not_derecognized']))
      .toEqual([['银行承兑票据', 120, 60], ['商业承兑票据', 0, 25], ['合计', 120, 85]])
    expect(pick(p['期末因出票人未履约而其转为应收账款的票据'], ['label', 'transfer_amount']))
      .toEqual([['商业承兑票据', 9], ['合计', 9]])
    expect(pick(p['按坏账准备计提方法分类披露应收票据（期末数）'], ['label', 'balance', 'provision']))
      .toEqual([['按单项计提坏账准备', 0, 0], ['按组合计提坏账准备', 1300, 15], ['合计', 1300, 15]])
    expect(pick(p['按坏账准备计提方法分类披露应收票据（续：期初数）'], ['label', 'balance']))
      .toEqual([['按单项计提坏账准备', 0], ['按组合计提坏账准备', 1000], ['合计', 1000]])
    expect(pick(p['按组合计提坏账准备的应收票据'], ['label', 'balance', 'provision']))
      .toEqual([['商业承兑汇票小计：', 300, 15], ['银行承兑汇票小计：', 1000, 0], ['合计', 1300, 15]])
    const mv = p['本期计提、收回或转回的应收票据坏账准备情况']
    expect(pick(mv.filter((r) => r.is_total), ['prior_balance', 'provision', 'reversal', 'write_off', 'other', 'end_balance']))
      .toEqual([[12, 8, 1.5, 1.5, 2, 15]])
    expect(pick(p['本期转回或收回金额重要的应收票据坏账准备'], ['label', 'amount', 'cumulative_provision', 'reason_method'])[0])
      .toEqual(['甲公司', 1.5, 3, '收回欠款、银行转账'])
    expect(p['本期实际核销的应收票据'][0].amount).toBe(1.5)
    expect(pick(p['重要的应收票据核销情况'], ['label', 'note_type', 'amount', 'reason'])[0])
      .toEqual(['乙公司', '商业承兑汇票', 1.5, '破产清算'])
  })

  it('上市 五、4：变动表单行、组合与单项期初保持手工', () => {
    const p = payloadFor('listed')
    const mv = Object.fromEntries(p['本期计提、收回或转回的坏账准备情况'].map((r) => [r.label, r.amount]))
    expect([mv['上年年末数'], mv['本期计提'], mv['本期收回或转回'], mv['本期核销'], mv['其他'], mv['期末数']])
      .toEqual([12, 8, 1.5, 1.5, 2, 15])
    const cls = p['按坏账计提方法分类（期末余额）']
    expect(cls.find((r) => r.label === '按组合计提坏账准备')?.balance).toBe(1300)
    expect(pick(p['本期转回或收回金额重要的坏账准备'], ['label', 'reversal_reason', 'recovery_method', 'original_basis'])[0])
      .toEqual(['甲公司', '收回欠款', '银行转账', '单项评估'])
    // 来源底稿没有单项计提 / 上年末明细：只剩合计行（宁缺勿造，不编数）
    expect(p['按单项计提坏账准备的应收票据（续：上年年末余额）'].map((r) => r.label)).toEqual(['合计'])
  })
})

/**
 * 底稿页签取关联方清单 / 关联交易汇总走 EQCR 关联方接口（spec page-4xx-and-open-without-write）。
 * 原先调的 `/api/projects/{项目}/related-parties`、`/related-party-summary` 后端都没有（恒 404）。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'

const get = vi.fn()
vi.mock('@/services/apiProxy', () => ({ api: { get: (...a: unknown[]) => get(...a) } }))

import { fetchRelatedPartyNames, fetchRelatedPartyTransactionSummary } from '../eqcrService'

const PAYLOAD = {
  project_id: 'p',
  domain: 'related_party',
  current_opinion: null,
  history_opinions: [],
  data: {
    registries: [
      { id: 'a', name: '甲公司', relation_type: '母公司', is_controlled_by_same_party: false, created_at: null },
      { id: 'b', name: ' 乙公司 ', relation_type: null, is_controlled_by_same_party: false, created_at: null },
      { id: 'c', name: '甲公司', relation_type: '其他', is_controlled_by_same_party: false, created_at: null },
    ],
    transactions: [
      { id: 't1', related_party_id: 'a', amount: '100.10', transaction_type: null, is_arms_length: null, evidence_refs: null, created_at: null },
      { id: 't2', related_party_id: 'a', amount: '0.2', transaction_type: null, is_arms_length: null, evidence_refs: null, created_at: null },
      { id: 't3', related_party_id: 'b', amount: null, transaction_type: null, is_arms_length: null, evidence_refs: null, created_at: null },
    ],
    summary: { registry_count: 3, transaction_count: 3 },
  },
}

beforeEach(() => { get.mockReset() })

describe('fetchRelatedPartyNames', () => {
  it('请求 EQCR 关联方接口（静默），名称去重去空', async () => {
    get.mockResolvedValue(PAYLOAD)
    expect(await fetchRelatedPartyNames('p1')).toEqual(['甲公司', '乙公司'])
    expect(get.mock.calls[0][0]).toBe('/api/eqcr/projects/p1/related-parties')
    expect((get.mock.calls[0][1] as any)._silent).toBe(true)
  })

  it('没有项目不请求；请求失败返回空', async () => {
    expect(await fetchRelatedPartyNames('')).toEqual([])
    expect(get).not.toHaveBeenCalled()
    get.mockRejectedValue(new Error('x'))
    expect(await fetchRelatedPartyNames('p1')).toEqual([])
  })
})

describe('fetchRelatedPartyTransactionSummary', () => {
  it('按关联方汇总交易笔数与金额，合计按分取整', async () => {
    get.mockResolvedValue(PAYLOAD)
    const s = await fetchRelatedPartyTransactionSummary('p1')
    expect(s?.total_count).toBe(3)
    expect(s?.total_amount).toBe(100.3)
    const a = s?.parties.find((p) => p.id === 'a')
    expect(a).toMatchObject({ party_name: '甲公司', relationship: '母公司', transaction_count: 2, total_amount: 100.3 })
    expect(s?.parties.find((p) => p.id === 'b')?.transaction_count).toBe(1)
  })

  it('请求失败返回 null', async () => {
    get.mockRejectedValue(new Error('x'))
    expect(await fetchRelatedPartyTransactionSummary('p1')).toBeNull()
  })
})

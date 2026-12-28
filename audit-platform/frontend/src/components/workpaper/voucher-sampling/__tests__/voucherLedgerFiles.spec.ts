/**
 * 抽凭台账电子凭证文件行（spec voucher-sampling-ledger-evidence 任务 7）
 */
import { describe, expect, it } from 'vitest'
import { buildFileRows, matchSummary, optionsFor, uploadableRows, type MatchItem } from '../voucherLedgerFiles'

const file = (name: string) => new File(['x'], name, { type: 'application/pdf' })
const A = { key: 'ka', label: '2025-03-05 记-12' }
const B = { key: 'kb', label: '2025-03-06 记-12' }
const C = { key: 'kc', label: '2025-04-01 收-3' }

describe('voucherLedgerFiles', () => {
  it('matched 行带上凭证，其余等用户选；同名第二个不上传', () => {
    const items: MatchItem[] = [
      { file_name: 'a.pdf', status: 'matched', voucher_key: 'ka', reason: '', candidates: [A] },
      { file_name: 'b.pdf', status: 'ambiguous', voucher_key: null, reason: '对上 2 张', candidates: [A, B] },
      { file_name: 'c.pdf', status: 'unmatched', voucher_key: null, reason: '没有凭证号', candidates: [] },
      { file_name: 'a.pdf', status: 'matched', voucher_key: 'ka', reason: '', candidates: [A] },
    ]
    const rows = buildFileRows([file('a.pdf'), file('b.pdf'), file('c.pdf'), file('a.pdf')], items)
    expect(rows.map((r) => [r.status, r.voucherKey])).toEqual([
      ['matched', 'ka'], ['ambiguous', ''], ['unmatched', ''], ['duplicate', ''],
    ])
    expect(uploadableRows(rows).map((r) => r.file.name)).toEqual(['a.pdf'])
    rows[1].voucherKey = 'kb'
    rows[3].voucherKey = 'ka'
    expect(uploadableRows(rows).map((r) => r.file.name)).toEqual(['a.pdf', 'b.pdf'])
    expect(matchSummary(rows)).toBe('4 个文件：已匹配 1，多张候选 1，未匹配 1，同名文件 1；将上传 2 个')
  })

  it('下拉先列候选，再列其余凭证；没有候选列全部', () => {
    const [ambiguous, none] = buildFileRows([file('b.pdf'), file('c.pdf')], [
      { file_name: 'b.pdf', status: 'ambiguous', voucher_key: null, reason: '', candidates: [B, A] },
      { file_name: 'c.pdf', status: 'unmatched', voucher_key: null, reason: '', candidates: [] },
    ])
    expect(optionsFor(ambiguous, [A, B, C]).map((o) => o.key)).toEqual(['kb', 'ka', 'kc'])
    expect(optionsFor(none, [A, B, C]).map((o) => o.key)).toEqual(['ka', 'kb', 'kc'])
  })

  it('后端少给一条时按未匹配处理', () => {
    const [row] = buildFileRows([file('x.pdf')], [])
    expect(row.status).toBe('unmatched')
    expect(uploadableRows([row])).toEqual([])
  })
})

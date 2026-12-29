/**
 * 抽凭台账电子凭证文件行（spec voucher-sampling-ledger-evidence 任务 7）
 */
import { describe, expect, it } from 'vitest'
import { buildFileRows, matchSummary, optionsFor, rowsFromStage, uploadableRows, type MatchItem } from '../voucherLedgerFiles'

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
    expect(matchSummary(rows)).toBe('4 个文件：已匹配 1，建议挂载 0，多张候选 1，未匹配 1，同名文件 1；将上传 2 个')
  })

  it('建议挂载不自动填凭证，选了才上传', () => {
    const [row] = buildFileRows([file('scan.pdf')], [
      { file_name: 'scan.pdf', status: 'suggested', voucher_key: null, reason: '建议挂到 记-12', candidates: [A] },
    ])
    expect(row.voucherKey).toBe('')
    expect(uploadableRows([row])).toEqual([])
    row.voucherKey = 'ka'
    expect(uploadableRows([row]).map((r) => r.file.name)).toEqual(['scan.pdf'])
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

  it('暂存建议不填凭证，多页方案未确认前不能按页挂', () => {
    const [scan, split] = rowsFromStage([
      {
        file_name: '扫描全能王.pdf', status: 'suggested', voucher_key: 'ka', reason: '建议挂到 记-12',
        candidates: [A], attachment_id: 'att-1', plan: null,
      },
      {
        file_name: '整月.pdf', status: 'ambiguous', voucher_key: null, reason: '请按页确认',
        candidates: [], attachment_id: 'att-2',
        plan: [
          { voucher_no: '12', voucher_date: '2025-06-01', pages: [1, 2], confirmed: false },
          { voucher_no: '13', voucher_date: '2025-06-02', pages: [3], confirmed: false },
        ],
      },
    ])
    expect(scan.voucherKey).toBe('')
    expect(scan.attachmentId).toBe('att-1')
    expect(uploadableRows([scan])).toEqual([])
    scan.voucherKey = 'ka'
    expect(uploadableRows([scan]).map((row) => row.attachmentId)).toEqual(['att-1'])
    expect(split.plan?.every((group) => group.confirmed === false && group.voucherKey === '')).toBe(true)
    expect(split.reason).toContain('拆分方案未确认')
    expect(uploadableRows([split])).toEqual([])
    split.plan![0].voucherKey = 'ka'
    expect(uploadableRows([split])).toEqual([])
    split.plan![1].voucherKey = 'kb'
    expect(uploadableRows([split])).toEqual([split])
  })
})

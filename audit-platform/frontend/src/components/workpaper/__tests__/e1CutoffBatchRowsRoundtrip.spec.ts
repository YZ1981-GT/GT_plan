/**
 * E1-21 / E1-22 读入一键抽凭写的行再保存，字段与 `_gt` 不丢（spec trim-refresh-sampling-defect-closure R9.2 / D11）。
 *
 * 行样例与后端共用：backend/tests/fixtures/voucher_sampling_e1_cutoff_rows.json
 * （后端 test_voucher_sampling_cutoff_rows.py 断言行构造器 e1_cutoff 的产出就是这份 rows）。
 * 原先读入只留六个页面字段、保存也只写这六个 ⇒ 页面一保存 `_gt` 就丢，抽凭台账认不出行、按批次撤销找不到。
 */
import { describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { existsSync, readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { useE1CutoffTest } from '../composables/useE1CutoffTest'

function repoRoot(): string {
  const sentinel = join('backend', 'app', 'routers', 'voucher_sampling.py')
  let dir = dirname(fileURLToPath(import.meta.url))
  for (let i = 0; i < 12; i++) {
    if (existsSync(join(dir, sentinel))) return dir
    dir = dirname(dir)
  }
  throw new Error('未找到仓库根（哨兵 backend/app/routers/voucher_sampling.py）')
}

const fixture = JSON.parse(readFileSync(
  join(repoRoot(), 'backend', 'tests', 'fixtures', 'voucher_sampling_e1_cutoff_rows.json'), 'utf-8',
))

describe.each([
  { variant: 'bank' as const, item: 'E1-cutoff-bank-rows' },
  { variant: 'other' as const, item: 'E1-cutoff-other-rows' },
])('$item 读入一键抽凭行', ({ variant, item }) => {
  it('读入再保存：页面字段逐个相同，_gt 的凭证键 / 指纹 / 批次 / 选取原因都在', async () => {
    vi.useFakeTimers()
    const allResponses = ref(new Map<string, any>([[item, { item_id: item, remark: JSON.stringify(fixture.rows) }]]))
    const saveImmediate = vi.fn(async () => {})
    const api = useE1CutoffTest({
      wpId: ref('wp'), projectId: ref('p'), allResponses, saveImmediate, debouncedSave: vi.fn(async () => {}),
      isReadonly: ref(false), bsDate: ref('2025-12-31'), variant,
    } as any)
    expect(api.rows.value.map((r) => r.isCrossover)).toEqual([false, true])  // 2026-01-03 晚于资产负债表日

    // 改一格再保存（走页面自己的保存路径），其余行原样写回
    api.updateCell(api.rows.value[0].id, 'counterparty', '2202 应付账款-甲公司')
    vi.advanceTimersByTime(2100)
    vi.useRealTimers()
    expect(saveImmediate).toHaveBeenCalledTimes(1)
    const saved = JSON.parse(allResponses.value.get(item).remark)
    expect(saved).toHaveLength(2)
    for (const [i, row] of saved.entries()) {
      const want = fixture.rows[i]
      for (const key of ['id', 'voucherNo', 'date', 'amount', 'note']) expect(row[key]).toEqual(want[key])
      expect(row._gt).toMatchObject(want._gt)
    }
    expect(saved[0].counterparty).toBe('2202 应付账款-甲公司')
    expect(saved[1].counterparty).toBe(fixture.rows[1].counterparty)
    expect(saved.map((r: any) => r._gt.why)).toEqual(['cutoff', undefined])
  })
})

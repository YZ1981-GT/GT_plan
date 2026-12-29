import { describe, expect, it } from 'vitest'
import { voucherViewRoute, workpaperSheetRoute } from '../ledgerNavigation'

describe('ledger navigation', () => {
  it('opens the workpaper on the sampling sheet', () => {
    expect(workpaperSheetRoute('p1', 'wp1', 'sheet-a')).toEqual({
      name: 'WorkpaperEditor', params: { projectId: 'p1', wpId: 'wp1' }, query: { sheet: 'sheet-a' },
    })
  })
  it('hides the voucher link without an account and builds it with one', () => {
    const key = JSON.stringify(['2025', '001', '2025-06-01', 'JI', '0001'])
    expect(voucherViewRoute('p1', key, '')).toBeNull()
    expect(voucherViewRoute('p1', key, '1122')).toMatchObject({
      name: 'LedgerPenetration', params: { projectId: 'p1' },
    })
  })
})

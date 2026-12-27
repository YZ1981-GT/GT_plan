/**
 * N2-7 出口退税栏6「不予免征和抵扣税额」→ N2-6（frontend-type-debt-zero 任务 33：export-refund:non-deductible-updated 只发不收）。
 * 原状：N2-7「同步至N2-6」提示成功，但 N2-6 从不读写入的键，也没人订阅事件 ⇒ N2-6 看不到这个数。
 * 现在：N2-6 恢复数据时读持久化键，同时打开时订阅事件更新，显示为进项转出参考值（不覆盖手填数）。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { parse } from '@vue/compiler-sfc'
import { eventBus } from '@/utils/eventBus'
import {
  N2_6_NON_DEDUCTIBLE_FROM_EXPORT_KEY,
  readNonDeductibleFromExport,
  useN2ExportRefund,
} from '../useN2ExportRefund'

describe('N2-7 → N2-6 不予免征和抵扣税额', () => {
  it('syncToN26 写入的键能被 readNonDeductibleFromExport 读回同一个数，并发出更新事件', async () => {
    const store = new Map<string, { item_id: string; conclusion?: string | null; remark?: string | null }>()
    const saveField = vi.fn(async (itemId: string, value: { conclusion?: string; remark?: string }) => {
      store.set(itemId, { item_id: itemId, conclusion: value.conclusion ?? null })
    })
    const refund = useN2ExportRefund({ allResponses: ref(new Map()), saveField, getField: () => undefined })
    const seen: number[] = []
    const onUpdated = (p: { total: number }) => { seen.push(p.total) }
    eventBus.on('export-refund:non-deductible-updated', onUpdated)
    try {
      await refund.syncToN26()
    } finally {
      eventBus.off('export-refund:non-deductible-updated', onUpdated)
    }
    expect(saveField).toHaveBeenCalledWith(N2_6_NON_DEDUCTIBLE_FROM_EXPORT_KEY, expect.anything())
    expect(readNonDeductibleFromExport(store)).toBe(refund.totalNonDeductible.value)
    expect(seen).toEqual([refund.totalNonDeductible.value])
  })

  it('读：数字串取值；没同步过 / 空 / 非数字返回 null', () => {
    const key = N2_6_NON_DEDUCTIBLE_FROM_EXPORT_KEY
    expect(readNonDeductibleFromExport(new Map([[key, { conclusion: '12345.67' }]]))).toBe(12345.67)
    expect(readNonDeductibleFromExport(new Map([[key, { conclusion: '0' }]]))).toBe(0)
    expect(readNonDeductibleFromExport(new Map())).toBeNull()
    expect(readNonDeductibleFromExport(new Map([[key, { conclusion: ' ' }]]))).toBeNull()
    expect(readNonDeductibleFromExport(new Map([[key, { conclusion: 'abc' }]]))).toBeNull()
    expect(readNonDeductibleFromExport(new Map([[key, { conclusion: null }]]))).toBeNull()
  })

  it('N2-6 页面：恢复数据时读键、挂载订阅 / 卸载退订、模板显示参考值', () => {
    const { descriptor } = parse(readFileSync(resolve(__dirname, '../../n2/calc/N2TabVatCalc.vue'), 'utf-8'))
    const script = descriptor.scriptSetup?.content ?? ''
    const template = descriptor.template?.content ?? ''
    const restore = script.slice(script.indexOf('function restoreData'), script.indexOf('// ─── Lifecycle'))
    expect(restore).toContain('readNonDeductibleFromExport(formData.allResponses.value)')
    expect(script).toMatch(/eventBus\.on\('export-refund:non-deductible-updated', onExportNonDeductibleUpdated\)/)
    expect(script).toMatch(/eventBus\.off\('export-refund:non-deductible-updated', onExportNonDeductibleUpdated\)/)
    expect(template).toMatch(/data-test="n2-7-non-deductible"[\s\S]*fmtAmount\(exportNonDeductible\)/)
  })
})

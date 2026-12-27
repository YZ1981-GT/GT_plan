/**
 * H1-8 → H6-2：h1:disposal-completed 载荷行映射（frontend-type-debt-zero 任务 33 甄别时查出）。
 * 原先 H6 读 disposalReason / decreaseType / method，H1 实际发的是 disposalMethod ⇒ 处置原因恒为空。
 * 载荷取自生产 useH1DisposalCheck.publishDisposalCompleted，不手写 H1 字段名。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import { defineComponent, ref } from 'vue'
import { mount } from '@vue/test-utils'
import { useH1DisposalCheck } from '../useH1DisposalCheck'
import { h1DisposalRowToH6Input } from '../h6FromH1Disposal'

function publishedRows(fill: (api: ReturnType<typeof useH1DisposalCheck>) => void): Record<string, unknown>[] {
  const onPublishEvent = vi.fn()
  mount(defineComponent({
    setup() {
      const api = useH1DisposalCheck(ref('wp-h1'), ref('p-1'), ref(new Map()), { onPublishEvent })
      fill(api)
      api.publishDisposalCompleted()
      return () => null
    },
  }))
  expect(onPublishEvent).toHaveBeenCalledWith('h1:disposal-completed', expect.anything())
  return onPublishEvent.mock.calls[0][1].rows
}

describe('h1DisposalRowToH6Input', () => {
  it('H1 真实载荷：处置方式 → 处置原因、处置日期 → 开始日期、资产编号 → H1-8 索引', () => {
    const [row] = publishedRows((api) => {
      api.addRow('数控机床')
      const id = api.rows.value[0].rowId
      api.updateCell(id, 'assetNo', 'GD-001')
      api.updateCell(id, 'disposalMethod', '出售')
      api.updateCell(id, 'disposalDate', '2025-06-30')
      api.updateCell(id, 'originalCost', 1000)
      api.updateCell(id, 'accDep', 600)
      api.updateCell(id, 'impairment', 100)
    })
    expect(h1DisposalRowToH6Input(row)).toEqual({
      assetName: '数控机床',
      originalCost: 1000,
      accDep: 600,
      impairment: 100,
      refH1Code: 'H1-8-GD-001',
      disposalReason: '出售',
      startDate: '2025-06-30',
    })
  })

  it('旧载荷字段名仍认；缺累计折旧时按 原值 − 减值 − 净值 反推', () => {
    expect(h1DisposalRowToH6Input({
      assetName: '旧设备', originalCost: 500, impairmentProvision: 50, netValue: 150,
      decreaseType: '报废', transferDate: '2025-01-15', refH1Code: 'H1-8-X',
    })).toEqual({
      assetName: '旧设备', originalCost: 500, accDep: 300, impairment: 50,
      refH1Code: 'H1-8-X', disposalReason: '报废', startDate: '2025-01-15',
    })
  })

  it('全空行：名称兜底、金额为 0、其余空串', () => {
    expect(h1DisposalRowToH6Input({})).toEqual({
      assetName: '未命名资产', originalCost: 0, accDep: 0, impairment: 0,
      refH1Code: '', disposalReason: '', startDate: '',
    })
  })

  it('H6 宿主的事件处理逐行走这个映射', () => {
    const src = readFileSync(resolve(__dirname, '../../GtH6AssetDisposalClearing.vue'), 'utf-8')
    const handler = src.slice(src.indexOf('function _handleDisposalInitiated'), src.indexOf('function _handleDisposalSourceUpdated'))
    expect(handler).toContain('h1DisposalRowToH6Input(row)')
    expect(handler).not.toMatch(/row\.decreaseType/)
  })
})

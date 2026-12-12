/**
 * D4-10「从 D4-9 导入客户」读 D4-9 本期客户行（spec d3-d4-formula-hub-linkage 续）。
 * 原先读 useD4CrossSheet.customerStructureData（D4-2 产品名）⇒ 把产品当客户导入。
 */
import { describe, expect, it } from 'vitest'
import fs from 'node:fs'
import path from 'node:path'
import { readD4CustomerRows } from '../d4PriceUpstreamMerge'

describe('readD4CustomerRows', () => {
  it('只取本期区有客户名的行', () => {
    const raw = JSON.stringify({
      current: { rows: [{ name: ' 甲医院 ', amount: 100 }, { name: '', amount: 5 }, { name: '乙', amount: '7' }] },
      prior: { rows: [{ name: '上期客户', amount: 1 }] },
    })
    expect(readD4CustomerRows(raw)).toEqual([{ name: '甲医院', amount: 100 }, { name: '乙', amount: 7 }])
    expect(readD4CustomerRows('not json')).toEqual([])
    expect(readD4CustomerRows(undefined)).toEqual([])
  })

  it('D4-10 宿主读 D4-9-data，不再读 D4-2 产品派生的 customerStructureData', () => {
    const src = fs.readFileSync(path.resolve(__dirname, '../../d4/analysis/D4TabCustomerPrice.vue'), 'utf-8')
    expect(src).toMatch(/readD4CustomerRows\(props\.allResponses\.get\('D4-9-data'\)/)
    expect(src).not.toMatch(/crossSheet\.customerStructureData/)
    const cross = fs.readFileSync(path.resolve(__dirname, '../useD4CrossSheet.ts'), 'utf-8')
    expect(cross).not.toMatch(/const customerStructureData/)
  })
})

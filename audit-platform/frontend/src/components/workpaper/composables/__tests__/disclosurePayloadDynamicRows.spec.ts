/**
 * 披露表推附注按实际内容出行（表驱动）：底稿回复为空时，各 builder 只推合计 / 结构行，不推预置默认行；
 * 有数的行照推。spec disclosure-dynamic-rows-from-workpaper R2。
 */
import { describe, expect, it } from 'vitest'
import { buildM1SoeTabSyncPayload, buildM1ListedTabSyncPayload, loadM1ListedDisclosureRows, loadM1SoeDisclosureRows } from '../m1DisclosureForm'
import {
  M4_DISCLOSURE_FORM, M5_DISCLOSURE_FORM, buildM7TabSyncPayload, buildM8TabSyncPayload, buildMEquityTabSyncPayload,
  createM7ListedDisclosureRows, createM8DisclosureRows, loadMEquityDisclosure,
} from '../mEquityDisclosureForm'
import { K7_HEADLESS_ROW_IDENTITY, buildK7DisclosureSnapshot, loadK7DisclosureState, applyK7AutoFill } from '../k7DisclosureSnapshot'
import { K8_HEADLESS_ROW_IDENTITY, k8DisclosureSyncRows, loadK8DisclosureState } from '../k8DisclosureSnapshot'
import { K9_HEADLESS_ROW_IDENTITY, k9DisclosureSyncRows, loadK9DisclosureState } from '../k9DisclosureSnapshot'
import { k11DefaultDisclosureRows, k11DisclosureSyncRows } from '../k11DisclosureTabState'
import { k12DefaultDisclosureRows, k12DisclosureSyncRows } from '../k12DisclosureTabState'
import { k13DefaultDisclosureRows, k13DisclosureSyncRows } from '../k13DisclosureTabState'
import { buildK10SyncPayload } from '../k10NoteSectionMap'
import { buildK10DisclosureSnapshot, k10DefaultDisclosureRows } from '../k10DisclosureSnapshot'

const EMPTY = new Map()

function labels(payload: any): string[] {
  return Object.values(payload.sub_table_data as Record<string, any>)
    .filter(Array.isArray)
    .flatMap((rows: any[]) => rows.map((r) => String(r.label ?? r.project ?? '')))
}

describe('空回复 ⇒ 附注载荷只剩合计 / 结构行', () => {
  it.each([
    ['M1 国企', () => buildM1SoeTabSyncPayload('w', loadM1SoeDisclosureRows(EMPTY))],
    ['M1 上市', () => buildM1ListedTabSyncPayload('w', loadM1ListedDisclosureRows(EMPTY))],
    ['M4 国企', () => buildMEquityTabSyncPayload('w', M4_DISCLOSURE_FORM.soe, loadMEquityDisclosure(EMPTY, M4_DISCLOSURE_FORM.soe))],
    ['M5 上市', () => buildMEquityTabSyncPayload('w', M5_DISCLOSURE_FORM.listed, loadMEquityDisclosure(EMPTY, M5_DISCLOSURE_FORM.listed))],
    ['M7 上市', () => buildM7TabSyncPayload('w', 'listed', createM7ListedDisclosureRows(), '')],
    ['M8 国企', () => buildM8TabSyncPayload('w', 'soe', createM8DisclosureRows(), '')],
  ])('%s', (_name, build) => {
    const payload = build()
    expect(payload).not.toBeNull()
    expect(labels(payload).every((l) => l.replace(/\s/g, '') === '合计')).toBe(true)
  })

  it.each([
    ['K8 上市', () => k8DisclosureSyncRows(loadK8DisclosureState(EMPTY, 'listed', K8_HEADLESS_ROW_IDENTITY).rows)],
    ['K8 国企', () => k8DisclosureSyncRows(loadK8DisclosureState(EMPTY, 'soe', K8_HEADLESS_ROW_IDENTITY).rows)],
    ['K9 上市', () => k9DisclosureSyncRows(loadK9DisclosureState(EMPTY, 'listed', K9_HEADLESS_ROW_IDENTITY).rows)],
    ['K11', () => k11DisclosureSyncRows(k11DefaultDisclosureRows(() => ''))],
    ['K12', () => k12DisclosureSyncRows(k12DefaultDisclosureRows())],
    ['K13 国企', () => k13DisclosureSyncRows(k13DefaultDisclosureRows('soe'))],
    ['K7 国企', () => buildK7DisclosureSnapshot('soe', loadK7DisclosureState(EMPTY, 'soe', K7_HEADLESS_ROW_IDENTITY)).rows],
  ])('%s 明细行为空', (_name, build) => {
    expect(build()).toEqual([])
  })

  it('K10 国企：只剩合计与「其中：政府补助」结构行', () => {
    // 表单行（category）先经快照转成载荷行（project），与 Tab / 离屏同一条路径
    const snap = buildK10DisclosureSnapshot('soe', k10DefaultDisclosureRows('soe'))
    const payload = buildK10SyncPayload('soe', 'w', snap.rows, '', snap.govGrantRow)
    const ls = labels(payload)
    expect(ls.length).toBeLessThanOrEqual(2)
    expect(ls.some((l) => l.includes('政府补助'))).toBe(true)
  })
})

describe('有数的行照推', () => {
  it('M1：只推有数的股东行', () => {
    const rows = loadM1SoeDisclosureRows(new Map([['M1-disclosure-soe-1-endBalance', { remark: '500' }]]))
    expect(labels(buildM1SoeTabSyncPayload('w', rows))).toEqual(['应付法人股东股利', '合计'])
  })

  it('K8：K8-1 审定表的项目全推，默认清单不再出现', () => {
    const audited = { 运输费: { audited: 10, prior: 0 }, 自定义费用: { audited: 0, prior: 3 } }
    const st = loadK8DisclosureState(new Map([['K8-1-audited-by-item', { remark: JSON.stringify(audited) }]]),
      'soe', K8_HEADLESS_ROW_IDENTITY)
    expect(k8DisclosureSyncRows(st.rows).map((r) => r.project)).toEqual(['运输费', '自定义费用'])
  })

  it('K7：审定表有、默认行没有的补助项目补成新行', () => {
    const st = loadK7DisclosureState(EMPTY, 'listed', K7_HEADLESS_ROW_IDENTITY)
    const audited = { assetRelated: { 新产线补助: { beginBalance: 0, increase: 80, decrease: 8 } }, incomeRelated: {} }
    applyK7AutoFill(new Map([['K7-1-audited-by-type', { remark: JSON.stringify(audited) }]]),
      st.assetRows, st.incomeRows, K7_HEADLESS_ROW_IDENTITY, 'listed')
    const rows = buildK7DisclosureSnapshot('listed', st).rows
    expect(rows).toEqual([{ project: '新产线补助', beginBalance: 0, increase: 80, decrease: 8, reason: '' }])
  })

  it('K9：写了说明的空行保留', () => {
    const st = loadK9DisclosureState(EMPTY, 'listed', K9_HEADLESS_ROW_IDENTITY)
    st.rows[0].remark = '本期无发生'
    expect(k9DisclosureSyncRows(st.rows).map((r) => r.project)).toEqual([st.rows[0].project])
  })
})

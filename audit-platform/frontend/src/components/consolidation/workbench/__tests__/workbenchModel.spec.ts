import { describe, expect, it } from 'vitest'
import type { WbRowMapping, WbTableMapping } from '@/services/consolNoteWorkbenchApi'
import {
  assignRows, buildLinks, clearRows, counterparts, CrossTableError, ignoreRows, normalizeMerge, removeTableMapping,
  replaceRowsForPairs, setTableMapping, sourceRowId, sourceTableId, targetRowId, targetTableId,
  type DraftState, type SourceRowRef,
} from '../workbenchModel'

const tm = (entity: string, sid: string, key: string, auto = true): WbTableMapping => ({
  entity_node_key: entity, consol_section_id: sid, source_table_key: key, source_table_ordinal: 0,
  match_type: auto ? 'static_map' : 'title_similar', confidence: auto ? 0.95 : 0.7, auto,
})
const ref = (entity: string, key: string, label: string): SourceRowRef => ({
  entity, tableKey: key, ordinal: 0, label, group: '', group_occurrence: 0, occurrence: 0, row_type: 'data',
})
const base = (): DraftState => ({ tables: [tm('A', 's1', 'k1'), tm('B', 's1', 'k2', false)], rows: [] })

describe('workbenchModel', () => {
  it('多行落同一目标自动合并映射，撤掉一条退回映射；跨企业不算合并', () => {
    let s = assignRows(base(), [ref('A', 'k1', '现金'), ref('A', 'k1', '库存现金')], 's1', 't1')
    expect(s.rows.map((r) => r.mapping_action)).toEqual(['map_merge', 'map_merge'])
    s = clearRows(s, [ref('A', 'k1', '现金')], 's1')
    expect(s.rows.find((r) => r.source_label === '库存现金')!.mapping_action).toBe('map')
    s = assignRows(s, [ref('B', 'k2', '现金')], 's1', 't1')
    expect(s.rows.filter((r) => r.mapping_action === 'map').length).toBe(2)
  })

  it('跨表拖行被拒（来源表没对应到该合并表）', () => {
    expect(() => assignRows(base(), [ref('A', 'k1', '现金')], 's2', 't9')).toThrow(CrossTableError)
    expect(() => assignRows(base(), [ref('A', 'other', '现金')], 's1', 't1')).toThrow(/先把表拖过去/)
  })

  it('换表丢掉该对旧行对应；同表重复设置是空操作', () => {
    const s0 = assignRows(base(), [ref('A', 'k1', '现金')], 's1', 't1')
    expect(setTableMapping(s0, 'A', 's1', 'k1', 0)).toBe(s0)
    const s1 = setTableMapping(s0, 'A', 's1', 'k9', 0, '新表')
    expect(s1.tables.find((t) => t.entity_node_key === 'A')!.source_table_key).toBe('k9')
    expect(s1.rows).toEqual([])
    expect(removeTableMapping(s1, 'A', 's1').tables.map((t) => t.entity_node_key)).toEqual(['B'])
  })

  it('忽略带原因、无目标；重算行建议只替换指定的对', () => {
    let s = ignoreRows(base(), [ref('A', 'k1', '小计')], 's1')
    expect(s.rows[0]).toMatchObject({ mapping_action: 'ignore', target_row_id: null, ignore_reason: '工作台标记忽略' })
    s = assignRows(s, [ref('B', 'k2', '现金')], 's1', 't1')
    const preset = { ...s.rows[0], source_label: '银行存款', mapping_action: 'map', target_row_id: 't2' } as WbRowMapping
    s = replaceRowsForPairs(s, [['A', 's1']], [preset])
    expect(s.rows.map((r) => r.source_label).sort()).toEqual(['现金', '银行存款'])
  })

  it('连线：表线按 auto 定状态，忽略行线没有右端；对端双向可查', () => {
    const s = ignoreRows(assignRows(base(), [ref('A', 'k1', '现金')], 's1', 't1'), [ref('A', 'k1', '小计')], 's1')
    const links = buildLinks(s)
    expect(links.filter((l) => l.kind === 'table').map((l) => l.status)).toEqual(['confirmed', 'review'])
    const ignored = links.find((l) => l.status === 'ignored')!
    expect(ignored.to).toBeNull()
    const st = sourceTableId('A', 'k1', 0)
    expect(counterparts(links, st)).toEqual([targetTableId('s1')])
    expect(counterparts(links, targetTableId('s1')).sort()).toEqual([st, sourceTableId('B', 'k2', 0)].sort())
    expect(counterparts(links, targetRowId('s1', 't1'))).toEqual([sourceRowId(ref('A', 'k1', '现金'))])
  })

  it('normalizeMerge 与后端同口径', () => {
    const r = (e: string, a: WbRowMapping['mapping_action']) => ({ entity_node_key: e, consol_section_id: 's',
      target_row_id: 't', mapping_action: a }) as WbRowMapping
    expect(normalizeMerge([r('A', 'map_merge'), r('B', 'map')]).map((x) => x.mapping_action)).toEqual(['map', 'map'])
  })
})

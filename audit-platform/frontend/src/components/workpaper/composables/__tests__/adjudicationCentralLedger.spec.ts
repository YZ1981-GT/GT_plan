/**
 * 集中调整带入台账：单科目审定表键 = 分录组 id；多科目审定表（H1 / I1，后端 formula_hub/adjustment_push.py）
 * 键 = `分录组 id@科目前缀`，各科目块只认自己前缀的键（spec adjustment-detail-dimensions）。
 */
import { describe, expect, it } from 'vitest'
import {
  pushLedgerHooks, readCentralAppliedGroupIds, readPushAppliedGroupIds, recordManualCentralApplied, recordManualPushApplied,
} from '../adjudicationCentralLedger'

describe('adjudicationCentralLedger', () => {
  it('读台账：跳过 _ 开头的检查点键，坏串按空', () => {
    expect(readCentralAppliedGroupIds('{"g1":{"by":"backend"},"_cells":{}}')).toEqual(['g1'])
    expect(readCentralAppliedGroupIds('not json')).toEqual([])
    expect(readCentralAppliedGroupIds(null)).toEqual([])
  })

  it('多科目台账：只取本科目前缀的分录组，去掉 @前缀（1601 不吃到 16011 或 1602 的键）', () => {
    const raw = JSON.stringify({
      'g1@1601': { by: 'backend' }, 'g1@1602': { by: 'backend' }, 'g2@1602': { by: 'manual' }, 'g3@16011': { by: 'backend' },
      _cells: {},
    })
    expect(readPushAppliedGroupIds(raw, '1601')).toEqual(['g1'])
    expect(readPushAppliedGroupIds(raw, '1602')).toEqual(['g1', 'g2'])
    expect(readPushAppliedGroupIds(raw, '1603')).toEqual([])
  })

  it('多科目记手工带入：键带 @前缀、与后端同序，已有的键不改', () => {
    const raw = JSON.stringify({ 'g1@1601': { by: 'backend', amount: 5 } })
    const out = JSON.parse(recordManualPushApplied(raw, '1601', ['g2', 'g1'], [{ rowKey: 'r1', aje: 3, rje: 0 }]))
    expect(Object.keys(out)).toEqual(['g1@1601', 'g2@1601'])
    expect(out['g1@1601']).toEqual({ by: 'backend', amount: 5 })
    expect(out['g2@1601']).toEqual({ by: 'manual', allocations: [{ rowKey: 'r1', aje: 3, rje: 0 }] })
    expect(readPushAppliedGroupIds(JSON.stringify(out), '1601')).toEqual(['g1', 'g2'])
    // 单科目写法照旧
    expect(Object.keys(JSON.parse(recordManualCentralApplied(null, ['b', 'a'], [])))).toEqual(['a', 'b'])
  })

  it('pushLedgerHooks：只读或没有分录组时不记；记了交宿主保存，之后同块排除', () => {
    let raw: string | null = null
    let readonly = true
    const saved: string[] = []
    const hooks = pushLedgerHooks({ read: () => raw, isReadonly: () => readonly, save: (r) => { saved.push(r); raw = r } })
    hooks.recordApplied('1701')(['g1'], [])
    readonly = false
    hooks.recordApplied('1701')([], [])
    expect(saved).toEqual([])
    hooks.recordApplied('1701')(['g1'], [{ rowKey: 'r', aje: 1, rje: 0 }])
    expect(saved).toHaveLength(1)
    expect(hooks.appliedIds('1701')).toEqual(['g1'])
    expect(hooks.appliedIds('1702')).toEqual([])
  })
})

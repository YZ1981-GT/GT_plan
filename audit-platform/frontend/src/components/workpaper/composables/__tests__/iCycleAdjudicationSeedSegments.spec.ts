/**
 * I 类「从四表库带入未审数」按段匹配行（2026-12-01 浏览器实测缺陷的回归）。
 *
 * I1 审定表三段（原值 / 累计摊销 / 减值准备）各有一组同名类别行，行键 `row-c-软件` / `row-a-软件` /
 * `row-i-软件`。原先三段的行混在一起按名称取第一个 ⇒ 累计摊销段的格写到原值行的行键上，
 * `updateCell('amort', 'row-c-软件')` 找不到行、静默不写，提示仍报「补填 2 格」。
 * 实测【测试】安徽页面链路：累计摊销 3,110,836.31 没有带入。
 * I3 同型：同一被投资单位行上原值、减值两段都写 `unadjusted`，减值会覆盖原值。
 *
 * spec: .kiro/specs/i-cycle-runtime-wiring-and-disclosure-closure/ 任务 40
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { computed } from 'vue'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mockSuccess = vi.fn()
const mockConfirm = vi.fn()
vi.mock('element-plus', () => ({
  ElMessage: { success: (...a: unknown[]) => mockSuccess(...a), info: vi.fn(), warning: vi.fn(), error: vi.fn() },
  ElMessageBox: { confirm: (...a: unknown[]) => mockConfirm(...a) },
}))

import {
  buildICycleSeedCells,
  i1BlockSegment,
  type IAdjudicationPrefill,
  type ISeedCell,
  type ISeedExistingRow,
} from '../iCycleAdjudicationSeed'
import { planAdjudicationPrefill } from '../shared/adjudicationPrefillPlan'
import { useICycleAdjudicationSeeding } from '../useICycleAdjudicationSeeding'

/** I1 审定表的「软件」三行（行键取 useI1Adjudication 默认行的真实形态 `row-{c|a|i}-{类别}`） */
const I1_ROWS: ISeedExistingRow[] = [
  { rowId: 'row-c-软件', label: '软件', segment: 'cost' },
  { rowId: 'row-a-软件', label: '软件', segment: 'amortization' },
  { rowId: 'row-i-软件', label: '软件', segment: 'impairment' },
]

/** 【测试】安徽页面链路 I1 的 render 下发形态（节选「软件」类别） */
const I1_PREFILL: IAdjudicationPrefill = {
  mode: 'category',
  unmapped: [],
  segments: [
    {
      segment: 'cost',
      label: '账面原值',
      rows: [{ key: 'software', label: '软件', codes: ['1701.02'], opening: 4900426.62, closing: 4900426.62, increase: 0, decrease: 0 }],
    },
    {
      segment: 'amortization',
      label: '累计摊销',
      rows: [{ key: 'software', label: '软件', codes: ['1702.02'], opening: 2620793.85, closing: 3110836.31, increase: 490042.46, decrease: 0 }],
    },
    {
      segment: 'impairment',
      label: '减值准备',
      rows: [{ key: 'software', label: '软件', codes: ['1703.02'], opening: 0, closing: 0, increase: 0, decrease: 0 }],
    },
  ],
}

beforeEach(() => {
  mockSuccess.mockReset()
  mockConfirm.mockReset().mockResolvedValue('confirm')
})

describe('I1 三段同名类别行按段匹配', () => {
  it('每段的格落到本段的行上（不再全落原值行）', () => {
    const res = buildICycleSeedCells(I1_PREFILL, 'I1', I1_ROWS)
    expect(res.cells.map((c) => [c.segment, c.rowKey, c.amount])).toEqual([
      ['cost', 'row-c-软件', 4900426.62],
      ['amortization', 'row-a-软件', 3110836.31],
      ['impairment', 'row-i-软件', 0],
    ])
    expect(res.unclassified).toEqual([])
  })

  it('i1BlockSegment 是 I1_SEGMENT_TO_BLOCK 的反查', () => {
    expect(['cost', 'amort', 'impairment'].map(i1BlockSegment)).toEqual(['cost', 'amortization', 'impairment'])
    expect(i1BlockSegment('amortization')).toBeUndefined()
  })

  it('交互装配：带入后原值、累计摊销各写本段的行，余额为 0 的减值格不写', async () => {
    const applied: Array<[string, string, number, string | undefined]> = []
    const readSegments: string[] = []
    const s = useICycleAdjudicationSeeding({
      wpCode: 'I1',
      htmlData: computed(() => ({ adjudication_prefill: I1_PREFILL })),
      rows: computed(() => I1_ROWS),
      isReadonly: computed(() => false),
      readCell: (cell) => {
        readSegments.push((cell as ISeedCell).segment)
        return null
      },
      applyCell: (cell, block) => { applied.push([cell.rowKey, cell.field, cell.amount, block]) },
    })
    await s.pullFromFourTable()
    expect(applied).toEqual([
      ['row-c-软件', 'unadjusted', 4900426.62, 'cost'],
      ['row-a-软件', 'unadjusted', 3110836.31, 'amort'],
    ])
    expect(readSegments).toEqual(['cost', 'amortization', 'impairment'])
    expect(String(mockSuccess.mock.calls[0]?.[0])).toContain('补填 2 格')
  })

  it('累计摊销已有不同值：确认覆盖后写本段的行', async () => {
    const applied: Array<[string, string | undefined]> = []
    const s = useICycleAdjudicationSeeding({
      wpCode: 'I1',
      htmlData: computed(() => ({ adjudication_prefill: I1_PREFILL })),
      rows: computed(() => I1_ROWS),
      isReadonly: computed(() => false),
      readCell: (cell) => ((cell as ISeedCell).segment === 'amortization' ? 3000000 : null),
      applyCell: (cell, block) => { applied.push([cell.rowKey, block]) },
    })
    await s.pullFromFourTable()
    expect(mockConfirm).toHaveBeenCalledTimes(1)
    expect(applied).toEqual([['row-c-软件', 'cost'], ['row-a-软件', 'amort']])
  })
})

describe('I3 原值与减值写同一被投资单位行的两列', () => {
  const I3_PREFILL: IAdjudicationPrefill = {
    mode: 'leaf',
    unmapped: [],
    segments: [
      { segment: 'cost', label: '商誉账面原值', rows: [{ key: '1711.01', label: '甲公司', codes: ['1711.01'], opening: 0, closing: 800, increase: 0, decrease: 0 }] },
      { segment: 'impairment', label: '商誉减值准备', rows: [{ key: '1712.01', label: '甲公司', codes: ['1712.01'], opening: 0, closing: 200, increase: 0, decrease: 0 }] },
    ],
  }

  it('原值写未审数、减值写累计减值准备期末，两格互不覆盖', () => {
    const res = buildICycleSeedCells(I3_PREFILL, 'I3', [{ rowId: 'r-甲', label: '甲公司' }])
    expect(res.cells.map((c) => [c.rowKey, c.field, c.amount])).toEqual([
      ['r-甲', 'unadjusted', 800],
      ['r-甲', 'accImpairment', 200],
    ])
    const plan = planAdjudicationPrefill(res.cells, () => null)
    expect(new Set(plan.writes.map((c) => `${c.rowKey}/${c.field}`)).size).toBe(2)
  })
})

describe('I1 审定表 SFC 接线', () => {
  const sfc = readFileSync(resolve(__dirname, '../../i1/core/I1TabAdjudication.vue'), 'utf-8')

  it('带入行集每行带段键', () => {
    const body = sfc.match(/const i1SeedRows = computed\(\(\) => \{([\s\S]*?)\n\}\)/)?.[1] ?? ''
    expect(body, '抽不到 i1SeedRows').toContain('out.push(')
    expect(body).toMatch(/segment:\s*i1BlockSegment\(block\)/)
  })

  it('readCell 按格的段键只读本段的行（不跨段找第一个同键行）', () => {
    const body = sfc.match(/readCell:\s*\(cell\)\s*=>\s*\{([\s\S]*?)\n {2}\},/)?.[1] ?? ''
    expect(body, '抽不到 readCell').toContain('return')
    expect(body).toMatch(/I1_SEGMENT_TO_BLOCK\[\s*\(cell as Partial<ISeedCell>\)\.segment/)
    expect(body).not.toContain('Object.values(I1_SEED_BLOCK_ROWS)')
  })
})

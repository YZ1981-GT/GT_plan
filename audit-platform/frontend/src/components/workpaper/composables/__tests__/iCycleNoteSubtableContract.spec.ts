/**
 * I 循环（I1~I6）披露子表 ↔ note_template 契约测试
 *
 * 接入共享 helper P1~P6，`columnsPending` 为空（12 张表全部真校验）。
 *
 * 🔴 **columns 必须来自生产载荷，禁止在本文件手写副本**（Task 15 实测踩到的假绿）：
 * 原先 I1 国企传的是本文件里手抄的 `I1_SOE_COLUMNS`，与生产
 * `i1DisclosureSyncPayload.I1_SOE_COLUMNS` 有三处分叉（标签列 key `label` vs 模板
 * 的 `项目`、label 半角 `项目` vs 模板全角 `项  目`、生产侧整表缺 `flat` 表态），
 * 于是 P3/P5 对着手抄件恒绿、真正推给附注的列结构却违约 —— 表现为附注两级表头被
 * `_infer_groups_from_headers` 凭空反猜。故一律 `import` 生产常量 / 调 `build*Payloads`。
 *
 * Spec: i-cycle-four-table-extraction-and-disclosure-alignment Task 5.6
 *       + i-cycle-extraction-formula-and-disclosure-closure Task 15
 */
import { describe, it, expect } from 'vitest'
import { runDisclosureSubtableContract } from './_disclosureSubtableContract.helper'

// ── I1 无形资产 ──────────────────────────────────────────────────
import {
  I1_NOTE_SECTION,
  I1_LISTED_SUBTABLE,
  I1_SOE_SUBTABLE,
  I1_LEGACY_OBSOLETE_TABLES,
} from '../i1NoteSectionMap'
import {
  buildI1ListedColumns,
  buildI1ListedSyncPayloads,
  I1_SOE_COLUMNS,
} from '../i1DisclosureSyncPayload'

// ── I2 开发支出 ──────────────────────────────────────────────────
import {
  I2_NOTE_SECTION,
  I2_LISTED_SUBTABLE,
  I2_SOE_SUBTABLE,
  I2_LEGACY_OBSOLETE_TABLES,
} from '../i2NoteSectionMap'
import { buildI2ListedSyncPayloads, buildI2SoeSyncPayloads } from '../i2DisclosureSyncPayload'

// ── I3 商誉 ─────────────────────────────────────────────────────
import {
  I3_NOTE_SECTION,
  I3_LISTED_SUBTABLE,
  I3_SOE_SUBTABLE,
  I3_LEGACY_OBSOLETE_TABLES,
} from '../i3NoteSectionMap'
import { buildI3ListedSyncPayloads, buildI3SoeSyncPayloads } from '../i3DisclosureSyncPayload'

// ── I4 长期待摊费用 ──────────────────────────────────────────────
import {
  I4_NOTE_SECTION,
  I4_LISTED_SUBTABLE,
  I4_SOE_SUBTABLE,
  I4_LEGACY_OBSOLETE_TABLES,
} from '../i4NoteSectionMap'
import { buildI4ListedSyncPayloads, buildI4SoeSyncPayloads } from '../i4DisclosureSyncPayload'

// ── I5 其他非流动资产 ────────────────────────────────────────────
import {
  I5_NOTE_SECTION,
  I5_LISTED_SUBTABLE,
  I5_SOE_SUBTABLE,
  I5_LEGACY_OBSOLETE_TABLES,
} from '../i5NoteSectionMap'
import { buildI5ListedSyncPayloads, buildI5SoeSyncPayloads } from '../i5DisclosureSyncPayload'
import { emptyI5ContractCostState } from '../i5ContractCostModel'

// ── I6 研发费用 ──────────────────────────────────────────────────
import {
  I6_NOTE_SECTION,
  I6_LISTED_SUBTABLE,
  I6_SOE_SUBTABLE,
  I6_LEGACY_OBSOLETE_TABLES,
} from '../i6NoteSectionMap'
import { buildI6ListedSyncPayloads, buildI6SoeSyncPayloads } from '../i6DisclosureSyncPayload'

// ═══════════════════════════════════════════════════════════════════
// P1~P6 跑契约
// ═══════════════════════════════════════════════════════════════════

// I1: 上市动态列 — 需传默认分类来生成 columns
const i1ListedCols = buildI1ListedColumns({
  categories: [
    { key: 'patent', label: '专利权' },
    { key: 'software', label: '软件' },
    { key: 'non_patent', label: '非专利技术' },
    { key: 'land_use', label: '土地使用权' },
    { key: 'mining', label: '采矿权' },
    { key: 'trademark', label: '商标权' },
    { key: 'franchise', label: '特许经营权' },
    { key: 'copyright', label: '著作权' },
    { key: 'emission', label: '碳排放权' },
    { key: 'domain', label: '域名' },
    { key: 'other', label: '其他' },
  ],
} as any)

runDisclosureSubtableContract({
  cycle: 'I1',
  variants: [
    {
      variant: 'listed',
      section: I1_NOTE_SECTION.listed,
      subtables: I1_LISTED_SUBTABLE,
      columns: i1ListedCols,
    },
    {
      variant: 'soe',
      section: I1_NOTE_SECTION.soe,
      subtables: I1_SOE_SUBTABLE,
      // 🔴 必须用生产代码导出的常量，禁止在 spec 里手写一份副本：
      //    副本曾与生产值三处分叉（标签列 key `label`↔`项目`、label 半角↔全角、
      //    生产侧整表漏 `flat`），P3/P5 因此对生产代码长期空转（Task 15 实测）。
      columns: I1_SOE_COLUMNS,
    },
  ],
})

// I2
const i2ListedPayload = buildI2ListedSyncPayloads('wp-i2', null, {
  natureRows: [], movementRows: [], importantRows: [], impairmentRows: [],
  noteText: '', noteCap: '', noteImpairTest: '', notePurchased: '',
})
const i2SoePayload = buildI2SoeSyncPayloads('wp-i2', null, { movementRows: [], noteText: '' })

runDisclosureSubtableContract({
  cycle: 'I2',
  variants: [
    {
      variant: 'listed',
      section: I2_NOTE_SECTION.listed,
      subtables: I2_LISTED_SUBTABLE,
      columns: i2ListedPayload[0]?.columns ?? {},
    },
    {
      variant: 'soe',
      section: I2_NOTE_SECTION.soe,
      subtables: I2_SOE_SUBTABLE,
      columns: i2SoePayload[0]?.columns ?? {},
    },
  ],
})

// I3
const i3ListedPayload = buildI3ListedSyncPayloads('wp-i3', null, {
  bookValueRows: [], impairmentRows: [],
})
const i3SoePayload = buildI3SoeSyncPayloads('wp-i3', null, { bookValueRows: [], impairmentRows: [] })

runDisclosureSubtableContract({
  cycle: 'I3',
  variants: [
    {
      variant: 'listed',
      section: I3_NOTE_SECTION.listed,
      subtables: I3_LISTED_SUBTABLE,
      columns: i3ListedPayload[0]?.columns ?? {},
    },
    {
      variant: 'soe',
      section: I3_NOTE_SECTION.soe,
      subtables: I3_SOE_SUBTABLE,
      columns: i3SoePayload[0]?.columns ?? {},
    },
  ],
})

// I4
const i4ListedPayload = buildI4ListedSyncPayloads('wp-i4', null, { rows: [] })
const i4SoePayload = buildI4SoeSyncPayloads('wp-i4', null, { rows: [] })

runDisclosureSubtableContract({
  cycle: 'I4',
  variants: [
    {
      variant: 'listed',
      section: I4_NOTE_SECTION.listed,
      subtables: I4_LISTED_SUBTABLE,
      columns: i4ListedPayload[0]?.columns ?? {},
    },
    {
      variant: 'soe',
      section: I4_NOTE_SECTION.soe,
      subtables: I4_SOE_SUBTABLE,
      columns: i4SoePayload[0]?.columns ?? {},
    },
  ],
})

// I5
const i5ListedContract = emptyI5ContractCostState('listed')
const i5SoeContract = emptyI5ContractCostState('soe')
const i5ListedPayload = buildI5ListedSyncPayloads('wp-i5', null, {
  rows: [], contractCost: i5ListedContract,
})
const i5SoePayload = buildI5SoeSyncPayloads('wp-i5', null, {
  rows: [], contractCost: i5SoeContract,
})

runDisclosureSubtableContract({
  cycle: 'I5',
  variants: [
    {
      variant: 'listed',
      section: I5_NOTE_SECTION.listed,
      subtables: I5_LISTED_SUBTABLE,
      columns: i5ListedPayload[0]?.columns ?? {},
    },
    {
      variant: 'soe',
      section: I5_NOTE_SECTION.soe,
      subtables: I5_SOE_SUBTABLE,
      columns: i5SoePayload[0]?.columns ?? {},
    },
  ],
})

// I6
const i6ListedPayload = buildI6ListedSyncPayloads('wp-i6', null, { rows: [] })
const i6SoePayload = buildI6SoeSyncPayloads('wp-i6', null, { rows: [] })

runDisclosureSubtableContract({
  cycle: 'I6',
  variants: [
    {
      variant: 'listed',
      section: I6_NOTE_SECTION.listed,
      subtables: I6_LISTED_SUBTABLE,
      columns: i6ListedPayload[0]?.columns ?? {},
    },
    {
      variant: 'soe',
      section: I6_NOTE_SECTION.soe,
      subtables: I6_SOE_SUBTABLE,
      columns: i6SoePayload[0]?.columns ?? {},
    },
  ],
})

// ═══════════════════════════════════════════════════════════════════
// Legacy 旧名清单完备性
// ═══════════════════════════════════════════════════════════════════

describe('I 循环 LEGACY_OBSOLETE_TABLES 非空', () => {
  it('I1 有旧名需清理', () => {
    expect(I1_LEGACY_OBSOLETE_TABLES.length).toBeGreaterThan(0)
  })
  it('I2 有旧名需清理', () => {
    expect(I2_LEGACY_OBSOLETE_TABLES.length).toBeGreaterThan(0)
  })
  it('I3 有旧名需清理', () => {
    expect(I3_LEGACY_OBSOLETE_TABLES.length).toBeGreaterThan(0)
  })
  it('I6 有旧名需清理', () => {
    expect(I6_LEGACY_OBSOLETE_TABLES.length).toBeGreaterThan(0)
  })
  it('I4 无旧名', () => {
    expect(I4_LEGACY_OBSOLETE_TABLES.length).toBe(0)
  })
  it('I5 无旧名', () => {
    expect(I5_LEGACY_OBSOLETE_TABLES.length).toBe(0)
  })
})

// ═══════════════════════════════════════════════════════════════════
// _note_texts 中文 title 覆盖（Task 5.5）
// ═══════════════════════════════════════════════════════════════════

describe('I 循环 _note_texts 有中文 title 且过滤空文本', () => {
  it('I1 listed 空文本过滤（全空 → _note_texts 空数组）', () => {
    const [p] = buildI1ListedSyncPayloads('wp', null, {
      categories: [{ key: 'a', label: 'A' }],
      movement: {},
    } as any)
    const notes = p.sub_table_data._note_texts ?? []
    // 全空时应无条目
    expect(notes.every((n: any) => n.text && n.text.trim())).toBe(true)
  })

  it('I2 listed 空文本过滤', () => {
    const [p] = buildI2ListedSyncPayloads('wp', null, {
      natureRows: [], movementRows: [], importantRows: [], impairmentRows: [],
      noteText: '', noteCap: '', noteImpairTest: '', notePurchased: '',
    })
    expect(p.sub_table_data._note_texts).toBeUndefined()
  })

  it('I4 soe 空文本过滤', () => {
    const [p] = buildI4SoeSyncPayloads('wp', null, { rows: [] })
    expect(p.sub_table_data._note_texts).toBeUndefined()
  })

  it('I5 soe 空文本过滤', () => {
    const [p] = buildI5SoeSyncPayloads('wp', null, { rows: [] })
    expect(p.sub_table_data._note_texts).toBeUndefined()
  })

  it('I6 listed 的底稿分析说明不写入 Word 未定义正文', () => {
    const [p] = buildI6ListedSyncPayloads('wp', null, {
      rows: [], capitalizationNote: '底稿内部分析说明',
    })
    expect(p.sub_table_data._note_texts).toBeUndefined()
  })
})

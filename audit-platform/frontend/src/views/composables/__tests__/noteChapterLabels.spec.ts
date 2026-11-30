/**
 * 附注目录章标题（spec disclosure-note-template-word-realignment Phase 3）。
 *
 * 旧实现把章名写死在前端（国企「一、公司基本情况」「五、会计政策变更及差错更正」…），种子按四版 Word 改章名、
 * 存量项目按 Word 对齐后，目录树仍显示旧名。改为：章行（note_section 恰为章号）的标题优先，没有章行才用内置名称；
 * 内置名称逐条钉到种子章名，种子再改时这里先红，不会出现第三套章名。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { computed, ref } from 'vue'
import { describe, expect, it, vi } from 'vitest'

import {
  CONSOLIDATED_ONLY_CHAPTERS,
  LISTED_CHAPTER_LABELS,
  SOE_CHAPTER_LABELS,
  chapterDisplayNumbers,
  chapterLabel,
  chineseNumeral,
} from '@/views/composables/noteChapterLabels'

const mockGetTree = vi.fn()
vi.mock('@/services/auditPlatformApi', () => ({ getDisclosureNoteTree: (...a: unknown[]) => mockGetTree(...a) }))
vi.mock('@/services/apiProxy', () => ({ api: { get: vi.fn(), put: vi.fn(), post: vi.fn() } }))
vi.mock('@/services/acnr/useAcnr', () => ({ useAcnr: () => ({ resolveRoute: vi.fn() }) }))

function seedChapters(std: 'soe' | 'listed'): Record<string, string> {
  const raw = readFileSync(resolve(__dirname, `../../../../../../backend/data/note_template_${std}.json`), 'utf-8')
  const sections = JSON.parse(raw.replace(/^\uFEFF/, '')).sections as Array<{
    section_number: string; section_title: string; level: number
  }>
  return Object.fromEntries(sections.filter(s => s.level === 1).map(s => [s.section_number, s.section_title]))
}

describe('chapterLabel', () => {
  it('章行标题优先（库内已按 Word / 口径对齐）', () => {
    const rows = [{ note_section: '五', section_title: '财务报表项目附注' }, { note_section: '五、1', section_title: '货币资金' }]
    expect(chapterLabel(rows, '五', 'listed')).toBe('财务报表项目附注')
  })

  it('没有章行才用内置名称；按准则区分', () => {
    const rows = [{ note_section: '一、1', section_title: '公司基本情况' }]
    expect(chapterLabel(rows, '一', 'soe')).toBe('公司（企业）基本情况')
    expect(chapterLabel(rows, '一', 'listed')).toBe('公司基本情况')
    expect(chapterLabel([{ note_section: '五', section_title: '  ' }], '五', 'soe')).toBe('会计政策、会计估计变更及差错更正')
    expect(chapterLabel([], '十八', 'soe')).toBe('')
  })

  it.each(['soe', 'listed'] as const)('内置名称与 %s 种子章名逐条一致', (std) => {
    const labels = std === 'soe' ? SOE_CHAPTER_LABELS : LISTED_CHAPTER_LABELS
    expect(labels).toEqual(seedChapters(std))
  })
})

describe('chapterDisplayNumbers（目录显示章号 = 四版 Word 自动编号）', () => {
  function seedConsolOnly(std: 'soe' | 'listed'): string[] {
    const raw = readFileSync(resolve(__dirname, `../../../../../../backend/data/note_template_${std}.json`), 'utf-8')
    const sections = JSON.parse(raw.replace(/^\uFEFF/, '')).sections as Array<{
      section_number: string; level: number; scope?: string
    }>
    return sections.filter(s => s.level === 1 && s.scope === 'consolidated_only').map(s => s.section_number)
  }

  it.each(['soe', 'listed'] as const)('%s 合并专属章与种子 scope 逐条一致', (std) => {
    expect([...CONSOLIDATED_ONLY_CHAPTERS[std]]).toEqual(seedConsolOnly(std))
  })

  it('国企单体：八→七、十四→十一（soe_standalone.docx 共 11 章）；合并按库内章号', () => {
    const soeAll = Object.keys(SOE_CHAPTER_LABELS)
    const single = chapterDisplayNumbers('soe', soeAll, 'standalone')
    expect(single['八']).toBe('七')
    expect(single['十四']).toBe('十一')
    expect(single['七']).toBeUndefined()
    expect(new Set(soeAll.map(p => single[p]).filter(Boolean)).size).toBe(11)
    const consol = chapterDisplayNumbers('soe', soeAll, 'consolidated')
    for (const p of soeAll) expect(consol[p]).toBe(p)
  })

  it('上市单体：十七→十六（listed_standalone.docx 共 16 章）', () => {
    const listedAll = Object.keys(LISTED_CHAPTER_LABELS)
    const single = chapterDisplayNumbers('listed', listedAll, 'standalone')
    expect(single['十五']).toBe('十五')
    expect(single['十七']).toBe('十六')
    expect(single['十六']).toBeUndefined()
  })

  it('不传口径时按出现的合并专属章推断', () => {
    expect(chapterDisplayNumbers('soe', ['一', '八'])['八']).toBe('七')
    expect(chapterDisplayNumbers('soe', ['一', '七', '八'])['八']).toBe('八')
  })

  it('chineseNumeral 与后端 chinese_numeral 同口径', () => {
    expect([1, 9, 10, 11, 14, 20, 21].map(chineseNumeral)).toEqual(['一', '九', '十', '十一', '十四', '二十', '二十一'])
  })
})

describe('useNoteTree 章节点标题', () => {
  it('取章行标题而不是写死的旧章名', async () => {
    const { useNoteTree } = await import('@/views/composables/useNoteTree')
    mockGetTree.mockResolvedValue([
      { id: 'c1', note_section: '一', section_title: '公司（企业）基本情况', sort_order: 99 },
      { id: 'n1', note_section: '一、1', section_title: '公司（企业）基本情况', sort_order: 100 },
      { id: 'c14', note_section: '十四', section_title: '财务报表之批准', sort_order: 1399 },
      { id: 'n14', note_section: '十四、1', section_title: '财务报表之批准', sort_order: 1400 },
    ])
    const { fetchTree, treeData } = useNoteTree({
      projectId: computed(() => 'p1'), year: computed(() => 2025), templateType: ref('soe'),
      isEqcrRole: computed(() => false),
    })
    await fetchTree()
    // 没有合并专属章（七 / 十二 / 十三）⇒ 单体口径：「财务报表之批准」在国企单体 Word 里是第十一章
    expect(treeData.value.map(n => n.label)).toEqual(['一、公司（企业）基本情况', '十一、财务报表之批准'])
  })

  it('国企单体目录章号连续（不再出现 六 → 八 的缺号），合并项目保持库内章号', async () => {
    const { useNoteTree } = await import('@/views/composables/useNoteTree')
    const chapters = (codes: string[]) => codes.map((c, i) => ({ id: `n${i}`, note_section: `${c}、1`, section_title: c, sort_order: i }))
    const standalone = ['一', '二', '三', '四', '五', '六', '八', '九', '十', '十一', '十四']
    mockGetTree.mockResolvedValue(chapters(standalone))
    const a = useNoteTree({
      projectId: computed(() => 'p3'), year: computed(() => 2025), templateType: ref('soe'),
      isEqcrRole: computed(() => false),
    })
    await a.fetchTree()
    expect(a.treeData.value.map(n => n.label.split('、')[0]))
      .toEqual(['一', '二', '三', '四', '五', '六', '七', '八', '九', '十', '十一'])
    expect(a.treeData.value.map(n => n.id)).toContain('chapter_八') // 节点 id 仍按库内章号（拖拽 / 定位不受影响）

    mockGetTree.mockResolvedValue(chapters([...standalone, '七', '十二', '十三']))
    const b = useNoteTree({
      projectId: computed(() => 'p4'), year: computed(() => 2025), templateType: ref('soe'),
      isEqcrRole: computed(() => false),
    })
    await b.fetchTree()
    expect(b.treeData.value.map(n => n.label.split('、')[0]))
      .toEqual(['一', '二', '三', '四', '五', '六', '七', '八', '九', '十', '十一', '十二', '十三', '十四'])
  })

  it('上市单体「五」取章行的口径名（内置名称是合并版）', async () => {
    const { useNoteTree } = await import('@/views/composables/useNoteTree')
    mockGetTree.mockResolvedValue([
      { id: 'c5', note_section: '五', section_title: '财务报表项目附注', sort_order: 499 },
      { id: 'n5', note_section: '五、1', section_title: '货币资金', sort_order: 500 },
    ])
    const { fetchTree, treeData } = useNoteTree({
      projectId: computed(() => 'p2'), year: computed(() => 2025), templateType: ref('listed'),
      isEqcrRole: computed(() => false),
    })
    await fetchTree()
    expect(treeData.value.map(n => n.label)).toEqual(['五、财务报表项目附注'])
  })
})

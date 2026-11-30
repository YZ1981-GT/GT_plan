/**
 * 附注目录的章标题（编辑器左侧树 useNoteTree、四栏目录 FourColumnCatalog 共用）。
 *
 * 优先取库内章行（note_section 恰为章号，如「八」）的 section_title：生成链按项目口径写章名，存量项目经
 * backend/scripts/fix/realign_project_notes.py 按四版 Word 对齐（上市「五」单体 / 合并章名不同也由此得到）。
 * 没有章行（早期数据）才退回下面的内置名称，内置名称与种子 note_template_{soe,listed}.json 的章名一致。
 * spec: disclosure-note-template-word-realignment Phase 3
 */

export const SOE_CHAPTER_LABELS: Record<string, string> = {
  '一': '公司（企业）基本情况', '二': '财务报表编制基础', '三': '遵循企业会计准则的声明',
  '四': '重要会计政策、会计估计', '五': '会计政策、会计估计变更及差错更正', '六': '税项',
  '七': '企业合并及合并财务报表', '八': '财务报表主要项目注释',
  '九': '或有事项', '十': '资产负债表日后事项', '十一': '关联方关系及其交易',
  '十二': '母公司财务报表的主要项目附注', '十三': '按照有关财务会计制度应披露的其他内容', '十四': '财务报表之批准',
}

export const LISTED_CHAPTER_LABELS: Record<string, string> = {
  '一': '公司基本情况', '二': '财务报表的编制基础', '三': '重要会计政策及会计估计',
  '四': '税项', '五': '合并财务报表项目附注', '六': '研发支出',
  '七': '在其他主体中的权益', '八': '政府补助', '九': '金融工具风险管理',
  '十': '公允价值', '十一': '关联方及关联交易', '十二': '股份支付',
  '十三': '承诺及或有事项', '十四': '资产负债表日后事项', '十五': '其他重要事项',
  '十六': '公司财务报表主要项目注释', '十七': '补充资料',
}

export interface ChapterRowLike {
  note_section: string
  section_title?: string | null
}

/** 章的内部编号顺序（国企一~十四、上市一~十七共用一张序表）。 */
export const CHAPTER_PREFIX_ORDER = [
  '一', '二', '三', '四', '五', '六', '七', '八', '九', '十',
  '十一', '十二', '十三', '十四', '十五', '十六', '十七',
] as const

const CN_DIGITS = '零一二三四五六七八九'

/** 1 → 一、10 → 十、11 → 十一、20 → 二十（与后端 note_deliverable_outline.chinese_numeral 同口径）。 */
export function chineseNumeral(n: number): string {
  if (!Number.isInteger(n) || n <= 0) return String(n)
  if (n < 10) return CN_DIGITS[n]
  if (n < 20) return '十' + (n > 10 ? CN_DIGITS[n - 10] : '')
  if (n < 100) {
    const tens = Math.floor(n / 10)
    const ones = n % 10
    return CN_DIGITS[tens] + '十' + (ones ? CN_DIGITS[ones] : '')
  }
  return String(n)
}

/**
 * 只在合并口径出现的一级章（种子 note_template_{soe,listed}.json 里 level=1 且 scope=consolidated_only；
 * 与四版 Word：soe_standalone.docx 11 章 / listed_standalone.docx 16 章逐章对照，守卫见 noteChapterLabels.spec.ts）。
 */
export const CONSOLIDATED_ONLY_CHAPTERS: Record<'soe' | 'listed', readonly string[]> = {
  soe: ['七', '十二', '十三'],
  listed: ['十六'],
}

/**
 * 内部章号 → 目录显示章号。
 *
 * 附注四版 Word 的一级标题是自动编号：单体版没有合并专属章（国企 七 / 十二 / 十三，上市 十六），
 * 后续章依次顺延（国企单体「八 财务报表主要项目注释」在交付件里是「七」）。库内编号（八、5 …）是公式推送 /
 * 映射的键，不改；目录只换显示章号，与交付件导出（后端 NoteTemplateOutline.chapter_display）一致。
 *
 * 位次按本口径的 Word 模板定：单体口径整组合并专属章都不占位，其余章即使本项目没有也占位
 * （交付件模板里那一章的标题仍在，用户删了某普通章不会让后面的章前移）；合并口径即库内编号。
 *
 * `reportScope` 不传时按本项目实际出现的章推断：出现任一合并专属章 ⇒ 合并（生成链按口径过滤，
 * 单体项目不会生成合并专属章）。
 */
export function chapterDisplayNumbers(
  templateType: string | null | undefined,
  presentPrefixes: Iterable<string>,
  reportScope?: string | null,
): Record<string, string> {
  const std = templateType === 'listed' ? 'listed' : 'soe'
  const consolOnly = new Set(CONSOLIDATED_ONLY_CHAPTERS[std])
  const present = new Set(presentPrefixes)
  const standalone = reportScope === 'standalone'
    || (reportScope !== 'consolidated' && ![...consolOnly].some(p => present.has(p)))
  const out: Record<string, string> = {}
  let pos = 0
  for (const p of CHAPTER_PREFIX_ORDER) {
    if (standalone && consolOnly.has(p)) continue // 单体版 Word 没有这一章：不占位
    pos += 1
    out[p] = chineseNumeral(pos)
  }
  return out
}

/** 章号（如「八」）在该项目里的标题：章行标题 → 内置名称 → 空串（调用方再兜底）。 */
export function chapterLabel(rows: readonly ChapterRowLike[], prefix: string, templateType?: string | null): string {
  const own = rows.find(r => r.note_section === prefix)?.section_title?.trim()
  if (own) return own
  const labels = templateType === 'listed' ? LISTED_CHAPTER_LABELS : SOE_CHAPTER_LABELS
  return labels[prefix] || ''
}

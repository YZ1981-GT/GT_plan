/**
 * 附注→披露表正向跳转的机械守卫（防回潮，2026-12-17 立）：
 *
 * ① 谓词单一真源：本文件导出的每个 `isXxxNoteSection` 谓词必须被
 *    `resolveNoteDisclosureJumpTarget` 主体引用 —— 孤儿谓词 = resolver 用内联编号
 *    判定绕过了谓词（G10 曾因此漂移：谓词改了 resolver 不跟随）。
 * ② resolver 主体禁内联章节编号判定：`section === '五、N'` / `section.startsWith('五、N')`
 *    形态的编号比较一律走谓词（startsWith 编号会误伤 五、340+ 这类前缀碰撞）。
 *    例外：`section.startsWith('八')` / `startsWith('七')` / `startsWith('四')` 这类
 *    **章前缀**判定是 variant 归族的合法用法（国企=八章），不在禁列。
 */
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const SRC = readFileSync('src/views/composables/noteDisclosureJump.ts', 'utf-8')

function resolverBody(): string {
  const marker = 'export function resolveNoteDisclosureJumpTarget'
  const idx = SRC.indexOf(marker)
  expect(idx, 'resolver 函数不存在').toBeGreaterThan(-1)
  return SRC.slice(idx)
}

describe('noteDisclosureJump 谓词单一真源守卫', () => {
  it('每个导出的 isXxxNoteSection 谓词都被 resolver 主体引用（无孤儿谓词）', () => {
    const preds = [...new Set(Array.from(SRC.matchAll(/export function (is\w+NoteSection)\(/g), (m) => m[1]))]
    expect(preds.length).toBeGreaterThan(50)
    const body = resolverBody()
    const orphans = preds.filter((p) => !body.includes(`${p}(`))
    expect(orphans, '孤儿谓词：resolver 未引用，须接线或删除').toEqual([])
  })

  it('resolver 主体无内联章节编号判定（=== / startsWith 带「N、数字」编号）', () => {
    const body = resolverBody()
    // 去掉注释行再查，避免注释里举例的编号误报
    const code = body.split('\n')
      .filter((l) => !l.trim().startsWith('//') && !l.trim().startsWith('*'))
      .join('\n')
    const inline = [...code.matchAll(/section (?:===|startsWith)\('[五六七八]、\d/g)].map((m) => m[0])
    expect(inline, '内联编号判定须改走谓词（startsWith 编号有误伤前缀碰撞风险）').toEqual([])
  })

  it('反向映射表 78 码全覆盖：DISCLOSURE_NOTE_SECTION_MAP 的 wpCode ⊆ resolver 联合 ∪ 共章节豁免', async () => {
    // 登记表（note_workpaper_sync_registry.json 78 码）与反向映射表对齐后，
    // 正向 resolver 必须能跳回或显式豁免（共章节设计），防「披露 Tab 有、附注页跳不回」。
    const { DISCLOSURE_NOTE_SECTION_MAP } = await import('../noteDisclosureReverseJump')
    const unionLine = SRC.match(/wpCode\?: (.+)/)?.[1] ?? ''
    const union = new Set(Array.from(unionLine.matchAll(/'([\w-]+)'/g), (m) => m[1]))
    // 共章节豁免：反向跳转指向别的底稿的章节（子表共享/子项共享），正向不加独立分支。
    // 依据见 noteDisclosureReverseJump.ts 各条目注释。
    const SHARED_SECTION_EXEMPT: Record<string, string> = {
      G1_DERIVATIVE: '衍生金融资产与 G1 同底稿同披露 sheet，正向由 isDerivativeFinancialAssetNoteSection 落 G1',
      H4: '工程物资推 H2 在建工程章节（子表共享）',
      H6: '固定资产清理推 H1 固定资产章节（子表共享）',
      L2: '应付利息是其他应付款子项，共用 五、42/八、42（K3 已认领）',
      L6: '专项应付款推 L5 长期应付款章节（子表共享）',
      M1: '应付股利是其他应付款子项，共用 五、42/八、42（K3 已认领）',
    }
    const missing = Object.keys(DISCLOSURE_NOTE_SECTION_MAP)
      .filter((k) => !union.has(k) && !(k in SHARED_SECTION_EXEMPT))
    expect(missing, '反向表有码但正向 resolver 无法跳回，须补分支或登记豁免').toEqual([])
  })

  it('谓词函数体内的编号匹配禁 startsWith（编号前缀碰撞：五、4 误伤 五、40~49）', () => {
    // 谓词体内的编号 startsWith 一律违规；章前缀（startsWith('八') 无「N、」）合法。
    // 已知豁免为空 —— 有豁免须在此登记理由。
    const EXEMPT: Record<string, string> = {}
    const violations: string[] = []
    const predRe = /export function (is\w+NoteSection)\([\s\S]*?\n\}/g
    for (const m of SRC.matchAll(predRe)) {
      const name = m[1]
      if (name in EXEMPT) continue
      const bodyCode = m[0].split('\n')
        .filter((l) => !l.trim().startsWith('//') && !l.trim().startsWith('*'))
        .join('\n')
      if (/[sS]\w*\.startsWith\('[五六七八]、\d/.test(bodyCode)) violations.push(name)
    }
    expect(violations, '谓词编号 startsWith 违反精确匹配铁律').toEqual([])
  })
})
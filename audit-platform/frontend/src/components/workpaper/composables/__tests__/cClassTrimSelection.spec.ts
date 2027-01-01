/**
 * C 类一键裁剪勾选模型（spec c-class-one-click-trim R2）。
 * 首次按默认、执行过按记录；锁定项不进集合；子程序表随组；其他原因已裁的照旧裁；按科目 / 全部恢复默认。
 */
import { describe, expect, it } from 'vitest'
import type { CClassTrimPlan, CClassTrimPreview, CClassTrimProgramRow, CClassTrimSheet } from '@/services/cClassTrimApi'
import {
  accountCounts, accountsOf, applyResultText, changeCounts, initialSelection, isDefault, previewSummaryLines,
  requestKeys, resetToDefault, riskyTrimLines, setTrim, statusText, trimmedElsewhere, willTrim,
  filterCycles, sheetsMatching, allZeroAccounts, hintRestoreItems, restoreByHints, trimImpactSummary,
} from '../cClassTrimSelection'

const sheet = (key: string, over: Partial<CClassTrimSheet> = {}): CClassTrimSheet => ({
  key, names: [`表${key}`], category: 'trim', category_label: '分析', note: '', default_trim: true,
  trimmed: false, recorded: false, locked: false, lock_reason: null, owner_row: null, group: [], ...over,
})
const programRow = (key: string, over: Partial<CClassTrimProgramRow> = {}): CClassTrimProgramRow => ({
  key, table: 'K8A', seq: Number(key.split('#')[1]), content: '', note: '', default_trim: true,
  trimmed: false, recorded: false, locked: false, lock_reason: null, ...over,
})

function makePlan(over: { applied?: number; d4?: Partial<Record<string, Partial<CClassTrimSheet>>> } = {}): CClassTrimPlan {
  const d4 = (key: string, base: Partial<CClassTrimSheet>) => sheet(key, { ...base, ...(over.d4?.[key] ?? {}) })
  return {
    classification: { category: 'C', category_code: null, defaulted: true, eligible: true, message: '' },
    profile_version: 'v1', default_reason: '默认理由', categories: {},
    applied: { count: over.applied ?? 0, sheet_count: 0, program_row_count: 0, last_applied_at: null, c_class_rows: [] },
    cycles: [
      { code: 'D', accounts: [{ code: 'D4', name: '营业收入', program_rows: [], sheets: [
        d4('D4-1', { category: 'audited', default_trim: false, locked: true, lock_reason: '固定保留' }),
        d4('D4-6', { category: 'detail', default_trim: false }),
        d4('D4-22A', { category: 'subprogram', locked: true, lock_reason: '随组处理', group: ['D4-22', 'D4-23'] }),
        d4('D4-22', {}),
        d4('D4-23', {}),
        d4('D4-9', { locked: true, trimmed: true, lock_reason: '已在程序裁剪页随程序行 D4-9 裁剪：无业务' }),
      ] }] },
      { code: 'K', accounts: [{ code: 'K8', name: '管理费用', sheets: [], program_rows: [
        programRow('K8A#6'), programRow('K8A#10', { default_trim: false }),
      ] }] },
    ],
  }
}

const account = (plan: CClassTrimPlan, code: string) => accountsOf(plan).find((a) => a.code === code)!
const item = (plan: CClassTrimPlan, key: string) =>
  accountsOf(plan).flatMap((a) => [...a.sheets, ...a.program_rows]).find((i) => i.key === key)!

describe('initialSelection', () => {
  it('首次打开按默认，锁定项（固定保留 / 子程序表 / 其他原因已裁）不进集合', () => {
    expect([...initialSelection(makePlan())].sort()).toEqual(['D4-22', 'D4-23', 'K8A#6'])
  })

  it('执行过之后按记录勾选，不再看默认', () => {
    const plan = makePlan({ applied: 3, d4: { 'D4-6': { recorded: true, trimmed: true }, 'D4-22': { recorded: true } } })
    expect([...initialSelection(plan)].sort()).toEqual(['D4-22', 'D4-6'])
  })
})

describe('willTrim / accountCounts', () => {
  it('子程序表随组：组内全勾才裁', () => {
    const plan = makePlan()
    const sub = item(plan, 'D4-22A')
    expect(willTrim(sub, new Set(['D4-22', 'D4-23']))).toBe(true)
    expect(willTrim(sub, new Set(['D4-22']))).toBe(false)
  })

  it('其他原因已裁照旧裁，固定保留即使在集合里也不裁', () => {
    const plan = makePlan()
    expect(trimmedElsewhere(item(plan, 'D4-9'))).toBe(true)
    expect(willTrim(item(plan, 'D4-9'), new Set())).toBe(true)
    expect(willTrim(item(plan, 'D4-1'), new Set(['D4-1']))).toBe(false)
  })

  it('科目计数按执行后的结果，只数底稿表', () => {
    const plan = makePlan()
    expect(accountCounts(account(plan, 'D4'), initialSelection(plan))).toEqual({ trimmed: 4, total: 6 })
    expect(accountCounts(account(plan, 'K8'), initialSelection(plan))).toEqual({ trimmed: 0, total: 0 })
  })
})

describe('setTrim / resetToDefault / isDefault', () => {
  it('切换返回新集合，锁定项不受影响', () => {
    const plan = makePlan()
    const base = initialSelection(plan)
    const next = setTrim(base, item(plan, 'D4-6'), true)
    expect(next.has('D4-6')).toBe(true)
    expect(base.has('D4-6')).toBe(false)
    expect(setTrim(base, item(plan, 'D4-1'), true).has('D4-1')).toBe(false)
    expect(setTrim(base, item(plan, 'D4-22'), false).has('D4-22')).toBe(false)
  })

  it('按科目恢复默认只动这个科目', () => {
    const plan = makePlan()
    const edited = new Set(['D4-6', 'K8A#10'])
    const d4 = account(plan, 'D4')
    expect(isDefault(d4, edited)).toBe(false)
    const reset = resetToDefault(edited, [d4])
    expect([...reset].sort()).toEqual(['D4-22', 'D4-23', 'K8A#10'])
    expect(isDefault(d4, reset)).toBe(true)
    expect(isDefault(account(plan, 'K8'), reset)).toBe(false)
    expect([...resetToDefault(edited, accountsOf(plan))].sort()).toEqual(['D4-22', 'D4-23', 'K8A#6'])
  })
})

describe('changeCounts / requestKeys / statusText', () => {
  it('相对记录：新裁与恢复各计一次，子程序表随组计入，其他原因已裁不计', () => {
    const plan = makePlan({
      applied: 4,
      d4: { 'D4-6': { recorded: true, trimmed: true }, 'D4-22': { recorded: true, trimmed: true },
            'D4-23': { recorded: true, trimmed: true }, 'D4-22A': { recorded: true, trimmed: true } },
    })
    // 取消 D4-23（D4-22A 随组恢复）和 D4-6，新勾 K8A#6
    expect(changeCounts(plan, new Set(['D4-22', 'K8A#6']))).toEqual({ trim: 1, restore: 3 })
    expect(changeCounts(plan, initialSelection(plan))).toEqual({ trim: 0, restore: 0 })
  })

  it('提交键排序；状态文字区分本功能与其他原因', () => {
    expect(requestKeys(new Set(['K8A#6', 'D4-23', 'D4-22']))).toEqual(['D4-22', 'D4-23', 'K8A#6'])
    const plan = makePlan({ d4: { 'D4-6': { recorded: true, trimmed: true } } })
    expect(statusText(item(plan, 'D4-6'))).toBe('已裁剪（C 类）')
    expect(statusText(item(plan, 'D4-9'))).toBe('已裁剪')
    expect(statusText(item(plan, 'D4-22'))).toBe('保留')
  })
})

describe('sheetsMatching / filterCycles', () => {
  it('科目命中列全部表；表的编号或名称命中只列命中的表；不区分大小写', () => {
    const plan = makePlan()
    const d4 = account(plan, 'D4')
    expect(sheetsMatching(d4, '')).toBe(d4.sheets)
    expect(sheetsMatching(d4, '营业收入')).toBe(d4.sheets)
    expect(sheetsMatching(d4, 'd4-22').map((s) => s.key)).toEqual(['D4-22A', 'D4-22'])
    expect(sheetsMatching(d4, '表D4-9').map((s) => s.key)).toEqual(['D4-9'])
  })

  it('左栏只留命中的科目与循环', () => {
    const plan = makePlan()
    expect(filterCycles(plan, '  ')).toBe(plan.cycles)
    expect(filterCycles(plan, '管理费用').map((c) => [c.code, c.accounts.map((a) => a.code)])).toEqual([['K', ['K8']]])
    expect(filterCycles(plan, 'D4-23').map((c) => c.code)).toEqual(['D'])
    expect(filterCycles(plan, '不存在的表')).toEqual([])
  })

  it('只看已生成底稿的科目：与关键字同时生效；没标 generated 的按未生成', () => {
    const plan = makePlan()
    account(plan, 'K8').generated = true
    const codes = (list: ReturnType<typeof filterCycles>) => list.flatMap((c) => c.accounts.map((a) => a.code))
    expect(codes(filterCycles(plan, '', true))).toEqual(['K8'])
    expect(codes(filterCycles(plan, '营业收入', true))).toEqual([])
    expect(codes(filterCycles(plan, '管理费用', true))).toEqual(['K8'])
    expect(codes(filterCycles(plan, '', false))).toEqual(['D4', 'K8'])
  })
})

describe('riskyTrimLines', () => {
  const risky = { category: 'disc_link', category_label: '披露关联', note: '期末已质押的应收票据' }

  it('默认保留的供数 / 函证 / 监盘 / 待确认保留表改成裁剪时单独列出', () => {
    const plan = makePlan({ d4: { 'D4-6': risky } })
    const lines = riskyTrimLines(plan, new Set(['D4-6', 'D4-22']))
    expect(lines).toEqual(['以下 1 张表默认保留，现改为裁剪，请确认：', '· D4-6 表D4-6（披露关联：期末已质押的应收票据）'])
  })

  it('没改、默认就裁、已执行过的不列；明细表等其他分类不列', () => {
    expect(riskyTrimLines(makePlan({ d4: { 'D4-6': risky } }), new Set(['D4-22']))).toEqual([])
    expect(riskyTrimLines(makePlan({ d4: { 'D4-6': { ...risky, recorded: true, trimmed: true } } }),
      new Set(['D4-6']))).toEqual([])
    expect(riskyTrimLines(makePlan(), new Set(['D4-6']))).toEqual([]) // D4-6 是明细表
  })

  it('其他原因已裁（程序行粗裁、弹窗里锁定）的不算「改为裁剪」', () => {
    // 2026-12-15 浏览器实测：D2-6至D2-13 粗裁后，D2-9 / D2-11 / D2-12 被误列进「默认保留，现改为裁剪」
    const elsewhere = { ...risky, locked: true, trimmed: true, lock_reason: '已在程序裁剪页随程序行 D4-6 裁剪：无业务' }
    expect(riskyTrimLines(makePlan({ d4: { 'D4-6': elsewhere } }), new Set(['D4-22']))).toEqual([])
  })
})

describe('previewSummaryLines / applyResultText', () => {
  const preview = (over: Partial<CClassTrimPreview> = {}): CClassTrimPreview => ({
    plan_digest: 'd', sheets_to_trim: [], sheets_to_restore: [], program_rows_to_trim: [], program_rows_to_restore: [],
    rows_to_trim: [], rows_to_restore: [], unchanged: false, preview_id: null,
    recycle_preview: { to_recycle: [], substantive: [], to_restore: [], to_reopen_tasks: 0 }, ...over,
  })

  it('只列有变化的项，带数量与编码，回收站去向接在后面', () => {
    const lines = previewSummaryLines(preview({
      sheets_to_trim: ['D4-22', 'D4-23'], program_rows_to_trim: ['K8A#6'],
      rows_to_trim: [{ code: 'D4-22至D4-32', cycle: 'D', name: '收入细节测试' }],
      recycle_preview: { to_recycle: ['D4-22至D4-32'], substantive: [], to_restore: [] },
    }))
    expect(lines[0]).toBe('将裁剪 2 张底稿表：D4-22、D4-23')
    expect(lines[1]).toBe('将裁剪 1 条专项程序行：K8A#6')
    expect(lines[2]).toBe('1 条程序行管的表全部裁掉，整行改为不适用：D4-22至D4-32 收入细节测试')
    expect(lines[3]).toContain('移入回收站')
    expect(lines).toHaveLength(4)
    expect(previewSummaryLines(preview())).toEqual([])
  })

  it('超过 10 个编码时截断', () => {
    const codes = Array.from({ length: 12 }, (_, i) => `D2-${i + 1}`)
    expect(previewSummaryLines(preview({ sheets_to_restore: codes }))[0]).toMatch(/^将恢复 12 张底稿表：D2-1、.*D2-10 等$/)
  })

  it('成功提示只列有变化的项', () => {
    const result = { sheets_trimmed: 3, sheets_restored: 0, program_rows_trimmed: 0, program_rows_restored: 1,
      rows_trimmed: ['D2-5'], rows_restored: [], recycled_codes: [], restored_codes: [], active_count: 3 }
    expect(applyResultText(result)).toBe('C 类裁剪已完成：裁剪 3 张底稿表、恢复 1 条专项程序行、1 条程序行改为不适用')
    expect(applyResultText({ ...result, sheets_trimmed: 0, program_rows_restored: 0, rows_trimmed: [] })).toBe('C 类裁剪已完成')
  })
})

describe('按项目数据的建议（spec trim-refresh-sampling-defect-closure R4）', () => {
  it('建议保留但勾选为裁剪的表才列出；锁定的、未勾选的不列', () => {
    const plan = makePlan({ applied: 2, d4: {
      'D4-22': { keep_hint: '有借款', recorded: true },
      'D4-23': { keep_hint: '有借款' },
      'D4-1': { keep_hint: '锁定的不算' },
    } })
    const selected = new Set(['D4-22', 'K8A#6'])
    expect(hintRestoreItems(plan, selected).map((s) => s.key)).toEqual(['D4-22'])
    expect([...restoreByHints(plan, selected)]).toEqual(['K8A#6'])
    expect(hintRestoreItems(null, selected)).toEqual([])
  })

  it('全为 0 的科目只认 true（null 是判定不了）', () => {
    const plan = makePlan()
    accountsOf(plan)[0].all_zero = true
    accountsOf(plan)[1].all_zero = null
    expect(allZeroAccounts(plan).map((a) => a.code)).toEqual(['D4'])
  })
})


describe('trimImpactSummary', () => {
  it('全部默认裁剪时正确计数科目和表', () => {
    const plan = makePlan()
    const selected = initialSelection(plan)
    const impact = trimImpactSummary(plan, selected)
    // D4: 审定表锁定保留、D4-6 未勾、D4-22A 子程序表随组、D4-22/D4-23 已勾、D4-9 其他原因已裁
    // 可判定的非锁定表：D4-6(保留) D4-22(裁) D4-23(裁) = 3 张，裁了 2 张 ⇒ 没有全裁 ⇒ D4 不算整科目裁掉
    // K8: 无 sheet，只有 program_rows ⇒ 不算
    expect(impact.accountsTotal).toBe(2)
    expect(impact.accountsTrimmed).toBe(0) // 没有科目被整科目裁掉
    expect(impact.sheetsTotal).toBeGreaterThan(0)
  })

  it('手动全裁一个科目的所有表后科目计数正确', () => {
    const plan = makePlan()
    // D4 可改的表：D4-6、D4-22、D4-23（D4-1 锁定、D4-22A 子程序表随组、D4-9 其他原因已裁）
    const selected = new Set(['D4-6', 'D4-22', 'D4-23', 'K8A#6'])
    const impact = trimImpactSummary(plan, selected)
    // D4: 可判定 = D4-6(裁) + D4-22(裁) + D4-23(裁) + D4-9(其他原因已裁=trimmedElsewhere) = 4
    // 全裁 ⇒ D4 算整科目裁掉
    expect(impact.accountsTrimmed).toBe(1)
  })

  it('空 plan 返回全零', () => {
    const impact = trimImpactSummary(null, new Set())
    expect(impact).toEqual({ accountsTrimmed: 0, accountsTotal: 0, sheetsTrimmed: 0, sheetsTotal: 0 })
  })
})

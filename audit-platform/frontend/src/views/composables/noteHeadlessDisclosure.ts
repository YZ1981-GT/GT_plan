/**
 * noteHeadlessDisclosure — 附注页离屏同步底稿披露表（spec note-pull-header-formula-closure R2.3 / note-pull-followup-closure R1）
 *
 * 底稿披露表的口径只有前端一份：各底稿披露 Tab 的 composable / 快照函数 + `buildXSyncPayload(s)`。原先只有打开披露 Tab
 * 并保存才会推附注；这里在附注页「刷新」时**调用同一套函数**（不复制逻辑）现算披露表并经同一个 `sync-from-workpaper`
 * 写入，不必打开底稿。provider 的写法见 `components/workpaper/headless/headlessFramework.ts`，登记在
 * `components/workpaper/headless/registry.ts`（按组一份文件）。
 *
 * 逐底稿接入：未接入的底稿冻结在 `noteHeadlessDisclosureCoverage.spec.ts`（只许变短，逐码写明原因），刷新提示里点名
 * 「需在底稿附注披露页保存一次」。
 */
import {
  headlessErrorMessage,
  type HeadlessProviderLoader,
} from '@/components/workpaper/headless/headlessFramework'
import { HEADLESS_PROVIDERS } from '@/components/workpaper/headless/registry'
import { MANUAL_TAKEOVER_ADVICE } from '@/utils/noteWriteOwnership'
import type { HeadlessSyncOutcome, NotePullResult, NotePullSection, NotePullSectionState } from './noteWorkpaperPull'

export {
  loadWorkpaperResponses,
  type HeadlessDisclosureContext,
  type HeadlessDisclosureProvider,
} from '@/components/workpaper/headless/headlessFramework'

const PROVIDERS: Readonly<Record<string, HeadlessProviderLoader>> = HEADLESS_PROVIDERS

/** 已接入离屏同步的底稿编码 */
export function headlessDisclosureWpCodes(): string[] {
  return Object.keys(PROVIDERS)
}

/**
 * 从未由底稿同步、已有人工填写的章节不拿底稿披露表覆盖。与后端写入归属 manual 策略
 * （`note_write_ownership.never_synced_manual_block`）同一判据：对拍用例在
 * `backend/data/note_write_ownership_matrix.json` 的 `manual_policy.cases`，守卫 `noteWriteOwnershipParity.spec.ts`。
 * 2026-11-04 起底稿附注披露页的同步也按这一判据被后端拒绝，所以建议不再是「去底稿附注披露页同步」。
 */
export function manualSkipMessage(section: string, state: NotePullSectionState): string | null {
  if (state.synced_before || !(state.manual_values > 0)) return null
  return `附注 ${section} 已有 ${state.manual_values} 格人工填写，未用底稿披露表覆盖（${MANUAL_TAKEOVER_ADVICE}）`
}

/**
 * 按后端取数结果逐底稿离屏同步，结果逐章节回报。
 *
 * - 没接入的底稿：章节从未由底稿同步过 ⇒ 记入 `pending`（提示用户去底稿保存一次）；
 * - 本项目没有该底稿 ⇒ 跳过并说明；
 * - 章节从未由底稿同步、但附注里已有人工填写 ⇒ 不覆盖（同步后编辑器改显示披露表，人工填的表格会被盖住）。一张底稿可写
 *   多个章节：取数结果的章节行之外的章节按 `section_states`（全部刷新时后端给全部已有章节）判；单章节刷新时不在本次范围的
 *   章节不写；
 * - 单张底稿 / 单个章节失败不影响其他底稿与后续刷新。
 */
export async function runHeadlessDisclosure(
  pull: NotePullResult,
  ctx: {
    projectId: string
    year: number
    allSections?: boolean
    templateType?: string
    reportScope?: string
  },
): Promise<{ outcomes: HeadlessSyncOutcome[]; pending: string[] }> {
  const outcomes: HeadlessSyncOutcome[] = []
  const pending: string[] = []
  const rows = new Map<string, NotePullSection>((pull.sections || []).map((s) => [s.section, s]))
  const states = pull.section_states || {}
  const byCode = new Map<string, { sections: NotePullSection[]; wpId: string | null }>()
  for (const sec of pull.sections || []) {
    for (const code of sec.wp_codes || []) {
      const entry = byCode.get(code) ?? { sections: [], wpId: null }
      entry.sections.push(sec)
      entry.wpId = entry.wpId || sec.wp_ids?.[code] || null
      byCode.set(code, entry)
    }
  }
  const sectionGuard = (section: string): string | null => {
    const row = rows.get(section)
    if (row) return manualSkipMessage(section, row)
    if (!ctx.allSections) return ''
    const state = states[section]
    return state ? manualSkipMessage(section, state) : null
  }
  // 限流并发：每个 provider 独立发一条 sync-from-workpaper（后端各自独立事务）。
  // 串行 78 个 = 59 次落库往返串成关键路径（实测占 refresh_notes 70~85%）。改限流并发让后端并行处理；
  // 并发度保守取 4（离屏链曾踩多事务 FOR UPDATE 交错死锁，虽当前每事务只锁单行、死锁面小，仍不用满并发）。
  //
  // 🔴 写竞争守卫（并发引入的隐患，2026-12-21 复盘补）：一个附注章节可能被多个底稿共享
  // （如 soe 八、9 = G2/G3/K1，八、22 = H1/H6，八、23 = H2/H4，八、42 = K3/L2/M1；真源
  // note_workpaper_sync_registry.json，后端 codes_by_section 注释同此）。串行版有确定顺序（后写生效），
  // 并发版若让共享章节的两个 provider 同时跑会写竞争、结果不确定 ⇒ 用并查集把它们归为一组，
  // **组内按原顺序串行、组间限流并发**；不共享章节的 provider 仍可并行。
  const CONCURRENCY = 4
  const entries = [...byCode.entries()]
  type Slot = { kind: 'outcome'; outs: HeadlessSyncOutcome[] } | { kind: 'pending'; code: string } | { kind: 'skip' }
  const results = new Array<Slot>(entries.length)
  // 并查集：共享任一 section 的 provider 归同组（组内串行，保持原顺序）
  const parent = Array.from({ length: entries.length }, (_, i) => i)
  const find = (i: number): number => { while (parent[i] !== i) { parent[i] = parent[parent[i]]; i = parent[i] } return i }
  const union = (a: number, b: number): void => { const ra = find(a), rb = find(b); if (ra !== rb) parent[rb] = ra }
  const ownerOfSection = new Map<string, number>()
  entries.forEach(([_code, { sections }], i) => {
    for (const s of sections) {
      const prev = ownerOfSection.get(s.section)
      if (prev === undefined) ownerOfSection.set(s.section, i)
      else union(prev, i)
    }
  })
  const groups = new Map<number, number[]>()
  entries.forEach((_e, i) => {
    const root = find(i)
    const g = groups.get(root) ?? []
    g.push(i)
    groups.set(root, g)
  })
  const groupList = [...groups.values()]  // 每组内 idx 升序（entries 顺序）

  const runGroup = async (groupIdx: number): Promise<void> => {
    for (const idx of groupIdx) {
      const [code, { sections, wpId }] = entries[idx]
      const load = PROVIDERS[code]
      const first = sections[0].section
      if (!load) {
        if (wpId && sections.some((s) => !s.synced_before)) results[idx] = { kind: 'pending', code }
        else results[idx] = { kind: 'skip' }
        continue
      }
      if (!wpId) {
        results[idx] = { kind: 'outcome', outs: [{ wpCode: code, section: first, status: 'skipped', message: `本项目没有 ${code} 底稿` }] }
        continue
      }
      try {
        const provider = await load()
        const res = await provider({
          projectId: ctx.projectId, year: ctx.year, variant: pull.variant, wpId, wpCode: code,
          applicableStandards: pull.applicable_standards || [], sectionGuard,
          templateType: ctx.templateType,
          reportScope: ctx.reportScope,
        })
        if (!res.sections.length) {
          results[idx] = { kind: 'outcome', outs: [{ wpCode: code, section: first, status: 'skipped', message: '本项目口径没有这张底稿的披露表' }] }
          continue
        }
        const outs: HeadlessSyncOutcome[] = []
        for (const s of res.sections) {
          if (s.error != null) outs.push({ wpCode: code, section: s.section, status: 'failed', message: s.error })
          else if (s.skipped === '') continue
          else if (s.skipped != null) outs.push({ wpCode: code, section: s.section, status: 'skipped', message: s.skipped })
          else outs.push({ wpCode: code, section: s.section, status: 'synced', rows: s.rows, kept: s.kept ?? 0, overrodeFormulaPush: s.overrodeFormulaPush })
        }
        results[idx] = { kind: 'outcome', outs }
      } catch (err: any) {
        results[idx] = { kind: 'outcome', outs: [{ wpCode: code, section: first, status: 'failed', message: headlessErrorMessage(err) }] }
      }
    }
  }
  // 组间限流并发（组数可能小于 CONCURRENCY）
  let gCursor = 0
  const worker = async (): Promise<void> => {
    while (gCursor < groupList.length) {
      const g = groupList[gCursor++]
      await runGroup(g)
    }
  }
  await Promise.all(Array.from({ length: Math.min(CONCURRENCY, groupList.length) }, () => worker()))
  // 按 byCode 原顺序合并，保证输出与串行版一致
  for (const slot of results) {
    if (!slot) continue
    if (slot.kind === 'pending') pending.push(slot.code)
    else if (slot.kind === 'outcome') outcomes.push(...slot.outs)
  }
  return { outcomes, pending }
}

/**
 * 后端公式中枢按明细维度推调整（backend/data/wp_table_linkage.json 的 `adjustment_push`）的底稿，
 * 审定表「带入调整」弹窗必须读同一本台账（`{底稿}-adj-central-applied`，键 `分录组@科目前缀`），
 * 每个登记的科目块都要排除已推过的分录组、手工带入也记台账 —— 否则同一笔调整会被前后端各带一次。
 * spec adjustment-detail-dimensions。
 */
import { readFileSync, existsSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const ROOT = resolve(__dirname, '../../../../../../..')
const REGISTRY = resolve(ROOT, 'backend/data/wp_table_linkage.json')
const WP_DIR = resolve(__dirname, '../..')

interface PushCfg { accounts: Record<string, { item_id: string; direction: string }> }

function pushEntries(): Array<[string, PushCfg]> {
  const reg = JSON.parse(readFileSync(REGISTRY, 'utf-8'))
  const out: Array<[string, PushCfg]> = []
  for (const entry of reg.entries as any[]) {
    if (entry?.adjustment_push) out.push([String(entry.wp_code), entry.adjustment_push])
  }
  return out
}

describe('adjustment_push 台账前后端接线', () => {
  const entries = pushEntries()

  it('登记表里有 adjustment_push（分母非空，防判据空转）', () => {
    expect(entries.map(([wp]) => wp).sort()).toEqual(expect.arrayContaining(['H1', 'I1']))
  })

  it.each(entries.map(([wp, cfg]) => [wp, cfg] as const))('%s 审定表各科目块读同一台账并记手工带入', (wp, cfg) => {
    const tab = resolve(WP_DIR, wp.toLowerCase(), 'core', `${wp}TabAdjudication.vue`)
    expect(existsSync(tab), `${tab} 不存在`).toBe(true)
    const src = readFileSync(tab, 'utf-8')
    expect(src).toContain(`'${wp}-adj-central-applied'`)
    const fn = wp.toLowerCase()
    const prefixes = Object.keys(cfg.accounts)
    expect(prefixes.length).toBeGreaterThan(1) // 多科目 ⇒ 后端台账键带 @前缀
    for (const prefix of prefixes) {
      expect(src, `${wp} 缺 ${prefix} 的排除`).toContain(`excludeGroupIds: () => ${fn}AppliedIds('${prefix}')`)
      expect(src, `${wp} 缺 ${prefix} 的台账记录`).toContain(`onApplied: ${fn}RecordApplied('${prefix}')`)
    }
  })
})

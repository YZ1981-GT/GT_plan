/**
 * 登记表 ↔ 反向跳转映射表对拍守卫（2026-11-29）。
 *
 * 背景：`DISCLOSURE_NOTE_SECTION_MAP`（前端手写 74 条）与后端登记表
 * `backend/data/note_workpaper_sync_registry.json`（后端按准则登记的底稿→附注章节）
 * 是同一份语义在两处的维护——历史上 13 个码只在登记表有、前端映射漏了，
 * 导致宿主 `buildNoteJumpRoute` 恒返回 null（死跳转按钮）无人察觉。
 *
 * 本守卫判据（可伪证、双向）：
 *  1. 登记表中「披露表宿主实际调用了 buildNoteJumpRoute 的码」⊆ 映射表 keys
 *     ——少一条就是死跳转按钮（L6/L8 即历史案例）。
 *  2. 两表同码的 listed/soe 章节号逐值相等
 *     ——登记表是同步链路（后端按章节号写 note）的权威，跳转若漂移会定位到错误章节。
 *  3. 反向自检：登记表必须能读到 ≥60 条（生成物为空时本守卫恒绿的问题要能暴露）。
 *
 * 登记表允许比映射表多（F4/G2~G6 等无披露 Tab 宿主的码，跳转无从谈起），
 * 但每个「仅登记表有」的码必须声明宿主缺位（见 EXCEPTIONS，附 reason 可伪证）。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { DISCLOSURE_NOTE_SECTION_MAP } from '../noteDisclosureReverseJump'

interface RegistryEntry {
  wp_code: string
  listed?: string | null
  soe?: string | null
}

function loadRegistry(): RegistryEntry[] {
  const raw = readFileSync(
    resolve(__dirname, '../../../../../../backend/data/note_workpaper_sync_registry.json'),
    'utf-8',
  )
  const parsed = JSON.parse(raw)
  const entries: RegistryEntry[] = Array.isArray(parsed) ? parsed : parsed.entries ?? []
  expect(entries.length, '登记表必须能读到内容（空生成物不得静默通过）').toBeGreaterThan(60)
  return entries
}

/** 扫描披露 Tab 宿主源码里 buildNoteJumpRoute 使用的字面量 wpCode（'E1' 等） */
function findHostJumpCodes(): Map<string, string[]> {
  // vitest 节点环境无 glob 预热，这里按宿主清单直接 grep 源文件；
  // 宿主文件路径变更时本守卫红，改清单即可（声明式、可伪证）。
  const HOSTS: Array<[string, string]> = [
    // [组件目录片段, 期望码]——每个调用 buildNoteJumpRoute 的披露 Tab 一条
    ['n1/core/N1TabDisclosureListed.vue', 'N1'],
    ['n1/core/N1TabDisclosureSoe.vue', 'N1'],
    ['n2/core/N2TabDisclosureListed.vue', 'N2'],
    ['n2/core/N2TabDisclosureSoe.vue', 'N2'],
    ['n4/core/N4TabDisclosureListed.vue', 'N4'],
    ['n5/shared/N5DisclosureBody.vue', 'N5'],
    ['m4/core/M4TabDisclosureListed.vue', 'M4'],
    ['m4/core/M4TabDisclosureSoe.vue', 'M4'],
    ['m5/core/M5TabDisclosureListed.vue', 'M5'],
    ['m5/core/M5TabDisclosureSoe.vue', 'M5'],
    ['m7/core/M7TabDisclosureListed.vue', 'M7'],
    ['m7/core/M7TabDisclosureSoe.vue', 'M7'],
    ['l1/core/L1TabDisclosureListed.vue', 'L1'],
    ['l1/core/L1TabDisclosureSoe.vue', 'L1'],
    ['l3/core/L3TabDisclosureListed.vue', 'L3'],
    ['l3/core/L3TabDisclosureSoe.vue', 'L3'],
    ['l5/core/L5TabDisclosureListed.vue', 'L5'],
    ['l5/core/L5TabDisclosureSoe.vue', 'L5'],
    ['l6/core/L6TabDisclosureListed.vue', 'L6'],
    ['l6/core/L6TabDisclosureSoe.vue', 'L6'],
    ['l7/core/L7TabDisclosureListed.vue', 'L7'],
    ['l7/core/L7TabDisclosureSoe.vue', 'L7'],
    ['l8/core/L8TabDisclosureListed.vue', 'L8'],
    ['l8/core/L8TabDisclosureSoe.vue', 'L8'],
  ]
  const found = new Map<string, string[]>()
  const base = resolve(__dirname, '../../../components/workpaper')
  for (const [rel, expectCode] of HOSTS) {
    const p = resolve(base, rel)
    const text = readFileSync(p, 'utf-8')
    expect(
      text.includes('buildNoteJumpRoute'),
      `${rel} 应引用 buildNoteJumpRoute（宿主清单与代码漂移）`,
    ).toBe(true)
    const m = text.match(/buildNoteJumpRoute\([^)]*?'([A-Z][A-Z0-9_]*)'/)
    expect(m, `${rel} 应有字面量 wpCode 调用`).toBeTruthy()
    const code = m![1]
    expect(code, `${rel} 调用的码应=${expectCode}`).toBe(expectCode)
    const list = found.get(code) ?? []
    list.push(rel)
    found.set(code, list)
  }
  // 反向自检：清单必须真的覆盖多码，否则守卫恒绿空转
  expect(found.size).toBeGreaterThan(10)
  return found
}

/** 登记表有、但跳转映射与宿主都没有的码——附可伪证 reason */
const REGISTRY_ONLY_EXCEPTIONS: Record<string, string> = {
  F4: '无披露 Tab 宿主（F4 预付账款披露未建，跳转无从谈起）',
  G2: '无披露 Tab 宿主',
  G3: '无披露 Tab 宿主',
  G4: '无披露 Tab 宿主',
  G5: '无披露 Tab 宿主',
  G6: '无披露 Tab 宿主',
}

describe('登记表 ↔ 反向跳转映射对拍（防死跳转回归）', () => {
  it('宿主清单自检：所有披露 Tab 宿主调用的码都在映射表里', () => {
    const hosts = findHostJumpCodes()
    const missing: string[] = []
    for (const [code, files] of hosts) {
      if (!DISCLOSURE_NOTE_SECTION_MAP[code]) missing.push(`${code} (${files.join(', ')})`)
    }
    expect(missing, `以下码被宿主调用但映射表缺失（=死跳转按钮）: ${missing.join('; ')}`).toEqual([])
  })

  it('登记表与映射表同码的章节号逐值相等（跳转不得偏离同步权威）', () => {
    const registry = loadRegistry()
    const byCode = new Map(registry.map(e => [String(e.wp_code).toUpperCase(), e]))
    const offenders: string[] = []
    let checked = 0
    for (const [code, entry] of Object.entries(DISCLOSURE_NOTE_SECTION_MAP)) {
      const reg = byCode.get(code)
      if (!reg) continue // 映射表允许比登记表多（如 G1_DERIVATIVE 节级 key）
      for (const std of ['listed', 'soe'] as const) {
        const a = entry[std]
        const b = reg[std]
        if (a && b) {
          checked += 1
          if (a !== b) offenders.push(`${code}.${std}: map=${a} registry=${b}`)
        }
      }
    }
    expect(checked, '对拍必须真覆盖到条目').toBeGreaterThan(50)
    expect(offenders, `章节号漂移: ${offenders.join('; ')}`).toEqual([])
  })

  it('登记表有而映射无的码必须登记在豁免表且豁免理由可伪证', () => {
    const registry = loadRegistry()
    const onlyRegistry = registry
      .map(e => String(e.wp_code).toUpperCase())
      .filter(code => code && !DISCLOSURE_NOTE_SECTION_MAP[code])
    const offenders = onlyRegistry.filter(code => !REGISTRY_ONLY_EXCEPTIONS[code])
    expect(
      offenders,
      `登记表新增码未进映射表也未登记豁免: ${offenders.join(', ')}（补映射或登记 reason）`,
    ).toEqual([])
    // 豁免理由可伪证：无披露 Tab 宿主的豁免，其宿主目录必须真的不存在披露 Tab 文件
    const base = resolve(__dirname, '../../../components/workpaper')
    for (const [code, reason] of Object.entries(REGISTRY_ONLY_EXCEPTIONS)) {
      if (reason.includes('无披露 Tab 宿主')) {
        const dir = resolve(base, code.toLowerCase())
        const fs = require('node:fs') as typeof import('node:fs')
        const hasHost = fs.existsSync(dir) &&
          fs.readdirSync(dir, { recursive: true }).some(
            f => typeof f === 'string' && f.includes('TabDisclosure'),
          )
        expect(
          hasHost,
          `豁免 ${code} 的理由「无披露 Tab 宿主」已失效（宿主已存在）⇒ 该码应补进映射表`,
        ).toBe(false)
      }
    }
  })
})

/**
 * 登记表 ↔ 反向跳转映射表对拍守卫（2026-11-29 新建；同日复盘升级为目录扫描版）。
 *
 * 背景：`DISCLOSURE_NOTE_SECTION_MAP`（前端手写 74 条）与后端登记表
 * `backend/data/note_workpaper_sync_registry.json`（后端按准则登记的底稿→附注章节）
 * 是同一份语义在两处的维护——历史上 13 个码只在登记表有、前端映射漏了，
 * 导致宿主 `buildNoteJumpRoute` 恒返回 null（死跳转按钮）无人察觉。
 *
 * 本守卫判据（可伪证、双向）：
 *  1. 「披露 Tab 宿主实际调用了 buildNoteJumpRoute 的码」⊆ 映射表 keys
 *     ——少一条就是死跳转按钮（L6/L8 即历史案例）。
 *     宿主集合用 **目录扫描**（node:fs 递归 workpaper 目录全部 .vue + 正则抽字面量码），
 *     不用硬编码清单——硬编码清单是新宿主接入时的静默脱管口（清单没更就漏检，
 *     实测首版清单只盖了 83 个宿主文件中的 24 个）。
 *  2. 两表同码的 listed/soe 章节号逐值相等
 *     ——登记表是同步链路（后端按章节号写 note）的权威，跳转若漂移会定位到错误章节。
 *  3. 反向自检 ×3：登记表 ≥60 条 / 扫描到的宿主文件 ≥50 / 覆盖的码 ≥30
 *     ——任何一个归零时本守卫必须红，不许「空集恒绿」。
 *
 * 登记表允许比映射表多（F4/G2~G6 等无披露 Tab 宿主的码，跳转无从谈起），
 * 但每个「仅登记表有」的码必须声明宿主缺位（见 EXCEPTIONS，附 reason 可伪证）。
 */
import { readdirSync, readFileSync, existsSync } from 'node:fs'
import { join, relative, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { DISCLOSURE_NOTE_SECTION_MAP } from '../noteDisclosureReverseJump'

interface RegistryEntry {
  wp_code: string
  listed?: string | null
  soe?: string | null
}

const WORKPAPER_DIR = resolve(__dirname, '../../../components/workpaper')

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

/** 递归列出目录下全部 .vue 文件（node:fs 版，vitest 节点环境可直接用） */
function listVueFiles(dir: string, out: string[] = []): string[] {
  if (!existsSync(dir)) return out
  for (const name of readdirSync(dir, { withFileTypes: true })) {
    const full = join(dir, name.name)
    if (name.isDirectory()) {
      listVueFiles(full, out)
    } else if (name.isFile() && name.name.endsWith('.vue')) {
      out.push(full)
    }
  }
  return out
}

/**
 * 目录扫描：所有调用了 buildNoteJumpRoute('XXX', …) 字面量的宿主 → 码 → 文件清单。
 * 每个文件用「该文件里全部字面量调用」归档（一宿主多调用也收）。
 */
function findHostJumpCodes(): Map<string, string[]> {
  const found = new Map<string, string[]>()
  const files = listVueFiles(WORKPAPER_DIR)
  let scannedWithCall = 0
  for (const f of files) {
    const text = readFileSync(f, 'utf-8')
    if (!text.includes('buildNoteJumpRoute')) continue
    const rel = relative(WORKPAPER_DIR, f).replace(/\\/g, '/')
    const codes = [...text.matchAll(/buildNoteJumpRoute\([^)]*?'([A-Z][A-Z0-9_]*)'/g)].map(m => m[1])
    expect(
      codes.length,
      `${rel} 引用了 buildNoteJumpRoute 却没有任何字面量 wpCode 调用（变量式调用会绕开本守卫，请改为字面量或在映射函数侧处理）`,
    ).toBeGreaterThan(0)
    scannedWithCall += 1
    for (const code of codes) {
      const list = found.get(code) ?? []
      list.push(rel)
      found.set(code, list)
    }
  }
  // 反向自检：扫描器必须真的扫到内容（目录迁移/正则失效时在此打红，不许空集恒绿）
  expect(
    scannedWithCall,
    '目录扫描未发现任何 buildNoteJumpRoute 宿主 —— 扫描器或目录路径失效，守卫不得静默通过',
  ).toBeGreaterThan(30)
  expect(
    found.size,
    '目录扫描覆盖的码数异常少 —— 扫描正则或映射口径失效，守卫不得静默通过',
  ).toBeGreaterThan(30)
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
  it('宿主目录扫描：所有调 buildNoteJumpRoute 的码都在映射表里', () => {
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
    for (const [code, reason] of Object.entries(REGISTRY_ONLY_EXCEPTIONS)) {
      if (reason.includes('无披露 Tab 宿主')) {
        const dir = join(WORKPAPER_DIR, code.toLowerCase())
        const hasHost = existsSync(dir) &&
          listVueFiles(dir).some(f => f.includes('TabDisclosure'))
        expect(
          hasHost,
          `豁免 ${code} 的理由「无披露 Tab 宿主」已失效（宿主已存在）⇒ 该码应补进映射表`,
        ).toBe(false)
      }
    }
  })
})

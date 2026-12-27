/**
 * 两类「组件能编译、单测全绿、浏览器一打开就坏」的写法（2026-12-26 一键抽凭逐张回显时实测）：
 *
 * 1. 宿主在 setup 里先调 `useGRenderModeSwitch({ bridge: syncBridge, ... })`，后面才 `const syncBridge = ...`
 *    ⇒「Cannot access 'syncBridge' before initialization」，整张底稿「页面渲染出错」（G2 曾如此）。
 * 2. H3 页签调 `useH3FormData` 不传宿主的 `allResponses` ⇒ `getValue` 读的是从未加载的空表，
 *    已保存的行刷新后全不显示（H3-5 增减检查表曾如此）。
 */
import { describe, it, expect } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join, relative, resolve } from 'node:path'

const __dirname = dirname(fileURLToPath(import.meta.url))
const WORKPAPER_DIR = resolve(__dirname, '..')

function vueFiles(dir: string): string[] {
  const out: string[] = []
  for (const name of readdirSync(dir)) {
    const full = join(dir, name)
    if (statSync(full).isDirectory()) {
      if (name !== '__tests__' && name !== 'node_modules') out.push(...vueFiles(full))
    } else if (name.endsWith('.vue')) {
      out.push(full)
    }
  }
  return out
}

function callBlock(text: string, call: string): { start: number; body: string } | null {
  const start = text.indexOf(call)
  if (start < 0) return null
  const end = text.indexOf('})', start)
  return { start, body: text.slice(start, end < 0 ? undefined : end) }
}

describe('setup 声明顺序与共享响应表', () => {
  it('useGRenderModeSwitch 用到的变量都在调用之前声明', () => {
    const late: string[] = []
    for (const file of vueFiles(WORKPAPER_DIR)) {
      const text = readFileSync(file, 'utf-8')
      const block = callBlock(text, 'useGRenderModeSwitch({')
      if (!block) continue
      for (const [, key, name] of block.body.matchAll(/(\w+)\s*:\s*(\w+)/g)) {
        const decl = new RegExp(`\\bconst\\s+${name}\\b`).exec(text)
        if (decl && decl.index > block.start) late.push(`${relative(WORKPAPER_DIR, file)} ${key}=${name}`)
      }
    }
    expect(late, '这些参数在调用之后才声明：\n' + late.join('\n')).toEqual([])
  })

  it('H3 页签调用 useH3FormData 时复用宿主的 allResponses', () => {
    const missing: string[] = []
    for (const file of vueFiles(resolve(WORKPAPER_DIR, 'h3'))) {
      const text = readFileSync(file, 'utf-8')
      const block = callBlock(text, 'useH3FormData({')
      if (!block || !/\ballResponses\??\s*:/.test(text.slice(0, block.start))) continue
      if (!block.body.includes('allResponses')) missing.push(relative(WORKPAPER_DIR, file))
    }
    expect(missing, '这些页签没把宿主 allResponses 传给 useH3FormData：\n' + missing.join('\n')).toEqual([])
  })

  // G1-14 衍生工具页曾漏传 :year ⇒ 引擎 year 为 undefined，点「执行抽样」只提示补填审计年度。
  // CI 跑不了全量 vue-tsc（必填 prop 缺失在 CI 上没人报），故用源码扫描钉住。
  it('每个 GtVoucherSamplingEngine 都传审计年度 :year', () => {
    const missing: string[] = []
    let total = 0
    for (const file of vueFiles(WORKPAPER_DIR)) {
      const text = readFileSync(file, 'utf-8')
      for (const m of text.matchAll(/<GtVoucherSamplingEngine\b([\s\S]*?)\/?>/g)) {
        total += 1
        if (!/(?::|v-bind:)year\b|\bv-bind=/.test(m[1])) {
          missing.push(`${relative(WORKPAPER_DIR, file)}:${text.slice(0, m.index).split('\n').length}`)
        }
      }
    }
    expect(total).toBeGreaterThan(50)
    expect(missing, '这些抽凭引擎没传 :year：\n' + missing.join('\n')).toEqual([])
  })
})

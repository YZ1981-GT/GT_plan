/**
 * 守卫：`v-for` 元素内部的字符串 ref 会被 Vue 收集成数组；脚本里按单个实例调方法
 * （`x.value?.m(` / `x.value.m(`）就会抛「不是函数」，或经两层 `?.` 静默不执行。
 *
 * 2026-12-31 浏览器实测抓到（spec b60-hour-budget-excel-roundtrip）：`GtB60Bundle` 的工时面板、
 * 主册章节编辑器、在线编辑宿主都在 `<el-tab-pane v-for>` 里，切在线编辑前落库、强制保存、导出前落库
 * 全部失效；类型检查与单测都看不出来。修法是在 `v-for` 里用函数 ref 取单个实例。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

const SRC = join(__dirname, '../../../..')
const TAG = /<(\/?)([A-Za-z][\w.-]*)((?:\s+[^\s=>/"']+(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+))?)*)\s*(\/?)>/gs
const VOID = new Set(['input', 'img', 'br', 'hr', 'meta', 'link', 'col', 'area', 'base', 'embed', 'source', 'track', 'wbr'])

function vueFiles(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    if (name === 'node_modules' || name === '__tests__') continue
    const p = join(dir, name)
    if (statSync(p).isDirectory()) vueFiles(p, out)
    else if (name.endsWith('.vue')) out.push(p)
  }
  return out
}

/** 模板里处于 v-for 元素（含自身）内的字符串 ref 名。 */
export function refsInsideVFor(template: string): Set<string> {
  const tpl = template.replace(/<!--[\s\S]*?-->/g, '')
  const stack: boolean[] = []
  const found = new Set<string>()
  for (const m of tpl.matchAll(TAG)) {
    const [, closing, name, attrs = '', selfClose] = m
    if (closing) { stack.pop(); continue }
    const hasVFor = /(?:^|\s)v-for\s*=/.test(attrs)
    const ref = /(?:^|\s)ref\s*=\s*"([A-Za-z_]\w*)"/.exec(attrs)
    if (ref && (hasVFor || stack.some(Boolean))) found.add(ref[1])
    if (!selfClose && !VOID.has(name.toLowerCase())) stack.push(hasVFor)
  }
  return found
}

/** 脚本里把这个 ref 当单个实例调方法的方法名（数组方法除外）。 */
export function singleInstanceCalls(script: string, ref: string): string[] {
  const ARRAY_METHODS = new Set(['find', 'filter', 'map', 'forEach', 'some', 'every', 'at', 'indexOf', 'includes', 'slice'])
  const re = new RegExp(`\\b${ref}\\.value(?:\\?\\.|\\.)([A-Za-z_]\\w*)\\s*(?:\\?\\.)?\\(`, 'g')
  return [...new Set([...script.matchAll(re)].map((m) => m[1]))].filter((n) => !ARRAY_METHODS.has(n))
}

function split(text: string): { template: string; script: string } | null {
  const m = /<template[^>]*>([\s\S]*)<\/template>/.exec(text)
  if (!m) return null
  return { template: m[1], script: text.slice(0, m.index) + text.slice(m.index + m[0].length) }
}

describe('v-for 内的字符串 ref 不得按单个实例调方法', () => {
  it('判据自检：能认出 v-for 内的 ref，也认得出数组用法', () => {
    const tpl = '<el-tabs><el-tab-pane v-for="t in tabs" :key="t"><Panel ref="panelRef" /></el-tab-pane></el-tabs><Other ref="topRef" />'
    expect([...refsInsideVFor(tpl)]).toEqual(['panelRef'])
    expect(singleInstanceCalls('panelRef.value?.flushPendingSave()', 'panelRef')).toEqual(['flushPendingSave'])
    expect(singleInstanceCalls('panelRef.value.find((x) => x)', 'panelRef')).toEqual([])
  })

  it('全部 .vue 组件', () => {
    const offenders: string[] = []
    const files = vueFiles(SRC)
    expect(files.length).toBeGreaterThan(500)
    for (const file of files) {
      const parts = split(readFileSync(file, 'utf8'))
      if (!parts) continue
      for (const ref of refsInsideVFor(parts.template)) {
        const calls = singleInstanceCalls(parts.script, ref)
        if (calls.length) offenders.push(`${relative(SRC, file).replace(/\\/g, '/')} ${ref}: ${calls.join(', ')}`)
      }
    }
    expect(offenders).toEqual([])
  })
})

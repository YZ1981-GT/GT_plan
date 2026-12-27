/**
 * H 循环模板里两类「能编译、能渲染、但传进去的值没人收」的写法（2026-12-26 类型债清理时发现）：
 *
 * 1. H4/H6/H8/H9 宿主给程序表组件传 `sheet-code` / `:is-readonly`，而 `GtCycleAProgramRouter`
 *    的属性是 `sheetName` / `readonly` ⇒ 两个值都落成 DOM 属性，底稿只读时 *A 程序表仍可编辑。
 * 2. `<el-alert type="danger">`：el-alert 没有 danger（红色是 error），提示框不显示红色。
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

const H_HOSTS = [
  'GtH4EngineeringMaterials.vue',
  'GtH6AssetDisposalClearing.vue',
  'GtH8RightOfUseAssets.vue',
  'GtH9LeaseLiabilities.vue',
]

const H_TAB_DIRS = ['h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'h7', 'h8', 'h9', 'h10']

describe('H 循环模板属性', () => {
  it.each(H_HOSTS)('%s 的程序表传 sheet-name 与 readonly', (rel) => {
    const text = readFileSync(resolve(WORKPAPER_DIR, rel), 'utf-8')
    const tags = [...text.matchAll(/<GtAProgramConsole\b([\s\S]*?)\/>/g)].map((m) => m[1])
    expect(tags.length).toBeGreaterThan(0)
    for (const attrs of tags) {
      expect(attrs).not.toMatch(/\bsheet-code=/)
      expect(attrs).not.toMatch(/:is-readonly=/)
      expect(attrs).toMatch(/\bsheet-name=/)
      expect(attrs).toMatch(/:readonly="isReadonly"/)
    }
  })

  it('H 循环页签不用 el-alert 不支持的 type="danger"', () => {
    const files = [
      ...H_HOSTS.map((rel) => resolve(WORKPAPER_DIR, rel)),
      ...H_TAB_DIRS.flatMap((d) => vueFiles(resolve(WORKPAPER_DIR, d))),
    ]
    expect(files.length).toBeGreaterThan(H_HOSTS.length)
    const bad: string[] = []
    const unparsed: string[] = []
    for (const file of files) {
      const text = readFileSync(file, 'utf-8')
      // 属性值里可能有 `>`（如 v-if="n > 0"），按「属性名[="值"]」逐个吃到标签结束
      const tags = [...text.matchAll(/<el-alert\b((?:\s+[:@#\w.-]+(?:="[^"]*")?)*)\s*\/?>/g)]
      if (tags.length !== (text.match(/<el-alert\b/g) ?? []).length) unparsed.push(relative(WORKPAPER_DIR, file))
      for (const m of tags) {
        if (/(?<![:\w-])type="danger"/.test(m[1])) {
          bad.push(`${relative(WORKPAPER_DIR, file)}:${text.slice(0, m.index).split('\n').length}`)
        }
      }
    }
    expect(unparsed, '这些文件里有 el-alert 标签没被解析，守卫会漏判：\n' + unparsed.join('\n')).toEqual([])
    expect(bad, '这些 el-alert 用了 type="danger"（应为 error）：\n' + bad.join('\n')).toEqual([])
  })
})

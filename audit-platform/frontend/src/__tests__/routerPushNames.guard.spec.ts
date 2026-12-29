/**
 * 守卫：`router.push / replace({ name: 'X' })` 里的路由名必须在路由表里存在。
 *
 * 2026-12-29 合并链路核查查出 4 处写了不存在的路由名（ReportView / DisclosureEditor），
 * 「查看公式来源」跳转与合伙人签字页的「查看报表 / 附注」按钮点了直接报路由错误；
 * 名字不存在 vue-router 只在运行时抛错，类型检查和单测都抓不到。
 */
import fs from 'node:fs'
import path from 'node:path'
import { describe, expect, it } from 'vitest'

const SRC = path.resolve(__dirname, '..')

function walk(dir: string, out: string[] = []): string[] {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name)
    if (entry.isDirectory()) {
      if (entry.name === 'node_modules' || entry.name === '__tests__') continue
      walk(full, out)
    } else if (/\.(ts|vue)$/.test(entry.name) && !/\.spec\.ts$/.test(entry.name)) {
      out.push(full)
    }
  }
  return out
}

function routeNames(): Set<string> {
  const names = new Set<string>()
  for (const file of walk(path.join(SRC, 'router'))) {
    for (const m of fs.readFileSync(file, 'utf8').matchAll(/\bname:\s*'([^']+)'/g)) names.add(m[1])
  }
  return names
}

/** 路由名 → 路径里的参数名（`path` 与同一对象里的 `name` 配对，中间不跨 `{` `}`）。 */
function routeParams(): Map<string, Set<string>> {
  const out = new Map<string, Set<string>>()
  for (const file of walk(path.join(SRC, 'router'))) {
    const text = fs.readFileSync(file, 'utf8')
    for (const m of text.matchAll(/path:\s*'([^']*)'[^{}]*?name:\s*'([^']+)'/g)) {
      out.set(m[2], new Set([...m[1].matchAll(/:(\w+)/g)].map((p) => p[1])))
    }
  }
  return out
}

describe('router.push 的路由名都存在', () => {
  it('router.push({ name, params }) 的参数名都是该路由路径里的参数（原先有 4 处传 { id } 给要 projectId / wpId 的路由）', () => {
    const params = routeParams()
    expect(params.get('WorkpaperEditor')).toEqual(new Set(['projectId', 'wpId']))
    const bad: string[] = []
    for (const file of walk(SRC)) {
      if (file.includes(`${path.sep}router${path.sep}`)) continue
      const text = fs.readFileSync(file, 'utf8')
      for (const m of text.matchAll(/router\.(?:push|replace)\(\s*\{\s*name:\s*'([^']+)'\s*,\s*params:\s*\{([^{}]*)\}/g)) {
        const allowed = params.get(m[1])
        if (!allowed || m[2].includes('...')) continue
        const keys = [...m[2].matchAll(/(?:^|,)\s*(\w+)\s*(?=[:,]|$)/g)].map((k) => k[1])
        const unknown = keys.filter((k) => !allowed.has(k))
        if (unknown.length) bad.push(`${path.relative(SRC, file)}: ${m[1]} 不认参数 ${unknown.join('、')}`)
      }
    }
    expect(bad).toEqual([])
  })

  it('全仓 router.push / replace({ name }) 引用的路由名都在路由表里', () => {
    const names = routeNames()
    expect(names.size).toBeGreaterThan(50)
    expect(names.has('Reports') && names.has('DisclosureNotes') && names.has('WorkpaperEditor')).toBe(true)
    const bad: string[] = []
    for (const file of walk(SRC)) {
      if (file.includes(`${path.sep}router${path.sep}`)) continue
      const text = fs.readFileSync(file, 'utf8')
      const patterns = [
        /\$?router\.(?:push|replace)\(\s*\{\s*name:\s*'([^']+)'/g,
        /:to="\{\s*name:\s*'([^']+)'/g,
      ]
      for (const re of patterns) {
        for (const m of text.matchAll(re)) {
          if (!names.has(m[1])) bad.push(`${path.relative(SRC, file)}: ${m[1]}`)
        }
      }
    }
    expect(bad).toEqual([])
  })
})

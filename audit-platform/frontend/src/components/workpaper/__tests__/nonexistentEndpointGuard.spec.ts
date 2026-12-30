/**
 * 不得调用后端不存在的接口（spec page-4xx-and-open-without-write R1.4 / R1.5）。
 *
 * - `GET /api/projects/{项目}/workpapers`：前缀为该路径的后端 router 都没有裸 `GET ""`，恒 404。
 *   C1 / B22B / B22C / 函证舞弊风险曾用它按编码找底稿 ⇒ 拟测试控制参考区恒空、「跳 B50」恒失败。
 *   按编码找底稿一律走 `resolveWorkpaperByCode`（`/api/custom-query/wp-id-by-code`）。
 * - `/api/projects/{项目}/kam-references`：从未实现，A17 的请求没有消费方。
 * - `/api/materiality`：重要性在 `/api/projects/{项目}/materiality`。
 * - `/api/projects/{项目}/related-parties`：关联方在 `/api/eqcr/projects/{项目}/related-parties`，
 *   一律走 `fetchRelatedPartyNames`（D3 / F1 的关联方清单原先恒空）。
 * - `/api/projects/{项目}/related-party-summary`：从未实现；按关联方汇总交易走
 *   `fetchRelatedPartyTransactionSummary`（H1-18 / H2-17 的 A7 合计原先恒取不到）。
 * - `/api/m5-surplus-reserve/{底稿}/m6-net-profit`：从未实现（M5-4 的 M6 净利润来自事件 / 已存值）。
 */
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const SRC = resolve(__dirname, '../../..')

function sources(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) {
      if (name === '__tests__' || name === 'node_modules') continue
      sources(p, out)
    } else if (/\.(ts|vue)$/.test(name) && !/\.spec\.ts$/.test(name)) {
      out.push(p)
    }
  }
  return out
}

const BANNED: Array<[string, RegExp]> = [
  ['项目底稿列表 GET（不存在）', /\.get\(\s*`\/api\/projects\/\$\{[^}]+\}\/workpapers`/],
  ['kam-references（不存在）', /kam-references/],
  ['/api/materiality（不存在）', /['"`]\/api\/materiality['"`?]/],
  ['项目级 related-parties（不存在，应走 eqcr）', /['"`]\/api\/projects\/\$\{[^}]+\}\/related-parties/],
  ['related-party-summary（不存在）', /\/api\/projects\/\$\{[^}]+\}\/related-party-summary/],
  ['M5 m6-net-profit（不存在）', /\$\{[^}]+\}\/m6-net-profit/],
]

describe('不调用后端不存在的接口', () => {
  const files = sources(SRC)

  it('扫描面覆盖整个 src（防止路径算错后空跑）', () => {
    expect(files.length).toBeGreaterThan(2000)
  })

  for (const [label, pattern] of BANNED) {
    it(label, () => {
      const hits = files
        .filter((f) => pattern.test(readFileSync(f, 'utf-8')))
        .map((f) => relative(SRC, f).replace(/\\/g, '/'))
      expect(hits).toEqual([])
    })
  }
})

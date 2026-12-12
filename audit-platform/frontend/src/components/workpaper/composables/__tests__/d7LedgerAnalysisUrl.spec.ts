/**
 * D7-4「从序时账导入」调的端点与后端真实路由 / resolver 名一致（spec d5-d6-d7-formula-hub-linkage §3）。
 *
 * 🔴 原先调 `/api/auto-data/d7_ledger_analysis`（不存在的路由，按钮恒失败），年度取没有写入方的 `D7-4-audit-year`。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { d7LedgerAnalysisUrl } from '../useD7Analysis'
import { repoRoot } from './parityRepoRoot'

const backend = (rel: string) => readFileSync(resolve(repoRoot(__dirname), 'backend', rel), 'utf-8')

describe('d7LedgerAnalysisUrl', () => {
  it('= 后端 auto_data 路由前缀 + 已注册的 resolver 名', () => {
    const router = backend('app/routers/auto_data.py')
    const prefix = /prefix="([^"]+)"/.exec(router)?.[1]
    expect(prefix).toBe('/api/projects/{project_id}/auto-data')
    expect(router).toMatch(/@router\.get\("\/\{source\}"/)
    const resolvers = backend('app/services/auto_data_resolvers/_d7_contract_liabilities.py')
    expect(resolvers).toContain('@auto_resolver("d7_ledger_analysis")')
    expect(d7LedgerAnalysisUrl('p-1')).toBe(`${prefix!.replace('{project_id}', 'p-1')}/d7_ledger_analysis`)
  })

  it('页面年度取项目审计年度（不再读没有写入方的 D7-4-audit-year）', () => {
    const src = readFileSync(resolve(__dirname, '../useD7Analysis.ts'), 'utf-8')
    expect(src).not.toMatch(/get\(['"]D7-4-audit-year['"]\)/)
    expect(src).toContain('options.auditYear?.value')
  })
})

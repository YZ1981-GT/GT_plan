/**
 * A5-1 宿主接线守卫（第一期验收任务 9）：flushHtml 必须先落库再读 store-projection，
 * 不得再返回写死的空投影；sheetKey 必须是契约里真实存在的受管 sheet。
 */
import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const HOST = resolve(__dirname, '..', 'GtA51CashflowAudit.vue')
const CONTRACT = resolve(__dirname, '../../../../../../backend/data/workpaper_sync_contracts/a51.cashflow_audit.json')

function stripComments(src: string): string {
  return src
    .replace(/<!--[\s\S]*?-->/g, '')
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/(^|[^:])\/\/.*$/gm, '$1')
}

function callArgs(src: string, marker: string): string {
  const start = src.indexOf(marker)
  if (start < 0) return ''
  let depth = 0
  for (let i = start + marker.length - 1; i < src.length; i++) {
    const ch = src[i]
    if (ch === '(') depth++
    else if (ch === ')') {
      depth--
      if (depth === 0) return src.slice(start + marker.length, i)
    }
  }
  return ''
}

describe('A5-1 宿主经 useA51SyncMode 接统一桥', () => {
  const src = stripComments(readFileSync(HOST, 'utf-8'))
  const args = callArgs(src, 'useA51SyncMode(')

  it('flushHtml 先 await flushPendingSave 再 readStoreProjection', () => {
    expect(args).toContain('flushHtml')
    const flushAt = args.search(/await\s+flushPendingSave\s*\(/)
    const readAt = args.search(/readStoreProjection\s*\(/)
    expect(flushAt).toBeGreaterThanOrEqual(0)
    expect(readAt).toBeGreaterThan(flushAt)
  })

  it('不再返回写死的空投影与 0 版本', () => {
    expect(args).not.toMatch(/values:\s*\{\s*\}/)
    expect(args).not.toMatch(/expectedRevision\s*=\s*0/)
  })

  it('sheetKey 是契约里的受管 sheet', () => {
    const match = src.match(/const A51_SHEET_KEY = '([^']+)'/)
    expect(match).not.toBeNull()
    const contract = JSON.parse(readFileSync(CONTRACT, 'utf-8')) as { sheets: { sheet_key: string }[] }
    expect(contract.sheets.map(s => s.sheet_key)).toContain(match![1])
  })

  it('reloadHtml 重新读页面数据', () => {
    expect(args).toMatch(/reloadHtml:\s*async\s*\(\)\s*=>\s*\{\s*await reloadA51\(\)/)
    expect(src).toMatch(/async function reloadA51[^{]*\{\s*await refreshData\(props\.wpId\)/)
  })
})

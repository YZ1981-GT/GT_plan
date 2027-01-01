/**
 * 第一期新同步宿主接线守卫：I5 / M6 / N5 的受管页签必须走统一 bridge，
 * OO 回写后必须真实重载结构化数据，不能保留空 reloadHtml。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const ROOT = resolve(__dirname, '..')
const read = (name: string) => readFileSync(resolve(ROOT, name), 'utf-8')
const sources = {
  I5: read('GtI5OtherNoncurrentAssets.vue'),
  M6: read('GtM6RetainedEarnings.vue'),
  N5: read('GtN5IncomeTaxExpense.vue'),
}

function functionBody(src: string, name: string): string {
  const start = src.indexOf(`async function ${name}`)
  expect(start).toBeGreaterThanOrEqual(0)
  const open = src.indexOf('{', start)
  let depth = 0
  for (let i = open; i < src.length; i += 1) {
    if (src[i] === '{') depth += 1
    if (src[i] === '}') depth -= 1
    if (depth === 0) return src.slice(open + 1, i)
  }
  throw new Error(`${name} 函数体未闭合`)
}

describe.each(Object.entries(sources))('%s 第一期同步宿主', (name, src) => {
  it('编辑器必须消费统一 bridge', () => {
    expect(src).toContain('<WorkpaperSyncEditorHost')
    expect(src).toMatch(/:bridge="syncBridge"/)
  })

  it('受管页签的模式切换必须走 syncBridge', () => {
    const body = functionBody(src, `on${name}ModeChange`)
    expect(body).toMatch(/currentSheet\.value/)
    expect(body).toMatch(/syncBridge\.switchToOnlyOffice\s*\(/)
    expect(body).toMatch(/syncBridge\.reloadAfterApplied\s*\(/)
  })
})

describe('OO 回写后的结构化视图重载', () => {
  it('I5 强制绕过旧 htmlData 快照', () => {
    expect(sources.I5).toMatch(/reloadHtml:\s*async\s*\(\)\s*=>\s*\{\s*await selfLoad\(true\)/)
  })

  it('M6 递增 key，强制 M6TabDetail 重新挂载并读 checklist API', () => {
    expect(sources.M6).toMatch(/reloadHtml:[\s\S]*?m6DetailReloadKey\.value\s*\+=\s*1/)
    expect(sources.M6).toMatch(/<M6TabDetail[\s\S]*?:key="m6DetailReloadKey"/)
  })

  it('N5 重拉父数据并强制 N5TabDetail 重新挂载', () => {
    expect(sources.N5).toMatch(/reloadHtml:[\s\S]*?await selfLoad\(\)[\s\S]*?n5DetailReloadKey\.value\s*\+=\s*1/)
    expect(sources.N5).toMatch(/<N5TabDetail[\s\S]*?:key="n5DetailReloadKey"/)
  })
})

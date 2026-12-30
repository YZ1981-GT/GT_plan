/**
 * M2-4 外币出资折算：打开时 _restoreRows 回填行不写库（spec page-4xx-and-open-without-write）。
 *
 * 原实现 `watch(rows, _persistRows, { deep: true })` 把回填当成改动，打开即保存 `M2-M2-4-fx-rows`。
 * 现只在用户新增 / 删除 / 改格时保存。组件依赖宿主注入较重，这里用源码结构守卫。
 */
import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const src = readFileSync(resolve(__dirname, '../../m2/calc/M2TabFxInvest.vue'), 'utf-8')
const script = src.slice(src.indexOf('<script'))

function fnBody(fn: string): string {
  const start = script.indexOf(`function ${fn}(`)
  expect(start).toBeGreaterThan(-1)
  return script.slice(start, script.indexOf('\n}', start))
}

describe('M2-4 外币出资行', () => {
  it('不再监听 rows 自动保存', () => {
    expect(script).not.toMatch(/watch\(\s*rows\b/)
  })

  it.each(['handleAddRow', 'handleRemoveRow', 'handleUpdate'])('%s 改动后显式保存', (fn) => {
    expect(fnBody(fn)).toContain('_persistRows()')
  })

  it('打开时只回填', () => {
    const mounted = script.slice(script.indexOf('onMounted('))
    expect(mounted.slice(0, mounted.indexOf('\n})'))).not.toContain('_persistRows')
    expect(fnBody('_restoreRows')).not.toContain('_persistRows')
  })
})

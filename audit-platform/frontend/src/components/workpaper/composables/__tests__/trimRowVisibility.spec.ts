/**
 * 已裁剪程序行的显示规则（spec c-class-one-click-trim R4.3~R4.5）。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import {
  DERIVED_TRIM_PREFIXES, displayedProcedureRows, displayedProgramRows, isDerivedTrim, isSavedTrimmed,
} from '../trimRowVisibility'

describe('程序表：派生裁剪与默认隐藏', () => {
  it('只有不适用且理由带派生前缀的行算派生裁剪', () => {
    expect(isDerivedTrim({ status: 'not_applicable', trim_reason: '随底稿表裁剪：D2-5、D2-9' })).toBe(true)
    expect(isDerivedTrim({ status: 'not_applicable', trim_reason: '随 C 类一键裁剪：IPO 专项' })).toBe(true)
    expect(isDerivedTrim({ status: 'not_applicable', trim_reason: '本项目不涉及' })).toBe(false)
    expect(isDerivedTrim({ status: 'pending', trim_reason: '随底稿表裁剪：D2-5' })).toBe(false)
    expect(isDerivedTrim({ status: 'not_applicable', trim_reason: null })).toBe(false)
    expect(DERIVED_TRIM_PREFIXES).toHaveLength(2)
  })

  it('默认隐藏不适用行，开关打开显示全部', () => {
    const rows = [{ id: 1, status: 'pending' }, { id: 2, status: 'not_applicable' }, { id: 3, status: 'completed' }]
    expect(displayedProgramRows(rows, false).map((r) => r.id)).toEqual([1, 3])
    expect(displayedProgramRows(rows, true)).toBe(rows)
  })

  it('派生裁剪的行不显示「恢复执行」（回 C 类一键裁剪弹窗恢复）', () => {
    const src = readFileSync(resolve(__dirname, '../../GtAProgramConsole.vue'), 'utf-8')
    const end = src.indexOf('恢复执行</el-button>')
    const button = src.slice(src.lastIndexOf('<el-button', end), end)
    expect(button).toContain('gt-a-program-console__row-restore')
    expect(button).toContain('!isDerivedTrim(row)')
    expect(src).toMatch(/:data="filteredPrograms"/)
    expect(src).toMatch(/displayedProgramRows\(programs\.value, showTrimmedRows\.value\)/)
  })
})

describe('程序裁剪页：隐藏已保存为裁剪的行', () => {
  const rows = [
    { id: 'a', _applicable: true, _savedTrimmed: false },
    { id: 'b', _applicable: false, _savedTrimmed: true },   // 已保存为裁剪 ⇒ 默认隐藏
    { id: 'c', _applicable: false, _savedTrimmed: false },  // 本次刚改成裁剪、未保存 ⇒ 仍显示（要填理由）
    { id: 'd', _applicable: true, _savedTrimmed: true },    // 已保存裁剪、本次改回执行未保存 ⇒ 仍显示
  ]
  const ids = (list: typeof rows) => list.map((r) => r.id)

  it('无筛选、无搜索、开关关闭时隐藏已保存且仍是裁剪的行', () => {
    expect(ids(displayedProcedureRows(rows, { statsFilter: '', showTrimmed: false }))).toEqual(['a', 'c', 'd'])
  })

  it('点统计卡片、搜索（含复核定位）或打开开关时照常列出', () => {
    expect(displayedProcedureRows(rows, { statsFilter: 'trimmed', showTrimmed: false })).toBe(rows)
    expect(displayedProcedureRows(rows, { statsFilter: '', showTrimmed: true })).toBe(rows)
    expect(displayedProcedureRows(rows, { statsFilter: '', showTrimmed: false, searching: true })).toBe(rows)
  })

  it('不适用与跳过都算已保存为裁剪', () => {
    expect([isSavedTrimmed({ status: 'not_applicable' }), isSavedTrimmed({ status: 'skip' }),
      isSavedTrimmed({ status: 'execute' }), isSavedTrimmed({})]).toEqual([true, true, false, false])
  })

  it('程序裁剪页接线：表格用 displayedProcedures，批量操作仍用 filteredProcedures', () => {
    const src = readFileSync(resolve(__dirname, '../../../../views/ProcedureTrimming.vue'), 'utf-8')
    expect(src).toMatch(/:data="displayedProcedures"/)
    expect(src).not.toMatch(/:data="filteredProcedures"/)
    expect(src).toMatch(/for \(const p of filteredProcedures\.value\)/)
    expect(src).toMatch(/_savedTrimmed: isSavedTrimmed\(p\)/)
    expect(src).toMatch(/p\._savedTrimmed = !p\._applicable/)
  })
})

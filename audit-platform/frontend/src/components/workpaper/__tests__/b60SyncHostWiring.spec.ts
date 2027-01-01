/**
 * B60 宿主接线守卫 —— G4-1 canary：B60-1 工时表必须走统一桥。
 */
import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const HOST = resolve(__dirname, '..', 'b60', 'GtB60Bundle.vue')

function read(path: string): string {
  return readFileSync(path, 'utf-8')
}

function stripComments(src: string): string {
  return src
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/(^|[^:])\/\/.*$/gm, '$1')
}

describe('B60 宿主必须接到统一 useWorkpaperSyncBridge（G4-1 B60-1 canary）', () => {
  const hostSrc = stripComments(read(HOST))

  it('宿主确实调用了 useWorkpaperSyncBridge', () => {
    expect(hostSrc).toMatch(/useWorkpaperSyncBridge\s*\(/)
  })

  it('模板挂载了 WorkpaperSyncEditorHost 与工时面板', () => {
    expect(hostSrc).toContain('<WorkpaperSyncEditorHost')
    expect(hostSrc).toContain('GtB60HourBudgetPanel')
  })

  it('entryId / sheetKey 锁死 B60 managed 身份', () => {
    expect(hostSrc).toContain('xlsx/b60/gt-b60-bundle')
    expect(hostSrc).toContain('b601-managed')
  })

  it('桥绑定的是 B60-1 子底稿 wpId（不是主 B60）', () => {
    expect(hostSrc).toMatch(/b601WpId/)
    expect(hostSrc).toMatch(/wpIdMap\.value\[['"]B60-1['"]\]/)
  })
})

/**
 * 第一期验收任务 12（用户定的方案 A）：入口终裁为双向后，主 B60 章节页签不能因此冒出在线编辑开关
 * —— 那里打开的是不受管、不回写结构化视图的 legacy 在线编辑。主区只留结构化视图，不读入口状态；
 * B60-1 工时表页签的开关照常按入口能力显示。
 */
describe('主 B60 章节页签只有结构化视图（方案 A）', () => {
  const src = stripComments(read(HOST)).replace(/<!--[\s\S]*?-->/g, '')
  const chapterStart = src.indexOf(`<template v-if="tab.kind === 'chapter-editor'">`)
  const hourStart = src.indexOf(`<template v-else-if="tab.kind === 'hour-budget'">`)
  const docxStart = src.indexOf(`<template v-else-if="tab.kind === 'docx-inline'">`)
  const chapterBlock = src.slice(chapterStart, hourStart)
  const hourBlock = src.slice(hourStart, docxStart)

  it('能切出三个页签块', () => {
    expect(chapterStart).toBeGreaterThan(0)
    expect(hourStart).toBeGreaterThan(chapterStart)
    expect(docxStart).toBeGreaterThan(hourStart)
  })

  it('主区没有模式开关，也不挂任何在线编辑组件或入口能力提示', () => {
    expect(chapterBlock).toContain('<GtB60MainDoc')
    expect(chapterBlock).not.toMatch(/<el-segmented/)
    expect(chapterBlock).not.toMatch(/GtOnlyOfficeSheet|WorkpaperSyncEditorHost|GtEntrySyncCapabilityNotice/)
  })

  it('入口同步状态只按 B60-1 子底稿读一次，不按主 B60 的 wpId 读', () => {
    const calls = [...src.matchAll(/useEntrySyncReadiness\s*\(\s*\{([\s\S]*?)\}\s*\)/g)]
    expect(calls).toHaveLength(1)
    expect(calls[0][1]).toMatch(/wpId:\s*\(\)\s*=>\s*b601WpId\.value/)
    expect(calls[0][1]).not.toMatch(/props\.wpId/)
  })

  it('B60-1 工时表页签的模式开关仍由入口能力门控', () => {
    expect(hourBlock).toMatch(/<el-segmented\s+v-if="b601EntrySync\.presentation\.value\.showModeSwitch"/)
    expect(hourBlock).toContain('<WorkpaperSyncEditorHost')
  })
})

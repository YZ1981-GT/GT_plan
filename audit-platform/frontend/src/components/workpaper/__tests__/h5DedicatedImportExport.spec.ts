import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const WP_ROOT = resolve(__dirname, '..')
const TAB = resolve(WP_ROOT, 'h5/core/H5TabDetail.vue')
const COMPOSABLE = resolve(WP_ROOT, 'composables/useH5ImportExport.ts')

function source(path: string): string {
  return readFileSync(path, 'utf-8')
}

describe('H5-2 专用导入导出接线', () => {
  it('消费专用 composable，且不误挂路径型通用 dropdown', () => {
    const text = source(TAB)
    const setup = text.match(/useH5ImportExport\(\{([\s\S]*?)\}\)/)?.[1] ?? ''

    expect(text).toMatch(
      /import\s+\{\s*useH5ImportExport\s*\}\s+from\s+['"]\.\.\/\.\.\/composables\/useH5ImportExport['"]/,
    )
    expect(setup).toMatch(/wpId\s*:\s*toRef\(props,\s*['"]wpId['"]\)/)
    expect(setup).toMatch(/sheetCode\s*:\s*['"]H5-2['"]/)
    expect(text).not.toContain('<CycleImportExportDropdown')
  })

  it('三个命令接到真实文件选择器，导入后主动刷新并支持 reload 回读', () => {
    const text = source(TAB)
    const template = text.slice(text.indexOf('<template>'), text.indexOf('<script setup'))

    expect(template).toContain('data-testid="h5-import-export-button"')
    expect(template).toContain('data-testid="h5-export-template"')
    expect(template).toContain('data-testid="h5-export-data"')
    expect(template).toContain('data-testid="h5-import-data"')
    expect(template).toMatch(
      /<input[\s\S]*?type="file"[\s\S]*?accept="\.xlsx"[\s\S]*?data-testid="h5-import-file-input"[\s\S]*?@change="handleImportFileSelected"/,
    )

    const handlerStart = text.indexOf('async function handleImportExport(')
    const fileHandlerStart = text.indexOf('async function handleImportFileSelected(')
    const addRowStart = text.indexOf('async function handleAddRow(')
    const handler = text.slice(handlerStart, fileHandlerStart)
    const fileHandler = text.slice(fileHandlerStart, addRowStart)

    expect(handler).toMatch(/command === ['"]exportTemplate['"][\s\S]*?importExport\.exportTemplate\(\)/)
    expect(handler).toMatch(/command === ['"]exportData['"][\s\S]*?importExport\.exportData\(\)/)
    expect(handler).toMatch(/command === ['"]importData['"][\s\S]*?importFileInput\.value\?\.click\(\)/)
    expect(fileHandler).toMatch(
      /await\s+formData\.flushPendingSaves\(\)[\s\S]*?await\s+importExport\.importData\(file\)[\s\S]*?await\s+refreshFromStore\(\)/,
    )
    expect(text).toMatch(
      /async function refreshFromStore\(\)[\s\S]*?await\s+formData\.selfLoad\(\)[\s\S]*?state\.reloadRows\(\)/,
    )
  })

  it('请求保持 /api/h5/* 的 body/Form 契约', () => {
    const text = source(COMPOSABLE)
    expect(text).toMatch(
      /http\.post\(\s*['"]\/api\/h5\/export-template['"]\s*,\s*\{\s*wpId:\s*wpId\.value,\s*sheet:\s*sheetCode\s*\}/,
    )
    expect(text).toMatch(
      /http\.post\(\s*['"]\/api\/h5\/export-data['"]\s*,\s*\{\s*wpId:\s*wpId\.value,\s*sheet:\s*sheetCode\s*\}/,
    )
    expect(text).toMatch(
      /formData\.append\(['"]file['"],\s*file\)[\s\S]*?formData\.append\(['"]wp_id['"],\s*wpId\.value\)[\s\S]*?formData\.append\(['"]sheet['"],\s*sheetCode\)[\s\S]*?http\.post\(['"]\/api\/h5\/import-data['"],\s*formData/,
    )
    expect(text).not.toMatch(/\/api\/workpapers\/[^'"`]*h5\//)
  })
})

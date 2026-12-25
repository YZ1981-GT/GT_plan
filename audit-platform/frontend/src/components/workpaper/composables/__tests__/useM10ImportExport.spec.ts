import { readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'

const mockGet = vi.fn()
const mockPost = vi.fn()
const mockSuccess = vi.fn()
const mockError = vi.fn()

vi.mock('@/utils/http', () => ({
  default: {
    get: (...args: any[]) => mockGet(...args),
    post: (...args: any[]) => mockPost(...args),
  },
}))

vi.mock('element-plus', () => ({
  ElMessage: {
    success: (...args: any[]) => mockSuccess(...args),
    error: (...args: any[]) => mockError(...args),
  },
}))

import { useM10ImportExport } from '../useM10ImportExport'

const SOURCE = readFileSync(
  resolve(dirname(fileURLToPath(import.meta.url)), '../useM10ImportExport.ts'),
  'utf-8',
)

function mockBlobResponse(filename: string) {
  return {
    data: new Uint8Array([1, 2, 3]),
    headers: { 'content-disposition': `attachment; filename="${filename}"` },
  }
}

describe('useM10ImportExport 路由契约', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.useFakeTimers()
    vi.stubGlobal('URL', {
      createObjectURL: vi.fn(() => 'blob:m10-test'),
      revokeObjectURL: vi.fn(),
    })

    const anchor = {
      href: '',
      download: '',
      style: { display: '' },
      click: vi.fn(),
    }
    vi.spyOn(document, 'createElement').mockReturnValue(anchor as any)
    vi.spyOn(document.body, 'appendChild').mockImplementation((() => anchor) as any)
    vi.spyOn(document.body, 'removeChild').mockImplementation((() => anchor) as any)
  })

  afterEach(() => {
    vi.runOnlyPendingTimers()
    vi.useRealTimers()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('导出模板使用真实路径和 sheet query', async () => {
    mockGet.mockResolvedValueOnce(mockBlobResponse('M10-2-template.xlsx'))
    const { exportTemplate } = useM10ImportExport({ wpId: ref('wp-template') })

    await exportTemplate('M10-2')

    expect(mockGet).toHaveBeenCalledWith(
      '/api/m10-other-equity-instruments/wp-template/export-template',
      { params: { sheet: 'M10-2' }, responseType: 'blob' },
    )
    expect(mockSuccess).toHaveBeenCalledWith('模板已导出')
  })

  it('导出数据使用真实路径且不再传 wp_id query', async () => {
    mockGet.mockResolvedValueOnce(mockBlobResponse('M10-2-data.xlsx'))
    const { exportData } = useM10ImportExport({ wpId: ref('wp-data') })

    await exportData('M10-2')

    expect(mockGet).toHaveBeenCalledWith(
      '/api/m10-other-equity-instruments/wp-data/export-data',
      { params: { sheet: 'M10-2' }, responseType: 'blob' },
    )
    expect(mockGet.mock.calls[0][1].params).not.toHaveProperty('wp_id')
    expect(mockSuccess).toHaveBeenCalledWith('数据已导出')
  })

  it('导入使用真实路径，sheet 放 query，multipart 仅包含 file', async () => {
    mockPost.mockResolvedValueOnce({
      data: { data: { imported_count: 3 } },
    })
    const { importData } = useM10ImportExport({ wpId: ref('wp-import') })
    const file = new File(['xlsx'], 'm10.xlsx', {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    })

    const result = await importData('M10-2', file)

    expect(result).toMatchObject({ success: true, rowCount: 3 })
    expect(mockPost).toHaveBeenCalledTimes(1)
    const [url, body, config] = mockPost.mock.calls[0]
    expect(url).toBe('/api/m10-other-equity-instruments/wp-import/import-data')
    expect(body).toBeInstanceOf(FormData)
    expect([...body.keys()]).toEqual(['file'])
    expect(body.get('file')).toBe(file)
    expect(body.get('wp_id')).toBeNull()
    expect(body.get('sheet')).toBeNull()
    expect(config).toEqual({
      params: { sheet: 'M10-2' },
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  })

  it('统一使用带授权拦截器的 http 客户端且源码不残留旧前缀', () => {
    expect(SOURCE).toMatch(/import\s+http\s+from\s+['"]@\/utils\/http['"]/)
    expect(SOURCE).not.toMatch(/\bfetch\s*\(|from\s+['"]axios['"]|axios\./)
    expect(SOURCE).not.toContain('/api/m10/')
  })
})

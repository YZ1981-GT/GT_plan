/**
 * 附注导出提醒响应头解码（spec note-word-export-entry-unification R3）。
 *
 * 两条夹具是后端 `note_export_mode.encode_export_warnings` 的真实输出（python 现场生成后粘贴），
 * 钉住前后端同一口径：base64url（含 `-` `_`）、去掉 `=`、UTF-8 JSON `{items, omitted}`。
 */
import { describe, expect, it, vi } from 'vitest'

vi.mock('@/utils/http', () => ({ default: { post: vi.fn() } }))
vi.mock('element-plus', () => ({ ElMessageBox: { confirm: vi.fn(), alert: vi.fn() } }))

import { NOTE_EXPORT_WARNINGS_HEADER, exportWarningLines, readExportWarnings } from '@/services/noteWordExport'

const FROM_BACKEND =
  'eyJpdGVtcyI6WyLku6XkuIvmiqXooajpobnnm67mnInkvZnpop3vvIzkvYbpmYTms6jmsqHmnInooajmoLzmlbDmja7vvJrkvb_nlKjmnYPotYTkuqfjgIIiLCLnrKzkuozmnaHvvJrlkKsgQVNDSUkg5LiO56ym5Y-3IEEtMS9CXzIiXSwib21pdHRlZCI6MH0'
const ALL_TRUNCATED_FROM_BACKEND = 'eyJpdGVtcyI6W10sIm9taXR0ZWQiOjF9'

const EXPECTED = ['以下报表项目有余额，但附注没有表格数据：使用权资产。', '第二条：含 ASCII 与符号 A-1/B_2']

describe('readExportWarnings', () => {
  it('解出后端编码的中文提醒（夹具含 base64url 的 - 与 _）', () => {
    expect(FROM_BACKEND).toMatch(/-/)
    expect(FROM_BACKEND).toMatch(/_/)
    expect(readExportWarnings({ headers: { [NOTE_EXPORT_WARNINGS_HEADER]: FROM_BACKEND } }))
      .toEqual({ items: EXPECTED, omitted: 0 })
  })

  it('认 AxiosHeaders 的 get()', () => {
    const headers = { get: (name: string) => (name === NOTE_EXPORT_WARNINGS_HEADER ? FROM_BACKEND : undefined) }
    expect(readExportWarnings({ headers }).items).toEqual(EXPECTED)
  })

  it('全部被截掉时只剩条数', () => {
    expect(readExportWarnings({ headers: { [NOTE_EXPORT_WARNINGS_HEADER]: ALL_TRUNCATED_FROM_BACKEND } }))
      .toEqual({ items: [], omitted: 1 })
  })

  it.each([
    ['没有响应', undefined],
    ['没有头', { headers: {} }],
    ['不是 base64', { headers: { [NOTE_EXPORT_WARNINGS_HEADER]: '%%%不是编码%%%' } }],
    ['不是 JSON', { headers: { [NOTE_EXPORT_WARNINGS_HEADER]: btoa('not-json') } }],
  ])('%s 时返回空结果、不抛错', (_name, response) => {
    expect(readExportWarnings(response as any)).toEqual({ items: [], omitted: 0 })
  })
})

describe('exportWarningLines', () => {
  it('没有被截掉时原样返回', () => {
    expect(exportWarningLines({ items: ['甲'], omitted: 0 })).toEqual(['甲'])
  })

  it('被截掉的条数单独成一条，指向交付中心', () => {
    expect(exportWarningLines({ items: ['甲'], omitted: 3 })).toEqual([
      '甲', '另有 3 条提醒，完整清单请在交付中心生成附注后查看',
    ])
  })
})

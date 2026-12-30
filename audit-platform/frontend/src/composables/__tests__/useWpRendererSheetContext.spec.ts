import { describe, expect, it } from 'vitest'
import {
  PROGRAM_SHEET_ALIAS,
  resolveRenderSheet,
  resolveUniverSheetContext,
  resolveWorkpaperSheetContext,
  type SheetRenderConfig,
} from '../useWpRenderer'

function sheet(
  sheetName: string,
  sheetCode: string | null,
  componentType = 'd-form-table',
  htmlData: Record<string, unknown> = {},
  extras: Partial<SheetRenderConfig> = {},
): SheetRenderConfig {
  return {
    sheet_name: sheetName,
    sheet_code: sheetCode,
    sheet_code_reason: sheetCode ? 'embedded_code' : 'no_canonical_code',
    whole_workbook: false,
    componentType: componentType as SheetRenderConfig['componentType'],
    schema: {},
    html_data: htmlData,
    cross_refs: [],
    ...extras,
  }
}

const SHEETS = [
  sheet('底稿目录', null, 'b-index'),
  sheet('询证函控制表D0-4b', 'D0-4b', 'd-form-table', {}, {
    sheet_uid: 'uid:D0:D0-4b',
    sheet_uid_null_reason: null,
  }),
  sheet('附注披露信息（上市公司）D0-8', 'D0-8', 'd-form-table', {}, {
    sheet_uid: 'uid:D0:D0-8',
  }),
  sheet('复杂测算D0-9', 'D0-9', 'onlyoffice-sheet', { onlyoffice: true }, {
    sheet_uid: 'uid:D0:D0-9',
  }),
]

describe('render sheet 的 canonical context 纯投影', () => {
  it('deep-link、locate 和 navigate 共用同一归一化解析，并保留小写后缀 code', () => {
    expect(resolveRenderSheet(SHEETS, 'D0-4b')?.sheet_code).toBe('D0-4b')
    expect(resolveRenderSheet(SHEETS, '附注披露信息(上市公司)D0-8')?.sheet_name)
      .toBe('附注披露信息（上市公司）D0-8')
    expect(resolveRenderSheet(SHEETS, '不存在')).toBeNull()
  })

  it('程序表别名 @program ⇒ 第一张程序表页签；没有程序表 ⇒ null（调用方回退默认页签，R5）', () => {
    const withProgram = [
      sheet('底稿目录', null, 'b-index'),
      sheet('与治理层沟通程序表A10', 'A10', 'a-program-console'),
      sheet('另一张程序表', 'A10-2', 'a-program-console'),
    ]
    expect(resolveRenderSheet(withProgram, PROGRAM_SHEET_ALIAS)?.sheet_name).toBe('与治理层沟通程序表A10')
    expect(resolveRenderSheet(SHEETS, PROGRAM_SHEET_ALIAS)).toBeNull()
    expect(resolveRenderSheet(withProgram, 'program')).toBeNull()
  })

  it('循环册的程序表页按 sheet_type 认：真实 render-config 里程序表页的 componentType 是循环组件（R5）', () => {
    // 形状取自 2026-10-26 实测 GET /api/workpapers/{E1}/render-config：32 页全是 e1-monetary-fund
    const e1 = [
      sheet('底稿目录', null, 'b-index', {}, { sheet_type: 'control_panel' }),
      sheet('货币资金实质性程序表E1A', null, 'e1-monetary-fund', {}, { sheet_type: 'procedure' }),
      sheet('货币资金审定表E1-1', null, 'e1-monetary-fund', {}, { sheet_type: 'audit_sheet' }),
      sheet('货币资金实质性程序表E26A', null, 'e1-monetary-fund', {}, { sheet_type: 'procedure' }),
    ]
    expect(resolveRenderSheet(e1, PROGRAM_SHEET_ALIAS)?.sheet_name).toBe('货币资金实质性程序表E1A')
    // 后端没给 sheet_type 时按表名启发式（与后端 _infer_sheet_type_by_heuristic 同口径）
    const untyped = [sheet('底稿目录', null, 'b-index'), sheet('固定资产审计程序表H1A', null, 'h1-fixed-assets')]
    expect(resolveRenderSheet(untyped, PROGRAM_SHEET_ALIAS)?.sheet_name).toBe('固定资产审计程序表H1A')
  })

  it('HTML、OnlyOffice 外层与整册产生互斥且完整的结构化 context（含 sheetUid）', () => {
    expect(resolveWorkpaperSheetContext('wp-1', 'wp-1', SHEETS[1].sheet_name, SHEETS[1], false, 'D0'))
      .toEqual({
        sheetName: '询证函控制表D0-4b',
        sheetCode: 'D0-4b',
        sheetUid: 'uid:D0:D0-4b',
        sheetUidNullReason: null,
        host: 'html',
        wholeWorkbook: false,
      })

    expect(resolveWorkpaperSheetContext('wp-1', 'wp-1', SHEETS[3].sheet_name, SHEETS[3], false, 'D0'))
      .toEqual({
        sheetName: '复杂测算D0-9',
        sheetCode: 'D0-9',
        sheetUid: 'uid:D0:D0-9',
        sheetUidNullReason: null,
        host: 'onlyoffice',
        wholeWorkbook: false,
      })

    expect(resolveWorkpaperSheetContext('wp-1', 'wp-1', '__whole_excel__', null, true, 'D0'))
      .toEqual({
        sheetName: '__whole_excel__',
        sheetCode: null,
        sheetUid: null,
        sheetUidNullReason: 'whole_workbook',
        host: 'onlyoffice',
        wholeWorkbook: true,
      })
  })

  it('无 canonical code 时不靠显示名发明 uid', () => {
    const unnamed = sheet('客户自定义页', null)
    expect(resolveWorkpaperSheetContext('wp-1', 'wp-1', unnamed.sheet_name, unnamed, false, 'D0'))
      .toEqual({
        sheetName: '客户自定义页',
        sheetCode: null,
        sheetUid: null,
        sheetUidNullReason: 'no_canonical_code',
        host: 'html',
        wholeWorkbook: false,
      })
  })

  it('render-config 仍属于旧 wp 时拒绝产生 context，阻止跨底稿残留', () => {
    expect(resolveWorkpaperSheetContext('wp-old', 'wp-new', SHEETS[1].sheet_name, SHEETS[1], false, 'D0'))
      .toBeNull()
  })
})

describe('Univer engine id → render-config identity', () => {
  const engineSheets = [
    { id: 'engine-1', name: '询证函控制表D0-4b' },
    { id: 'engine-2', name: '附注披露信息(上市公司)D0-8' },
    { id: 'engine-custom', name: '客户自定义页' },
  ]

  it('custom nav/native tab/locate 的共同 active id 映射到 canonical uid/code', () => {
    expect(resolveUniverSheetContext(engineSheets, 'engine-2', SHEETS, 'D0')).toEqual({
      sheetName: '附注披露信息（上市公司）D0-8',
      sheetCode: 'D0-8',
      sheetUid: 'uid:D0:D0-8',
      sheetUidNullReason: null,
      host: 'univer',
      wholeWorkbook: false,
    })
  })

  it('自定义 sheet 无 canonical identity 时保留真实 engine name，不猜 code/uid；标为不在 render-config 清册', () => {
    expect(resolveUniverSheetContext(engineSheets, 'engine-custom', SHEETS, 'D0')).toEqual({
      sheetName: '客户自定义页',
      sheetCode: null,
      sheetUid: null,
      sheetUidNullReason: 'display_name_not_identity',
      host: 'univer',
      wholeWorkbook: false,
      inRenderManifest: false,
    })
    expect(resolveUniverSheetContext(engineSheets, 'missing-id', SHEETS, 'D0')).toBeNull()
  })

  it('render-config 不给页签清单（B15 这类）⇒ 每个 Univer 页签都标为清册外', () => {
    expect(resolveUniverSheetContext(engineSheets, 'engine-1', [], 'B15')?.inRenderManifest).toBe(false)
  })
})

describe('编制指引的页签身份（spec page-4xx-and-open-without-write R1.6）', () => {
  it('HTML 页面自带的虚拟页签（F1-CONF）⇒ 清册外；清册内页签不带该字段', () => {
    const virtual = sheet('函证程序F1-CONF', null, 'f1-prepayment', { virtual: true, confirmation_procedure: true })
    expect(resolveWorkpaperSheetContext('wp-1', 'wp-1', virtual.sheet_name, virtual, false, 'F1')?.inRenderManifest).toBe(false)
    expect(resolveWorkpaperSheetContext('wp-1', 'wp-1', SHEETS[1].sheet_name, SHEETS[1], false, 'D0'))
      .not.toHaveProperty('inRenderManifest')
    // 整册本来就请求整本说明，不另标
    expect(resolveWorkpaperSheetContext('wp-1', 'wp-1', '__whole_excel__', null, true, 'D0'))
      .not.toHaveProperty('inRenderManifest')
  })

  it('WorkpaperEditor 把清册外页签按整本底稿交给编制指引面板', async () => {
    const { readFileSync } = await import('node:fs')
    const { resolve } = await import('node:path')
    const src = readFileSync(resolve(__dirname, '../../views/WorkpaperEditor.vue'), 'utf-8')
    expect(src).toContain(':whole-workbook="activeSheetContext.wholeWorkbook || activeSheetContext.inRenderManifest === false"')
  })
})

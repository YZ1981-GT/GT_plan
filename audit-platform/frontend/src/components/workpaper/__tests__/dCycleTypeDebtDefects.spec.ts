/**
 * dCycleTypeDebtDefects.spec.ts — D 循环类型债清理时发现的运行时缺陷守卫（批次 B07-wp-d）
 *
 * 这些缺陷都由 vue-tsc 报出、运行时真实生效：
 * - 模板里取「普通对象里的 ref」不会自动解包 ⇒ 绑定到 ComputedRef / Ref 对象本身
 * - `@click="fn"` 会把 MouseEvent 当第一个参数传进去
 * - AI 生成返回 null（取消 / 失败）时直接覆盖已有文本
 * - 前端调用了后端 `_SUPPORTED_SECTIONS` 没登记的 AI section ⇒ 端点 400、按钮恒「AI 生成失败」
 */
import { describe, it, expect, vi } from 'vitest'
import fs from 'node:fs'
import path from 'node:path'
import { ref, effectScope, type Ref } from 'vue'
import { shallowMount } from '@vue/test-utils'
import { useD4Adjudication } from '../composables/useD4Adjudication'
import type { ChecklistResponse } from '../composables/useD4FormData'
import { D2_IMPORTABLE_SHEETS, isD2ImportableSheet } from '../composables/useD2ImportExport'
import D3TabIndex from '../d3/D3TabIndex.vue'

vi.mock('@/services/cycleDirectory', () => ({ loadCycleWorkpaperCards: vi.fn(async () => []) }))
vi.mock('vue-router', async (importOriginal) => ({
  ...(await importOriginal<typeof import('vue-router')>()),
  useRouter: () => ({ push: vi.fn() }),
}))

const WP_DIR = path.resolve(__dirname, '..')

function findRepoRoot(from: string): string {
  let dir = from
  for (let i = 0; i < 12; i++) {
    if (fs.existsSync(path.join(dir, 'backend', 'app', 'routers', 'wp_render_strategies', '_d1_ai_generate.py'))) return dir
    const parent = path.dirname(dir)
    if (parent === dir) break
    dir = parent
  }
  throw new Error(`未能定位仓库根（从 ${from}）`)
}
const REPO_ROOT = findRepoRoot(__dirname)

function readWp(rel: string): string {
  return fs.readFileSync(path.join(WP_DIR, rel), 'utf-8')
}

function readBackendAi(file: string): string {
  return fs.readFileSync(path.join(REPO_ROOT, 'backend', 'app', 'routers', 'wp_render_strategies', file), 'utf-8')
}

/** 取后端 `_SUPPORTED_SECTIONS = { ... }` 里的全部字符串字面量 */
function supportedSections(py: string): Set<string> {
  const m = /_SUPPORTED_SECTIONS\s*=\s*\{([\s\S]*?)\n\}/.exec(py)
  expect(m, '未解析出 _SUPPORTED_SECTIONS').toBeTruthy()
  return new Set([...m![1].matchAll(/"([^"]+)"/g)].map((x) => x[1]))
}

/** 取后端 `_SECTION_PROMPTS` 块 */
function promptsBlock(py: string): string {
  const start = py.indexOf('_SECTION_PROMPTS')
  expect(start, '未找到 _SECTION_PROMPTS').toBeGreaterThan(-1)
  const end = py.indexOf('\n}\n', start)
  return py.slice(start, end)
}

/** 从源码里截一个顶层函数体（到下一个行首 `}`） */
function functionBody(src: string, signature: string): string {
  const start = src.indexOf(signature)
  expect(start, `未找到 ${signature}`).toBeGreaterThan(-1)
  const end = src.indexOf('\n}\n', start)
  return src.slice(start, end)
}

// ═══════════════════════════════════════════════════════════════════════════
// 1. AI section 必须在后端登记（门 + prompt），否则 400 被 catch 吞成「AI 生成失败」
// ═══════════════════════════════════════════════════════════════════════════

const AI_CALLS: Array<{ component: string; backend: string; section: string }> = [
  { component: 'd1/D1TabWriteoffCheck.vue', backend: '_d1_ai_generate.py', section: 'writeoff-audit-procedures' },
  { component: 'd2/D2TabAnalysis.vue', backend: '_d2_ai_generate.py', section: 'analysis-process' },
  { component: 'd2/D2TabVoucherCheck.vue', backend: '_d2_ai_generate.py', section: 'vc-conclusion' },
  { component: 'd5/D5TabVoucherCheck.vue', backend: '_d5_ai_generate.py', section: 'detail-conclusion' },
  { component: 'd6/D6TabRelatedParty.vue', backend: '_d6_ai_generate.py', section: 'related-party-fairvalue' },
  { component: 'd7/D7TabRelatedParty.vue', backend: '_d7_ai_generate.py', section: 'related-party-fairvalue' },
]

describe('D 循环 AI 按钮调用的 section 已在后端登记', () => {
  it.each(AI_CALLS)('$component → $section', ({ component, backend, section }) => {
    // 按钮确实在调这个 section（防止守卫与真实调用点脱节）
    expect(readWp(component)).toMatch(new RegExp(`generateAndConfirm\\(\\s*'${section}'`))
    const py = readBackendAi(backend)
    expect(supportedSections(py).has(section), `${backend} 的 _SUPPORTED_SECTIONS 缺 ${section}`).toBe(true)
    expect(promptsBlock(py), `${backend} 的 _SECTION_PROMPTS 缺 ${section}`).toMatch(new RegExp(`"${section}":\\s*[("]`))
  })
})

function vueFilesUnder(rel: string): string[] {
  const out: string[] = []
  const walk = (dir: string) => {
    for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
      const p = path.join(dir, e.name)
      if (e.isDirectory()) walk(p)
      else if (e.name.endsWith('.vue')) out.push(p)
    }
  }
  walk(path.join(WP_DIR, rel))
  return out
}

const D_CYCLES = ['d1', 'd2', 'd3', 'd4', 'd5', 'd6', 'd7'] as const

describe('d1~d7 全部 AI 调用点与联合类型都在后端登记', () => {
  it.each(D_CYCLES)('%s', (cyc) => {
    const py = readBackendAi(`_${cyc}_ai_generate.py`)
    const supported = supportedSections(py)
    const prompts = promptsBlock(py)
    const calls: Array<{ file: string; section: string }> = []
    for (const f of vueFilesUnder(cyc)) {
      const src = fs.readFileSync(f, 'utf-8')
      const found = [
        // 经 use{X}AiGenerate 的 generateAndConfirm('x', …)
        ...src.matchAll(/generateAndConfirm\(\s*'([\w-]+)'/g),
        // 直接 http.post(`…/dN/ai-generate`, { section: 'x', … })（D4 用法）
        ...src.matchAll(new RegExp(`/${cyc}/ai-generate\`,\\s*\\{\\s*section:\\s*'([\\w-]+)'`, 'g')),
      ]
      for (const m of found) calls.push({ file: path.relative(WP_DIR, f), section: m[1] })
    }
    expect(calls.length, `${cyc} 没扫到任何 AI 调用（扫描式样失效）`).toBeGreaterThan(0)
    const bad = calls
      .filter((c) => !supported.has(c.section) || !new RegExp(`"${c.section}":\\s*[("]`).test(prompts))
      .map((c) => `${c.file} → ${c.section}`)
    expect(bad, `${cyc} 有调用未在后端 _SUPPORTED_SECTIONS / _SECTION_PROMPTS 登记`).toEqual([])

    const composable = path.join(WP_DIR, 'composables', `use${cyc.toUpperCase()}AiGenerate.ts`)
    if (fs.existsSync(composable)) {
      const ts = fs.readFileSync(composable, 'utf-8').replace(/\r\n/g, '\n')
      const um = new RegExp(`export type ${cyc.toUpperCase()}AiSection\\s*=([\\s\\S]*?)\\n\\n`).exec(ts)
      expect(um, `未解析出 ${cyc.toUpperCase()}AiSection`).toBeTruthy()
      const union = [...um![1].replace(/\/\/.*$/gm, '').matchAll(/'([^']+)'/g)].map((x) => x[1])
      expect(union.filter((s) => !supported.has(s)), `${cyc.toUpperCase()}AiSection 含后端未登记的 section`).toEqual([])
    }
  })
})

// ═══════════════════════════════════════════════════════════════════════════
// 2. 模板绑定缺陷（源码守卫）
// ═══════════════════════════════════════════════════════════════════════════

describe('模板绑定', () => {
  it('D1-8 表格 max-height 取 tableMaxHeight.value（不是 ComputedRef 本身）', () => {
    const src = readWp('d1/D1TabEndorsementDetail.vue')
    expect(src).toContain(':max-height="tableLayoutFor(cfg.key).tableMaxHeight.value"')
    expect(src).not.toMatch(/tableMaxHeight"/)
  })

  it('D7-7 导入按钮 disabled 取 importing.value（Ref 对象恒为真 ⇒ 按钮永远禁用）', () => {
    const src = readWp('d7/D7TabVoucherCheck.vue')
    expect(src).toContain(':disabled="periodImport.importing.value"')
    expect(src).toContain(':disabled="postImport.importing.value"')
    expect(src).not.toMatch(/Import\.importing"/)
  })

  it('D3-3 推送至 A13 传选中行号（原 @click="pushToA13" 传入 MouseEvent ⇒ rowIds.includes 抛错）', () => {
    const src = readWp('d3/D3TabAdjustment.vue')
    expect(src).toContain('@click="pushToA13(selectedRowIds)"')
    expect(src).not.toMatch(/@click="pushToA13"/)
  })

  it('D4-1 产品名称输入走 renameRow（updateCell 写的 label 字段无人读取，改名会丢）', () => {
    const src = readWp('d4/core/D4TabAdjudication.vue')
    expect(src).toContain('@change="(val: string) => renameRow(row.rowKey, val)"')
    expect(src).not.toMatch(/updateCell\(row\.rowKey,\s*'label'/)
  })

  it('D2 宿主导入导出只把清单内的 sheet 交给 composable', () => {
    const src = readWp('GtD2AccountsReceivable.vue')
    expect(src).toMatch(/isD2ImportableSheet\(currentSheet\.value\) \? currentSheet\.value : null/)
    expect(src).toMatch(/useD2TabImportExport\([\s\S]*?importableSheet,\s*\)/)
  })
})

// ═══════════════════════════════════════════════════════════════════════════
// 3. D2-1 AI 取消 / 失败不覆盖已有文本
// ═══════════════════════════════════════════════════════════════════════════

describe('D2-1 审计说明 / 结论 AI 生成', () => {
  it('返回 null 时先返回，不写空值', () => {
    const body = functionBody(readWp('d2/D2TabAdjudication.vue'), 'async function onAiNote(')
    const guard = body.indexOf('if (!content) return')
    expect(guard, '缺少 null 守卫').toBeGreaterThan(-1)
    expect(guard).toBeLessThan(body.indexOf('auditNote.value = content'))
    expect(guard).toBeLessThan(body.indexOf('auditConclusion.value = content'))
  })
})

// ═══════════════════════════════════════════════════════════════════════════
// 4. D2 导入导出清单与后端一致
// ═══════════════════════════════════════════════════════════════════════════

describe('isD2ImportableSheet', () => {
  it('D2-1~D2-13 可导入导出，目录 / 程序表 / 附注 / 截止测试不可', () => {
    for (const s of D2_IMPORTABLE_SHEETS) expect(isD2ImportableSheet(s)).toBe(true)
    for (const s of ['D2', 'D2A', '目录', '附注上市', '附注国企', '截止测试', '', null, undefined]) {
      expect(isD2ImportableSheet(s), String(s)).toBe(false)
    }
  })

  it('清单与后端 _d2_import_export.VALID_SHEETS 的 D2-x 部分一致', () => {
    const py = readBackendAi('_d2_import_export.py')
    const m = /VALID_SHEETS\s*=\s*frozenset\(\{([\s\S]*?)\}\)/.exec(py)
    expect(m, '未解析出 VALID_SHEETS').toBeTruthy()
    const backend = [...m![1].matchAll(/'(D2-\d+)'/g)].map((x) => x[1]).sort()
    expect([...D2_IMPORTABLE_SHEETS].sort()).toEqual(backend)
  })
})

// ═══════════════════════════════════════════════════════════════════════════
// 5. D4-1 手工产品行改名
// ═══════════════════════════════════════════════════════════════════════════

describe('D4-1 手工产品行 renameRow', () => {
  function buildResponses(): Ref<Map<string, ChecklistResponse>> {
    const map = new Map<string, ChecklistResponse>()
    map.set('D4-1-rows', {
      item_id: 'D4-1-rows', conclusion: null,
      remark: JSON.stringify([{ rowId: 'm1', label: '主营A', source: 'manual', accountCode: '6001' }]),
    })
    return ref(map)
  }

  it('改名后审定表行与行清单都带新名称', () => {
    const allResponses = buildResponses()
    const scope = effectScope()
    const api = scope.run(() => useD4Adjudication({
      wpId: ref('wp-d4'),
      projectId: ref('proj-d4'),
      allResponses,
      isReadonly: ref(false),
    }))!
    try {
      expect(api.renameRow('m1', '主营B')).toBe(true)
      const row = api.sections.value
        .find((s) => s.sectionKey === 'main-revenue')!.rows.find((r) => r.rowKey === 'm1')
      expect(row?.label).toBe('主营B')
      const stored = JSON.parse(allResponses.value.get('D4-1-rows')!.remark!)
      expect(stored.find((r: { rowId: string }) => r.rowId === 'm1').label).toBe('主营B')
    } finally {
      scope.stop()
    }
  })
})

// ═══════════════════════════════════════════════════════════════════════════
// 6. D3 目录页适用准则按数组处理
// ═══════════════════════════════════════════════════════════════════════════

describe('D3TabIndex applicableStandards', () => {
  // el-table 桩把行的「索引号 / 是否适用」渲染成属性，直接从 DOM 读判定结果
  const stubs = {
    'el-table': {
      props: ['data'],
      template: '<div><span v-for="r in data" :key="r.code" class="row" :data-code="r.code" :data-applicable="String(r.applicable)" /></div>',
    },
    'el-table-column': { template: '<div></div>' },
    'el-progress': { template: '<div></div>' },
    'el-tag': { template: '<span><slot /></span>' },
    'el-button': { template: '<button><slot /></button>' },
  }

  function applicableOf(standards: string[] | undefined): Record<string, string | undefined> {
    const wrapper = shallowMount(D3TabIndex, {
      props: { wpId: 'wp-d3', projectId: 'proj-1', allResponses: new Map(), isReadonly: false, applicableStandards: standards },
      global: { provide: { jumpToSection: () => {} }, stubs },
    })
    const out: Record<string, string | undefined> = {}
    for (const el of wrapper.findAll('.row')) out[el.attributes('data-code') ?? ''] = el.attributes('data-applicable')
    wrapper.unmount()
    return out
  }

  it('国企项目：附注国企适用、附注上市不适用（宿主传的是 normalizeApplicableStandards 数组）', () => {
    const r = applicableOf(['soe_standalone', 'soe', 'standalone'])
    expect(r['附注国企']).toBe('true')
    expect(r['附注上市']).toBe('false')
  })

  it('上市项目：附注上市适用、附注国企不适用', () => {
    const r = applicableOf(['listed_standalone', 'listed', 'standalone'])
    expect(r['附注上市']).toBe('true')
    expect(r['附注国企']).toBe('false')
  })

  it('未取到适用准则（空数组 / 未传）两版都显示', () => {
    for (const s of [[], undefined]) {
      const r = applicableOf(s)
      expect(r['附注上市']).toBe('true')
      expect(r['附注国企']).toBe('true')
    }
  })
})

/**
 * 勾稽上报「审计检查」面板：打开不写库（spec page-4xx-and-open-without-write R2）。
 *
 * `POST audit-checks/report` 会写服务端 `parsed_data.audit_checks` 缓存。G11 宿主与 K11 审定表原先挂载即上报，
 * 监听勾稽结果的 watch 在加载完成时也会触发（和平药房实测打开 G11 / K11 即写）。现在只在本页有过用户写入后才上报。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { parse as parseSfc } from '@vue/compiler-sfc'
import ts from 'typescript'

const h = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }))
vi.mock('@/utils/http', () => ({ default: { get: h.get, post: h.post, put: h.put } }))
vi.mock('@/services/apiProxy', () => ({ api: { get: h.get, post: h.post, put: h.put } }))
vi.mock('@/composables/useAuditContext', () => ({ useAuditContext: () => ({ year: { value: 2025 }, projectId: { value: 'p1' } }) }))
vi.mock('vue-router', () => ({
  useRouter: () => ({ push: vi.fn(() => Promise.resolve()) }),
  useRoute: () => ({ params: {}, query: {}, path: '/', name: 'wp' }),
}))
vi.mock('element-plus', async () => ({
  ...(await vi.importActual<Record<string, unknown>>('element-plus')),
  ElMessage: Object.assign(vi.fn(), { success: vi.fn(), warning: vi.fn(), error: vi.fn(), info: vi.fn() }),
}))

import K11TabAdjudication from '../k11/core/K11TabAdjudication.vue'

const REPORT = /\/audit-checks\/report$/
const reports = () => h.post.mock.calls.filter(([url]) => REPORT.test(String(url)))

const STUBS = {
  'el-input': {
    props: ['modelValue', 'type'],
    emits: ['update:modelValue', 'blur'],
    template: '<textarea v-if="type === \'textarea\'" class="stub-textarea" :value="modelValue" '
      + '@input="$emit(\'update:modelValue\', $event.target.value)" @blur="$emit(\'blur\')" /><span v-else />',
  },
  'el-card': { template: '<div><slot name="header" /><slot /></div>' },
  'el-table': true, 'el-table-column': true, 'el-alert': true, 'el-button': true, 'el-tag': true, 'el-tooltip': true,
  'el-icon': true, WpAmountInput: true, GtIndexChip: true, GtReviewTrigger: true, AdjudicationBringInDialog: true,
}

describe('K11 审定表：打开 / 加载不上报勾稽，用户写入后才上报', () => {
  beforeEach(() => {
    for (const fn of Object.values(h)) fn.mockReset()
    h.get.mockResolvedValue([])
    h.post.mockResolvedValue({})
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  })
  afterEach(() => {
    vi.clearAllTimers()
    vi.useRealTimers()
  })

  it('挂载 + 宿主加载出试算表数：0 次上报；保存审计说明后，勾稽再变化才上报', async () => {
    const w = mount(K11TabAdjudication as any, {
      props: {
        wpId: 'wp-k11', projectId: 'p1', allResponses: new Map(), isReadonly: false,
        tbData: { unadjusted6701: 0, audited6701: 0 },
      },
      global: { stubs: STUBS },
    })
    await flushPromises()
    // 宿主加载完成：试算表数到位 ⇒ 勾稽结果变化、watch 触发
    await w.setProps({ tbData: { unadjusted6701: 500, audited6701: 500 } })
    await flushPromises()
    vi.advanceTimersByTime(3000)
    await flushPromises()
    expect(reports(), '打开 / 加载即上报').toEqual([])

    const note = w.find('textarea.stub-textarea')
    expect(note.exists(), '找不到审计说明输入框').toBe(true)
    await note.setValue('用户写的说明')
    await note.trigger('blur')
    expect(w.emitted('save')?.length ?? 0, '审计说明未保存').toBeGreaterThan(0)
    await w.setProps({ tbData: { unadjusted6701: 600, audited6701: 600 } })
    await flushPromises()
    vi.advanceTimersByTime(1500)
    await flushPromises()
    expect(reports().length).toBeGreaterThan(0)
    w.unmount()
  })
})

// ── G11 宿主：结构断言（宿主依赖同步桥 / 入口就绪度，完整挂载代价大） ──────────────

function scriptOf(file: string): ts.SourceFile {
  const src = readFileSync(file, 'utf-8')
  const d = parseSfc(src, { filename: file }).descriptor
  const code = [d.script?.content, d.scriptSetup?.content].filter(Boolean).join('\n')
  return ts.createSourceFile(file, code, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
}

function fnBody(sf: ts.SourceFile, name: string): string {
  let out = ''
  const visit = (n: ts.Node): void => {
    if (ts.isFunctionDeclaration(n) && n.name?.text === name && n.body) out = n.body.getText(sf)
    ts.forEachChild(n, visit)
  }
  visit(sf)
  return out
}

function onMountedBodies(sf: ts.SourceFile): string[] {
  const out: string[] = []
  const visit = (n: ts.Node): void => {
    if (ts.isCallExpression(n) && ts.isIdentifier(n.expression) && n.expression.text === 'onMounted') {
      out.push(n.arguments.map((a) => a.getText(sf)).join(','))
    }
    ts.forEachChild(n, visit)
  }
  visit(sf)
  return out
}

describe('G11 宿主：勾稽上报只在用户写入后', () => {
  const file = resolve(__dirname, '../GtG11InvestmentIncome.vue')
  const sf = scriptOf(file)
  const tpl = parseSfc(readFileSync(file, 'utf-8'), { filename: file }).descriptor.template?.content ?? ''

  it('上报前置条件含「用户写过」', () => {
    expect(fnBody(sf, 'scheduleAuditCheckReport')).toMatch(/if \(isReadonly\.value \|\| !userWrote\) return/)
  })

  it('保存入口与导入回调记用户写入', () => {
    expect(fnBody(sf, 'onDebouncedSave')).toMatch(/userWrote = true/)
    expect(fnBody(sf, 'onImported')).toMatch(/userWrote = true[\s\S]*reloadAll\(\)/)
    expect(tpl).not.toMatch(/@imported="reloadAll"/)
    expect((tpl.match(/@imported="onImported"/g) ?? []).length).toBeGreaterThanOrEqual(7)
  })

  it('挂载不直接上报', () => {
    for (const body of onMountedBodies(sf)) expect(body).not.toContain('scheduleAuditCheckReport')
  })
})

/**
 * C 类一键裁剪弹窗流程（spec c-class-one-click-trim R2.4~R2.7、R3.4、R3.5）。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import type { CClassTrimPlan, CClassTrimPreview } from '@/services/cClassTrimApi'

const mocks = vi.hoisted(() => ({
  fetchPlan: vi.fn(), preview: vi.fn(), apply: vi.fn(), confirm: vi.fn(),
  success: vi.fn(), warning: vi.fn(), info: vi.fn(), error: vi.fn(),
}))
vi.mock('@/services/apiProxy', () => ({ api: { get: vi.fn(), post: vi.fn() } }))
vi.mock('@/services/cClassTrimApi', async () => {
  const actual = await vi.importActual<any>('@/services/cClassTrimApi')
  return { ...actual, fetchCClassTrimPlan: mocks.fetchPlan, previewCClassTrim: mocks.preview, applyCClassTrim: mocks.apply }
})
vi.mock('element-plus', async () => {
  const actual = await vi.importActual<any>('element-plus')
  return {
    ...actual,
    ElMessage: { success: mocks.success, warning: mocks.warning, info: mocks.info, error: mocks.error },
    ElMessageBox: { ...actual.ElMessageBox, confirm: mocks.confirm },
  }
})

import CClassTrimDialog from '../CClassTrimDialog.vue'

const sheet = (key: string, over: Record<string, unknown> = {}) => ({
  key, names: [`表${key}`], category: 'trim', category_label: '分析', note: '', default_trim: true,
  trimmed: false, recorded: false, locked: false, lock_reason: null, owner_row: null, group: [], ...over,
})

function makePlan(over: Partial<CClassTrimPlan['classification']> = {}, applied = 0): CClassTrimPlan {
  return {
    classification: { category: 'C', category_code: 'C', defaulted: false, eligible: true,
      message: '项目为 C 类（一般审计业务）', parent_warning: null, ...over },
    profile_version: 'v1', default_reason: '默认理由', categories: {},
    applied: { count: applied, sheet_count: applied, program_row_count: 0, last_applied_at: null, c_class_rows: [] },
    cycles: [
      { code: 'D', accounts: [{ code: 'D4', name: '营业收入', program_rows: [], sheets: [
        sheet('D4-1', { category: 'audited', default_trim: false, locked: true, lock_reason: '固定保留' }),
        sheet('D4-6', { category: 'detail', default_trim: false }),
        sheet('D4-22A', { category: 'subprogram', locked: true, lock_reason: '随组处理', group: ['D4-22', 'D4-23'] }),
        sheet('D4-22'), sheet('D4-23'),
        sheet('D4-9', { locked: true, trimmed: true, lock_reason: '已在程序裁剪页随程序行 D4-9 裁剪：无业务' }),
      ] }] },
      { code: 'K', accounts: [{ code: 'K8', name: '管理费用', sheets: [], program_rows: [
        { key: 'K8A#6', table: 'K8A', seq: 6, content: 'IPO 专项', note: '', default_trim: true, trimmed: false,
          recorded: false, locked: false, lock_reason: null },
      ] }] },
    ],
  } as CClassTrimPlan
}

function makePreview(over: Partial<CClassTrimPreview> = {}): CClassTrimPreview {
  return {
    plan_digest: 'digest-1', sheets_to_trim: ['D4-22', 'D4-23'], sheets_to_restore: [], program_rows_to_trim: ['K8A#6'],
    program_rows_to_restore: [], rows_to_trim: [], rows_to_restore: [], unchanged: false, preview_id: 'pv-1',
    recycle_preview: { to_recycle: [], substantive: [], to_restore: [], to_reopen_tasks: 0 }, ...over,
  }
}

const RESULT = { sheets_trimmed: 2, sheets_restored: 0, program_rows_trimmed: 1, program_rows_restored: 0,
  rows_trimmed: [], rows_restored: [], recycled_codes: [], restored_codes: [], active_count: 3 }
const DEFAULT_KEYS = ['D4-22', 'D4-23', 'K8A#6']
const live: VueWrapper[] = []

async function open(plan: CClassTrimPlan = makePlan()) {
  mocks.fetchPlan.mockResolvedValue(plan)
  const w = mount(CClassTrimDialog, {
    props: { modelValue: true, projectId: 'p1' },
    global: { plugins: [ElementPlus] },
    attachTo: document.body,
  })
  live.push(w)
  await flushPromises()
  return w
}

// 弹窗 append-to-body：内容传送到 document.body，不在 wrapper.element 里
const $ = (selector: string) => document.body.querySelector<HTMLElement>(selector)
const bodyText = () => document.body.textContent ?? ''
const disabled = (testId: string) => $(`[data-testid="${testId}"]`)!.hasAttribute('disabled')

const click = async (_w: VueWrapper, testId: string) => {
  $(`[data-testid="${testId}"]`)!.click()
  await flushPromises()
}

function toggle(w: VueWrapper, key: string, on: boolean) {
  const sw = w.findAllComponents({ name: 'ElSwitch' }).find((c) => c.attributes('data-testid') === `cct-switch-${key}`)
  sw!.vm.$emit('update:modelValue', on)
}

beforeEach(() => {
  for (const m of Object.values(mocks)) m.mockReset()
  mocks.confirm.mockResolvedValue('confirm')
})
afterEach(() => {
  while (live.length) live.pop()!.unmount()
  document.body.innerHTML = ''
})

describe('CClassTrimDialog', () => {
  it('打开即读取清单：分类说明、科目计数（执行后结果）', async () => {
    const w = await open()
    expect(mocks.fetchPlan).toHaveBeenCalledWith('p1')
    expect(bodyText()).toContain('项目为 C 类（一般审计业务）')
    expect($('[data-testid="cct-parent-warning"]')).toBeNull()
    expect($('[data-testid="cct-account-D4"]')!.textContent).toContain('裁 4 / 共 6')
    expect(bodyText()).toContain('已在程序裁剪页随程序行 D4-9 裁剪')
    expect(w.emitted('update:modelValue')).toBeUndefined()
  })

  it('预览 → 确认 → 执行：提交排序后的勾选、摘要、凭证与请求号，成功后关闭', async () => {
    mocks.preview.mockResolvedValue(makePreview())
    mocks.apply.mockResolvedValue(RESULT)
    const w = await open()
    await click(w, 'cct-apply')
    expect(mocks.preview).toHaveBeenCalledWith('p1', { trim_keys: DEFAULT_KEYS, reason: '默认理由' })
    expect(mocks.confirm).toHaveBeenCalledTimes(1)
    expect(mocks.confirm.mock.calls[0][1]).toBe('确认 C 类一键裁剪')
    const body = mocks.apply.mock.calls[0][1]
    expect(body).toMatchObject({ trim_keys: DEFAULT_KEYS, reason: '默认理由', plan_digest: 'digest-1', preview_id: 'pv-1',
      confirm_substantive_recycle: false })
    expect(typeof body.request_id).toBe('string')
    expect(body.request_id.length).toBeGreaterThan(8)
    expect(mocks.success).toHaveBeenCalledWith(expect.stringContaining('C 类裁剪已完成'))
    expect(w.emitted('applied')?.[0]).toEqual([RESULT])
    expect(w.emitted('update:modelValue')?.at(-1)).toEqual([false])
  })

  it('逐张改勾选后提交改过的集合；数据已变化（409）时提示并重读清单、保留勾选', async () => {
    mocks.preview.mockResolvedValue(makePreview())
    mocks.apply.mockRejectedValueOnce({ response: { status: 409, data: { detail: {
      error: 'c_class_plan_changed', message: '勾选或项目数据已变化，请重新预览' } } } })
    const w = await open()
    toggle(w, 'D4-6', true)
    toggle(w, 'D4-23', false)
    await flushPromises()
    expect($('[data-testid="cct-account-D4"]')!.textContent).toContain('裁 3 / 共 6')
    await click(w, 'cct-apply')
    expect(mocks.preview).toHaveBeenLastCalledWith('p1', { trim_keys: ['D4-22', 'D4-6', 'K8A#6'], reason: '默认理由' })
    expect(mocks.warning).toHaveBeenCalledWith('勾选或项目数据已变化，请重新预览')
    expect(mocks.fetchPlan).toHaveBeenCalledTimes(2)
    expect(w.emitted('applied')).toBeUndefined()
    expect(w.emitted('update:modelValue')).toBeUndefined()
    await click(w, 'cct-apply')
    expect(mocks.preview).toHaveBeenLastCalledWith('p1', { trim_keys: ['D4-22', 'D4-6', 'K8A#6'], reason: '默认理由' })
  })

  it('有编制内容的底稿要二次确认，确认后带 confirm_substantive_recycle', async () => {
    mocks.preview.mockResolvedValue(makePreview({ recycle_preview: {
      to_recycle: ['D4-22'], substantive: [{ wp_code: 'D4-22', substantive_reasons: ['已填写数据'] }], to_restore: [] } }))
    mocks.apply.mockResolvedValue(RESULT)
    const w = await open()
    await click(w, 'cct-apply')
    expect(mocks.confirm).toHaveBeenCalledTimes(2)
    expect(mocks.apply.mock.calls[0][1].confirm_substantive_recycle).toBe(true)
  })

  it('确认框取消不执行；预览无变化只提示', async () => {
    mocks.preview.mockResolvedValue(makePreview())
    mocks.confirm.mockRejectedValueOnce('cancel')
    const w = await open()
    await click(w, 'cct-apply')
    expect(mocks.apply).not.toHaveBeenCalled()
    mocks.preview.mockResolvedValue(makePreview({ unchanged: true }))
    await click(w, 'cct-apply')
    expect(mocks.info).toHaveBeenCalledWith('与当前状态一致，没有需要变更的表或程序行')
    expect(mocks.confirm).toHaveBeenCalledTimes(1)
    expect(mocks.apply).not.toHaveBeenCalled()
  })

  it('A / B 类不能执行裁剪但可以撤销；撤销提交空勾选与空理由', async () => {
    mocks.preview.mockResolvedValue(makePreview({ sheets_to_trim: [], program_rows_to_trim: [], sheets_to_restore: ['D4-22'] }))
    mocks.apply.mockResolvedValue({ ...RESULT, sheets_trimmed: 0, program_rows_trimmed: 0, sheets_restored: 1 })
    const w = await open(makePlan({ category: 'A', category_code: 'A1', defaulted: false, eligible: false,
      message: '项目质控业务分类为 A1 类，不适用 C 类一键裁剪' }, 1))
    expect(disabled('cct-apply')).toBe(true)
    expect(bodyText()).toContain('不适用 C 类一键裁剪')
    await click(w, 'cct-revert')
    expect(mocks.preview).toHaveBeenCalledWith('p1', { trim_keys: [], reason: '' })
    expect(mocks.confirm.mock.calls[0][1]).toBe('确认撤销 C 类裁剪')
    expect(mocks.apply.mock.calls[0][1]).toMatchObject({ trim_keys: [], reason: '' })
  })

  it('未填业务分类不能执行裁剪，已执行的仍可撤销', async () => {
    const w = await open(makePlan({ category_code: null, defaulted: true, eligible: false,
      message: '项目未填写质控业务分类，请先在项目信息里填写 A / B / C 分类，再执行 C 类一键裁剪（撤销不受影响）' }, 1))
    expect(disabled('cct-apply')).toBe(true)
    expect(disabled('cct-revert')).toBe(false)
    expect(bodyText()).toContain('未填写质控业务分类')
    expect(w.findAllComponents({ name: 'ElAlert' })[0].props('type')).toBe('error')
  })

  it('上级合并项目为 A 类时显示提醒，不影响执行', async () => {
    await open(makePlan({ parent_warning: '上级合并项目「集团」为A 类、上市公司年审：请确认集团审计指令' }))
    expect($('[data-testid="cct-parent-warning"]')!.textContent).toContain('集团审计指令')
    expect(disabled('cct-apply')).toBe(false)
  })

  it('按项目数据的建议：列出建议保留却已裁的表，点「按建议恢复」后不再裁；说明与全为 0 的科目', async () => {
    const plan = makePlan({}, 2)
    const d4 = plan.cycles[0].accounts[0]
    d4.all_zero = true
    const d422 = d4.sheets.find((s) => s.key === 'D4-22')!
    Object.assign(d422, { keep_hint: '短期借款有余额：利息测算建议保留', recorded: true, trimmed: true })
    plan.hints = { available: true, notes: ['项目未录入整体重要性'] }
    const w = await open(plan)
    expect($('[data-testid="cct-hint-alert"]')!.textContent).toContain('D4-22 表D4-22：短期借款有余额')
    expect($('[data-testid="cct-keep-hint-D4-22"]')!.textContent).toContain('建议保留：短期借款有余额')
    expect($('[data-testid="cct-hint-note"]')!.textContent).toContain('项目未录入整体重要性')
    expect($('[data-testid="cct-all-zero"]')!.textContent).toContain('D4 营业收入')
    expect($('[data-testid="cct-account-D4"]')!.textContent).toContain('全为 0')
    await click(w, 'cct-hint-restore')
    expect($('[data-testid="cct-hint-alert"]')).toBeNull()
    expect($('[data-testid="cct-changes"]')!.textContent).toContain('恢复 1 项')
  })

  it('没有执行过时撤销不可点；理由清空后执行不可点', async () => {
    await open()
    expect(disabled('cct-revert')).toBe(true)
    expect(disabled('cct-apply')).toBe(false)
    const reason = $('textarea[data-testid="cct-reason"]') as HTMLTextAreaElement
    reason.value = '   '
    reason.dispatchEvent(new Event('input'))
    await flushPromises()
    expect(disabled('cct-apply')).toBe(true)
  })

  it('搜索过滤左栏科目并切到命中的科目；改过默认的科目标「已改」', async () => {
    const w = await open()
    expect($('[data-testid="cct-account-D4"]')!.textContent).not.toContain('已改')
    toggle(w, 'D4-6', true)
    await flushPromises()
    expect($('[data-testid="cct-account-D4"]')!.textContent).toContain('已改')
    const input = $('input[data-testid="cct-search"]') as HTMLInputElement
    input.value = '管理费用'
    input.dispatchEvent(new Event('input'))
    await flushPromises()
    expect($('[data-testid="cct-account-D4"]')).toBeNull()
    expect($('[data-testid="cct-account-K8"]')!.classList.contains('is-active')).toBe(true)
  })

  it('有科目生成了底稿：默认只看这些科目并说明其余科目同样执行；取消勾选列出全部', async () => {
    const plan = makePlan()
    plan.cycles[1].accounts[0].generated = true // 只有 K8 生成了底稿
    mocks.preview.mockResolvedValue(makePreview())
    mocks.apply.mockResolvedValue(RESULT)
    const w = await open(plan)
    expect($('[data-testid="cct-only-generated"]')!.textContent).toContain('只看已生成底稿的科目（1）')
    expect($('[data-testid="cct-account-D4"]')).toBeNull()
    expect($('[data-testid="cct-account-K8"]')!.classList.contains('is-active')).toBe(true)
    expect($('[data-testid="cct-hidden-accounts"]')!.textContent).toContain('另有 1 个科目未生成底稿')
    await click(w, 'cct-apply') // 隐藏的科目照样按勾选提交
    expect(mocks.preview).toHaveBeenCalledWith('p1', { trim_keys: DEFAULT_KEYS, reason: '默认理由' })
    w.findComponent({ name: 'ElCheckbox' }).vm.$emit('update:modelValue', false)
    await flushPromises()
    expect($('[data-testid="cct-account-D4"]')).not.toBeNull()
    expect($('[data-testid="cct-hidden-accounts"]')).toBeNull()
  })

  it('没有科目生成底稿：不显示「只看已生成底稿」，列出全部科目', async () => {
    await open()
    expect($('[data-testid="cct-only-generated"]')).toBeNull()
    expect($('[data-testid="cct-account-D4"]')).not.toBeNull()
    expect($('[data-testid="cct-account-K8"]')).not.toBeNull()
  })

  it('清单读取失败显示后端说明', async () => {
    mocks.fetchPlan.mockRejectedValue({ response: { status: 503, data: { detail: {
      error: 'c_class_profile_unavailable', message: 'C 类裁剪清单读取失败：文件损坏' } } } })
    live.push(mount(CClassTrimDialog, {
      props: { modelValue: true, projectId: 'p1' },
      global: { plugins: [ElementPlus] },
      attachTo: document.body,
    }))
    await flushPromises()
    expect(bodyText()).toContain('C 类裁剪清单读取失败：文件损坏')
  })
})

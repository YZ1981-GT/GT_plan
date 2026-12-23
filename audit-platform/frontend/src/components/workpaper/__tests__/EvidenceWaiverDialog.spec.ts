/**
 * 证据放行弹窗（spec attachment-evidence-policy-closure 任务 4，需求 R3）
 *
 * 放行方式必选；理由去掉首尾空白后至少 10 字才能提交并显示字数提示；提交调放行端点（体带底稿、证据类型、
 * 方式、理由），成功 emit waived 并关闭；失败显示后端中文原因、弹窗不关；重新打开从空表单开始。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'

const state = vi.hoisted(() => ({ post: vi.fn(), success: vi.fn(), error: vi.fn(), handleApiError: vi.fn() }))
vi.mock('@/services/apiProxy', () => ({ api: { post: state.post } }))
vi.mock('@/utils/errorHandler', () => ({ handleApiError: state.handleApiError }))
vi.mock('element-plus', async () => {
  const actual = await vi.importActual<any>('element-plus')
  return { ...actual, ElMessage: { success: state.success, error: state.error } }
})

import ElementPlus from 'element-plus'
import EvidenceWaiverDialog from '../EvidenceWaiverDialog.vue'

// 弹窗挂在 body 上：一例断言失败没走到 unmount 时，残留弹窗会被下一例先找到 ⇒ 每例后统一清理
const mounted: VueWrapper[] = []
afterEach(() => {
  mounted.splice(0).forEach((w) => w.unmount())
  document.body.innerHTML = ''
})
beforeEach(() => {
  vi.clearAllMocks()
})

const PROPS = {
  modelValue: true, projectId: 'p-1', wpId: 'wp-1', evidenceType: 'stocktake', label: '存货盘点记录', requirementKey: 'F2',
}

async function mountDialog(props: Record<string, unknown> = {}) {
  const wrapper = mount(EvidenceWaiverDialog, {
    props: { ...PROPS, ...props },
    global: { plugins: [ElementPlus] },
    attachTo: document.body,
  })
  mounted.push(wrapper)
  await flushPromises()
  return wrapper
}

const q = (sel: string) => document.body.querySelector(sel) as HTMLElement | null
const submitButton = () => q('[data-testid="evidence-waiver-submit"]') as HTMLButtonElement
function reasonBox(): HTMLTextAreaElement {
  const el = q('[data-testid="evidence-waiver-reason"]')!
  return (el.tagName === 'TEXTAREA' ? el : el.querySelector('textarea')) as HTMLTextAreaElement
}
async function chooseKind(kind: 'offline' | 'not_applicable') {
  ;(q(`[data-kind="${kind}"] input`) ?? q(`[data-kind="${kind}"]`))!.click()
  await flushPromises()
}
async function typeReason(text: string) {
  const box = reasonBox()
  box.value = text
  box.dispatchEvent(new Event('input'))
  await flushPromises()
}

describe('EvidenceWaiverDialog', () => {
  it('说明写明本组底稿与证据类型；两种放行方式都在；未选方式、未写理由不能提交', async () => {
    await mountDialog()
    expect(q('[data-testid="evidence-waiver-desc"]')!.textContent).toContain('本组底稿（F2）的「存货盘点记录」按已处理计')
    expect(q('[data-kind="offline"]')!.textContent).toContain('线下留存')
    expect(q('[data-kind="not_applicable"]')!.textContent).toContain('不适用')
    expect(q('[data-testid="evidence-waiver-count"]')!.textContent!.trim()).toBe('已填 0 字，去掉首尾空白后至少 10 字')
    expect(submitButton().disabled).toBe(true)
  })

  it('理由按去掉首尾空白计：9 字不能提交，10 字可以；没选方式仍不能提交', async () => {
    await mountDialog()
    await typeReason('   一二三四五六七八九   ')
    expect(q('[data-testid="evidence-waiver-count"]')!.textContent!.trim()).toBe('已填 9 字，去掉首尾空白后至少 10 字')
    await chooseKind('offline')
    expect(submitButton().disabled).toBe(true)
    await typeReason('   一二三四五六七八九十   ')
    expect(q('[data-testid="evidence-waiver-count"]')!.textContent!.trim()).toBe('已填 10 字')
    expect(submitButton().disabled).toBe(false)
  })

  it('说明按级别写效果：必传（含未写级别）写「不再被阻断」，建议项只写「不再提示建议补充」', async () => {
    const desc = () => q('[data-testid="evidence-waiver-desc"]')!.textContent!
    const wrapper = await mountDialog()
    expect(desc()).toContain('签字、导出和归档不再因缺这类证据被阻断')
    await wrapper.setProps({ level: 'required' })
    expect(desc()).toContain('签字、导出和归档不再因缺这类证据被阻断')
    await wrapper.setProps({ level: 'recommended', label: '合同或权属证明' })
    expect(desc()).toContain('「合同或权属证明」按已处理计，不再提示建议补充')
    expect(desc()).not.toContain('阻断')
  })

  it('缺证据类型（父组件尚未选中要求行）时不能提交', async () => {
    await mountDialog({ evidenceType: '' })
    await chooseKind('offline')
    await typeReason('原件存放于客户仓库档案室备查')
    expect(submitButton().disabled).toBe(true)
  })

  it('提交调放行端点：体带底稿、证据类型、方式与去空白的理由；成功提示、emit waived 并关闭', async () => {
    const result = { requirement_key: 'F2', evidence_type: 'stocktake', waiver: { kind: 'not_applicable', reason: '本期没有存货，不需要盘点' } }
    state.post.mockResolvedValueOnce(result)
    const wrapper = await mountDialog()
    await chooseKind('not_applicable')
    await typeReason('  本期没有存货，不需要盘点  ')
    submitButton().click()
    await flushPromises()
    expect(state.post).toHaveBeenCalledWith('/api/projects/p-1/evidence-waivers', {
      wp_id: 'wp-1', evidence_type: 'stocktake', kind: 'not_applicable', reason: '本期没有存货，不需要盘点',
    }, { _silent: true })
    expect(state.success).toHaveBeenCalledWith('已把「存货盘点记录」标记为不适用')
    expect(wrapper.emitted('waived')).toEqual([[result]])
    expect(wrapper.emitted('update:modelValue')).toEqual([[false]])
  })

  it('后端拒绝（403 非合伙人 / 422 理由不足）：显示后端中文原因，不 emit、弹窗不关', async () => {
    state.post.mockRejectedValueOnce(Object.assign(new Error('403'), {
      response: { status: 403, data: { detail: { error_code: 'EVIDENCE_WAIVER_PARTNER_REQUIRED', message: '证据放行只允许项目合伙人、签字合伙人或管理员操作' } } },
    }))
    const wrapper = await mountDialog()
    await chooseKind('offline')
    await typeReason('原件存放于客户仓库档案室备查')
    submitButton().click()
    await flushPromises()
    expect(state.error).toHaveBeenCalledWith('标记失败：证据放行只允许项目合伙人、签字合伙人或管理员操作')
    expect(wrapper.emitted('waived')).toBeUndefined()
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    expect(submitButton().disabled).toBe(false)

    state.post.mockRejectedValueOnce(Object.assign(new Error('422'), {
      response: { status: 422, data: { detail: { error_code: 'WAIVER_REASON_TOO_SHORT', message: '放行理由至少需要 10 个字' } } },
    }))
    submitButton().click()
    await flushPromises()
    expect(state.error).toHaveBeenLastCalledWith('标记失败：放行理由至少需要 10 个字')
  })

  it('取不到后端原因（断网）时交给统一错误提示', async () => {
    const offline = new Error('Network Error')
    state.post.mockRejectedValueOnce(offline)
    await mountDialog()
    await chooseKind('offline')
    await typeReason('原件存放于客户仓库档案室备查')
    submitButton().click()
    await flushPromises()
    expect(state.handleApiError).toHaveBeenCalledWith(offline, '标记')
    expect(state.error).not.toHaveBeenCalled()
  })

  it('关闭后重新打开从空表单开始', async () => {
    const wrapper = await mountDialog()
    await chooseKind('offline')
    await typeReason('原件存放于客户仓库档案室备查')
    expect(submitButton().disabled).toBe(false)
    expect(q('[data-kind="offline"]')!.classList.contains('is-checked')).toBe(true)
    await wrapper.setProps({ modelValue: false })
    await wrapper.setProps({ modelValue: true })
    await flushPromises()
    expect(reasonBox().value).toBe('')
    expect(q('[data-kind="offline"]')!.classList.contains('is-checked')).toBe(false)
    expect(submitButton().disabled).toBe(true)
  })
})

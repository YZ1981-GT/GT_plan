import { beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'

const state = vi.hoisted(() => ({
  get: vi.fn(), post: vi.fn(), message: { success: vi.fn(), warning: vi.fn(), info: vi.fn(), error: vi.fn() },
}))
vi.mock('@/services/apiProxy', () => ({ api: { get: state.get, post: state.post } }))
vi.mock('@/services/sse/projectEventStream', () => ({ subscribeProjectEvent: () => ({ close: vi.fn() }) }))
vi.mock('@/utils/http', () => ({ downloadFile: vi.fn() }))
vi.mock('@/utils/errorHandler', () => ({ handleApiError: vi.fn() }))
vi.mock('vue-router', () => ({
  useRoute: () => ({ params: { projectId: 'p-1' }, query: {} }),
  useRouter: () => ({ push: vi.fn() }),
}))
vi.mock('element-plus', () => ({ ElMessage: state.message }))
vi.mock('@element-plus/icons-vue', () => {
  const icon = { render: () => null }
  return {
    Search: icon, Upload: icon, Document: icon, View: icon, Link: icon, Download: icon,
    RefreshRight: icon, Right: icon, Check: icon, FolderOpened: icon, FolderChecked: icon, Reading: icon,
  }
})

import AttachmentManagement from '../AttachmentManagement.vue'
import { EVIDENCE_TYPE_OPTIONS } from '@/components/attachment/workpaperEvidence'

const pass = (name: string) => defineComponent({ name, setup: (_p, { slots }) => () => h('div', { class: name }, slots.default?.()) })
const Button = defineComponent({
  props: { disabled: Boolean }, emits: ['click'], inheritAttrs: false,
  setup: (p, { emit, slots, attrs }) => () => h('button', {
    type: 'button', disabled: p.disabled, 'aria-label': attrs['aria-label'], title: attrs.title, onClick: (event: MouseEvent) => emit('click', event),
  }, slots.default?.()),
})
const stubs = {
  'el-button': Button,
  'el-input': pass('el-input'), 'el-select': pass('el-select'), 'el-option': true,
  'el-upload': pass('el-upload'), 'el-tooltip': pass('el-tooltip'), 'el-icon': pass('el-icon'),
  'el-tag': pass('el-tag'), 'el-form': pass('el-form'), 'el-form-item': pass('el-form-item'),
  'el-dialog': true, 'el-pagination': pass('el-pagination'), Transition: pass('transition'),
  TransitionGroup: pass('transition-group'), AttachmentPreview: defineComponent({
    props: { modelValue: Boolean, fileName: String },
    emits: ['update:modelValue'],
    setup: (props, { emit }) => () => props.modelValue
      ? h('div', { class: 'attachment-preview-stub' }, [
          h('button', { type: 'button', 'data-testid': 'attachment-preview-close', onClick: () => emit('update:modelValue', false) }, '关闭预览'),
        ])
      : null,
  }), OcrConfirmDialog: true,
  BatchUploadResultDialog: true, AttachmentHandbookDialog: true,
}

function envelope(over: Record<string, unknown> = {}) {
  return {
    items: [{
      id: 'a-1', file_name: '回函.pdf', file_type: 'pdf', file_size: 12,
      ocr_status: 'failed', linked_wp_count: 1, created_at: '2026-01-01',
    }],
    total: 51, page: 1, page_size: 50,
    summary: { total_size: 1024, ocr_completed: 25, linked_count: 7 },
    capabilities: { upload: true, associate: true, ocr_confirm: true, ocr_retry: true },
    ...over,
  }
}

async function mountPage(attachToDocument = false) {
  const wrapper = mount(AttachmentManagement, {
    attachTo: attachToDocument ? document.body : undefined,
    global: { stubs, directives: { loading: () => {} } },
  })
  await flushPromises()
  return wrapper
}

beforeEach(() => {
  vi.clearAllMocks()
  state.get.mockResolvedValue(envelope())
})

describe('AttachmentManagement 列表可靠性', () => {
  it('使用服务端分页/汇总/能力，并只按能力展示写入口', async () => {
    const wrapper = await mountPage()
    expect(state.get).toHaveBeenCalledWith('/api/projects/p-1/attachments', expect.objectContaining({
      params: { page: 1, page_size: 50 }, _silent: true, _dedupe: false,
    }))
    expect(wrapper.text()).toContain('51')
    expect(wrapper.text()).toContain('1.0 KB')
    expect(wrapper.text()).toContain('上传文件')
    expect(wrapper.text()).toContain('上传文件夹')
    expect(wrapper.find('button[aria-label="重新识别 回函.pdf"]').exists()).toBe(true)
    expect(wrapper.find('.el-pagination').exists()).toBe(true)

    state.get.mockResolvedValueOnce(envelope({
      capabilities: { upload: false, associate: false, ocr_confirm: false, ocr_retry: false },
    }))
    await (wrapper.vm as any).loadAttachments()
    await flushPromises()
    expect(wrapper.text()).not.toContain('上传文件')
    expect(wrapper.text()).not.toContain('上传文件夹')
    expect(wrapper.find('button[aria-label="重新识别 回函.pdf"]').exists()).toBe(false)
  })

  it('识别失败显示后端给的原因；等待自动重试时注明会重试；没有原因不显示', async () => {
    state.get.mockResolvedValue(envelope({
      items: [
        { id: 'a-1', file_name: '坏.pdf', file_type: 'pdf', file_size: 12, ocr_status: 'failed',
          ocr_error: 'PDF文件已损坏或格式不正确，无法读取内容，请检查原件后重新上传', created_at: '2026-01-01' },
        { id: 'a-2', file_name: '扫描.png', file_type: 'png', file_size: 12, ocr_status: 'pending',
          ocr_error: '识别服务不可用', created_at: '2026-01-01' },
        { id: 'a-3', file_name: '好.pdf', file_type: 'pdf', file_size: 12, ocr_status: 'completed',
          ocr_error: null, created_at: '2026-01-01' },
      ],
    }))
    const wrapper = await mountPage()
    const errors = wrapper.findAll('[data-testid="ocr-error"]')
    expect(errors).toHaveLength(2)
    expect(errors[0].text()).toBe('识别失败：PDF文件已损坏或格式不正确，无法读取内容，请检查原件后重新上传')
    expect(errors[0].attributes('title')).toBe(errors[0].text())
    expect(errors[1].text()).toBe('上次识别失败，稍后自动重试：识别服务不可用')
  })

  it('网络失败显示可重试错误，不伪装成“暂无附件”', async () => {
    state.get.mockRejectedValueOnce(Object.assign(new Error('offline'), { response: { status: 500 } }))
    const wrapper = await mountPage()
    expect(wrapper.text()).toContain('附件加载失败')
    expect(wrapper.text()).toContain('重试')
    expect(wrapper.text()).not.toContain('暂无附件')
  })

  it('dragover 不累加进入计数，251 个文件在任何网络写入前被拒绝', async () => {
    const wrapper = await mountPage()
    const root = wrapper.find('.gt-attachment-page')
    await root.trigger('dragenter')
    expect(wrapper.find('.gt-att-dropzone').exists()).toBe(true)
    for (let index = 0; index < 5; index++) await root.trigger('dragover')
    await root.trigger('dragleave')
    expect(wrapper.find('.gt-att-dropzone').exists()).toBe(false)

    const files = Array.from({ length: 251 }, (_, index) => new File(['x'], `f${index}.pdf`, { type: 'application/pdf' }))
    await root.trigger('drop', { dataTransfer: { files } })
    await flushPromises()
    expect(state.post).not.toHaveBeenCalled()
    expect(state.message.warning).toHaveBeenCalledWith('单批最多上传 250 个文件')
  })

  it('附件预览入口有中文可读名，关闭后焦点回到触发按钮', async () => {
    const wrapper = await mountPage(true)
    const preview = wrapper.find('.gt-att-item-actions button[aria-label="预览 回函.pdf"]')
    expect(preview.exists()).toBe(true)
    expect(preview.attributes('title')).toBe('预览 回函.pdf')
    ;(preview.element as HTMLElement).focus()
    await preview.trigger('click')
    expect(wrapper.find('[data-testid="attachment-preview-close"]').exists()).toBe(true)
    const close = wrapper.find('[data-testid="attachment-preview-close"]')
    ;(close.element as HTMLElement).focus()
    await close.trigger('click')
    await flushPromises()
    expect(document.activeElement).toBe(preview.element)
    wrapper.unmount()
  })
})

describe('AttachmentManagement 关联到底稿（spec attachment-evidence-policy-closure R5）', () => {
  // 关联弹窗要渲染出来才能看选项：弹窗按 modelValue 渲染默认插槽与 footer，选项渲染值与文字
  const Dialog = defineComponent({
    props: { modelValue: Boolean }, inheritAttrs: false,
    setup: (p, { slots }) => () => p.modelValue ? h('div', { class: 'el-dialog' }, [slots.default?.(), slots.footer?.()]) : null,
  })
  const Option = defineComponent({
    props: { label: String, value: String },
    setup: (p) => () => h('div', { class: 'el-option', 'data-value': p.value }, p.label),
  })

  it('关联类型与底稿证据类型一致（9 类，含凭证、盘点记录、票据、签字件），缺省审计证据，提交带所选类型', async () => {
    const wrapper = mount(AttachmentManagement, {
      global: { stubs: { ...stubs, 'el-dialog': Dialog, 'el-option': Option }, directives: { loading: () => {} } },
    })
    await flushPromises()
    await wrapper.find('button[aria-label="将 回函.pdf 关联到底稿"]').trigger('click')
    const options = wrapper.findAll('[data-testid="associate-type"] .el-option')
    expect(options.map((o) => o.attributes('data-value'))).toEqual(EVIDENCE_TYPE_OPTIONS.map((o) => o.value))
    expect(options.map((o) => o.text())).toEqual(EVIDENCE_TYPE_OPTIONS.map((o) => o.label))
    expect(options).toHaveLength(9)
    expect(options.map((o) => o.attributes('data-value'))).toEqual(
      expect.arrayContaining(['voucher', 'stocktake', 'note', 'signed']),
    )

    const vm = wrapper.vm as any
    expect(vm.associateType).toBe('evidence')
    vm.associateWpId = 'wp-9'
    vm.associateType = 'stocktake'
    await flushPromises()
    const submit = wrapper.findAll('.el-dialog button').find((b) => b.text() === '确认关联')!
    await submit.trigger('click')
    await flushPromises()
    expect(state.post).toHaveBeenCalledWith('/api/attachments/a-1/associate', {
      wp_id: 'wp-9', association_type: 'stocktake', notes: undefined,
    })
  })

  it('再次打开关联弹窗时类型回到「审计证据」，不沿用上一份选的类型（挂错类型会直接满足同组必传证据）', async () => {
    const wrapper = mount(AttachmentManagement, {
      global: { stubs: { ...stubs, 'el-dialog': Dialog, 'el-option': Option }, directives: { loading: () => {} } },
    })
    await flushPromises()
    const vm = wrapper.vm as any
    const open = () => wrapper.find('button[aria-label="将 回函.pdf 关联到底稿"]').trigger('click')
    await open()
    vm.associateType = 'signed'
    vm.associateVisible = false
    await flushPromises()
    await open()
    expect(vm.associateVisible).toBe(true)
    expect(vm.associateType).toBe('evidence')
  })
})

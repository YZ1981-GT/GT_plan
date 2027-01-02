import { describe, it, expect, vi, beforeEach } from 'vitest'
import { defineComponent, h } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import KbDocumentMetaDialog from '../KbDocumentMetaDialog.vue'
import { knowledgeLibrary } from '@/services/apiPaths'

const api = vi.hoisted(() => ({
  get: vi.fn(),
  put: vi.fn(),
}))

vi.mock('@/services/apiProxy', () => ({ api, default: api }))

const ElDialogStub = defineComponent({
  name: 'ElDialog',
  props: { modelValue: Boolean, title: String },
  setup(props, { slots }) {
    return () => (props.modelValue
      ? h('div', { class: 'el-dialog' }, [h('h2', props.title), slots.default?.(), slots.footer?.()])
      : null)
  },
})

function view(over: Record<string, unknown> = {}) {
  return {
    source_url: 'https://example.com/a',
    author: '甲',
    published_on: '2024-01-02',
    effective_on: '2024-02-03',
    expired_on: null,
    authority_level: 'guidance',
    authority_label: '指引',
    tags: [],
    can_manage: true,
    ...over,
  }
}

beforeEach(() => {
  api.get.mockReset()
  api.put.mockReset()
})

async function open(props: Record<string, unknown> = {}) {
  const wrapper = mount(KbDocumentMetaDialog, {
    props: { modelValue: true, docId: 'doc-1', docName: '准则.md', ...props },
    global: { stubs: { 'el-dialog': ElDialogStub } },
    attachTo: document.body,
  })
  await flushPromises()
  return wrapper
}

describe('KbDocumentMetaDialog', () => {
  it('能管理时可以修改，保存后重新读取仍能看到服务端的值', async () => {
    api.get
      .mockResolvedValueOnce(view())
      .mockResolvedValueOnce(view({ author: '丙', source_url: null }))
    api.put.mockResolvedValue(view({ author: '丙' }))
    const wrapper = await open()
    const author = wrapper.find('[aria-label="作者或发布机构"]')
    expect((author.element as HTMLInputElement).disabled).toBe(false)
    await author.setValue('乙')
    await wrapper.find('[aria-label="来源链接"]').setValue('   ')
    await wrapper.findAll('button').find((button) => button.text() === '保存')!.trigger('click')
    await flushPromises()
    expect(api.put).toHaveBeenCalledWith(
      knowledgeLibrary.documentMetadata('doc-1'),
      expect.objectContaining({
        author: '乙',
        source_url: null,
        authority_level: 'guidance',
        published_on: '2024-01-02',
      }),
    )
    expect(api.get).toHaveBeenCalledTimes(2)
    expect((wrapper.find('[aria-label="作者或发布机构"]').element as HTMLInputElement).value).toBe('丙')
    expect(wrapper.text()).toContain('已保存')
    wrapper.unmount()
  })

  it('不能管理时只读，不提供保存', async () => {
    api.get.mockResolvedValue(view({ can_manage: false, author: '他人' }))
    const wrapper = await open()
    expect(wrapper.text()).toContain('只读')
    expect((wrapper.find('[aria-label="作者或发布机构"]').element as HTMLInputElement).disabled).toBe(true)
    expect((wrapper.find('[aria-label="权威级别"]').element as HTMLSelectElement).disabled).toBe(true)
    expect(wrapper.findAll('button').map((button) => button.text())).not.toContain('保存')
    expect(api.put).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('保存校验失败时显示后端中文原因', async () => {
    api.get.mockResolvedValue(view())
    api.put.mockRejectedValue(Object.assign(new Error('422'), {
      response: { status: 422, data: { detail: '失效日期不能早于生效日期' } },
    }))
    const wrapper = await open()
    await wrapper.findAll('button').find((button) => button.text() === '保存')!.trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="alert"]').text()).toBe('失效日期不能早于生效日期')
    expect((wrapper.find('[aria-label="作者或发布机构"]').element as HTMLInputElement).value).toBe('甲')
    wrapper.unmount()
  })
})

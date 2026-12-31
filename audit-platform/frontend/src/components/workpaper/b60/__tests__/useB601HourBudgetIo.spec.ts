import { describe, expect, it, vi, beforeEach } from 'vitest'
import { defineAsyncComponent, defineComponent, h, nextTick, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'

const mocks = vi.hoisted(() => ({
  downloadFile: vi.fn(),
  post: vi.fn(),
  message: Object.assign(vi.fn(), { error: vi.fn(), warning: vi.fn() }),
}))

vi.mock('@/utils/http', () => ({ default: { post: mocks.post }, downloadFile: mocks.downloadFile }))
vi.mock('element-plus', () => ({ ElMessage: mocks.message }))

import { describeImportResult, useB601HourBudgetIo } from '../useB601HourBudgetIo'

function setup(over: { active?: boolean; wpId?: string; readonly?: boolean } = {}) {
  const panel = { flushPendingSave: vi.fn().mockResolvedValue(undefined), reload: vi.fn().mockResolvedValue(undefined) }
  const input = { click: vi.fn() } as unknown as HTMLInputElement
  const active = ref(over.active ?? true)
  const wpId = ref(over.wpId ?? 'wp-b601')
  const io = useB601HourBudgetIo({
    wpId,
    active,
    readonly: () => !!over.readonly,
    panel: ref(panel),
    fileInput: ref(input),
  })
  return { io, panel, input, active, wpId }
}

beforeEach(() => {
  mocks.downloadFile.mockReset().mockResolvedValue({})
  mocks.post.mockReset()
  mocks.message.mockReset()
  mocks.message.error.mockReset()
  mocks.message.warning.mockReset()
})

describe('B60-1 工时表导出导入（spec b60-hour-budget-excel-roundtrip）', () => {
  it('只在 B60-1 页签且 B60-1 已生成时交出函数，其余返回 undefined 让渲染器走兜底', () => {
    const { io, active, wpId } = setup()
    expect(typeof io.exposed('handleExportData')).toBe('function')
    active.value = false
    expect(io.exposed('handleExportData')).toBeUndefined()
    active.value = true
    wpId.value = ''
    expect(io.exposed('handleImportClick')).toBeUndefined()
  })

  it('导出数据前先把面板落库，按 B60-1 的 wp_id 下载', async () => {
    const { io, panel } = setup()
    await io.actions.handleExportData()
    expect(panel.flushPendingSave).toHaveBeenCalledOnce()
    expect(mocks.downloadFile).toHaveBeenCalledWith('/api/b60-hour-budget/wp-b601/export-data', expect.anything())
    expect(panel.flushPendingSave.mock.invocationCallOrder[0]).toBeLessThan(
      mocks.downloadFile.mock.invocationCallOrder[0],
    )
    await io.actions.handleExportTemplate()
    expect(mocks.downloadFile).toHaveBeenLastCalledWith('/api/b60-hour-budget/wp-b601/export-template', expect.anything())
  })

  it('导入：先落库、表单上传、再重载面板并提示行数', async () => {
    const { io, panel } = setup()
    mocks.post.mockResolvedValue({ data: { written: true, total: 3, updated: 1, added: 0, kept: 1, warnings: ['有 1 行在文件里找不到，已保留未删除'] } })
    await io.importFile(new File(['x'], 'b601.xlsx'))
    const [url, body] = mocks.post.mock.calls[0]
    expect(url).toBe('/api/b60-hour-budget/wp-b601/import-data')
    expect((body as FormData).get('file')).toBeInstanceOf(File)
    expect(panel.flushPendingSave.mock.invocationCallOrder[0]).toBeLessThan(mocks.post.mock.invocationCallOrder[0])
    expect(panel.reload).toHaveBeenCalledOnce()
    expect(mocks.message).toHaveBeenCalledWith(expect.objectContaining({
      type: 'success', message: '已导入：更新 1 行，新增 0 行，现共 3 行；有 1 行在文件里找不到，已保留未删除',
    }))
  })

  it('只读不导入；导入失败显示后端原因', async () => {
    const ro = setup({ readonly: true })
    await ro.io.importFile(new File(['x'], 'b601.xlsx'))
    expect(mocks.post).not.toHaveBeenCalled()
    expect(mocks.message.warning).toHaveBeenCalledWith('当前为只读，不能导入')

    const { io } = setup()
    mocks.post.mockRejectedValue({ response: { data: { detail: '表头与 B60-1 工时表模板不一致：B5（应为「姓名」）' } } })
    await io.importFile(new File(['x'], 'b601.xlsx'))
    expect(mocks.message.error).toHaveBeenCalledWith('导入失败：表头与 B60-1 工时表模板不一致：B5（应为「姓名」）')
  })

  it('工具栏「导入」点开文件框；选完清空，同一文件可再选', async () => {
    const { io, input } = setup()
    io.actions.handleImportClick()
    expect(input.click).toHaveBeenCalledOnce()
    mocks.post.mockResolvedValue({ data: { written: false, total: 0, updated: 0, added: 0, kept: 0, warnings: [] } })
    const target = { files: [new File(['x'], 'a.xlsx')], value: 'C:\\fakepath\\a.xlsx' }
    io.onFileChange({ target } as unknown as Event)
    expect(target.value).toBe('')
    await flushPromises()
    expect(mocks.post).toHaveBeenCalledOnce()
  })

  it('没有变化时提示一致', () => {
    expect(describeImportResult({ written: false, total: 2, updated: 0, added: 0, kept: 0, warnings: [] })).toEqual({
      type: 'info', text: '文件与当前工时表一致，没有需要更新的内容',
    })
  })
})

describe('getter 透传：异步组件 ref 拿到内部组件暴露的函数', () => {
  it('父组件经异步子组件的 ref 取 getter，子组件状态变化后父组件取到的也跟着变', async () => {
    const active = ref(false)
    const fn = vi.fn()
    const Inner = defineComponent({
      setup(_p, { expose }) {
        expose({ get handleExportData() { return active.value ? fn : undefined } })
        return () => h('div')
      },
    })
    const AsyncInner = defineAsyncComponent(() => Promise.resolve(Inner))
    const childRef = ref<any>(null)
    const Outer = defineComponent({
      setup(_p, { expose }) {
        expose({ get handleExportData() { return childRef.value?.handleExportData } })
        return () => h(AsyncInner, { ref: childRef })
      },
    })
    const wrapper = mount(Outer)
    await flushPromises()
    await nextTick()
    const outer = wrapper.vm as any
    expect(outer.handleExportData).toBeUndefined()
    active.value = true
    expect(outer.handleExportData).toBe(fn)
  })
})

import { afterEach, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import SourceDetail from '../ConsolNoteSourceDetail.vue'

const { get } = vi.hoisted(() => ({ get: vi.fn() }))
vi.mock('@/services/apiProxy', () => ({ api: { get } }))
const wrappers: ReturnType<typeof mount>[] = []
afterEach(() => { wrappers.forEach(w => w.unmount()); wrappers.length = 0; get.mockReset() })
const props = { modelValue: true, projectId: 'g', year: 2025, sectionId: '五-1-1', nodeKey: 'G:consol' }
function open() {
  const wrapper = mount(SourceDetail, { props, attachTo: document.body, global: { plugins: [ElementPlus] } })
  wrappers.push(wrapper)
  return wrapper
}
it('按当前节点读取来源并显示递归贡献、手工差异和分录', async () => {
  get.mockResolvedValue({ cells: [{ row: 1, col: 1, label: '集团', value: '999', computed_value: '1000',
    manual_difference: '-1', children: [{ label: '甲公司', value: '1000', entries: [
      { entry_no: 'IA-1', account_code: '1002', debit: '0', credit: '100', contribution: '-100' }],
    sources: [{ source_label: '银行存款', source_table_key: '货币资金', value: '1100' }] }] }] })
  open()
  await flushPromises()
  expect(get).toHaveBeenCalledWith(expect.stringContaining('/source-trace/g/2025/五-1-1'), { params: { node_key: 'G:consol' } })
  expect(document.body.textContent).toContain('IA-1 1002')
  expect(document.body.textContent).toContain('银行存款')
  expect(document.body.textContent).toContain('-1')
})
it('受限与缺少快照原因可见，切换节点后忽略旧响应', async () => {
  let finish!: (value: unknown) => void
  get.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
  const wrapper = open()
  get.mockResolvedValue({ incomplete: true, cells: [{ label: '受限企业', restricted: true }],
    issues: [{ reason: '尚未记录格级来源' }] })
  await wrapper.setProps({ nodeKey: 'A:consol' })
  await flushPromises()
  finish({ cells: [{ label: '旧节点金额', value: '99999' }] })
  await flushPromises()
  expect(document.body.textContent).toContain('金额与单体详情已隐藏')
  expect(document.body.textContent).toContain('尚未记录格级来源')
  expect(document.body.textContent).not.toContain('99999')
})

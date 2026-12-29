import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import VoucherSamplingLedgerDialog from '../VoucherSamplingLedgerDialog.vue'
import http from '@/utils/http'

const PID = '22222222-2222-4222-8222-222222222222'

vi.mock('vue-router', () => ({ useRouter: () => ({ push: vi.fn() }) }))
vi.mock('element-plus', () => ({
  ElMessage: { success: vi.fn(), warning: vi.fn(), info: vi.fn() },
  ElMessageBox: { confirm: vi.fn() },
}))
vi.mock('@/utils/http', () => ({
  default: {
    get: vi.fn(async (url: string) => {
      if (String(url).includes('recognize-job')) return { data: { job: null } }
      return {
        data: {
          scope: 'all',
          summary: {
            voucher_count: 0, line_count: 0, workpaper_count: 0, with_attachment: 0,
            recognized: {}, unresolved: 0, skipped_rows: 0,
          },
          vouchers: [],
        },
      }
    }),
    post: vi.fn(),
  },
  downloadFile: vi.fn(),
}))
vi.mock('@/components/ai/PlatformAiChatPanel.vue', () => ({
  default: { name: 'PlatformAiChatPanel', template: '<div />' },
}))

const stubs = {
  ElDialog: { template: '<div><slot /><slot name="footer" /></div>' },
  ElTable: { template: '<div />' },
  ElTableColumn: { template: '<div />' },
  ElButton: { template: '<button><slot /></button>' },
  ElTabs: { template: '<div><slot /></div>' },
  ElTabPane: { template: '<div><slot /></div>' },
  ElRadioGroup: { template: '<div><slot /></div>' },
  ElRadioButton: { template: '<button><slot /></button>' },
  ElCheckbox: { template: '<label><slot /></label>' },
  ElInput: { template: '<input />' },
  ElTag: { template: '<span><slot /></span>' },
  ElSelect: { template: '<div><slot /></div>' },
  ElOption: { template: '<div><slot /></div>' },
}

function ledgerGets() {
  return (http.get as ReturnType<typeof vi.fn>).mock.calls.filter((args) => {
    const url = String(args[0])
    return url.includes('/sampling/ledger') && !url.includes('recognize')
  })
}

function mountDialog(modelValue: boolean) {
  return mount(VoucherSamplingLedgerDialog, {
    props: { modelValue, projectId: PID },
    global: { stubs, directives: { loading: () => {} } },
  })
}

describe('抽凭台账打开即读取', () => {
  beforeEach(() => {
    ;(http.get as ReturnType<typeof vi.fn>).mockClear()
  })

  it('看板带着已打开的弹窗进来时会读全部抽凭', async () => {
    const wrapper = mountDialog(true)
    await flushPromises()
    expect(ledgerGets()).toHaveLength(1)
    expect(String(ledgerGets()[0][0])).toBe(`/api/projects/${PID}/sampling/ledger`)
    expect(ledgerGets()[0][1]?.params ?? {}).toEqual({})
    wrapper.unmount()
  })

  it('弹窗关着时不读，点开才读', async () => {
    const wrapper = mountDialog(false)
    await flushPromises()
    expect(ledgerGets()).toHaveLength(0)
    await wrapper.setProps({ modelValue: true })
    await flushPromises()
    expect(ledgerGets()).toHaveLength(1)
    wrapper.unmount()
  })
})

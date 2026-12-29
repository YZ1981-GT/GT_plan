import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import VoucherSamplingLedgerDialog from '../VoucherSamplingLedgerDialog.vue'

const KEY = '["2025","FX","2025-01-07","FY","0003"]'
const PID = '22222222-2222-4222-8222-222222222222'

vi.mock('vue-router', () => ({ useRouter: () => ({ push: vi.fn() }) }))
vi.mock('element-plus', () => ({ ElMessage: { success: vi.fn(), warning: vi.fn() }, ElMessageBox: { confirm: vi.fn() } }))
vi.mock('@/utils/http', () => ({
  default: {
    get: vi.fn(async (url: string) => {
      if (String(url).includes('recognize-job')) return { data: { job: null } }
      return {
        data: {
          scope: 'all',
          summary: {
            voucher_count: 1, line_count: 1, workpaper_count: 1, with_attachment: 0,
            recognized: {}, unresolved: 0, skipped_rows: 0,
          },
          vouchers: [{
            key: KEY, group_key: KEY, label: 'FY-0003', voucher_date: '2025-01-07',
            voucher_type: 'FY', voucher_no: '0003', summary: '销售', debit_total: '10',
            wp_codes: ['D2'], places: [], attachments: [], recognition: null, status_label: '',
          }],
        },
      }
    }),
    post: vi.fn(),
  },
  downloadFile: vi.fn(),
}))
vi.mock('@/components/ai/PlatformAiChatPanel.vue', () => ({
  default: {
    name: 'PlatformAiChatPanel',
    props: ['host', 'visible'],
    template: '<div data-testid="stub-ask">{{ host.host.type }}:{{ host.host.id }}</div>',
  },
}))

describe('抽凭台账问 AI', () => {
  it('凭证行打开现有对话面板，并带上凭证键和项目', async () => {
    const row = {
      key: KEY, group_key: KEY, label: 'FY-0003', voucher_date: '2025-01-07',
      voucher_type: 'FY', voucher_no: '0003', summary: '销售', debit_total: '10',
      wp_codes: ['D2'], places: [], attachments: [], recognition: null, status_label: '',
    }
    const wrapper = mount(VoucherSamplingLedgerDialog, {
      props: { modelValue: true, projectId: PID },
      global: {
        stubs: {
          ElDialog: { template: '<div><slot /><slot name="footer" /></div>' },
          ElTable: { template: '<div><slot /></div>' },
          ElTableColumn: { template: '<div><slot :row="row" /></div>', data: () => ({ row }) },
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
        },
        directives: { loading: () => {} },
      },
    })
    await flushPromises()
    const button = wrapper.find('[data-testid="ledger-ask-ai"]')
    expect(button.exists()).toBe(true)
    expect(button.text()).toBe('问 AI')
    await button.trigger('click')
    await flushPromises()
    const panel = wrapper.get('[data-testid="stub-ask"]')
    expect(panel.text()).toContain('voucher')
    expect(panel.text()).toContain(KEY)
    expect(panel.text()).not.toContain(PID)
    wrapper.unmount()
  })
})

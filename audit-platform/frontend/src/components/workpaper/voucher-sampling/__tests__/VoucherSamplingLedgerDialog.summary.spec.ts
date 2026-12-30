/** 抽凭台账把出现过的抽凭表交给「抽凭小结」（spec voucher-evidence-recognition-ai R4.2）。 */
import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import VoucherSamplingLedgerDialog from '../VoucherSamplingLedgerDialog.vue'

const PID = '22222222-2222-4222-8222-222222222222'
const place = (over: Record<string, unknown>) => ({
  wp_id: 'wp-d1', item_id: 'D1-sampling-vouching-rows', entry_id: 'D1-sampling-vouching-rows', container: '', index: 0,
  line_fp: 'fp', row_id: '', status: '', wp_code: 'D1', sheet_name: '凭证核对', account_code: '1122', account_name: '',
  side_label: '借', amount: '1', summary: '', source_label: '一键抽凭', phase_label: '', checked: false, status_label: '',
  ...over,
})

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
          summary: { voucher_count: 2, line_count: 3, workpaper_count: 2, with_attachment: 0, recognized: {}, unresolved: 0, skipped_rows: 0 },
          vouchers: [
            { key: 'k1', group_key: 'k1', label: '', voucher_date: '', voucher_type: '', voucher_no: '1', summary: '', debit_total: null,
              wp_codes: ['D1', 'K1'], attachments: [], recognition: null, status_label: '',
              places: [place({}), place({ wp_id: 'wp-k1', item_id: 'K1-12-voucher-check', wp_code: 'K1', sheet_name: '凭证检查' })] },
            { key: 'k2', group_key: 'k2', label: '', voucher_date: '', voucher_type: '', voucher_no: '2', summary: '', debit_total: null,
              wp_codes: ['D1'], attachments: [], recognition: null, status_label: '',
              places: [place({ index: 1 }), place({ item_id: '', status: 'row_missing' })] },
          ],
        },
      }
    }),
    post: vi.fn(),
  },
  downloadFile: vi.fn(),
}))
vi.mock('@/components/ai/PlatformAiChatPanel.vue', () => ({ default: { name: 'PlatformAiChatPanel', template: '<div />' } }))
vi.mock('../VoucherSampleSummaryPanel.vue', () => ({
  default: { name: 'VoucherSampleSummaryPanel', props: ['projectId', 'sheets', 'batchIds'], template: '<div class="summary-stub" />' },
}))

const stubs = {
  ElDialog: { template: '<div><slot /><slot name="footer" /></div>' },
  ElTable: { template: '<div />' },
  ElTableColumn: { template: '<div />' },
  ElButton: { template: '<button><slot /></button>' },
  ElTabs: { template: '<div><slot /></div>' },
  ElTabPane: { props: ['label'], template: '<div :data-label="label"><slot /></div>' },
  ElRadioGroup: { template: '<div><slot /></div>' },
  ElRadioButton: { template: '<button><slot /></button>' },
  ElCheckbox: { template: '<label><slot /></label>' },
  ElInput: { template: '<input />' },
  ElTag: { template: '<span><slot /></span>' },
}

describe('抽凭小结页签', () => {
  it('按抽凭表去重列出（底稿中已无此行的不算）', async () => {
    const w = mount(VoucherSamplingLedgerDialog, {
      props: { modelValue: true, projectId: PID, batchIds: ['b1'] },
      global: { stubs, directives: { loading: () => {} } },
    })
    await flushPromises()
    const panel = w.findComponent({ name: 'VoucherSampleSummaryPanel' })
    expect(panel.props('projectId')).toBe(PID)
    expect(panel.props('batchIds')).toEqual(['b1'])
    expect(panel.props('sheets')).toEqual([
      { wp_id: 'wp-d1', wp_code: 'D1', sheet_name: '凭证核对', item_id: 'D1-sampling-vouching-rows' },
      { wp_id: 'wp-k1', wp_code: 'K1', sheet_name: '凭证检查', item_id: 'K1-12-voucher-check' },
    ])
    expect(w.find('[data-label="抽凭小结（2）"]').exists()).toBe(true)
    w.unmount()
  })
})

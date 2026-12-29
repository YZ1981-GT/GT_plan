/**
 * D4-17 / D4-18 读入一键抽凭写的行再保存，字段不丢（spec voucher-sampling-subject-rules 任务 6，R4.6）。
 *
 * 行样例与后端共用：backend/tests/fixtures/voucher_sampling_d4_cutoff_rows.json
 * （后端 test_voucher_sampling_cutoff_rows.py 断言行构造器 d4_cutoff 的产出就是这份 rows）。
 * 判据：页面 loadData 读入 → persistAll 写回的 `D4-*-rows` 与样例逐字段相同（含 `_gt.why`），
 * 发货单侧仍为空、isCutoff 仍为 null（没有发货日期不判跨期），检查金额按凭证侧金额合计。
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { flushPromises, shallowMount } from '@vue/test-utils'
import { existsSync, readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import D4TabCutoffForward from '../d4/inspection/D4TabCutoffForward.vue'
import D4TabCutoffBackward from '../d4/inspection/D4TabCutoffBackward.vue'

const { dummy } = vi.hoisted(() => ({
  dummy: async (name: string) => {
    const { defineComponent, h } = await import('vue')
    return { default: defineComponent({ name, render: () => h('span') }) }
  },
}))
vi.mock('@/utils/http', () => ({ default: { get: vi.fn(async () => ({ data: {} })), post: vi.fn(async () => ({ data: {} })) } }))
vi.mock('../sync/workpaperSyncApi', () => ({ readStoreProjection: vi.fn(), readEntrySyncReadiness: vi.fn() }))
vi.mock('../sync/useEntrySyncReadiness', () => ({ useEntrySyncReadiness: () => ({}) }))
vi.mock('../d4/composables/useD4SyncMode', () => ({
  D4_SYNC_ENTRY_ID: 'xlsx/gt-d4-operating-revenue',
  useD4SyncMode: () => ({
    showModeSwitch: ref(false), syncBridge: {}, descriptor: ref(null), editorMode: ref('表格视图'),
    modeOptions: ref([]), busy: ref(false), syncStateTag: ref({ type: 'info', text: '' }), syncHostRef: ref(null),
  }),
}))
vi.mock('../composables/useD4ImportExport', () => ({
  useD4ImportExport: () => ({ exportTemplate: vi.fn(), exportData: vi.fn(), importData: vi.fn(), importing: ref(false) }),
}))
vi.mock('../composables/useD4InspectionWriteback', () => ({ useD4InspectionWriteback: () => ({ pushToA13: vi.fn() }) }))
vi.mock('@/components/attachment/rowEvidence', () => ({
  rowEvidenceCell: (id: string) => `row:${id}`,
  useRowEvidence: () => ({ append: vi.fn(), refresh: vi.fn() }),
}))
vi.mock('@/components/attachment/RowEvidenceEye.vue', () => dummy('RowEvidenceEye'))
vi.mock('../sync/WorkpaperSyncEditorHost.vue', () => dummy('WorkpaperSyncEditorHost'))
vi.mock('../sync/GtEntrySyncCapabilityNotice.vue', () => dummy('GtEntrySyncCapabilityNotice'))
vi.mock('../GtIndexChip.vue', () => dummy('GtIndexChip'))

function repoRoot(): string {
  const sentinel = join('backend', 'app', 'routers', 'voucher_sampling.py')
  let dir = dirname(fileURLToPath(import.meta.url))
  for (let i = 0; i < 12; i++) {
    if (existsSync(join(dir, sentinel))) return dir
    dir = dirname(dir)
  }
  throw new Error('未找到仓库根（哨兵 backend/app/routers/voucher_sampling.py）')
}

const fixture = JSON.parse(readFileSync(
  join(repoRoot(), 'backend', 'tests', 'fixtures', 'voucher_sampling_d4_cutoff_rows.json'), 'utf-8',
))
const mounted: any[] = []
afterEach(() => { mounted.splice(0).forEach(w => w.unmount()) })

describe.each([
  { name: 'D4-17 账到单据', comp: D4TabCutoffForward, item: 'D4-17-rows' },
  { name: 'D4-18 单据到账', comp: D4TabCutoffBackward, item: 'D4-18-rows' },
])('$name 读入一键抽凭行', ({ comp, item }) => {
  it('读入再保存逐字段不丢（含 _gt.why），发货单侧仍为空', async () => {
    const allResponses = new Map<string, any>([[item, { item_id: item, remark: JSON.stringify(fixture.rows) }]])
    const w = shallowMount(comp as any, {
      props: { wpId: 'wp', projectId: 'p', allResponses, isReadonly: false },
      global: {
        stubs: Object.fromEntries([
          'el-table', 'el-table-column', 'el-dialog', 'el-card', 'el-segmented', 'el-tag', 'el-button', 'el-tooltip',
          'el-input', 'el-upload', 'el-popconfirm', 'el-icon', 'el-radio', 'el-radio-group',
        ].map(name => [name, true])),
      },
    })
    mounted.push(w)
    await flushPromises()
    const vm = w.vm as any
    expect(vm.totalRows).toBe(2)
    expect(vm.cutoffIssues).toBe(0)
    if (item === 'D4-17-rows') expect(vm.totalAmount).toBeCloseTo(124700.5, 2)

    vm.persistAll()
    const saved = JSON.parse(allResponses.get(item).remark)
    expect(saved).toEqual(fixture.rows)
    expect(saved.map((r: any) => r._gt.why)).toEqual(['key', 'cutoff'])
    for (const r of saved) {
      expect(r.isCutoff).toBeNull()
      expect([r.deliveryDate, r.deliveryNo, r.deliveryAmount]).toEqual(['', '', 0])
    }
  })
})

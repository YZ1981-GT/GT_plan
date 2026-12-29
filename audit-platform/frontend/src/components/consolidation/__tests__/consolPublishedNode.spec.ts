/**
 * spec consol-five-feature-closure R1 / R2：中间层节点可看正式结果；过期结果可看不可导出。
 */
import { describe, expect, it, vi, beforeEach } from 'vitest'
import { computed, ref } from 'vue'

const apiGet = vi.fn()
vi.mock('@/services/apiProxy', () => ({ api: { get: (...args: any[]) => apiGet(...args) } }))
const requestNoteWord = vi.fn()
vi.mock('@/services/noteWordExport', () => ({
  requestNoteWord: (...args: any[]) => requestNoteWord(...args),
  readExportWarnings: () => [],
  exportWarningLines: () => [],
}))
vi.mock('@/utils/deliveryWarnings', () => ({ showDeliveryWarnings: vi.fn() }))

import {
  STALE_EXPORT_BLOCKED,
  isPublishableReportNode,
  useConsolPublishedNode,
} from '@/components/consolidation/composables/useConsolPublishedNode'
import { useConsolContentLoaders } from '@/components/consolidation/composables/useConsolContentLoaders'

const leaf = (key: string, kind = 'data') => ({ node_key: key, kind, children: [] }) as any
const MID = { node_key: 'MID:consol', kind: 'aggregate', children: [leaf('MID:parent'), leaf('L:subsidiary')] } as any
const ROOT = { node_key: 'G:consol', kind: 'aggregate', children: [leaf('G:parent'), MID, leaf('G:consol_elim', 'elim')] } as any

describe('isPublishableReportNode', () => {
  it('根节点与有下级的汇总节点可看正式结果，差额户与数据节点不行', () => {
    expect(isPublishableReportNode(ROOT, 'G:consol')).toBe(true)
    expect(isPublishableReportNode(MID, 'G:consol')).toBe(true)
    expect(isPublishableReportNode(leaf('G:consol_elim', 'elim'), 'G:consol')).toBe(false)
    expect(isPublishableReportNode(leaf('L:subsidiary'), 'G:consol')).toBe(false)
    expect(isPublishableReportNode(null, 'G:consol')).toBe(false)
  })
})

describe('useConsolPublishedNode', () => {
  beforeEach(() => { requestNoteWord.mockReset() })

  function setup(node: any, published = true) {
    const isPublished = ref(published)
    const state = useConsolPublishedNode({
      projectId: ref('p1'), year: computed(() => 2025), currentNode: computed(() => node),
      rootKey: () => 'G:consol', isPublished: computed(() => isPublished.value),
    })
    return { state, isPublished }
  }

  it('预览不能导出；过期正式结果不能导出；未过期正式结果可以', () => {
    const { state, isPublished } = setup(ROOT, false)
    expect(state.exportBlockedReason.value).toContain('实时预览不能正式导出')
    isPublished.value = true
    expect(state.exportBlockedReason.value).toBe('')
    state.stale.value = { reason: '子企业审定数已变化', at: null }
    expect(state.exportBlockedReason.value).toBe(STALE_EXPORT_BLOCKED)
  })

  it('中间层节点导出附注 Word 时带 node_key，根节点不带', async () => {
    requestNoteWord.mockResolvedValue(null)
    await setup(MID).state.exportNoteWord()
    expect(requestNoteWord.mock.calls[0][1]).toEqual({ node_key: 'MID:consol' })
    await setup(ROOT).state.exportNoteWord()
    expect(requestNoteWord.mock.calls[1][1]).toEqual({})
  })
})

describe('useConsolContentLoaders 过期标记', () => {
  beforeEach(() => { apiGet.mockReset() })

  function loaders(publishable = true) {
    const report = {
      loading: ref(false), error: ref(''), rows: ref<any[]>([]), operationId: ref<string | null>(null),
      operationRevision: ref<number | null>(null), runId: ref<string | null>(null),
      rowDigest: ref<string | null>(null), notice: ref(''), stale: ref<any>(null), isRoot: ref(true),
    }
    const mode = ref<'published' | 'preview'>('published')
    const api = useConsolContentLoaders({
      projectId: () => 'p1', year: () => 2025, nodeKey: () => 'MID:consol', isStandalone: () => false,
      isPublishableReportNode: () => publishable, reportType: () => 'balance_sheet',
      reportTemplateType: () => 'soe', reportMode: mode as any, report: report as any,
      loadReportComments: () => {}, noteTemplateType: () => 'soe',
      note: { loading: ref(false), error: ref(''), tree: ref([]) },
    })
    return { api, report, mode }
  }

  it('过期结果照常渲染行，标记过期；缓存命中后过期标记不丢', async () => {
    apiGet.mockResolvedValue({
      rows: [{ row_code: 'BS-002' }], report_run_id: 'r1', operation_id: 'o1', operation_revision: 2,
      row_digest: 'd', stale: true, stale_reason: '子企业审定数已变化', stale_at: '2026-12-29T00:00:00Z',
      is_root: false, notice: '结果已过期：子企业审定数已变化；可以查看，不能导出或签字',
    })
    const { api, report } = loaders()
    await api.loadReport()
    expect(report.rows.value).toHaveLength(1)
    expect(report.stale.value).toEqual({ reason: '子企业审定数已变化', at: '2026-12-29T00:00:00Z' })
    expect(report.isRoot.value).toBe(false)
    expect(apiGet.mock.calls[0][1].params).toMatchObject({ node_key: 'MID:consol', mode: 'published' })

    report.stale.value = null
    await api.loadReport()
    expect(apiGet).toHaveBeenCalledTimes(1)
    expect(report.stale.value?.reason).toBe('子企业审定数已变化')
  })

  it('中间层节点保持正式模式；不可发布的节点强制预览', async () => {
    apiGet.mockResolvedValue({ rows: [], report_run_id: null })
    const yes = loaders(true)
    await yes.api.loadReport()
    expect(yes.mode.value).toBe('published')
    const no = loaders(false)
    await no.api.loadReport()
    expect(no.mode.value).toBe('preview')
  })

  it('409 时提示用后端原因（如该节点还没有正式结果）', async () => {
    apiGet.mockRejectedValue({ response: { status: 409, data: { detail: { message: '该节点还没有正式结果，请点「更新合并结果」生成' } } } })
    const { api, report } = loaders()
    await api.loadReport()
    expect(report.notice.value).toBe('该节点还没有正式结果，请点「更新合并结果」生成')
    expect(report.stale.value).toBeNull()
  })
})

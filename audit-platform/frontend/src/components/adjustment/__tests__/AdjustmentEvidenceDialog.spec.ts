/**
 * 调整证据弹窗（2026-11-30 浏览器实测两处缺陷）：
 *  1. 附件证据属性不完整时「关联证据」恒 422，平台没有补齐入口 ⇒ 重大 / 高风险调整永远批不了。
 *     现在就地补齐：属性不全时拦住关联、显示表单，保存后才可关联。
 *  2. 后端回执没有 `created` 字段（只有 idempotent_hit / replayed），新建也提示「该证据已关联」。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElMessage } from 'element-plus'

const api = vi.hoisted(() => ({
  listAttachments: vi.fn(),
  listMeta: vi.fn(),
  updateMeta: vi.fn(),
  queryRefs: vi.fn(),
  createRef: vi.fn(),
}))

vi.mock('@/services/commonApi', () => ({ listAttachments: api.listAttachments }))
vi.mock('@/services/attachmentEvidenceMetadataApi', async (orig) => ({
  ...(await orig<typeof import('@/services/attachmentEvidenceMetadataApi')>()),
  listAttachmentEvidenceMetadata: api.listMeta,
  updateAttachmentEvidenceMetadata: api.updateMeta,
}))
vi.mock('@/composables/useEvidenceRefs', async (orig) => {
  const { ref } = await import('vue')
  const real = await orig<typeof import('@/composables/useEvidenceRefs')>()
  return {
    ...real,
    useEvidenceRefs: () => ({
      loading: ref(false), error: ref(null), refs: ref([]),
      queryRefs: api.queryRefs, createRef: api.createRef, deactivateRef: vi.fn(),
    }),
  }
})

import AdjustmentEvidenceDialog from '../AdjustmentEvidenceDialog.vue'

const ATTACHMENT = { id: 'att-1', file_name: '收入截止证据.pdf', current_version_id: 'ver-1' }
const INCOMPLETE = {
  id: 'att-1', current_version_id: 'ver-1', file_name: '收入截止证据.pdf',
  source_type: null, provider: null, obtained_date: null, is_key_evidence: false,
  metadata_status: 'incomplete', metadata_missing: ['source_type', 'obtained_at', 'provider'],
}

async function openDialog() {
  const w = mount(AdjustmentEvidenceDialog, {
    props: { projectId: 'p1', year: 2025 },
    global: { plugins: [ElementPlus] },
    attachTo: document.body,
  })
  await (w.vm as any).open({ entry_group_id: 'g-3', content_revision: 2 })
  await flushPromises()
  return w
}

const linkButton = () => [...document.querySelectorAll('button')].find((b) => b.textContent?.trim() === '关联证据') as HTMLButtonElement

beforeEach(() => {
  document.body.innerHTML = ''
  api.listAttachments.mockReset().mockResolvedValue([ATTACHMENT])
  api.listMeta.mockReset().mockResolvedValue({ source_type_options: ['客户提供', '第三方获取', '自行编制'], items: [INCOMPLETE] })
  api.updateMeta.mockReset().mockResolvedValue({ ...INCOMPLETE, source_type: '客户提供', provider: '财务部', obtained_date: '2026-11-20', is_key_evidence: true, metadata_status: 'complete', metadata_missing: [] })
  api.queryRefs.mockReset().mockResolvedValue(null)
  api.createRef.mockReset().mockResolvedValue({ id: 'ref-1', idempotent_hit: false, command_root_id: 'c1' })
  vi.spyOn(ElMessage, 'success').mockImplementation((() => undefined) as any)
  vi.spyOn(ElMessage, 'error').mockImplementation((() => undefined) as any)
})

describe('AdjustmentEvidenceDialog 证据属性就地补齐', () => {
  it('属性不全 ⇒ 显示缺失项、拦住关联；保存属性只发四个字段，保存后可关联', async () => {
    const w = await openDialog()
    const vm = w.vm as any
    vm.selectedVersionId = 'ver-1'
    await flushPromises()
    expect(document.body.textContent).toContain('缺来源、取得日期、提供方')
    expect(linkButton().disabled).toBe(true)

    vm.metaForm.source_type = '客户提供'
    vm.metaForm.obtained_date = '2026-11-20'
    vm.metaForm.provider = '  财务部 '
    vm.metaForm.is_key_evidence = true
    await vm.saveMetadata()
    await flushPromises()
    expect(api.updateMeta).toHaveBeenCalledWith('att-1', {
      source_type: '客户提供', provider: '财务部', obtained_date: '2026-11-20', is_key_evidence: true,
    })
    expect(document.body.textContent).not.toContain('补齐后才能关联')

    vm.selectedVersionId = 'ver-1'
    await flushPromises()
    expect(linkButton().disabled).toBe(false)
    w.unmount()
  })

  it('属性没填全 ⇒ 不发保存请求', async () => {
    const w = await openDialog()
    const vm = w.vm as any
    vm.selectedVersionId = 'ver-1'
    vm.metaForm.source_type = '客户提供'
    await vm.saveMetadata()
    expect(api.updateMeta).not.toHaveBeenCalled()
    w.unmount()
  })

  it('新建引用提示「证据已关联」，命中已有引用提示「该证据已关联」', async () => {
    api.listMeta.mockResolvedValue({ source_type_options: [], items: [{ ...INCOMPLETE, metadata_status: 'complete', metadata_missing: [] }] })
    const w = await openDialog()
    const vm = w.vm as any
    vm.selectedVersionId = 'ver-1'
    await flushPromises()
    await vm.addRef()
    expect(ElMessage.success).toHaveBeenLastCalledWith('证据已关联')

    api.createRef.mockResolvedValue({ id: 'ref-1', idempotent_hit: true })
    vm.selectedVersionId = 'ver-1'
    await flushPromises()
    await vm.addRef()
    expect(ElMessage.success).toHaveBeenLastCalledWith('该证据已关联')
    w.unmount()
  })
})

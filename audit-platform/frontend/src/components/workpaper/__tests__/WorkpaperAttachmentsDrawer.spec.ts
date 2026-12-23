/**
 * WorkpaperAttachmentsDrawer — Wave 2 来源 tag + Wave 3 解除关联
 * spec: attachment-workpaper-linkage-convergence Task 3.2 / 4.2
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import ElementPlus, { ElMessage, ElMessageBox } from 'element-plus'
import WorkpaperAttachmentsDrawer from '../WorkpaperAttachmentsDrawer.vue'
import { useRoleContextStore } from '@/stores/roleContext'
import {
  SOURCE_LABEL,
  resolveSourceKeys,
  canUnlinkSources,
} from '../workpaperAttachmentSources'

const mockGet = vi.fn()
const mockDelete = vi.fn()
const mockApiPost = vi.fn()
vi.mock('@/services/apiProxy', () => ({
  api: {
    get: (...args: any[]) => mockGet(...args),
    delete: (...args: any[]) => mockDelete(...args),
    post: (...args: any[]) => mockApiPost(...args),
  },
}))

vi.mock('vue-router', () => ({
  useRouter: () => ({ push: vi.fn() }),
}))

const mockHttpPost = vi.fn()
vi.mock('@/utils/http', () => ({
  default: { post: (...args: any[]) => mockHttpPost(...args), get: vi.fn(), delete: vi.fn() },
  downloadFile: vi.fn(),
}))

vi.mock('@/utils/errorHandler', () => ({
  handleApiError: vi.fn(),
}))

vi.mock('element-plus', async () => {
  const actual = await vi.importActual<any>('element-plus')
  return {
    ...actual,
    ElMessage: { success: vi.fn(), error: vi.fn() },
    ElMessageBox: {
      confirm: vi.fn().mockResolvedValue(true),
    },
  }
})

vi.mock('@/components/extension/AttachmentPreview.vue', () => ({
  default: {
    template: `
      <div v-if="modelValue" class="att-preview-stub">
        <button type="button" data-testid="drawer-preview-close" @click="$emit('update:modelValue', false)">关闭预览</button>
      </div>
    `,
    props: ['modelValue', 'fileUrl', 'fileName', 'fileType'],
    emits: ['update:modelValue', 'close'],
  },
}))

const globalStubs = {
  'el-drawer': {
    template: '<div class="el-drawer"><slot /><slot name="footer" /></div>',
    props: ['modelValue', 'title', 'size'],
  },
  'el-tag': {
    template: '<span class="el-tag" :data-source="dataSource"><slot /></span>',
    props: ['type', 'size', 'effect', 'round', 'dataSource'],
  },
  'el-button': {
    template: '<button class="el-button" type="button" :class="$attrs.class" :aria-label="$attrs[\'aria-label\']" :title="$attrs.title" :disabled="disabled" @click="$emit(\'click\', $event)"><slot /></button>',
    props: ['type', 'circle', 'size', 'loading', 'disabled'],
  },
  'el-empty': { template: '<div class="el-empty">{{ description }}</div>', props: ['description'] },
  'el-alert': {
    template: '<div class="el-alert" :data-testid="$attrs[\'data-testid\']"><div class="el-alert__title"><slot name="title" />{{ title }}</div><slot /></div>',
    props: ['type', 'title', 'closable', 'showIcon'],
    inheritAttrs: false,
  },
  'el-tooltip': { template: '<span><slot /></span>', props: ['content', 'placement'] },
  'el-icon': { template: '<i><slot /></i>' },
  'el-select': {
    template: '<select class="el-select" :data-value="modelValue" :data-testid="$attrs[\'data-testid\']"><slot /></select>',
    props: ['modelValue', 'size', 'clearable', 'placeholder'],
    inheritAttrs: false,
  },
  'el-option': { template: '<option :value="value">{{ label }}</option>', props: ['label', 'value'] },
  // 放行弹窗本身见 EvidenceWaiverDialog.spec；这里只看抽屉传了什么、收到 waived 后是否重新加载
  EvidenceWaiverDialog: {
    template: `<div v-if="modelValue" class="waiver-dialog-stub" :data-project="projectId" :data-wp="wpId"
      :data-type="evidenceType" :data-label="label" :data-key="requirementKey" :data-level="level">
      <button type="button" data-testid="stub-waived"
        @click="$emit('waived', { requirement_key: requirementKey, evidence_type: evidenceType, waiver: null }); $emit('update:modelValue', false)">完成</button>
    </div>`,
    props: ['modelValue', 'projectId', 'wpId', 'evidenceType', 'label', 'requirementKey', 'level'],
    emits: ['update:modelValue', 'waived'],
  },
}

const sampleItems = [
  {
    id: 'a1',
    file_name: '回函.pdf',
    file_type: 'pdf',
    file_size: 1024,
    created_at: '2026-01-15T00:00:00Z',
    source: 'associated',
    sources: ['associated', 'confirmation'],
    association_type: 'evidence',
  },
  {
    id: 'a2',
    file_name: '引用件.pdf',
    file_type: 'pdf',
    file_size: 2048,
    created_at: '2026-01-16T00:00:00Z',
    source: 'referenced',
    sources: ['referenced'],
    association_type: null,
  },
  {
    id: 'a3',
    file_name: '纯函证.pdf',
    file_type: 'pdf',
    file_size: 512,
    created_at: '2026-01-17T00:00:00Z',
    source: 'confirmation',
    sources: ['confirmation'],
    association_type: null,
  },
]

describe('resolveSourceKeys / canUnlinkSources', () => {
  it('优先使用 sources 数组', () => {
    expect(resolveSourceKeys({ source: 'associated', sources: ['associated', 'confirmation'] })).toEqual([
      'associated',
      'confirmation',
    ])
  })

  it('无 sources 时回退 source', () => {
    expect(resolveSourceKeys({ source: 'referenced' })).toEqual(['referenced'])
  })

  it('空行返回空数组', () => {
    expect(resolveSourceKeys(null)).toEqual([])
    expect(resolveSourceKeys({})).toEqual([])
  })

  it('associated/referenced/行级证据可解除，纯函证不可', () => {
    expect(canUnlinkSources(['associated'])).toBe(true)
    expect(canUnlinkSources(['referenced'])).toBe(true)
    expect(canUnlinkSources(['evidence_link'])).toBe(true)
    expect(canUnlinkSources(['confirmation'])).toBe(false)
    expect(canUnlinkSources(['associated', 'confirmation'])).toBe(true)
  })
})

describe('SOURCE_LABEL', () => {
  it('覆盖各类来源文案', () => {
    expect(SOURCE_LABEL.associated.label).toBe('关联证据')
    expect(SOURCE_LABEL.referenced.label).toBe('底稿引用')
    expect(SOURCE_LABEL.confirmation.label).toBe('函证回函')
    expect(SOURCE_LABEL.evidence_link.label).toBe('行级证据')
    expect(SOURCE_LABEL.checklist.label).toBe('检查项证据')
  })
})

describe('WorkpaperAttachmentsDrawer', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockGet.mockResolvedValue({ items: sampleItems })
    mockDelete.mockResolvedValue({ ok: true })
  })

  it('按 sources 渲染来源 tag', async () => {
    const wrapper = mount(WorkpaperAttachmentsDrawer, {
      props: {
        modelValue: true,
        wpId: 'wp-1',
        projectId: 'proj-1',
        wpCode: 'E1-1',
      },
      global: { stubs: globalStubs },
    })

    await flushPromises()

    const text = wrapper.text()
    expect(text).toContain('关联证据')
    expect(text).toContain('函证回函')
    expect(text).toContain('底稿引用')
    expect(text).toContain('回函.pdf')
    expect(wrapper.findAll('.wp-att-source-tag').length).toBeGreaterThanOrEqual(3)
  })

  it('canEdit=false 时不显示解除按钮', async () => {
    const wrapper = mount(WorkpaperAttachmentsDrawer, {
      props: {
        modelValue: true,
        wpId: 'wp-1',
        projectId: 'proj-1',
        canEdit: false,
      },
      global: { stubs: globalStubs },
    })
    await flushPromises()
    expect(wrapper.findAll('.wp-att-unlink-btn').length).toBe(0)
  })

  it('canEdit=true 时仅对 associated/referenced 显示解除按钮', async () => {
    const wrapper = mount(WorkpaperAttachmentsDrawer, {
      props: {
        modelValue: true,
        wpId: 'wp-1',
        projectId: 'proj-1',
        canEdit: true,
      },
      global: { stubs: globalStubs },
    })
    await flushPromises()
    // a1 associated + a2 referenced → 2；a3 confirmation-only → 无
    expect(wrapper.findAll('.wp-att-unlink-btn').length).toBe(2)
    expect(wrapper.find('[data-testid="confirmation-unlink-tip"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('行级证据')
    expect(wrapper.text()).toContain('上传并关联到本底稿')
  })

  it('解除关联成功后重新加载列表', async () => {
    mockGet
      .mockResolvedValueOnce({ items: sampleItems })
      .mockResolvedValueOnce({ items: sampleItems.slice(1) })

    const wrapper = mount(WorkpaperAttachmentsDrawer, {
      props: {
        modelValue: true,
        wpId: 'wp-1',
        projectId: 'proj-1',
        canEdit: true,
      },
      global: { stubs: globalStubs },
    })
    await flushPromises()

    const btn = wrapper.find('.wp-att-unlink-btn')
    await btn.trigger('click')
    await flushPromises()

    expect(mockDelete).toHaveBeenCalledWith(
      '/api/working-papers/wp-1/attachments/a1/link',
    )
    // immediate load + 解除后 reload（Vue watch 可能额外触发一次）
    expect(mockGet.mock.calls.length).toBeGreaterThanOrEqual(2)
  })

  it('有 evidence_requirements 时展示应收集清单与缺证据提示', async () => {
    mockGet.mockResolvedValue({
      items: sampleItems,
      evidence_requirements: [
        { type: 'bank_statement', label: '银行对账单', satisfied: true },
        { type: 'confirmation', label: '银行询证函回函', satisfied: false },
      ],
    })

    const wrapper = mount(WorkpaperAttachmentsDrawer, {
      props: {
        modelValue: true,
        wpId: 'wp-1',
        projectId: 'proj-1',
      },
      global: { stubs: globalStubs },
    })
    await flushPromises()

    const panel = wrapper.find('[data-testid="evidence-requirements"]')
    expect(panel.exists()).toBe(true)
    expect(panel.text()).toContain('银行对账单')
    expect(panel.text()).toContain('缺「银行询证函回函」证据')
    // 旧响应不带级别按必传（spec attachment-evidence-policy-closure R1.1）；原文案「不阻断编制」随 R4 改掉
    expect(panel.find('[data-testid="evidence-summary"]').text())
      .toBe('必传证据缺 1 类：签字、导出和归档前必须补齐或由合伙人标记')
    expect(panel.text()).not.toContain('不阻断编制')
  })

  it('无 evidence_requirements 时不展示应收集清单', async () => {
    mockGet.mockResolvedValue({ items: sampleItems })

    const wrapper = mount(WorkpaperAttachmentsDrawer, {
      props: {
        modelValue: true,
        wpId: 'wp-1',
        projectId: 'proj-1',
      },
      global: { stubs: globalStubs },
    })
    await flushPromises()
    expect(wrapper.find('[data-testid="evidence-requirements"]').exists()).toBe(false)
  })

  it('stale_info.has_stale 时展示失效提示（分级）', async () => {
    mockGet.mockResolvedValue({
      items: sampleItems,
      stale_info: {
        has_stale: true,
        level: 'definite',
        items: [{ label: '证据引用已失效', reason: 'ref_inactive' }],
        project_id: 'proj-1',
      },
    })

    const wrapper = mount(WorkpaperAttachmentsDrawer, {
      props: {
        modelValue: true,
        wpId: 'wp-1',
        projectId: 'proj-1',
      },
      global: { stubs: globalStubs },
    })
    await flushPromises()
    const tip = wrapper.find('[data-testid="stale-info"]')
    expect(tip.exists()).toBe(true)
    expect(tip.text()).toContain('明确失效')
    expect(tip.text()).toContain('治理中心')
  })

  it('无 stale 时不展示失效提示', async () => {
    mockGet.mockResolvedValue({
      items: sampleItems,
      stale_info: { has_stale: false, level: null, items: [] },
    })

    const wrapper = mount(WorkpaperAttachmentsDrawer, {
      props: {
        modelValue: true,
        wpId: 'wp-1',
        projectId: 'proj-1',
      },
      global: { stubs: globalStubs },
    })
    await flushPromises()
    expect(wrapper.find('[data-testid="stale-info"]').exists()).toBe(false)
  })

  // ── spec attachment-evidence-intake 需求 5.2 / 5.3 ──

  async function chooseFile(wrapper: ReturnType<typeof mount>, name = '回函.pdf') {
    const input = wrapper.find('input[type="file"]')
    const file = new File(['%PDF-1.4'], name, { type: 'application/pdf' })
    Object.defineProperty(input.element, 'files', { value: [file], configurable: true })
    await input.trigger('change')
    await flushPromises()
  }

  it('缺省预选第一类未满足的声明类型；「上传此类证据」按该类走证据入口', async () => {
    mockGet.mockResolvedValue({
      items: sampleItems,
      evidence_requirements: [
        { type: 'bank_statement', label: '银行对账单', satisfied: true },
        { type: 'confirmation', label: '银行询证函回函', satisfied: false },
      ],
    })
    mockHttpPost.mockResolvedValue({ data: { attachment: { id: 'new-1' }, evidence_link: null } })
    const wrapper = mount(WorkpaperAttachmentsDrawer, {
      props: { modelValue: true, wpId: 'wp-1', projectId: 'proj-1', canEdit: true },
      global: { stubs: globalStubs },
    })
    await flushPromises()
    expect(wrapper.find('[data-testid="evidence-type-select"]').attributes('data-value')).toBe('confirmation')

    const quick = wrapper.findAll('.wp-att-evidence-req__upload')
    expect(quick.map((b) => b.attributes('data-type'))).toEqual(['confirmation'])
    await quick[0].trigger('click')
    await chooseFile(wrapper)

    expect(mockHttpPost).toHaveBeenCalledTimes(1)
    const [url, form] = mockHttpPost.mock.calls[0]
    expect(url).toBe('/api/projects/proj-1/workpapers/wp-1/evidence/upload')
    expect((form as FormData).get('evidence_type')).toBe('confirmation')
    expect((form as FormData).has('sheet_name')).toBe(false)
    expect((form as FormData).has('cell_ref')).toBe(false)
  })

  it('无声明时工具栏上传不带类型（交给后端按底稿缺省）', async () => {
    mockGet.mockResolvedValue({ items: sampleItems })
    mockHttpPost.mockResolvedValue({ data: { attachment: { id: 'new-2' }, evidence_link: null } })
    const wrapper = mount(WorkpaperAttachmentsDrawer, {
      props: { modelValue: true, wpId: 'wp-1', projectId: 'proj-1', canEdit: true },
      global: { stubs: globalStubs },
    })
    await flushPromises()
    expect(wrapper.find('[data-testid="evidence-type-select"]').attributes('data-value')).toBe('')
    await wrapper.find('[data-testid="wp-att-upload"]').trigger('click')
    await chooseFile(wrapper, '凭证.pdf')
    const form = mockHttpPost.mock.calls[0][1] as FormData
    expect(form.has('evidence_type')).toBe(false)
    expect((form.get('file') as File).name).toBe('凭证.pdf')
  })

  it('行级证据显示来源与位置，可解除', async () => {
    mockGet.mockResolvedValue({
      items: [{
        id: 'r1', file_name: '行证据.pdf', file_type: 'pdf', file_size: 10, created_at: '2026-10-27T00:00:00Z',
        source: 'evidence_link', sources: ['evidence_link'], association_type: null,
        evidence_positions: [
          { link_id: 'l1', sheet_name: 'D2A', cell_ref: 'item:3', page_ref: null },
          { link_id: 'l2', sheet_name: 'D2A', cell_ref: 'B7', page_ref: '2' },
        ],
      }],
    })
    const wrapper = mount(WorkpaperAttachmentsDrawer, {
      props: { modelValue: true, wpId: 'wp-1', projectId: 'proj-1', canEdit: true },
      global: { stubs: globalStubs },
    })
    await flushPromises()
    expect(wrapper.find('[data-source="evidence_link"]').text()).toBe('行级证据')
    expect(wrapper.find('[data-testid="evidence-positions"]').text()).toBe('行级位置：D2A · 第 3 项、D2A · B7 · 第 2 页')
    expect(wrapper.findAll('.wp-att-unlink-btn').length).toBe(1)
  })
})

describe('WorkpaperAttachmentsDrawer — 图标按钮可读名与空态（spec attachment-evidence-intake 走查补）', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockDelete.mockResolvedValue({ ok: true })
  })

  it('行内图标按钮带含文件名的 aria-label（只有悬浮提示时读屏读不到）', async () => {
    mockGet.mockResolvedValue({ items: sampleItems })
    const wrapper = mount(WorkpaperAttachmentsDrawer, {
      props: { modelValue: true, wpId: 'wp-1', projectId: 'proj-1', canEdit: true },
      global: { stubs: globalStubs },
    })
    await flushPromises()
    const labels = wrapper.findAll('button[aria-label]').map((b) => b.attributes('aria-label'))
    expect(labels).toEqual(expect.arrayContaining([
      '预览 回函.pdf', '下载 回函.pdf', '解除关联 回函.pdf', '在附件管理中查看 回函.pdf', '预览 纯函证.pdf',
    ]))
    // 纯函证不可解除 ⇒ 没有它的「解除关联」可读名
    expect(labels).not.toContain('解除关联 纯函证.pdf')
  })

  it('预览按钮可用键盘聚焦，关闭预览后焦点回到触发按钮', async () => {
    mockGet.mockResolvedValue({ items: sampleItems })
    const wrapper = mount(WorkpaperAttachmentsDrawer, {
      attachTo: document.body,
      props: { modelValue: true, wpId: 'wp-1', projectId: 'proj-1', canEdit: true },
      global: { stubs: globalStubs },
    })
    await flushPromises()

    const preview = wrapper.find('button[aria-label="预览 回函.pdf"]')
    expect(preview.attributes('type')).toBe('button')
    expect(preview.attributes('aria-label')).toBe('预览 回函.pdf')
    ;(preview.element as HTMLElement).focus()
    await preview.trigger('click')
    expect(wrapper.find('[data-testid="drawer-preview-close"]').exists()).toBe(true)
    const close = wrapper.find('[data-testid="drawer-preview-close"]')
    ;(close.element as HTMLElement).focus()
    await close.trigger('click')
    await flushPromises()
    expect(document.activeElement).toBe(preview.element)
    wrapper.unmount()
  })

  it('无附件：可编辑时提示在上方上传，只读时不提上传', async () => {
    mockGet.mockResolvedValue({ items: [] })
    const editable = mount(WorkpaperAttachmentsDrawer, {
      props: { modelValue: true, wpId: 'wp-1', projectId: 'proj-1', canEdit: true },
      global: { stubs: globalStubs },
    })
    await flushPromises()
    expect(editable.find('.el-empty').text()).toBe('本底稿暂无关联附件，可在上方选择证据类型后上传')

    const readonly = mount(WorkpaperAttachmentsDrawer, {
      props: { modelValue: true, wpId: 'wp-1', projectId: 'proj-1', canEdit: false },
      global: { stubs: globalStubs },
    })
    await flushPromises()
    expect(readonly.find('.el-empty').text()).toBe('本底稿暂无关联附件')
  })
})

describe('WorkpaperAttachmentsDrawer — 函证逐笔判定（spec attachment-confirmation-evidence-loop 需求 6.2）', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockDelete.mockResolvedValue({ ok: true })
  })

  const breakdownReq = (missingItems: Array<{ confirmation_id: string; counterparty: string | null; reason: string }>, extra: Record<string, number>) => ({
    type: 'confirmation',
    label: '函证回函件',
    satisfied: missingItems.length === 0,
    breakdown: { missing: missingItems.length, missing_items: missingItems, ...extra },
  })

  it('有逐笔判定：显示汇总与缺证据清单，不给整稿「上传此类证据」，也不作缺省上传类型', async () => {
    mockGet.mockResolvedValue({
      items: sampleItems,
      evidence_requirements: [
        breakdownReq(
          [
            { confirmation_id: 'c3', counterparty: '乙公司', reason: '未回函且未做替代程序' },
            { confirmation_id: 'c4', counterparty: null, reason: '未发函' },
          ],
          { total: 4, replied: 1, alternative: 1 },
        ),
      ],
    })
    const wrapper = mount(WorkpaperAttachmentsDrawer, {
      props: { modelValue: true, wpId: 'wp-1', projectId: 'proj-1', wpCode: 'D0-5', canEdit: true },
      global: { stubs: globalStubs },
    })
    await flushPromises()

    const block = wrapper.find('[data-testid="confirmation-breakdown"]')
    expect(block.exists()).toBe(true)
    expect(block.find('.wp-att-breakdown__summary').text()).toBe('共 4 笔：已回函 1、替代程序 1、缺证据 2')
    expect(block.findAll('.wp-att-breakdown__missing li').map((li) => li.text())).toEqual([
      '乙公司：未回函且未做替代程序',
      '（未填函证对象）：未发函',
    ])
    expect(block.find('.wp-att-breakdown__hint').text()).toBe('请在函证中心上传回函，或在替代程序页对应行上传单据')
    expect(wrapper.text()).toContain('缺「函证回函件」证据')
    expect(wrapper.findAll('.wp-att-evidence-req__upload')).toHaveLength(0)
    expect(wrapper.find('[data-testid="evidence-type-select"]').attributes('data-value')).toBe('')
  })

  it('逐笔全部有证据：判满足，只显示汇总', async () => {
    mockGet.mockResolvedValue({
      items: sampleItems,
      evidence_requirements: [breakdownReq([], { total: 3, replied: 2, alternative: 1 })],
    })
    const wrapper = mount(WorkpaperAttachmentsDrawer, {
      props: { modelValue: true, wpId: 'wp-1', projectId: 'proj-1', wpCode: 'D0-1', canEdit: true },
      global: { stubs: globalStubs },
    })
    await flushPromises()

    const block = wrapper.find('[data-testid="confirmation-breakdown"]')
    expect(block.find('.wp-att-breakdown__summary').text()).toBe('共 3 笔：已回函 2、替代程序 1、缺证据 0')
    expect(block.find('.wp-att-breakdown__missing').exists()).toBe(false)
    expect(block.find('.wp-att-breakdown__hint').exists()).toBe(false)
    expect(wrapper.find('[data-testid="evidence-requirements"]').text()).toContain('✓ 函证回函件')
  })

  it('只缺律师函（A12-1）：提示到函证中心卡片上传，不提替代程序页', async () => {
    mockGet.mockResolvedValue({
      items: [],
      evidence_requirements: [{
        type: 'confirmation', label: '律师询证函回函', satisfied: false,
        breakdown: { total: 1, replied: 0, alternative: 0, missing: 1,
          missing_items: [{ confirmation_id: 'L1', counterparty: '某律师事务所', confirm_type: 'legal', reason: '未回函且未做替代程序' }] },
      }],
    })
    const wrapper = mount(WorkpaperAttachmentsDrawer, {
      props: { modelValue: true, wpId: 'wp-1', projectId: 'proj-1', wpCode: 'A12-1', canEdit: true },
      global: { stubs: globalStubs },
    })
    await flushPromises()
    expect(wrapper.find('.wp-att-breakdown__hint').text()).toBe('请在本底稿「函证中心」卡片上传律师回函')
  })

  it('没有逐笔判定（工作簿未登记函证）时沿用原显示与整稿上传', async () => {
    mockGet.mockResolvedValue({
      items: sampleItems,
      evidence_requirements: [{ type: 'confirmation', label: '函证回函件', satisfied: false }],
    })
    const wrapper = mount(WorkpaperAttachmentsDrawer, {
      props: { modelValue: true, wpId: 'wp-1', projectId: 'proj-1', wpCode: 'D0', canEdit: true },
      global: { stubs: globalStubs },
    })
    await flushPromises()
    expect(wrapper.find('[data-testid="confirmation-breakdown"]').exists()).toBe(false)
    expect(wrapper.findAll('.wp-att-evidence-req__upload').map((b) => b.attributes('data-type'))).toEqual(['confirmation'])
    expect(wrapper.find('[data-testid="evidence-type-select"]').attributes('data-value')).toBe('confirmation')
  })
})

describe('WorkpaperAttachmentsDrawer — 抽凭样本逐笔统计（spec attachment-voucher-evidence-binding 需求 5.2）', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  const voucherReq = (samples: Record<string, unknown>, satisfied = true) => ({
    type: 'voucher', label: '凭证 / 原始单据', satisfied, samples,
  })

  it('「凭证」类声明带样本统计：显示汇总、缺证据样本与补救提示；是否满足照后端判定', async () => {
    mockGet.mockResolvedValue({
      items: sampleItems,
      evidence_requirements: [voucherReq({
        total: 3, with_evidence: 1, missing: 2, truncated: false,
        missing_items: [
          { voucher_key: 'k1', label: '2025-01-07 记-0003', phase: 'final', source: '抽凭' },
          { voucher_key: 'k2', label: '0004', phase: null, source: '挂凭', reason: '旧登记缺凭证日期，无法对应到凭证' },
        ],
      })],
    })
    const wrapper = mount(WorkpaperAttachmentsDrawer, {
      props: { modelValue: true, wpId: 'wp-1', projectId: 'proj-1', wpCode: 'D2-4', canEdit: true },
      global: { stubs: globalStubs },
    })
    await flushPromises()
    const block = wrapper.find('[data-testid="voucher-samples"]')
    expect(block.find('.wp-att-breakdown__summary').text()).toBe('登记抽凭样本 3 笔：已取得凭证证据 1、缺 2')
    expect(block.findAll('.wp-att-breakdown__missing li').map((li) => li.text())).toEqual([
      '2025-01-07 记-0003',
      '0004（旧登记缺凭证日期，无法对应到凭证）',
    ])
    expect(block.find('.wp-att-breakdown__hint').text()).toBe('在凭证检查表该行「来源」列的 📎 上传或引用其他底稿已有的原件')
    expect(wrapper.find('[data-testid="evidence-requirements"]').text()).toContain('✓ 凭证 / 原始单据')
  })

  it('缺证据样本超过上限只列前若干笔并写明共几笔；全部有证据只显示汇总；无样本统计不显示', async () => {
    mockGet.mockResolvedValueOnce({
      items: sampleItems,
      evidence_requirements: [voucherReq({
        total: 80, with_evidence: 20, missing: 60, truncated: true,
        missing_items: [{ voucher_key: 'k1', label: '2025-01-07 记-0003' }],
      }, false)],
    })
    const many = mount(WorkpaperAttachmentsDrawer, {
      props: { modelValue: true, wpId: 'wp-1', projectId: 'proj-1', canEdit: true }, global: { stubs: globalStubs },
    })
    await flushPromises()
    expect(many.findAll('[data-testid="voucher-samples"] li').map((li) => li.text())).toEqual(['2025-01-07 记-0003', '……共 60 笔'])

    mockGet.mockResolvedValueOnce({
      items: sampleItems,
      evidence_requirements: [voucherReq({ total: 2, with_evidence: 2, missing: 0, truncated: false, missing_items: [] })],
    })
    const done = mount(WorkpaperAttachmentsDrawer, {
      props: { modelValue: true, wpId: 'wp-1', projectId: 'proj-1', canEdit: true }, global: { stubs: globalStubs },
    })
    await flushPromises()
    const block = done.find('[data-testid="voucher-samples"]')
    expect(block.find('.wp-att-breakdown__summary').text()).toBe('登记抽凭样本 2 笔：已取得凭证证据 2、缺 0')
    expect(block.find('.wp-att-breakdown__missing').exists()).toBe(false)
    expect(block.find('.wp-att-breakdown__hint').exists()).toBe(false)

    mockGet.mockResolvedValueOnce({ items: sampleItems, evidence_requirements: [{ type: 'voucher', label: '凭证 / 原始单据', satisfied: false }] })
    const none = mount(WorkpaperAttachmentsDrawer, {
      props: { modelValue: true, wpId: 'wp-1', projectId: 'proj-1', canEdit: true }, global: { stubs: globalStubs },
    })
    await flushPromises()
    expect(none.find('[data-testid="voucher-samples"]').exists()).toBe(false)
  })
})

describe('WorkpaperAttachmentsDrawer — 主列表失败态与请求生命周期', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('加载失败不伪装成空态，重试后恢复且卸载会取消请求', async () => {
    let reject!: (error: unknown) => void
    mockGet.mockImplementationOnce(() => new Promise((_resolve, fail) => { reject = fail }))
    const wrapper = mount(WorkpaperAttachmentsDrawer, {
      props: { modelValue: true, wpId: 'wp-1', projectId: 'proj-1' },
      global: { stubs: globalStubs },
    })
    await flushPromises()
    const signal = mockGet.mock.calls[0][1].signal as AbortSignal
    expect(signal).toBeInstanceOf(AbortSignal)
    wrapper.unmount()
    expect(signal.aborted).toBe(true)
    reject(Object.assign(new Error('已取消'), { name: 'CanceledError' }))

    mockGet.mockReset()
    mockGet.mockRejectedValueOnce(Object.assign(new Error('500'), { response: { status: 500 } }))
    const retryWrapper = mount(WorkpaperAttachmentsDrawer, {
      props: { modelValue: true, wpId: 'wp-1', projectId: 'proj-1' },
      global: { stubs: globalStubs },
    })
    await flushPromises()
    expect(retryWrapper.find('[data-testid="wp-att-load-error"]').exists()).toBe(true)
    expect(retryWrapper.text()).toContain('本底稿附件加载失败')
    expect(retryWrapper.text()).not.toContain('本底稿暂无关联附件')
    mockGet.mockResolvedValueOnce({ items: sampleItems })
    await retryWrapper.find('[data-testid="wp-att-retry"]').trigger('click')
    await flushPromises()
    expect(retryWrapper.text()).toContain('回函.pdf')
  })

  it('上传按钮在列表加载或上传请求进行时不可重复触发', async () => {
    const deferredUpload = new Promise(() => {})
    mockGet.mockResolvedValueOnce({ items: sampleItems })
    mockHttpPost.mockReturnValue(deferredUpload)
    const wrapper = mount(WorkpaperAttachmentsDrawer, {
      props: { modelValue: true, wpId: 'wp-1', projectId: 'proj-1', canEdit: true },
      global: { stubs: globalStubs },
    })
    await flushPromises()
    const button = wrapper.find('[data-testid="wp-att-upload"]')
    expect(button.attributes('disabled')).toBeUndefined()
    await button.trigger('click')
    const input = wrapper.find('input[type="file"]')
    const file = new File(['x'], '证据.pdf', { type: 'application/pdf' })
    Object.defineProperty(input.element, 'files', { value: [file], configurable: true })
    await input.trigger('change')
    await flushPromises()
    expect(wrapper.find('[data-testid="wp-att-upload"]').attributes('disabled')).toBeDefined()
  })
})

describe('WorkpaperAttachmentsDrawer — 证据级别、同组共用与合伙人放行（spec attachment-evidence-policy-closure 任务 4）', () => {
  const WAIVED_AT = '2026-12-22T10:30:00+08:00'
  // 本底稿 F2-3：盘点记录由组内别的 5 张提供；凭证由本底稿自己提供；签字件已放行；函证缺（阻断）；合同缺（建议）
  const policyReqs = () => [
    { type: 'stocktake', label: '存货盘点记录', level: 'required', requirement_key: 'F2', satisfied: true,
      provided_by: ['F2-1', 'F2-10', 'F2-11', 'F2-5', 'F2-9'], waiver: null, waivable: true, blocking: false },
    { type: 'confirmation', label: '函证回函件', level: 'required', requirement_key: 'F2', satisfied: false,
      provided_by: [], waiver: null, waivable: true, blocking: true },
    { type: 'signed', label: '签字件', level: 'required', requirement_key: 'F2', satisfied: false, provided_by: [],
      waiver: { kind: 'offline', kind_label: '线下留存', reason: '签字原件存放于客户档案室备查', waived_role: 'partner',
        waived_by: 'u-1', waived_at: WAIVED_AT },
      waivable: true, blocking: false },
    { type: 'contract', label: '合同或权属证明', level: 'recommended', requirement_key: 'F2', satisfied: false,
      provided_by: [], waiver: null, waivable: true, blocking: false },
    { type: 'voucher', label: '凭证 / 原始单据', level: 'recommended', requirement_key: 'F2', satisfied: true,
      provided_by: ['F2-3'], waiver: null, waivable: true, blocking: false },
  ]
  const forbidden = () => Object.assign(new Error('403'), {
    response: { status: 403, data: { detail: { error_code: 'EVIDENCE_WAIVER_PARTNER_REQUIRED', message: '证据放行只允许项目合伙人、签字合伙人或管理员操作' } } },
  })

  /** 后端在附件视图顶层下发的放行权限（与放行写路径同一判定）；抽屉的放行 / 撤销入口只认它 */
  const CAN_WAIVE = { can_waive_evidence: true }

  async function mountWith(reqs: unknown[], props: Record<string, unknown> = {}, extra: Record<string, unknown> = {}) {
    mockGet.mockResolvedValue({ items: sampleItems, evidence_requirements: reqs, ...extra })
    const wrapper = mount(WorkpaperAttachmentsDrawer, {
      props: { modelValue: true, wpId: 'wp-1', projectId: 'proj-1', wpCode: 'F2-3', ...props },
      global: { stubs: globalStubs },
    })
    await flushPromises()
    return wrapper
  }

  const item = (wrapper: ReturnType<typeof mount>, type: string) =>
    wrapper.find(`.wp-att-evidence-req__item[data-type="${type}"]`)
  const dataTypes = (wrapper: ReturnType<typeof mount>, cls: string) =>
    wrapper.findAll(`.${cls}`).map((b) => b.attributes('data-type'))

  beforeEach(() => {
    vi.clearAllMocks()
    mockDelete.mockResolvedValue({ requirement_key: 'F2', evidence_type: 'signed', revoked: true })
  })

  it('每行标「必传 / 建议」；组内别的底稿提供时写「已在 X 提供」；放行写方式、理由、角色与时间', async () => {
    const wrapper = await mountWith(policyReqs())
    expect(wrapper.findAll('.wp-att-evidence-req__level').map((t) => t.text())).toEqual(['必传', '必传', '必传', '建议', '建议'])

    expect(item(wrapper, 'stocktake').text()).toContain('✓ 存货盘点记录')
    expect(item(wrapper, 'stocktake').find('[data-testid="evidence-provided-by"]').text()).toBe('已在 F2-1、F2-10、F2-11 等 5 张提供')
    // 本底稿自己提供的不写「已在 X 提供」
    expect(item(wrapper, 'voucher').text()).toContain('✓ 凭证 / 原始单据')
    expect(item(wrapper, 'voucher').find('[data-testid="evidence-provided-by"]').exists()).toBe(false)

    const signed = item(wrapper, 'signed')
    expect(signed.text()).toContain('签字件（已放行）')
    expect(signed.find('[data-testid="evidence-waiver"]').text())
      .toBe(`线下留存 · 签字原件存放于客户档案室备查 · 合伙人 · ${new Date(WAIVED_AT).toLocaleString('zh-CN')}`)
    expect(signed.classes()).not.toContain('is-blocking')
  })

  it('必传缺的行醒目（阻断）、建议缺的行弱提示；顶部说明分两句', async () => {
    const wrapper = await mountWith(policyReqs())
    const confirmation = item(wrapper, 'confirmation')
    expect(confirmation.classes()).toContain('is-blocking')
    expect(confirmation.find('.wp-att-evidence-req__miss').text()).toBe('⚠ 缺「函证回函件」证据')
    const contract = item(wrapper, 'contract')
    expect(contract.classes()).not.toContain('is-blocking')
    expect(contract.find('.wp-att-evidence-req__weak').text()).toBe('建议补充「合同或权属证明」')
    expect(contract.find('.wp-att-evidence-req__miss').exists()).toBe(false)
    expect(wrapper.find('[data-testid="evidence-summary"]').text())
      .toBe('必传证据缺 1 类：签字、导出和归档前必须补齐或由合伙人标记；建议补充 1 类，只提示')
  })

  it('只有建议项缺时只写「建议补充」；全部满足或已放行时没有顶部说明', async () => {
    const reqs = policyReqs().filter((r) => r.type !== 'confirmation')
    const suggestOnly = await mountWith(reqs)
    expect(suggestOnly.find('[data-testid="evidence-summary"]').text()).toBe('建议补充 1 类，只提示')

    const allDone = await mountWith(reqs.filter((r) => r.type !== 'contract'))
    expect(allDone.find('[data-testid="evidence-summary"]').exists()).toBe(false)
  })

  it('已放行的不再给「上传此类证据」、也不作缺省上传类型；缺省优先预选必传缺的', async () => {
    const wrapper = await mountWith(policyReqs(), { canEdit: true })
    expect(dataTypes(wrapper, 'wp-att-evidence-req__upload')).toEqual(['confirmation', 'contract'])
    expect(wrapper.find('[data-testid="evidence-type-select"]').attributes('data-value')).toBe('confirmation')

    const recommendedFirst = [policyReqs()[3], policyReqs()[1]]
    const second = await mountWith(recommendedFirst, { canEdit: true })
    expect(second.find('[data-testid="evidence-type-select"]').attributes('data-value')).toBe('confirmation')
  })

  it('有放行权限时：未满足且可放行的行有「标记线下留存或不适用」，已放行的行有「撤销放行」；函证逐笔判定的行没有', async () => {
    const reqs = [
      ...policyReqs(),
      { type: 'bank_statement', label: '银行对账单', level: 'required', requirement_key: 'F2', satisfied: false, provided_by: [],
        waiver: null, waivable: false, blocking: true, breakdown: { total: 1, replied: 0, alternative: 0, missing: 1, missing_items: [] } },
    ]
    const wrapper = await mountWith(reqs, {}, CAN_WAIVE)
    expect(dataTypes(wrapper, 'wp-att-evidence-req__waive')).toEqual(['confirmation', 'contract'])
    expect(dataTypes(wrapper, 'wp-att-evidence-req__revoke')).toEqual(['signed'])
  })

  it('放行 / 撤销入口只认响应里的 can_waive_evidence：为 true 显示，false、缺省或非布尔值隐藏；不看前端角色上下文', async () => {
    const roleCtx = useRoleContextStore()
    const visible = (w: ReturnType<typeof mount>) => w.findAll('.wp-att-evidence-req__waive, .wp-att-evidence-req__revoke').length > 0
    // 角色上下文故意给反的：跨项目最高角色是合伙人 / 管理员也不显示，审计员也照样显示（判定以后端为准）
    for (const [extra, effectiveRole, expected] of [
      [{ can_waive_evidence: true }, 'auditor', true],
      [{ can_waive_evidence: false }, 'partner', false],
      [{}, 'admin', false],
      [{ can_waive_evidence: 'true' }, 'partner', false],
    ] as const) {
      roleCtx.effectiveRole = effectiveRole
      roleCtx.projects = [{ project_id: 'proj-1', project_name: '', client_name: '', role: effectiveRole, permission_level: 'edit' }]
      const wrapper = await mountWith(policyReqs(), {}, { ...extra })
      expect({ extra, visible: visible(wrapper) }).toEqual({ extra, visible: expected })
      wrapper.unmount()
    }
  })

  it('重新加载失败时放行 / 撤销入口一并收起（不在过期的要求行上给操作）', async () => {
    const wrapper = await mountWith(policyReqs(), {}, CAN_WAIVE)
    expect(dataTypes(wrapper, 'wp-att-evidence-req__revoke')).toEqual(['signed'])
    mockGet.mockRejectedValueOnce(Object.assign(new Error('500'), { response: { status: 500 } }))
    await wrapper.find('.wp-att-evidence-req__waive[data-type="confirmation"]').trigger('click')
    await wrapper.find('[data-testid="stub-waived"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="wp-att-load-error"]').exists()).toBe(true)
    expect(wrapper.findAll('.wp-att-evidence-req__waive, .wp-att-evidence-req__revoke')).toHaveLength(0)
  })

  it('点「标记线下留存或不适用」打开放行弹窗并带上项目、底稿、证据类型、声明键与级别；标记完成后重新加载', async () => {
    const wrapper = await mountWith(policyReqs(), {}, CAN_WAIVE)
    expect(wrapper.find('.waiver-dialog-stub').exists()).toBe(false)
    await wrapper.find('.wp-att-evidence-req__waive[data-type="confirmation"]').trigger('click')
    const dialog = wrapper.find('.waiver-dialog-stub')
    expect(dialog.exists()).toBe(true)
    expect([dialog.attributes('data-project'), dialog.attributes('data-wp'), dialog.attributes('data-type'),
      dialog.attributes('data-label'), dialog.attributes('data-key'), dialog.attributes('data-level')])
      .toEqual(['proj-1', 'wp-1', 'confirmation', '函证回函件', 'F2', 'required'])
    const before = mockGet.mock.calls.length
    await dialog.find('[data-testid="stub-waived"]').trigger('click')
    await flushPromises()
    expect(mockGet.mock.calls.length).toBe(before + 1)
    expect(mockGet.mock.calls.at(-1)![0]).toBe('/api/working-papers/wp-1/attachments')
    expect(wrapper.find('.waiver-dialog-stub').exists()).toBe(false)
  })

  it('放行走真实弹窗：选方式、写理由后 POST 放行端点，成功后重新加载', async () => {
    mockGet.mockResolvedValue({ items: sampleItems, evidence_requirements: policyReqs(), ...CAN_WAIVE })
    mockApiPost.mockResolvedValueOnce({ requirement_key: 'F2', evidence_type: 'confirmation', waiver: null })
    const wrapper = mount(WorkpaperAttachmentsDrawer, {
      attachTo: document.body,
      props: { modelValue: true, wpId: 'wp-1', projectId: 'proj-1', wpCode: 'F2-3' },
      global: { plugins: [ElementPlus], stubs: { ...globalStubs, EvidenceWaiverDialog: false } },
    })
    await flushPromises()
    await wrapper.find('.wp-att-evidence-req__waive[data-type="confirmation"]').trigger('click')
    await flushPromises()
    const radio = document.body.querySelector('[data-kind="offline"] input') as HTMLInputElement
    radio.click()
    const reasonEl = document.body.querySelector('[data-testid="evidence-waiver-reason"]') as HTMLElement
    const box = (reasonEl.tagName === 'TEXTAREA' ? reasonEl : reasonEl.querySelector('textarea')) as HTMLTextAreaElement
    box.value = '回函原件由客户寄回后存放于档案室'
    box.dispatchEvent(new Event('input'))
    await flushPromises()
    const before = mockGet.mock.calls.length
    ;(document.body.querySelector('[data-testid="evidence-waiver-submit"]') as HTMLButtonElement).click()
    await flushPromises()
    expect(mockApiPost).toHaveBeenCalledWith('/api/projects/proj-1/evidence-waivers', {
      wp_id: 'wp-1', evidence_type: 'confirmation', kind: 'offline', reason: '回函原件由客户寄回后存放于档案室',
    }, { _silent: true })
    expect(mockGet.mock.calls.length).toBe(before + 1)
    wrapper.unmount()
    document.body.innerHTML = ''
  })

  it('撤销放行：二次确认后 DELETE 放行端点（带底稿与证据类型），成功后重新加载', async () => {
    const wrapper = await mountWith(policyReqs(), {}, CAN_WAIVE)
    const before = mockGet.mock.calls.length
    await wrapper.find('.wp-att-evidence-req__revoke[data-type="signed"]').trigger('click')
    await flushPromises()
    expect(ElMessageBox.confirm).toHaveBeenCalledTimes(1)
    expect(mockDelete).toHaveBeenCalledWith('/api/projects/proj-1/evidence-waivers', {
      params: { wp_id: 'wp-1', evidence_type: 'signed' }, _silent: true,
    })
    expect(ElMessage.success).toHaveBeenCalledWith('已撤销放行')
    expect(mockGet.mock.calls.length).toBe(before + 1)
  })

  it('撤销：取消确认不发请求；后端拒绝时显示中文原因且不重新加载', async () => {
    const wrapper = await mountWith(policyReqs(), {}, CAN_WAIVE)
    ;(ElMessageBox.confirm as ReturnType<typeof vi.fn>).mockRejectedValueOnce('cancel')
    await wrapper.find('.wp-att-evidence-req__revoke[data-type="signed"]').trigger('click')
    await flushPromises()
    expect(mockDelete).not.toHaveBeenCalled()

    mockDelete.mockRejectedValueOnce(forbidden())
    const before = mockGet.mock.calls.length
    await wrapper.find('.wp-att-evidence-req__revoke[data-type="signed"]').trigger('click')
    await flushPromises()
    expect(mockDelete).toHaveBeenCalledTimes(1)
    expect(ElMessage.error).toHaveBeenCalledWith('撤销放行失败：证据放行只允许项目合伙人、签字合伙人或管理员操作')
    expect(mockGet.mock.calls.length).toBe(before)
  })
})

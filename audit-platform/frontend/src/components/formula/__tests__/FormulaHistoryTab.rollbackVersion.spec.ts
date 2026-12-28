/**
 * 公式历史一键回滚带当前版本号（spec formula-hub-integrity-closure 阶段 D 缺陷 D-2，需求 13.1、13.3）。
 *
 * 原状：onRollback 的请求体只有 row_code / module / source_log_id，后端缺 expected_version 恒 428，
 * 界面恒提示「回滚需要提供版本号」。既有守卫只扫源码（请求体不含 target_formula），看不到缺版本号。
 * 本文件完整挂载组件，点渲染出来的「一键回滚」按钮（经模板的 @click 走真实 onRollback），断言请求体。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'

const { get, post, msg, confirm } = vi.hoisted(() => ({
  get: vi.fn(), post: vi.fn(), confirm: vi.fn(),
  msg: { success: vi.fn(), warning: vi.fn(), error: vi.fn(), info: vi.fn() },
}))
vi.mock('element-plus', async (importOriginal) => {
  const actual = await importOriginal<Record<string, unknown>>()
  return { ...actual, ElMessage: msg, ElMessageBox: { confirm } }
})
vi.mock('@/services/apiProxy', () => ({ api: { get, post } }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({ user: { role: 'partner' } }) }))
vi.mock('@/utils/errorHandler', () => ({ handleApiError: vi.fn() }))

import FormulaHistoryTab from '@/components/formula/FormulaHistoryTab.vue'

const LIST_PATH = '/api/formula-audit-log/p1/2025'
const ROLLBACK_PATH = '/api/formula-audit-log/p1/2025/rollback'
const ENTRY = {
  id: 'log-1', module: 'report', row_code: 'BS-001', action: 'update', old_formula: "TB('1001','期末余额')",
  new_formula: "ROW('BS-009')", result_value: null, trace: null, created_at: null, operation: 'adapt',
  rollbackable: true, rollback_blocked_reason: null,
}

function mountTab() {
  return mount(FormulaHistoryTab, {
    props: { projectId: 'p1', year: 2025 },
    global: { plugins: [ElementPlus] },
  })
}

function rollbackButtons(w: ReturnType<typeof mountTab>) {
  return w.findAll('button').filter(b => b.text().includes('一键回滚'))
}

describe('公式历史回滚：点按钮发出的请求带 expected_version', () => {
  beforeEach(() => {
    get.mockReset(); post.mockReset(); confirm.mockReset()
    Object.values(msg).forEach((f) => f.mockReset())
    confirm.mockResolvedValue('confirm')
  })

  it('请求体带条目给出的当前版本号', async () => {
    get.mockResolvedValue([{ ...ENTRY, current_version: 3 }])
    post.mockResolvedValue({ ok: true, restored_formula: ENTRY.old_formula })
    const w = mountTab()
    await flushPromises()
    // spec formula-explainability-and-operability-closure R7：首屏多带一个 offset=0（翻页用）
    expect(get).toHaveBeenCalledWith(LIST_PATH, {
      params: { limit: 200, offset: 0 },
      _silent: true,
      _dedupe: false,
    })
    const [btn] = rollbackButtons(w)
    expect(btn, '可回滚条目应渲染「一键回滚」按钮').toBeTruthy()
    await btn.trigger('click')
    await flushPromises()
    expect(post).toHaveBeenCalledTimes(1)
    expect(post.mock.calls[0][0]).toBe(ROLLBACK_PATH)
    expect(post.mock.calls[0][1]).toEqual({
      row_code: 'BS-001', module: 'report', source_log_id: 'log-1', expected_version: 3,
    })
    expect(msg.success).toHaveBeenCalled()
    w.unmount()
  })

  it('确认时比较实际生效公式和恢复快照，并显示直接影响与未覆盖域', async () => {
    get.mockResolvedValueOnce([{ ...ENTRY, current_version: 4, domain: 'report', slot_key: 'balance_sheet:BS-001',
      current_formula: 'CURRENT', restore_formula: 'SNAPSHOT' }]).mockResolvedValueOnce({
      downstream_total: 1, downstream: [{ label: '报表 资产合计' }], unavailable_domains: [{ label: '附注' }],
    })
    confirm.mockRejectedValueOnce('cancel')
    const w = mountTab()
    await flushPromises()
    await rollbackButtons(w)[0].trigger('click')
    await flushPromises()
    expect(get.mock.calls[1][1].params.addr_id).toBe('report:balance_sheet:BS-001')
    for (const text of ['CURRENT', 'SNAPSHOT', '资产合计', '附注', '版本 4']) expect(confirm.mock.calls[0][0]).toContain(text)
    expect(post).not.toHaveBeenCalled()
    w.unmount()
  })

  it('确认时显示间接引用层数及动态引用分析限制', async () => {
    get.mockResolvedValueOnce([{ ...ENTRY, current_version: 5, domain: 'report', slot_key: 'balance_sheet:BS-001',
      current_formula: 'CURRENT', restore_formula: 'SNAPSHOT' }]).mockResolvedValueOnce({
      downstream_total: 1, downstream: [{ label: '报表 流动资产合计' }],
      transitive_downstream_total: 3, transitive_downstream_depth: 2,
      dependency_warnings: ['自定义函数 DYNAMIC_ROW 含动态引用，无法静态定位'],
    })
    confirm.mockRejectedValueOnce('cancel')
    const w = mountTab()
    await flushPromises()
    await rollbackButtons(w)[0].trigger('click')
    await flushPromises()
    const text = confirm.mock.calls[0][0] as string
    for (const part of ['流动资产合计', '间接引用 3 项（最深 2 层）', 'DYNAMIC_ROW', '不代表恢复后的金额变化']) {
      expect(text).toContain(part)
    }
    expect(post).not.toHaveBeenCalled()
    w.unmount()
  })

  it('依赖读取失败时不显示零影响，重复点击只弹一次确认', async () => {
    get.mockResolvedValueOnce([{ ...ENTRY, current_version: 2, domain: 'report', slot_key: 'balance_sheet:BS-001' }])
      .mockRejectedValueOnce(new Error('offline'))
    confirm.mockRejectedValueOnce('cancel')
    const w = mountTab()
    await flushPromises()
    const button = rollbackButtons(w)[0]
    await Promise.all([button.trigger('click'), button.trigger('click')])
    await flushPromises()
    expect(confirm).toHaveBeenCalledOnce()
    expect(confirm.mock.calls[0][0]).toContain('影响范围未知')
    expect(post).not.toHaveBeenCalled()
    w.unmount()
  })

  it('确认期间切换项目后不能提交旧回滚', async () => {
    get.mockResolvedValue([{ ...ENTRY, current_version: 2 }])
    let accept!: () => void
    confirm.mockReturnValueOnce(new Promise<void>(resolve => { accept = resolve }))
    const w = mountTab()
    await flushPromises()
    await rollbackButtons(w)[0].trigger('click')
    await w.setProps({ projectId: 'p2' })
    accept()
    await flushPromises()
    expect(post).not.toHaveBeenCalled()
    w.unmount()
  })

  it('当前版本 0（本项目无适配）也照样带上', async () => {
    get.mockResolvedValue([{ ...ENTRY, current_version: 0 }])
    post.mockResolvedValue({ ok: true })
    const w = mountTab()
    await flushPromises()
    await rollbackButtons(w)[0].trigger('click')
    await flushPromises()
    expect(post.mock.calls[0][1].expected_version).toBe(0)
    w.unmount()
  })

  it('条目没有当前版本：不发请求、提示刷新', async () => {
    get.mockResolvedValue([{ ...ENTRY }])
    const w = mountTab()
    await flushPromises()
    await rollbackButtons(w)[0].trigger('click')
    await flushPromises()
    expect(post).not.toHaveBeenCalled()
    expect(confirm).not.toHaveBeenCalled()
    expect(msg.warning).toHaveBeenCalledWith('无法确定该公式的当前版本，请刷新后重试')
    w.unmount()
  })

  it('不可回滚条目不渲染按钮（只看服务端 rollbackable，需求 13.3）', async () => {
    get.mockResolvedValue([{ ...ENTRY, id: 'log-2', rollbackable: false, rollback_blocked_reason: '人工补记不可回滚',
      current_version: null }])
    const w = mountTab()
    await flushPromises()
    expect(w.text()).toContain('BS-001')
    expect(rollbackButtons(w)).toHaveLength(0)
    w.unmount()
  })
})

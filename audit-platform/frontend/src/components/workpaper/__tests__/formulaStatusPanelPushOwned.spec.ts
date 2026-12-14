/**
 * FormulaStatusPanel：推送独占锚点（试算平衡表数）只读
 *
 * spec: d1-formula-management-and-save-integrity-closure R2
 *
 * 后端对推送独占锚点下发 `readonly: true` + `push_rule_id`：面板不出「编辑 / 恢复默认 / 禁用」，
 * 显示改写入口（「公式推送」页）与显示名称；非独占的 Tier A 行照旧可编辑。
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import FormulaStatusPanel from '../FormulaStatusPanel.vue'

const mockApiGet = vi.fn()
vi.mock('@/services/apiProxy', () => ({
  api: { get: (...a: any[]) => mockApiGet(...a), put: vi.fn(), delete: vi.fn() },
}))
vi.mock('element-plus', () => ({
  ElMessage: { error: vi.fn(), success: vi.fn(), warning: vi.fn(), info: vi.fn() },
}))
vi.mock('@/composables/usePermissionMatrix', () => ({
  usePermissionMatrix: () => ({ canDo: () => true }),
}))

const stubs = {
  ElTag: { template: '<span class="el-tag"><slot /></span>' },
  ElEmpty: { template: '<div class="el-empty">{{ description }}</div>', props: ['description'] },
  ElButton: { template: '<button class="el-button" @click="$emit(\'click\')"><slot /></button>' },
  ElDialog: { template: '<div v-if="modelValue"><slot /></div>', props: ['modelValue'] },
  ElForm: { template: '<form><slot /></form>' },
  ElFormItem: { template: '<div><slot /></div>' },
  ElInput: { template: '<input />', props: ['modelValue'] },
}

function binding(over: Record<string, unknown>) {
  return {
    wp_code: 'D1', sheet_name: 'D1-1', expression: "TB('1121','期末余额') - TB('1231-01','期末余额')",
    formula_type: 'auto_calc', description: '', tier: 'A', value: 19046910.15, ...over,
  }
}

describe('FormulaStatusPanel 推送独占锚点', () => {
  beforeEach(() => {
    mockApiGet.mockReset()
    mockApiGet.mockResolvedValue({
      wp_id: 'wp-1', count: 0, items: [],
      extraction: {
        wp_code: 'D1', enabled: true, note: '',
        tierA: [
          binding({ anchor: 'D1-adj-tb-amount', label: '试算平衡表数（期末）', source: 'push',
            readonly: true, push_rule_id: 'D1.adj_tb_amount' }),
          binding({ anchor: 'D1-adj-note', source: 'preset', expression: "TB('1121','期末余额')" }),
        ],
        tierB: [],
      },
    })
  })

  it('独占行只读：无编辑 / 禁用，显示改写入口与名称；非独占行仍可编辑', async () => {
    const wrapper = mount(FormulaStatusPanel, {
      props: { projectId: 'p-1', wpId: 'wp-1', year: 2025 },
      global: { stubs, directives: { loading: {} } },
    })
    await flushPromises()

    const items = wrapper.findAll('.formula-item').filter((n) => n.text().includes('Tier A') === false)
    const owned = items.find((n) => n.text().includes('试算平衡表数（期末）'))!
    const other = items.find((n) => n.text().includes('D1-adj-note'))!
    // 2026-12-14：说明只写中文，推送规则编号（英文标识）移到悬浮提示 title，原断言钉「由公式推送规则 D1.adj_tb_amount 写入」
    const desc = owned.find('[data-testid="tier-a-push-owned"]')
    expect(desc.text()).toBe('由公式推送写入，在「公式推送」页改写')
    expect(desc.text()).not.toContain('D1.adj_tb_amount')
    expect(desc.attributes('title')).toBe('规则：D1.adj_tb_amount')
    expect(owned.text()).toContain('公式推送')
    expect(owned.findAll('button').map((b) => b.text())).toEqual([])
    expect(other.findAll('button').map((b) => b.text())).toContain('编辑')
  })
})

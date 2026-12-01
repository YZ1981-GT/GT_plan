/** 合并总览企业树只读合同。 */
import fs from 'node:fs'
import path from 'node:path'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { shallowMount } from '@vue/test-utils'

const { api, push, fetchTree } = vi.hoisted(() => ({
  api: { get: vi.fn(), post: vi.fn(), patch: vi.fn() },
  push: vi.fn(),
  fetchTree: vi.fn(),
}))

vi.mock('@/services/apiProxy', () => ({ api }))
vi.mock('element-plus', () => ({
  ElMessage: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
}))
vi.mock('vue-router', () => ({ useRouter: () => ({ push }) }))
vi.mock('@/stores/auth', () => ({
  useAuthStore: () => ({ user: { role: 'admin' } }),
}))
vi.mock('@/components/wizard/BatchImportDialog.vue', () => ({
  default: { name: 'BatchImportDialog', render: () => null },
}))
vi.mock('@/components/wizard/ConsolScopeConfigDialog.vue', () => ({
  default: { name: 'ConsolScopeConfigDialog', render: () => null },
}))
vi.mock('@/composables/useGroupTree', async () => {
  const { computed, ref } = await import('vue')
  return {
    useGroupTree: () => ({
      trees: ref([]),
      independents: ref([]),
      loading: ref(false),
      error: ref(null),
      searchQuery: ref(''),
      hasTrees: computed(() => false),
      totalTreeNodes: computed(() => 0),
      hasSearchMatch: computed(() => true),
      fetchTree: (...args: unknown[]) => fetchTree(...args),
      filterNode: () => true,
    }),
    highlightSegments: () => [],
    consolMethodLabel: () => '',
    formatShareholding: () => '',
    countConsolMethods: () => ({ total: 0, full: 0, equity: 0, proportional: 0 }),
  }
})

import ConsolidationHub from '../ConsolidationHub.vue'

beforeEach(() => {
  vi.clearAllMocks()
  api.get.mockResolvedValue({})
  fetchTree.mockResolvedValue(undefined)
})

describe('ConsolidationHub 企业树只读', () => {
  it('源码不再挂拖拽或上级代码写端点，并明确展示两个规范维护入口', () => {
    const source = fs.readFileSync(path.resolve(__dirname, '../ConsolidationHub.vue'), 'utf-8')
    expect(source).not.toMatch(/\bdraggable\b/)
    expect(source).not.toContain('@node-drop')
    expect(source).not.toContain('/parent-code`')
    expect(source).not.toContain('onNodeDrop')
    expect(source).toContain('企业树由项目基本信息中的本企业、上级企业和最终控制方代码自动生成')
    expect(source).toContain('维护项目基本信息')
    expect(source).toContain('导出或回导当前树')
  })

  it('项目基本信息入口返回项目管理页，树节点仍保留合并模块导航', async () => {
    const wrapper = shallowMount(ConsolidationHub, {
      global: { directives: { loading: {} } },
    })
    ;(wrapper.vm as any).goProjectManagement()
    expect(push).toHaveBeenCalledWith('/projects')

    ;(wrapper.vm as any).onNodeClick({ id: 'project-1' })
    expect(push).toHaveBeenCalledWith('/projects/project-1/consolidation')
  })
})

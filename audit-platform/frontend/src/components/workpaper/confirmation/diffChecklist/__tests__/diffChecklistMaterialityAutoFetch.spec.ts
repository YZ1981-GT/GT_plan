/**
 * D0-4b 自动取重要性：接口返回的 performance_materiality 是字符串（后端 Decimal 序列化），
 * 写进 ChecklistMaterialityConfig（声明为 number）前必须转成数值。
 *
 * 原先原样存字符串：金额输入框 el-input-number 收到 String（开发态 prop 类型告警），
 * buildPayload 落库的 materiality_config.performance_materiality 也成了字符串。
 */
import { describe, it, expect, vi } from 'vitest'
import { flushPromises, shallowMount } from '@vue/test-utils'
import GtConfirmationDiffChecklist from '../GtConfirmationDiffChecklist.vue'
import ChecklistAuditNote from '../ChecklistAuditNote.vue'

const getMateriality = vi.hoisted(() => vi.fn())
vi.mock('@/services/auditPlatformApi', () => ({ getMateriality }))
vi.mock('@/composables/useExcelIO', () => ({ exportMultiSheetData: vi.fn() }))

describe('D0-4b 自动取重要性', () => {
  it('接口字符串金额转成数值写入配置', async () => {
    getMateriality.mockResolvedValue({ performance_materiality: '1234.50' })
    const w = shallowMount(GtConfirmationDiffChecklist, {
      props: {
        htmlData: { _format: 'diff-checklist-v1', companies: [] },
        readonly: false,
        projectId: 'P1',
        year: '2025',
      },
    })
    await flushPromises()
    expect(getMateriality).toHaveBeenCalledWith('P1', 2025)
    const cfg = w.findComponent(ChecklistAuditNote).props('materialityConfig')
    expect(cfg).toMatchObject({ source: 'auto', is_overridden: false })
    expect(cfg.performance_materiality).toBe(1234.5)
    expect(typeof cfg.performance_materiality).toBe('number')
  })
})

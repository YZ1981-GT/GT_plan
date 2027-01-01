/**
 * I1 / I3 / I4 / I6 审定表差异核对比试算表审定数（不是未审数）
 *
 * spec: formula-management-p0-followup-closure 任务 10.3（用户 2027-01-01 拍板）。
 * 一致性门禁按审定数比；页面原先比未审数，有调整分录时两边差额不同。
 * 用例让未审数 ≠ 审定数，明细为空（审定合计 0），差异应为 0 − 审定数。
 */
import { describe, it, expect, vi } from 'vitest'
import { ref } from 'vue'

vi.mock('@/services/apiProxy', () => ({
  api: { get: () => Promise.resolve({}), put: vi.fn(), post: vi.fn() },
}))
vi.mock('element-plus', () => ({
  ElMessage: { success: vi.fn(), warning: vi.fn(), error: vi.fn(), info: vi.fn() },
  ElMessageBox: { confirm: vi.fn() },
  ElNotification: vi.fn(),
}))

describe('I 循环差异核对比审定数', () => {
  it('I1：三段差异都按 1701/1702/1703 审定数', async () => {
    const { useI1Adjudication } = await import('../useI1Adjudication')
    const tbData = ref({
      unadjusted1701: 100, audited1701: 130,
      unadjusted1702: 40, audited1702: 55,
      unadjusted1703: 7, audited1703: 9,
    } as any)
    const c = useI1Adjudication(ref('wp-i1'), ref('p'), ref(new Map()), { onSave: () => {}, tbData })
    const rows = c.differenceRows.value
    expect(rows.map((r) => r.tbAmount)).toEqual([130, 55, 9])
    expect(rows.map((r) => r.difference)).toEqual([-130, -55, -9])
  })

  it('I3：商誉差异按 1711 审定数', async () => {
    const { useI3Adjudication } = await import('../useI3Adjudication')
    const c = useI3Adjudication(ref('wp-i3'), ref('p'), ref(new Map()), {
      onSave: () => {},
      tbUnadjusted1711: ref(200),
      tbAudited1711: ref(260),
    })
    const [row] = c.differenceRows.value
    expect(row.tbAmount).toBe(260)
    expect(row.difference).toBe(-260)
  })

  it('I4：长期待摊费用差异按 1801 审定数，未审数仍保留供带入', async () => {
    const { useI4Adjudication } = await import('../useI4Adjudication')
    const c = useI4Adjudication(ref('wp-i4'), ref('p'), ref(new Map()), {
      onSave: () => {},
      tbUnadjusted1801: ref(300),
      tbAudited1801: ref(310),
    })
    expect(c.tbUnadjusted.value).toBe(300)
    expect(c.tbAudited.value).toBe(310)
    expect(c.tbDifference.value).toBe(-310)
    const [row] = c.differenceRows.value
    expect(row.tbAmount).toBe(310)
    expect(row.difference).toBe(-310)
  })

  it('I6：研发费用差异按审定发生额，未审数仍保留供带入', async () => {
    const { useI6Adjudication } = await import('../useI6Adjudication')
    const c = useI6Adjudication({
      allResponses: ref(new Map()),
      tbData: ref({ unadjusted6602: 500, audited6602: 520 }),
      wpId: ref('wp-i6'),
      projectId: ref('p'),
      onSave: () => {},
    })
    expect(c.tbUnadjusted.value).toBe(500)
    expect(c.tbAudited.value).toBe(520)
    expect(c.tbDifference.value).toBe(-520)
  })
})

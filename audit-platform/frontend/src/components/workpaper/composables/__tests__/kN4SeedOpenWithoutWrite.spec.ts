/**
 * 打开底稿不写库：K7~K13、N4 审定表按四表预填建行时只放内存，第一次编辑才保存
 * （spec page-4xx-and-open-without-write R2.1 / R2.2）。
 *
 * 原写法在 `initFromResponses` 里 nextTick 就 `_persist()` + 存审定合计（N4 在 onMounted 静默带入后保存）⇒
 * 只是打开底稿，库里就多出行清单、合计和一个版本快照（医疗器械巡检 K8~K13 各 2~3 条）。
 */
import { describe, expect, it, vi } from 'vitest'
import { effectScope, nextTick, ref } from 'vue'

vi.mock('element-plus', () => ({
  ElMessage: { success: vi.fn(), warning: vi.fn(), info: vi.fn(), error: vi.fn() },
  ElMessageBox: { confirm: vi.fn() },
}))
vi.mock('@/services/apiProxy', () => ({ api: { get: vi.fn(), post: vi.fn(), put: vi.fn() } }))
vi.mock('@/utils/http', () => ({ default: { get: vi.fn(), post: vi.fn(), put: vi.fn() } }))

const PREFILL = [
  { name: '项目甲', unadjustedDebit: 100, unadjustedCredit: 0 },
  { name: '项目乙', unadjustedDebit: 0, unadjustedCredit: 50 },
]

const K_CASES: Array<[string, () => Promise<any>]> = [
  ['K8', async () => (await import('../useK8Adjudication')).useK8Adjudication],
  ['K9', async () => (await import('../useK9Adjudication')).useK9Adjudication],
  ['K10', async () => (await import('../useK10Adjudication')).useK10Adjudication],
  ['K11', async () => (await import('../useK11Adjudication')).useK11Adjudication],
  ['K12', async () => (await import('../useK12Adjudication')).useK12Adjudication],
  ['K13', async () => (await import('../useK13Adjudication')).useK13Adjudication],
]

async function flush() {
  await nextTick()
  await nextTick()
  await new Promise((r) => setTimeout(r, 0))
}

describe.each(K_CASES)('%s 审定表预填', (code, load) => {
  it('打开：按预填建行、不保存；第一次编辑：保存行清单并补存审定合计；之后编辑不再重复存合计', async () => {
    const useAdj = await load()
    const onSave = vi.fn()
    const scope = effectScope()
    const adj = scope.run(() => useAdj({
      allResponses: ref(new Map()),
      projectId: ref('p1'),
      wpId: ref('wp1'),
      isReadonly: ref(false),
      prefill: ref(PREFILL),
      onSave,
    }))
    await flush()
    expect(onSave).not.toHaveBeenCalled()
    const rows = adj.rows.value
    expect(rows.length).toBe(2)

    adj.updateCell(rows[0].rowKey, 'aje', 10)
    await flush()
    const saved = onSave.mock.calls.map((c: any[]) => c[0])
    expect(saved).toContain(`${code}-1-rows`)
    expect(saved.filter((id: string) => id === `${code}-1-audited-total`)).toHaveLength(1)

    onSave.mockClear()
    adj.updateCell(rows[0].rowKey, 'aje', 20)
    await flush()
    expect(onSave.mock.calls.map((c: any[]) => c[0])).not.toContain(`${code}-1-audited-total`)
    scope.stop()
  })
})

describe('K7 审定表预填', () => {
  it('打开不保存；第一次编辑保存行清单与审定合计', async () => {
    const { useK7Adjudication } = await import('../useK7Adjudication')
    const saveResponse = vi.fn().mockResolvedValue(undefined)
    const scope = effectScope()
    const adj: any = scope.run(() => useK7Adjudication({
      allResponses: ref(new Map()),
      prefill: ref([{ name: '政府补助甲', opening_balance: 10, closing_balance: 30 }]),
      saveResponse,
    }))
    await flush()
    expect(saveResponse).not.toHaveBeenCalled()
    adj.updateCell(adj.rows.value[0].rowKey, 'aje', 5)
    await flush()
    expect(saveResponse.mock.calls.map((c: any[]) => c[0])).toEqual(expect.arrayContaining(['K7-1-rows', 'K7-1-audited-total']))
    scope.stop()
  })
})

describe('N4 打开时静默带入四表', () => {
  async function setup() {
    const { useN4Adjudication } = await import('../useN4Adjudication')
    const onSave = vi.fn()
    const allResponses = ref(new Map<string, any>())
    const scope = effectScope()
    const adj: any = scope.run(() => useN4Adjudication({
      allResponses, projectId: ref('p1'), wpId: ref('wp1'), isReadonly: ref(false), onSave,
    }))
    return { adj, onSave, allResponses, stop: () => scope.stop() }
  }

  it('persist: false ⇒ 只改内存、不保存；保存别的字段（allResponses 变化）后预填数还在', async () => {
    const { adj, onSave, allResponses, stop } = await setup()
    const r = adj.pullFromTB({ prefill: { 城市维护建设税: 700 } }, { persist: false })
    expect(r.filled).toBe(1)
    expect(onSave).not.toHaveBeenCalled()
    const cityTax = () => adj.rows.value.find((x: any) => x.taxType === '城市维护建设税')
    expect(cityTax().unadjusted).toBe(700)

    allResponses.value = new Map([['N4-1-audit-note', { item_id: 'N4-1-audit-note', remark: '说明', conclusion: null }]])
    await flush()
    expect(cityTax().unadjusted).toBe(700)

    adj.updateCell(cityTax().rowKey, 'aje', 1)
    expect(onSave.mock.calls.map((c: any[]) => c[0])).toContain('N4-1-rows')
    stop()
  })

  it('点按钮带入（缺省）照旧保存', async () => {
    const { adj, onSave, stop } = await setup()
    adj.pullFromTB({ prefill: { 城市维护建设税: 700 } })
    expect(onSave.mock.calls.map((c: any[]) => c[0])).toContain('N4-1-rows')
    stop()
  })
})

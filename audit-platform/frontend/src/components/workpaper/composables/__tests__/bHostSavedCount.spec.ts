/**
 * B 类宿主（B50 / B22A / B22B / B22C）版本快照按「保存成功次数」触发；B22B 旧格式迁移只进内存
 * （spec page-4xx-and-open-without-write R4.5 / R2）。
 *
 * B50 真实保存实测：「保存带入的数据」第一次 422（后端白名单缺页面选项），宿主监听 saving 由真变假
 * 仍建了一个「无变更」快照——快照每张底稿只留 5 个，失败的保存会挤掉旧快照。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { effectScope, ref } from 'vue'

const h = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn(), post: vi.fn() }))
vi.mock('@/services/apiProxy', () => ({ api: { get: h.get, put: h.put, post: h.post } }))
vi.mock('element-plus', () => ({ ElMessage: { success: vi.fn(), warning: vi.fn(), info: vi.fn(), error: vi.fn() } }))

import { useB50FormData } from '../useB50FormData'
import { useB22AFormData } from '../useB22AFormData'
import { useB22BFormData } from '../useB22BFormData'
import { useB22BControlMatrix } from '../useB22BControlMatrix'
import { useB22CDesignEffectiveness } from '../useB22CDesignEffectiveness'
import { _clearStagedPrefill, saveStagedPrefill, stagedPrefillLabels } from '../../sync/stagedPrefill'

const scopes: Array<ReturnType<typeof effectScope>> = []
function run<T>(fn: () => T): T {
  const s = effectScope()
  scopes.push(s)
  return s.run(fn) as T
}
const item = (item_id: string) => ({ item_id, conclusion: 'Y', remark: null, wp_ref: null })

beforeEach(() => {
  h.get.mockReset().mockResolvedValue([])
  h.put.mockReset().mockResolvedValue({})
})
afterEach(() => {
  for (const s of scopes.splice(0)) s.stop()
  _clearStagedPrefill()
})

describe('保存成功次数（savedCount）', () => {
  const CASES = [
    ['B50', () => { const f = useB50FormData(ref('wp'), ref('p')); return { f, save: () => f.saveImmediate([item('B50-T2-fs-0-special')]) } }],
    ['B22A', () => { const f = useB22AFormData(ref('wp')); return { f, save: () => f.saveImmediate([item('B22A-T1-x')]) } }],
    ['B22B 缺陷评价', () => { const f = useB22BFormData(ref('wp'), ref('p')); return { f, save: () => f.saveImmediate([item('B22B-x')]) } }],
    ['B22B 控制矩阵', () => { const f = useB22BControlMatrix(ref('wp'), ref('p')); return { f, save: () => f.addRow() } }],
    ['B22C', () => { const f = useB22CDesignEffectiveness(ref('wp'), ref('p')); return { f, save: () => f.setIndicatorCheck(0, true) } }],
  ] as const

  it.each(CASES)('%s：保存失败不计数，成功计一次', async (_n, make) => {
    const { f, save } = run(make as () => { f: any; save: () => unknown })
    h.put.mockRejectedValueOnce(new Error('422'))
    await save()
    await new Promise((r) => setTimeout(r, 0))
    expect(f.savedCount.value).toBe(0)
    await save()
    await new Promise((r) => setTimeout(r, 0))
    expect(f.savedCount.value).toBe(1)
  })
})

describe('B22B 控制矩阵：旧格式迁移只进内存', () => {
  const LEGACY = [
    { item_id: 'B22B-row-count', remark: '2' },
    { item_id: 'B22B-row-0-controlName', remark: '销售审批' },
    { item_id: 'B22B-row-1-controlName', remark: '收款核对' },
  ]

  it('载入：0 次保存、登记「B22B 控制矩阵」；保存带入的数据整表保存后消失', async () => {
    h.get.mockResolvedValue(LEGACY)
    const m = run(() => useB22BControlMatrix(ref('wp-b22b'), ref('p'), () => false))
    await m.loadAll()
    expect(h.put).not.toHaveBeenCalled()
    expect(m.rows.value.map((r) => r.rowId)).toEqual(['B22B-row-legacy-0', 'B22B-row-legacy-1'])
    expect(stagedPrefillLabels('wp-b22b')).toEqual(['B22B 控制矩阵'])
    await saveStagedPrefill('wp-b22b')
    const ids = (h.put.mock.calls[0][1].items as Array<{ item_id: string }>).map((it) => it.item_id)
    expect(ids).toEqual(['B22B-rows', 'B22B-row-count'])
    expect(stagedPrefillLabels('wp-b22b')).toEqual([])
  })

  it('第一次用户写整表保存后消失；没传只读判定不登记', async () => {
    h.get.mockResolvedValue(LEGACY)
    const m = run(() => useB22BControlMatrix(ref('wp-b22b'), ref('p'), () => false))
    await m.loadAll()
    m.addRow()
    await new Promise((r) => setTimeout(r, 0))
    expect(stagedPrefillLabels('wp-b22b')).toEqual([])
    const n = run(() => useB22BControlMatrix(ref('wp-b22b2'), ref('p')))
    await n.loadAll()
    expect(stagedPrefillLabels('wp-b22b2')).toEqual([])
    expect(h.put).toHaveBeenCalledTimes(1)
  })

  it('只读查看者：迁移照常显示，不登记、不写库', async () => {
    h.get.mockResolvedValue(LEGACY)
    const m = run(() => useB22BControlMatrix(ref('wp-b22b-ro'), ref('p'), () => true))
    await m.loadAll()
    expect(m.rows.value).toHaveLength(2)
    expect(stagedPrefillLabels('wp-b22b-ro')).toEqual([])
    await saveStagedPrefill('wp-b22b-ro')
    expect(h.put).not.toHaveBeenCalled()
  })
})

describe('宿主：版本快照只跟保存成功次数走', () => {
  const HOSTS = [
    'GtB50RiskAssessment.vue',
    'GtB22AControlMatrix.vue',
    'GtB22BDeficiencyEvaluation.vue',
    'GtB22BControlMatrix.vue',
    'GtB22CDesignEffectiveness.vue',
  ]
  const code = (f: string) =>
    readFileSync(resolve(__dirname, '../..', f), 'utf-8').replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:])\/\/.*$/gm, '$1')

  it.each(HOSTS)('%s：watch(savedCount) 里排快照，不再看 saving', (f) => {
    const src = code(f)
    expect(src).toMatch(/watch\(savedCount,[^]*?scheduleAutoSnapshot/)
    expect(src).not.toMatch(/watch\(\s*saving\b/)
  })

  it('B22B 控制矩阵宿主把只读判定传进去（不传就不登记「保存带入的数据」）', () => {
    expect(code('GtB22BControlMatrix.vue')).toMatch(/useB22BControlMatrix\(wpIdRef, projectIdRef, \(\) => isReadonly\.value\)/)
  })
})

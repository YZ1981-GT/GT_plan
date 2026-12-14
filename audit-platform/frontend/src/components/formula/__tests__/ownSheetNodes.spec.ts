/**
 * ownSheetNodes.spec.ts — 后端声明的独立节点（`GET /formulas` 的 own_nodes / own_node_current）纯逻辑
 * （spec formula-center-generalization-and-coverage 任务 15.3 前置）。组件接线见 ownSheetNodeWiring.spec.ts。
 */
import { describe, expect, it } from 'vitest'
import type { AcnrSheetEntry } from '@/services/acnr/useAcnr'
import { buildWholeWorkbookNodes, loadCurrentSheetLeftPanel } from '../leftPanelAnchors'
import {
  isOwnSheet, ownNodeCurrent, ownNodeTreeChildren, ownNodeTreeKey, parseOwnSheetNodes,
} from '../ownSheetNodes'

const CUT = { sheetCode: '截止测试', label: '截止测试' }
const sheet = (code: string): AcnrSheetEntry => ({
  addr_id: `D2/${code}`, domain: 'wp', cycle: 'D', parent_wp_code: 'D2', sheet_code: code, sheet_name: code, display_label: code,
})
const WB = { projectId: 'p', wpId: 'w', wpCode: 'D2' }

describe('parseOwnSheetNodes / ownNodeCurrent', () => {
  it('按响应顺序取节点，缺 label 用编码，空编码与重复编码丢弃', () => {
    const resp = { own_nodes: [{ sheet_code: '截止测试', label: '截止测试' }, { sheet_code: '乙表' }, { sheet_code: '' }, { sheet_code: '截止测试', label: '重复' }] }
    expect(parseOwnSheetNodes(resp)).toEqual([CUT, { sheetCode: '乙表', label: '乙表' }])
  })

  it('无字段 / 形状不对 ⇒ 空', () => {
    for (const resp of [null, undefined, {}, { own_nodes: 'x' }, { own_nodes: [1, null] }]) {
      expect(parseOwnSheetNodes(resp)).toEqual([])
    }
  })

  it('own_node_current 必须是已声明节点', () => {
    expect(ownNodeCurrent({ own_node_current: '截止测试' }, [CUT])).toBe('截止测试')
    expect(ownNodeCurrent({ own_node_current: 'D2-1' }, [CUT])).toBe('')
    expect(ownNodeCurrent({ own_node_current: '截止测试' }, [])).toBe('')
    expect(ownNodeCurrent({}, [CUT])).toBe('')
    expect(isOwnSheet([CUT], '截止测试')).toBe(true)
    expect(isOwnSheet([CUT], '')).toBe(false)
  })
})

describe('左树节点', () => {
  it('全局树：宿主底稿下的叶子节点带 _wpCode/_sheetCode，已有同编码子节点跳过', () => {
    expect(ownNodeTreeChildren('D2', [CUT])).toEqual([
      { key: ownNodeTreeKey('D2', '截止测试'), label: '截止测试', icon: '', _wpCode: 'D2', _sheetCode: '截止测试', _ownNode: true },
    ])
    expect(ownNodeTreeKey('D2', '截止测试')).toBe('wp_own_d2_截止测试')
    expect(ownNodeTreeChildren('D2', [CUT], ['D2-1', '截止测试'])).toEqual([])
  })

  it('全册视图：独立节点追加在本册各页之后，无地址子节点，身份 sheetUid = 节点编码', () => {
    const nodes = buildWholeWorkbookNodes([{ sheet: sheet('D2-1'), cells: [] }, { sheet: sheet('D2-13'), cells: [] }], WB, [CUT])
    expect(nodes.map((n) => n._sheetCode)).toEqual(['D2-1', 'D2-13', '截止测试'])
    const own = nodes[2]
    expect(own).toMatchObject({ label: '截止测试', _wpCode: 'D2', _wbSheetGroup: true, children: [], _addrId: '' })
    expect(own._identity).toEqual({ projectId: 'p', wpId: 'w', sheetUid: '截止测试' })
    expect(own.key.startsWith('wp_')).toBe(true)
  })

  it('全册视图：不传独立节点与改动前相同；坐标目录已有同编码页时不重复', () => {
    const src = [{ sheet: sheet('D2-1'), cells: [] }]
    expect(buildWholeWorkbookNodes(src, WB)).toEqual(buildWholeWorkbookNodes(src, WB, []))
    expect(buildWholeWorkbookNodes(src, WB).map((n) => n._sheetCode)).toEqual(['D2-1'])
    expect(buildWholeWorkbookNodes(src, WB, [{ sheetCode: 'D2-1', label: 'x' }]).map((n) => n._sheetCode)).toEqual(['D2-1'])
  })

  it('loadCurrentSheetLeftPanel 全册上下文把独立节点交给全册视图', async () => {
    const res = await loadCurrentSheetLeftPanel({ ...WB, sheetUid: '' }, async () => [],
      async () => [{ sheet: sheet('D2-1'), cells: [] }], [CUT])
    expect(res.mode).toBe('whole-workbook')
    expect(res.nodes.map((n: any) => n._sheetCode)).toEqual(['D2-1', '截止测试'])
  })
})

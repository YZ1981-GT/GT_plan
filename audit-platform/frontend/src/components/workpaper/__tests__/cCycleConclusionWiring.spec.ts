/**
 * C 循环整体结论接线（frontend-type-debt-zero 任务 33：control:test-concluded 只发不收）。
 *
 * 原状：GtCControlTest「循环整体结论」下拉框 v-model 绑本地 ref ⇒ 选了不保存、刷新即丢、已存值也不显示；
 * composable 的 updateCycleConclusion（保存 C{n}-cycle-conclusion 并发 control:test-concluded）没人调；
 * 发出的 eventBus 事件不在桥接集合里，D1 / H2 只听 window ⇒ 收不到；H2 只认「控制失效」，页面选项是「控制无效」。
 *
 * GtCControlTest 依赖面（同步桥 / OnlyOffice / OCR）太大，接线按 SFC 结构判定；运行时由浏览器实测覆盖。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { parse } from '@vue/compiler-sfc'
import { eventBus } from '@/utils/eventBus'
import { BRIDGED_EVENTS, installCrossWpEventBridge } from '@/utils/crossWpEventBridge'
import { isIneffective, useH2C7Prerequisite } from '../composables/useH2C7Prerequisite'

const SFC = readFileSync(resolve(__dirname, '../GtCControlTest.vue'), 'utf-8')
const { descriptor } = parse(SFC)
const template = descriptor.template?.content ?? ''
const script = descriptor.scriptSetup?.content ?? ''

describe('GtCControlTest 循环整体结论下拉框接 composable', () => {
  it('取值来自 state.cycleConclusion，变更走 updateCycleConclusion（保存 + 发布）', () => {
    const card = template.slice(template.indexOf('cct-cycle-conclusion-card'))
    const select = card.slice(card.indexOf('<el-select'), card.indexOf('>', card.indexOf('<el-select')))
    expect(select).toContain(':model-value="state.cycleConclusion"')
    expect(select).toContain('@change="updateCycleConclusion"')
    expect(select).not.toMatch(/v-model=/)
  })

  it('script 从 useCControlTestData 取 updateCycleConclusion，不再有本地 cycleConclusion ref', () => {
    const destructure = script.slice(0, script.indexOf('useCControlTestData(wpIdRef'))
    expect(destructure.slice(destructure.lastIndexOf('const {'))).toContain('updateCycleConclusion')
    expect(script).not.toMatch(/const cycleConclusion\s*=\s*ref/)
  })
})

describe('control:test-concluded 经桥接到达 window 监听方', () => {
  let uninstall: (() => void) | null = null
  afterEach(() => { uninstall?.(); uninstall = null })

  it('事件在桥接集合里', () => {
    expect(BRIDGED_EVENTS.has('control:test-concluded')).toBe(true)
  })

  it('eventBus 发出 → H2 的 window 监听写入前置状态，「控制无效」判为需扩展程序', () => {
    uninstall = installCrossWpEventBridge()
    const onPersist = vi.fn()
    const h2 = useH2C7Prerequisite({ allResponses: ref(new Map()), onPersist })
    h2.register()
    try {
      eventBus.emit('control:test-concluded', {
        wpCode: 'C7', cycleName: '固定资产与在建工程', conclusion: '控制无效', defectSummary: '',
      })
    } finally {
      h2.unregister()
    }
    expect(onPersist).toHaveBeenCalledTimes(1)
    const [key, stored] = onPersist.mock.calls[0]
    expect(key).toBe('H2A-c7-prerequisite')
    expect(stored).toMatchObject({ wpCode: 'C7', conclusion: '控制无效', needsExtendedProcedures: true })
  })

  it('其他循环的结论不写 H2', () => {
    uninstall = installCrossWpEventBridge()
    const onPersist = vi.fn()
    const h2 = useH2C7Prerequisite({ allResponses: ref(new Map()), onPersist })
    h2.register()
    try {
      eventBus.emit('control:test-concluded', { wpCode: 'C2', cycleName: '销售与收款', conclusion: '控制有效', defectSummary: '' })
    } finally {
      h2.unregister()
    }
    expect(onPersist).not.toHaveBeenCalled()
  })
})

describe('isIneffective', () => {
  it('页面选项「控制无效」与旧口径「控制失效」都算；有效 / 部分有效 / 空不算', () => {
    expect(isIneffective('控制无效')).toBe(true)
    expect(isIneffective('控制失效')).toBe(true)
    expect(isIneffective('控制有效')).toBe(false)
    expect(isIneffective('控制部分有效')).toBe(false)
    expect(isIneffective(null)).toBe(false)
  })
})

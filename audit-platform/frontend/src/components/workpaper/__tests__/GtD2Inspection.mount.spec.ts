/**
 * D2 检查工作簿独立宿主（第一期验收任务 10）：自己的同步桥 / 编辑器挂点 / 能力提示。
 *
 * 判据落在行为上：桥按 `xlsx/gt-d2-inspection` 建立、sheetKey 跟着页签走；切在线编辑前**先**冲刷页面
 * 未落库的保存再读服务端投影；OO 保存回写后重新载入页面数据；结构化视图渲染插槽、在线编辑渲染编辑器。
 */
import { describe, expect, it, vi, beforeEach } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const hoisted = vi.hoisted(() => ({
  bridgeOptions: [] as any[],
  calls: [] as string[],
  readStore: vi.fn(),
  bridge: null as any,
}))

vi.mock('../sync/workpaperSyncApi', () => ({ readStoreProjection: hoisted.readStore }))
vi.mock('../sync/workpaperSyncCapability', () => ({ capabilityForEntry: () => 'bidirectional' }))
vi.mock('../sync/useEntrySyncReadiness', async () => {
  const { ref } = await import('vue')
  return { useEntrySyncReadiness: () => ({ presentation: ref({ showModeSwitch: true }) }) }
})
vi.mock('../sync/useWorkpaperSyncBridge', async () => {
  const { ref } = await import('vue')
  return {
    WP_BRIDGE_IN_FLIGHT_STATES: ['materializing', 'oo_loading'],
    useWorkpaperSyncBridge: (options: any) => {
      hoisted.bridgeOptions.push(options)
      hoisted.bridge = {
        mode: ref('html'), descriptor: ref(null), state: ref('html_idle'), dirty: ref(false),
        canForcesave: ref(false), lastError: ref(null), feedback: ref({ kind: 'idle', message: '' }),
        switchToOnlyOffice: vi.fn(async () => { hoisted.bridge.mode.value = 'oo' }),
        leaveWithoutSaving: vi.fn(async () => { hoisted.bridge.mode.value = 'html' }),
        reloadAfterApplied: vi.fn(), persistMode: vi.fn(),
      }
      return hoisted.bridge
    },
  }
})

import GtD2Inspection from '../GtD2Inspection.vue'

const EditorStub = { name: 'WorkpaperSyncEditorHost', props: ['descriptor', 'bridge'], template: '<div class="oo-editor" />' }
const NoticeStub = { name: 'GtEntrySyncCapabilityNotice', props: ['entryId'], template: '<span class="notice" :data-entry="entryId" />' }

function mountHost(sheetKey = 'd26-managed') {
  const flushPendingSave = vi.fn(async () => { hoisted.calls.push('flush') })
  const reloadData = vi.fn(async () => { hoisted.calls.push('reload') })
  const wrapper = mount(GtD2Inspection, {
    props: { wpId: 'wp-d2', projectId: 'p-1', sheetKey, flushPendingSave, reloadData },
    slots: { default: '<div class="html-view">检查表页签</div>' },
    global: {
      stubs: {
        WorkpaperSyncEditorHost: EditorStub, GtEntrySyncCapabilityNotice: NoticeStub,
        'el-segmented': { template: '<div class="seg" />' }, 'el-tag': { template: '<span><slot /></span>' },
        'el-tooltip': { template: '<span><slot /></span>' },
      },
    },
  })
  return { wrapper, flushPendingSave, reloadData }
}

beforeEach(() => {
  hoisted.bridgeOptions.length = 0
  hoisted.calls.length = 0
  hoisted.readStore.mockReset()
})

describe('GtD2Inspection 宿主', () => {
  it('桥按检查工作簿 entry 建立，sheetKey 跟着页签走', async () => {
    const { wrapper } = mountHost('d27-managed')
    const options = hoisted.bridgeOptions.at(-1)
    expect(options.entryId.value).toBe('xlsx/gt-d2-inspection')
    expect(options.sheetKey.value).toBe('d27-managed')
    await wrapper.setProps({ sheetKey: 'd212-managed' })
    expect(options.sheetKey.value).toBe('d212-managed')
    expect(wrapper.find('.notice').attributes('data-entry')).toBe('xlsx/gt-d2-inspection')
  })

  it('切在线编辑前先落库页面保存，再读服务端投影', async () => {
    mountHost('d26-managed')
    hoisted.readStore.mockImplementation(async (scope: any) => {
      hoisted.calls.push('read')
      return { expectedRevision: 4, projection: { values: 1 }, scope }
    })
    const result = await hoisted.bridgeOptions.at(-1).flushHtml()
    expect(hoisted.calls).toEqual(['flush', 'read'])
    expect(hoisted.readStore).toHaveBeenCalledWith({ projectId: 'p-1', wpId: 'wp-d2', entryId: 'xlsx/gt-d2-inspection' })
    expect(result).toEqual({ expectedRevision: 4, projection: { values: 1 }, sheetKey: 'd26-managed' })
  })

  it('OO 保存回写后重新载入页面数据', async () => {
    const { reloadData } = mountHost()
    await hoisted.bridgeOptions.at(-1).reloadHtml(9)
    expect(reloadData).toHaveBeenCalledTimes(1)
  })

  it('结构化视图渲染插槽；切到在线编辑渲染编辑器并把桥交给它', async () => {
    const { wrapper } = mountHost()
    expect(wrapper.find('.html-view').exists()).toBe(true)
    expect(wrapper.find('.oo-editor').exists()).toBe(false)
    ;(wrapper.vm as any).renderMode = 'onlyoffice'
    await flushPromises()
    expect(hoisted.bridge.switchToOnlyOffice).toHaveBeenCalledTimes(1)
    expect(wrapper.find('.html-view').exists()).toBe(false)
    expect(wrapper.findComponent(EditorStub).props('bridge')).toBe(hoisted.bridge)
    // 没改动就切回：不发强制保存
    ;(wrapper.vm as any).renderMode = 'html'
    await flushPromises()
    expect(hoisted.bridge.leaveWithoutSaving).toHaveBeenCalledTimes(1)
    expect(wrapper.find('.html-view').exists()).toBe(true)
  })
})

describe('D2 主宿主把检查表页签交给独立宿主', () => {
  const src = readFileSync(resolve(__dirname, '../GtD2AccountsReceivable.vue'), 'utf-8').replace(/\r\n/g, '\n')
  const block = src.slice(src.indexOf('<GtD2Inspection'), src.indexOf('</GtD2Inspection>'))

  it('受管检查表都在 GtD2Inspection 插槽里，D2-8 / D2-10 不在', () => {
    for (const sheet of ['D2-6', 'D2-7', 'D2-9', 'D2-11', 'D2-12', 'D2-13']) {
      expect(block).toContain(`currentSheet === '${sheet}'`)
    }
    expect(block).not.toContain("currentSheet === 'D2-8'")
    expect(block).not.toContain("currentSheet === 'D2-10'")
  })

  it('两个钩子接到 D2 主宿主的 formData', () => {
    expect(block).toMatch(/:flush-pending-save="flushInspectionPendingSave"/)
    expect(block).toMatch(/:reload-data="reloadInspectionData"/)
    expect(src).toMatch(/const flushInspectionPendingSave = \(\) => formData\.flushPendingSave\(\)/)
    expect(src).toMatch(/const reloadInspectionData = \(\) => formData\.loadAll\(\)/)
  })

  it('主宿主工具栏不在检查表上出现（检查表有自己的工具栏）', () => {
    expect(src).toMatch(/KNOWN_HTML_SHEETS\.has\(currentSheet\.value\) && !isD2InspectionSheet\.value/)
  })
})

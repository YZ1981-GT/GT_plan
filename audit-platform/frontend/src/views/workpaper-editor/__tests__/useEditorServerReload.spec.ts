/**
 * useEditorServerReload — 增强导入 / 版本回滚后真的按服务端新文件重载 Univer 工作簿
 *
 * 缺陷（frontend-type-debt-zero 任务 21）：两处只发 `workpaper-refresh` 事件，全仓无订阅方，
 * 页面停在旧内容；回滚后还提示「底稿数据已刷新」。
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ref } from 'vue'

const msg = vi.hoisted(() => ({ success: vi.fn(), info: vi.fn(), warning: vi.fn(), error: vi.fn() }))
const confirm = vi.hoisted(() => vi.fn())
vi.mock('element-plus', () => ({ ElMessage: msg, ElMessageBox: { confirm } }))
const getWorkpaper = vi.hoisted(() => vi.fn())
vi.mock('@/services/workpaperApi', () => ({ getWorkpaper }))
const emit = vi.hoisted(() => vi.fn())
vi.mock('@/utils/eventBus', () => ({ eventBus: { emit } }))

import { useEditorServerReload } from '../useEditorServerReload'
import type { WorkpaperDetail } from '@/services/workpaperApi'

function setup(dirty = false) {
  const opts = {
    projectId: ref('proj-1'),
    wpId: ref('wp-1'),
    wpDetail: ref<WorkpaperDetail | null>({ id: 'wp-1', wp_code: 'D2' } as WorkpaperDetail),
    dirty: ref(dirty),
    importDialogVisible: ref(true),
  }
  return { opts, api: useEditorServerReload(opts) }
}

describe('useEditorServerReload', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    getWorkpaper.mockResolvedValue({ id: 'wp-1', wp_code: 'D2', version: 2 })
  })

  it('导入当前底稿：关弹窗、刷新详情、重挂 Univer、广播 workpaper:saved', async () => {
    const { opts, api } = setup()
    await api.onServerImported({ wp_id: 'wp-1' })
    expect(opts.importDialogVisible.value).toBe(false)
    expect(api.univerReloadEpoch.value).toBe(1)
    expect(opts.wpDetail.value).toMatchObject({ version: 2 })
    expect(emit).toHaveBeenCalledWith('workpaper:saved', { projectId: 'proj-1', wpId: 'wp-1' })
    expect(confirm).not.toHaveBeenCalled()
  })

  it('导入的文件属于另一张底稿：当前页面不重载，提示用户', async () => {
    const { api } = setup()
    await api.onServerImported({ wp_id: 'wp-other' })
    expect(api.univerReloadEpoch.value).toBe(0)
    expect(getWorkpaper).not.toHaveBeenCalled()
    expect(msg.success).toHaveBeenCalledWith('导入完成：文件对应另一张底稿，当前页面内容未变')
  })

  it('有未保存修改：确认后才重载并清掉 dirty', async () => {
    const { opts, api } = setup(true)
    confirm.mockResolvedValueOnce(undefined)
    await api.onServerImported({ wp_id: 'wp-1' })
    expect(confirm).toHaveBeenCalledTimes(1)
    expect(api.univerReloadEpoch.value).toBe(1)
    expect(opts.dirty.value).toBe(false)
  })

  it('有未保存修改且用户选「暂不」：不重载，本页修改保留', async () => {
    const { opts, api } = setup(true)
    confirm.mockRejectedValueOnce('cancel')
    await api.onServerImported({ wp_id: 'wp-1' })
    expect(api.univerReloadEpoch.value).toBe(0)
    expect(opts.dirty.value).toBe(true)
    expect(getWorkpaper).not.toHaveBeenCalled()
  })

  it('重载后回到重载前所在的 sheet；取不到当前 sheet 时沿用上一次', async () => {
    let current: string | undefined = '应收账款明细表D2-2'
    const opts = {
      projectId: ref('proj-1'), wpId: ref('wp-1'), wpDetail: ref<WorkpaperDetail | null>(null),
      dirty: ref(false), importDialogVisible: ref(false), currentSheet: () => current,
    }
    const api = useEditorServerReload(opts)
    expect(api.reloadSheet.value).toBeUndefined()
    await api.onServerRolledBack()
    expect(api.reloadSheet.value).toBe('应收账款明细表D2-2')
    current = undefined
    await api.onServerImported({ wp_id: 'wp-1' })
    expect(api.reloadSheet.value).toBe('应收账款明细表D2-2')
  })

  it('版本回滚：回滚前已确认覆盖，直接重载；详情取不到也照样重载', async () => {
    const { opts, api } = setup(true)
    getWorkpaper.mockRejectedValueOnce(new Error('500'))
    await api.onServerRolledBack()
    expect(confirm).not.toHaveBeenCalled()
    expect(api.univerReloadEpoch.value).toBe(1)
    expect(opts.dirty.value).toBe(false)
    expect(msg.success).toHaveBeenCalledWith('底稿数据已刷新')
  })
})

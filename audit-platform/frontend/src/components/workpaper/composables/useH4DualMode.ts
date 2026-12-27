/**
 * useH4DualMode — H4 工程物资 HTML ↔ OnlyOffice 双模式切换
 *
 * Spec: .kiro/specs/h4-engineering-materials/ Task 3.3
 * Requirements: 3.8, 7.6
 *
 * - el-segmented 切换 HTML / OnlyOffice
 * - OO 健康检查（`health.data?.data?.healthy` 双层兼容）
 * - 切换前 autoSave
 * - localStorage 持久化 (per wpId)
 * - Follow useH3DualMode pattern
 */
import { ref, onMounted, type Ref } from 'vue'
import http from '@/utils/http'

export type H4RenderMode = 'html' | 'onlyoffice'

const STORAGE_PREFIX = 'h4-dual-mode:'

export interface UseH4DualModeOptions {
  wpId: Ref<string>
  sheetName?: Ref<string>
  /** 切换前自动保存回调 */
  autoSave?: () => Promise<void>
  /** 从 OO 切回 HTML 后 reload 数据 */
  reloadAll?: () => Promise<void>
}

export function useH4DualMode(options: UseH4DualModeOptions) {
  const { wpId, autoSave, reloadAll } = options

  const currentMode = ref<H4RenderMode>('html')
  const isOoAvailable = ref(false)
  const checking = ref(false)

  const modeOptions = [
    { label: '结构化视图', value: 'html' },
    { label: '在线编辑', value: 'onlyoffice' },
  ]

  function loadPersistedMode(): void {
    try {
      const saved = localStorage.getItem(STORAGE_PREFIX + wpId.value)
      if (saved === 'html' || saved === 'onlyoffice') currentMode.value = saved
    } catch { /* ignore */ }
  }

  function persistMode(mode: H4RenderMode): void {
    try {
      localStorage.setItem(STORAGE_PREFIX + wpId.value, mode)
    } catch { /* ignore */ }
  }

  /** OO 健康检查 — 使用 http.get 带鉴权（对齐 K10/K12 范式） */
  async function checkOoHealth(): Promise<boolean> {
    checking.value = true
    try {
      // http 拦截器只解包 {code,data} 信封：res 是完整 AxiosResponse，载荷在 res.data。
      // `res.healthy` 是对「已解包形态」的兼容兜底（真实 http 下恒 undefined；单测钉住了该兼容），声明为可选字段保留原行为
      const res: { data?: { healthy?: boolean } | null; healthy?: boolean } | null | undefined =
        await http.get('/api/workpapers/onlyoffice/health', { _silent: true } as any)
      const healthy = res?.data?.healthy ?? res?.healthy ?? false
      isOoAvailable.value = healthy
      return healthy
    } catch {
      isOoAvailable.value = false
      return false
    } finally {
      checking.value = false
    }
  }

  async function switchMode(target: H4RenderMode): Promise<void> {
    if (target === currentMode.value) return
    if (target === 'onlyoffice' && !isOoAvailable.value) return

    // autoSave before switching
    if (autoSave) {
      try { await autoSave() } catch { /* best effort */ }
    }

    if (target === 'onlyoffice') {
      currentMode.value = 'onlyoffice'
      persistMode('onlyoffice')
    } else {
      currentMode.value = 'html'
      persistMode('html')
      if (reloadAll) await reloadAll()
    }
  }

  function onModeChange(val: string | number | boolean): void {
    void switchMode(val as H4RenderMode)
  }

  onMounted(() => {
    loadPersistedMode()
    void checkOoHealth()
  })

  return {
    currentMode,
    isOoAvailable,
    checking,
    modeOptions,
    switchMode,
    onModeChange,
    checkOoHealth,
  }
}

export default useH4DualMode

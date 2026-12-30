/**
 * 截止测试样本量门槛 — 从项目 materiality 读取建议值
 * 订阅 materiality:changed 事件自动刷新（三次复盘 Fix A）
 */
import { ref, onBeforeUnmount, type Ref } from 'vue'
import http from '@/utils/http'
import { eventBus } from '@/utils/eventBus'
import { roundCents } from '@/utils/decimal'
import { fetchProjectAuditYear } from '@/composables/useProjectAuditYear'

/**
 * @param year 页签的审计年度；没有时取项目审计年度，都取不到不发请求。
 *   端点年度必填，原先不带 ⇒ 恒 422、门槛恒为空（spec page-4xx-and-open-without-write R1.3）。
 */
export function useCutoffMaterialityHint(projectId: Ref<string>, year?: Ref<number | null | undefined>) {
  const suggestedThreshold = ref<number | null>(null)
  const loading = ref(false)

  async function fetchHint(): Promise<number | null> {
    if (!projectId.value) return null
    const auditYear = year?.value ?? (await fetchProjectAuditYear(projectId.value)).year
    if (auditYear == null) return null
    loading.value = true
    try {
      const res = await http.get(`/api/projects/${projectId.value}/materiality`, {
        params: { year: auditYear },
        _silent: true,
      } as any)
      const data = res.data?.data ?? res.data
      const perf = Number(data?.performance_materiality ?? data?.performanceMateriality ?? 0)
      const overall = Number(data?.overall_materiality ?? data?.overallMateriality ?? 0)
      const base = perf > 0 ? perf : overall
      if (base > 0) {
        suggestedThreshold.value = roundCents(base * 0.05)
        return suggestedThreshold.value
      }
    } catch { /* silent */ } finally {
      loading.value = false
    }
    return null
  }

  // 订阅重要性变更事件，自动刷新门槛
  function _onMaterialityChanged(payload: { projectId: string }) {
    if (payload.projectId === projectId.value) fetchHint()
  }
  eventBus.on('materiality:changed', _onMaterialityChanged)
  onBeforeUnmount(() => { eventBus.off('materiality:changed', _onMaterialityChanged) })

  return { suggestedThreshold, loading, fetchHint }
}

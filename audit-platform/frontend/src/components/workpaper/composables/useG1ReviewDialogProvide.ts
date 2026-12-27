/**
 * useG1ReviewDialogProvide — G1 交易性金融资产入口复核对话 provider
 *
 * GtG1TradingFinancialAssets.vue 主入口调用，provide('openReviewDialog') 供各 section 标题栏
 * 复核按钮 inject。子组件通过 inject('openReviewDialog')(sectionId) 触发复核对话。
 *
 * 🔴 本文件当前**零消费方**，且与 `useWorkpaperScaffold` 内置的
 * `useWorkpaperReviewProvide` 功能重复（scaffold 已 `provide('openReviewDialog')`）。
 * `GtG1TradingFinancialAssets.vue` 实测走 scaffold，未调用本文件。
 * 同族另有 D1~D7 共 7 个同样零消费方的副本 —— 已由平台守卫
 * `orphanHostCoverage.spec.ts` 的 `MODULE_ORPHAN_BASELINE` 逐条钉住（只许缩短），
 * 收敛归属 spec `confirmation-orphan-and-amount-format-closure` §Notes。
 *
 * @see useWorkpaperReviewProvide（存活的统一出口） / useF2ReviewDialogProvide（唯一有真实消费方的副本）
 */
import { provide, type Ref } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { reviewUserOf } from '@/composables/useReviewDialog'
import { useReviewDialogProvider } from '@/composables/useReviewDialogProvider'

export function useG1ReviewDialogProvide(options: {
  wpId: Ref<string>
  projectId?: Ref<string>
}) {
  const auth = useAuthStore()
  const ctx = useReviewDialogProvider()

  function openReviewBySectionId(sectionId: string): void {
    const user = auth.user
    ctx.openReviewDialog({
      wpId: options.wpId.value,
      sectionId,
      sectionLabel: sectionId,
      currentUser: reviewUserOf(user),
      relatedData: options.projectId ? { projectId: options.projectId.value } : undefined,
    })
  }

  provide('openReviewDialog', openReviewBySectionId)

  return ctx
}

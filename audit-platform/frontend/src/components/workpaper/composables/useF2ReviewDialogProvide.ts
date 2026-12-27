/**
 * useF2ReviewDialogProvide — F2 三组入口复核对话 provider
 *
 * F2ReviewChip 传入 sectionId 字符串，此处映射为 ReviewDialogActivation 并挂载 GtReviewDialog。
 */
import { provide, type Ref } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { reviewUserOf } from '@/composables/useReviewDialog'
import { useReviewDialogProvider } from '@/composables/useReviewDialogProvider'

export function useF2ReviewDialogProvide(options: {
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

/**
 * useWorkpaperReviewProvide — 循环底稿通用复核对话 provider（D1–D7 等）
 *
 * 须在同组件 template 内挂载 GtWpReviewDialogHost（及可选 GtWpReviewRail）。
 */
import { provide, type Ref } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { reviewUserOf } from '@/composables/useReviewDialog'
import { useReviewDialogProvider } from '@/composables/useReviewDialogProvider'

export type WorkpaperOpenReviewParams = {
  sectionId: string
  sectionLabel?: string
  relatedData?: Record<string, unknown>
}

export type WorkpaperOpenReviewFn = (sectionIdOrParams: string | WorkpaperOpenReviewParams) => void

function normalizeParams(sectionIdOrParams: string | WorkpaperOpenReviewParams): WorkpaperOpenReviewParams {
  if (typeof sectionIdOrParams === 'string') {
    return { sectionId: sectionIdOrParams, sectionLabel: sectionIdOrParams }
  }
  return {
    sectionId: sectionIdOrParams.sectionId,
    sectionLabel: sectionIdOrParams.sectionLabel ?? sectionIdOrParams.sectionId,
    relatedData: sectionIdOrParams.relatedData,
  }
}

export function useWorkpaperReviewProvide(options: {
  wpId: Ref<string>
  projectId?: Ref<string>
}) {
  const auth = useAuthStore()
  const ctx = useReviewDialogProvider()

  const openReview: WorkpaperOpenReviewFn = (sectionIdOrParams) => {
    const params = normalizeParams(sectionIdOrParams)
    const user = auth.user
    ctx.openReviewDialog({
      wpId: options.wpId.value,
      sectionId: params.sectionId,
      sectionLabel: params.sectionLabel ?? params.sectionId,
      currentUser: reviewUserOf(user),
      relatedData: params.relatedData
        ?? (options.projectId ? { projectId: options.projectId.value } : undefined),
    })
  }

  provide('openReviewDialog', openReview)

  // 返回 ctx（含 openReviewDialog）+ openReview（供"既是 provider 又是 consumer"的
  // 单一组件在同一 setup 内直接触发复核，无需再 inject）。
  return Object.assign(ctx, { openReview })
}

export default useWorkpaperReviewProvide

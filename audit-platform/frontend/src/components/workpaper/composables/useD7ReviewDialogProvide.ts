/**
 * useD7ReviewDialogProvide — D7 复核对话 provider
 */
import { provide, type Ref } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { reviewUserOf } from '@/composables/useReviewDialog'
import { useReviewDialogProvider } from '@/composables/useReviewDialogProvider'

export type D7OpenReviewParams = {
  sectionId: string
  sectionLabel?: string
  relatedData?: Record<string, unknown>
}

export type D7OpenReviewFn = (sectionIdOrParams: string | D7OpenReviewParams) => void

function normalizeParams(sectionIdOrParams: string | D7OpenReviewParams): D7OpenReviewParams {
  if (typeof sectionIdOrParams === 'string') {
    return { sectionId: sectionIdOrParams, sectionLabel: sectionIdOrParams }
  }
  return {
    sectionId: sectionIdOrParams.sectionId,
    sectionLabel: sectionIdOrParams.sectionLabel ?? sectionIdOrParams.sectionId,
    relatedData: sectionIdOrParams.relatedData,
  }
}

export function useD7ReviewDialogProvide(options: {
  wpId: Ref<string>
  projectId?: Ref<string>
}) {
  const auth = useAuthStore()
  const ctx = useReviewDialogProvider()

  const openReview: D7OpenReviewFn = (sectionIdOrParams) => {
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

  return ctx
}

export default useD7ReviewDialogProvide

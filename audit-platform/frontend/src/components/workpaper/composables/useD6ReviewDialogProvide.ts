/**
 * useD6ReviewDialogProvide — D6 复核对话 provider
 */
import { provide, type Ref } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { reviewUserOf } from '@/composables/useReviewDialog'
import { useReviewDialogProvider } from '@/composables/useReviewDialogProvider'

export type D6OpenReviewParams = {
  sectionId: string
  sectionLabel?: string
  relatedData?: Record<string, unknown>
}

export type D6OpenReviewFn = (sectionIdOrParams: string | D6OpenReviewParams) => void

function normalizeParams(sectionIdOrParams: string | D6OpenReviewParams): D6OpenReviewParams {
  if (typeof sectionIdOrParams === 'string') {
    return { sectionId: sectionIdOrParams, sectionLabel: sectionIdOrParams }
  }
  return {
    sectionId: sectionIdOrParams.sectionId,
    sectionLabel: sectionIdOrParams.sectionLabel ?? sectionIdOrParams.sectionId,
    relatedData: sectionIdOrParams.relatedData,
  }
}

export function useD6ReviewDialogProvide(options: {
  wpId: Ref<string>
  projectId?: Ref<string>
}) {
  const auth = useAuthStore()
  const ctx = useReviewDialogProvider()

  const openReview: D6OpenReviewFn = (sectionIdOrParams) => {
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

export default useD6ReviewDialogProvide

/**
 * useI6Cutoff — 研发费用截止性测试（I6-5 / I6-6）
 * 基于 useCycleCutoff 通用引擎
 */
import type { MaybeRefOrGetter, Ref } from 'vue'
import {
  useCycleCutoff,
  type CutoffRow,
  type CutoffSampleCriteria,
  type CutoffDirection,
} from './useCycleCutoff'
import { I6_GROSS_FALLBACK_STANDARD } from './i6AccountScope'

export type { CutoffRow, CutoffSampleCriteria, CutoffDirection }

/**
 * 科目码只作兜底（研发费用标准码 6604；6602 是管理费用）；
 * 运行态由宿主传本项目报表取数口径的研发费用科目（accountCodes）。
 */
const I6_CUTOFF_CONFIG = {
  accountCode: I6_GROSS_FALLBACK_STANDARD,
  forwardRowsKey: 'I6-5-rows',
  backwardRowsKey: 'I6-6-rows',
  forwardCriteriaKey: 'I6-5-sample-criteria',
  backwardCriteriaKey: 'I6-6-sample-criteria',
  sharedCriteriaKey: 'I6-cutoff-shared-criteria',
  forwardSheetCode: 'I6-5',
  backwardSheetCode: 'I6-6',
  adjustmentSheetCode: 'I6-3',
  adjustmentRowsKey: 'I6-3-rows',
  draftDefaults: {
    reportItem: '研发费用',
    accountCode: I6_GROSS_FALLBACK_STANDARD,
    accountName: '研发费用',
    defaultIndexRef: 'I6',
  },
  defaultThresholdDays: 5,
} as const

export function useI6Cutoff(params: {
  allResponses: Ref<Map<string, any>>
  saveResponses: (sheetCode: string, data: Record<string, any>) => Promise<void>
  projectId: Ref<string>
  cutoffThresholdDays?: number
  year?: Ref<number | string | undefined> | number | string
  autoSaveMs?: number
  /** 本项目报表取数口径的研发费用科目码（宿主从 tbSourceCodes 取） */
  accountCodes?: MaybeRefOrGetter<readonly string[] | null | undefined>
  /** 本底稿 id：自动提取按本表排除已抽并经 cutoff-fill 留痕 */
  workpaperId?: MaybeRefOrGetter<string | null | undefined>
}): ReturnType<typeof useCycleCutoff> {
  return useCycleCutoff({
    config: I6_CUTOFF_CONFIG,
    ...params,
  })
}

export default useI6Cutoff

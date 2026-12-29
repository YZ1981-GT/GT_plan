/**
 * useI2Cutoff — 开发支出截止性测试（I2-13 / I2-14）
 * 基于 useCycleCutoff 通用引擎
 */
import type { MaybeRefOrGetter, Ref } from 'vue'
import {
  useCycleCutoff,
  type CutoffRow,
  type CutoffSampleCriteria,
  type CutoffDirection,
} from './useCycleCutoff'
import { I2_GROSS_FALLBACK_STANDARD } from './i2AccountScope'

export type { CutoffRow, CutoffSampleCriteria, CutoffDirection }

/** 科目码只作兜底（标准码 1704）；运行态由宿主传本项目报表取数口径的开发支出科目（accountCodes） */
const I2_CUTOFF_CONFIG = {
  accountCode: I2_GROSS_FALLBACK_STANDARD,
  forwardRowsKey: 'I2-13-rows',
  backwardRowsKey: 'I2-14-rows',
  forwardCriteriaKey: 'I2-13-sample-criteria',
  backwardCriteriaKey: 'I2-14-sample-criteria',
  sharedCriteriaKey: 'I2-cutoff-shared-criteria',
  forwardSheetCode: 'I2-13',
  backwardSheetCode: 'I2-14',
  adjustmentSheetCode: 'I2-3',
  adjustmentRowsKey: 'I2-3-rows',
  draftDefaults: {
    reportItem: '开发支出',
    accountCode: I2_GROSS_FALLBACK_STANDARD,
    accountName: '开发支出',
    defaultIndexRef: 'I2',
  },
  defaultThresholdDays: 5,
} as const

export function useI2Cutoff(params: {
  allResponses: Ref<Map<string, any>>
  saveResponses: (sheetCode: string, data: Record<string, any>) => Promise<void>
  projectId: Ref<string>
  cutoffThresholdDays?: number
  year?: Ref<number | string | undefined> | number | string
  autoSaveMs?: number
  /** 本项目报表取数口径的开发支出科目码（宿主从 tbSourceCodes 取） */
  accountCodes?: MaybeRefOrGetter<readonly string[] | null | undefined>
  /** 本底稿 id：自动提取按本表排除已抽并经 cutoff-fill 留痕 */
  workpaperId?: MaybeRefOrGetter<string | null | undefined>
}): ReturnType<typeof useCycleCutoff> {
  return useCycleCutoff({
    config: I2_CUTOFF_CONFIG,
    ...params,
  })
}

export default useI2Cutoff

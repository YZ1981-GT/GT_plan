/**
 * G3 应收股利 — 共享常量（单一真源）
 */
export const G3_WP_CODE = 'G3'
export const G3_ACCOUNT_CODE = '1131'

/** G3-1 审定行存储（remark JSON） */
export const G3_ADJ_STORAGE_KEY = 'G3-1-adj-rows'
export const G3_ADJ_TB_KEY = 'G3-1-adj-tb-1131'
export const G3_ADJ_NOTE_KEY = 'G3-1-adj-note'
export const G3_ADJ_CONCLUSION_KEY = 'G3-1-adj-conclusion'

/** G3-2 明细 */
export const G3_DETAIL_ROWS_KEY = 'G3-2-detail-rows'

/** G3-3 调整分录 */
export const G3_ADJUSTMENT_ROWS_KEY = 'G3-3-rows'

/**
 * G3-5 逾期
 *
 * @formula 逾期≥365 天 → 一年以上，否则一年内
 * @name 逾期天数 / 账龄拆分
 * @category logic_check
 * @sheet G3-5
 * @id g3-5.g3-overdue-storage-key
 * @order 10
 * @source 供 G3-1 账龄汇总（G3_OVERDUE_STORAGE_KEY）
 * @owner g3AdjudicationItems
 */
export const G3_OVERDUE_STORAGE_KEY = 'G3-5-overdue-rows'

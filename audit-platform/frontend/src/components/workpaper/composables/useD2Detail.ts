/**
 * useD2Detail — 明细表D2-2核心逻辑 composable (动态账龄版)
 *
 * Spec: .kiro/specs/aging-config-enhancement/
 * Task: 7.1
 *
 * 职责：
 * - DetailRow 类型定义（核心字段 + nested keyed 账龄: agingPrior/agingCurrent/agingAudited）
 * - rows reactive（从 D2-detail-rows remark JSON加载）
 * - 加载时自动检测旧 flat 格式，调用 migrateD2FlatToNested 迁移
 * - 保存时调用 stripLegacyFlatKeys 确保仅 nested 格式
 * - totalRow computed（SUM全部行各金额列 + 动态账龄段）
 * - searchQuery + filteredRows computed（模糊搜索客户名称）
 * - addRow / removeRow 动态行管理
 * - matchRelatedParty（关联方自动匹配）
 * - 行公式链自动计算（priorAudited/endBalance/currentUnadjusted/currentAudited）
 * - updateCell（编辑→公式重算→关联方匹配→debounce保存）
 * - useVirtualScroll computed（rows.length > 30 启用）
 * - 监听 aging-config:changed 事件，保留已有段数据/零初始化新增段
 * - 序列化/反序列化（JSON.stringify rows → D2-detail-rows remark字段）
 *
 * Requirements: 4.1, 4.2, 4.3, 4.5, 10.2, 10.3, 10.4
 */
import { ref, computed, watch, inject, onBeforeUnmount, type Ref, type ComputedRef } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { getAuthHeaders } from '@/utils/authToken'
import {
  parseNum,
  getAuditedAmount,
} from './useD2FormulaEngine'
import type { UseD2BaseOptions } from './useD2Adjudication'
import { useAgingConfig, createEmptyAgingData, type AgingSegment } from '@/composables/useAgingConfig'
import {
  isLegacyD2Format,
  migrateD2FlatToNested,
  stripLegacyFlatKeys,
  remapRowAgingData,
  type AgingData,
} from '@/composables/useAgingMigration'
import { D2_SAVE_ITEMS_KEY, type D2SaveItemsFn } from './d2InjectionKeys'
import { registerPendingFlusher } from '../sync/pendingWrites'
import { D2_CLASS_ROWS } from './d2AdjudicationModel'

/** 「信用风险组合方式」三类（与审定表 SUMIF 同一判据：严格相等） */
const D2_CREDIT_RISK_OPTIONS: readonly string[] = D2_CLASS_ROWS.map(c => c.classification)

// ─── Types ───────────────────────────────────────────────────────────────────

export interface DetailRow {
  rowId: string
  seq: number                    // 序号
  customerName: string           // 客户名称
  companyCode: string            // 公司代码
  relationType: string           // 关联方类型(非关联方/控股股东/实际控制人/其他关联方)
  // 期初(4列)
  priorUnadjusted: number
  priorAje: number
  priorRje: number
  priorAudited: number           // 自动计算 = priorUnadjusted + priorAje + priorRje
  // 期初审定账龄 (nested keyed)
  agingPrior: AgingData
  // 本期发生
  debitOccurrence: number        // 借方发生
  creditOccurrence: number       // 贷方发生
  endBalance: number             // 期末余额 = 期初审定 + 借方 - 贷方
  reclassification: number       // 被审计单位重分类
  currentUnadjusted: number      // 期末未审 = 期末余额 + 重分类
  // 期末未审账龄 (nested keyed)
  agingCurrent: AgingData
  // 调整
  currentAje: number             // 账项调整(Z列)
  currentRje: number             // 重分类调整(AA列)
  currentAudited: number         // 期末审定 = 期末未审 + AJE + RJE
  // 期末审定账龄 (nested keyed)
  agingAudited: AgingData
  // 分类与标记
  creditRiskClassification: string  // 信用风险组合方式(AI列): 单项计提/账龄组合/客户类型组合
  groupName: string              // 组合名称(AJ列)
  isConfirmation: boolean        // 是否函证
  postPayment: number            // 期后回款
  remark: string                 // 备注
}

/** 需要SUM求和的固定金额字段列表（不含动态账龄段） */
const FIXED_NUMERIC_FIELDS: (keyof DetailRow)[] = [
  'priorUnadjusted', 'priorAje', 'priorRje', 'priorAudited',
  'debitOccurrence', 'creditOccurrence', 'endBalance',
  'reclassification', 'currentUnadjusted',
  'currentAje', 'currentRje', 'currentAudited',
  'postPayment',
]

// ─── Helpers ─────────────────────────────────────────────────────────────────

/** 生成简易唯一ID（nanoid替代） */
function generateRowId(): string {
  return `dr-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 9)}`
}

/** 创建空行（使用动态 segments 初始化账龄数据） */
export function createEmptyRow(seq: number, segments: AgingSegment[]): DetailRow {
  const agingData = createEmptyAgingData(segments, 'D2')
  return {
    rowId: generateRowId(),
    seq,
    customerName: '',
    companyCode: '',
    relationType: '非关联方',
    priorUnadjusted: 0,
    priorAje: 0,
    priorRje: 0,
    priorAudited: 0,
    agingPrior: agingData.agingPrior,
    debitOccurrence: 0,
    creditOccurrence: 0,
    endBalance: 0,
    reclassification: 0,
    currentUnadjusted: 0,
    agingCurrent: agingData.agingCurrent!,
    currentAje: 0,
    currentRje: 0,
    currentAudited: 0,
    agingAudited: agingData.agingAudited,
    creditRiskClassification: '',
    groupName: '',
    isConfirmation: false,
    postPayment: 0,
    remark: '',
  }
}

/**
 * 行公式链自动计算（与权威模板「明细表D2-2」逐列一致）
 * - priorAudited = priorUnadjusted + priorAje + priorRje（H）
 * - endBalance = priorUnadjusted + debitOccurrence - creditOccurrence（Q = E + O - P）
 * - currentUnadjusted = endBalance + reclassification（S = Q + R）
 * - currentAudited = currentUnadjusted + currentAje + currentRje（AB = S + Z + AA）
 *
 * 🔴 期末余额以**期初未审**起算（spec oo-formula-recompute-not-tamper R4）：原先用期初审定，
 * 有期初调整的行在表单与 OnlyOffice 之间会来回变值（OO 按模板公式重算）。同 F1-2 裁决 F1-H3。
 *
 * @formula 期初未审 + 借方发生 − 贷方发生
 * @name 期末余额
 * @category 计算
 * @sheet D2-2
 * @id d2-2.closing-balance
 * @order 20
 * @source 借方科目期末余额（recalcRow）
 *
 * @formula 期末余额 + 被审计单位重分类
 * @name 期末未审
 * @category 计算
 * @sheet D2-2
 * @id d2-2.current-unadjusted
 * @order 30
 * @source 明细行期末未审（recalcRow）
 */
export function recalcRow(row: DetailRow): DetailRow {
  row.priorAudited = getAuditedAmount(
    parseNum(row.priorUnadjusted),
    parseNum(row.priorAje),
    parseNum(row.priorRje)
  )
  row.endBalance = parseNum(row.priorUnadjusted) + parseNum(row.debitOccurrence) - parseNum(row.creditOccurrence)
  row.currentUnadjusted = row.endBalance + parseNum(row.reclassification)
  row.currentAudited = getAuditedAmount(
    row.currentUnadjusted,
    parseNum(row.currentAje),
    parseNum(row.currentRje)
  )
  return row
}

/**
 * 对 nested aging 对象的所有 key 求和
 */
function sumAgingData(dataList: AgingData[]): AgingData {
  const result: AgingData = {}
  for (const data of dataList) {
    for (const [key, val] of Object.entries(data)) {
      result[key] = (result[key] || 0) + (Number(val) || 0)
    }
  }
  return result
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useD2Detail(options: UseD2BaseOptions & { relatedParties: Ref<string[]> }) {
  const { wpId, allResponses, isReadonly, relatedParties, projectId, bsDate } = options
  const injectedSave = inject<D2SaveItemsFn | undefined>(D2_SAVE_ITEMS_KEY, undefined)

  // ─── 引入 useAgingConfig（subject='D2'） ───────────────────────────────

  const { segments, bands } = useAgingConfig(projectId, 'D2')

  // ─── State ─────────────────────────────────────────────────────────────

  const rows = ref<DetailRow[]>([])
  const searchQuery = ref<string>('')
  let debounceTimer: ReturnType<typeof setTimeout> | null = null

  // ─── Load from allResponses ────────────────────────────────────────────

  function loadRows(): void {
    const response = allResponses.value.get('D2-detail-rows')
    const jsonStr = response?.remark
    if (!jsonStr) {
      rows.value = []
      return
    }
    try {
      const parsed = JSON.parse(jsonStr)
      if (Array.isArray(parsed)) {
        rows.value = parsed.map((raw: any, idx: number) => {
          // 旧 flat 格式检测与迁移 (Req 4.3, 10.2, 10.3)
          let migrated: any = raw
          if (isLegacyD2Format(raw)) {
            migrated = migrateD2FlatToNested(raw)
          }

          // 确保 nested aging 字段存在（防御性）
          const agingPrior: AgingData = (migrated.agingPrior && typeof migrated.agingPrior === 'object')
            ? { ...migrated.agingPrior }
            : {}
          const agingCurrent: AgingData = (migrated.agingCurrent && typeof migrated.agingCurrent === 'object')
            ? { ...migrated.agingCurrent }
            : {}
          const agingAudited: AgingData = (migrated.agingAudited && typeof migrated.agingAudited === 'object')
            ? { ...migrated.agingAudited }
            : {}

          const row: DetailRow = {
            rowId: migrated.rowId || generateRowId(),
            seq: migrated.seq ?? idx + 1,
            customerName: migrated.customerName || '',
            companyCode: migrated.companyCode || '',
            relationType: migrated.relationType || '非关联方',
            priorUnadjusted: parseNum(migrated.priorUnadjusted),
            priorAje: parseNum(migrated.priorAje),
            priorRje: parseNum(migrated.priorRje),
            priorAudited: parseNum(migrated.priorAudited),
            agingPrior,
            debitOccurrence: parseNum(migrated.debitOccurrence),
            creditOccurrence: parseNum(migrated.creditOccurrence),
            endBalance: parseNum(migrated.endBalance),
            reclassification: parseNum(migrated.reclassification),
            currentUnadjusted: parseNum(migrated.currentUnadjusted),
            agingCurrent,
            currentAje: parseNum(migrated.currentAje),
            currentRje: parseNum(migrated.currentRje),
            currentAudited: parseNum(migrated.currentAudited),
            agingAudited,
            creditRiskClassification: migrated.creditRiskClassification || '',
            groupName: migrated.groupName || '',
            isConfirmation: migrated.isConfirmation === true || migrated.isConfirmation === 'true',
            postPayment: parseNum(migrated.postPayment),
            remark: migrated.remark || '',
          }
          // Recalc formula fields to ensure consistency
          return recalcRow(row)
        })
      }
    } catch {
      rows.value = []
    }
  }

  // Watch allResponses for D2-detail-rows changes
  watch(
    () => allResponses.value.get('D2-detail-rows')?.remark,
    (newVal, oldVal) => {
      if (newVal == null || newVal === '') {
        if (rows.value.length === 0) return
        // 外部清空 store 时同步清空
        if (oldVal != null && oldVal !== '') loadRows()
        return
      }
      // 初始加载，或 OO→HTML / reloadHtml 换了 remark 真源时必须重载。
      // 🔴 旧逻辑「rows 非空就跳过」会让 applied 后 loadAll 的新 marker 永远进不了 DOM（G4-0d）。
      if (rows.value.length === 0 || newVal !== oldVal) {
        loadRows()
      }
    },
    { immediate: true }
  )

  // ─── Total Row ─────────────────────────────────────────────────────────

  /**
   * 合计行：SUM所有行各金额列 + 动态账龄段，不可编辑
   */
  const totalRow: ComputedRef<Partial<DetailRow>> = computed(() => {
    const result: Partial<DetailRow> = {
      rowId: '__total__',
      seq: 0,
      customerName: '合计',
      companyCode: '',
      relationType: '',
      creditRiskClassification: '',
      groupName: '',
      isConfirmation: false,
      remark: '',
    }
    // 固定金额字段求和
    for (const field of FIXED_NUMERIC_FIELDS) {
      (result as any)[field] = rows.value.reduce(
        (sum, row) => sum + parseNum((row as any)[field]),
        0
      )
    }
    // 动态账龄段求和
    result.agingPrior = sumAgingData(rows.value.map(r => r.agingPrior))
    result.agingCurrent = sumAgingData(rows.value.map(r => r.agingCurrent))
    result.agingAudited = sumAgingData(rows.value.map(r => r.agingAudited))

    return result
  })

  // ─── Search & Filter ───────────────────────────────────────────────────

  /**
   * 按客户名称模糊搜索，大小写不敏感
   */
  const filteredRows: ComputedRef<DetailRow[]> = computed(() => {
    const q = searchQuery.value.trim().toLowerCase()
    if (!q) return rows.value
    return rows.value.filter(row =>
      row.customerName.toLowerCase().includes(q)
    )
  })

  // ─── Row Management ────────────────────────────────────────────────────

  /**
   * 在合计行上方新增空行，使用当前 segments 初始化账龄数据
   */
  function addRow(): void {
    if (isReadonly.value) return
    const newSeq = rows.value.length + 1
    const newRow = createEmptyRow(newSeq, segments.value)
    rows.value.push(newRow)
    debounceSave()
  }

  /**
   * 删除指定行
   */
  function removeRow(rowId: string): void {
    if (isReadonly.value) return
    const idx = rows.value.findIndex(r => r.rowId === rowId)
    if (idx === -1) return
    rows.value.splice(idx, 1)
    // Resequence
    rows.value.forEach((r, i) => { r.seq = i + 1 })
    debounceSave()
  }

  // ─── Related Party Matching ────────────────────────────────────────────

  /**
   * 从 relatedParties 列表模糊匹配关联方
   * 使用 includes/contains 逻辑（不要求精确匹配）
   *
   * 返回关联方类型：匹配到 → '其他关联方'；未匹配 → '非关联方'
   *
   * @formula 客户名称 ⊇ 关联方清单关键词 → 其他关联方，否则非关联方
   * @name 关联方自动匹配
   * @category logic_check
   * @sheet D2-2
   * @id d2-2.related-party-match
   * @order 50
   * @source 编辑客户名称触发关联方匹配（matchRelatedParty）
   */
  function matchRelatedParty(name: string): string {
    if (!name || !relatedParties.value || relatedParties.value.length === 0) {
      return '非关联方'
    }
    const lowerName = name.toLowerCase()
    const matched = relatedParties.value.some(party =>
      party.toLowerCase().includes(lowerName) || lowerName.includes(party.toLowerCase())
    )
    return matched ? '其他关联方' : '非关联方'
  }

  // ─── Update Cell ───────────────────────────────────────────────────────

  /**
   * 编辑单元格 → 公式重算 → 触发关联方匹配(如编辑customerName) → debounce保存
   *
   * 支持 nested aging 字段更新：field 格式 "agingPrior.within1" / "agingCurrent.y1to2" 等
   *
   * @param rowId - 行唯一标识
   * @param field - 字段名（支持 dot notation for aging fields）
   * @param value - 新值
   */
  function updateCell(rowId: string, field: string, value: any): void {
    if (isReadonly.value) return

    const row = rows.value.find(r => r.rowId === rowId)
    if (!row) return

    // Handle nested aging field (e.g. "agingPrior.within1")
    if (field.startsWith('agingPrior.') || field.startsWith('agingCurrent.') || field.startsWith('agingAudited.')) {
      const [period, segKey] = field.split('.')
      const agingObj = (row as any)[period] as AgingData
      if (agingObj && segKey) {
        agingObj[segKey] = parseNum(value)
      }
    } else {
      // Update flat value
      const key = field as keyof DetailRow
      if (key === 'isConfirmation') {
        row.isConfirmation = value === true || value === 'true'
      } else if (FIXED_NUMERIC_FIELDS.includes(key)) {
        ;(row as any)[key] = parseNum(value)
      } else {
        ;(row as any)[key] = value
      }
    }

    // Recalculate formula chain
    recalcRow(row)

    // If customerName changed, auto-match related party
    if (field === 'customerName' && typeof value === 'string') {
      row.relationType = matchRelatedParty(value)
    }

    // Selection fields (creditRiskClassification, relationType, isConfirmation) → immediate save
    const immediateFields = ['creditRiskClassification', 'relationType', 'isConfirmation']
    if (immediateFields.includes(field)) {
      immediateSave()
    } else {
      debounceSave()
    }
  }

  /**
   * 把「信用风险组合方式」未填（不是三类之一）的行一次设为 `value`，返回改了几行。
   * 1260 行的明细逐行下拉不现实；平台不替审计师判断（不按金额 / 比例推断），由审计师选定后一次落库。
   * spec formula-hub-data-chain-closure §8.8
   */
  function fillBlankClassification(value: string): number {
    if (isReadonly.value || !D2_CREDIT_RISK_OPTIONS.includes(value)) return 0
    let count = 0
    for (const row of rows.value) {
      if (D2_CREDIT_RISK_OPTIONS.includes(row.creditRiskClassification)) continue
      row.creditRiskClassification = value
      count += 1
    }
    if (count > 0) immediateSave()
    return count
  }

  const blankClassificationCount: ComputedRef<number> = computed(
    () => rows.value.filter(r => !D2_CREDIT_RISK_OPTIONS.includes(r.creditRiskClassification)).length,
  )

  // ─── Virtual Scroll ────────────────────────────────────────────────────

  /**
   * 当行数超过30行时启用虚拟滚动
   */
  const useVirtualScroll: ComputedRef<boolean> = computed(() => {
    return rows.value.length > 30
  })

  // ─── Serialization & Save ──────────────────────────────────────────────

  /**
   * 序列化行数据为 JSON，存储到 D2-detail-rows remark 字段
   * 保存时调用 stripLegacyFlatKeys 确保不含 flat 字段 (Req 4.2, 10.4)
   */
  function serializeRows(): string {
    const cleanedRows = rows.value.map(row => stripLegacyFlatKeys(row))
    return JSON.stringify(cleanedRows)
  }

  function debounceSave(): void {
    if (debounceTimer) clearTimeout(debounceTimer)
    debounceTimer = setTimeout(() => {
      debounceTimer = null
      flushSave()
    }, 2000)
  }

  function immediateSave(): void {
    if (debounceTimer) {
      clearTimeout(debounceTimer)
      debounceTimer = null
    }
    flushSave()
  }

  function flushSave(): void {
    const json = serializeRows()
    // Update allResponses Map
    allResponses.value.set('D2-detail-rows', {
      item_id: 'D2-detail-rows',
      conclusion: null,
      remark: json,
    })
    // Dispatch save event
    dispatchSaveEvent()
  }

  /**
   * 触发保存事件（CustomEvent 'd2:save-items'，由 useD2FormData 监听处理）
   */
  function dispatchSaveEvent(): void {
    const item = {
      item_id: 'D2-detail-rows',
      conclusion: null,
      remark: serializeRows(),
    }
    if (injectedSave) {
      void injectedSave([item])
      return
    }
    try {
      window.dispatchEvent(new CustomEvent('d2:save-items', { detail: { items: [item] } }))
    } catch {
      // legacy fallback only
    }
  }

  // ─── Aging Config Change Handling (Req 4.5) ────────────────────────────

  /**
   * 监听 aging-config:changed 事件，保留已有段数据/零初始化新增段
   */
  function onAgingConfigChanged(): void {
    if (rows.value.length === 0) return

    const newSegments = segments.value
    if (!newSegments || newSegments.length === 0) return

    // 重新映射每一行的 aging 数据
    rows.value = rows.value.map(row => {
      const remapped = remapRowAgingData(row, newSegments, true /* isThreePeriod */)
      return {
        ...row,
        agingPrior: remapped.agingPrior,
        agingCurrent: remapped.agingCurrent,
        agingAudited: remapped.agingAudited,
      }
    })

    // 配置变更后触发保存
    debounceSave()
  }

  window.addEventListener('aging-config:changed', onAgingConfigChanged)

  // ─── Import from Aux Balance (Task 45.1) ────────────────────────────

  /**
   * 从辅助余额表导入客户明细数据。
   *
   * 🔴 G-C 迁移（spec four-table-extraction-entry-completion / Task 4）：
   * 原实现 GET 通用读端点 `/ledger/aux-balance-detail?account_code=1122&dim_type=客户`
   * 并**客户端 GROUP BY aux_name**（平台第 5 套归集）+ 硬编码 1122/客户 + 写派生列
   * `endBalance`（违 Property 4）。现改调后端新端点
   * `POST /api/workpapers/{wpId}/d2/import-aux-balance`，由共享件
   * `aggregate_aux_by_name_ex` 统一归集（`get_active_filter` 治理数据集双算 ①；
   * `pick_aux_type` 锁单一维度治理 ② —— 1122 同时挂「业态/客户/集团内外」，不锁会 2×；
   * 报表映射 BS-006 解析前缀治理 ③）。前端只按后端返回的**录入列** merge，
   * 不再客户端聚合、不写派生列（派生列交 recalc）。
   *
   * merge模式：按客户名去重，只填后端返回的录入列，不覆盖已有 AJE/RJE/账龄。
   * @returns { imported, updated, added } 摘要
   *
   * @formula 取 1122 客户维度辅助余额（期初/借方/贷方/期末），按客户名去重合并
   * @name 从辅助余额表导入
   * @category 取数
   * @sheet D2-2
   * @id d2-2.import-aux-balance
   * @order 60
   * @source 从辅助余额表导入，不覆盖 AJE/RJE/账龄（importFromAuxBalance）
   */
  async function importFromAuxBalance(
    _projectId?: string,
    opts: {
      /**
       * 已有行的期初未审 / 借方 / 贷方与余额表不一致（手工改过，或四表重新导入过）时问一次是否用余额表覆盖；
       * 返回 true ⇒ 这些行的三列改成余额表数（之后统一刷新按四表跟随，formula-hub §8.11）。不传 = 手工优先（原行为）。
       */
      confirmOverwrite?: (names: string[]) => Promise<boolean>
    } = {},
  ): Promise<{ imported: number; updated: number; added: number; truncated: boolean }> {
    const empty = { imported: 0, updated: 0, added: 0, truncated: false }
    const wid = wpId?.value
    if (!wid) return empty
    try {
      const http = (await import('@/utils/http')).default
      const res: any = await http.post(`/api/workpapers/${wid}/d2/import-aux-balance`, {})
      // ResponseWrapperMiddleware 后统一从 response.data 读业务载荷
      const data = res?.data ?? res ?? {}
      const importedRows: any[] = Array.isArray(data.rows) ? data.rows : []

      // 0 行：按后端 reason 码给可辨别中文提示（Requirement 4.4 / 5.2）
      if (importedRows.length === 0) {
        ElMessage.info(String(data.message || '未从辅助余额表取到数据'))
        return empty
      }

      // 按客户名去重 merge（只填后端返回的录入列，不写派生列 / Property 4）
      const findRow = (name: string) => rows.value.find(r => r.customerName.trim().toLowerCase() === name.toLowerCase())
      const FIELDS = ['priorUnadjusted', 'debitOccurrence', 'creditOccurrence'] as const
      const conflicts = new Set<string>()
      for (const item of importedRows) {
        const name = String(item.customerName || item.aux_name || '').trim()
        const row = name ? findRow(name) : undefined
        if (row && FIELDS.some(f => row[f] && Math.abs(row[f] - (Number(item[f]) || 0)) >= 0.005)) conflicts.add(name)
      }
      const overwrite = conflicts.size > 0 && opts.confirmOverwrite ? await opts.confirmOverwrite([...conflicts]) : false
      let updated = 0
      let added = 0
      for (const item of importedRows) {
        const customerName = String(item.customerName || item.aux_name || '').trim()
        if (!customerName) continue
        const existing = findRow(customerName)
        if (existing) {
          // 手工优先：只在字段缺失/为 0 时填录入列；确认过覆盖的行三列都换成余额表数
          for (const f of FIELDS) {
            if (!existing[f] || (overwrite && conflicts.has(customerName))) existing[f] = Number(item[f]) || 0
          }
          recalcRow(existing)
          updated++
        } else {
          const newRow = createEmptyRow(rows.value.length + 1, segments.value)
          newRow.customerName = customerName
          newRow.priorUnadjusted = Number(item.priorUnadjusted) || 0
          newRow.debitOccurrence = Number(item.debitOccurrence) || 0
          newRow.creditOccurrence = Number(item.creditOccurrence) || 0
          recalcRow(newRow)
          rows.value.push(newRow)
          added++
        }
      }

      const imported = updated + added
      if (imported > 0) debounceSave()
      // 超过单次导入上限：有客户没导入 ⇒ 明细合计必与科目余额不符，必须让人看见（不报成成功）
      const truncated = data.truncated === true
      if (truncated) {
        ElMessage.warning({
          message: String(data.message || data.warning || '客户数超过单次导入上限，部分客户未导入，请补录'),
          duration: 10000,
          showClose: true,
        })
      } else {
        ElMessage.success(String(data.message || `从余额表导入完成：更新${updated}行，新增${added}行`))
      }
      return { imported, updated, added, truncated }
    } catch {
      ElMessage.error('从余额表导入失败')
      return empty
    }
  }

  // ─── Import Post-Period Collection (期后回款取数) ──────────────────────

  /**
   * 从序时账取期后回款（基准日后科目 1122 贷方发生额），按客户归集填入 postPayment。
   *
   * 数据源：GET /ledger/entries/1122?year={bsYear+1}&date_from&date_to（贷方=应收减少=收款）
   * 归集：按客户名规范化匹配分录摘要(summary)/对方科目(counterpart_account)，仅精确包含才计入。
   * 交互：预览"匹配 N 户合计 X / 未匹配 M 笔合计 Y"→确认后合并填入（不覆盖已手工填写的非零值）。
   *
   * 期后回款是函证的核心替代程序，也是 ECL 可回收性信号；无法精确归集的由审计师手工分配。
   * @param monthsAfter 取数窗口月数（默认 6，覆盖典型审计报告日）
   *
   * @formula 取基准日后 1122 贷方发生额，按客户名归集填入期后回款列
   * @name 期后回款取数
   * @category 取数
   * @sheet D2-2
   * @id d2-2.post-payment-from-ledger
   * @order 70
   * @source 序时账 1122 贷方=收款（importPostPaymentFromLedger）
   */
  async function importPostPaymentFromLedger(monthsAfter = 6): Promise<{ matched: number; filledAmount: number; unmatchedCount: number; unmatchedAmount: number }> {
    const empty = { matched: 0, filledAmount: 0, unmatchedCount: 0, unmatchedAmount: 0 }
    if (isReadonly.value) return empty
    if (rows.value.length === 0) {
      ElMessage.info('请先录入或导入明细客户后再取期后回款')
      return empty
    }
    const pid = projectId?.value
    if (!pid) {
      ElMessage.warning('缺少项目信息，无法取数')
      return empty
    }

    // 解析基准日 → 期后窗口
    let bs = (bsDate?.value || '').trim()
    if (!/^\d{4}-\d{2}-\d{2}$/.test(bs)) {
      ElMessage.warning('资产负债表日无效，无法确定期后回款窗口')
      return empty
    }
    const bsYear = Number(bs.slice(0, 4))
    const start = new Date(`${bs}T00:00:00`)
    start.setDate(start.getDate() + 1)
    const end = new Date(start)
    end.setMonth(end.getMonth() + monthsAfter)
    const fmt = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
    const dateFrom = fmt(start)
    const dateTo = fmt(end)
    const postYear = start.getFullYear() // 期后回款通常发生在基准日次年

    try {
      const authHeaders = getAuthHeaders()
      const url = `/api/projects/${pid}/ledger/entries/1122?year=${postYear}`
        + `&date_from=${encodeURIComponent(dateFrom)}&date_to=${encodeURIComponent(dateTo)}&limit=1000`
      const resp = await fetch(url, { headers: authHeaders })
      if (!resp.ok) {
        ElMessage.info(`期后（${postYear}年）序时账无数据或未导入`)
        return empty
      }
      const result = await resp.json()
      const payload = result?.data ?? result
      const items: any[] = Array.isArray(payload) ? payload
        : Array.isArray(payload?.items) ? payload.items
        : Array.isArray(payload?.ledger?.items) ? payload.ledger.items
        : []

      if (items.length === 0) {
        ElMessage.info(`期后（${dateFrom} 至 ${dateTo}）无 1122 收款分录`)
        return empty
      }

      // 贷方发生额 = 收款；按客户名归集
      const rowSums = new Map<string, number>() // rowId → 归集金额
      let unmatchedCount = 0
      let unmatchedAmount = 0

      for (const it of items) {
        const credit = Number(it.credit_amount) || 0
        if (credit <= 0) continue // 只取贷方收款
        const text = normalizeName(`${it.summary ?? ''} ${it.counterpart_account ?? ''} ${it.aux_name ?? ''}`)
        let hit: DetailRow | null = null
        for (const row of rows.value) {
          const name = normalizeName(row.customerName)
          if (name.length >= 2 && text.includes(name)) { hit = row; break }
        }
        if (hit) {
          rowSums.set(hit.rowId, (rowSums.get(hit.rowId) || 0) + credit)
        } else {
          unmatchedCount++
          unmatchedAmount += credit
        }
      }

      const matched = rowSums.size
      const filledAmount = Array.from(rowSums.values()).reduce((s, v) => s + v, 0)

      if (matched === 0 && unmatchedCount === 0) {
        ElMessage.info('期后窗口内无收款分录')
        return empty
      }

      const fmtAmt = (v: number) => v.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
      try {
        await ElMessageBox.confirm(
          `期后窗口 ${dateFrom} 至 ${dateTo}（${postYear}年）：\n`
          + `可归集 ${matched} 户，合计回款 ${fmtAmt(filledAmount)} 元；\n`
          + `未匹配 ${unmatchedCount} 笔，合计 ${fmtAmt(unmatchedAmount)} 元（需手工分配）。\n`
          + `确认后将按客户填入"期后回款"列（覆盖同客户原值），是否继续？`,
          '期后回款取数确认',
          { confirmButtonText: '填入', cancelButtonText: '取消', type: 'warning', dangerouslyUseHTMLString: false },
        )
      } catch {
        return empty // 用户取消
      }

      for (const [rowId, amt] of rowSums) {
        const row = rows.value.find(r => r.rowId === rowId)
        if (row) row.postPayment = amt
      }
      if (matched > 0) debounceSave()

      ElMessage.success(`期后回款取数完成：填入 ${matched} 户，合计 ${fmtAmt(filledAmount)} 元`)
      return { matched, filledAmount, unmatchedCount, unmatchedAmount }
    } catch {
      ElMessage.error('期后回款取数失败')
      return empty
    }
  }

  // ─── Lifecycle ─────────────────────────────────────────────────────────

  /** 名称规范化：去首尾/中间空白 + 全角空格 + 小写，用于稳健匹配 */
  function normalizeName(v: unknown): string {
    return String(v ?? '')
      .replace(/[\s\u3000]+/g, '')
      .trim()
      .toLowerCase()
  }

  /**
   * EventBus listener for confirmation:completed (Task 44.1)
   *
   * 匹配策略（稳健化，替代原单向子串 includes）：
   * 1. 若 payload 带稳定键（companyCode/counterpartyCode）→ 优先按 companyCode 精确匹配
   * 2. 否则按规范化名称：精确相等优先；无精确命中再退双向包含（规避同名简称误配）
   * 3. 忽略汇总占位 '__summary__' 与空名称
   */
  function onConfirmationCompleted(e: Event): void {
    const detail = (e as CustomEvent).detail
    if (!detail || !detail.customerName) return
    if (detail.customerName === '__summary__') return

    const targetCode = normalizeName(detail.companyCode ?? detail.counterpartyCode)
    const targetName = normalizeName(detail.customerName)
    if (!targetName && !targetCode) return

    function markRow(row: DetailRow): void {
      row.isConfirmation = true
      ;(row as any)._confirmationAutoMarked = true
    }

    let matched = false

    // 1. 稳定键（companyCode）精确匹配优先
    if (targetCode) {
      for (const row of rows.value) {
        if (normalizeName(row.companyCode) === targetCode) {
          markRow(row)
          matched = true
        }
      }
    }

    // 2. 名称精确相等
    if (!matched) {
      for (const row of rows.value) {
        if (normalizeName(row.customerName) === targetName) {
          markRow(row)
          matched = true
        }
      }
    }

    // 3. 双向包含兜底（仅在无精确命中时）
    if (!matched) {
      for (const row of rows.value) {
        const rowName = normalizeName(row.customerName)
        if (rowName && (rowName.includes(targetName) || targetName.includes(rowName))) {
          markRow(row)
          matched = true
        }
      }
    }

    if (matched) {
      debounceSave()
    }
  }

  // Register EventBus listener
  window.addEventListener('confirmation:completed', onConfirmationCompleted)

  // 🔴 R20（spec d2-online-edit-platform-closure）：切「在线编辑」前桥统一 flushPendingWrites()。
  //    防抖窗口里的编辑必须立即落库，否则宿主读到旧 store（见 sync/pendingWrites.ts）；
  //    语义与下面卸载时那段相同，写出口经宿主的 d2SaveItems 追踪在途。
  registerPendingFlusher(() => {
    if (debounceTimer) {
      clearTimeout(debounceTimer)
      debounceTimer = null
      flushSave()
    }
  })

  onBeforeUnmount(() => {
    if (debounceTimer) {
      clearTimeout(debounceTimer)
      debounceTimer = null
      flushSave()
    }
    window.removeEventListener('confirmation:completed', onConfirmationCompleted)
    window.removeEventListener('aging-config:changed', onAgingConfigChanged)
  })

  // ─── Return ────────────────────────────────────────────────────────────

  return {
    // 行数据
    rows,
    filteredRows,
    totalRow,

    // 搜索
    searchQuery,

    // 行操作
    addRow,
    removeRow,
    updateCell,
    fillBlankClassification,
    blankClassificationCount,

    // 关联方匹配
    matchRelatedParty,

    // 虚拟滚动
    useVirtualScroll,

    // 导入
    importFromAuxBalance,
    importPostPaymentFromLedger,

    // 账龄配置（供模板/视图渲染使用）
    segments,
    bands,

    // 工具方法（供外部/测试使用）
    loadRows,
    serializeRows,
  }
}

export default useD2Detail

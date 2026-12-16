/**
 * useD5Detail — D5-2 明细表核心逻辑 composable
 *
 * Spec: .kiro/specs/d5-receivables-financing/
 * Task: 7.1
 *
 * 职责：
 * - 定义 DetailRow 类型（17列完整字段 A~Q）
 * - rows reactive（从D5-2-rows加载JSON数组）
 * - 行内公式自动计算（F=C+D+E, J=F+H-I, L=J+K, O=L+M+N）
 * - subtotalByCategory computed（应收票据小计/应收账款小计）+ totalRow computed
 * - addRow/removeRow/updateCell
 * - importFromD1（EventBus请求D1出售模式票据）
 * - importFromD2（EventBus请求D2出售模式账款）
 * - importFromAuxBalance（调后端API从tb_aux_balance科目1124导入）
 * - 对"类别"列应用下拉选择（应收票据/应收账款）
 * - 抽凭回填 / 挂凭导入 / 撤销 / 年审阶段预审行只读：共享回填函数 `useVoucherCheckFill`（一个样本一行，
 *   按分录指纹去重，行元数据 `_gt` 随行 JSON 落库；spec voucher-identity-writeback-and-audit-phase 任务 10）
 *
 * Requirements: 4.1-4.9, 5.1-5.7
 */
import { newUuid } from '@/utils/uuid'
import { ref, computed, watch, onBeforeUnmount, type Ref, type ComputedRef } from 'vue'
import { ElMessage } from 'element-plus'
import {
  parseNum,
  calcAuditedAmount,
  calcEndBalance,
  calcEndUnadjusted,
  calcEndAudited,
  calcSubtotal,
} from './useD5FormulaEngine'
import { api } from '@/services/apiProxy'
import http from '@/utils/http'
import {
  parseAuxImportResponse,
  auxImportPrompt,
  AUX_IMPORT_NETWORK_ERROR_PROMPT,
} from './fourTableAuxImportFeedback'
import type { ChecklistResponse } from './useD5FormData'
import { legacyIdentity, metaOf, useVoucherCheckFill, withRowMeta, type PreparedItem } from './shared/voucherCheckFill'

// ─── Types ───────────────────────────────────────────────────────────────────

export interface DetailRow {
  rowId: string
  category: string            // A: 类别（应收票据/应收账款）
  itemName: string            // B: 明细项目
  priorUnadjusted: number     // C: 期初未审
  priorAje: number            // D: 期初AJE
  priorRje: number            // E: 期初RJE
  priorAudited: number        // F: =C+D+E（自动）
  ociImpairment: number       // G: OCI减值准备余额
  periodIncrease: number      // H: 本期增加
  periodDecrease: number      // I: 本期减少
  endBalance: number          // J: =F+H-I（自动）
  entityReclass: number       // K: 被审计单位重分类
  endUnadjusted: number       // L: =J+K（自动）
  endAje: number              // M: 期末账项调整
  endRje: number              // N: 期末重分类调整
  endAudited: number          // O: =L+M+N（自动）
  endOciImpairment: number    // P: 期末OCI减值
  postRealized: number        // R: 期后兑现金额(验证完整性)
  eclStage: string            // S: ECL信用风险阶段(阶段一/阶段二/阶段三)
  remark: string              // Q: 备注
}

export type SaveFn = (itemId: string, data: Partial<ChecklistResponse>) => Promise<void>
export type DebouncedSaveFn = (itemId: string, data: Partial<ChecklistResponse>) => void

export interface UseD5DetailOptions {
  allResponses: Ref<Map<string, ChecklistResponse>>
  wpId: Ref<string>
  projectId: Ref<string>
  saveImmediate: SaveFn
  debouncedSave: DebouncedSaveFn
  isReadonly: Ref<boolean>
  /** 从余额表导入成功后由宿主重载 allResponses（级联审定表/披露刷新，Requirement 4.6）。 */
  onImported?: () => Promise<void> | void
}

// ─── Constants ───────────────────────────────────────────────────────────────

const ITEM_ID_ROWS = 'D5-2-rows'

/** 类别下拉选项 */
export const CATEGORY_OPTIONS = ['应收票据', '应收账款'] as const

// ─── Helpers ─────────────────────────────────────────────────────────────────

function generateRowId(): string {
  return `row-${newUuid()}`
}

/** 安全解析 JSON 数组 */
function safeParseRows(jsonStr: string | null | undefined): DetailRow[] {
  if (!jsonStr) return []
  try {
    const parsed = JSON.parse(jsonStr)
    return Array.isArray(parsed) ? parsed.map(normalizeRow) : []
  } catch {
    return []
  }
}

/** 规范化行数据，确保所有字段存在且类型正确 */
function normalizeRow(raw: any): DetailRow {
  return withRowMeta<DetailRow>({
    rowId: raw.rowId || generateRowId(),
    category: raw.category || '',
    itemName: raw.itemName || '',
    priorUnadjusted: parseNum(raw.priorUnadjusted),
    priorAje: parseNum(raw.priorAje),
    priorRje: parseNum(raw.priorRje),
    priorAudited: parseNum(raw.priorAudited),
    ociImpairment: parseNum(raw.ociImpairment),
    periodIncrease: parseNum(raw.periodIncrease),
    periodDecrease: parseNum(raw.periodDecrease),
    endBalance: parseNum(raw.endBalance),
    entityReclass: parseNum(raw.entityReclass),
    endUnadjusted: parseNum(raw.endUnadjusted),
    endAje: parseNum(raw.endAje),
    endRje: parseNum(raw.endRje),
    endAudited: parseNum(raw.endAudited),
    endOciImpairment: parseNum(raw.endOciImpairment),
    postRealized: parseNum(raw.postRealized),
    eclStage: raw.eclStage || '',
    remark: raw.remark || '',
  }, raw)
}

/**
 * 对单行重新计算公式链（与权威模板「应收款项融资明细表D5-2」逐列一致）：
 * F = C + D + E（期初审定 = 期初未审 + AJE + RJE）
 * J = C + H - I（期末余额 = 期初未审 + 本期增加 - 本期减少）
 * L = J + K（期末未审余额 = 期末余额 + 重分类）
 * O = L + M + N（期末审定余额 = 期末未审 + 账项调整 + 重分类调整）
 *
 * 🔴 J 以期初未审起算（spec oo-formula-recompute-not-tamper R4，同 F1-2 裁决 F1-H3「以模板为准」）。
 * O 以期末未审 L 起算、含被审计单位重分类 K：权威模板 O 列原为 =J+N+M（漏了 K），
 * spec oo-writeback-template-parity-closure R1 已把模板改成 =L+M+N（用户 2026-10-26 确认），
 * 表单与 OnlyOffice 两侧同口径。
 */
export function recalcRow(row: DetailRow): DetailRow {
  const F = calcAuditedAmount(row.priorUnadjusted, row.priorAje, row.priorRje)
  const J = calcEndBalance(row.priorUnadjusted, row.periodIncrease, row.periodDecrease)
  const L = calcEndUnadjusted(J, row.entityReclass)
  const O = calcEndAudited(L, row.endAje, row.endRje)

  return {
    ...row,
    priorAudited: F,
    endBalance: J,
    endUnadjusted: L,
    endAudited: O,
  }
}

/** 创建空行（所有数值为 0） */
export function createEmptyRow(): DetailRow {
  return {
    rowId: generateRowId(),
    category: '',
    itemName: '',
    priorUnadjusted: 0,
    priorAje: 0,
    priorRje: 0,
    priorAudited: 0,
    ociImpairment: 0,
    periodIncrease: 0,
    periodDecrease: 0,
    endBalance: 0,
    entityReclass: 0,
    endUnadjusted: 0,
    endAje: 0,
    endRje: 0,
    endAudited: 0,
    endOciImpairment: 0,
    postRealized: 0,
    eclStage: '',
    remark: '',
  }
}

/**
 * 计算一组行的各列合计（用于 subtotal / total）
 */
function sumRows(rows: DetailRow[], label: string): DetailRow {
  return {
    rowId: `__${label}__`,
    category: label,
    itemName: '',
    priorUnadjusted: calcSubtotal(rows.map(r => r.priorUnadjusted)),
    priorAje: calcSubtotal(rows.map(r => r.priorAje)),
    priorRje: calcSubtotal(rows.map(r => r.priorRje)),
    priorAudited: calcSubtotal(rows.map(r => r.priorAudited)),
    ociImpairment: calcSubtotal(rows.map(r => r.ociImpairment)),
    periodIncrease: calcSubtotal(rows.map(r => r.periodIncrease)),
    periodDecrease: calcSubtotal(rows.map(r => r.periodDecrease)),
    endBalance: calcSubtotal(rows.map(r => r.endBalance)),
    entityReclass: calcSubtotal(rows.map(r => r.entityReclass)),
    endUnadjusted: calcSubtotal(rows.map(r => r.endUnadjusted)),
    endAje: calcSubtotal(rows.map(r => r.endAje)),
    endRje: calcSubtotal(rows.map(r => r.endRje)),
    endAudited: calcSubtotal(rows.map(r => r.endAudited)),
    endOciImpairment: calcSubtotal(rows.map(r => r.endOciImpairment)),
    postRealized: calcSubtotal(rows.map(r => r.postRealized)),
    eclStage: '',
    remark: '',
  }
}

// ─── 抽凭回填 / 挂凭导入（共享回填函数，spec voucher-identity-writeback-and-audit-phase 任务 10） ───

const SAMPLED_REMARK = /^抽凭:\s*(.+)$/

/** 共享回填函数的待写入项 → 明细行：一个样本一行（对方科目按后端配对拼接），借方记本期增加、贷方记本期减少 */
export function mapSampleToDetailRow(item: PreparedItem): DetailRow {
  const s = item.sample as PreparedItem['sample'] & { summary?: string | null }
  const row = createEmptyRow()
  row.category = '应收票据'
  row.itemName = (item.counterpartAccountName && item.counterpartAccountName !== item.counterpartAccount
    ? item.counterpartAccountName : item.counterpartAccount) || s.summary || ''
  row.periodIncrease = parseNum(item.debitAmount)
  row.periodDecrease = parseNum(item.creditAmount)
  row.remark = `抽凭: ${s.voucherNo || ''}`
  return recalcRow(row)
}

/** 旧行（没有 `_gt`）的身份：备注「抽凭: 凭证号」里的凭证号 + 本期增减金额（明细行不记凭证日期）；非抽凭行不参与 */
export function detailLegacyKey(r: DetailRow): string | null {
  const no = SAMPLED_REMARK.exec(String(r.remark ?? '').trim())?.[1]
  return no ? legacyIdentity({ voucherNo: no, voucherDate: '', debitAmount: r.periodIncrease, creditAmount: r.periodDecrease }) : null
}

/** 明细行上是否已录入了余额 / 调整 / ECL 等（替换 / 撤销前先确认）；回填只写类别、明细项目、本期增减与备注 */
export function hasDetailContent(r: DetailRow): boolean {
  const own = ['priorUnadjusted', 'priorAje', 'priorRje', 'ociImpairment', 'entityReclass', 'endAje', 'endRje',
    'endOciImpairment', 'postRealized'] as const
  return own.some(k => parseNum(r[k]) !== 0) || !!String(r.eclStage ?? '').trim()
    || (!!r.remark && !SAMPLED_REMARK.test(String(r.remark).trim()))
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useD5Detail(options: UseD5DetailOptions) {
  const { allResponses, wpId, projectId, debouncedSave, isReadonly, onImported } = options

  const eventListeners: Array<{ event: string; handler: (e: Event) => void }> = []

  // ─── Reactive rows ───────────────────────────────────────────────────

  const rows = ref<DetailRow[]>([])

  // 抽凭回填 / 挂凭导入 / 撤销 / 年审阶段预审行只读：共享回填函数（一个样本一行）
  const voucherFill = useVoucherCheckFill<DetailRow>({
    projectId,
    tables: rows,
    policy: 'join',
    readonly: isReadonly,
    mapSampleToRow: item => mapSampleToDetailRow(item),
    persist: () => options.saveImmediate(ITEM_ID_ROWS, { remark: rowsJson() }),
    hasUserContent: hasDetailContent,
    legacy: detailLegacyKey,
  })

  // Load rows from allResponses
  watch(
    () => allResponses.value.get(ITEM_ID_ROWS)?.remark,
    (jsonStr) => {
      const parsed = safeParseRows(jsonStr)
      // Recalculate formula chain for each row
      rows.value = parsed.map(recalcRow)
      voucherFill.markLoaded()
    },
    { immediate: true },
  )

  // ─── Persist ─────────────────────────────────────────────────────────

  /** 行 JSON（年审阶段预审行按读入版本写回，防绕过） */
  function rowsJson(): string {
    return JSON.stringify(voucherFill.guardPersist(rows.value))
  }

  function persistRows(): void {
    debouncedSave(ITEM_ID_ROWS, { remark: rowsJson() })
  }

  /** 年审阶段的预审行只读（不可改、不可删） */
  function lockedRow(rowId: string): boolean {
    const row = rows.value.find(r => r.rowId === rowId)
    return !!row && voucherFill.isRowLocked(row)
  }

  // ─── subtotalByCategory computed ─────────────────────────────────────

  /**
   * 按类别分组小计：应收票据小计 + 应收账款小计
   */
  const subtotalByCategory: ComputedRef<Record<string, DetailRow>> = computed(() => {
    const result: Record<string, DetailRow> = {}

    for (const cat of CATEGORY_OPTIONS) {
      const catRows = rows.value.filter(r => r.category === cat)
      result[cat] = sumRows(catRows, `${cat}小计`)
    }

    return result
  })

  // ─── totalRow computed ───────────────────────────────────────────────

  /**
   * 总合计行：所有明细行的合计
   *
   * @formula Σ 明细行（按类别另出应收票据 / 应收账款小计）
   * @name 明细合计
   * @category 计算
   * @sheet D5-2
   * @id d5-2.total
   * @order 50
   * @source 明细表合计行与按类别小计（totalRow、subtotalByCategory）
   */
  const totalRow: ComputedRef<DetailRow> = computed(() => {
    return sumRows(rows.value, '合计')
  })

  // ─── addRow ──────────────────────────────────────────────────────────

  function addRow(): void {
    if (isReadonly.value) return
    const newRow = createEmptyRow()
    rows.value = [...rows.value, newRow]
    persistRows()
  }

  // ─── removeRow ───────────────────────────────────────────────────────

  function removeRow(rowId: string): void {
    if (isReadonly.value || lockedRow(rowId)) return
    rows.value = rows.value.filter(r => r.rowId !== rowId)
    persistRows()
  }

  // ─── updateCell ──────────────────────────────────────────────────────

  function updateCell(rowId: string, field: string, value: any): void {
    if (isReadonly.value || lockedRow(rowId)) return

    const idx = rows.value.findIndex(r => r.rowId === rowId)
    if (idx === -1) return

    const row = { ...rows.value[idx] }

    // Numeric fields (input → recalc)
    const numericFields = [
      'priorUnadjusted', 'priorAje', 'priorRje',
      'ociImpairment', 'periodIncrease', 'periodDecrease',
      'entityReclass', 'endAje', 'endRje',
      'endOciImpairment', 'postRealized',
    ]

    if (numericFields.includes(field)) {
      ;(row as any)[field] = parseNum(value)
    } else {
      // String fields: category, itemName, remark
      ;(row as any)[field] = value
    }

    // Recalculate formula chain
    const recalculated = recalcRow(row)

    // Update rows array
    const newRows = [...rows.value]
    newRows[idx] = recalculated
    rows.value = newRows

    persistRows()
  }

  // ─── importFromD1（从D1导入出售模式票据）─────────────────────────────

  /**
   * 通过EventBus请求D1底稿中业务模式为"出售"的票据数据
   * 导入为类别=应收票据的明细行
   */
  async function importFromD1(): Promise<void> {
    if (isReadonly.value) return

    return new Promise<void>((resolve) => {
      // 监听D1响应事件
      const responseHandler = (e: Event) => {
        const detail = (e as CustomEvent).detail
        window.removeEventListener('d1:export-sold-notes-response', responseHandler)

        if (!detail?.rows || !Array.isArray(detail.rows) || detail.rows.length === 0) {
          ElMessage.info('未找到D1出售模式票据数据')
          resolve()
          return
        }

        // 将D1数据转为D5-2明细行
        const importedRows: DetailRow[] = detail.rows.map((item: any) => {
          const row = normalizeRow({
            rowId: generateRowId(),
            category: '应收票据',
            itemName: item.itemName || item.billName || item.drawer || '',
            priorUnadjusted: item.priorUnadjusted ?? item.faceValue ?? 0,
            periodIncrease: item.periodIncrease ?? 0,
            periodDecrease: item.periodDecrease ?? 0,
          })
          return recalcRow(row)
        })

        rows.value = [...rows.value, ...importedRows]
        persistRows()
        ElMessage.success(`成功从D1导入${importedRows.length}笔应收票据`)
        resolve()
      }

      window.addEventListener('d1:export-sold-notes-response', responseHandler)

      // 发送请求事件
      window.dispatchEvent(new CustomEvent('d1:export-sold-notes-request', {
        detail: { wpCode: 'D5', requestType: 'sold-notes' },
      }))

      // 超时兜底（5秒无响应）
      setTimeout(() => {
        window.removeEventListener('d1:export-sold-notes-response', responseHandler)
        resolve()
      }, 5000)
    })
  }

  // ─── importFromD2（从D2导入出售模式账款）─────────────────────────────

  /**
   * 通过EventBus请求D2底稿中业务模式为"出售"的应收账款数据
   * 导入为类别=应收账款的明细行
   */
  async function importFromD2(): Promise<void> {
    if (isReadonly.value) return

    return new Promise<void>((resolve) => {
      // 监听D2响应事件
      const responseHandler = (e: Event) => {
        const detail = (e as CustomEvent).detail
        window.removeEventListener('d2:export-sold-receivables-response', responseHandler)

        if (!detail?.rows || !Array.isArray(detail.rows) || detail.rows.length === 0) {
          ElMessage.info('未找到D2出售模式应收账款数据')
          resolve()
          return
        }

        // 将D2数据转为D5-2明细行
        const importedRows: DetailRow[] = detail.rows.map((item: any) => {
          const row = normalizeRow({
            rowId: generateRowId(),
            category: '应收账款',
            itemName: item.itemName || item.customerName || '',
            priorUnadjusted: item.priorUnadjusted ?? item.balance ?? 0,
            periodIncrease: item.periodIncrease ?? 0,
            periodDecrease: item.periodDecrease ?? 0,
          })
          return recalcRow(row)
        })

        rows.value = [...rows.value, ...importedRows]
        persistRows()
        ElMessage.success(`成功从D2导入${importedRows.length}笔应收账款`)
        resolve()
      }

      window.addEventListener('d2:export-sold-receivables-response', responseHandler)

      // 发送请求事件
      window.dispatchEvent(new CustomEvent('d2:export-sold-receivables-request', {
        detail: { wpCode: 'D5', requestType: 'sold-receivables' },
      }))

      // 超时兜底（5秒无响应）
      setTimeout(() => {
        window.removeEventListener('d2:export-sold-receivables-response', responseHandler)
        resolve()
      }, 5000)
    })
  }

  // ─── importFromAuxBalance（从余额表导入）──────────────────────────────

  /**
   * 从辅助余额表导入 D5-2.
   *
   * 🔴 迁移后端（spec four-table-extraction-entry-completion / Task 4）：改调统一端点
   * `POST /api/workpapers/{wpId}/d5/import-aux-balance`（共享件 `aggregate_aux_by_name_ex`：
   * active dataset 过滤 + 单一 aux_type 锁定 + 报表映射前缀），**服务端 merge 落库**并返回
   * reason 码。旧实现走 `GET /tb-aux-balance` 客户端 GROUP BY + 硬编码 1124 + 客户端拼行，
   * 违四表库铁律，已删除。前端不再客户端拼行：成功后由 `onImported` 重载 allResponses，
   * D5-2-rows watch 自动重派生行（Requirement 4.6）；0 行按 reason 码给可辨别提示（4.4）。
   */
  async function importFromAuxBalance(): Promise<void> {
    if (isReadonly.value || !wpId.value) return
    try {
      const res = await http.post(
        `/api/workpapers/${wpId.value}/d5/import-aux-balance`,
        { project_id: projectId.value },
      )
      const outcome = parseAuxImportResponse(res)
      await (onImported?.() ?? Promise.resolve())
      const { level, text } = auxImportPrompt(outcome)
      ElMessage[level]({ message: text })
    } catch {
      const { level, text } = AUX_IMPORT_NETWORK_ERROR_PROMPT
      ElMessage[level]({ message: text })
    }
  }

  // ─── importPostRealizedFromLedger（从次年序时账取期后兑现）──────────

  /**
   * 从次年序时账1124贷方（兑付/贴现/背书=贷方减少）按明细名归集期后兑现金额
   * 仅填入空值行(postRealized===0)，不覆盖已手工填入的数据
   */
  async function importPostRealizedFromLedger(bsDate: string): Promise<void> {
    if (isReadonly.value || !projectId.value) return

    const bsYear = bsDate ? parseInt(bsDate.substring(0, 4)) : null
    if (bsYear == null || !Number.isFinite(bsYear)) {
      ElMessage.warning('未设置审计年度，无法读取期后序时账')
      return
    }
    const nextYear = bsYear + 1
    const dateFrom = `${nextYear}-01-01`
    const dateTo = `${nextYear}-06-30` // 默认期后窗口6个月

    try {
      const res = await api.get(
        `/api/projects/${projectId.value}/ledger/entries`,
        {
          params: {
            account_code: '1124',
            year: nextYear,
            date_from: dateFrom,
            date_to: dateTo,
          },
        },
      )
      const entries: any[] = Array.isArray(res) ? res : (res?.data ?? res?.items ?? [])

      if (entries.length === 0) {
        ElMessage.info('未找到期后序时账1124贷方数据')
        return
      }

      // 按摘要/对方科目名归集贷方金额(1124贷方=减少=兑现)
      const realizedMap = new Map<string, number>()
      for (const entry of entries) {
        const credit = parseNum(entry.credit_amount ?? entry.credit)
        if (credit <= 0) continue
        const name = entry.summary || entry.counterpart_name || entry.item_name || '未命名'
        realizedMap.set(name, (realizedMap.get(name) || 0) + credit)
      }

      if (realizedMap.size === 0) {
        ElMessage.info('期后无1124贷方发生额(无兑现)')
        return
      }

      // 按名称模糊匹配回填
      let fillCount = 0
      const newRows = rows.value.map(row => {
        if (row.postRealized !== 0) return row // 已有值不覆盖
        // 精确匹配优先,再模糊
        let matched = realizedMap.get(row.itemName)
        if (matched === undefined) {
          // 双向包含
          for (const [name, amount] of realizedMap) {
            if (row.itemName && (name.includes(row.itemName) || row.itemName.includes(name))) {
              matched = amount
              break
            }
          }
        }
        if (matched !== undefined && matched > 0) {
          fillCount++
          return { ...row, postRealized: matched }
        }
        return row
      })

      rows.value = newRows
      persistRows()
      ElMessage.success(`期后兑现取数完成：匹配${fillCount}笔，序时账共${realizedMap.size}个对方`)
    } catch {
      ElMessage.error('从序时账取数失败，请稍后重试')
    }
  }

  // ─── Cleanup EventBus listeners ─────────────────────────────────────

  onBeforeUnmount(() => {
    for (const { event, handler } of eventListeners) {
      window.removeEventListener(event, handler)
    }
  })

  // ─── Return ──────────────────────────────────────────────────────────

  return {
    rows,
    // 抽凭回填 / 挂凭导入 / 撤销 / 年审阶段预审行只读（共享回填函数）
    onEngineFilled: voucherFill.onEngineFilled,
    onAttachImported: voucherFill.onAttachImported,
    onUndoRequest: voucherFill.onUndoRequest,
    voucherRowClass: voucherFill.rowClass,
    isVoucherRowLocked: voucherFill.isRowLocked,
    voucherFillReady: voucherFill.ready,
    hasVoucherMeta: (row: unknown) => metaOf(row) !== null,
    subtotalByCategory,
    totalRow,
    // 操作
    addRow,
    removeRow,
    updateCell,
    // 导入
    importFromD1,
    importFromD2,
    importFromAuxBalance,
    importPostRealizedFromLedger,
  }
}

export default useD5Detail

/**
 * useI3Adjudication — I3-1 商誉审定表
 *
 * 对齐 Excel：未审 → 账项调整 → 审定；行自 I3-2 带入；AJE/RJE 自 I3-3；
 * 本期减值可自 I3-6；与 TB（报表取数口径的商誉科目，标准码 1711）/ I3-2 勾稽。
 */
import { ref, computed, watch, type Ref, type ComputedRef } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '@/services/apiProxy'
import { useI3CrossSheet } from './useI3CrossSheet'
import { I3_GROSS_FALLBACK_STANDARD } from './i3AccountScope'
import {
  type I3AdjudicationRowModel,
  type I3AdjudicationCrossCheck,
  emptyI3AdjudicationRow,
  normalizeI3AdjudicationRow,
  summarizeI3Adjudication,
  seedI3AdjudicationFromDetail,
  allocateI3Adjustments,
  applyAjeFromI33,
  applyI3ImpairmentFromTest,
  buildI3AdjudicationCrossCheck,
  buildI3AdjudicationConclusionDraft,
  buildI3LayerSummary,
  validateI3AdjudicationSave,
  recalcI3AdjudicationRow,
  I3_ADJ_ROWS_KEY,
  I3_ADJ_ROWS_CANDIDATES,
  I3_ADJ_NOTE_KEY,
  I3_ADJ_CONCLUSION_KEY,
} from './i3AdjudicationModel'
import { roundCents } from '@/utils/decimal'

export type I3AdjudicationRow = I3AdjudicationRowModel

export interface I3Warning {
  rowId: string
  investee: string
  type: 'newAcquisition' | 'impairmentReversal' | 'endVsNet'
  message: string
}

export interface I3DifferenceRow {
  label: string
  accountCode: string
  audited: number
  tbAmount: number
  difference: number
}

export interface I3ChecklistItem {
  item_id: string
  conclusion: string | null
  remark: string | null
}

const ITEM_PREFIX = 'I3-adj'

export function useI3Adjudication(
  wpId: Ref<string>,
  projectId: Ref<string>,
  allResponses: Ref<Map<string, I3ChecklistItem>>,
  options?: {
    tbUnadjusted1711?: Ref<number>
    tbAudited1711?: Ref<number>
    crossSheetImpairment?: Ref<number>
    asOfYear?: Ref<number | null> | (() => number | null)
    onSave?: (itemId: string, value: any) => void
    /**
     * 本项目报表取数口径里「商誉」的标准科目码（宿主从 render 下发的 `tb_source_codes` 取）。
     * 不传时用标准码 1711；本项目确实没有该科目时传空数组。审定表只有合计数，恰好一个码时才能发布。
     */
    accountCodes?: Ref<readonly string[]> | ComputedRef<readonly string[]>
  },
) {
  const rows = ref<I3AdjudicationRow[]>([])
  const auditNote = ref('')
  const auditConclusion = ref('')
  const accountCodes = computed(() => {
    const list = options?.accountCodes ? options.accountCodes.value : [I3_GROSS_FALLBACK_STANDARD]
    return [...new Set((list || []).map((code) => String(code ?? '').trim()).filter(Boolean))]
  })

  const {
    detailTotals,
    impairmentResult,
    adjustmentSync,
  } = useI3CrossSheet(allResponses as Ref<Map<string, any>>)

  function getYear(): number | null {
    if (!options?.asOfYear) return null
    return typeof options.asOfYear === 'function'
      ? options.asOfYear()
      : options.asOfYear.value
  }

  function _loadRows(): void {
    let data: any = null
    for (const key of I3_ADJ_ROWS_CANDIDATES) {
      data = _getJson(key)
      if (Array.isArray(data) && data.length > 0) break
    }
    if (Array.isArray(data) && data.length > 0) {
      rows.value = data.map(normalizeI3AdjudicationRow)
    } else {
      rows.value = []
    }
    auditNote.value = _getString(I3_ADJ_NOTE_KEY) || _getString(`${ITEM_PREFIX}-audit-note`)
    auditConclusion.value = _getString(I3_ADJ_CONCLUSION_KEY) || _getString(`${ITEM_PREFIX}-audit-conclusion`)
  }

  function _getJson(itemId: string): any {
    const item = allResponses.value.get(itemId)
    if (!item) return null
    const raw = item.remark ?? item.conclusion
    if (!raw) return null
    if (typeof raw !== 'string') return raw
    try { return JSON.parse(raw) } catch { return null }
  }

  function _getString(itemId: string): string {
    const item = allResponses.value.get(itemId)
    return (item?.remark ?? item?.conclusion ?? '') as string
  }

  const subtotals = computed(() => summarizeI3Adjudication(rows.value))

  const crossCheck = computed<I3AdjudicationCrossCheck>(() =>
    buildI3AdjudicationCrossCheck(rows.value, detailTotals.value),
  )

  /**
   * @formula 本期减少(减值) ≥ 0
   * @name 减值不可转回校验
   * @category logic_check
   * @sheet I3-1
   * @id i3-1.warnings
   * @order 70
   * @source 商誉减值不得转回，出现负数即报错（warnings）
   *
   * @formula |期末余额 − 净额| ≤ 0.01
   * @name 期末余额 ↔ 净额校验
   * @category logic_check
   * @sheet I3-1
   * @id i3-1.warnings-2
   * @order 80
   * @source 期末余额与净额一致性（warnings）
   */
  const warnings = computed<I3Warning[]>(() => {
    const result: I3Warning[] = []
    for (const row of rows.value) {
      if (row.newAcquisition !== 0) {
        result.push({
          rowId: row.rowId,
          investee: row.investee,
          type: 'newAcquisition',
          message: `${row.investee || '未命名'}：本期增加非零（${row.newAcquisition}），请确认是否有新并购交易`,
        })
      }
      if (row.impairment < 0) {
        result.push({
          rowId: row.rowId,
          investee: row.investee,
          type: 'impairmentReversal',
          message: `${row.investee || '未命名'}：商誉减值不可转回！本期减少不能为负数`,
        })
      }
      if (Math.abs(row.endBalance - row.netValue) > 0.01) {
        result.push({
          rowId: row.rowId,
          investee: row.investee,
          type: 'endVsNet',
          message: `${row.investee || '未命名'}：期末余额(${row.endBalance})与净额(${row.netValue})不一致，请核对期初/原值/累计减值`,
        })
      }
    }
    return result
  })

  function getWarnings(): I3Warning[] {
    return warnings.value
  }

  const tbRow = computed(() => ({
    unadjusted: options?.tbUnadjusted1711?.value ?? 0,
    audited: options?.tbAudited1711?.value ?? 0,
  }))

  /**
   * @formula TB('1711','期末余额')
   * @name 试算表1711期末余额(TB核对)
   * @category 取数
   * @sheet I3-1
   * @id i3-1.tb-check
   * @order 110
   * @source 试算表 1711 商誉期末与审定合计核对（differenceRows）
   */
  const differenceRows = computed<I3DifferenceRow[]>(() => {
    // 比试算表审定数（与一致性门禁同口径；用户 2027-01-01 拍板，原先比未审数）
    const tbAudited = options?.tbAudited1711?.value ?? 0
    const auditedTotal = subtotals.value.audited
    return [
      {
        label: accountCodes.value.length ? `商誉(${accountCodes.value.join('、')})` : '商誉',
        accountCode: accountCodes.value[0] || '',
        audited: auditedTotal,
        tbAmount: tbAudited,
        difference: roundCents(auditedTotal - tbAudited),
      },
    ]
  })

  /**
   * @formula 审定合计 − 试算平衡表数(1711)
   * @name 试算平衡表数核对
   * @category logic_check
   * @sheet I3-1
   * @id i3-1.tb-diff
   * @order 90
   * @source 审定合计与 TB 商誉(1711)核对（tbDiff）
   */
  const tbDiff = computed(() => differenceRows.value[0]?.difference ?? 0)

  async function addRow(): Promise<void> {
    try {
      const { value: investeeName } = await ElMessageBox.prompt(
        '请输入被投资单位名称',
        '新增商誉项目',
        {
          confirmButtonText: '确定',
          cancelButtonText: '取消',
          inputPattern: /\S+/,
          inputErrorMessage: '被投资单位名称不能为空',
        },
      )
      if (!investeeName) return
      rows.value.push(emptyI3AdjudicationRow({ investee: investeeName.trim() }))
      _persist()
      ElMessage.success(`已添加：${investeeName}`)
    } catch {
      /* cancel */
    }
  }

  function removeRow(rowId: string): void {
    const idx = rows.value.findIndex((r) => r.rowId === rowId)
    if (idx >= 0) {
      const removed = rows.value.splice(idx, 1)[0]
      _persist()
      ElMessage.info(`已删除：${removed.investee}`)
    }
  }

  function updateCell(
    rowId: string,
    field: keyof I3AdjudicationRow,
    value: number | string,
  ): void {
    const row = rows.value.find((r) => r.rowId === rowId)
    if (!row || row.isEditable === false) return

    if (field === 'impairment' && typeof value === 'number' && value < 0) {
      ElMessage.error('商誉减值不可转回！本期减少不能为负数')
      return
    }

    ;(row as any)[field] = value
    // 手工改调整后清除近似标记
    if (field === 'aje' || field === 'rje') {
      row.ajeApprox = false
    }
    const idx = rows.value.findIndex((r) => r.rowId === rowId)
    if (idx >= 0) rows.value[idx] = recalcI3AdjudicationRow(row)
    _persist()
  }

  function applyTbData(tbUnadjustedTotal: number): void {
    if (rows.value.length === 1) {
      rows.value[0] = recalcI3AdjudicationRow({
        ...rows.value[0],
        unadjusted: tbUnadjustedTotal,
      })
    } else if (rows.value.length > 1) {
      const totalBegin = rows.value.reduce((s, r) => s + r.beginBalance, 0)
      if (totalBegin > 0) {
        rows.value = rows.value.map((row) => recalcI3AdjudicationRow({
          ...row,
          unadjusted: roundCents((row.beginBalance / totalBegin) * tbUnadjustedTotal),
        }))
      }
    }
    _persist()
  }

  function applyAdjustments(adjustments: { investee: string; aje: number; rje: number }[]): void {
    for (const adj of adjustments) {
      const row = rows.value.find((r) => r.investee === adj.investee)
      if (row) {
        Object.assign(row, recalcI3AdjudicationRow({ ...row, aje: adj.aje, rje: adj.rje }))
      }
    }
    _persist()
  }

  /** 从 I3-2 带入/更新行（保留已有 AJE/RJE） */
  function seedFromI32(): { ok: boolean; message: string; count: number } {
    const raw = allResponses.value.get('I3-2-rows')
    const seeded = seedI3AdjudicationFromDetail(raw, getYear(), rows.value)
    if (!seeded.length) {
      return { ok: false, count: 0, message: 'I3-2 无明细可带入，请先完成明细表' }
    }
    rows.value = seeded
    _persist()
    return { ok: true, count: seeded.length, message: `已从 I3-2 带入/更新 ${seeded.length} 个被投资单位` }
  }

  /** 从 I3-3 同步 AJE/RJE：优先按被投资单位精确匹配，剩余比例分摊并标近似 */
  function syncFromI33(): { ok: boolean; message: string; approx?: boolean } {
    if (!rows.value.length) return { ok: false, message: '请先带入或新增审定行' }
    const adjRows = (() => {
      const raw = allResponses.value.get('I3-3-rows')
      if (!raw) return []
      const remark = (raw as any).remark ?? (raw as any).conclusion ?? raw
      if (Array.isArray(remark)) return remark
      if (typeof remark === 'string') {
        try {
          const p = JSON.parse(remark)
          return Array.isArray(p) ? p : []
        } catch { return [] }
      }
      return []
    })()
    const result = applyAjeFromI33(rows.value, adjRows, accountCodes.value)
    if (Math.abs(result.totalAje) < 0.005 && Math.abs(result.totalRje) < 0.005) {
      // 回退：无行级明细时用 crossSheet 合计分摊
      const { totalAje, totalRje } = adjustmentSync.value
      if (Math.abs(totalAje) < 0.005 && Math.abs(totalRje) < 0.005) {
        return { ok: false, message: 'I3-3 无商誉科目相关 AJE/RJE 可同步' }
      }
      rows.value = allocateI3Adjustments(rows.value, totalAje, totalRje, true)
      _persist()
      return {
        ok: true,
        approx: rows.value.length > 1,
        message: `已按合计分摊 AJE ${totalAje.toFixed(2)} / RJE ${totalRje.toFixed(2)}${rows.value.length > 1 ? '（近似，请复核）' : ''}`,
      }
    }
    rows.value = result.rows
    _persist()
    const parts = [
      `AJE ${result.totalAje.toLocaleString('zh-CN', { minimumFractionDigits: 2 })}`,
      `RJE ${result.totalRje.toLocaleString('zh-CN', { minimumFractionDigits: 2 })}`,
      result.matchedByName ? `精确匹配 ${result.matchedByName}` : '',
      result.approx ? '含近似分摊须复核' : '',
    ].filter(Boolean)
    return { ok: true, approx: result.approx, message: `已同步 ${parts.join(' / ')}` }
  }

  /** 从 I3-6 同步本期商誉减值 */
  function syncImpairmentFromI36(): { ok: boolean; message: string } {
    if (!rows.value.length) return { ok: false, message: '请先带入或新增审定行' }
    const byName: Record<string, number> = {}
    for (const [cgu, v] of Object.entries(impairmentResult.value.byCgu)) {
      byName[cgu] = v.goodwillImpairment
    }
    const total = impairmentResult.value.totalImpairment
    if (!(total > 0) && !Object.keys(byName).length) {
      return { ok: false, message: 'I3-6 无商誉减值可同步' }
    }
    rows.value = applyI3ImpairmentFromTest(rows.value, byName, total)
    _persist()
    return {
      ok: true,
      message: `已同步本期商誉减值 ${total.toLocaleString('zh-CN', { minimumFractionDigits: 2 })}`,
    }
  }

  function fillConclusionDraft(): void {
    auditConclusion.value = buildI3AdjudicationConclusionDraft({
      rowCount: rows.value.length,
      auditedTotal: subtotals.value.audited,
      netTotal: subtotals.value.netValue,
      newAcquisitionTotal: subtotals.value.newAcquisition,
      impairmentTotal: subtotals.value.impairment,
      tbDiff: tbDiff.value,
      crossCheck: crossCheck.value,
      accountCodes: accountCodes.value,
    })
  }

  const layerSummary = computed(() => buildI3LayerSummary(rows.value))

  const hasAjeApprox = computed(() => rows.value.some((r) => r.ajeApprox))

  // ─── 显式发布门状态（防重复提交，供发布按钮 :loading 绑定） ─────────────────
  const publishing = ref(false)

  /** 发布下游联动事件（仅 emit，不写 TB）。 */
  function _emitAdjudicated(): void {
    window.dispatchEvent(new CustomEvent('substantive:adjudicated', {
      detail: {
        wpCode: 'I3',
        accountCodes: [...accountCodes.value],
        auditedTotal: subtotals.value.audited,
        netValue: subtotals.value.netValue,
      },
    }))
  }

  /**
   * 保存审定表（普通保存动作，不写 TB）。
   *
   * spec: tb-writeback-explicit-publish-gate Task 13 / Req 1。
   * 此前保存后**自动** PUT 旧端点回写 trial_balance(1711) → 违反 Req 1。现只保存 + emit；
   * TB 回写收敛为用户显式确认动作（publishToTb）。
   */
  async function saveAdjudication(opts?: { force?: boolean }): Promise<{ ok: boolean; message: string }> {
    const gate = validateI3AdjudicationSave({
      rows: rows.value,
      tbDiff: tbDiff.value,
      force: opts?.force,
    })
    if (!gate.ok) {
      return { ok: false, message: gate.blockers.join('；') }
    }
    _persist()
    const auditedTotal = subtotals.value.audited
    options?.onSave?.(`${ITEM_PREFIX}-audited-total`, auditedTotal)
    options?.onSave?.(`${ITEM_PREFIX}-audited-net`, subtotals.value.netValue)

    _emitAdjudicated()
    return {
      ok: true,
      message: gate.warnings.length
        ? `已保存（注意：${gate.warnings.slice(0, 2).join('；')}）`
        : '审定表已保存',
    }
  }

  // ─── 显式发布到试算表（显式确认门，复刻 D2/D4-1 范式） ────────────────────────

  /**
   * 确认发布审定数到试算表（商誉；科目按本项目报表取数口径，须恰好一个）。
   *
   * spec: tb-writeback-explicit-publish-gate Task 13 / Req 2。
   * 二次确认（中文）→ 保存明细 → `POST /workpapers/{wpId}/audit-determination/publish-to-tb`
   * （审定表 sheet 名 I3-1 + writeback_rows 预算行：映射科目 balance）。用户取消 → 无副作用。
   */
  async function publishToTb(): Promise<void> {
    if (publishing.value) return
    // 先确认科目口径再弹确认框：多科目 / 无科目时不让用户先确认、后告知不能发布
    if (accountCodes.value.length !== 1) {
      ElMessage.warning(accountCodes.value.length
        ? `本项目商誉对应多个科目（${accountCodes.value.join('、')}），审定表只有合计数，不能自动拆分发布；请在试算表按科目处理`
        : '本项目报表取数口径中没有商誉科目，无法发布')
      return
    }
    const publishCode = accountCodes.value[0]

    try {
      await ElMessageBox.confirm(
        `发布后将把商誉审定数（科目 ${publishCode}）写入试算表（trial_balance），`
        + '并触发报表/错报评价等下游重算。确认发布？',
        '发布到试算表确认',
        { confirmButtonText: '确认发布', cancelButtonText: '取消', type: 'warning' },
      )
    } catch {
      return // 用户取消 → 无任何副作用
    }

    if (!wpId.value) {
      ElMessage.error('缺少底稿标识，无法发布')
      return
    }

    // 先保存明细（普通保存，不写 TB）；被 gate 阻断则不发布
    const saved = await saveAdjudication()
    if (!saved.ok) {
      ElMessage.error(`发布被阻断：${saved.message}`)
      return
    }

    publishing.value = true
    try {
      const resp: any = await api.post(
        `/api/workpapers/${wpId.value}/audit-determination/publish-to-tb`,
        {
          // sheet 名固定含审定表子码 I3-1，后端 extract_determination_wp_code 据此解出 I3-1
          sheet_name: '审定表I3-1',
          writeback_rows: [
            { account_code: publishCode, audited_amount: subtotals.value.audited, amount_kind: 'balance' },
          ],
        },
      )
      ElMessage.success(resp?.message || '已发布到试算表')
      _emitAdjudicated()
    } catch (err: any) {
      ElMessage.error(err?.response?.data?.detail || err?.message || '发布失败，请重试')
    } finally {
      publishing.value = false
    }
  }

  function _persist(): void {
    const save = options?.onSave
    if (!save) return
    save(I3_ADJ_ROWS_KEY, rows.value)
    save(`${ITEM_PREFIX}-rows`, rows.value) // 兼容旧 key
  }

  function saveNote(note: string): void {
    auditNote.value = note
    options?.onSave?.(I3_ADJ_NOTE_KEY, note)
    options?.onSave?.(`${ITEM_PREFIX}-audit-note`, note)
  }

  function saveConclusion(conclusion: string): void {
    auditConclusion.value = conclusion
    options?.onSave?.(I3_ADJ_CONCLUSION_KEY, conclusion)
    options?.onSave?.(`${ITEM_PREFIX}-audit-conclusion`, conclusion)
  }

  watch(allResponses, () => _loadRows(), { immediate: true })

  return {
    rows,
    auditNote,
    auditConclusion,
    subtotals,
    warnings,
    crossCheck,
    detailTotals,
    adjustmentSync,
    impairmentResult,
    layerSummary,
    hasAjeApprox,
    tbRow,
    tbDiff,
    differenceRows,
    addRow,
    removeRow,
    updateCell,
    applyTbData,
    applyAdjustments,
    seedFromI32,
    syncFromI33,
    syncImpairmentFromI36,
    fillConclusionDraft,
    saveAdjudication,
    // 显式发布到试算表（二次确认门）
    publishToTb,
    publishing,
    saveNote,
    saveConclusion,
    getWarnings,
  }
}

export default useI3Adjudication

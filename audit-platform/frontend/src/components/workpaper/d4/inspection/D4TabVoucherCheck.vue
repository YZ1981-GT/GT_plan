<script setup lang="ts">
/**
 * D4TabVoucherCheck — D4-14 营业收入凭证检查表（穿行测试）
 *
 * 三模式：卡片视图 / 矩阵视图 / 在线编辑
 * 多维穿行测试矩阵：每事项 × 7证据链维度
 * 支持维度级OCR、自动一致性校验、D4-12联动、AI穿行分析
 *
 * Spec: .kiro/specs/d4-14-walkthrough-test/ Phase 4
 */
import { ref, computed, inject, onBeforeUnmount, onMounted, defineAsyncComponent, toRef, watch, type Ref } from 'vue'
import { ElMessageBox, ElMessage } from 'element-plus'
import useD4WalkthroughTest, {
  type TransactionItem,
  mapD4ContractToDimension,
  mapLedgerToTransaction,
  ledgerEntriesForImport,
  mapOcrToDimension,
  collectAiContext,
} from '../../composables/useD4WalkthroughTest'
import { useD4ImportExport } from '../../composables/useD4ImportExport'
import { useD4InspectionWriteback } from '../../composables/useD4InspectionWriteback'
import D4WalkthroughCard from './D4WalkthroughCard.vue'
import D4WalkthroughMatrix from './D4WalkthroughMatrix.vue'
import GtIndexChip from '../../GtIndexChip.vue'
import http from '@/utils/http'
import { ledger as P_ledger } from '@/services/apiPaths'
// D4-14 双向回写：统一走 useD4SyncMode（dedicated sync sheet，sheetKey=d414-managed，同 entry
// gt-d4-operating-revenue；后端 phase5_d4_14_occurrence 作为 sibling sheet 并入 phase5_d4_revenue_detail，
// adapter d4.revenue_detail）——同 D4-7/D4-35 单动态区行 store 架构（store D4-14-transactions 是 TransactionItem[]）。
import WorkpaperSyncEditorHost from '../../sync/WorkpaperSyncEditorHost.vue'
import { readStoreProjection } from '../../sync/workpaperSyncApi'
import { useD4SyncMode, D4_SYNC_ENTRY_ID } from '../composables/useD4SyncMode'
import { useEntrySyncReadiness } from '../../sync/useEntrySyncReadiness'
import GtEntrySyncCapabilityNotice from '../../sync/GtEntrySyncCapabilityNotice.vue'
import { D4_MAIN_REVENUE_STANDARD } from '../../composables/d4AccountScope'
import { Plus, Download } from '@element-plus/icons-vue'
import {
  pullSamplesForWorkpaper,
  listAttachedVouchers,
} from '../../composables/useAttachedVouchers'
import { dSlotQueryCodes, pickDTbSourceCodes } from '../../composables/dCycleAccountScope'
import type { EngineFilledPayload } from '../../composables/shared/voucherCheckFill'
import VoucherRowMetaCell from '../../voucher-sampling/VoucherRowMetaCell.vue'
import RowEvidenceEye from '@/components/attachment/RowEvidenceEye.vue'
import { rowEvidenceCell, useRowEvidence } from '@/components/attachment/rowEvidence'

// 抽凭引擎（懒加载，避免首屏体积）
const GtVoucherSamplingEngine = defineAsyncComponent(
  () => import('../../voucher-sampling/GtVoucherSamplingEngine.vue'),
)

// ─── Props ───────────────────────────────────────────────────────────
const props = defineProps<{
  wpId: string
  projectId: string
  allResponses: Map<string, any>
  isReadonly: boolean
}>()

const openReviewDialog = inject<((sectionId: string) => void) | null>('openReviewDialog', null)

/** 识别附件挂到本事项（行级证据；抽样凭证事项同时挂到该凭证），事项头的小眼睛按同一位置读取（只读也能看） */
const EVIDENCE_SHEET = 'D4-14'
const rowEv = useRowEvidence(() => props.wpId, () => props.projectId)

// 审计年度由 D4 主入口 provide；缺失时保持空态，不猜日历年。
const auditYear = inject<Ref<number | null> | null>('d4AuditYear', null)
const samplingYear = computed<number | null>(() => auditYear?.value ?? null)

// ─── Composables ─────────────────────────────────────────────────────
const {
  transactions,
  samplingParams,
  auditNote,
  auditConclusion,
  totalVoucherAmount,
  coverageRate,
  anomalyRate,
  samplingProgress,
  addTransaction,
  removeTransaction,
  updateDimension,
  updateAuditNote,
  updateAuditConclusion,
  updateSamplingParams,
  reindexItems,
  flushSave,
  onEngineFilled,
  onAttachImported,
  onUndoRequest,
  isVoucherRowLocked,
  voucherFillReady,
} = useD4WalkthroughTest({
  wpId: computed(() => props.wpId),
  projectId: computed(() => props.projectId),
  allResponses: computed(() => props.allResponses),
  isReadonly: computed(() => props.isReadonly),
})

const reloadWorkpaperData = inject<(() => Promise<void>) | null>('reloadWorkpaperData', null)

const { exportTemplate, exportData, importData, importing } = useD4ImportExport({
  wpId: computed(() => props.wpId),
  projectId: computed(() => props.projectId),
})

// ─── 双向回写：重大异常事项 → A13 错报 + D4-1 审计说明 ─────────────────
const { pushToA13 } = useD4InspectionWriteback({
  wpCode: 'D4-14',
  allResponses: toRef(props, 'allResponses'),
  isReadonly: toRef(props, 'isReadonly'),
})
const anomalousTransactions = computed(() =>
  transactions.value.filter(t => t.conclusion === '存在重大异常' || t.isAnomalous),
)
function handlePushToA13() {
  const misItems = anomalousTransactions.value.map(t => ({
    voucherNo: t.voucher?.number || t.indexNo || '',
    amount: t.voucher?.amount || 0,
    description: `${t.label || t.indexNo || '事项'} 穿行测试${t.conclusion || '存在异常'}`,
    indexRef: t.indexNo || 'D4-14',
  }))
  pushToA13(misItems)
}

// ─── D4-14 sync bridge（统一走 useD4SyncMode，见其文件头注释） ─────────
// 🔴 迁移前该文件用 `watch(editorMode, ...)` 单向触发在线编辑，**从未调用 switchToHtml()**：
//    用户点回「卡片/矩阵视图」只是本地 ref 变了，桥仍停在 oo 模式（模板 v-if 却已经切回非-OO
//    分支渲染）——数据与桥状态不一致的真 bug。useD4SyncMode 的 switchMode 双向完整处理
//    （切非-OO 视图时按 state 走 reloadAfterApplied/switchToHtml），迁移顺带修复。
/** 本 Tab 的 entry（D4 父 entry，同 D4_SYNC_ENTRY_ID）：门与 notice 共用。模板用绑定、不写静态 entry-id ——
 *  静态字面量会被挂点发现器当作 L2 身份声明，overlay 的 L3 规则（sync_host_entry_rules[0]）随即零命中。 */
const D4_TAB_ENTRY_ID = 'xlsx/gt-d4-operating-revenue'
/**
 * 同步能力单源（spec workpaper-html-onlyoffice-bidirectional-writeback-closure
 * · task 3.5 / AC 1.4）：「在线编辑」选项与模式开关的可见性来自 entry 级三层事实
 * （静态裁决 + 运行时 readiness + 真实验收），经 `useD4SyncMode` 的 `entrySync` 生效，
 * 不由本宿主的局部判断决定。entry 取 D4 父 entry（本 Tab 是它的 parent duplicate）。
 *
 * 🔴 必须声明在 `props` 之后、`useD4SyncMode` 之前：内部 `watch(..., { immediate: true })`
 * 会在 setup 期立即读下面三个 getter，组合式也要在创建时拿到它。
 */
const d4EntrySync = useEntrySyncReadiness({
  projectId: () => String(props.projectId ?? ''),
  wpId: () => String(props.wpId ?? ''),
  entryId: () => D4_TAB_ENTRY_ID,
})
const { showModeSwitch, syncBridge, descriptor: syncOoDescriptor, editorMode, modeOptions, syncStateTag, ooHealthy } = useD4SyncMode({
  entrySync: d4EntrySync,
  sheetKey: 'd414-managed',
  wpId: toRef(props, 'wpId'),
  projectId: toRef(props, 'projectId'),
  isReadonly: toRef(props, 'isReadonly'),
  views: ['卡片视图', '矩阵视图'],
  flushHtml: async () => {
    // 先 flush 待存的 debounce 保存（store 已同步写入 allResponses，但后端保存是 debounce），
    // 再读 store-projection，保证 OO 侧拿到的是最新 D4-14-transactions。
    flushSave()
    const snap = await readStoreProjection({ projectId: props.projectId, wpId: props.wpId, entryId: D4_SYNC_ENTRY_ID })
    return { expectedRevision: snap.expectedRevision, projection: snap.projection, sheetKey: 'd414-managed' }
  },
  reloadHtml: async () => { if (reloadWorkpaperData) await reloadWorkpaperData() },
})

// ─── AI health ───────────────────────────────────────────────────────
const aiAvailable = ref(false)
async function checkAiHealth() {
  try {
    const res = await http.get('/api/ai/health', { _silent: true } as any)
    const s = res.data?.data?.status ?? res.data?.status
    aiAvailable.value = s === 'healthy' || s === 'degraded'
  } catch { aiAvailable.value = false }
}
checkAiHealth()

// ─── 4.1.2 Overview banner ──────────────────────────────────────────
async function handleAddTransaction() {
  if (props.isReadonly) return
  try {
    const { value } = await ElMessageBox.prompt('请输入事项名称', '添加事项', {
      confirmButtonText: '确定', cancelButtonText: '取消',
      inputPattern: /\S+/, inputErrorMessage: '名称不能为空',
    })
    const item = addTransaction(value.trim())
    activeTab.value = item.id
  } catch { /* cancelled */ }
}

// ─── 4.1.4 Card view (el-tabs) ──────────────────────────────────────
const activeTab = ref<string>('')

function handleTabRemove(tabId: string | number) {
  if (props.isReadonly) return
  const target = transactions.value.find(t => t.id === String(tabId))
  if (target && isVoucherRowLocked(target)) {
    ElMessage.warning('年审阶段预审抽凭的事项只读，不能删除')
    return
  }
  removeTransaction(String(tabId))
  if (activeTab.value === String(tabId)) {
    activeTab.value = transactions.value[0]?.id ?? ''
  }
}

// ensure activeTab valid
function ensureActiveTab() {
  if (!transactions.value.length) { activeTab.value = ''; return }
  if (!transactions.value.find(t => t.id === activeTab.value)) {
    activeTab.value = transactions.value[0].id
  }
}

// ─── D4-12 contract reference ────────────────────────────────────────
const contractDialogVisible = ref(false)
let contractRefTarget = ''

const d4Contracts = computed<any[]>(() => {
  const raw = props.allResponses.get('D4-12-contracts-v2')
  if (!raw?.remark) return []
  try { return JSON.parse(raw.remark) } catch { return [] }
})

function openContractPicker(itemId: string) {
  contractRefTarget = itemId
  contractDialogVisible.value = true
}
function selectContract(contract: any) {
  const mapped = mapD4ContractToDimension(contract)
  for (const [field, val] of Object.entries(mapped)) {
    updateDimension(contractRefTarget, 'contract', field, val)
  }
  contractDialogVisible.value = false
  ElMessage.success('合同信息已填入')
}

// ─── 5.2 序时账导入 ──────────────────────────────────────────────────
const ledgerDialogVisible = ref(false)
const ledgerEntries = ref<any[]>([])
const selectedLedgerEntries = ref<any[]>([])
const ledgerLoading = ref(false)

/** 每个科目最多列出的分录数（序时账穿透接口单页上限） */
const LEDGER_IMPORT_LIMIT = 1000

async function openLedgerImport() {
  if (props.isReadonly) return
  const year = samplingYear.value
  if (year == null) {
    ElMessage.warning('未设置审计年度，无法读取序时账')
    return
  }
  ledgerLoading.value = true
  ledgerDialogVisible.value = true
  try {
    // 🔴 原先请求 `/auto-data/?source=tb_ledger`：没有这个路由、也没有这个取数源 ⇒ 恒失败、弹窗直接关掉。
    //    改走序时账穿透接口，按本底稿映射的收入科目前缀取（与抽凭 / 挂凭同一套科目码）
    const codes = D4_ACCOUNT_PREFIXES.value.length ? D4_ACCOUNT_PREFIXES.value : [D4_MAIN_REVENUE_STANDARD]
    const rows: ReturnType<typeof ledgerEntriesForImport> = []
    let truncated = false
    for (const code of codes) {
      const res: any = await http.get(P_ledger.entries(props.projectId, `${code}*`), {
        params: { year, page_size: LEDGER_IMPORT_LIMIT },
        _silent: true,
      } as any)
      const body = res.data?.data ?? res.data ?? {}
      truncated = truncated || !!body.has_more
      rows.push(...ledgerEntriesForImport(body.items))
    }
    ledgerEntries.value = rows
    if (!rows.length) ElMessage.info('序时账里没有收入科目的贷方分录')
    else if (truncated) ElMessage.info(`分录较多，每个科目只列出前 ${LEDGER_IMPORT_LIMIT} 笔；更多请用抽凭引擎`)
  } catch {
    ElMessage.warning('读取序时账失败，请稍后重试')
    ledgerDialogVisible.value = false
  } finally {
    ledgerLoading.value = false
  }
}

function confirmLedgerImport() {
  if (!selectedLedgerEntries.value.length) return
  for (const entry of selectedLedgerEntries.value) {
    const item = mapLedgerToTransaction(entry)
    transactions.value.push(item)
  }
  reindexItems()
  ledgerDialogVisible.value = false
  ElMessage.success(`成功导入 ${selectedLedgerEntries.value.length} 笔凭证`)
  selectedLedgerEntries.value = []
  ensureActiveTab()
}

// ─── 抽凭引擎（科目 6001 营业收入）────────────────────────────────────
const samplingDialogVisible = ref(false)

function openSampling() {
  if (props.isReadonly) return
  samplingDialogVisible.value = true
}

// ─── 从序时账挂入导入（挂凭到底稿联动）─────────────────────────────────────
const attachedCount = ref(0)
const importingAttached = ref(false)
// 科目映射码：优先从上层 provide 注入的 tb_source_codes 取映射后的真实码，未注入时退兜底码
const _injectedTbSrc = inject<Ref<any> | null>('tbSourceCodes', null)
const D4_ACCOUNT_PREFIXES = computed(() => dSlotQueryCodes('D4', _injectedTbSrc?.value ?? null))

async function refreshAttachedCount(): Promise<void> {
  const year = samplingYear.value
  if (!props.projectId || !props.wpId || year == null) return
  try {
    const recs = await listAttachedVouchers(props.projectId, year, props.wpId, true)
    attachedCount.value = recs.length
  } catch { attachedCount.value = 0 }
}
void refreshAttachedCount()

async function importFromAttached(): Promise<void> {
  const year = samplingYear.value
  if (props.isReadonly || year == null) {
    if (year == null) ElMessage.warning('未设置审计年度，无法读取序时账凭证')
    return
  }
  importingAttached.value = true
  try {
    const { samples, misattached } = await pullSamplesForWorkpaper(
      props.projectId, year, props.wpId, D4_ACCOUNT_PREFIXES.value,
    )
    if (samples.length > 0) {
      await onAttachImported(samples)
      ensureActiveTab()
    }
    if (misattached.length > 0) ElMessage.warning(`${misattached.length} 张凭证不属于本底稿科目范围，已跳过`)
    if (samples.length === 0 && misattached.length === 0) ElMessage.info('暂无挂入本底稿的序时账凭证')
  } finally { importingAttached.value = false }
}

/**
 * 抽凭引擎回填：共享回填函数一个样本一个事项（记账凭证维度编号 / 日期 / 金额 + 对方科目说明 + 异常标记），
 * 按分录指纹去重；「替换本阶段抽凭行」只删本阶段抽凭填入、尚未录入核对内容（或确认后）的事项。
 * 收入类以贷方发生额为发生额优先（映射在 useD4WalkthroughTest.mapSampleToTransaction）。
 */
async function onSampleFilled(payload: EngineFilledPayload) {
  if (!(payload?.samples ?? []).length) {
    ElMessage.info('未选择任何凭证')
    return
  }
  const out = await onEngineFilled(payload)
  samplingDialogVisible.value = false
  if (out.cancelled) return
  if (out.added > 0) activeTab.value = transactions.value[transactions.value.length - 1]?.id ?? activeTab.value
  ensureActiveTab()
  // 填入几个事项（含已存在 / 被替换）由共享回填函数按实际行数提示
}

// ─── OCR handling ────────────────────────────────────────────────────
async function handleOcrUpload(itemId: string, payload: { file: File; dimensionKey: string }) {
  const formData = new FormData()
  formData.append('file', payload.file)
  rowEv.append(formData, EVIDENCE_SHEET, rowEvidenceCell(itemId), transactions.value.find(t => t.id === itemId))
  try {
    const res = await http.post(
      `/api/workpapers/${props.wpId}/d4/contract-ocr`, formData,
      { headers: { 'Content-Type': 'multipart/form-data' }, _silent: true } as any,
    )
    rowEv.refresh()
    const data = res.data?.data ?? res.data
    const fields = data.extracted_fields || {}
    const mapped = mapOcrToDimension(fields, payload.dimensionKey)
    if (Object.keys(mapped).length) {
      const msg = Object.entries(mapped).map(([k, v]) => `${k}: ${v}`).join('\n')
      await ElMessageBox.confirm(`OCR识别到以下字段:\n${msg}\n\n是否填入？`, 'OCR结果', {
        confirmButtonText: '填入', cancelButtonText: '取消', type: 'info',
      })
      for (const [f, v] of Object.entries(mapped)) {
        updateDimension(itemId, payload.dimensionKey, f, v)
      }
    } else {
      ElMessage.info('OCR完成，未识别到可填充字段')
    }
  } catch (e: any) {
    if (e !== 'cancel' && e?.message !== 'cancel') ElMessage.warning('OCR识别失败')
  }
}

// ─── AI walkthrough analysis ─────────────────────────────────────────
async function handleAiAnalyze(itemId: string) {
  if (!aiAvailable.value) return
  const item = transactions.value.find(t => t.id === itemId)
  if (!item) return
  try {
    const ctx = collectAiContext(item)
    const res = await http.post(
      `/api/workpapers/${props.wpId}/d4/ai-generate`,
      { section: 'walkthrough-analysis', existingContent: '', relatedContext: ctx },
      { _silent: true } as any,
    )
    const text = res.data?.data?.content ?? res.data?.content ?? ''
    if (!text) { ElMessage.warning('AI 未生成内容'); return }
    await ElMessageBox.alert(text, 'AI 穿行分析结果', { confirmButtonText: '确定', customStyle: { maxWidth: '600px' } })
  } catch (e: any) {
    if (e !== 'cancel' && e?.message !== 'cancel') ElMessage.warning('AI 分析失败')
  }
}

// ─── 4.1.6 Compilation tips ─────────────────────────────────────────
const COMPILATION_TIPS = [
  '1. 穿行测试应选取具有代表性的交易，从原始凭证追溯至财务报表，或从财务报表追溯至原始凭证',
  '2. 穿行测试的目的是了解交易的处理流程，确认对内部控制的了解是否完整和准确',
  '3. 每类重大交易至少选取一笔交易进行穿行测试',
  '4. 穿行测试应关注：交易的发起、审批、记录、处理和报告的全过程',
  '5. 注意识别控制偏差，评估控制是否按预期运行',
  '6. 穿行测试的结果应记录在工作底稿中，作为进一步审计程序设计的基础',
]

// ─── 4.1.7 Audit opinion AI ─────────────────────────────────────────
const aiNoteLoading = ref(false)
const aiConclusionLoading = ref(false)

async function genNote() {
  if (props.isReadonly || !aiAvailable.value) return
  aiNoteLoading.value = true
  try {
    const res = await http.post(
      `/api/workpapers/${props.wpId}/d4/ai-generate`,
      {
        section: 'adj-note',
        existingContent: auditNote.value || '',
        relatedContext: {
          task: '基于穿行测试已检查事项的覆盖度和一致性情况，生成审计说明',
          totalItems: transactions.value.length,
          anomalyRate: anomalyRate.value.toFixed(1) + '%',
          coverageRate: coverageRate.value.toFixed(1) + '%',
        },
      },
      { _silent: true } as any,
    )
    const text = res.data?.data?.content ?? res.data?.content ?? ''
    if (!text) { ElMessage.warning('AI 未生成内容'); return }
    await ElMessageBox.confirm(text, 'AI 生成 · 审计说明', {
      confirmButtonText: '填入', cancelButtonText: '取消', type: 'info',
      customStyle: { maxWidth: '600px' },
    })
    updateAuditNote(text)
  } catch (e: any) {
    if (e !== 'cancel' && e?.message !== 'cancel') ElMessage.warning('AI 生成失败')
  } finally { aiNoteLoading.value = false }
}

async function genConclusion() {
  if (props.isReadonly || !aiAvailable.value) return
  aiConclusionLoading.value = true
  try {
    const res = await http.post(
      `/api/workpapers/${props.wpId}/d4/ai-generate`,
      {
        section: 'adj-conclusion',
        existingContent: auditConclusion.value || '',
        relatedContext: {
          task: '基于穿行测试结果，生成审计结论',
          noteText: auditNote.value || '',
          anomalyRate: anomalyRate.value.toFixed(1) + '%',
          totalItems: transactions.value.length,
          targetSampleSize: samplingParams.value.targetSampleSize,
        },
      },
      { _silent: true } as any,
    )
    const text = res.data?.data?.content ?? res.data?.content ?? ''
    if (!text) { ElMessage.warning('AI 未生成内容'); return }
    await ElMessageBox.confirm(text, 'AI 生成 · 审计结论', {
      confirmButtonText: '填入', cancelButtonText: '取消', type: 'info',
      customStyle: { maxWidth: '600px' },
    })
    updateAuditConclusion(text)
  } catch (e: any) {
    if (e !== 'cancel' && e?.message !== 'cancel') ElMessage.warning('AI 生成失败')
  } finally { aiConclusionLoading.value = false }
}

const aiTip = computed(() => aiAvailable.value ? 'AI 辅助生成' : 'AI 服务暂不可用')

// ─── 4.1.9 Import/Export handlers ────────────────────────────────────
function handleExportTemplate() { exportTemplate('D4-14') }
function handleExportData() { exportData('D4-14') }
async function handleImportFile(uploadFile: any) {
  const file = uploadFile.raw || uploadFile
  await importData('D4-14', file)
}
async function handleImportClick() {
  const input = document.createElement('input')
  input.type = 'file'
  input.accept = '.xlsx,.xls'
  input.onchange = async () => { const f = input.files?.[0]; if (f) await handleImportFile(f) }
  input.click()
}

// ─── Lifecycle ───────────────────────────────────────────────────────
ensureActiveTab()
onMounted(() => { void voucherFillReady() })

defineExpose({ handleExportTemplate, handleExportData, handleImportClick })
</script>

<template>
  <div class="d4-occurrence">
    <!-- ═══ 顶部工具条 ═══ -->
    <div class="toolbar">
      <div class="toolbar-left">
        <el-segmented v-if="showModeSwitch" v-model="editorMode" :options="modeOptions" size="small" /><GtEntrySyncCapabilityNotice :entry-id="D4_TAB_ENTRY_ID" />
      </div>
      <div class="toolbar-right">
        
        <el-button size="small" type="primary" plain :disabled="isReadonly" @click="openSampling">
          🎲 抽凭引擎
        </el-button>
        <el-badge :value="attachedCount" :hidden="attachedCount === 0" type="warning">
          <el-button size="small" :disabled="isReadonly" :loading="importingAttached" title="导入在「账簿查询」右键挂凭到本底稿的序时账凭证" @click="importFromAttached">📎 从序时账挂入导入</el-button>
        </el-badge>
        <GtIndexChip value="wp:D4-1" :context-project-id="projectId" />
        <GtIndexChip value="wp:D4-12" :context-project-id="projectId" />
        <GtIndexChip value="wp:D4-4" :context-project-id="projectId" />
        <el-tooltip content="将穿行测试重大异常事项推送至 A13 未更正错报汇总，并同步至 D4-1 审计说明" placement="top">
          <el-button size="small" type="warning" plain :disabled="isReadonly || anomalousTransactions.length === 0" @click="handlePushToA13">推送异常至 A13</el-button>
        </el-tooltip>
        <el-button v-if="openReviewDialog" size="small" @click="openReviewDialog('D4-14-walkthrough')">
          💬 复核
        </el-button>
      </div>
    </div>

    <!-- ═══ 统计仪表板 ═══ -->
    <div class="stats-dashboard">
      <div class="stat-card stat-primary">
        <div class="stat-value">{{ coverageRate.toFixed(1) }}%</div>
        <div class="stat-label">检查比例</div>
        <el-progress :percentage="coverageRate" :stroke-width="4" :show-text="false"
          :color="coverageRate < 60 ? '#f56c6c' : '#67c23a'" class="stat-progress" />
      </div>
      <div class="stat-card">
        <div class="stat-value">{{ transactions.length }}<span class="stat-unit">笔</span></div>
        <div class="stat-label">已检查事项</div>
        <el-progress :percentage="samplingProgress" :stroke-width="4" :show-text="false" class="stat-progress" />
      </div>
      <div class="stat-card" :class="{ 'stat-warn': anomalyRate > 0 }">
        <div class="stat-value">{{ anomalyRate.toFixed(1) }}%</div>
        <div class="stat-label">异常率</div>
      </div>
      <div class="stat-card stat-amount">
        <div class="stat-value">{{ totalVoucherAmount ? (totalVoucherAmount / 10000).toFixed(2) : '—' }}<span class="stat-unit">万元</span></div>
        <div class="stat-label">检查金额合计</div>
      </div>
      <div class="stat-actions">
        <el-button type="primary" :disabled="isReadonly" @click="handleAddTransaction">
          <el-icon :size="18" style="margin-right: 6px;"><Plus /></el-icon>添加事项
        </el-button>
        <el-button :disabled="isReadonly" @click="openLedgerImport">
          <el-icon :size="18" style="margin-right: 6px;"><Download /></el-icon>从序时账导入
        </el-button>
      </div>
    </div>

    <!-- ═══ 非OO内容区 ═══ -->
    <template v-if="editorMode !== '在线编辑'">
      <!-- 抽样参数区 -->
      <section class="section-block">
        <div class="section-header">
          <div class="section-title"><span>二、样本选取标准与规模</span></div>
          <el-tag type="info" size="small" effect="plain" class="section-ref">CAS 1314</el-tag>
        </div>
        <!-- 抽样方法论说明（源模板红字，默认折叠） -->
        <details class="methodology-collapse">
          <summary class="methodology-summary">📖 样本选取标准与规模说明（点击展开）</summary>
          <div class="sampling-methodology">
            <div class="method-row">
              <div class="method-item">
                <span class="method-key">测试总体</span>
                <span class="method-desc">如营业收入所有销售记账凭证共XX笔、金额XX元。</span>
              </div>
              <div class="method-item">
                <span class="method-key">特殊项目</span>
                <span class="method-desc">XX金额以上（大额）、关联方/关联交易形成的款项、XX异常款项全部纳入测试。</span>
              </div>
            </div>
            <div class="method-row">
              <div class="method-item">
                <span class="method-key">抽样总体</span>
                <span class="method-desc">测试总体扣除特定项目以外的样本，共XX笔、金额XX元。</span>
              </div>
              <div class="method-item">
                <span class="method-key">确定抽样大小</span>
                <span class="method-desc">（如果使用了样本计算器计算样本量，抽取XX笔；样本量计算过程记录见底稿XX；或编）</span>
              </div>
            </div>
            <div class="method-row">
              <div class="method-item full-width">
                <span class="method-key">抽样方法</span>
                <span class="method-desc">随机选样/系统选样/货币单元抽样/随意选样（非审计抽样适用）；使用IDEA（XX软件工具）产生XX笔随机数，金额XX元，占检查比例XX%（或编）。</span>
              </div>
            </div>
          </div>
        </details>
        <!-- 填报说明（引导用户操作流程） -->
        <div class="guide-strip">
          <span class="guide-strip-label">编制流程：</span>
          <el-tooltip content="确定检查总体范围、特定项目、抽样方法（随机/分层/MUS）及目标样本量" placement="bottom" :show-after="300">
            <span class="guide-chip">① 填写抽样参数</span>
          </el-tooltip>
          <span class="guide-arrow">→</span>
          <el-tooltip content="点击「添加事项」手动创建，或点击「从序时账导入」批量导入营业收入凭证作为检查对象" placement="bottom" :show-after="300">
            <span class="guide-chip">② 添加/导入事项</span>
          </el-tooltip>
          <span class="guide-arrow">→</span>
          <el-tooltip content="在卡片视图中按7个维度录入：记账凭证→销售合同→出库单→运输单→签收单→发票→其他。可上传附件📎触发OCR自动识别填充" placement="bottom" :show-after="300">
            <span class="guide-chip">③ 逐维度填写+📎OCR</span>
          </el-tooltip>
          <span class="guide-arrow">→</span>
          <el-tooltip content="系统自动交叉比对各维度的金额、品名、日期，不一致字段标红，生成0~100一致性分数" placement="bottom" :show-after="300">
            <span class="guide-chip">④ 查看一致性校验</span>
          </el-tooltip>
          <span class="guide-arrow">→</span>
          <el-tooltip content="对每笔事项选择结论：无异常 / 存在差异已解释 / 存在重大异常。可点击AI穿行分析辅助判断" placement="bottom" :show-after="300">
            <span class="guide-chip">⑤ 选检查结论</span>
          </el-tooltip>
          <span class="guide-arrow">→</span>
          <el-tooltip content="切换矩阵视图全局检视覆盖率和异常分布，在底部审计意见区填写说明与结论（可AI辅助生成）" placement="bottom" :show-after="300">
            <span class="guide-chip">⑥ 填审计意见</span>
          </el-tooltip>
        </div>
        <!-- 可编辑的实际参数 -->
        <div class="sampling-grid">
          <div class="sampling-item">
            <label>总体</label>
            <el-input v-model="samplingParams.testPopulation" size="small" :disabled="isReadonly"
              placeholder="如：本年度全部营业收入"
              @change="updateSamplingParams({ testPopulation: samplingParams.testPopulation })" />
          </div>
          <div class="sampling-item">
            <label>特定项目</label>
            <el-input v-model="samplingParams.specificItems" size="small" :disabled="isReadonly"
              placeholder="如：大额/期末/关联交易"
              @change="updateSamplingParams({ specificItems: samplingParams.specificItems })" />
          </div>
          <div class="sampling-item">
            <label>抽样总体</label>
            <el-input v-model="samplingParams.samplingPopulation" size="small" :disabled="isReadonly"
              placeholder="如：扣除特定项目后"
              @change="updateSamplingParams({ samplingPopulation: samplingParams.samplingPopulation })" />
          </div>
          <div class="sampling-item">
            <label>抽样方法</label>
            <el-input v-model="samplingParams.samplingMethod" size="small" :disabled="isReadonly"
              placeholder="如：随机抽样/分层抽样"
              @change="updateSamplingParams({ samplingMethod: samplingParams.samplingMethod })" />
          </div>
          <div class="sampling-item">
            <label>目标样本量</label>
            <el-input-number v-model="samplingParams.targetSampleSize" size="small" :min="0"
              :controls="false" style="width: 100%"
              :disabled="isReadonly"
              @change="updateSamplingParams({ targetSampleSize: samplingParams.targetSampleSize })" />
          </div>
          <div class="sampling-item sampling-progress-item">
            <label>已检查 / 目标</label>
            <div class="sampling-progress-display">
              <span class="checked-count">{{ transactions.length }}</span>
              <span class="checked-divider">/</span>
              <span class="checked-target">{{ samplingParams.targetSampleSize || '—' }}</span>
              <el-progress :percentage="samplingProgress" :stroke-width="6" :show-text="false"
                style="flex: 1; margin-left: 10px;" />
            </div>
          </div>
        </div>
      </section>

      <!-- 卡片视图 -->
      <section v-show="editorMode === '卡片视图'" class="section-block">
        <el-tabs v-model="activeTab" type="card" :closable="!isReadonly" @tab-remove="handleTabRemove">
          <el-tab-pane
            v-for="item in transactions" :key="item.id"
            :name="item.id" :label="`${item.indexNo} ${item.label}`"
          >
            <!-- 阶段 / 来源 / 配对（共享回填函数写的行元数据）；年审阶段的预审事项只读 -->
            <div class="d4-row-meta">
              <VoucherRowMetaCell :row="item" :locked="isVoucherRowLocked(item)" :project-id="projectId" :year="samplingYear" />
              <RowEvidenceEye :project-id="projectId" :wp-id="wpId" :sheet-key="EVIDENCE_SHEET" :cell-ref="rowEvidenceCell(item.id)" />
            </div>
            <D4WalkthroughCard
              :item="item"
              :is-readonly="isReadonly || isVoucherRowLocked(item)"
              :wp-id="wpId"
              :project-id="projectId"
              :d4-contracts="d4Contracts"
              @update="(dimKey, field, value) => updateDimension(item.id, dimKey, field, value)"
              @ocr-upload="(payload) => handleOcrUpload(item.id, payload)"
              @ref-contract="openContractPicker(item.id)"
              @ai-analyze="handleAiAnalyze(item.id)"
              @update-conclusion="(v) => updateDimension(item.id, 'conclusion', '', v)"
            />
          </el-tab-pane>
        </el-tabs>
        <div v-if="!transactions.length" class="empty-hint">
          <el-empty description="暂无事项，请点击「添加事项」或「从序时账导入」开始穿行测试" :image-size="80" />
        </div>
      </section>

      <!-- 矩阵视图 -->
      <section v-show="editorMode === '矩阵视图'" class="section-block">
        <D4WalkthroughMatrix
          :items="transactions"
          :total-amount="totalVoucherAmount"
          :coverage-rate="coverageRate"
          :anomaly-rate="anomalyRate"
        />
      </section>

      <!-- 审计意见区 -->
      <el-card class="audit-opinion-card" shadow="never">
        <template #header>
          <div class="opinion-header">
            <span class="opinion-title">审计意见区</span>
            <div class="opinion-chips">
              <GtIndexChip value="wp:D4-12" :context-project-id="projectId" />
            </div>
            <div class="opinion-actions">
              <el-tooltip :content="aiTip" placement="top">
                <el-button size="small" type="primary" plain :loading="aiNoteLoading"
                  :disabled="isReadonly || !aiAvailable" @click="genNote">🤖 AI辅助说明</el-button>
              </el-tooltip>
              <el-tooltip :content="aiTip" placement="top">
                <el-button size="small" type="primary" plain :loading="aiConclusionLoading"
                  :disabled="isReadonly || !aiAvailable" @click="genConclusion">🤖 AI辅助结论</el-button>
              </el-tooltip>
            </div>
          </div>
        </template>
        <div class="opinion-body">
          <div class="opinion-field">
            <label>审计说明</label>
            <el-input type="textarea" :autosize="{ minRows: 3, maxRows: 12 }"
              :model-value="auditNote" :disabled="isReadonly"
              placeholder="记录抽样覆盖度、穿行测试中发现的问题、各维度一致性评价结果、异常项目及处理方式"
              @input="(v: string) => updateAuditNote(v)" />
          </div>
          <div class="opinion-field">
            <label>审计结论</label>
            <el-input type="textarea" :autosize="{ minRows: 2, maxRows: 8 }"
              :model-value="auditConclusion" :disabled="isReadonly"
              placeholder="基于穿行测试结果，判断营业收入发生认定是否满足审计目标，是否需追加进一步审计程序"
              @input="(v: string) => updateAuditConclusion(v)" />
          </div>
        </div>
      </el-card>

      <!-- 编制提示（源模板专业指导） -->
      <details class="tips-collapse">
        <summary class="tips-summary">📋 编制提示与虚假交易识别指引</summary>
        <div class="tips-body">
          <div class="tips-group">
            <div class="tips-group-title">穿行测试检查内容</div>
            <ol class="tips-list">
              <li>核对合同、出库单、物流单、验收单等品名、规格一致，数量一致、单价、金额一致。</li>
              <li>核方结转收入的凭证日期是否与客户验收时间或控制权转移日期一致，是否确认合格后方可。</li>
              <li>核对运输单地址是否与客户产品记录发货地址一致，是否存在异常。</li>
              <li>核对是否通过管审计目标及合同约定的收入确认模式认定收入（如：某一时点/某一时段）。</li>
            </ol>
          </div>
          <div class="tips-group tips-group-warn">
            <div class="tips-group-title">虚假交易识别要点</div>
            <div class="tips-warn-content">
              <p>提示：项目组应根据被审计单位企业业务特点确定检查的侧重和交叉以及异类的方向。例如进出口贸易交易，核查自身相关交易、工程施工/设备交易、基础设施及土建设施、资本市场证券交易等均有可能形成的审计策略。除此之外可能存在的虚假收入的资金流程过程如下：</p>
              <div class="tips-scenarios">
                <div class="tips-scenario">
                  <span class="scenario-num">(1)</span>
                  <span>被审计单位通过虚假交易或虚增交易金额获取存款，或者为天额交易增加销售回扣的方式，由某关联方交易资金及利息返还（参考《中国注册会计师审计准则问题解答第10号——运用审计抽样对第三方合作金融机构余额），项目组应核查验收凭证入公司名义及开票的信息，查验关联方交易资金及利息返还的事实，并基于实质对资金流程过程进行判断审计。体现方式/工具中的样本追踪过程还原记录底稿XX（XX；或编）。</span>
                </div>
                <div class="tips-scenario">
                  <span class="scenario-num">(2)</span>
                  <span>虚假交易对于返还资金支付给被审计单位"客户"，为增加隐秘性，但可视为解释资金支付给"过桥"公司，再由"过桥"公司交付给实际取得"交易"。</span>
                </div>
                <div class="tips-scenario">
                  <span class="scenario-num">(3)</span>
                  <span>"客户"再按指令支付款款，形成虚假销售交易的资金闭环。</span>
                </div>
              </div>
            </div>
          </div>
          <div class="tips-group">
            <div class="tips-group-title">一般性编制要求</div>
            <ol class="tips-list">
              <li v-for="(tip, idx) in COMPILATION_TIPS" :key="idx">{{ tip.replace(/^\d+\.\s*/, '') }}</li>
            </ol>
          </div>
        </div>
      </details>
    </template>

    <!-- ═══ 在线编辑模式（统一同步桥 · d414-managed 双向回写）═══ -->
    <template v-if="editorMode === '在线编辑'">
      <div class="oo-container">
        <div class="sync-state-bar">
          <el-tag :type="syncStateTag.type" size="small">{{ syncStateTag.text }}</el-tag>
          <el-tag v-if="!ooHealthy" size="small" type="warning">OO 不可用</el-tag>
        </div>
        <WorkpaperSyncEditorHost v-if="syncOoDescriptor" :descriptor="syncOoDescriptor" :bridge="syncBridge" />
        <div v-else class="oo-loading">正在打开 D4-14 同步编辑器…</div>
      </div>
    </template>

    <!-- D4-12 合同引用弹窗 -->
    <el-dialog v-model="contractDialogVisible" title="引用D4-12合同" width="640px" destroy-on-close>
      <el-table :data="d4Contracts" border max-height="360" highlight-current-row
        @row-click="selectContract">
        <el-table-column prop="contractNo" label="合同编号" min-width="120" />
        <el-table-column prop="serviceContent" label="服务内容" min-width="160" />
        <el-table-column prop="contractAmount" label="金额" min-width="100" align="right">
          <template #default="{ row }">
            {{ row.contractAmount?.toLocaleString('zh-CN', { minimumFractionDigits: 2 }) }}
          </template>
        </el-table-column>
      </el-table>
      <div v-if="!d4Contracts.length" class="empty-contracts">暂无 D4-12 合同数据</div>
    </el-dialog>

    <!-- 序时账导入弹窗 -->
    <el-dialog v-model="ledgerDialogVisible" title="从序时账导入" width="700px" destroy-on-close>
      <el-table :data="ledgerEntries" v-loading="ledgerLoading" border
        @selection-change="(rows: any[]) => selectedLedgerEntries = rows">
        <el-table-column type="selection" width="50" />
        <el-table-column prop="date" label="日期" min-width="100" />
        <el-table-column prop="voucherNo" label="凭证号" min-width="100" />
        <el-table-column prop="summary" label="摘要" min-width="200" />
        <el-table-column prop="amount" label="金额" min-width="120" align="right">
          <template #default="{ row }">{{ row.amount?.toLocaleString('zh-CN', { minimumFractionDigits: 2 }) }}</template>
        </el-table-column>
      </el-table>
      <template #footer>
        <el-button @click="ledgerDialogVisible = false">取消</el-button>
        <el-button type="primary" :disabled="!selectedLedgerEntries.length" @click="confirmLedgerImport">
          导入 {{ selectedLedgerEntries.length }} 笔
        </el-button>
      </template>
    </el-dialog>

    <!-- 抽凭引擎弹窗（科目 6001 营业收入） -->
    <el-dialog v-model="samplingDialogVisible" title="🎲 抽凭引擎 — 营业收入(6001)"
      width="90%" top="5vh" destroy-on-close>
      <GtVoucherSamplingEngine
        v-if="samplingDialogVisible"
        :account-code="D4_MAIN_REVENUE_STANDARD"
        :workpaper-id="wpId"
        :project-id="projectId"
        :year="samplingYear"
        @filled="onSampleFilled"
        @undo-request="onUndoRequest"
      />
    </el-dialog>
  </div>
</template>

<style scoped>
.d4-occurrence { padding: 16px 20px; font-size: var(--wp-font-size, 13px); }

/* ─── 工具条 ─── */
.toolbar { display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; flex-wrap: wrap; gap: 8px; }
.toolbar-left { display: flex; align-items: center; }
.toolbar-right { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }

/* ─── 统计仪表板 ─── */
.stats-dashboard {
  display: flex; align-items: stretch; gap: 12px;
  margin-bottom: 24px; padding: 16px 20px;
  background: linear-gradient(135deg, #f8f9fe 0%, #f0f4ff 100%);
  border-radius: 10px; border: 1px solid #e4e7ed;
}
.stat-card {
  display: flex; flex-direction: column; justify-content: center;
  padding: 10px 16px; min-width: 110px;
  border-radius: 8px; background: #fff;
  box-shadow: 0 1px 3px rgba(0,0,0,0.04);
  border: 1px solid #ebeef5;
  transition: box-shadow 0.2s;
}
.stat-card:hover { box-shadow: 0 2px 8px rgba(0,0,0,0.08); }
.stat-card.stat-primary { border-color: #409eff; border-left: 3px solid #409eff; }
.stat-card.stat-warn { border-color: #f56c6c; border-left: 3px solid #f56c6c; }
.stat-card.stat-amount { border-color: #67c23a; border-left: 3px solid #67c23a; }
.stat-value { font-size: 20px; font-weight: 700; color: #303133; line-height: 1.2; font-variant-numeric: tabular-nums; }
.stat-unit { font-size: 12px; font-weight: 400; color: #909399; margin-left: 2px; }
.stat-label { font-size: 12px; color: #909399; margin-top: 4px; }
.stat-progress { margin-top: 6px; }
.stat-actions { display: flex; flex-direction: row; align-items: center; gap: 10px; margin-left: auto; }
.stat-actions .el-button { height: 36px; font-size: 14px; padding: 0 16px; }

/* ─── Section 块 ─── */
.section-block { margin-bottom: 24px; }
.section-header { display: flex; align-items: center; gap: 10px; margin-bottom: 12px; }
.section-title { font-size: 14px; font-weight: 600; color: #303133; padding-left: 10px; border-left: 3px solid #409eff; }
.section-ref { font-size: 11px; }

/* ─── 抽样方法论说明（源模板红字内容，默认折叠） ─── */
.methodology-collapse {
  margin-bottom: 12px; border-radius: 6px;
  border: 1px solid #faecd8; border-left: 3px solid #e6a23c;
  background: #fffbf0;
}
.methodology-summary {
  cursor: pointer; padding: 8px 14px; font-size: var(--wp-font-size, 13px);
  font-weight: 500; color: #b88230; user-select: none;
}
.methodology-summary:hover { color: #866736; }
.sampling-methodology {
  padding: 8px 14px 12px; font-size: 12px; color: #866736;
}
.method-row { display: flex; gap: 20px; margin-bottom: 8px; }
.method-row:last-child { margin-bottom: 0; }
.method-item { flex: 1; display: flex; gap: 6px; align-items: flex-start; }
.method-item.full-width { flex: none; width: 100%; }
.method-key { font-weight: 600; color: #b88230; white-space: nowrap; min-width: 70px; }
.method-desc { color: #8c6d3f; line-height: 1.5; }

/* ─── 编制流程条 ─── */
.guide-strip {
  display: flex; align-items: center; flex-wrap: wrap; gap: 6px;
  margin-top: 12px; padding: 10px 14px;
  background: #f0f9ff; border-radius: 6px; border: 1px solid #d4ecfd;
}
.guide-strip-label { font-size: 12px; font-weight: 600; color: #409eff; white-space: nowrap; }
.guide-chip { font-size: 12px; color: #1a56db; background: #e1effe; padding: 2px 8px; border-radius: 10px; white-space: nowrap; cursor: help; transition: background 0.2s; }
.guide-chip:hover { background: #c3ddfd; }
.guide-arrow { font-size: 11px; color: #93c5fd; }

/* ─── 抽样参数网格 ─── */
.sampling-grid {
  display: grid; grid-template-columns: repeat(3, 1fr);
  gap: 12px 16px; padding: 14px 16px;
  background: #fafbfc; border-radius: 8px; border: 1px solid #ebeef5;
}
.sampling-item label { display: block; font-size: 12px; color: #909399; margin-bottom: 4px; font-weight: 500; }
.sampling-progress-item { grid-column: span 1; }
.sampling-progress-display { display: flex; align-items: center; height: 32px; }
.checked-count { font-size: 18px; font-weight: 700; color: #409eff; }
.checked-divider { color: #c0c4cc; margin: 0 4px; }
.checked-target { font-size: 14px; color: #606266; }

/* ─── 空状态 ─── */
.empty-hint { padding: 20px 0; }
.d4-row-meta { margin-bottom: 8px; display: flex; align-items: center; gap: 8px; }

/* ─── 审计意见区 ─── */
.audit-opinion-card { margin-bottom: 24px; border-radius: 8px; }
.audit-opinion-card :deep(.el-card__header) { padding: 14px 20px; background: #fafbfc; }
.opinion-header { display: flex; align-items: center; gap: 12px; }
.opinion-title { font-size: 15px; font-weight: 600; color: #303133; }
.opinion-chips { display: flex; gap: 6px; }
.opinion-actions { display: flex; gap: 8px; margin-left: auto; }
.opinion-body { display: flex; flex-direction: column; gap: 16px; padding-top: 4px; }
.opinion-field label { display: block; font-size: var(--wp-font-size, 13px); font-weight: 500; color: #606266; margin-bottom: 6px; }

/* ─── 编制提示（折叠收纳） ─── */
.tips-collapse {
  margin-bottom: 20px; padding: 12px 16px;
  background: #fafbfc; border-radius: 8px;
  border: 1px solid #e4e7ed; border-left: 3px solid #f56c6c;
}
.tips-summary { cursor: pointer; font-size: var(--wp-font-size, 13px); font-weight: 600; color: #606266; user-select: none; }
.tips-summary:hover { color: #303133; }
.tips-body { margin-top: 14px; display: flex; flex-direction: column; gap: 16px; }
.tips-group { padding: 12px 14px; background: #fff; border-radius: 6px; border: 1px solid #ebeef5; }
.tips-group-warn { background: #fef0f0; border-color: #fde2e2; }
.tips-group-title { font-size: var(--wp-font-size, 13px); font-weight: 600; color: #303133; margin-bottom: 8px; padding-bottom: 6px; border-bottom: 1px solid #ebeef5; }
.tips-group-warn .tips-group-title { color: #c45656; border-color: #fde2e2; }
.tips-list { margin: 0; padding-left: 20px; }
.tips-list li { font-size: var(--wp-font-size, 13px); color: #606266; line-height: 1.8; margin-bottom: 2px; }
.tips-warn-content { font-size: var(--wp-font-size, 13px); color: #606266; line-height: 1.7; }
.tips-warn-content p { margin: 0 0 10px; }
.tips-scenarios { display: flex; flex-direction: column; gap: 8px; padding-left: 4px; }
.tips-scenario { display: flex; gap: 6px; align-items: flex-start; }
.scenario-num { font-weight: 600; color: #c45656; flex-shrink: 0; }

/* ─── OO容器 ─── */
.oo-container { min-height: 600px; height: calc(100vh - 280px); border-radius: 8px; overflow: hidden; }

/* ─── 弹窗 ─── */
.empty-contracts { text-align: center; padding: 20px; color: #909399; }
</style>

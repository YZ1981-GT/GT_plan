<script setup lang="ts">
/**
 * GtVoucherSamplingEngine — 通用抽凭引擎主组件
 *
 * Spec: .kiro/specs/voucher-sampling-engine/
 * Task: 6.1
 *
 * 通用组件：通过 props 配置适配 D2-7/D4-14/D4-15/E2-7 等所有抽凭底稿
 * Requirements: 5.4, 8.3, 9.1, 9.3, 10.1, 10.3, 10.4, 10.5, 12.3
 */
import { defineAsyncComponent, getCurrentInstance, toRef, computed, inject, ref, onMounted } from 'vue'
import { ElMessageBox, ElMessage } from 'element-plus'
import { useVoucherSampling } from '../composables/useVoucherSampling'
import { WorkpaperRuntimeContextKey } from '../composables/useWorkpaperScaffold'
import { useProjectAuditPhase } from '@/composables/useProjectAuditPhase'
import { useEngineUndo } from './useEngineUndo'
import { warnDeprecatedEnginePhase, type UndoRequestPayload } from '../composables/shared/voucherCheckFill'
import { buildSamplingMemo } from '../composables/useSamplingAlgorithms'
import {
  resolvePopulationReconcile as resolveReconcile,
  describeReconcileIssue,
  reconcilePresetsFor,
  reconcileBasisLabel,
  formatMovementPair,
  parseAmountInput,
} from '../composables/samplingPopulationReconcile'
import {
  UNCHECKED_DISPOSITION_HINTS,
  UNCHECKED_DISPOSITION_LABELS,
  UNCHECKED_DISPOSITION_MODES,
  isUnchecked,
  type UncheckedDispositionMode,
} from '../composables/samplingUncheckedDisposition'
import {
  DEVIATION_NATURES,
  NO_SIMPLE_PROJECTION_HINT,
  deviationNatureLabels,
  isDeviation,
  type DeviationNature,
} from '../composables/samplingDeviationNature'
import { saveBlobAsFile } from '@/utils/http'
import GtAmountCell from '@/components/common/GtAmountCell.vue'
import GtReviewTrigger from '@/components/workpaper/GtReviewTrigger.vue'
import type {
  Phase,
  SamplingMethod,
  FillMode,
  SampledVoucher,
  CheckResult,
  SamplingConfig,
} from '../composables/useSamplingAlgorithms'
import WpCommitInput from '../shared/WpCommitInput.vue'
import FinalPopulationModeDialog from './FinalPopulationModeDialog.vue'
import CombinedPhaseEvaluation from './CombinedPhaseEvaluation.vue'
import { chooseFinalPopulationMode, type FinalPopulationModePicker } from '../composables/useFinalPopulationMode'

// ─── 异步加载子组件（后续任务实现） ──────────────────────────────────────────

const SamplingConfigDialog = defineAsyncComponent(() =>
  import('./SamplingConfigDialog.vue'),
)
const SamplingPreviewDialog = defineAsyncComponent(() =>
  import('./SamplingPreviewDialog.vue'),
)
const SamplingHistoryDrawer = defineAsyncComponent(() =>
  import('./SamplingHistoryDrawer.vue'),
)
const SamplingComparePanel = defineAsyncComponent(() =>
  import('./SamplingComparePanel.vue'),
)

// ─── Props ────────────────────────────────────────────────────────────────────

interface Props {
  accountCode: string
  /**
   * @deprecated 阶段取项目当前审计阶段（需求 6.2，项目设置里改），宿主传入的值被忽略；
   * 「本期 / 期后」等宿主自己的区分不要借这个 prop。接入守卫要求删除。
   */
  phase?: string
  defaultMethod?: SamplingMethod
  workpaperId: string
  projectId: string
  /** 审计年度；项目没填为 null（引擎内执行抽样时提示补填，不发请求） */
  year: number | null
  /** 初始期间月份（1-12），用于期后抽凭默认 Q1 等 */
  initialPeriodRange?: number[]
  /** 合并进默认抽样配置（如底稿按测试原因预填关键词/方向/方法） */
  initialConfigPatch?: Partial<SamplingConfig>
  /** 顶部提示（如「已按测试原因预填：大额」） */
  configHint?: string
  /**
   * 宿主底稿编码（如 'D2' / 'K8'），用于推断错报推送 A13 时的 source_wp_code 溯源。
   *
   * 不传时**回落到 `WorkpaperRuntimeContext.wpCode`**（scaffold 在底稿页统一 provide）——
   * 实测 78 个宿主一个都没传该 prop，若只靠 prop 则 `source_wp_code` 恒为 null，
   * A13 错报汇总里看不出这笔推断错报出自哪张底稿。两处都取不到时才留空
   * （不用科目码或占位文本冒充底稿编码）。
   */
  wpCode?: string
  /**
   * 只读态（R10.3）：禁用自动抽凭、回填、撤销与全部行内录入。78 个宿主都没传；实际只读另取底稿运行时上下文
   * （归档 / 编辑锁 / 复核身份 / 后台合并），两者取或，见 `isReadonly`（spec voucher-workflow-linkage-lineage-closure R4.1）。
   */
  readonly?: boolean
  /** 宿主自己有凭证表时，本会话未出样本时不渲染空表，避免盖过一键抽凭写入的行。 */
  hideIdleTable?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  defaultMethod: 'random',
  initialPeriodRange: undefined,
  initialConfigPatch: undefined,
  configHint: '',
  phase: undefined,
  wpCode: '',
  hideIdleTable: false,
})

// ─── Emits ────────────────────────────────────────────────────────────────────

/** 回填时附带的方法学快照（供底稿「抽样过程」自动回填） */
export interface SamplingFilledMethodology {
  samplingMethod: SamplingMethod
  samplingInterval: string | null
  sampleSize: number
  suggestedSampleSize: number | null
  /** Decimal 字符串，原样取自 SamplingConfig（与 samplingFillTarget 的快照同构） */
  tolerableMisstatement: string | null
  expectedMisstatement: string | null
  confidenceLevel: number | null
  accountCodes: string[]
  randomSeed: string | null
  /**
   * 抽凭批次号（R6.2）：由 `cutoff-fill` 响应回报，使归档件上的样本可追溯到唯一批次。
   * 无批次时为 null（如日志接口未回报），bar 侧如实不渲染该列。
   */
  batchId: string | null
  /**
   * 抽样框数据集版本（R6.2）：本次抽样所依据的 active 序时账版本 id。
   * null = 未识别到已激活账套版本 → bar 显示「未绑定账套版本」（不可据 seed 复算）。
   */
  datasetId: string | null
}

const emit = defineEmits<{
  (e: 'filled', payload: {
    samples: SampledVoucher[]
    phase: Phase
    fillMode: FillMode
    method?: SamplingMethod
    methodology?: SamplingFilledMethodology
    /** 抽凭批次号（cutoff-fill 回报）：宿主写进行元数据，撤销时按它删行 */
    batchId?: string | null
  }): void
  (e: 'phase-changed', payload: { phase: Phase }): void
  /** 撤销请求：宿主删本批次的行（有已填内容先确认），确认后调 performUndo 才真正撤销（ADR-VK-08） */
  (e: 'undo-request', payload: UndoRequestPayload): void
}>()

// ─── 审计阶段：取项目当前阶段（需求 6.2），不再由宿主传 ────────────────────────
const auditPhase = useProjectAuditPhase(toRef(props, 'projectId'))
void auditPhase.load()
const projectPhase = computed<Phase>(() => auditPhase.phase.value)
/** 「年审（预审截止 2025-09-30）」 */
const auditPhaseText = auditPhase.text
warnDeprecatedEnginePhase(props.phase)
const engineInstance = getCurrentInstance()

// ─── 宿主底稿编码：prop 优先，回落 WorkpaperRuntimeContext ────────────────────
// 🔴 `inject` 必须在 setup 顶层（写进函数体会静默拿不到，平台已记该踩坑）。
// 实测 78 个抽凭宿主一个都没传 `wp-code` prop → 只靠 prop 会让 A13 里
// `source_wp_code` 恒为 null（看不出推断错报出自哪张底稿）。scaffold 在底稿页
// 统一 provide 了 `wpCode`，故这里回落到它，无需改 78 个宿主。
const workpaperRuntime = inject(WorkpaperRuntimeContextKey, null)
const effectiveWpCode = computed(
  () => props.wpCode || workpaperRuntime?.wpCode?.value || '',
)
const isReadonly = computed(() => !!props.readonly || !!workpaperRuntime?.readonly?.value)
const confirming = ref(false) // 确认回填进行中：再点不重复登记批次（R4.2）

// ─── Composable: useVoucherSampling ───────────────────────────────────────────

const {
  config,
  sampledVouchers,
  coverageStats,
  complianceWarnings,
  loading,
  configDialogVisible,
  previewVisible,
  historyVisible,
  historyList,
  fillMode,
  seedUsed,
  selectedVouchers,
  selectedCount,
  selectedDebitTotal,
  selectedCreditTotal,
  triggerSampling,
  confirmFill,
  loadHistory,
  undoLastExtraction,
  compareVersions,
  toggleSelectAll,
  updateField,
  batchMarkChecked,
  validateConfig,
  configErrors,
  checkCompliance,
  // ─── 方法学增强状态 ───
  suggestedSampleSize,
  samplingInterval,
  misstatementResult,
  samplingConclusion,
  tolerableFromMateriality,
  uncheckedSampleCount,
  reconcileInfo,
  methodologySnapshot,
  // ─── 方法学增强操作（R15/R16/R18/R22）───
  loadTolerableMisstatement,
  computeSuggestedSampleSize,
  applySuggestedSampleSize,
  inferMisstatement,
  recordActualMisstatement,
  resample,
  // ─── 抽样框版本 + 评价留痕（R1/R2/R3）───
  datasetId,
  filledBatchId,
  loadedFromBatch,
  conclusionConfirmed,
  a13PushedAt,
  persistEvaluation,
  loadLatestEvaluation,
  confirmConclusion,
  pushProjectedToA13,
  // ─── Wave 2：未检查处置 / 偏差性质 / 完整性放行 / 分层评价 ───
  // （sampling-evaluation-and-governance-closure R3~R6）
  coverageThreshold,
  uncheckedDisposition,
  uncheckedResolution,
  setUncheckedDisposition,
  deviationAnnotations,
  deviationResolution,
  setDeviationAnnotation,
  reconcileOverrideReason,
  setReconcileBlockedReason,
  conclusionBlockedReason,
  conclusionBlockedSource,
  stratifiedDetail,
  stratifiedFallback,
} = useVoucherSampling({
  projectId: toRef(props, 'projectId'),
  year: toRef(props, 'year'),
  workpaperId: toRef(props, 'workpaperId'),
  accountCode: props.accountCode,
  phase: projectPhase,
  defaultMethod: props.defaultMethod,
  initialPeriodRange: props.initialPeriodRange,
  initialConfigPatch: props.initialConfigPatch,
  // getter 而非静态字符串：runtime.wpCode 在本组件 setup 时未必已就位
  wpCode: () => effectiveWpCode.value,
})

// ─── 已填充 samples（由父组件外部管理，本组件内展示 sampledVouchers） ──────────

/** 核查结果选项 */
const checkResultOptions: { label: string; value: CheckResult }[] = [
  { label: '—', value: '' },
  { label: 'Y', value: 'Y' },
  { label: 'N', value: 'N' },
  { label: '异常', value: '异常' },
]

// ─── 行样式：预审行在年审阶段 disabled ───────────────────────────────────────

function getRowClassName({ row }: { row: SampledVoucher }): string {
  if (!canEditRow(row)) {
    return 'row-disabled'
  }
  return ''
}

// ─── 操作 ─────────────────────────────────────────────────────────────────────

/** 打开配置弹窗 */
function handleOpenConfig() {
  configDialogVisible.value = true
}

/** 打开历史侧栏 */
function handleShowHistory() {
  loadHistory()
}

/**
 * 重新打开抽样结果预览（不重抽、不换种子）。
 *
 * 用于两种情形：审计师手动关掉了预览；或被结论确认门禁挡回主体确认结论后要回来填充。
 */
function handleReopenPreview() {
  if (sampledVouchers.value.length === 0) {
    ElMessage.info('本会话尚无抽样结果，请先执行「自动抽凭」')
    return
  }
  previewVisible.value = true
}

/** 批量标记已核查：标记全部可编辑行 */
function handleBatchMarkChecked() {
  const indices: number[] = []
  sampledVouchers.value.forEach((row, idx) => {
    if (canEditRow(row)) indices.push(idx)
  })
  if (indices.length > 0) {
    batchMarkChecked(indices)
  }
}

// ─── 批量填充：核查结果 & 特定选取原因 ────────────────────────────────────────
const batchCheckResult = ref<CheckResult>('')
const batchReasonMode = ref<'preset' | 'custom'>('preset')
const batchReasonPreset = ref('')
const batchReasonCustom = ref('')
const batchOverwrite = ref(false) // 是否覆盖已有值
// 总体完整性校验——预置放行理由由 activeReconcilePresets 动态计算（Task 6）

const REASON_PRESETS = [
  { value: '大额交易', label: '大额交易' },
  { value: '关联方交易', label: '关联方交易' },
  { value: '异常交易', label: '异常交易' },
  { value: '期末突增', label: '期末突增' },
  { value: '跨期交易', label: '跨期交易' },
  { value: '非常规业务', label: '非常规业务' },
  { value: '高值必选', label: '高值必选(MUS)' },
  { value: '随机抽样', label: '随机抽样' },
]

function applyBatchCheckResult(overrideVal?: CheckResult) {
  const val = overrideVal || batchCheckResult.value
  if (!val) return
  let count = 0
  sampledVouchers.value.forEach((v, idx) => {
    if (canEditRow(v) && (batchOverwrite.value || !v.checkResult)) {
      updateField(idx, 'checkResult', val)
      count++
    }
  })
  if (count > 0) ElMessage.success(`已为 ${count} 条凭证填入核查结果「${val}」`)
  else ElMessage.info('所有可编辑凭证已有核查结果，未覆盖')
}

function applyBatchReason() {
  const reason = batchReasonMode.value === 'preset' ? batchReasonPreset.value : batchReasonCustom.value.trim()
  if (!reason) {
    ElMessage.warning('请选择或输入选取原因')
    return
  }
  let count = 0
  sampledVouchers.value.forEach((v, idx) => {
    if (canEditRow(v) && (batchOverwrite.value || !v.selectionReason)) {
      updateField(idx, 'selectionReason', reason)
      count++
    }
  })
  if (count > 0) ElMessage.success(`已为 ${count} 条凭证填入选取原因「${reason}」`)
  else ElMessage.info('所有可编辑凭证已有选取原因，未覆盖')
}

/**
 * R18.7 结论确认门禁的**原因文案**（null = 未阻断）。
 *
 * 传给预览弹窗让「确认填充」按钮**前置 disabled + tooltip**：审计师在勾选样本时
 * 就知道还差一步，而不是勾完点下去才被一条看不见的 warning 拦住。
 * 未做错报推断（无可容忍错报 → `samplingConclusion` 为 null）的简单抽凭不受约束。
 */
const confirmBlockedReason = computed<string | null>(() => {
  // Wave 2（sampling-evaluation R3.4/R4.3/R5.1~5.3）：三处准则门控收敛在 composable 的
  // `conclusionBlockedReason` 里，此处只做合并与文案补全，不另开判定分支。
  const criteriaBlocked = conclusionBlockedReason.value
  if (criteriaBlocked) {
    const source = conclusionBlockedSource.value
    if (source === 'reconcile') {
      // 完整性核对来源：指向本窗口下方（预览弹窗内有就地放行入口，不需关闭预览）
      return `${criteriaBlocked}（可直接在本窗口下方「总体完整性校验」处填写说明后继续）`
    }
    // 其余门控（未检查处置 / 偏差性质等）需在主界面操作，仍要求关闭预览
    return `${criteriaBlocked}（请先关闭本预览，在下方对应区域补齐后再点操作栏的「继续填充」）`
  }
  if (samplingConclusion.value && !conclusionConfirmed.value) {
    return '已生成抽样结论建议：请先关闭本预览，在「错报推断与总体结论」区点「确认采用此结论」，再点操作栏的「继续填充」回到本页填入底稿'
  }
  return null
})

/** 确认填充后 emit */
async function handleConfirmFill() {
  if (confirming.value || isReadonly.value) return
  // 双保险：预览弹窗已按 confirmBlockedReason 前置 disabled，这里兜住其它调用路径。
  // 🔴 命中门控必须**先关闭预览弹窗** —— 它带遮罩，不关则提示指向的
  // 「错报推断与总体结论」区既看不到也点不到，那条提示就是死信。
  if (confirmBlockedReason.value) {
    previewVisible.value = false
    ElMessage.warning({
      message: confirmBlockedReason.value,
      duration: 6000,
      showClose: true,
    })
    return
  }
  // 合并进底稿归宿主的共享回填函数（追加按分录指纹去重；替换只动本阶段抽凭行，ADR-VK-07）
  confirming.value = true
  const result = await confirmFill().finally(() => { confirming.value = false })
  if (result.length > 0) {
    const methodology: SamplingFilledMethodology = {
      samplingMethod: config.value.samplingMethod,
      samplingInterval: samplingInterval.value ?? null,
      sampleSize: result.length,
      suggestedSampleSize: suggestedSampleSize.value ?? config.value.suggestedSampleSize ?? null,
      tolerableMisstatement: config.value.tolerableMisstatement ?? null,
      expectedMisstatement: config.value.expectedMisstatement ?? null,
      confidenceLevel: config.value.confidenceLevel ?? null,
      accountCodes: [...(config.value.accountCodes ?? [])],
      randomSeed: seedUsed.value != null ? String(seedUsed.value) : (config.value.randomSeed != null ? String(config.value.randomSeed) : null),
      // R6.2：批次号与抽样框版本 —— 归档件上最要紧的两个可追溯字段。
      // `confirmFill` 已在其内部消费 `cutoff-fill` 响应写入 filledBatchId，
      // 故此处（confirmFill 之后）取值已就绪。
      batchId: filledBatchId.value,
      datasetId: datasetId.value,
    }
    emit('filled', {
      samples: result,
      phase: projectPhase.value,
      fillMode: fillMode.value === 'replace' ? 'replace' : 'append',
      method: config.value.samplingMethod,
      methodology,
      batchId: filledBatchId.value,
    })
    // 检查合规性
    checkCompliance()
  }
}

// ─── 年审抽样口径（需求 7.1）：本底稿有预审工作时先弹窗选 a / b，取消则不抽 ──────────
const populationModeDialog = ref<FinalPopulationModePicker | null>(null)
async function runSampling(): Promise<void> {
  const mode = await chooseFinalPopulationMode(props.projectId, props.workpaperId, props.year, populationModeDialog.value)
  if (mode !== false) await triggerSampling({ finalPopulationMode: mode })
}

// ─── 撤销抽凭：宿主按批次删行（ADR-VK-08），年审阶段不撤销预审批次（需求 6.3）──────
const { handleUndo } = useEngineUndo({
  instance: engineInstance, historyList, projectPhase, undoLastExtraction, readonly: isReadonly,
  emitUndoRequest: payload => emit('undo-request', payload),
})

// ─── 版本对比 ─────────────────────────────────────────────────────────────────

const comparePanelVisible = ref(false)
const compareResult = ref<{ added: string[]; removed: string[]; retained: string[] }>({
  added: [],
  removed: [],
  retained: [],
})

/** 处理历史侧栏的对比请求 */
async function handleCompare(logIdA: string, logIdB: string) {
  const result = await compareVersions(logIdA, logIdB)
  compareResult.value = {
    added: result.added.map(v => v.voucherNo),
    removed: result.removed.map(v => v.voucherNo),
    retained: result.retained.map(v => v.voucherNo),
  }
  comparePanelVisible.value = true
}

/** 行内编辑：核查结果 */
function handleCheckResultChange(row: SampledVoucher, val: CheckResult) {
  const idx = sampledVouchers.value.indexOf(row)
  if (idx >= 0) updateField(idx, 'checkResult', val)
}

/** 行内编辑：异常标记 */
function handleAbnormalChange(row: SampledVoucher, val: boolean) {
  const idx = sampledVouchers.value.indexOf(row)
  if (idx >= 0) updateField(idx, 'abnormal', val)
}

/** 行内编辑：备注 */
function handleRemarkChange(row: SampledVoucher, val: string) {
  const idx = sampledVouchers.value.indexOf(row)
  if (idx >= 0) updateField(idx, 'remark', val)
}

// ─── 覆盖率 computed ──────────────────────────────────────────────────────────

const countCoverageDisplay = computed(() => {
  if (!coverageStats.value) return '—'
  return `${coverageStats.value.countCoverageRate}%`
})

const amountCoverageDisplay = computed(() => {
  if (!coverageStats.value) return '—'
  return `${coverageStats.value.amountCoverageRate}%`
})

// ─── 方法学增强：配置弹窗回调（R15/R16）──────────────────────────────────────

/** 依据置信度/可容忍/预期错报推导建议样本量（R15） */
function handleComputeSuggested() {
  const suggested = computeSuggestedSampleSize()
  if (suggested <= 0) {
    ElMessage.warning('请先填写置信度与可容忍错报（预期错报须小于可容忍错报）')
  }
}

/** 采用系统建议样本量（R15.3） */
function handleApplySuggested() {
  applySuggestedSampleSize()
}

/** 从重要性/B15 底稿带入可容忍错报（R16） */
async function handleLoadTolerable() {
  const value = await loadTolerableMisstatement()
  if (value == null) {
    ElMessage.info('未取得重要性数据，请手工录入可容忍错报')
  } else {
    ElMessage.success('已带入实际执行重要性作为可容忍错报')
  }
}

// ─── 方法学增强：MUS 抽样间隔展示 ─────────────────────────────────────────────

const isMusMethod = computed(() => config.value.samplingMethod === 'mus')
const samplingIntervalDisplay = computed(() => samplingInterval.value ?? null)

// ─── 方法学增强：总体完整性校验区（R19）─────────────────────────────────────

/** 账面金额手工录入（借+贷发生额合计口径） */
const bookAmountInput = ref<string>('')
/** 总体完整性可容忍差异比例（默认 5%） */
const reconcileThresholdPct = ref<number>(0.05)

const samplingPopulationAmount = computed(
  () => coverageStats.value?.populationAmount ?? '0',
)
const samplingPopulationCount = computed(
  () => coverageStats.value?.populationCount ?? 0,
)

/**
 * 核对结果（新模块 resolvePopulationReconcile）：
 * 手工优先 → 自动逐方向 → 旧响应单值回落 → null（未执行核对）。
 */
const populationReconcile = computed(() => {
  if (!coverageStats.value) return null
  return resolveReconcile({
    info: reconcileInfo.value,
    manualBook: bookAmountInput.value || null,
    populationAmount: samplingPopulationAmount.value,
    thresholdPct: reconcileThresholdPct.value,
  })
})

/** 是否可执行总体完整性核对（有核对结果） */
const reconcileAvailable = computed(
  () => populationReconcile.value != null,
)

/**
 * R5.1/5.2：总体完整性核对未通过 → 阻断结论确认。
 *
 * 尚未执行抽样（`coverageStats` 为空）时不判定 —— 那不是"核对失败"而是"还没开始"。
 */
const reconcileIssue = computed<string | null>(() => {
  if (!coverageStats.value) return null
  return describeReconcileIssue(
    populationReconcile.value,
    reconcileInfo.value,
    reconcileThresholdPct.value,
  )
})

/** 预置放行理由（核对不符时不给一致类理由——与系统证据矛盾，R3.4）。 */
const activeReconcilePresets = computed(() =>
  reconcilePresetsFor(populationReconcile.value),
)

/** 手工账面填了但识别不了（不参与比对，界面提示而不是按 0 比） */
const bookAmountInvalid = computed(
  () => bookAmountInput.value.trim() !== '' && parseAmountInput(bookAmountInput.value) == null,
)

// 把判定结果注入 composable 的统一门控链（composable 不去猜组件里的手工录入状态）
watch(reconcileIssue, val => setReconcileBlockedReason(val), { immediate: true })

// ─── 方法学增强：错报推断区（R18）────────────────────────────────────────────

/** 行内录入实际错报金额 → 即时重算推断 + 落库（R2.9） */
function handleActualMisstatementChange(row: SampledVoucher, val: string) {
  const idx = sampledVouchers.value.indexOf(row)
  if (idx >= 0) {
    recordActualMisstatement(idx, val)
    void persistEvaluation()
  }
}

// ─── R10：复核 section_id ─────────────────────────────────────────────────────
//
// 形如 `D2-sampling-config` / `D2-sampling-conclusion`。带底稿编码前缀是为了让复核记录
// 能定位到具体循环（平台 section_id 命名惯例），后端按同名 key 登记专属 prompt。
//
// 编码取 `effectiveWpCode`（prop 优先 → 回落 `WorkpaperRuntimeContext.wpCode`），与
// pushProjectedToA13 的 source_wp_code 同一真源。两处都取不到才退化为 `sampling-*`
// （不用科目码冒充底稿编码 —— 那会让复核记录的来源列不可信）。
//
// 改前缀不丢数据：实测全库 4 张含 `section_id` 的表里，`sampling-*` 记录数为 0
// （78 个宿主都没传 prop ⇒ 该前缀从未真正产生过带编码的 key）。

/**
 * R10.3 行可编辑判定：非只读态。引擎表里只有本次抽出的样本（都是项目当前阶段），
 * 「年审阶段预审行只读」在宿主的底稿行上做（shared/voucherCheckFill 的 rowClass / guardPersist）。
 */
function canEditRow(_row: SampledVoucher): boolean {
  return !isReadonly.value
}

const samplingSectionPrefix = computed(() =>
  effectiveWpCode.value ? `${effectiveWpCode.value}-` : '',
)
const samplingConfigSectionId = computed(() => `${samplingSectionPrefix.value}sampling-config`)
const samplingConclusionSectionId = computed(
  () => `${samplingSectionPrefix.value}sampling-conclusion`,
)

// ─── Wave 2：未检查样本处置 / 偏差性质（R3 / R4）──────────────────────────────

/** 偏差性质中文标签（运行时取自 C 类控制测试口径，非硬编码副本） */
const natureLabels = deviationNatureLabels()

/** 处置下拉：写入并即时重算推断（视同偏差会按 100% 污染率进推断） */
function handleUncheckedModeChange(row: SampledVoucher, mode: UncheckedDispositionMode | null) {
  setUncheckedDisposition(row.voucherNo, mode)
  void persistEvaluation()
}

/** 替代程序说明 */
function handleUncheckedNoteChange(row: SampledVoucher, note: string) {
  const mode = uncheckedDisposition.value[row.voucherNo]?.mode
  if (!mode) return
  setUncheckedDisposition(row.voucherNo, mode, note)
  void persistEvaluation()
}

/** 偏差性质 */
function handleDeviationNatureChange(row: SampledVoucher, nature: DeviationNature | null) {
  setDeviationAnnotation(row.voucherNo, { nature })
  void persistEvaluation()
}

/** 偏差原因 / 影响评估 */
function handleDeviationTextChange(
  row: SampledVoucher,
  field: 'cause' | 'impact',
  value: string,
) {
  setDeviationAnnotation(row.voucherNo, { [field]: value })
  void persistEvaluation()
}

/** 手动触发错报推断（若尚未自动计算） */
function handleInferMisstatement() {
  const { conclusion } = inferMisstatement()
  // R3：未检查样本不再只是"提示未纳入推断"，而是要求逐笔选择准则处置
  const pending = uncheckedResolution.value.pending.length
  if (pending > 0) {
    ElMessage.warning(
      `有 ${pending} 笔未检查样本尚未选择处置方式：按 CAS 1314 须逐笔选择「视同偏差」或「已实施替代程序」`,
    )
  }
  if (!conclusion) {
    ElMessage.warning('请先在抽样参数中填写可容忍错报')
  }
  // R2.9：推断结果必须落库，否则关弹窗即丢（destroy-on-close）
  void persistEvaluation()
}

// R2.7：打开引擎时若本会话尚未抽样，回读最近一条未撤销批次的评价并还原推断区。
// 失败静默降级（回读是增强，不阻塞打开）；有当前批次样本时不覆盖。
onMounted(() => {
  void loadLatestEvaluation()
})

// ─── 推断错报记入 A13（R3）──────────────────────────────────────────────────

/**
 * 本会话是否执行过抽样（R2.7 回读态的判据）。
 *
 * 回读既有批次评价时 `misstatementResult` 有值而 `sampledVouchers` 为空 ——
 * 此时「重新推断」会拿 0 笔样本重算把回读结果抹掉，「记入 A13」的描述里
 * `样本量:0 随机种子:-`（`buildProjectedMisstatementDescription` 取的是会话内
 * 样本数与本次 seed）＝ 写错留痕。故这两个动作要求会话内确有样本。
 */
const hasSessionSamples = computed(() => sampledVouchers.value.length > 0)

/** 可否推送：会话内有样本 且 结论已确认 且 推断错报 > 0（R3.5） */
const canPushProjected = computed(() => {
  if (isReadonly.value) return false
  if (!misstatementResult.value) return false
  if (!hasSessionSamples.value) return false
  if (!conclusionConfirmed.value) return false
  return Number(misstatementResult.value.projected) > 0
})

/** 不可推送时的原因（tooltip 明示，避免"按钮灰着不知为何"） */
const pushProjectedDisabledReason = computed(() => {
  if (isReadonly.value) return '底稿只读，不能记入错报汇总'
  if (!misstatementResult.value) return '尚未推断错报：请先录入样本实际错报并执行推断'
  if (!hasSessionSamples.value) {
    return '当前数字读自上一批次评价，本会话未执行抽样：如需记入错报汇总请先「自动抽凭」取回样本（否则留痕里的样本量与随机种子会与实际批次不符）'
  }
  if (!conclusionConfirmed.value) return '请先确认抽样结论（未确认的结论不得进入错报汇总）'
  if (!(Number(misstatementResult.value.projected) > 0)) return '推断错报为 0，无需记入'
  return ''
})

/** 「重新推断」不可用原因（同上：0 笔样本重算会抹掉回读结果） */
const reInferDisabledReason = computed(() =>
  hasSessionSamples.value
    ? ''
    : '当前数字读自上一批次评价，本会话未执行抽样：重新推断会按 0 笔样本重算并覆盖该结果，请先「自动抽凭」',
)

async function handlePushProjected() {
  await pushProjectedToA13()
}

/** 评价来源批次标注（R2.7）：区分"上一批次的结论"与"刚算出来的结论" */
const evaluationSourceHint = computed(() => {
  const b = loadedFromBatch.value
  if (!b || !b.evaluatedAt) return ''
  const batch = b.batchId ? b.batchId.slice(0, 8) : '—'
  return `读自批次 ${batch}（${b.evaluatedAt.slice(0, 19).replace('T', ' ')} 评价）`
})

// 结论人工确认标识（R18.7：确认前不定稿）已收进 useVoucherSampling 作单一真源 ——
// 回读既有批次评价时须还原该状态，组件级 ref 随 destroy-on-close 消失。
// 「结论变化 ⇒ 确认失效」的 watch 也随之移入 composable（带一次性抑制，供回读使用）。
function handleConfirmConclusion() {
  confirmConclusion()
  // 确认动作本身即是审计判断，须落库（否则重开弹窗又要再确认一遍）
  void persistEvaluation()
  ElMessage.success('已确认抽样结论')
}

// ─── 抽样计划与结论备忘导出（R21）────────────────────────────────────────────

/** 导出 Sampling_Memo：以当前抽样批次实际数据生成备忘并下载（R21.1/21.2） */
function handleExportMemo() {
  if (!coverageStats.value && sampledVouchers.value.length === 0) {
    ElMessage.warning('尚无抽样批次，请先执行抽凭后再导出备忘')
    return
  }
  const memo = buildSamplingMemo({
    config: config.value,
    coverageStats: coverageStats.value,
    samplingInterval: samplingInterval.value,
    suggestedSampleSize: suggestedSampleSize.value,
    misstatementResult: misstatementResult.value,
    samplingConclusion: samplingConclusion.value,
    seedUsed: seedUsed.value,
    sampleCount: sampledVouchers.value.length,
    // R14.2 归档留痕：方法学算法版本（后端权威快照）+ 批次号。
    // 🔴 batchId 不能读 `methodologySnapshot.batch_id` —— 后端
    // `build_methodology_snapshot` 是纯方法学函数（抽样时批次还不存在），其快照里
    // 压根没有该键 → 恒 null。真源是 `cutoff-fill` 回报的 `filledBatchId`；
    // 重开底稿后（未重新回填）回落到评价回读拿到的 `loadedFromBatch.batchId`。
    algoVersion: methodologySnapshot.value?.algo_version ?? null,
    batchId: filledBatchId.value ?? loadedFromBatch.value?.batchId ?? null,
  })
  const stamp = new Date().toISOString().slice(0, 10)
  const account = config.value.accountCodes[0] ?? '抽样'
  const blob = new Blob([memo], { type: 'text/markdown;charset=utf-8' })
  saveBlobAsFile(blob, `抽样备忘_${account}_${stamp}.md`)
  ElMessage.success('已导出抽样计划与结论备忘')
}

// ─── 方法学增强：重抽治理（R22）──────────────────────────────────────────────

/** 重抽：必须录入原因（R22.1）→ 保留历史批次（R22.3）→ 新种子（R22.2） */
async function handleResample() {
  try {
    const { value } = await ElMessageBox.prompt(
      '重抽将保留此前的历史批次并生成新的随机种子。请填写重抽原因：',
      '重抽凭证',
      {
        confirmButtonText: '确认重抽',
        cancelButtonText: '取消',
        inputPlaceholder: '如：样本代表性不足 / 补充特定项目',
        inputValidator: (v: string) => (v && v.trim() ? true : '重抽原因不能为空'),
      },
    )
    conclusionConfirmed.value = false
    await resample(value)
  } catch {
    // 用户取消，无操作
  }
}
</script>

<template>
  <div class="gt-voucher-sampling-engine">
    <el-alert
      v-if="props.configHint"
      type="info"
      :closable="false"
      show-icon
      :title="props.configHint"
      style="margin-bottom: 12px"
    />
    <!-- ═══ 覆盖率统计卡片 ═══ -->
    <div class="coverage-stats-bar">
      <div class="stat-card">
        <span class="stat-label">笔数覆盖率</span>
        <span class="stat-value">{{ countCoverageDisplay }}</span>
      </div>
      <div class="stat-card">
        <span class="stat-label">金额覆盖率</span>
        <span class="stat-value">{{ amountCoverageDisplay }}</span>
      </div>
      <div class="stat-card" v-if="coverageStats">
        <span class="stat-label">样本/总体</span>
        <span class="stat-value">{{ coverageStats.sampleCount }} / {{ coverageStats.populationCount }}</span>
      </div>
      <!-- MUS 抽样间隔展示（R17.1） -->
      <div class="stat-card" v-if="isMusMethod && samplingIntervalDisplay">
        <span class="stat-label">抽样间隔（MUS）</span>
        <span class="stat-value stat-value--interval">{{ samplingIntervalDisplay }} 元</span>
      </div>
    </div>

    <!-- ═══ 总体完整性校验区（R19）═══ -->
    <el-card
      v-if="coverageStats"
      shadow="never"
      class="reconcile-card"
    >
      <template #header>
        <div class="reconcile-header">
          <span class="reconcile-title">总体完整性校验</span>
          <span class="reconcile-sub">将序时账（所选科目·全年）与科目余额表按借、贷方发生额核对，确认从完整总体中抽样</span>
          <!-- R10：抽样配置与总体界定的复核入口（总体是否完整、抽样框版本是否适用） -->
          <GtReviewTrigger :section-id="samplingConfigSectionId" label="💬 复核" />
        </div>
      </template>
      <div class="reconcile-body">
        <div class="reconcile-item">
          <span class="reconcile-label">抽样总体金额</span>
          <span class="reconcile-value">{{ samplingPopulationAmount }} 元</span>
        </div>
        <div class="reconcile-item">
          <span class="reconcile-label">抽样总体笔数</span>
          <span class="reconcile-value">{{ samplingPopulationCount }} 笔</span>
        </div>
        <div class="reconcile-item" v-if="reconcileInfo?.ledgerDebit != null">
          <span class="reconcile-label">序时账发生额（所选科目·全年）</span>
          <span class="reconcile-value">{{ formatMovementPair(reconcileInfo.ledgerDebit, reconcileInfo.ledgerCredit) }}</span>
        </div>
        <div class="reconcile-item" v-if="reconcileInfo?.available && reconcileInfo.bookDebit != null">
          <span class="reconcile-label">{{ reconcileBasisLabel(reconcileInfo.basis) }}</span>
          <span class="reconcile-value">
            {{ formatMovementPair(reconcileInfo.bookDebit, reconcileInfo.bookCredit) }}
            <el-tag
              :type="reconcileInfo.mappingUsed ? 'success' : 'info'"
              size="small"
              effect="plain"
              style="margin-left: 8px"
            >
              {{ reconcileInfo.mappingUsed ? '已通过科目映射' : '直接匹配（未使用映射）' }}
            </el-tag>
          </span>
        </div>
        <div class="reconcile-item">
          <span class="reconcile-label">手工录入账面（借+贷发生额合计）</span>
          <el-input
            v-model="bookAmountInput"
            :disabled="isReadonly"
            size="small"
            :placeholder="reconcileInfo?.available ? '留空即用上方科目余额表核对' : '未取到余额表，可手工录入核对'"
            style="width: 220px"
          >
            <template #suffix>元</template>
          </el-input>
          <span v-if="bookAmountInvalid" class="reconcile-input-error">金额格式无法识别，未参与核对</span>
        </div>
        <div class="reconcile-item">
          <span class="reconcile-label">可容忍差异</span>
          <el-select
            v-model="reconcileThresholdPct"
            :disabled="isReadonly"
            size="small"
            style="width: 100px"
          >
            <el-option :value="0.01" label="1%" />
            <el-option :value="0.03" label="3%" />
            <el-option :value="0.05" label="5%" />
            <el-option :value="0.10" label="10%" />
          </el-select>
        </div>
        <div class="reconcile-item" v-if="populationReconcile">
          <span class="reconcile-label">核对结果</span>
          <span v-for="d in populationReconcile.directions" :key="d.label" class="reconcile-value" style="margin-right: 16px">
            {{ d.label }}：差异 {{ d.diff }} 元
            <el-tag :type="d.withinThreshold ? 'success' : 'warning'" size="small" effect="plain" style="margin-left: 4px">
              {{ d.withinThreshold ? '一致' : '不符' }}
            </el-tag>
          </span>
        </div>
      </div>
      <el-alert
        v-if="!reconcileAvailable"
        type="info"
        :closable="false"
        show-icon
        :title="`未执行总体完整性核对：${reconcileInfo?.unavailableReason || '未取到科目余额表'}。可在上方手工录入账面借+贷发生额合计后核对`"
        style="margin-top: 8px"
      />
      <el-alert
        v-else-if="populationReconcile && !populationReconcile.withinThreshold"
        type="warning"
        :closable="false"
        show-icon
        title="总体可能不完整，抽样结论受限：序时账与账面发生额差异超过可容忍阈值，请核实序时账是否完整导入"
        style="margin-top: 8px"
      />

      <!-- R5.3：核对未通过时的理由放行入口。
           硬阻断会让合法例外（确无独立明细表可核对）无法推进；填写不少于 10 字的说明后
           可继续确认结论，理由与操作人、时间随评价留痕并进入归档件。 -->
      <div v-if="reconcileIssue" class="reconcile-override">
        <div class="reconcile-override-head">
          <el-tag type="danger" size="small" effect="dark">结论确认已阻断</el-tag>
          <span class="reconcile-override-text">{{ reconcileIssue }}</span>
        </div>
        <el-input
          v-model="reconcileOverrideReason"
          :disabled="isReadonly"
          type="textarea"
          :autosize="{ minRows: 2 }"
          maxlength="500"
          show-word-limit
          placeholder="如确有正当理由（例如该科目无独立明细表、已与总账另行核对一致），请说明不少于 10 字后继续；该说明将随抽样评价留痕"
        />
        <!-- 预置理由快捷填入 -->
        <div v-if="!reconcileOverrideReason.trim() && activeReconcilePresets.length > 0" class="reconcile-presets">
          <el-button v-for="preset in activeReconcilePresets" :key="preset" size="small" text type="primary" @click="reconcileOverrideReason = preset">
            {{ preset }}
          </el-button>
        </div>
        <div class="reconcile-override-foot">
          <el-tag
            :type="reconcileOverrideReason.trim().length >= 10 ? 'success' : 'info'"
            size="small"
            effect="plain"
          >
            {{
              reconcileOverrideReason.trim().length >= 10
                ? '已填写放行理由，可继续确认结论'
                : `还需 ${10 - reconcileOverrideReason.trim().length} 字`
            }}
          </el-tag>
        </div>
      </div>
    </el-card>

    <!-- ═══ 当前审计阶段（项目设置里改，需求 6.2）═══ -->
    <div class="audit-phase-bar" data-testid="sampling-audit-phase">当前阶段：{{ auditPhaseText }}</div>

    <!-- ═══ CAS 1314 合规警告区 ═══ -->
    <div v-if="complianceWarnings.length > 0" class="compliance-warnings">
      <el-alert
        v-for="(warn, idx) in complianceWarnings"
        :key="idx"
        :title="warn.message"
        :type="warn.level === 'warning' ? 'warning' : 'info'"
        :closable="false"
        show-icon
        class="compliance-alert"
      />
    </div>

    <!-- ═══ 操作栏 ═══ -->
    <div class="action-bar">
      <el-button type="primary" size="small" :loading="loading" :disabled="isReadonly" @click="handleOpenConfig">
        自动抽凭
      </el-button>
      <el-button size="small" @click="handleShowHistory">
        抽凭历史
      </el-button>
      <el-button size="small" @click="handleBatchMarkChecked">
        批量标记已核查
      </el-button>

      <!-- 批量核查结果 -->
      <div v-if="sampledVouchers.length > 0" class="batch-fill-group">
        <el-select v-model="batchCheckResult" size="small" placeholder="批量核查" clearable style="width: 90px">
          <el-option v-for="opt in checkResultOptions.filter(o => o.value)" :key="opt.value" :value="opt.value" :label="opt.label" />
        </el-select>
        <!-- applyBatchCheckResult 另被表头 @change(val) 调用；按钮必须显式零参数调用，
             否则 Vue 会把 PointerEvent 当 overrideVal 传入，核查结果写成 [object PointerEvent] -->
        <el-button size="small" type="success" plain :disabled="!batchCheckResult" @click="() => applyBatchCheckResult()">
          填入
        </el-button>
      </div>

      <!-- 批量选取原因 -->
      <div v-if="sampledVouchers.length > 0" class="batch-fill-group">
        <el-radio-group v-model="batchReasonMode" size="small">
          <el-radio-button value="preset">预设</el-radio-button>
          <el-radio-button value="custom">自定义</el-radio-button>
        </el-radio-group>
        <el-select v-if="batchReasonMode === 'preset'" v-model="batchReasonPreset" size="small" placeholder="选择原因" clearable style="width: 110px">
          <el-option v-for="opt in REASON_PRESETS" :key="opt.value" :value="opt.value" :label="opt.label" />
        </el-select>
        <el-input v-else v-model="batchReasonCustom" size="small" placeholder="输入原因" clearable style="width: 110px" />
        <el-button size="small" type="success" plain @click="applyBatchReason">
          填入
        </el-button>
      </div>

      <!-- 覆盖开关 -->
      <el-checkbox v-if="sampledVouchers.length > 0" v-model="batchOverwrite" size="small" class="batch-overwrite-cb">
        覆盖已有
      </el-checkbox>
      <!--
        重开预览：本会话已抽出样本但预览被关闭时提供回填通路。
        🔴 没有这个入口，用户一旦关掉预览（或被结论确认门禁挡回来）就只能「重抽」，
        而重抽会换随机种子与样本集合、打断本批次留痕（2026-08-04 实测）。
      -->
      <el-button
        v-if="sampledVouchers.length > 0 && !previewVisible"
        size="small"
        type="success"
        plain
        data-testid="reopen-sampling-preview"
        @click="handleReopenPreview"
      >
        继续填充（{{ sampledVouchers.length }} 笔待回填）
      </el-button>
      <el-button
        size="small"
        type="warning"
        plain
        :disabled="sampledVouchers.length === 0"
        @click="handleResample"
      >
        重抽
      </el-button>
      <el-button
        size="small"
        plain
        :disabled="!coverageStats && sampledVouchers.length === 0"
        @click="handleExportMemo"
      >
        导出抽样备忘
      </el-button>
    </div>

    <!-- ═══ 主体表格 ═══ -->
    <el-table
      v-if="!(hideIdleTable && sampledVouchers.length === 0)"
      :data="sampledVouchers"
      :row-class-name="getRowClassName"
      border
      stripe
      size="small"
      class="sampling-table"
      empty-text='暂无抽凭数据，请点击「自动抽凭」开始'
    >
      <el-table-column prop="voucherNo" label="凭证号" min-width="100" show-overflow-tooltip />
      <el-table-column prop="voucherDate" label="日期" min-width="100" show-overflow-tooltip />
      <el-table-column prop="summary" label="摘要" min-width="160" show-overflow-tooltip />
      <el-table-column label="借方" min-width="110" align="right">
        <template #default="{ row }">
          <GtAmountCell :value="row.debitAmount" />
        </template>
      </el-table-column>
      <el-table-column label="贷方" min-width="110" align="right">
        <template #default="{ row }">
          <GtAmountCell :value="row.creditAmount" />
        </template>
      </el-table-column>
      <el-table-column prop="accountCode" label="科目" min-width="90" show-overflow-tooltip />
      <el-table-column prop="voucherType" label="凭证类型" min-width="80" align="center" />
      <!-- 高值必选标识（MUS，R17.4） -->
      <el-table-column label="高值" min-width="80" align="center">
        <template #default="{ row }">
          <el-tag v-if="row.isHighValue" size="small" type="danger" effect="plain">
            高值必选
          </el-tag>
          <span v-else>—</span>
        </template>
      </el-table-column>
      <!-- 核查结果（inline select + 列头批量下拉） -->
      <el-table-column label="核查结果" min-width="100" align="center">
        <template #header>
          <el-select
            :model-value="''"
            size="small"
            placeholder="核查结果"
            style="width: 85px"
            @change="(val: CheckResult) => { if (val) applyBatchCheckResult(val) }"
          >
            <el-option label="核查结果" value="" disabled />
            <el-option v-for="opt in checkResultOptions.filter(o => o.value)" :key="opt.value" :label="`全部→${opt.label}`" :value="opt.value" />
          </el-select>
        </template>
        <template #default="{ row }">
          <el-select
            :model-value="row.checkResult"
            size="small"
            :disabled="!canEditRow(row)"
            placeholder="—"
            @change="(val: CheckResult) => handleCheckResultChange(row, val)"
          >
            <el-option
              v-for="opt in checkResultOptions"
              :key="opt.value"
              :label="opt.label"
              :value="opt.value"
            />
          </el-select>
        </template>
      </el-table-column>
      <!-- 异常（inline switch） -->
      <el-table-column label="异常" min-width="70" align="center">
        <template #default="{ row }">
          <el-switch
            :model-value="row.abnormal"
            size="small"
            :disabled="!canEditRow(row)"
            @change="(val: string | number | boolean) => handleAbnormalChange(row, val === true)"
          />
        </template>
      </el-table-column>
      <!-- 实际错报（inline input，R18.1） -->
      <el-table-column label="实际错报(元)" min-width="120" align="right">
        <template #default="{ row }">
          <WpCommitInput
            :model-value="row.actualMisstatement"
            size="small"
            :disabled="!canEditRow(row)"
            placeholder="0"
            @change="(val: string) => handleActualMisstatementChange(row, val)"
          />
        </template>
      </el-table-column>
      <!-- R3：未检查样本处置（CAS 1314 二选一）。只对 checkResult 为空的行显示 —— 
           已检查样本没有"无法实施程序"这回事。 -->
      <el-table-column label="未检查处置" min-width="220">
        <template #default="{ row }">
          <div v-if="isUnchecked(row)" class="disposition-cell">
            <el-select
              :model-value="uncheckedDisposition[row.voucherNo]?.mode ?? null"
              size="small"
              clearable
              placeholder="须选择处置方式"
              :disabled="!canEditRow(row)"
              style="width: 100%"
              @change="(val: UncheckedDispositionMode | null) => handleUncheckedModeChange(row, val)"
            >
              <el-option
                v-for="mode in UNCHECKED_DISPOSITION_MODES"
                :key="mode"
                :value="mode"
                :label="UNCHECKED_DISPOSITION_LABELS[mode]"
              >
                <el-tooltip :content="UNCHECKED_DISPOSITION_HINTS[mode]" placement="right">
                  <span>{{ UNCHECKED_DISPOSITION_LABELS[mode] }}</span>
                </el-tooltip>
              </el-option>
            </el-select>
            <WpCommitInput
              v-if="uncheckedDisposition[row.voucherNo]?.mode === 'alternative_performed'"
              :model-value="uncheckedDisposition[row.voucherNo]?.note ?? ''"
              size="small"
              :disabled="!canEditRow(row)"
              placeholder="替代程序说明（必填）"
              @change="(val: string) => handleUncheckedNoteChange(row, val)"
            />
          </div>
          <span v-else class="strata-muted">—</span>
        </template>
      </el-table-column>

      <!-- R4：偏差性质与原因。只对偏差行（N / 异常）显示。 -->
      <el-table-column label="偏差性质与原因" min-width="260">
        <template #default="{ row }">
          <div v-if="isDeviation(row)" class="disposition-cell">
            <el-select
              :model-value="deviationAnnotations[row.voucherNo]?.nature ?? null"
              size="small"
              clearable
              placeholder="须标注偏差性质"
              :disabled="!canEditRow(row)"
              style="width: 100%"
              @change="(val: DeviationNature | null) => handleDeviationNatureChange(row, val)"
            >
              <el-option
                v-for="nature in DEVIATION_NATURES"
                :key="nature"
                :value="nature"
                :label="natureLabels[nature]"
              />
            </el-select>
            <template
              v-if="
                deviationAnnotations[row.voucherNo]?.nature === 'systematic' ||
                deviationAnnotations[row.voucherNo]?.nature === 'human'
              "
            >
              <WpCommitInput
                :model-value="deviationAnnotations[row.voucherNo]?.cause ?? ''"
                size="small"
                :disabled="!canEditRow(row)"
                placeholder="偏差原因（必填）"
                @change="(val: string) => handleDeviationTextChange(row, 'cause', val)"
              />
              <WpCommitInput
                :model-value="deviationAnnotations[row.voucherNo]?.impact ?? ''"
                size="small"
                :disabled="!canEditRow(row)"
                placeholder="对审计程序目的的影响评估（必填）"
                @change="(val: string) => handleDeviationTextChange(row, 'impact', val)"
              />
            </template>
          </div>
          <span v-else class="strata-muted">—</span>
        </template>
      </el-table-column>

      <!-- 备注（inline input） -->
      <el-table-column label="备注" min-width="140">
        <template #default="{ row }">
          <WpCommitInput
            :model-value="row.remark"
            size="small"
            :disabled="!canEditRow(row)"
            placeholder="备注"
            @change="(val: string) => handleRemarkChange(row, val)"
          />
        </template>
      </el-table-column>
    </el-table>

    <!-- ═══ 错报推断与总体结论区（R18）═══
         🔴 渲染门控必须含 `misstatementResult`：R2.7 回读既有批次评价时会话内没有
         样本，只按 `sampledVouchers.length > 0` 会把回读结果整块藏起来 ——
         「打开底稿就能看到上一批次的推断错报与结论」这条用户故事因此不成立
         （状态还原了但用户看不见 = dead output）。 -->
    <el-card
      v-if="sampledVouchers.length > 0 || misstatementResult"
      shadow="never"
      class="misstatement-card"
    >
      <template #header>
        <div class="misstatement-header">
          <span class="misstatement-title">错报推断与总体结论</span>
          <el-tag v-if="evaluationSourceHint" size="small" type="info">
            {{ evaluationSourceHint }}
          </el-tag>
          <el-tooltip
            :disabled="!reInferDisabledReason"
            :content="reInferDisabledReason"
            placement="top"
          >
            <span>
              <el-button
                size="small"
                type="primary"
                plain
                :disabled="isReadonly || !hasSessionSamples"
                @click="handleInferMisstatement"
              >
                重新推断
              </el-button>
            </span>
          </el-tooltip>
          <!-- R10：结论区复核入口。抽样是审计判断最集中的环节（总体界定、样本量、
               种子、未检查样本处置、结论采纳），改造前引擎零 GtReviewTrigger。 -->
          <GtReviewTrigger :section-id="samplingConclusionSectionId" label="💬 复核" />
        </div>
      </template>

      <div v-if="misstatementResult" class="misstatement-body">
        <div class="misstatement-grid">
          <div class="ms-item">
            <span class="ms-label">推断错报</span>
            <span class="ms-value">{{ misstatementResult.projected }} 元</span>
          </div>
          <div class="ms-item">
            <span class="ms-label">高值层已知错报</span>
            <span class="ms-value">{{ misstatementResult.knownHighValue }} 元</span>
          </div>
          <div class="ms-item">
            <span class="ms-label">基本准备</span>
            <span class="ms-value">{{ misstatementResult.basicPrecision }} 元</span>
          </div>
          <div class="ms-item">
            <span class="ms-label">增量准备</span>
            <span class="ms-value">{{ misstatementResult.incrementalAllowance }} 元</span>
          </div>
          <div class="ms-item ms-item--emphasis">
            <span class="ms-label">错报上限 (UML)</span>
            <span class="ms-value ms-value--uml">{{ misstatementResult.upperLimit }} 元</span>
          </div>
        </div>

        <!-- ═══ 分层层内评价明细（R6.4/6.7）═══
             各层抽样比例不同，合并做比率估计会把抽得密的层的错报率摊到整个总体。
             新旧口径并列展示，差异非零时提示复核。 -->
        <div v-if="stratifiedDetail" class="strata-panel">
          <div class="strata-head">
            <span class="strata-title">分层层内评价</span>
            <el-tag size="small" type="warning" effect="plain">
              层内外推 {{ stratifiedDetail.projected }} 元
            </el-tag>
            <el-tag size="small" type="info" effect="plain">
              合并口径 {{ stratifiedDetail.legacy.projected }} 元
            </el-tag>
            <el-tag
              v-if="stratifiedDetail.projected !== stratifiedDetail.legacy.projected"
              size="small"
              type="danger"
              effect="plain"
            >
              两口径存在差异，请复核推断过程
            </el-tag>
          </div>
          <el-alert
            v-if="stratifiedDetail.unclassifiedCount > 0"
            type="warning"
            :closable="false"
            show-icon
            :title="`有 ${stratifiedDetail.unclassifiedCount} 笔样本金额不落入任何声明的层区间，已单独归入「未归层」并单独外推，请核实分层配置是否覆盖全部总体`"
            style="margin-bottom: 8px"
          />
          <el-alert
            v-if="stratifiedDetail.unsampledStrataCount > 0"
            type="warning"
            :closable="false"
            show-icon
            :title="`有 ${stratifiedDetail.unsampledStrataCount} 个层有总体金额但未抽到样本，该层不参与外推（属覆盖缺口，请考虑补充抽样）`"
            style="margin-bottom: 8px"
          />
          <el-alert
            v-if="stratifiedFallback"
            type="error"
            :closable="false"
            show-icon
            title="层内评价计算异常，已回退合并口径（数字按合并比率估计，请报告技术支持）"
            style="margin-bottom: 8px"
          />
          <el-table :data="stratifiedDetail.strataDetail" size="small" border>
            <el-table-column prop="label" label="层次" width="90" />
            <el-table-column label="金额区间" min-width="150">
              <template #default="{ row }">
                <span v-if="row.index === -1" class="strata-muted">未落入声明区间</span>
                <span v-else>{{ row.lowerBound }} ~ {{ row.upperBound }}</span>
              </template>
            </el-table-column>
            <el-table-column prop="populationAmount" label="层总体金额" align="right" min-width="130" />
            <el-table-column prop="sampleCount" label="样本笔数" align="right" width="90" />
            <el-table-column prop="sampleAmount" label="样本金额" align="right" min-width="120" />
            <el-table-column prop="sampleError" label="样本错报" align="right" min-width="110" />
            <el-table-column prop="projected" label="该层外推额" align="right" min-width="120" />
            <el-table-column label="状态" width="110">
              <template #default="{ row }">
                <el-tag v-if="row.unsampled" size="small" type="danger" effect="plain">
                  未抽样
                </el-tag>
                <el-tag v-else-if="row.index === -1" size="small" type="warning" effect="plain">
                  未归层
                </el-tag>
                <span v-else class="strata-muted">—</span>
              </template>
            </el-table-column>
          </el-table>
        </div>

        <!-- 结论确认门控提示（R3.4/R4.3/R5.1~5.3 统一出口） -->
        <el-alert
          v-if="conclusionBlockedReason"
          type="error"
          :closable="false"
          show-icon
          :title="conclusionBlockedReason"
          class="conclusion-alert"
        />

        <!-- 存在系统性或人为偏差时的准则提示（R4.2） -->
        <el-alert
          v-if="deviationResolution.hasNonProjectable"
          type="warning"
          :closable="false"
          show-icon
          :title="NO_SIMPLE_PROJECTION_HINT"
          class="conclusion-alert"
        />

        <!-- 结论建议（人工确认前不定稿，R18.7） -->
        <el-alert
          v-if="samplingConclusion"
          :type="samplingConclusion.accepted ? 'success' : 'error'"
          :closable="false"
          show-icon
          :title="samplingConclusion.message"
          class="conclusion-alert"
        />
        <div v-if="samplingConclusion" class="conclusion-confirm-bar">
          <el-tag v-if="conclusionConfirmed" type="success" effect="dark">已人工确认</el-tag>
          <!-- 门控一律「前置 disabled + tooltip」：命中时按钮不可点且鼠标悬停即知原因，
               而不是点下去才弹一条可能被遮挡的提示（平台已登记的死信铁律）。 -->
          <el-tooltip
            v-else
            :disabled="!conclusionBlockedReason"
            :content="conclusionBlockedReason ?? ''"
            placement="top"
          >
            <span>
              <el-button
                size="small"
                type="primary"
                :disabled="isReadonly || !!conclusionBlockedReason"
                @click="handleConfirmConclusion"
              >
                确认采用此结论
              </el-button>
            </span>
          </el-tooltip>
          <span class="conclusion-hint">结论建议由系统计算，需经审计师确认后方可作为最终结论</span>
        </div>

        <!-- 全年合并评价（需求 7.5）：卡片显示的是带年审口径的年审批次时出现，数字与结论取后端 -->
        <CombinedPhaseEvaluation
          :project-id="props.projectId" :workpaper-id="props.workpaperId" :log-id="loadedFromBatch?.logId ?? null"
          :refresh-key="`${filledBatchId ?? ''}|${loadedFromBatch?.evaluatedAt ?? ''}`"
          :enabled="projectPhase !== 'preliminary' && !!(loadedFromBatch || filledBatchId)"
        />

        <!-- 推断错报记入未更正错报汇总（R3.5~3.8）：CAS 1251 要求推断错报与
             事实错报一并汇总后与重要性比较，这是形成审计意见的必要步骤 -->
        <div class="a13-push-bar">
          <el-tooltip
            :disabled="canPushProjected"
            :content="pushProjectedDisabledReason"
            placement="top"
          >
            <span>
              <el-button
                size="small"
                type="danger"
                plain
                :disabled="!canPushProjected"
                @click="handlePushProjected"
              >
                记入未更正错报汇总（推断错报）
              </el-button>
            </span>
          </el-tooltip>
          <el-tag v-if="a13PushedAt" size="small" type="info">
            已于 {{ a13PushedAt.slice(0, 19).replace('T', ' ') }} 记入
          </el-tag>
          <span class="conclusion-hint">
            仅推送推断错报（{{ misstatementResult.projected }} 元）；高值层已知错报按事实错报单独记入
          </span>
        </div>
        <el-alert
          v-if="!samplingConclusion"
          type="info"
          :closable="false"
          show-icon
          title="请在抽样参数中填写可容忍错报，以便得出总体结论建议"
          class="conclusion-alert"
        />
      </div>
      <el-empty v-else description="录入样本实际错报后自动推断总体错报与结论" :image-size="60" />
    </el-card>

    <!-- ═══ 嵌入子组件（异步加载） ═══ -->
    <SamplingConfigDialog
      v-if="configDialogVisible"
      v-model:visible="configDialogVisible"
      :config="config"
      :config-errors="configErrors"
      :loading="loading"
      :suggested-sample-size="suggestedSampleSize"
      :tolerable-from-materiality="tolerableFromMateriality"
      @execute="runSampling"
      @compute-suggested="handleComputeSuggested"
      @apply-suggested="handleApplySuggested"
      @load-tolerable="handleLoadTolerable"
    />

    <SamplingPreviewDialog
      v-if="previewVisible"
      v-model:visible="previewVisible"
      :vouchers="sampledVouchers"
      :coverage-stats="coverageStats"
      :fill-mode="fillMode"
      :selected-count="selectedCount"
      :selected-debit-total="selectedDebitTotal"
      :selected-credit-total="selectedCreditTotal"
      :phase="projectPhase"
      :confirm-blocked-reason="confirmBlockedReason"
      :reconcile-issue="reconcileIssue"
      :reconcile-override-reason="reconcileOverrideReason"
      :reconcile-presets="activeReconcilePresets"
      :readonly="isReadonly" :confirming="confirming"
      @update:reconcile-override-reason="(v: string) => reconcileOverrideReason = v"
      @update:fill-mode="(v: FillMode) => fillMode = v"
      @confirm="handleConfirmFill"
      @toggle-select-all="toggleSelectAll"
    />

    <SamplingHistoryDrawer
      v-if="historyVisible"
      v-model:visible="historyVisible"
      :history-list="historyList"
      @undo="handleUndo"
      @compare="handleCompare"
    />

    <SamplingComparePanel
      v-if="comparePanelVisible"
      v-model:visible="comparePanelVisible"
      :compare-result="compareResult"
    />

    <FinalPopulationModeDialog ref="populationModeDialog" />
  </div>
</template>

<style scoped>
.gt-voucher-sampling-engine {
  padding: 12px 0;
}

/* ── 覆盖率统计卡片 ── */
.coverage-stats-bar {
  display: flex;
  gap: 16px;
  margin-bottom: 12px;
}

.stat-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  background: var(--el-fill-color-light, #f5f7fa);
  border-radius: 6px;
  padding: 10px 20px;
  min-width: 120px;
}

.stat-label {
  font-size: 12px;
  color: var(--el-text-color-secondary, #909399);
  margin-bottom: 4px;
}

.stat-value {
  font-size: 18px;
  font-weight: 600;
  color: var(--el-color-primary, #409eff);
}

.stat-value--interval {
  color: var(--el-color-warning, #e6a23c);
  font-size: 15px;
}

/* ── Wave 2：完整性放行 / 分层明细 / 逐行处置 ── */
.reconcile-override {
  margin-top: 10px;
  padding: 10px 12px;
  border-left: 3px solid var(--el-color-danger);
  background: var(--el-color-danger-light-9);
  border-radius: 4px;
}

.reconcile-override-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
  flex-wrap: wrap;
}

.reconcile-override-text {
  font-size: 13px;
  color: var(--el-text-color-regular);
}

.reconcile-override-foot {
  margin-top: 6px;
}

.reconcile-input-error {
  font-size: 12px;
  color: var(--el-color-danger);
}

.reconcile-presets {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin-top: 6px;
}

.strata-panel {
  margin: 12px 0;
  padding: 10px 12px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 4px;
}

.strata-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
  flex-wrap: wrap;
}

.strata-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--el-text-color-primary);
}

.strata-muted {
  color: var(--el-text-color-placeholder);
  font-size: 12px;
}

.disposition-cell {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

/* ── 总体完整性校验区 ── */
.reconcile-card {
  margin-bottom: 12px;
}

.reconcile-header {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.reconcile-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--el-text-color-primary);
}

.reconcile-sub {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.reconcile-body {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 16px 24px;
}

.reconcile-item {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: var(--wp-font-size, 13px);
}

.reconcile-label {
  color: var(--el-text-color-secondary);
}

.reconcile-value {
  font-weight: 600;
  color: var(--el-text-color-primary);
}

/* ── 错报推断区 ── */
.misstatement-card {
  margin-top: 12px;
}

/* 推断错报记入 A13 操作条 */
.a13-push-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 8px;
}

.misstatement-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.misstatement-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--el-text-color-primary);
}

.misstatement-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 12px 24px;
  margin-bottom: 12px;
}

.ms-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 120px;
}

.ms-label {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.ms-value {
  font-size: 15px;
  font-weight: 600;
  color: var(--el-text-color-primary);
}

.ms-item--emphasis .ms-value--uml {
  color: var(--el-color-danger, #f56c6c);
  font-size: 17px;
}

.conclusion-alert {
  margin-top: 8px;
}

.conclusion-confirm-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 10px;
}

.conclusion-hint {
  font-size: 12px;
  color: var(--el-text-color-placeholder);
}

/* ── 当前审计阶段（原「全量 / 仅预审 / 仅年审」视图条已删） ── */
.audit-phase-bar {
  margin-bottom: 12px;
  font-size: var(--gt-font-size-sm);
  color: var(--gt-color-text-regular);
}

/* ── CAS 1314 合规警告 ── */
.compliance-warnings {
  margin-bottom: 12px;
}

.compliance-alert {
  margin-bottom: 6px;
}

.compliance-alert:last-child {
  margin-bottom: 0;
}

/* ── 操作栏 ── */
.action-bar {
  display: flex;
  gap: 8px;
  margin-bottom: 12px;
  flex-wrap: wrap;
  align-items: center;
}

.batch-fill-group {
  display: flex;
  align-items: center;
  gap: 4px;
  padding-left: 4px;
  border-left: 1px solid var(--el-border-color-lighter);
}

/* ── 主体表格 ── */
.sampling-table {
  font-size: var(--wp-font-size, 13px);
}

.sampling-table :deep(.el-table__row) {
  font-size: var(--wp-font-size, 13px);
}

/* 预审行在年审阶段 disabled 样式 */
.sampling-table :deep(.row-disabled) {
  background-color: var(--el-fill-color-lighter, #fafafa) !important;
  opacity: 0.65;
  pointer-events: none;
}

.sampling-table :deep(.row-disabled) .el-input,
.sampling-table :deep(.row-disabled) .el-select,
.sampling-table :deep(.row-disabled) .el-switch {
  cursor: not-allowed;
}

/* inline 编辑控件紧凑 */
.sampling-table :deep(.el-select) {
  width: 80px;
}

.sampling-table :deep(.el-input) {
  width: 100%;
}
</style>

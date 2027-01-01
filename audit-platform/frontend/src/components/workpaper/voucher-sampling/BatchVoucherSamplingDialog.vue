<template>
  <el-dialog
    :model-value="modelValue"
    title="一键抽凭"
    width="920px"
    class="batch-sampling-dialog"
    :close-on-click-modal="!running"
    :close-on-press-escape="!running"
    :show-close="!running"
    @update:model-value="(v: boolean) => emit('update:modelValue', v)"
  >
    <p class="batch-note">{{ note }}</p>
    <div class="batch-bar">
      <span>抽凭方式</span>
      <el-radio-group v-model="samplingMode" :disabled="running" data-testid="batch-sampling-mode">
        <el-radio value="rule">按科目规则</el-radio>
        <el-radio value="uniform">统一笔数</el-radio>
        <el-radio value="custom">逐表自定义</el-radio>
      </el-radio-group>
    </div>
    <p v-if="samplingMode === 'uniform'" class="batch-note" data-testid="batch-uniform-note">{{ uniformNote }}</p>
    <div v-if="samplingMode === 'uniform'" class="batch-bar">
      <span>抽样方法</span>
      <el-select v-model="method" size="small" style="width: 160px" :disabled="running">
        <el-option label="随机" value="random" />
        <el-option label="货币单元（MUS）" value="mus" />
      </el-select>
      <span>每个科目抽</span>
      <el-input-number v-model="sampleSize" :min="1" :max="30" size="small" :disabled="running" />
      <span>笔</span>
      <span>随机种子</span>
      <el-input-number v-model="uniformSeed" :min="0" :max="2147483646" :controls="false" size="small"
        placeholder="留空随机" style="width: 120px" :disabled="running" />
    </div>
    <p v-else class="batch-note" data-testid="batch-mode-hint">
      {{ samplingMode === 'rule'
        ? '每张表先抽关键项目（金额 ≥ 实际执行的重要性 × 阈值系数），再按样本量表抽代表性样本；可在下方逐表改参数。'
        : '每张表的参数按下方填写的值显式提交，代表性样本笔数不随 ×0.5 / ×1.5 调整。' }}
    </p>
    <!-- 打开即提示有没有实际执行的重要性，不必等预检（spec trim-refresh-sampling-defect-closure R7） -->
    <p v-if="samplingMode !== 'uniform' && materialityLoaded" class="batch-note" data-testid="batch-materiality">
      <template v-if="performanceMateriality != null">
        实际执行的重要性 {{ formatAmount(performanceMateriality) }} 元，关键项目阈值 = 该值 × 各表阈值系数。
      </template>
      <template v-else>
        项目未录实际执行的重要性，关键项目将改按金额最大的 N 笔选取（N 可在每表参数里改）。
        <el-button link type="primary" size="small" data-testid="batch-set-materiality"
          @click="() => goFix({ kind: 'materiality', label: '去设置重要性', href: `/projects/${projectId}/materiality` })">
          去设置重要性
        </el-button>
      </template>
    </p>
    <div class="batch-bar">
      <span>写入方式</span>
      <el-radio-group v-model="writeMode" :disabled="running">
        <el-radio value="append">追加，保留原样本</el-radio>
        <el-radio value="replace">重抽，替换未核对样本</el-radio>
      </el-radio-group>
    </div>
    <div v-if="targets.length" class="batch-note" data-testid="batch-target-summary">{{ summaryText }}</div>
    <div v-if="targets.length" class="batch-bar batch-filter-bar">
      <el-checkbox v-model="onlyReady" size="small" :disabled="running" data-testid="batch-only-ready">
        只看可抽取（{{ readyCount }}）
      </el-checkbox>
      <el-select v-model="cycleFilter" size="small" clearable placeholder="全部循环" style="width: 120px" :disabled="running" data-testid="batch-cycle-filter">
        <el-option v-for="cycle in cycles" :key="cycle" :label="`${cycle} 循环`" :value="cycle" />
      </el-select>
      <el-button size="small" :disabled="running || !readyCount" data-testid="batch-select-all-ready" @click="selectAllReady">
        全选可抽取（{{ readyCount }}）
      </el-button>
      <span v-if="selected.length" class="batch-selected-count">已选 {{ selected.length }} 张</span>
    </div>
    <div v-if="population.required" class="batch-mode" data-testid="batch-population-mode">
      <p>
        {{ population.workpaper_count }} 张底稿已有预审抽凭。年审请选择抽样范围，避免再覆盖预审期间。
      </p>
      <el-radio-group v-model="populationMode" :disabled="running">
        <el-radio value="remaining" :disabled="!population.remaining_available" data-testid="batch-population-remaining">
          只抽剩余期间
        </el-radio>
        <el-radio value="full_minus_interim" data-testid="batch-population-full">
          全年扣除预审已检样本
        </el-radio>
      </el-radio-group>
      <p v-if="!population.remaining_available" class="batch-empty">
        项目没有预审截止日，预审批次也没有期间信息，不能只抽剩余期间。
      </p>
    </div>
    <el-table
      ref="tableRef"
      v-loading="loading"
      :data="filteredTargets"
      row-key="item_id"
      size="small"
      max-height="360"
      class="batch-target-table"
      :header-cell-style="{ whiteSpace: 'nowrap', background: 'var(--gt-bg-info)', fontSize: 'var(--gt-font-size-xs)' }"
      @selection-change="onSelect"
    >
      <el-table-column type="selection" width="42" :selectable="canSelect" :reserve-selection="true" />
      <el-table-column prop="wp_code" label="底稿" width="84" />
      <el-table-column prop="sheet_name" label="抽凭表" min-width="120" />
      <el-table-column label="科目" min-width="180">
        <template #default="{ row }">
          {{ row.account_codes.join('、') || '未配置科目' }}
          <span v-if="row.account_name"> {{ row.account_name }}</span>
        </template>
      </el-table-column>
      <el-table-column label="抽凭条件" min-width="260">
        <template #default="{ row }">
          <template v-if="row.trimmed">
            <span class="batch-tag" data-testid="batch-target-trimmed">已裁剪</span>
            <span class="batch-reason">页签 {{ row.trim_key }} 已裁剪：{{ row.trim_reason }}；要抽凭请先恢复该表</span>
          </template>
          <template v-else>
            <span class="batch-tag">{{ row.population_status_label || (row.ready ? '待预检' : '未映射科目') }}</span>
            <span class="batch-reason">{{ row.population_reason || row.message }}</span>
          </template>
          <el-button
            v-for="action in (row.actions || [])"
            :key="action.kind"
            link
            type="primary"
            size="small"
            @click="goFix(action)"
          >{{ action.label }}</el-button>
        </template>
      </el-table-column>
      <el-table-column v-if="samplingMode !== 'uniform'" label="抽法" width="96">
        <template #default="{ row }">{{ row.rule?.label || '—' }}</template>
      </el-table-column>
    </el-table>
    <section v-if="samplingMode !== 'uniform' && selected.length" class="batch-plans" data-testid="batch-plan-list">
      <div class="batch-plans-head">
        每表参数（已选 {{ selected.length }} 张）
        <span class="batch-bulk-risk">全部表风险
          <el-select :model-value="bulkRisk" size="small" placeholder="逐表设置" style="width: 100px" :disabled="running"
            data-testid="batch-bulk-risk" @update:model-value="(v: Risk) => applyBulkRisk(v)">
            <el-option v-for="(label, value) in RISK_LABELS" :key="value" :label="label" :value="value" />
          </el-select>
        </span>
      </div>
      <div v-for="t in selected" :key="t.item_id" class="batch-plan-item">
        <div class="batch-plan-line">
          <span class="batch-plan-name">{{ t.wp_code }} {{ t.sheet_name }}</span>
          <span v-if="t.last_plan" class="batch-tag">沿用上次参数</span>
          <span v-if="staleItems.includes(t.item_id)" class="batch-tag batch-tag-warn">参数已改，需重新预检</span>
          <span class="batch-reason">{{ drafts[t.item_id] ? planSummary(t, drafts[t.item_id], samplingMode) : '' }}</span>
          <el-button link type="primary" size="small" :disabled="running" @click="() => toggle(editing, t.item_id)">
            {{ editorShown(t.item_id) ? '收起' : '改参数' }}
          </el-button>
          <el-button v-if="staleItems.includes(t.item_id)" link type="warning" size="small" :disabled="running"
            data-testid="batch-repreview" @click="() => repreviewItem(t.item_id)">重新预检本表</el-button>
        </div>
        <BatchPlanEditor
          v-if="drafts[t.item_id] && editorShown(t.item_id)"
          :target="t" :model-value="drafts[t.item_id]" :disabled="running"
          @update:model-value="(v: PlanDraft) => onPlanChange(t.item_id, v)"
        />
      </div>
    </section>
    <div v-if="!loading && targets.length === 0" class="batch-empty">这个项目还没有可一键抽凭的底稿。</div>
    <div v-else-if="!loading && targets.length > 0 && readyCount === 0" class="batch-empty" data-testid="batch-no-ready">
      当前没有可预检的抽凭表，请先按上方提示处理未就绪原因（如导入明细账、补科目映射）。
    </div>
    <div v-else-if="!loading && onlyReady && filteredTargets.length === 0" class="batch-empty">没有可抽取的抽凭表。</div>
    <p v-if="canConfirm && previewFromLatest" class="batch-note batch-preview-time" data-testid="batch-preview-latest">
      这是上次预检结果<template v-if="previewAt">（{{ previewAtText }}）</template>；如抽样设置已变化，请重新预检。
    </p>
    <p v-if="receipt" class="batch-note" role="status">{{ receipt }}</p>
    <el-progress v-if="active && job" :percentage="Math.floor(100 * job.progress_current / Math.max(1, job.progress_total))" />
    <p v-if="isPreviewJob && needsMateriality" class="batch-note batch-preview-time" data-testid="batch-no-materiality">
      项目未录实际执行的重要性，关键项目改按金额最大的 N 笔选取（N 可在每表参数里改）。
      <el-button link type="primary" size="small" @click="() => goFix({ kind: 'materiality', label: '去设置重要性', href: `/projects/${projectId}/materiality` })">
        去设置重要性
      </el-button>
    </p>
    <div v-if="isPreviewJob && !active && progress.length" class="batch-bar" data-testid="batch-workload">
      <span>本次共 {{ workloadInfo.lines }} 笔分录、需调取{{ workloadInfo.partial ? '至少' : '' }} {{ workloadInfo.vouchers }} 张凭证</span>
      <template v-if="samplingMode === 'rule'">
        <span>代表性样本笔数</span>
        <el-button-group>
          <el-button v-for="s in SCALES" :key="s" size="small" :type="scale === s ? 'primary' : 'default'"
            :disabled="running || !selected.length" @click="() => applyScale(s)">×{{ s }}</el-button>
        </el-button-group>
      </template>
    </div>
    <ul v-if="progress.length" class="batch-log">
      <li v-for="line in progress" :key="line.item_id">
        {{ line.wp_code }} {{ line.sheet_name }}：{{ line.message }}
        <span v-for="note in noticesOf(line)" :key="note" class="batch-tag batch-tag-warn">{{ note }}</span>
        <span v-if="staleItems.includes(line.item_id)" class="batch-tag batch-tag-warn">参数已改，需重新预检</span>
        <el-button v-if="isPreviewJob && line.ok && (line.samples || line.plan_resolved)" link type="primary" size="small"
          @click="() => toggle(openSamples, line.item_id)">
          {{ openSamples.includes(line.item_id) ? '收起样本' : `查看样本（${line.sample_count}）` }}
        </el-button>
        <BatchPreviewSamples v-if="openSamples.includes(line.item_id)" :row="line" />
      </li>
    </ul>
    <!-- 本次抽凭台账（spec voucher-sampling-ledger-evidence R1.2）：跑完自动打开 -->
    <VoucherSamplingLedgerDialog v-model="ledgerOpen" :project-id="projectId" :batch-ids="runBatchIds" :job-id="writeJobId" />
    <template #footer>
      <el-button :disabled="busy" @click="emit('update:modelValue', false)">{{ active ? '后台运行并关闭' : '关闭' }}</el-button>
      <el-button v-if="active" :disabled="busy || job?.cancel_requested" @click="cancelJob">取消任务</el-button>
      <el-button v-if="canRetry" :disabled="running" @click="retryJob">重试未完成表</el-button>
            <el-button v-if="canUndo" type="danger" plain :disabled="running" data-testid="batch-undo" @click="undoThisBatch">
        撤销本次一键抽凭
      </el-button>
<el-button :disabled="running || runBatchIds.length === 0" data-testid="batch-open-ledger" @click="ledgerOpen = true">
        查看本次抽凭台账
      </el-button>
      <el-button v-if="canConfirm" type="primary" :disabled="running" data-testid="batch-confirm" @click="confirmPreview">
        确认写入（{{ progress.filter(row => row.ok && row.sample_count > 0).length }} 张）
      </el-button>
      <el-button :type="canConfirm ? 'default' : 'primary'" :loading="running" :disabled="running || !selected.length" @click="run()">{{ writeMode === 'replace' ? '预检重抽' : '预检追加' }}（{{ selected.length }} 张表）</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { cancelPlatformJob, isPlatformJobFailed, isPlatformJobTerminal, retryPlatformJob, subscribePlatformJob,
  type PlatformJobSnapshot, type PlatformJobSubscription } from '@/services/platformJobs'
import { newUuid } from '@/utils/uuid'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '@/utils/http'
import { formatAmount } from '@/utils/formatAmount'
import { handleApiError } from '@/utils/errorHandler'
import VoucherSamplingLedgerDialog from './VoucherSamplingLedgerDialog.vue'
import BatchPlanEditor from './BatchPlanEditor.vue'
import BatchPreviewSamples from './BatchPreviewSamples.vue'
import {
  RISK_LABELS, buildPlan, draftChanged, draftFromTarget, isWalkthrough, planSummary, randomSeed, resolvedBrief,
  usesTopN, workload, type PlanDraft, type PlanTarget, type Risk, type SamplingMode, type Scale,
} from './batchPlanModel'
import {
  UNIFORM_MODE_NOTE, canUndoWriteJob, cycleOf, lineNotices, remainingText, undoReceipt,
} from './batchRunCopy'

const SCALES: Scale[] = ['0.5', '1', '1.5']

interface PopulationAction {
  kind: string
  label: string
  href: string
}
interface Target extends PlanTarget {
  wp_id: string
  wp_code: string
  item_id: string
  sheet_name: string
  wp_name: string
  account_name: string
  account_codes: string[]
  ready: boolean
  population_status?: string
  population_status_label?: string
  reason_code?: string
  message?: string
  population_reason?: string
  actions?: PopulationAction[]
  requires_final_population_mode?: boolean
  /** 所在页签的裁剪清单键与裁剪状态（已裁剪 ⇒ ready=false，不可勾选） */
  trim_key?: string
  trimmed?: boolean
  trim_reason?: string | null
}

interface PopulationMode {
  required: boolean
  default_mode: 'remaining' | 'full_minus_interim' | null
  workpaper_count: number
  remaining_available: boolean
}

const props = defineProps<{ modelValue: boolean; projectId: string }>()
const emit = defineEmits<{ (e: 'update:modelValue', value: boolean): void; (e: 'changed'): void }>()
const uniformNote = UNIFORM_MODE_NOTE
const cycleFilter = ref('')
const lastNotice = ref('')
function notifyOnce(snapshot: PlatformJobSnapshot, text: string, warn: boolean) {
  const key = `${snapshot.job_id}:${snapshot.status}:${text}`
  if (lastNotice.value === key) return
  lastNotice.value = key
  if (warn) ElMessage.warning(text)
  else ElMessage.success(text)
}
function noticesOf(line: { lock_note?: string; same_wp_duplicates?: number }) {
  return lineNotices(line)
}

function goFix(action: PopulationAction) {
  if (typeof window !== 'undefined') window.open(action.href, '_blank', 'noopener')
}

const loading = ref(false)
const busy = ref(false)
const job = ref<PlatformJobSnapshot | null>(null)
const active = computed(() => !!job.value && !isPlatformJobTerminal(job.value.status))
const isPreviewJob = computed(() => job.value?.operation === 'voucher_sampling_preview')
const running = computed(() => loading.value || busy.value || active.value)
const canRetry = computed(() => job.value && isPlatformJobFailed(job.value.status)
  && resultRows(job.value).filter(r => r.ok).length < job.value.progress_total)
let subscription: PlatformJobSubscription | undefined
let generation = 0
const note = ref('写入凭证检查表，核对项保持未测，不自动下审计结论。')
const targets = ref<Target[]>([])
const cycles = computed(() => [...new Set(targets.value.map(t => cycleOf(t.wp_code)).filter(Boolean))])
const selected = ref<Target[]>([])
const tableRef = ref<any>(null)
const onlyReady = ref(false)
const previewAt = ref('')
const previewFromLatest = ref(false)
const readyCount = computed(() => targets.value.filter(t => t.ready).length)
const filteredTargets = computed(() => {
  const ready = onlyReady.value ? targets.value.filter(t => t.ready) : targets.value
  return cycleFilter.value ? ready.filter(t => cycleOf(t.wp_code) === cycleFilter.value) : ready
})
const previewAtText = computed(() => {
  const raw = previewAt.value
  if (!raw) return ''
  const d = new Date(raw)
  return Number.isNaN(d.getTime()) ? raw : d.toLocaleString('zh-CN', { hour12: false })
})
const method = ref<'random' | 'mus'>('random')
const sampleSize = ref(5)
const uniformSeed = ref<number | null>(null)
const samplingMode = ref<SamplingMode>('rule')
const scale = ref<Scale>('1')
/** 每表参数草稿与打开时的基线（基线用于判断改没改，截止日改没改） */
const drafts = ref<Record<string, PlanDraft>>({})
let baselines: Record<string, PlanDraft> = {}
/** 实际执行的重要性（打开弹窗即读，R7）；未读到前不显示提示 */
const performanceMateriality = ref<number | null>(null)
const materialityLoaded = ref(false)
/** 「全部表风险」是一次性动作：选了就写到已选的每张表，之后仍可逐表改（显示回「逐表设置」） */
const bulkRisk = ref<Risk | ''>('')
/** 改了参数、预检结果已作废的表（R5.4 / R5.6） */
const staleItems = ref<string[]>([])
const editing = ref<string[]>([])
const openSamples = ref<string[]>([])
const editorShown = (id: string) => samplingMode.value === 'custom' ? !editing.value.includes(id) : editing.value.includes(id)
/** 模板里传入的是已解包的响应式数组，原地增删 */
function toggle(list: string[], id: string) {
  const i = list.indexOf(id)
  if (i >= 0) list.splice(i, 1)
  else list.push(id)
}
const writeMode = ref<'append' | 'replace'>('append')
const receipt = ref('')
const population = ref<PopulationMode>({
  required: false, default_mode: null, workpaper_count: 0, remaining_available: false,
})
const populationMode = ref<'remaining' | 'full_minus_interim'>('full_minus_interim')
const progress = ref<SampleResult[]>([])
/** 本次跑出的批次号：抽凭台账「本次一键抽凭」按它筛 */
const runBatchIds = ref<string[]>([])
const ledgerOpen = ref(false)
const canUndo = computed(() => canUndoWriteJob(job.value?.operation, job.value?.status))
const writeJobId = computed(() => job.value?.operation === 'voucher_sampling_batch' ? job.value.job_id : '')
async function undoThisBatch() {
  const id = job.value?.job_id
  if (!id || running.value) return
  const accepted = await ElMessageBox.confirm(
    '只撤销本次写入、还没核对的行。已核对的行会保留。',
    '撤销本次一键抽凭',
    { type: 'warning', confirmButtonText: '撤销', cancelButtonText: '取消' },
  ).then(() => true, () => false)
  if (!accepted) return
  busy.value = true
  try {
    const { data } = await http.post(`/api/projects/${props.projectId}/sampling/batch-jobs/${id}/undo`)
    const tables = (data?.tables ?? []) as Array<{ status: string; reason?: string; removed?: number; kept?: unknown[] }>
    receipt.value = undoReceipt(tables)
    ElMessage.success(receipt.value)
    emit('changed')
  } catch (e) {
    handleApiError(e, '撤销失败')
  } finally {
    busy.value = false
  }
}
const targetStatusCounts = computed(() => {
  const counts: Record<string, number> = {}
  for (const target of targets.value) {
    const key = target.trimmed ? 'trimmed' : target.population_status || (target.ready ? 'pending_precheck' : 'unmapped')
    counts[key] = (counts[key] ?? 0) + 1
  }
  return counts
})
const summaryText = computed(() => {
  if (!targets.value.length) return ''
  const c = targetStatusCounts.value
  const parts = [`共 ${targets.value.length} 张抽凭表`]
  if (c.pending_precheck) parts.push(`待预检 ${c.pending_precheck} 张`)
  if (c.trimmed) parts.push(`所在页签已裁剪 ${c.trimmed} 张`)
  if (c.unmapped) parts.push(`未映射科目 ${c.unmapped} 张`)
  if (c.no_ledger) parts.push(`无项目本级明细账 ${c.no_ledger} 张`)
  if (c.no_ledger_rows) parts.push(`明细账无该科目分录 ${c.no_ledger_rows} 张`)
  if (c.no_balance) parts.push(`科目无余额/无分录 ${c.no_balance} 张`)
  if (c.filtered_zero) parts.push(`筛选后总体为零 ${c.filtered_zero} 张`)
  if (c.extractable) parts.push(`可抽取 ${c.extractable} 张`)
  return `${parts.join('，')}。未预检不代表可抽取；空抽表不替换原表。`
})
const EMPTY_STATUS_LABELS: Record<string, string> = {
  unmapped: '未映射科目',
  no_ledger: '无本级明细账',
  no_ledger_rows: '明细账无该科目分录',
  no_balance: '科目无余额/无分录',
  filtered_zero: '筛选后总体为零',
}
function emptyReasonSummary(rows: SampleResult[]): string {
  const counts: Record<string, number> = {}
  for (const row of rows) {
    if (row.sample_count) continue
    const key = row.population_status
    if (key && EMPTY_STATUS_LABELS[key]) counts[key] = (counts[key] ?? 0) + 1
  }
  const parts = Object.entries(EMPTY_STATUS_LABELS)
    .filter(([key]) => counts[key])
    .map(([key, label]) => `${label} ${counts[key]}`)
  return parts.length ? `（空抽原因：${parts.join('、')}）` : ''
}

async function selectAllReady() {
  await nextTick()
  for (const row of filteredTargets.value.filter(t => t.ready)) tableRef.value?.toggleRowSelection(row, true)
}

function invalidatePreview(message = '抽凭设置已变更，请重新预检') {
  if (job.value?.operation !== 'voucher_sampling_preview' || active.value) return
  subscription?.close()
  subscription = undefined
  job.value = null
  progress.value = []
  staleItems.value = []
  openSamples.value = []
  previewAt.value = ''
  previewFromLatest.value = false
  receipt.value = message
}

watch([method, sampleSize, writeMode, populationMode, samplingMode, scale, uniformSeed], () => {
  if (props.modelValue) invalidatePreview()
})

/** 改一张表的参数：只作废这张表的预检结果，可单独重新预检（R5.4 / R5.6） */
function onPlanChange(itemId: string, draft: PlanDraft) {
  const before = drafts.value[itemId]
  drafts.value = { ...drafts.value, [itemId]: draft }
  if (!before || !draftChanged(before, draft) || !isPreviewJob.value || active.value) return
  if (!resultRows(job.value!).some(r => r.item_id === itemId)) return
  if (!staleItems.value.includes(itemId)) staleItems.value = [...staleItems.value, itemId]
  receipt.value = '有表的参数已改，这些表需重新预检后才能确认写入'
}

/** 整批设风险（R7.2）：写到已选的每张表（穿行测试没有风险参数），与逐表改同一路径，预检结果照样作废 */
function applyBulkRisk(risk: Risk) {
  const items = selected.value.filter(t => !isWalkthrough(t) && drafts.value[t.item_id])
  for (const t of items) onPlanChange(t.item_id, { ...drafts.value[t.item_id], risk })
  bulkRisk.value = ''
  if (items.length && !staleItems.value.length) receipt.value = `已把 ${items.length} 张表的风险设为${RISK_LABELS[risk]}`
}

function detach() {
  generation++
  subscription?.close()
  subscription = undefined
  job.value = null
  busy.value = false
  loading.value = false
  ledgerOpen.value = false
  previewAt.value = ''
  previewFromLatest.value = false
}
onBeforeUnmount(detach)
watch(() => [props.modelValue, props.projectId], () => {
  detach()
  if (props.modelValue) void load()
}, { immediate: true })

interface SampleResult {
  item_id: string; wp_code: string; sheet_name: string; message: string; ok: boolean
  sample_count: number; batch_id?: string; added?: number; kept?: number; replaced?: number
  preview?: boolean; write_mode?: 'append' | 'replace'; population_count?: number; amount_coverage_rate?: string
  sampling_method?: string; sample_size?: number; final_population_mode?: string
  population_status?: string; population_status_label?: string; reason_code?: string
  population_reason?: string; actions?: PopulationAction[]
  plan_resolved?: Record<string, any> | null; samples?: Array<Record<string, any>> | null
  samples_truncated?: boolean; seed?: number | null
  lock_note?: string
  same_wp_duplicates?: number
}
function resultRows(snapshot: PlatformJobSnapshot): SampleResult[] {
  return Array.isArray(snapshot.result_ref?.rows) ? snapshot.result_ref.rows : []
}
function display(snapshot: PlatformJobSnapshot, notify: boolean) {
  if (snapshot.project_id !== props.projectId) return
  if (job.value?.job_id === snapshot.job_id && job.value.version > snapshot.version) return
  job.value = snapshot
  const rows = resultRows(snapshot)
  const preview = snapshot.operation === 'voucher_sampling_preview'
  progress.value = preview ? rows.map(r => {
    if (!r.ok) return r
    const coverage = r.amount_coverage_rate != null ? `，金额覆盖率 ${r.amount_coverage_rate}%` : ''
    const scope = r.final_population_mode === 'remaining' ? '剩余期间，' : r.final_population_mode === 'full_minus_interim' ? '全年扣除预审，' : ''
    const plan = r.plan_resolved ? `${scope}${resolvedBrief(r.plan_resolved)}`
      : r.sample_size == null ? '' : `${scope}${r.sampling_method === 'mus' ? 'MUS' : '随机'} ${r.sample_size} 笔，`
    const emptyReason = r.sample_count === 0 ? (r.population_reason || r.message) : ''
    const detail = emptyReason
      ? emptyReason
      : r.population_count === 0 && r.sample_count === 0
        ? '当前口径下总体为零，无符合条件的分录，原表不变'
        : r.message || `总体 ${r.population_count ?? '—'}，预计抽中 ${r.sample_count} 条，新增 ${r.added}、保留 ${r.kept}、替换 ${r.replaced}${coverage}`
    return { ...r, message: `${plan}${detail}` }
  }) : rows
  const ok = rows.filter(r => r.ok && Number.isInteger(r.sample_count) && r.sample_count >= 0)
  if (!preview) runBatchIds.value = ok.flatMap(r => r.sample_count && r.batch_id ? [r.batch_id] : [])
  const sheetCount = snapshot.progress_total
  if (active.value) {
    const label = snapshot.cancel_requested ? '正在取消，已完成表保留' : snapshot.progress_message || '等待后台执行'
    const left = remainingText(snapshot.started_at, snapshot.progress_current, sheetCount)
    receipt.value = `${preview ? '后台预检，不写入底稿：' : ''}${label}（${snapshot.progress_current}/${sheetCount}）${left ? '，' + left : ''}`
    return
  }
  subscription?.close()
  const failed = rows.length - ok.length
  const empty = ok.filter(r => !r.sample_count).length
  const emptyReasons = emptyReasonSummary(ok)
  const sum = (key: 'sample_count' | 'added' | 'kept' | 'replaced') => ok.reduce((n, r) => n + (r[key] ?? 0), 0)
  const status = snapshot.status === 'cancelled' ? '已取消' : isPlatformJobFailed(snapshot.status) ? '任务失败' : '已完成'
  receipt.value = `${status}：抽中 ${ok.length - empty}/${sheetCount} 张抽凭表，${sum('sample_count')} 条分录；新增 ${sum('added')}、保留 ${sum('kept')}、替换 ${sum('replaced')}；空抽 ${empty} 张${emptyReasons}、失败 ${failed} 张、未执行 ${sheetCount - rows.length} 张。核对项未测。${snapshot.error_message || ''}`
  if (preview) {
    if (snapshot.finished_at || snapshot.started_at) previewAt.value = snapshot.finished_at || snapshot.started_at || ''
    const atPrefix = previewFromLatest.value && previewAtText.value ? `上次预检（${previewAtText.value}）：` : ''
    receipt.value = `${atPrefix}${previewAction.value}预检${status}：${ok.length}/${sheetCount} 张表，预计新增 ${sum('added')} 条、保留 ${sum('kept')} 条、替换 ${sum('replaced')} 条，空抽 ${empty} 张${emptyReasons}、失败 ${failed} 张，未写入。${snapshot.error_message || ''}`
  }
  if (!notify) return
  const warn = snapshot.status !== 'succeeded' || failed > 0 || empty > 0 || rows.length !== sheetCount
  const closed = !props.modelValue
  const text = closed ? `一键抽凭已在后台结束：${receipt.value}` : receipt.value
  notifyOnce(snapshot, text, warn)
  if (!preview && runBatchIds.value.length) {
    if (!closed) ledgerOpen.value = true
    emit('changed')
  }
}
function track(snapshot: PlatformJobSnapshot, notify = true) {
  subscription?.close()
  const token = generation
  display(snapshot, notify)
  if (!active.value) return
  const current = () => token === generation && job.value?.job_id === snapshot.job_id && active.value
  subscription = subscribePlatformJob(props.projectId, snapshot, next => {
    if (current()) display(next, true)
  }, () => {
    if (current()) receipt.value = '进度连接中断，正在重连，请勿重复提交。'
  })
}
async function changeJob(retry: boolean) {
  if (!job.value || busy.value) return
  const token = generation
  const id = job.value.job_id
  busy.value = true
  try {
    const next = await (retry ? retryPlatformJob : cancelPlatformJob)(props.projectId, id)
    if (token === generation && job.value?.job_id === id) track(next)
  } catch (e) {
    if (token === generation) handleApiError(e, retry ? '重试未完成表' : '取消抽凭任务')
  } finally {
    if (token === generation) busy.value = false
  }
}
const cancelJob = () => changeJob(false)
const retryJob = () => changeJob(true)

function canSelect(row: Target) {
  return row.ready && !running.value
}

const keysOf = (rows: Target[]) => rows.map(r => r.item_id).sort().join('\n')
function onSelect(rows: Target[]) {
  const changed = keysOf(rows) !== keysOf(selected.value)
  selected.value = rows
  // 改勾选使整批预检作废（R5.4）：单表重新预检只认本次预检里已有的表
  if (changed && props.modelValue) invalidatePreview('勾选已变更，请整批重新预检')
}

async function load() {
  const token = generation
  targets.value = []
  loading.value = true
  receipt.value = ''
  writeMode.value = 'append'
  runBatchIds.value = []
  ledgerOpen.value = false
  progress.value = []
  selected.value = []
  staleItems.value = []
  editing.value = []
  openSamples.value = []
  previewAt.value = ''
  previewFromLatest.value = false
  materialityLoaded.value = false
  try {
    const res = await http.get(`/api/projects/${props.projectId}/sampling/batch-targets`)
    if (token !== generation) return
    const data = res.data || {}
    previewFromLatest.value = data.latest_job?.operation === 'voucher_sampling_preview'
    if (data.latest_job) track(data.latest_job, false)
    targets.value = data.targets || []
    performanceMateriality.value = data.materiality?.performance ?? null
    materialityLoaded.value = !!data.materiality
    baselines = Object.fromEntries(targets.value.map(t => [t.item_id, draftFromTarget(t)]))
    drafts.value = Object.fromEntries(targets.value.map(t => [t.item_id, draftFromTarget(t)]))
    population.value = data.population_mode || {
      required: false, default_mode: null, workpaper_count: 0, remaining_available: false,
    }
    populationMode.value = population.value.default_mode === 'remaining' && population.value.remaining_available
      ? 'remaining'
      : 'full_minus_interim'
    if (data.note) note.value = data.note
  } catch (e) {
    if (token === generation) handleApiError(e, '读取可抽凭科目')
  } finally {
    if (token === generation) loading.value = false
  }
}

/** 后端错误可能是字符串，也可能是 {error_code, message}（如年审口径缺失的 422），放在 detail 或 message 里 */
function failureText(error: unknown): string {
  const data = (error as { response?: { data?: { detail?: unknown; message?: unknown } } })?.response?.data
  for (const value of [data?.detail, data?.message]) {
    if (typeof value === 'string' && value) return value
    if (value && typeof value === 'object' && 'message' in value) {
      const message = (value as { message?: unknown }).message
      if (typeof message === 'string' && message) return message
    }
  }
  return '失败'
}

const previewAction = computed(() => {
  const rows = job.value ? resultRows(job.value).filter(r => r.ok) : []
  if (!rows.length) return ''
  return rows.some(r => r.write_mode === 'replace') ? '重抽' : '追加'
})
const canConfirm = computed(() => {
  const current = job.value
  if (current?.operation !== 'voucher_sampling_preview' || current.status !== 'succeeded') return false
  if (staleItems.value.length) return false
  const rows = resultRows(current)
  return rows.some(r => r.sample_count > 0) && rows.length === current.progress_total && new Set(rows.map(r => r.item_id)).size === rows.length
    && rows.every(r => r.ok && r.preview && r.item_id && ['append', 'replace'].includes(r.write_mode ?? '')
      && [r.sample_count, r.added, r.kept, r.replaced].every(n => n != null && Number.isInteger(n) && n >= 0))
})

async function confirmPreview() {
  if (running.value || !canConfirm.value || !job.value) return
  const token = generation
  const id = job.value.job_id
  const action = previewAction.value
  busy.value = true
  try {
    const accepted = await ElMessageBox.confirm(
      `${receipt.value}仅处理以上有出样的表，空抽表保持原样。不使用当前勾选或修改后的设置。${action === '重抽' ? '仅替换同阶段未核对样本。' : ''}`,
      action === '重抽' ? '确认重新抽凭' : '确认追加抽凭', { type: 'warning', confirmButtonText: `确认${action}`, cancelButtonText: '取消' },
    ).then(() => true, () => false)
    if (!accepted || token !== generation || job.value?.job_id !== id) return
    const { data } = await http.post(`/api/projects/${props.projectId}/sampling/batch-jobs/${id}/confirm`)
    if (token === generation) track(data)
  } catch (e) {
    if (token !== generation) return
    ElMessage.warning(`确认抽凭${failureText(e)}`)
    await load()
  } finally {
    if (token === generation) busy.value = false
  }
}

/** 单表请求体：统一笔数不带 plan（行为不变）；按科目规则 / 逐表自定义带该表自己的 plan */
function targetRequest(target: Target, mode: 'append' | 'replace') {
  const draft = drafts.value[target.item_id] ?? draftFromTarget(target)
  const plan = buildPlan(samplingMode.value, target, draft, baselines[target.item_id] ?? draft, scale.value)
  const seed = plan ? draft.seed : uniformSeed.value
  return {
    write_mode: mode, wp_id: target.wp_id, item_id: target.item_id,
    sampling_method: plan ? draft.method : method.value, sample_size: sampleSize.value,
    random_seed: seed ?? randomSeed(),
    ...(target.requires_final_population_mode ? { final_population_mode: populationMode.value } : {}),
    ...(plan ? { plan } : {}),
  }
}

const workloadInfo = computed(() => workload(progress.value))
const needsMateriality = computed(() => progress.value.some(r => usesTopN(r.plan_resolved)))

/** ×0.5 / ×1 / ×1.5：整体调代表性样本笔数后重新预检整批（R5.3） */
async function applyScale(next: Scale) {
  if (running.value || scale.value === next) return
  scale.value = next
  invalidatePreview()
  if (selected.value.length) await run()
}

async function repreviewItem(itemId: string) {
  const current = job.value
  const target = targets.value.find(t => t.item_id === itemId)
  if (running.value || !current || !isPreviewJob.value || !target) return
  const previous = resultRows(current).find(r => r.item_id === itemId)
  const token = generation
  busy.value = true
  try {
    const { data } = await http.post(`/api/projects/${props.projectId}/sampling/batch-jobs/${current.job_id}/repreview`, {
      operation_id: newUuid(), target: targetRequest(target, previous?.write_mode ?? writeMode.value),
    })
    if (token !== generation) return
    staleItems.value = staleItems.value.filter(id => id !== itemId)
    previewFromLatest.value = false
    track(data)
  } catch (e) {
    if (token === generation) ElMessage.warning(`重新预检本表${failureText(e)}`)
  } finally {
    if (token === generation) busy.value = false
  }
}

async function run() {
  if (running.value || !selected.value.length) return
  const projectId = props.projectId
  const mode = writeMode.value
  const batch = selected.value.map(target => targetRequest(target, mode))
  const token = generation
  busy.value = true
  try {
    const { data } = await http.post(`/api/projects/${projectId}/sampling/batch-jobs`, {
      operation_id: newUuid(), preview: true, targets: batch,
    })
    if (token === generation) { previewFromLatest.value = false; staleItems.value = []; track(data) }
  } catch (e) {
    if (token !== generation) return
    handleApiError(e, '提交后台抽凭任务，请核对最新任务状态')
    await load()
  } finally {
    if (token === generation) busy.value = false
  }
}
</script>

<style scoped>
.batch-note {
  margin: 0 0 10px;
  font-size: 13px;
  color: var(--gt-color-text-secondary, #606266);
}
.batch-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
  font-size: 13px;
}
.batch-mode {
  margin-bottom: 10px;
  font-size: 13px;
}
.batch-mode p {
  margin: 0 0 6px;
}
.batch-empty {
  margin-top: 8px;
  font-size: 13px;
  color: var(--gt-color-text-tertiary, #909399);
}
.batch-filter-bar { gap: 12px; }
.batch-selected-count { font-size: 12px; color: var(--gt-color-text-tertiary, #909399); }
.batch-preview-time { color: var(--gt-color-warning-dark-2, #b88230); }
.batch-target-table :deep(th .cell) { white-space: nowrap; }
:global(.batch-sampling-dialog) { max-width: 96vw; }
.batch-tag {
  display: inline-block;
  margin-right: 6px;
  padding: 0 6px;
  border-radius: 3px;
  font-size: 12px;
  line-height: 20px;
  color: var(--gt-color-text-secondary, #606266);
  background: var(--gt-color-fill-light, #f4f4f5);
}
.batch-reason {
  display: block;
  margin: 2px 0;
  font-size: 12px;
  color: var(--gt-color-text-secondary, #606266);
  white-space: normal;
  word-break: break-all;
}
.batch-tag-warn {
  color: var(--gt-color-warning-dark-2, #b88230);
  background: var(--gt-color-warning-light-9, #fdf6ec);
}
.batch-plans {
  margin-top: 10px;
  max-height: 260px;
  overflow: auto;
  font-size: 13px;
}
.batch-plans-head { display: flex; align-items: center; gap: 12px; margin-bottom: 4px; font-weight: 600; }
.batch-bulk-risk { display: inline-flex; align-items: center; gap: 6px; font-weight: normal; font-size: 13px; }
.batch-plan-item { padding: 4px 0; border-bottom: 1px solid var(--gt-color-border-lighter, #ebeef5); }
.batch-plan-line { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.batch-plan-line .batch-reason { display: inline; margin: 0; }
.batch-plan-name { font-weight: 500; }
.batch-log {
  margin: 10px 0 0;
  padding-left: 18px;
  font-size: 13px;
  max-height: 320px;
  overflow: auto;
}
</style>

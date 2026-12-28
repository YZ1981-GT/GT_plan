<template>
  <div class="gt-fhub" data-testid="formula-hub-panel">
    <!-- 一、链路状态 -->
    <div class="gt-fhub-section">
      <div class="gt-fhub-title">
        <span>数据链路（四表 → 未审 → 调整 → 审定 → 报表 → 底稿 → 附注）</span>
        <el-button size="small" link type="primary" :loading="statusLoading" @click="loadStatus">刷新状态</el-button>
      </div>
      <el-alert v-if="statusError" :title="statusError" type="warning" :closable="false" show-icon />
      <div class="gt-fhub-chain">
        <div v-for="s in stages" :key="s.stage" class="gt-fhub-stage" :class="{ 'is-warn': (s.stale || s.pending) && s.available, 'is-bad': !s.available }"
          :data-testid="`hub-stage-${s.stage}`">
          <div class="gt-fhub-stage-name">{{ s.label }}</div>
          <div class="gt-fhub-stage-sum">{{ s.summary }}</div>
          <div v-if="s.last_run" class="gt-fhub-stage-run">最近：{{ fmtTime(s.last_run.at) }} · {{ runStatusText(s.last_run.status) }}</div>
        </div>
      </div>
    </div>

    <!-- 二、统一刷新 -->
    <div class="gt-fhub-section">
      <div class="gt-fhub-title"><span>统一刷新（后台执行，可离开页面；快速刷新可跳过附注）</span></div>
      <el-checkbox-group v-model="pickedSteps" :disabled="!canEdit || hub.running.value" class="gt-fhub-steps">
        <el-checkbox v-for="s in hub.steps.value" :key="s.key" :value="s.key" :label="s.key" :data-testid="`hub-step-${s.key}`">
          {{ s.label }}<span v-if="s.depends_on.length" class="gt-fhub-dep">（依赖 {{ s.depends_on.map(stepLabel).join('、') }}）</span>
        </el-checkbox>
      </el-checkbox-group>
      <div v-if="pickedSteps.includes('apply_runtime')" class="gt-fhub-scopes">
        <span class="gt-fhub-dep">公式运行时范围：</span>
        <el-checkbox-group v-model="pickedScopes" :disabled="hub.running.value">
          <el-checkbox v-for="s in runtimeScopes" :key="s.key" :value="s.key" :label="s.key">{{ s.label }}</el-checkbox>
        </el-checkbox-group>
        <el-checkbox v-model="confirmOverwrite" :disabled="hub.running.value">确认覆盖团队人工编辑单元</el-checkbox>
      </div>
      <div class="gt-fhub-actions">
        <el-button type="primary" size="small" :disabled="!canEdit || !pickedSteps.length || hub.running.value"
          :loading="hub.submitting.value" data-testid="hub-refresh-submit" @click="onSubmit">开始刷新</el-button>
        <el-button size="small" :disabled="!canEdit || hub.running.value" data-testid="hub-refresh-fast"
          title="跳过附注刷新，通常几秒完成；适合只更新试算表 / 报表 / 底稿 / 公式推送" @click="onQuickRefresh">快速刷新（跳过附注）</el-button>
        <span v-if="!canEdit" class="gt-fhub-dep">需要本项目编辑权限</span>
        <span v-if="hub.error.value" class="gt-fhub-err">{{ hub.error.value }}</span>
      </div>
      <div v-if="hub.job.value" class="gt-fhub-job" data-testid="hub-job">
        <el-progress :percentage="percent" :status="jobProgressStatus" :stroke-width="10" />
        <div class="gt-fhub-dep" role="status">{{ jobText }}</div>
        <details v-if="reviewReasons.length" class="gt-fhub-review" data-testid="hub-review">
          <summary>公式推送待检查清单（{{ reviewReasons.length }} 类原因）</summary>
          <ul>
            <li v-for="item in reviewReasons" :key="item.reason">
              <strong>{{ summarizeSkipCategories({ skip_categories: { [item.category]: item.count } }) }}</strong>
              {{ item.reason }}
            </li>
          </ul>
        </details>
        <el-table v-if="stepRows.length" :data="stepRows" size="small" border class="gt-fhub-step-table">
          <el-table-column prop="label" label="步骤" min-width="220" />
          <el-table-column label="结果" width="90" align="center">
            <template #default="{ row }">
              <el-tag size="small" :type="statusMeta(row.status).type">{{ statusMeta(row.status).text }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="说明" min-width="240">
            <template #default="{ row }">{{ row.error || row.reason || summaryText(row.summary) }}</template>
          </el-table-column>
          <el-table-column label="耗时" width="80" align="right">
            <template #default="{ row }">{{ row.duration_ms != null ? `${(row.duration_ms / 1000).toFixed(1)}s` : '' }}</template>
          </el-table-column>
        </el-table>
      </div>
    </div>

    <!-- 三、本底稿的值来源（从底稿打开公式管理时） -->
    <div v-if="wpId" class="gt-fhub-section" data-testid="hub-wp-sources">
      <div class="gt-fhub-title">
        <span>本底稿的值来源（{{ wpSourceCode || wpCode || '当前底稿' }}，点一行在下方查看来源）</span>
        <el-button size="small" link type="primary" :loading="wpSourcesLoading" @click="loadWpSources">刷新</el-button>
      </div>
      <el-alert v-if="wpSourcesError" :title="wpSourcesError" type="warning" :closable="false" show-icon />
      <div v-if="!wpSourcesError && wpSources.length" class="gt-fhub-actions">
        <el-select v-model="wpSourceGroup" size="small" clearable placeholder="全部类别" style="width: 150px"
          data-testid="hub-wp-sources-group">
          <el-option v-for="g in wpSourceGroups" :key="g.name" :label="`${g.name}（${g.count}）`" :value="g.name" />
        </el-select>
        <el-input v-model="wpSourceQuery" size="small" clearable placeholder="按项目 / 口径搜索" style="width: 220px"
          data-testid="hub-wp-sources-query" />
        <span class="gt-fhub-hint">共 {{ filteredWpSources.length }} 项</span>
        <span v-if="activeSourcePrefixes" class="gt-fhub-hint" data-testid="hub-wp-sources-prefix-filter">已按所选公式的值来源筛选
          <el-button size="small" link type="primary" @click="showAllWpSources = true">显示全部</el-button></span>
      </div>
      <el-table v-if="!wpSourcesError" :data="filteredWpSources" size="small" border max-height="260" highlight-current-row
        empty-text="还没有来源记录：运行一次统一刷新（底稿表间关联、公式推送）后生成" @row-click="pickWpSource">
        <el-table-column prop="group" label="类别" width="110" />
        <el-table-column prop="label" label="项目" min-width="280" show-overflow-tooltip />
        <el-table-column prop="rule" label="口径" min-width="200" show-overflow-tooltip />
        <el-table-column label="当前值" width="150" align="right">
          <template #default="{ row }">{{ fmtCell(row.value, row.unit) }}</template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 四、查来源 -->
    <div class="gt-fhub-section">
      <div class="gt-fhub-title"><span>查试算表科目来源</span></div>
      <div class="gt-fhub-actions">
        <el-select v-model="lookupCode" size="small" filterable allow-create default-first-option clearable
          placeholder="选择或输入标准科目码" style="width: 240px" :loading="tbAccountsLoading"
          data-testid="hub-lookup-account" @visible-change="(open: boolean) => open && loadTbAccounts()">
          <el-option v-for="a in tbAccounts" :key="a.code" :label="`${a.code} ${a.name}`" :value="a.code" />
        </el-select>
        <el-select v-model="lookupComponent" size="small" style="width: 120px">
          <el-option v-for="c in COMPONENTS" :key="c.value" :label="c.label" :value="c.value" />
        </el-select>
        <el-input v-model="lookupCompany" size="small" placeholder="公司编码" style="width: 90px" />
        <el-button size="small" :disabled="!String(lookupCode ?? '').trim()" data-testid="hub-lookup" @click="onLookup">查来源</el-button>
      </div>
      <FormulaValueSourcePanel :project-id="projectId" :year="year" :target="sourceTarget" />
    </div>
  </div>
</template>

<script setup lang="ts">
/**
 * 公式管理「数据链路」页签（spec formula-hub-data-chain-closure R1 / R3 / R4）：
 * 链路状态 + 唯一统一刷新入口 + 来源追溯。逻辑都在本组件与 useFormulaHubRefresh，公式管理弹窗只挂载。
 */
import { computed, onMounted, ref, watch } from 'vue'
import { api } from '@/services/apiProxy'
import { refreshReviewText, summarizeSkipCategories } from '@/composables/useChainExecution'
import { draftRefresh, formulaHub } from '@/services/apiPaths/formula'
import { fetchTrialBalanceRows } from '@/services/trialBalanceRows'
import FormulaValueSourcePanel from './FormulaValueSourcePanel.vue'
import { fmtSourceNumber, runStatusText } from './sourceValueFormat'
import {
  HUB_STEP_STATUS, useFormulaHubRefresh, type HubStepResult, type ValueSourceTarget,
} from '../composables/useFormulaHubRefresh'

const props = defineProps<{
  projectId?: string
  year?: number | null
  canEdit?: boolean
  /** 公式管理选中行对应的值（报表行 / 附注格等），面板据此显示来源 */
  target?: ValueSourceTarget | null
  /** 从底稿打开公式管理时的底稿实例：列出本底稿已有来源记录的值 */
  wpId?: string | null
  wpCode?: string | null
  /** 公式中心点击多段 / 逐行计算值时传入：「本底稿值来源」只显示 key 以任一前缀开头的条目；不传则不筛 */
  sourcePrefixes?: string[] | null
}>()
const emit = defineEmits<{ (e: 'refreshed'): void }>()

const projectIdRef = computed(() => props.projectId)
const yearRef = computed(() => props.year ?? null)
const hub = useFormulaHubRefresh(projectIdRef, yearRef)

interface Stage { stage: string; label: string; available: boolean; summary?: string; stale?: number; pending?: number;
  last_run?: { at?: string | null; status?: string } | null }
const stages = ref<Stage[]>([])
const statusLoading = ref(false)
const statusError = ref('')
const pickedSteps = ref<string[]>([])
const pickedScopes = ref<string[]>([])
const runtimeScopes = ref<Array<{ key: string; label: string }>>([])
const confirmOverwrite = ref(false)
const lookupCode = ref<string | undefined>('')
const lookupCompany = ref('001')
const lookupComponent = ref('audited')
const manualTarget = ref<ValueSourceTarget | null>(null)
const COMPONENTS = [
  { value: 'audited', label: '审定数' }, { value: 'unadjusted', label: '未审数' },
  { value: 'aje', label: '审计调整' }, { value: 'rje', label: '重分类调整' }, { value: 'wp_adjustment', label: '底稿调整' },
]

interface WpSourceItem {
  domain: string; key: string; label: string; value: unknown; group: string; rule?: string | null
  /** 显示单位（后端按值绑定反查）：缺省金额；count / ratio / bool */
  unit?: string | null
}
const wpSources = ref<WpSourceItem[]>([])
// D2 一张底稿有几百个来源（附注每格一条）：按类别 / 关键字筛
const wpSourceGroup = ref('')
const wpSourceQuery = ref('')
const wpSourceGroups = computed(() => {
  const counts = new Map<string, number>()
  for (const s of wpSources.value) counts.set(s.group, (counts.get(s.group) ?? 0) + 1)
  return [...counts].map(([name, count]) => ({ name, count }))
})
// 按公式中心传入的值来源键前缀筛选；「显示全部」只在本次前缀内有效，前缀变化后恢复筛选
const showAllWpSources = ref(false)
const activeSourcePrefixes = computed(() => (!showAllWpSources.value && props.sourcePrefixes?.length ? props.sourcePrefixes : null))
const filteredWpSources = computed(() => {
  const q = wpSourceQuery.value.trim()
  const prefixes = activeSourcePrefixes.value
  return wpSources.value.filter((s) => (!wpSourceGroup.value || s.group === wpSourceGroup.value)
    && (!q || s.label.includes(q) || String(s.rule ?? '').includes(q))
    && (!prefixes || prefixes.some((p) => String(s.key ?? '').startsWith(p))))
})
const wpSourceCode = ref('')
const wpSourcesLoading = ref(false)
const wpSourcesError = ref('')
const tbAccounts = ref<Array<{ code: string; name: string }>>([])
const tbAccountsLoading = ref(false)
let wpSourcesSeq = 0

const sourceTarget = computed(() => manualTarget.value || props.target || null)
const percent = computed(() => {
  const j = hub.job.value
  if (!j || !j.progress_total) return j && ['succeeded', 'failed'].includes(j.status) ? 100 : 0
  return Math.min(100, Math.round((j.progress_current / j.progress_total) * 100))
})
const reviewText = computed(() => refreshReviewText(Object.values(hub.stepResults.value)))
const reviewReasons = computed(() => {
  const rows = hub.stepResults.value.push_formulas?.summary?.review_reasons
  return Array.isArray(rows) ? rows.filter(item => item?.reason && item.count > 0) : []
})
const jobProgressStatus = computed(() => {
  const s = hub.job.value?.result_ref?.status || hub.job.value?.status
  if (s === 'failed') return 'exception'
  if (s === 'partially_failed' || (s === 'completed' && reviewText.value)) return 'warning'
  if (s === 'completed' || s === 'succeeded') return 'success'
  return undefined
})
const jobText = computed(() => {
  const j = hub.job.value
  if (!j) return ''
  if (j.status === 'failed') return `刷新失败：${j.error_message || '未知原因'}`
  if (j.status === 'succeeded') {
    const r = j.result_ref?.status
    if (r === 'completed' && reviewText.value) return `刷新完成，待检查：${reviewText.value}`
    return r === 'completed' ? '刷新完成' : r === 'partially_failed' ? '刷新完成，部分步骤失败（见下表）' : '刷新结束，所有步骤都未成功'
  }
  return j.progress_message || '排队中…'
})
const stepRows = computed(() => {
  const res = hub.stepResults.value as Record<string, HubStepResult>
  const order = hub.job.value?.result_ref?.order || Object.keys(res)
  return order.map((k) => ({ key: k, ...res[k] })).filter((r) => r.label)
})

function stepLabel(key: string): string {
  return hub.steps.value.find((s) => s.key === key)?.label || key
}
function statusMeta(status: string) {
  return HUB_STEP_STATUS[status] || { text: status, type: 'info' as const }
}
function summaryText(summary: Record<string, unknown> | undefined): string {
  if (!summary) return ''
  const blocking = linkageBlockingText(summary)
  if (blocking) return blocking
  const parts: string[] = []
  for (const [k, v] of Object.entries(summary)) {
    if (v == null || typeof v === 'object' || k === 'linkage_status') continue
    parts.push(`${k}: ${v}`)
    if (parts.length >= 4) break
  }
  const reasons = Array.isArray(summary.top_skip_reasons) ? summary.top_skip_reasons.map(item => `${item.reason}（${item.count} 项）`).join('；') : ''
  const warnings = Array.isArray(summary.warnings) ? summary.warnings.join('；') : ''
  const notices = [summarizeSkipCategories(summary), reasons, warnings, stepNoticeText(summary), linkageNoticeText(summary)].filter(Boolean).join('；')
  // 提示本身常以句号结尾（后端文案是完整句子），再拼一个句号会变成「……。。」（2026-12-22 浏览器实测）
  return notices ? [notices.replace(/[。；]$/, ''), parts.join('，')].filter(Boolean).join('。') : parts.join('，')
}
/** 步骤级提示（损益调整未结转、离屏产物已自动重建等，后端步骤摘要的顶层 `notices`）。 */
function stepNoticeText(summary: Record<string, unknown>): string {
  return (Array.isArray(summary.notices) ? summary.notices.map(String) : []).join('；')
}
/** 底稿关联的一次性提示（如 D1-1 人工未审数已改为跟随明细，后端 linkage_d1.replaced_notices）。 */
function linkageNoticeText(summary: Record<string, unknown>): string {
  const results = Array.isArray(summary.results) ? summary.results as Array<Record<string, unknown>> : []
  return results.flatMap((r) => (Array.isArray(r.notices) ? r.notices.map(String) : [])).join('；')
}
/** 底稿关联有冲突 / 失败：列出底稿编码与原因，并说明下游步骤已暂停、如何重试（R1.3）。 */
function linkageBlockingText(summary: Record<string, unknown>): string {
  const codes = Array.isArray(summary.blocking_wp_codes) ? summary.blocking_wp_codes.map(String) : []
  if (!codes.length) return ''
  const results = Array.isArray(summary.results) ? summary.results as Array<Record<string, unknown>> : []
  const reasons = results
    .filter((r) => r.status === 'conflict' || r.status === 'failed')
    .map((r) => `${r.wp_code ?? '?'}：${r.reason || (r.status === 'conflict' ? '版本冲突' : '关联失败')}`)
  const detail = reasons.length ? reasons.join('；') : codes.join('、')
  return `${codes.length} 张底稿未关联（${detail}）。依赖它的公式推送、运行时与附注刷新已暂停，未使用旧值；处理后重新执行统一刷新即可。`
}
function fmtTime(iso?: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString('zh-CN', { hour12: false })
}

async function loadStatus(): Promise<void> {
  if (!props.projectId) return
  statusLoading.value = true
  statusError.value = ''
  try {
    const params = props.year != null ? { year: props.year } : {}
    const data: any = await api.get(formulaHub.chainStatus(props.projectId), { params, _silent: true } as any)
    stages.value = Array.isArray(data?.stages) ? data.stages : []
  } catch (e: any) {
    statusError.value = e?.response?.status === 403 ? '无权查看本项目链路状态' : '链路状态读取失败'
  } finally {
    statusLoading.value = false
  }
}

async function loadRuntimeScopes(): Promise<void> {
  if (!props.projectId || props.year == null) return
  try {
    const data: any = await api.get(draftRefresh.scopes, { params: { project_id: props.projectId, year: props.year }, _silent: true } as any)
    runtimeScopes.value = (data?.items || []).filter((i: any) => i.key !== 'report').map((i: any) => ({ key: i.key, label: i.label }))
  } catch {
    runtimeScopes.value = []
  }
}

watch([pickedSteps, pickedScopes, () => props.projectId, () => props.year, () => props.wpId], () => {
  confirmOverwrite.value = false
}, { deep: true })

async function onSubmit(): Promise<void> {
  const applyRuntime = pickedSteps.value.includes('apply_runtime')
  const overwrite = applyRuntime && confirmOverwrite.value
  confirmOverwrite.value = false
  const job = await hub.submit({ steps: pickedSteps.value, runtimeScopes: applyRuntime ? pickedScopes.value : [], confirmOverwrite: overwrite })
  if (job) void loadStatus()
}

async function onQuickRefresh(): Promise<void> {
  const keys = hub.steps.value.filter((s) => s.default && s.key !== 'refresh_notes').map((s) => s.key)
  if (!keys.length) return
  const job = await hub.submit({ steps: keys, runtimeScopes: [], confirmOverwrite: false })
  if (job) void loadStatus()
}

function fmtCell(value: unknown, unit?: string | null): string {
  const num = fmtSourceNumber(value, unit)
  if (num !== null) return num
  const text = typeof value === 'string' ? value : JSON.stringify(value)
  return text.length > 24 ? `${text.slice(0, 24)}…` : text
}

async function loadWpSources(): Promise<void> {
  if (!props.projectId || !props.wpId) return
  const mine = ++wpSourcesSeq
  wpSourcesLoading.value = true
  wpSourcesError.value = ''
  try {
    const params: Record<string, unknown> = { wp_id: props.wpId }
    if (props.year != null) params.year = props.year
    const data: any = await api.get(formulaHub.sources(props.projectId), { params, _silent: true } as any)
    if (mine !== wpSourcesSeq) return
    wpSources.value = Array.isArray(data?.items) ? data.items : []
    wpSourceCode.value = String(data?.wp_code || '')
  } catch (e: any) {
    if (mine !== wpSourcesSeq) return
    wpSources.value = []
    const status = e?.response?.status
    wpSourcesError.value = status === 403 ? '无权查看本底稿的来源' : status === 404 ? '底稿不存在或不属于本项目' : '本底稿来源读取失败'
  } finally {
    if (mine === wpSourcesSeq) wpSourcesLoading.value = false
  }
}

function pickWpSource(row: WpSourceItem): void {
  manualTarget.value = { domain: row.domain, key: row.key, label: row.label }
}

async function loadTbAccounts(): Promise<void> {
  if (!props.projectId || tbAccounts.value.length || tbAccountsLoading.value) return
  tbAccountsLoading.value = true
  try {
    const { rows } = await fetchTrialBalanceRows(props.projectId, { year: props.year ?? null })
    tbAccounts.value = rows.map((r) => ({ code: r.standard_account_code, name: r.account_name || '' }))
  } catch {
    tbAccounts.value = []  // 取不到科目列表时仍可直接输入科目码
  } finally {
    tbAccountsLoading.value = false
  }
}

function onLookup(): void {
  const code = String(lookupCode.value ?? '').trim()
  const company = lookupCompany.value.trim() || '001'
  const domain = ['aje', 'rje'].includes(lookupComponent.value) ? 'adjustment' : 'tb'
  manualTarget.value = { domain, key: `${domain}:${company}:${code}:${lookupComponent.value}`, label: `${code} ${lookupComponent.value}` }
}

watch(() => props.target, () => { manualTarget.value = null })
watch(() => props.sourcePrefixes, () => { showAllWpSources.value = false })
watch(() => [props.wpId, props.year], () => { void loadWpSources() })
watch(() => hub.job.value?.status, (s, old) => {
  if (s === 'succeeded' && old && old !== 'succeeded') {
    void loadStatus()
    void loadWpSources()
    emit('refreshed')
  }
})

onMounted(async () => {
  await Promise.all([loadStatus(), hub.loadSteps().catch(() => undefined), loadRuntimeScopes(), loadWpSources()])
  pickedSteps.value = hub.steps.value.filter((s) => s.default).map((s) => s.key)
  await hub.resume().catch(() => undefined)
})
</script>

<style scoped>
.gt-fhub { padding: 4px 12px 12px; }
.gt-fhub-section { margin-bottom: 14px; }
.gt-fhub-title { display: flex; align-items: center; justify-content: space-between; font-weight: 600;
  font-size: var(--gt-font-size-sm); margin-bottom: 8px; }
/* 窄屏时七张卡片自动换行，不挤成看不清的窄条 */
.gt-fhub-chain { display: grid; grid-template-columns: repeat(auto-fill, minmax(120px, 1fr)); gap: 6px; }
.gt-fhub-stage { border: 1px solid var(--gt-color-border-light); border-radius: 6px; padding: 6px 8px; min-height: 64px; }
.gt-fhub-stage.is-warn { border-color: var(--gt-color-wheat); }
.gt-fhub-stage.is-bad { border-color: var(--gt-color-danger); }
.gt-fhub-stage-name { font-weight: 600; font-size: var(--gt-font-size-xs); }
.gt-fhub-stage-sum, .gt-fhub-stage-run { font-size: 11px; color: var(--gt-color-text-secondary); line-height: 1.5; }
.gt-fhub-steps { display: flex; flex-direction: column; gap: 2px; }
.gt-fhub-dep { font-size: 11px; color: var(--gt-color-text-tertiary); }
.gt-fhub-err { font-size: var(--gt-font-size-xs); color: var(--gt-color-danger); }
.gt-fhub-scopes { margin: 6px 0 0 20px; }
.gt-fhub-actions { display: flex; align-items: center; gap: 8px; margin-top: 8px; flex-wrap: wrap; }
.gt-fhub-hint { font-size: var(--gt-font-size-xs); color: var(--gt-color-text-tertiary); }
.gt-fhub-job { margin-top: 8px; }
.gt-fhub-review { margin: 8px 0; padding: 8px 12px; border: 1px solid var(--el-color-warning-light-5); border-radius: 4px; }
.gt-fhub-review summary { cursor: pointer; font-weight: 600; }
.gt-fhub-review ul { max-height: 220px; overflow: auto; padding-left: 18px; line-height: 1.7; }
.gt-fhub-review strong { margin-right: 8px; }
.gt-fhub-step-table { margin-top: 6px; }
/* 表格单元格按内容换行，行高随内容自动撑开（长报错 / 长口径不再被截成一行省略号） */
.gt-fhub-step-table :deep(.cell) { white-space: normal; word-break: break-all; line-height: 1.5; }
</style>

<template>
  <div class="gt-fvs" data-testid="formula-value-source">
    <div class="gt-fvs-head">
      <span class="gt-fvs-title">🔎 数据来源</span>
      <el-button v-if="trail.length > 1" size="small" link type="primary" data-testid="fvs-back" @click="back">↩ 返回上一级</el-button>
    </div>
    <el-breadcrumb v-if="trail.length > 1" separator="›" class="gt-fvs-trail">
      <el-breadcrumb-item v-for="(t, i) in trail" :key="t.domain + t.key">
        <span class="gt-fvs-crumb" @click="goto(i)">{{ t.label || t.key }}</span>
      </el-breadcrumb-item>
    </el-breadcrumb>
    <div v-if="!current" class="gt-fvs-empty">选中报表行、试算表科目、底稿或附注格后，这里显示数据从哪里来</div>
    <div v-else v-loading="loading">
      <el-alert v-if="errorText" :title="errorText" type="warning" :closable="false" show-icon />
      <template v-else-if="data">
        <div class="gt-fvs-row"><span class="gt-fvs-k">项目</span><span>{{ data.label }}</span></div>
        <div class="gt-fvs-row"><span class="gt-fvs-k">当前值</span><span class="gt-fvs-num" data-testid="fvs-current-value">{{ fmtValue(data.value, data.unit) }}</span></div>
        <div class="gt-fvs-row"><span class="gt-fvs-k">状态</span><span>{{ valueStateLabel(data.provenance) }}</span></div>
        <div v-if="attempt" class="gt-fvs-row">
          <span class="gt-fvs-k">口径</span>
          <span>{{ definitionText }}</span>
        </div>
        <div v-if="attempt?.computed_at" class="gt-fvs-row"><span class="gt-fvs-k">计算时间</span><span>{{ fmtTime(attempt.computed_at) }}</span></div>
        <div v-if="data.run" class="gt-fvs-row"><span class="gt-fvs-k">运行</span><span>{{ runText }}</span></div>
        <div v-if="errorCode" class="gt-fvs-row gt-fvs-err"><span class="gt-fvs-k">失败原因</span><span>{{ errorCode }}</span></div>
        <el-alert v-if="data.legacy" title="这是旧格式的来源记录，只能看到部分信息" type="info" :closable="false" />
        <el-alert v-if="data.inputs_redacted" title="部分来源属于你无权查看的项目，已隐藏" type="info" :closable="false" />
        <div class="gt-fvs-sub">取数明细（{{ inputSummaryText(attempt) }}）</div>
        <el-table :data="data.upstream" size="small" border max-height="320" empty-text="没有取数明细">
          <el-table-column label="来源" min-width="160" show-overflow-tooltip>
            <template #default="{ row }">
              <span>{{ kindLabel(row.kind) }} · {{ row.label }}</span>
            </template>
          </el-table-column>
          <el-table-column label="金额" width="140" align="right">
            <template #default="{ row }">{{ fmtValue(row.value) }}</template>
          </el-table-column>
          <el-table-column label="" width="90" align="center">
            <template #default="{ row }">
              <el-button v-if="row.drillable" size="small" link type="primary" @click="drill(row)">继续追溯</el-button>
              <el-button v-else-if="row.domain === 'four_table'" size="small" link type="primary" @click="openLedger(row)">查四表</el-button>
            </template>
          </el-table-column>
        </el-table>
      </template>
    </div>
  </div>
</template>

<script setup lang="ts">
/**
 * 统一来源面板（spec formula-hub-data-chain-closure R3）：任一值 → 口径 + 取数明细 → 逐级追溯到四表。
 * 数据来自 `GET /formula-hub/source`；展示格式复用 `utils/provenanceDisplay`（与报表 / 附注来源同一份）。
 */
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '@/services/apiProxy'
import { formulaHub } from '@/services/apiPaths/formula'
import { fmtSourceNumber, runStatusText } from './sourceValueFormat'
import { attemptErrorCode, inputSummaryText, valueStateLabel, type FinalValueProvenance } from '@/utils/provenanceDisplay'
import type { ValueSourceTarget } from '../composables/useFormulaHubRefresh'

interface UpstreamNode {
  kind: string
  label: string
  value: unknown
  source_ref: string | null
  domain: string | null
  key: string | null
  drillable: boolean
}

interface SourcePayload {
  domain: string
  key: string
  label: string
  value: unknown
  /** 显示单位（后端按值绑定反查）：缺省金额；count 笔数 / ratio 比率 / bool 是否 */
  unit?: string | null
  provenance: FinalValueProvenance | null
  legacy: boolean
  inputs_redacted: boolean
  run: { trigger?: string; status?: string; started_at?: string | null } | null
  upstream: UpstreamNode[]
}

const props = defineProps<{ projectId?: string; year?: number | null; target?: ValueSourceTarget | null }>()
const router = useRouter()

const trail = ref<ValueSourceTarget[]>([])
const data = ref<SourcePayload | null>(null)
const loading = ref(false)
const errorText = ref('')
let seq = 0

const current = computed(() => trail.value[trail.value.length - 1] || null)
const attempt = computed(() => data.value?.provenance?.applied_attempt || data.value?.provenance?.last_calculation || null)
const errorCode = computed(() => attemptErrorCode(attempt.value))
const definitionText = computed(() => {
  const a: any = attempt.value
  if (!a) return '—'
  const s = a.definition_snapshot || {}
  // 推送规则的快照是整条规则：口径取来源公式 / 说明（formula-hub §8.6）
  const rule = s.rule || s.formula || s.source?.expression || s.source?.formula_text || ''
  return rule ? String(rule) : `${a.definition_ref?.kind || ''} · v${a.definition_version || 1} · ${a.definition_layer || ''}`
})
const runText = computed(() => {
  const r = data.value?.run
  if (!r) return '—'
  return [TRIGGER_LABELS[r.trigger || ''] || r.trigger, r.status ? runStatusText(r.status) : '',
    r.started_at ? fmtTime(r.started_at) : ''].filter(Boolean).join(' · ')
})

const TRIGGER_LABELS: Record<string, string> = {
  recalc_unadjusted: '重算未审数', recalc_adjustments: '重算调整列', recalc_audited: '重算审定数',
  publish_to_tb: '底稿发布到试算表', audited_table_runtime: '公式运行时审定表', table_linkage: '底稿表间关联',
}
const KIND_LABELS: Record<string, string> = {
  TB_BALANCE: '余额表', ADJUSTMENT: '调整分录', TB_COMPONENT: '试算表分量', TB: '试算表', WP_ROW: '底稿明细行',
  WP_PUBLISH: '底稿发布', FOUR_TABLE: '四表', DERIVED: '派生', FORMULA: '公式',
  MANUAL: '手工录入', WP_TABLE: '底稿明细表', HINT: '说明',
}

function kindLabel(kind: string): string {
  return KIND_LABELS[kind] || kind
}

function fmtValue(value: unknown, unit?: string | null): string {
  if (value != null && typeof value === 'object') {
    return Object.entries(value as Record<string, unknown>).map(([k, v]) => `${k} ${fmtValue(v)}`).join('；')
  }
  return fmtSourceNumber(value, unit) ?? String(value)
}

function fmtTime(iso: string): string {
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString('zh-CN', { hour12: false })
}

async function load(): Promise<void> {
  const target = current.value
  if (!target || !props.projectId) return
  const mine = ++seq
  loading.value = true
  errorText.value = ''
  try {
    const params: Record<string, unknown> = { domain: target.domain, key: target.key }
    if (props.year != null) params.year = props.year
    const res = await api.get<SourcePayload>(formulaHub.source(props.projectId), { params, _silent: true } as any)
    if (mine === seq) data.value = res
  } catch (e: any) {
    if (mine !== seq) return
    data.value = null
    const status = e?.response?.status
    const detail = e?.response?.data?.detail ?? e?.response?.data?.message
    errorText.value = status === 403 ? '无权查看该来源'
      : typeof detail === 'string' ? detail : '来源读取失败'
  } finally {
    if (mine === seq) loading.value = false
  }
}

function drill(row: UpstreamNode): void {
  if (!row.domain || !row.key) return
  trail.value = [...trail.value, { domain: row.domain, key: row.key, label: row.label }]
}

function back(): void {
  trail.value = trail.value.slice(0, -1)
}

function goto(index: number): void {
  trail.value = trail.value.slice(0, index + 1)
}

function openLedger(row: UpstreamNode): void {
  if (!props.projectId || !row.key) return
  void router.push({ path: `/projects/${props.projectId}/ledger`, query: { account: row.key, year: props.year ?? undefined } })
}

watch(() => props.target, (t) => {
  trail.value = t ? [{ ...t }] : []
}, { immediate: true })

watch(current, () => { void load() }, { immediate: true })

defineExpose({ trail })
</script>

<style scoped>
.gt-fvs { padding: 8px 12px; border-top: 1px solid var(--gt-color-border-light); }
.gt-fvs-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 6px; }
.gt-fvs-title { font-weight: 600; font-size: var(--gt-font-size-sm); }
.gt-fvs-trail { margin-bottom: 6px; }
.gt-fvs-crumb { cursor: pointer; font-size: var(--gt-font-size-xs); }
.gt-fvs-empty { color: var(--gt-color-text-placeholder); font-size: var(--gt-font-size-xs); padding: 8px 0; }
.gt-fvs-row { display: flex; gap: 8px; font-size: var(--gt-font-size-xs); line-height: 1.8; }
.gt-fvs-k { color: var(--gt-color-text-tertiary); width: 64px; flex-shrink: 0; }
.gt-fvs-num { font-weight: 600; color: var(--gt-color-primary); }
.gt-fvs-err { color: var(--gt-color-danger); }
.gt-fvs-sub { margin: 8px 0 4px; font-size: var(--gt-font-size-xs); color: var(--gt-color-text-secondary); }
</style>

<template>
  <el-tooltip
    placement="bottom"
    :show-after="350"
    :hide-after="0"
    popper-class="gt-report-provenance-tooltip__popper"
    @before-show="loadProvenance"
  >
    <template #content>
      <div class="gt-report-provenance">
        <div v-if="loading" class="gt-report-provenance__state">正在读取来源……</div>
        <div v-else-if="errorMessage" class="gt-report-provenance__state gt-report-provenance__state--warning">{{ errorMessage }}</div>
        <template v-else-if="payload">
          <div v-if="formulaText" class="gt-report-provenance__row">
            <span class="gt-report-provenance__label">公式</span>
            <span class="gt-report-provenance__formula">{{ formulaText }}</span>
          </div>
          <div class="gt-report-provenance__row">
            <span class="gt-report-provenance__label">最终状态</span>
            <span>{{ valueStateLabel }}</span>
          </div>
          <div class="gt-report-provenance__row">
            <span class="gt-report-provenance__label">当前值</span>
            <span>{{ payload.value == null ? '空' : payload.value }}</span>
          </div>
          <div v-if="payload.legacy" class="gt-report-provenance__state gt-report-provenance__state--warning">历史存量行，尚无来源信封</div>
          <template v-if="payload.envelope">
            <div class="gt-report-provenance__row">
              <span class="gt-report-provenance__label">定义</span>
              <span>{{ definitionText }}</span>
            </div>
            <div class="gt-report-provenance__row">
              <span class="gt-report-provenance__label">最近计算</span>
              <span>{{ calculationText }}</span>
            </div>
            <!-- R1.1 失败原因：后端早已存了稳定错误码，改造前前端一条都不显示，用户只看到「失败」 -->
            <div v-if="errorCodeText" class="gt-report-provenance__row" data-testid="provenance-error-code">
              <span class="gt-report-provenance__label">失败原因</span>
              <span class="gt-report-provenance__state--warning">{{ errorCodeText }}</span>
            </div>
            <!-- R1.2 运行级错误：与单格失败原因分行，二者不是同一层 -->
            <div v-if="runErrorText" class="gt-report-provenance__row" data-testid="provenance-run-error">
              <span class="gt-report-provenance__label">运行错误</span>
              <span class="gt-report-provenance__state--warning">{{ runErrorText }}</span>
            </div>
            <div class="gt-report-provenance__row">
              <span class="gt-report-provenance__label">输入摘要</span>
              <span>{{ inputText }}</span>
            </div>
            <!-- R1.3 逐项取数明细：回答「这个数到底取了哪些数」 -->
            <div v-if="inputRows.length" class="gt-report-provenance__inputs" data-testid="provenance-inputs">
              <div v-for="(item, idx) in inputRows" :key="idx" class="gt-report-provenance__input">
                <span class="gt-report-provenance__input-label" :title="item.sourceRef">{{ item.label }}</span>
                <span class="gt-report-provenance__input-value">{{ item.value }}</span>
              </div>
              <div v-if="hiddenInputCount" class="gt-report-provenance__input-more">
                另有 {{ hiddenInputCount }} 项未展示
              </div>
            </div>
            <!-- R1.4 截断与脱敏可同时出现，分别提示（改造前截断只混在摘要文本里） -->
            <div v-if="lastAttempt?.inputs_truncated" class="gt-report-provenance__state gt-report-provenance__state--warning" data-testid="provenance-truncated">输入项过多，展示已截断</div>
            <div v-if="payload.inputs_redacted" class="gt-report-provenance__state gt-report-provenance__state--warning">部分跨项目输入因权限已脱敏</div>
          </template>
          <div v-if="staleText" class="gt-report-provenance__state gt-report-provenance__state--warning" data-testid="provenance-stale">{{ staleText }}</div>
        </template>
        <div v-else class="gt-report-provenance__state">暂无来源信封</div>
      </div>
    </template>
    <span class="gt-report-provenance__trigger"><slot /></span>
  </el-tooltip>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { api } from '@/services/apiProxy'
import { fmtDateTime } from '@/utils/formatters'
// 展示格式化与附注侧 CellTraceDialog 共用一份（两处读的是同一个后端来源信封契约）
import {
  CALCULATION_FAILED,
  CALCULATION_SUCCEEDED,
  attemptErrorCode,
  hiddenInputCount as sharedHiddenInputCount,
  inputSummaryText,
  provenanceInputRows,
  runErrorText as sharedRunErrorText,
  staleText as sharedStaleText,
  valueStateLabel as sharedValueStateLabel,
  type FinalValueProvenance,
} from '@/utils/provenanceDisplay'

interface ProvenancePayload {
  value?: string | number | null
  envelope?: FinalValueProvenance | null
  /** 本行关联的那次报表生成运行；`error_summary` 是运行级错误（与单格 error_code 不同层） */
  run?: {
    status?: string
    error_summary?: string | null
    failed_rows?: number | null
    trigger?: string | null
  } | null
  stale?: boolean
  /** 过期原因稳定码与中文（`report_freshness.STALE_REASONS`）；未过期为 null */
  stale_reason?: string | null
  stale_reason_label?: string | null
  legacy?: boolean
  computed_by_label?: string | null
  inputs_redacted?: boolean
}

const props = defineProps<{
  projectId: string
  year: number | null
  reportType: string
  rowCode: string
  attemptId?: string | null
  formula?: string | null
}>()

const cache = new Map<string, ProvenancePayload>()
const pending = new Map<string, Promise<ProvenancePayload>>()
const payload = ref<ProvenancePayload | null>(null)
const loading = ref(false)
const errorMessage = ref('')

const key = computed(() => `${props.projectId}|${props.year ?? ''}|${props.reportType}|${props.rowCode}|${props.attemptId || 'legacy'}`)
const formulaText = computed(() => (props.formula || '').trim())

const valueStateLabel = computed(() => sharedValueStateLabel(
  payload.value?.envelope, payload.value?.legacy ? '历史值' : '暂无状态'))

const lastAttempt = computed(() => payload.value?.envelope?.last_calculation || null)
const definitionText = computed(() => {
  const attempt = lastAttempt.value
  if (!attempt) return '暂无'
  const ref = attempt.definition_ref
  const refText = ref?.id ? `${ref.kind || '定义'} · ${ref.id}` : '未记录定义引用'
  return `${refText} · v${attempt.definition_version ?? '—'} · ${attempt.definition_layer || '—'}`
})

const calculationText = computed(() => {
  const attempt = lastAttempt.value
  if (!attempt) return '暂无计算记录'
  const status = attempt.calculation_status === CALCULATION_SUCCEEDED ? '成功' : attempt.calculation_status === CALCULATION_FAILED ? '失败' : '跳过'
  const time = attempt.computed_at ? fmtDateTime(attempt.computed_at) : '时间未知'
  const actor = payload.value?.computed_by_label ? ` · ${payload.value.computed_by_label}` : ''
  return `${status} · ${time}${actor}`
})

const inputText = computed(() => inputSummaryText(lastAttempt.value))
/** 这一格算失败 / 跳过时的稳定错误码（R1.1）。 */
const errorCodeText = computed(() => attemptErrorCode(lastAttempt.value))
/** 运行级错误摘要（R1.2）：报表的失败计数字段是 `failed_rows`。 */
const runErrorText = computed(() => sharedRunErrorText({
  errorSummary: payload.value?.run?.error_summary,
  failedCount: payload.value?.run?.failed_rows,
}))
/** 逐项取数明细（R1.3）。 */
const inputRows = computed(() => provenanceInputRows(lastAttempt.value))
const hiddenInputCount = computed(() => sharedHiddenInputCount(lastAttempt.value, inputRows.value.length))
/** 过期提示（R2.5）：带具体类别。 */
const staleText = computed(() => sharedStaleText(
  payload.value?.stale, payload.value?.stale_reason_label, payload.value?.stale_reason))

async function loadProvenance() {
  if (!props.projectId || props.year == null || !props.rowCode) return
  const cacheKey = key.value
  errorMessage.value = ''
  if (cache.has(cacheKey)) {
    payload.value = cache.get(cacheKey) || null
    return
  }
  let request = pending.get(cacheKey)
  if (!request) {
    request = api.get(
      `/api/reports/${encodeURIComponent(props.projectId)}/${props.year}/${encodeURIComponent(props.reportType)}/rows/${encodeURIComponent(props.rowCode)}/provenance`,
      { _silent: true } as any,
    ) as Promise<ProvenancePayload>
    pending.set(cacheKey, request)
  }
  loading.value = true
  try {
    const result = await request
    cache.set(cacheKey, result)
    payload.value = result
  } catch (error: any) {
    const status = error?.response?.status
    errorMessage.value = status === 403 ? '无权查看该来源' : '来源暂时无法读取'
    payload.value = null
  } finally {
    pending.delete(cacheKey)
    loading.value = false
  }
}
</script>

<style scoped>
.gt-report-provenance__trigger {
  display: inline-flex;
  align-items: center;
  border-bottom: 1px dashed var(--el-color-primary);
  cursor: help;
}
.gt-report-provenance {
  min-width: 280px;
  max-width: 390px;
  font-size: 12px;
  line-height: 1.7;
}
.gt-report-provenance__row {
  display: flex;
  gap: 8px;
}
.gt-report-provenance__label {
  flex: 0 0 64px;
  color: #a3c8ff;
  white-space: nowrap;
}
.gt-report-provenance__formula {
  max-width: 290px;
  word-break: break-all;
  font-family: 'Consolas', 'Courier New', monospace;
}
.gt-report-provenance__state--warning {
  color: #e6a23c;
}
.gt-report-provenance__inputs {
  margin: 2px 0 0 72px;
  padding-left: 8px;
  border-left: 1px solid rgba(255, 255, 255, 0.18);
  max-height: 168px;
  overflow-y: auto;
}
.gt-report-provenance__input {
  display: flex;
  gap: 8px;
  justify-content: space-between;
}
.gt-report-provenance__input-label {
  color: #cfd8e3;
  word-break: break-all;
}
.gt-report-provenance__input-value {
  flex: 0 0 auto;
  font-family: 'Consolas', 'Courier New', monospace;
}
.gt-report-provenance__input-more {
  color: #a3c8ff;
}
</style>

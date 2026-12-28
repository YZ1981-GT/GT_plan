<!--
  公式调试/模拟器面板（spec: formula-management-deep-optimization · R3）。
  输入公式 → 点击调试运行 → 展示逐步 trace + 错误高亮。
  嵌入 FormulaEditDialog 底部。
-->
<template>
  <div class="gt-fd-panel">
    <div class="gt-fd-header">
      <span class="gt-fd-title">调试运行</span>
      <!-- autoRun 模式下面板自动试算，手动按钮冗余（spec formula-ux-improvement-batch D1） -->
      <el-button v-if="!autoRun" size="small" type="primary" :loading="running" @click="onRun" :disabled="!formula?.trim()">
        {{ running ? '运行中...' : '调试运行' }}
      </el-button>
      <el-tag v-if="autoRun && running" size="small" type="info">计算中...</el-tag>
      <el-button v-if="result" size="small" @click="result = null">清除结果</el-button>
    </div>

    <!-- autoRun 下年度缺失不调度请求，只常驻提示 -->
    <div v-if="autoRunYearMissing" class="gt-fd-errors" data-testid="formula-debug-year-missing">
      <div class="gt-fd-error-item">
        <span style="color: var(--gt-color-wheat);"></span> {{ MISSING_AUDIT_YEAR_MESSAGE }}，无法试算
      </div>
    </div>

    <!-- 输入区（可外部传入或手动输入） -->
    <div v-if="showInput" class="gt-fd-input">
      <el-input v-model="localFormula" type="textarea" :rows="2" placeholder="输入公式，如 TB(&quot;1001&quot;, &quot;未审数&quot;) + ROW(&quot;1&quot;)" />
    </div>

    <!-- 结果区 -->
    <div v-if="result" class="gt-fd-result">
      <!-- 计算结果 -->
      <div class="gt-fd-value-bar" :class="{ 'gt-fd-ok': result.ok, 'gt-fd-error': !result.ok }">
        <span class="gt-fd-value-label">结果：</span>
        <span v-if="result.ok" class="gt-fd-value">{{ result.value ?? '—' }}</span>
        <span v-else class="gt-fd-value gt-fd-error-text">—</span>
        <el-tag :type="result.ok ? 'success' : 'danger'" size="small" style="margin-left: 8px;">
          {{ result.state }}
        </el-tag>
      </div>

      <div v-if="original" class="gt-fd-comparison">
        <span>原公式：<code>{{ originalFormula }}</code></span>
        <span>{{ original.ok ? `原公式试算 ${original.value ?? '—'}` : '原公式试算失败，无法比较' }}</span>
        <strong v-if="difference !== null">差额 {{ difference }}</strong>
      </div>

      <!-- 错误信息 -->
      <div v-if="failureReason(result)" class="gt-fd-errors" data-testid="formula-debug-failure-reason">
        <div class="gt-fd-error-item">
          <span style="color: var(--gt-color-danger);">!</span> 失败原因：{{ failureReason(result) }}
        </div>
      </div>
      <div v-if="result.errors?.length" class="gt-fd-errors">
        <div v-for="(err, i) in result.errors" :key="i" class="gt-fd-error-item">
          <span style="color: var(--gt-color-danger);">!</span> {{ err }}
        </div>
      </div>

      <!-- 警告信息 -->
      <div v-if="result.warnings?.length" class="gt-fd-warnings">
        <div v-for="(w, i) in result.warnings" :key="i" class="gt-fd-warn-item">
          <span style="color: var(--gt-color-wheat);"></span> {{ w }}
        </div>
      </div>

      <!-- Trace 树形展示 -->
      <div v-if="result.trace?.length" class="gt-fd-trace">
        <div class="gt-fd-trace-title">求值轨迹（{{ result.trace.length }} 步）</div>
        <div class="gt-fd-trace-list">
          <div v-for="(step, i) in result.trace" :key="i" class="gt-fd-trace-step" :class="{ 'gt-fd-trace-error': isErrorStep(step) }">
            <span class="gt-fd-trace-idx">{{ i + 1 }}.</span>
            <code class="gt-fd-trace-text">{{ step }}</code>
          </div>
        </div>
      </div>

      <!-- 上下文摘要 -->
      <div v-if="result.context_summary" class="gt-fd-ctx">
        <span class="gt-fd-ctx-title">加载的数据：</span>
        <el-tag v-if="result.context_summary.tb_accounts" size="small" type="info" effect="plain">
          试算表 {{ result.context_summary.tb_accounts }} 科目
        </el-tag>
        <el-tag v-if="result.context_summary.report_rows" size="small" type="info" effect="plain">
          报表 {{ result.context_summary.report_rows }} 行
        </el-tag>
        <el-tag v-if="result.context_summary.note_sections" size="small" type="info" effect="plain">
          附注 {{ result.context_summary.note_sections }} 节
        </el-tag>
        <el-tag v-if="result.context_summary.wp_codes" size="small" type="info" effect="plain">
          底稿 {{ result.context_summary.wp_codes }} 个
        </el-tag>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onBeforeUnmount } from 'vue'
import { api } from '@/services/apiProxy'
import { formulaDebug } from '@/services/apiPaths/formula'
import { toDecimal } from '@/utils/decimal'
import { formulaErrorText } from '@/composables/formula/useFormulaSettings'
import { MISSING_AUDIT_YEAR_MESSAGE } from '@/composables/useProjectAuditYear'

const props = defineProps<{
  /** 外部传入的公式文本（来自 FormulaEditDialog 的编辑区） */
  formula?: string
  originalFormula?: string
  projectId?: string
  /** 审计年度；项目没填为 null ⇒ 运行时在面板里提示去填 */
  year?: number | null
  scope?: string
  /** 是否显示内置输入框（嵌入 FormulaEditDialog 时 = false，独立使用时 = true） */
  showInput?: boolean
  /** spec formula-ux-improvement-batch R1：true 时公式变化防抖后自动试算（嵌入编辑对话框用） */
  autoRun?: boolean
  /** 自动试算的防抖毫秒数 */
  debounceMs?: number
}>()

const emit = defineEmits<{
  ran: [result: any]
}>()

const localFormula = ref('')
const running = ref(false)
const result = ref<any>(null)
const original = ref<{ ok: boolean; value?: string | number } | null>(null)
const difference = computed(() => {
  if (!original.value?.ok || !result.value?.ok) return null
  try {
    const before = toDecimal(original.value.value)
    const after = toDecimal(result.value.value)
    if (!before || !after) return null
    const delta = after.minus(before).toString()
    return delta.startsWith('-') || delta === '0' ? delta : `+${delta}`
  } catch {
    return null
  }
})

// 自动试算的防抖 timer 与请求序号：卸载/新请求时清旧 timer，过期响应以序号判弃（spec formula-ux-improvement-batch D1）
let debounceTimer: ReturnType<typeof setTimeout> | null = null
let reqSeq = 0

// 外部 formula 变化时同步
watch(() => props.formula, (v) => {
  if (v !== undefined) localFormula.value = v
}, { immediate: true })

// autoRun：公式变化时防抖调度自动试算（projectId / 年度 / 公式有效性在 onRun 内把关）
// immediate：挂载即调度一次——编辑对话框打开时公式已有值，用户不改也应看到试算结果
watch(() => [props.formula, props.originalFormula, props.autoRun, props.projectId, props.year, props.scope] as const, () => {
  reqSeq++
  running.value = false
  result.value = null
  original.value = null
  if (debounceTimer) clearTimeout(debounceTimer)
  if (!props.autoRun) return
  // 年度缺失不调度：模板里常驻提示（autoRunYearMissing），避免每次编辑刷同一提示
  if (props.year == null) return
  debounceTimer = setTimeout(() => { debounceTimer = null; onRun() }, props.debounceMs ?? 800)
}, { immediate: true })

onBeforeUnmount(() => {
  if (debounceTimer) clearTimeout(debounceTimer)
})

const formula = computed(() => props.formula ?? localFormula.value)

// autoRun 下年度缺失不调度（避免每次编辑都刷一次同样的提示），改由模板常驻说明文字告知
const autoRunYearMissing = computed(() => !!props.autoRun && props.projectId && props.year == null)

async function onRun() {
  const f = formula.value?.trim()
  if (!f || !props.projectId) return
  if (props.year == null) {
    // 项目没填审计年度：在面板里说明原因（原先静默不动，按钮像坏了）
    result.value = { ok: false, state: 'error', errors: [MISSING_AUDIT_YEAR_MESSAGE], trace: [] }
    return
  }

  const my = ++reqSeq
  running.value = true
  result.value = null
  try {
    // 错误由本面板自己显示：请求带 _silent，免得全局拦截器先弹一次
    const evaluate = (expression: string) => api.post<any>(formulaDebug.run(), {
      formula: expression,
      project_id: props.projectId,
      year: props.year,
      scope: props.scope || 'report',
    }, { _silent: true } as any)
    const baseline = props.originalFormula?.trim()
    const [data, previous] = await Promise.all([
      evaluate(f),
      baseline && baseline !== f ? evaluate(baseline).catch(() => ({ ok: false })) : null,
    ])
    // 期间又发了新请求 ⇒ 本响应已过期，丢弃（以最后一次输入为准）
    if (my !== reqSeq) return
    original.value = previous
    result.value = data
    emit('ran', data)
  } catch (e: any) {
    // 原先写 handleApiError(e, { silent: true }) || '请求失败'：它的第二参是上下文文案、返回 void ⇒
    // 弹一条「[object Object]：…」提示，面板里永远只剩「请求失败」，真实原因丢了（spec formula-fetch-followup 7.2）
    if (my !== reqSeq) return
    result.value = {
      ok: false,
      state: 'error',
      errors: [formulaErrorText(e, '调试运行失败')],
      trace: [],
    }
  } finally {
    // 只有最新请求负责收 running 状态，过期请求不覆盖
    if (my === reqSeq) running.value = false
  }
}

function failureReason(value: any): string | null {
  if (!value) return null
  if (value.error) return String(value.error)
  const errors = Array.isArray(value.errors) ? value.errors.filter(Boolean) : []
  if (errors.length) return errors.join('；')
  return value.ok === false ? '公式执行失败' : null
}

function isErrorStep(step: string) {
  return step.includes('错误') || step.includes('Error') || step.includes('失败')
}
</script>

<style scoped>
.gt-fd-panel { border: 1px solid var(--gt-color-border-light); border-radius: 6px; padding: 10px; background: var(--gt-bg-overlay); }
.gt-fd-header { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }
.gt-fd-title { font-weight: 600; font-size: var(--gt-font-size-sm); }
.gt-fd-input { margin-bottom: 8px; }
.gt-fd-comparison { display: flex; gap: 12px; flex-wrap: wrap; overflow-wrap: anywhere; font-variant-numeric: tabular-nums; }
.gt-fd-value-bar { display: flex; align-items: center; gap: 6px; padding: 6px 10px; border-radius: 4px; margin-bottom: 6px; }
.gt-fd-ok { background: var(--gt-bg-success-light, #f0f9eb); }
.gt-fd-error { background: var(--gt-bg-danger-light, #fef0f0); }
.gt-fd-value-label { font-size: var(--gt-font-size-sm); color: var(--gt-color-text-secondary); }
.gt-fd-value { font-size: 18px; font-weight: 700; font-variant-numeric: tabular-nums; }
.gt-fd-error-text { color: var(--gt-color-danger); }
.gt-fd-errors, .gt-fd-warnings { margin-bottom: 6px; }
.gt-fd-error-item, .gt-fd-warn-item { font-size: var(--gt-font-size-xs); padding: 2px 0; }
.gt-fd-trace { margin-top: 6px; }
.gt-fd-trace-title { font-size: var(--gt-font-size-xs); font-weight: 600; color: var(--gt-color-text-secondary); margin-bottom: 4px; }
.gt-fd-trace-list { max-height: 200px; overflow-y: auto; }
.gt-fd-trace-step { font-size: var(--gt-font-size-xs); padding: 2px 4px; border-left: 2px solid var(--gt-color-border-light); margin-bottom: 1px; display: flex; gap: 4px; }
.gt-fd-trace-idx { color: var(--gt-color-text-placeholder); min-width: 24px; }
.gt-fd-trace-text { word-break: break-all; }
.gt-fd-trace-error { border-left-color: var(--gt-color-danger); background: var(--gt-bg-danger-light, #fef0f0); }
.gt-fd-ctx { display: flex; align-items: center; gap: 6px; margin-top: 6px; flex-wrap: wrap; }
.gt-fd-ctx-title { font-size: var(--gt-font-size-xs); color: var(--gt-color-text-tertiary); }
</style>

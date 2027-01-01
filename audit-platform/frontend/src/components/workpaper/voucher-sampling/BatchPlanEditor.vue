<template>
  <div class="plan-editor" data-testid="batch-plan-editor">
    <template v-if="walkthrough">
      <label class="plan-field">
        <span>穿行笔数</span>
        <el-input-number :model-value="modelValue.sample_size ?? undefined" :min="0" :max="200" size="small"
          :disabled="disabled" @update:model-value="(v: number | undefined) => set('sample_size', v ?? null)" />
      </label>
    </template>
    <template v-else>
      <label class="plan-field">
        <span>方法</span>
        <el-select :model-value="modelValue.method" size="small" style="width: 110px" :disabled="disabled"
          @update:model-value="(v: Method) => set('method', v)">
          <el-option label="MUS" value="mus" />
          <el-option label="随机" value="random" />
        </el-select>
      </label>
      <label class="plan-field">
        <span>风险等级</span>
        <el-select :model-value="modelValue.risk" size="small" style="width: 80px" :disabled="disabled"
          @update:model-value="(v: Risk) => set('risk', v)">
          <el-option label="低" value="low" />
          <el-option label="中" value="medium" />
          <el-option label="高" value="high" />
        </el-select>
      </label>
      <label class="plan-field">
        <span>代表性样本笔数</span>
        <el-input-number :model-value="modelValue.sample_size ?? undefined" :min="0" :max="200" size="small"
          placeholder="按样本量表" :disabled="disabled"
          @update:model-value="(v: number | undefined) => set('sample_size', v ?? null)" />
      </label>
      <label class="plan-field">
        <span>关键项目阈值系数（%）</span>
        <el-input-number :model-value="Math.round(modelValue.key_ratio * 100)" :min="1" :max="100" size="small"
          :disabled="disabled" @update:model-value="(v: number | undefined) => set('key_ratio', (v ?? 50) / 100)" />
      </label>
      <label class="plan-field">
        <span>关键项目上限笔数</span>
        <el-input-number :model-value="modelValue.key_cap" :min="0" :max="100" size="small" :disabled="disabled"
          @update:model-value="(v: number | undefined) => set('key_cap', v ?? 0)" />
      </label>
      <label class="plan-field" title="项目没有录实际执行的重要性时，关键项目取金额最大的 N 笔">
        <span>无重要性时取前 N 笔</span>
        <el-input-number :model-value="modelValue.key_top_n" :min="0" :max="100" size="small" :disabled="disabled"
          @update:model-value="(v: number | undefined) => set('key_top_n', v ?? 0)" />
      </label>
    </template>
    <label v-if="showClosing" class="plan-field" data-testid="batch-plan-closing">
      <span>排除结转损益凭证</span>
      <el-switch :model-value="modelValue.exclude_closing === true" size="small" :disabled="disabled"
        @update:model-value="(v: string | number | boolean) => set('exclude_closing', !!v)" />
    </label>
    <label class="plan-field">
      <span>随机种子</span>
      <el-input-number :model-value="modelValue.seed ?? undefined" :min="0" :max="2147483646" :controls="false"
        size="small" placeholder="留空随机" style="width: 120px" :disabled="disabled"
        @update:model-value="(v: number | undefined) => set('seed', v ?? null)" />
    </label>
    <div v-if="cutoff" class="plan-cutoff" data-testid="batch-plan-cutoff">
      <label class="plan-field">
        <span>截止日</span>
        <el-date-picker :model-value="cutoff.cutoff_date || undefined" type="date" value-format="YYYY-MM-DD"
          size="small" style="width: 140px" placeholder="项目审计期末" :clearable="false" :disabled="disabled"
          @update:model-value="(v: string | undefined) => setCutoff('cutoff_date', v || '')" />
      </label>
      <label class="plan-field">
        <span>前 N 天</span>
        <el-input-number :model-value="cutoff.days_before" :min="1" :max="60" size="small" :disabled="disabled"
          @update:model-value="(v: number | undefined) => setCutoff('days_before', v ?? 5)" />
      </label>
      <label class="plan-field">
        <span>后 M 天</span>
        <el-input-number :model-value="cutoff.days_after" :min="1" :max="60" size="small" :disabled="disabled"
          @update:model-value="(v: number | undefined) => setCutoff('days_after', v ?? 5)" />
      </label>
      <label class="plan-field">
        <span>窗口取侧</span>
        <span v-if="sideFixed" class="plan-fixed" data-testid="batch-plan-side-fixed">
          {{ SIDE_LABELS[cutoff.window_side] }}（本表固定）
        </span>
        <el-select v-else :model-value="cutoff.window_side" size="small" style="width: 110px" :disabled="disabled"
          @update:model-value="(v: WindowSide) => setCutoff('window_side', v)">
          <el-option label="截止日前" value="pre" />
          <el-option label="截止日后" value="post" />
          <el-option label="两侧" value="both" />
        </el-select>
      </label>
      <label class="plan-field">
        <span>排除结转损益凭证</span>
        <el-switch :model-value="cutoff.exclude_closing" size="small" :disabled="disabled"
          @update:model-value="(v: string | number | boolean) => setCutoff('exclude_closing', !!v)" />
      </label>
      <label class="plan-field">
        <span>金额下限</span>
        <el-input-number :model-value="cutoff.amount_min" :min="0" :precision="2" :controls="false" size="small"
          style="width: 120px" :disabled="disabled"
          @update:model-value="(v: number | undefined) => setCutoff('amount_min', v ?? 0)" />
      </label>
    </div>
    <p v-if="lastPlan" class="plan-hint">已沿用这张表上次确认写入的参数。</p>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import {
  SIDE_LABELS, isSideFixed, isWalkthrough,
  type CutoffDraft, type Method, type PlanDraft, type PlanTarget, type Risk, type WindowSide,
} from './batchPlanModel'

const props = defineProps<{ target: PlanTarget; modelValue: PlanDraft; disabled?: boolean }>()
const emit = defineEmits<{ (e: 'update:modelValue', value: PlanDraft): void }>()

const walkthrough = computed(() => isWalkthrough(props.target))
const sideFixed = computed(() => isSideFixed(props.target))
const cutoff = computed(() => props.modelValue.cutoff)
/** 损益类非截止表（后端 rule.closing_default）才给开关；截止表用截止区里那一个。 */
const showClosing = computed(() => !cutoff.value && props.target.rule?.closing_default === true)
const lastPlan = computed(() => !!props.target.last_plan)

function set<K extends keyof PlanDraft>(key: K, value: PlanDraft[K]) {
  emit('update:modelValue', { ...props.modelValue, [key]: value })
}
function setCutoff<K extends keyof CutoffDraft>(key: K, value: CutoffDraft[K]) {
  if (!props.modelValue.cutoff) return
  emit('update:modelValue', { ...props.modelValue, cutoff: { ...props.modelValue.cutoff, [key]: value } })
}
</script>

<style scoped>
.plan-editor {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 16px;
  padding: 8px 10px;
  font-size: 12px;
  background: var(--gt-color-fill-lighter, #fafafa);
  border-radius: 4px;
}
.plan-cutoff {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 16px;
  width: 100%;
  padding-top: 6px;
  border-top: 1px dashed var(--gt-color-border-lighter, #ebeef5);
}
.plan-field {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--gt-color-text-secondary, #606266);
}
.plan-fixed { color: var(--gt-color-text-regular, #303133); }
.plan-hint {
  width: 100%;
  margin: 0;
  color: var(--gt-color-text-tertiary, #909399);
}
</style>

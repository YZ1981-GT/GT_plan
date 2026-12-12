<!--
  AdjustmentLineDims — 调整分录行的明细维度（spec adjustment-detail-dimensions）。

  按科目向后端要这一科目需要的维度（往来单位 / 项目 / 类别 / 账龄段 / 计提方式，显示名按科目登记）与候选值，
  点「明细」在弹层里逐项选或直接录入列表外的值。公式中枢按这些维度把已审批调整推到底稿审定表 / 明细表的
  具体客户、类别、账龄段；明细表里没有的客户 / 类别会动态插行。
-->
<template>
  <span class="gt-adj-dims">
    <span v-if="!accountCode" class="gt-adj-dims-empty">先选科目</span>
    <span v-else-if="loading" class="gt-adj-dims-empty">读取中…</span>
    <span v-else-if="!specs.length" class="gt-adj-dims-empty" title="该科目没登记需要的明细维度">—</span>
    <el-popover v-else v-model:visible="open" placement="bottom-end" :width="320" trigger="click">
      <template #reference>
        <el-button size="small" link :type="summary ? 'primary' : 'warning'" data-testid="adj-line-dims-btn">
          {{ summary || '填明细' }}
        </el-button>
      </template>
      <div class="gt-adj-dims-pop" data-testid="adj-line-dims-pop">
        <div class="gt-adj-dims-tip">{{ hint }}</div>
        <div v-for="spec in specs" :key="spec.key" class="gt-adj-dims-row">
          <span class="gt-adj-dims-label">{{ spec.label }}</span>
          <el-select :model-value="modelValue?.[spec.key] || ''" size="small" filterable allow-create clearable
            default-first-option :placeholder="spec.options.length ? '选择或录入' : '录入'" style="flex: 1"
            :data-testid="`adj-line-dim-${spec.key}`" @update:model-value="(v: string) => setDim(spec.key, v)">
            <el-option v-for="o in spec.options.slice(0, 300)" :key="o" :label="o" :value="o" />
          </el-select>
        </div>
        <div v-if="warnings.length" class="gt-adj-dims-warn">{{ warnings.join('；') }}</div>
      </div>
    </el-popover>
  </span>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  getAdjustmentDetailDims, type AdjustmentDetailDimSpec, type AdjustmentDetailDims, type AdjustmentDimKey,
} from '@/services/auditPlatformApi'

const props = defineProps<{
  projectId: string
  year: number | null
  accountCode: string
  modelValue?: AdjustmentDetailDims | null
}>()
const emit = defineEmits<{ (e: 'update:modelValue', v: AdjustmentDetailDims | null): void }>()

const specs = ref<AdjustmentDetailDimSpec[]>([])
const warnings = ref<string[]>([])
const wpCode = ref<string | null>(null)
const loading = ref(false)
const open = ref(false)
let seq = 0

watch(() => [props.projectId, props.year, props.accountCode] as const, async ([pid, year, code]) => {
  const mine = ++seq
  specs.value = []
  warnings.value = []
  if (!pid || year == null || !code) return
  loading.value = true
  try {
    const res = await getAdjustmentDetailDims(pid, year, code)
    if (mine !== seq) return
    specs.value = res.dims || []
    warnings.value = res.warnings || []
    wpCode.value = res.wp_code
  } catch {
    if (mine === seq) warnings.value = ['明细维度读取失败，可稍后再试']
  } finally {
    if (mine === seq) loading.value = false
  }
}, { immediate: true })

const summary = computed(() => specs.value
  .map((s) => props.modelValue?.[s.key])
  .filter((v): v is string => !!v && !!String(v).trim())
  .join(' · '))

const hint = computed(() => (wpCode.value
  ? `批准后按这些明细推到 ${wpCode.value} 底稿的对应行；明细表没有的会自动插行，不填则需在审定表「带入调整」手工选`
  : '填写后按明细推到底稿对应行'))

function setDim(key: AdjustmentDimKey, value: string): void {
  const next: AdjustmentDetailDims = { ...(props.modelValue || {}) }
  const text = String(value ?? '').trim()
  if (text) next[key] = text
  else delete next[key]
  emit('update:modelValue', Object.keys(next).length ? next : null)
}
</script>

<style scoped>
.gt-adj-dims { display: inline-flex; align-items: center; min-width: 0; }
.gt-adj-dims-empty { color: var(--gt-color-text-tertiary); font-size: var(--gt-font-size-xs); }
.gt-adj-dims-pop { display: flex; flex-direction: column; gap: 8px; }
.gt-adj-dims-tip { font-size: var(--gt-font-size-xs); color: var(--gt-color-text-tertiary); line-height: 1.5; }
.gt-adj-dims-row { display: flex; align-items: center; gap: 8px; }
.gt-adj-dims-label { width: 96px; flex: none; font-size: var(--gt-font-size-xs); color: var(--gt-color-text-secondary); }
.gt-adj-dims-warn { font-size: var(--gt-font-size-xs); color: var(--el-color-warning); }
</style>

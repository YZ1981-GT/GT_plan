<script setup lang="ts">
/**
 * 截止表窗口取侧 + 结转凭证排除（spec voucher-sampling-subject-rules R4.2 / R4.13）
 *
 * I2 / I6 / K8 / D4 / L8 截止页签共用；值存进各表的截止参数键，页面与一键抽凭读写同一份。
 * `fixedSide` = 该表固定一侧（L8-5 期前 / 期后），只显示不让改。
 */
import { WINDOW_SIDE_OPTIONS } from '../composables/cutoffParams'
import type { CutoffWindowSide } from '../composables/cutoffJudgment'

defineProps<{
  windowSide: CutoffWindowSide
  excludeClosing: boolean
  disabled?: boolean
  fixedSide?: boolean
}>()

const emit = defineEmits<{
  (e: 'update:windowSide', value: CutoffWindowSide): void
  (e: 'update:excludeClosing', value: boolean): void
}>()
</script>

<template>
  <span class="cutoff-window-extras">
    <span class="cwe-label">窗口取侧</span>
    <el-radio-group
      :model-value="windowSide"
      size="small"
      :disabled="disabled || fixedSide"
      @update:model-value="(v: string | number | boolean | undefined) => emit('update:windowSide', v as CutoffWindowSide)"
    >
      <el-radio-button v-for="opt in WINDOW_SIDE_OPTIONS" :key="opt.value" :value="opt.value">{{ opt.label }}</el-radio-button>
    </el-radio-group>
    <el-checkbox
      :model-value="excludeClosing"
      :disabled="disabled"
      @update:model-value="(v: string | number | boolean) => emit('update:excludeClosing', Boolean(v))"
    >
      排除结转损益凭证
    </el-checkbox>
  </span>
</template>

<style scoped>
.cutoff-window-extras { display: inline-flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.cwe-label { font-size: 13px; color: #606266; }
</style>

<script setup lang="ts">
/**
 * D1-1 审定表「跟随明细」标记（D-3，2026-12-15 用户拍板）。
 *
 * 有明细的票据种类，未审数一律取明细（原值 ← D1-2、坏账准备 ← D1-4），格子只读；只有审计调整、
 * 重分类调整两列可改。被替换掉的旧人工值保留在行上（`replacedManual`），悬浮可见。
 */
import { computed } from 'vue'

import type { AdjudicationDetailRow } from '../composables/useD1Adjudication'

const props = defineProps<{
  row: AdjudicationDetailRow
  /** per-cell 字段后缀：`prior-unadj` / `current-unadj`。 */
  field: string
}>()

const follows = computed(() => Boolean(props.row.followFields?.includes(props.field)))
const sheet = computed(() => (props.row.rowKey.startsWith('bd-') ? 'D1-4' : 'D1-2'))
const replaced = computed(() => props.row.replacedManual?.[props.field])

function fmt(v: number): string {
  return v.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

const tip = computed(() => {
  const base = `未审数跟随 ${sheet.value} 明细，不能手工修改；如需调整请在 ${sheet.value} 改明细，或在审计调整 / 重分类调整列录入。`
  return replaced.value == null ? base : `原人工值 ${fmt(replaced.value)}，已改为跟随明细。${base}`
})
</script>

<template>
  <span v-if="follows" class="d1-cell-follow">
    <el-tooltip :content="tip" placement="top">
      <el-tag
        size="small"
        :type="replaced == null ? 'info' : 'warning'"
        effect="plain"
        class="d1-cell-follow__tag"
      >
        {{ replaced == null ? `跟随 ${sheet}` : `跟随 ${sheet}·有旧值` }}
      </el-tag>
    </el-tooltip>
  </span>
</template>

<style scoped>
.d1-cell-follow {
  display: inline-flex;
  align-items: center;
  margin-left: 4px;
  vertical-align: middle;
}

.d1-cell-follow__tag {
  transform: scale(0.85);
  transform-origin: left center;
}
</style>

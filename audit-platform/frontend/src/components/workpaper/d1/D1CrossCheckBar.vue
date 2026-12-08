<script setup lang="ts">
/**
 * D1 明细底稿之间的勾稽提示条（只读，不阻断）：本表合计 vs 对照表合计，差异按分容差判定。
 * 数据由 `composables/d1DetailCrossChecks.ts` 的纯函数给出。
 */
import type { D1CheckRow } from '../composables/d1DetailCrossChecks'
import { fmtAmount } from '@/utils/formatters'

defineProps<{
  title: string
  rows: D1CheckRow[]
  detailLabel: string
  referenceLabel: string
}>()
</script>

<template>
  <div class="d1-cross-check-bar">
    <span class="cc-title">{{ title }}</span>
    <span v-for="r in rows" :key="r.key" class="cc-item" :class="{ 'cc-diff': !r.matched }">
      {{ r.label }}：{{ detailLabel }} <span v-html="fmtAmount(r.detail)" />
      ／ {{ referenceLabel }} <span v-html="fmtAmount(r.reference)" />
      <el-tag v-if="r.matched" type="success" size="small">✓ 一致</el-tag>
      <el-tag v-else type="danger" size="small">差异 <span v-html="fmtAmount(r.diff)" /></el-tag>
    </span>
  </div>
</template>

<style scoped>
.d1-cross-check-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 20px;
  align-items: center;
  margin: 8px 0;
  padding: 6px 10px;
  font-size: 13px;
  background: var(--el-fill-color-lighter);
  border-radius: 4px;
}
.cc-title {
  font-weight: 600;
}
.cc-item {
  display: inline-flex;
  gap: 4px;
  align-items: center;
}
.cc-diff {
  color: var(--el-color-danger);
}
</style>

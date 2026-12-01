<!--
  关联表间审核徽标 — 展示某公式位（报表行次）涉及的所有校验规则及通过/失败状态。

  spec: formula-management-enhancements · P0-2
  从 FormulaEditDialog 抽出的独立组件（避免主弹窗膨胀）。
-->
<template>
  <div v-if="rules.length" class="gt-fcb">
    <div class="gt-fcb-title">🔗 关联的表间审核（{{ rules.length }} 条）</div>
    <div v-for="cc in rules" :key="cc.rule_id" class="gt-fcb-item">
      <span :style="{ color: cc.status === 'passed' ? 'var(--el-color-success, #67c23a)' : 'var(--el-color-danger, #f56c6c)' }">
        {{ cc.status === 'passed' ? '✅' : '❌' }}
      </span>
      <span class="gt-fcb-desc">{{ cc.description }}</span>
      <span v-if="cc.difference" class="gt-fcb-diff">差额: {{ cc.difference }}</span>
      <el-tag :type="cc.severity === 'blocking' ? 'danger' : cc.severity === 'info' ? 'info' : 'warning'"
        size="small" effect="plain">{{ cc.severity }}</el-tag>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'

defineOptions({ name: 'FormulaCrossCheckBadges' })

const props = defineProps<{
  /** 当前公式位（报表行次），组件内部从 crossCheckByRow 查关联规则 */
  rowCode?: string
  /** 按行次聚合的校验结果（来自 FormulaManagerDialog） */
  crossCheckByRow?: Record<string, { rules: any[]; has_failure: boolean }>
}>()

const rules = computed(() => {
  const code = props.rowCode
  if (!code || !props.crossCheckByRow) return []
  return props.crossCheckByRow[code]?.rules || []
})
</script>

<style scoped>
.gt-fcb { padding: 0 16px 8px; }
.gt-fcb-title { font-size: 12px; font-weight: 600; color: var(--gt-color-text-secondary); margin-bottom: 6px; }
.gt-fcb-item {
  display: flex; align-items: center; gap: 8px;
  padding: 4px 0; font-size: 12px;
  border-bottom: 1px solid var(--gt-color-border-extra-light);
}
.gt-fcb-desc { color: var(--gt-color-text-regular); }
.gt-fcb-diff { color: var(--el-color-warning, #e6a23c); font-size: 11px; }
</style>

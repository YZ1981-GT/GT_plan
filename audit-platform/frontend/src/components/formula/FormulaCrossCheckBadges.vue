<!--
  关联表间审核徽标 — 展示某公式位（报表行次）涉及的所有校验规则及状态。

  spec: formula-management-enhancements · P0-2；三态统一见 formula 管理体检 #4（2026-12-20）。
  从 FormulaEditDialog 抽出的独立组件（避免主弹窗膨胀）。

  状态三态（后端 CheckItem.Status 五值归并）：
  - passed            → 绿「通过」
  - failed            → 红「失败」
  - not_executed / not_applicable / error → 灰「未执行」（数据不足或执行异常，不当失败误报）
-->
<template>
  <div v-if="rules.length" class="gt-fcb">
    <div class="gt-fcb-title">关联的表间审核（{{ rules.length }} 条）</div>
    <div v-for="cc in rules" :key="cc.rule_id" class="gt-fcb-item">
      <span class="gt-fcb-dot" :style="{ background: dotColor(cc.status) }" :aria-label="statusLabel(cc.status)" />
      <span class="gt-fcb-status" :style="{ color: dotColor(cc.status) }">{{ statusLabel(cc.status) }}</span>
      <span class="gt-fcb-desc">{{ cc.description }}</span>
      <span v-if="cc.difference" class="gt-fcb-diff">差额: {{ cc.difference }}</span>
      <el-tag :type="cc.severity === 'blocking' ? 'danger' : cc.severity === 'info' ? 'info' : 'warning'"
        size="small" effect="plain">{{ severityLabel(cc.severity) }}</el-tag>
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

/** 后端 CheckItem.Status 五值 → 三态圆点颜色（通过绿 / 失败红 / 其余灰） */
function dotColor(status: string): string {
  if (status === 'passed') return 'var(--gt-color-success, #67c23a)'
  if (status === 'failed') return 'var(--gt-color-danger, #f56c6c)'
  return 'var(--gt-color-text-disabled, #c0c4cc)'
}

/** 三态文字标签（全中文，审计员可读） */
function statusLabel(status: string): string {
  if (status === 'passed') return '通过'
  if (status === 'failed') return '失败'
  return '未执行'
}

/** severity 中文化（原样透传英文会让审计员看不懂） */
function severityLabel(severity: string): string {
  if (severity === 'blocking') return '阻断'
  if (severity === 'info') return '提示'
  return '警告'
}
</script>

<style scoped>
.gt-fcb { padding: 0 16px 8px; }
.gt-fcb-title { font-size: 12px; font-weight: 600; color: var(--gt-color-text-secondary); margin-bottom: 6px; }
.gt-fcb-item {
  display: flex; align-items: center; gap: 8px;
  padding: 4px 0; font-size: 12px;
  border-bottom: 1px solid var(--gt-color-border-extra-light);
}
.gt-fcb-dot { width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; }
.gt-fcb-status { font-weight: 600; min-width: 36px; }
.gt-fcb-desc { color: var(--gt-color-text-regular); }
.gt-fcb-diff { color: var(--gt-color-warning, #e6a23c); font-size: 11px; }
</style>
<template>
  <div class="gt-pd-consistency">
    <!-- 检查未执行：接口失败 / 项目没设年度 ⇒ 不显示任何绿勾，给重试（R3.2） -->
    <template v-if="!consistency">
      <el-alert type="warning" :closable="false" show-icon>
        <template #title>
          一致性检查未执行
          <el-button size="small" text type="primary" :loading="loading" @click="$emit('retry')">重试</el-button>
        </template>
        <span v-if="!projectYear">项目未设置审计年度，无法运行校验；设置年度后刷新。</span>
        <span v-else>校验接口调用失败，请重试或到「全链路一致性校验」页手动运行。</span>
      </el-alert>
    </template>
    <template v-else>
      <div style="margin:8px 0;font-size:var(--gt-font-size-sm)">
        <span>通过 {{ counts.passed }} / 失败 {{ counts.failed }} / 未执行 {{ notExecutedCount }}<template v-if="counts.not_applicable"> / 不适用 {{ counts.not_applicable }}</template></span>
      </div>
      <div v-for="c in problemsShown" :key="c.check_name + ':' + (c.branch_id || '')" style="margin-bottom:6px">
        <el-tag :type="statusTagType(c.status)" size="small" effect="plain">{{ statusLabel(c.status) }}</el-tag>
        <span style="margin-left:6px">{{ c.check_name }}</span>
        <div class="gt-pd-cons-reason" :title="checkReasonOf(c)">{{ checkReasonOf(c) }}</div>
      </div>
      <span v-if="problemsCount > problemsShown.length" style="font-size:var(--gt-font-size-xs);color:var(--gt-color-text-secondary)">
        另有 {{ problemsCount - problemsShown.length }} 项未通过 / 出错，见「查看全部」
      </span>
      <el-empty v-if="!problemsCount" :image-size="48" description="暂无失败项" />
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import {
  checkReasonOf, statusLabel, statusTagType,
  type ConsistencyCheckLike,
} from '@/utils/consistencyStatus'

/**
 * 项目看板「数据一致性」卡片内容（spec dashboard-consistency-gate-source 任务 5）。
 *
 * 读 `POST /consistency-check/run` 的门禁结果（counts / checks 带 status）；
 * 失败与出错逐条列出（单行截断 + title 全文，最多 5 条）；未执行只计数；
 * 接口失败（consistency 为 null）显示「一致性检查未执行」+ 重试，不给任何绿勾。
 */
const props = defineProps<{
  /** 门禁结果；null = 未执行（接口失败或没跑） */
  consistency: Record<string, any> | null
  /** 审计年度（没设置时提示去设置） */
  projectYear?: number | null
  loading?: boolean
}>()

defineEmits<{ retry: [] }>()

const counts = computed<Record<string, number>>(() => props.consistency?.counts ?? {})
/** 未执行（含检查出错）的展示口径合并计数 */
const notExecutedCount = computed(() => (counts.value.not_executed || 0) + (counts.value.error || 0))
/** 失败与出错的项（未执行只显示条数，不进列表） */
const problemChecks = computed<ConsistencyCheckLike[]>(() =>
  ((props.consistency?.checks || []) as ConsistencyCheckLike[]).filter(
    (c) => c.status === 'failed' || c.status === 'error'))
const problemsCount = computed(() => problemChecks.value.length)
const problemsShown = computed(() => problemChecks.value.slice(0, 5))
</script>

<style scoped>
.gt-pd-cons-reason {
  font-size: var(--gt-font-size-xs);
  color: var(--gt-color-text-secondary);
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 100%;
}
</style>

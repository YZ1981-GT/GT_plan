<template>
  <div class="d1-zero-confirm" data-testid="d1-zero-confirm">
    <el-checkbox
      :model-value="state.confirmed"
      :disabled="isReadonly || saving"
      data-testid="d1-zero-confirm-checkbox"
      @update:model-value="onToggle"
    >本期确认无业务（金额为 0）</el-checkbox>
    <span v-if="state.confirmed && state.confirmedBy" class="d1-zero-confirm__who">
      {{ state.confirmedBy }}{{ confirmedAtText ? ` 于 ${confirmedAtText}` : '' }} 确认
    </span>
    <span v-else-if="!state.confirmed && !hasAmounts" class="d1-zero-confirm__hint">
      审定表全为 0 时，导出前核对会按「审定表还没有数」提示；本期确实无业务请勾选。
    </span>
    <el-alert
      v-if="conflict"
      class="d1-zero-confirm__conflict"
      type="warning"
      :closable="false"
      show-icon
      data-testid="d1-zero-confirm-conflict"
      title="已勾选「本期确认无业务」，但审定表有金额：导出核对按审定表金额比较。请核对后取消勾选或更正审定表。"
    />
  </div>
</template>

<script setup lang="ts">
/**
 * D1-1 审定表上方的「本期确认无业务（金额为 0）」勾选（spec consol-note-d1-refresh-integrity D-2）。
 * 单独成件挂在宿主审定表区域外层，不改审定表 Tab 本身；写入走宿主唯一写入口（D1_PERSISTENCE_KEY，CAS）。
 */
import { computed, ref } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { readD1AdjudicationTotals, type D1ResponseMap } from '../composables/d1AdjudicationModel'
import {
  buildD1ZeroConfirmationItem,
  d1AdjudicationHasAmounts,
  readD1ZeroConfirmation,
} from '../composables/d1ZeroConfirmation'
import { useD1Persistence } from '../composables/useD1FormData'

const props = defineProps<{
  allResponses: D1ResponseMap
  isReadonly?: boolean
}>()

const persistence = useD1Persistence()
const saving = ref(false)

const state = computed(() => readD1ZeroConfirmation(props.allResponses))
const hasAmounts = computed(() => d1AdjudicationHasAmounts(readD1AdjudicationTotals(props.allResponses)))
/** 勾了无业务却有金额：只提示，不自动清除 */
const conflict = computed(() => state.value.confirmed && hasAmounts.value)
const confirmedAtText = computed(() => {
  const at = state.value.confirmedAt
  const d = at ? new Date(at) : null
  if (!d || Number.isNaN(d.getTime())) return ''
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
})

async function onToggle(value: unknown) {
  if (props.isReadonly || saving.value) return
  const auth = useAuthStore()
  const by = auth.user?.full_name || auth.user?.username || auth.username || ''
  saving.value = true
  try {
    await persistence.save([buildD1ZeroConfirmationItem(value === true, by, new Date().toISOString())])
  } finally {
    saving.value = false
  }
}
</script>

<style scoped>
.d1-zero-confirm {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
  padding: 6px 12px;
}
.d1-zero-confirm__who,
.d1-zero-confirm__hint {
  color: var(--el-text-color-secondary);
  font-size: var(--wp-font-size, 13px);
}
.d1-zero-confirm__conflict {
  flex-basis: 100%;
}
</style>

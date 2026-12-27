<!--
  AdjudicationBringInDialog — 集中登记调整分录 → 审定表(X-1) 带入 AJE/RJE
  spec: adjustment-collaboration-and-propagation (审定表带入增强 / K12 试点)

  列出命中本科目的集中调整分录，逐笔分配到审定表目标分类行（解决 科目↔分类 歧义）：
    - 每笔调整默认智能猜测目标行（名称匹配→含"其他"→末行），审计师可改；
    - aje 型分录带入目标行 AJE 列，rje 型带入 RJE 列（净发生额按方向计算）。
  emit apply { allocations: [{ rowKey, aje, rje }] }（按目标行聚合），由审定表累加到对应列。
-->
<template>
  <el-dialog
    :model-value="modelValue"
    title="带入调整分录（审定表）"
    width="760px"
    @update:model-value="(v: boolean) => emit('update:modelValue', v)"
  >
    <div class="gt-adj-bring-in" v-loading="!!loading">
      <div class="gt-abi-head">
        <span>科目：{{ subjectLabel || '—' }}</span>
        <el-tag size="small" type="info" effect="plain">命中 {{ matches.length }} 笔调整分录</el-tag>
      </div>

      <el-empty v-if="!matches.length && !loading" description="无命中本科目的调整分录" :image-size="60" />

      <el-table v-else :data="matches" border size="small" max-height="360">
        <el-table-column label="来源/编号" min-width="150">
          <template #default="{ row }">
            <span v-if="row.source_wp_code" class="gt-abi-src">{{ row.source_wp_code }} · </span>{{ row.adjustment_no }}
            <el-tag size="small" :type="row.adjustment_type === 'rje' ? 'warning' : 'primary'" effect="plain">
              {{ row.adjustment_type.toUpperCase() }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="摘要" min-width="130" show-overflow-tooltip prop="description" />
        <el-table-column label="明细维度" min-width="130" show-overflow-tooltip>
          <template #default="{ row }">
            <span v-if="dimsText(row)" data-testid="abi-dims">{{ dimsText(row) }}</span>
            <span v-else class="gt-abi-muted">未填</span>
          </template>
        </el-table-column>
        <el-table-column label="净发生额" width="120" align="right">
          <template #default="{ row }">
            <span :class="{ 'gt-abi-neg': row.net < 0 }">{{ fmt(row.net) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="带入目标行" min-width="180">
          <template #default="{ row }">
            <el-select v-model="targetMap[keyOf(row)]" size="small" style="width: 100%" filterable clearable
              :placeholder="noFallbackGuess ? '搜索并选择目标行' : '选择目标分类行'">
              <el-option v-for="r in rowOptions" :key="r.rowKey" :label="r.name" :value="r.rowKey" />
            </el-select>
            <span v-if="guessBy[keyOf(row)] && targetMap[keyOf(row)] === guessed[keyOf(row)]" class="gt-abi-by"
              :data-testid="`abi-by-${guessBy[keyOf(row)]}`">{{ BY_LABEL[guessBy[keyOf(row)]] }}</span>
          </template>
        </el-table-column>
      </el-table>

      <div v-if="matches.length" class="gt-abi-summary">
        将按目标行累加：<b>AJE 合计 {{ fmt(totalAje) }}</b> · <b>RJE 合计 {{ fmt(totalRje) }}</b>
        <div v-if="unassignedCount" class="gt-abi-warn" data-testid="abi-unassigned">
          {{ unassignedCount }} 笔还没选目标行（同一分录组要全部选好），本次不带入（合计不含）
        </div>
        <div class="gt-abi-hint">带入后审定数变化将自动联动披露表与附注（substantive:adjudicated）。</div>
      </div>
    </div>
    <template #footer>
      <el-button @click="emit('update:modelValue', false)">取消</el-button>
      <el-button type="primary" :disabled="!matches.length" @click="doApply">带入</el-button>
    </template>
  </el-dialog>
</template>

<script lang="ts">
// 普通 script 块承载命名导出（<script setup> 内禁止 export）。
import type { AdjudicationAdjMatch } from '@/components/workpaper/composables/useAdjudicationAdjustmentPull'

export interface AdjudicationAllocation {
  rowKey: string
  aje: number
  rje: number
}
</script>

<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { ElMessage } from 'element-plus'
// AdjudicationAdjMatch 类型已在上面普通 script 块导入（两个块共用一个模块作用域，重复导入报 TS2300）
import { guessTarget } from '@/components/workpaper/composables/useAdjudicationAdjustmentPull'
import { roundCents } from '@/utils/decimal'

interface RowOption { rowKey: string; name: string; match?: string }

const props = defineProps<{
  modelValue: boolean
  matches: AdjudicationAdjMatch[]
  rowOptions: RowOption[]
  subjectLabel?: string
  loading?: boolean
  /** 目标行是明细客户（行很多）：只按名称猜，猜不到留空让人选，不默认落到「其他」/ 末行 */
  noFallbackGuess?: boolean
}>()
const emit = defineEmits<{
  (e: 'update:modelValue', v: boolean): void
  /** ``groupIds`` = 实际选了目标行、被带入的分录组（没选目标的不算带入，台账不记） */
  (e: 'apply', payload: { allocations: AdjudicationAllocation[]; groupIds: string[] }): void
}>()

/** 匹配项键（分录组按明细维度拆成几项时 = 组号#n）→ 目标行 rowKey */
const targetMap = ref<Record<string, string>>({})
/** 自动定的目标与方式（人改了目标就不再显示方式） */
const guessed = ref<Record<string, string>>({})
const guessBy = ref<Record<string, 'dims' | 'name' | 'fallback' | ''>>({})
const BY_LABEL: Record<string, string> = { dims: '按明细维度', name: '按摘要猜', fallback: '默认行' }
const keyOf = (m: AdjudicationAdjMatch) => m.key || m.entry_group_id
const dimsText = (m: AdjudicationAdjMatch) => Object.values(m.dims || {}).filter(Boolean).join(' · ')

// 打开或匹配变化时，重置并定目标行（带明细维度的按维度精确找，没带的按名称猜）
watch(
  () => [props.modelValue, props.matches] as const,
  ([visible]) => {
    if (!visible) return
    const map: Record<string, string> = {}
    const by: Record<string, 'dims' | 'name' | 'fallback' | ''> = {}
    for (const m of props.matches) {
      const hit = guessTarget(m, props.rowOptions, { fallback: !props.noFallbackGuess })
      map[keyOf(m)] = hit.rowKey
      by[keyOf(m)] = hit.by
    }
    targetMap.value = map
    guessed.value = { ...map }
    guessBy.value = by
  },
  { immediate: true, deep: true },
)

function fmt(v: number): string {
  return (Number(v) || 0).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

// 一个分录组拆成几项时，组内每项都选了目标才整组带入（只带一部分借贷就不平了）；合计只算会带入的
const readyGroups = computed(() => {
  const ok = new Map<string, boolean>()
  for (const m of props.matches) ok.set(m.entry_group_id, (ok.get(m.entry_group_id) ?? true) && !!targetMap.value[keyOf(m)])
  return new Set([...ok].filter(([, v]) => v).map(([k]) => k))
})
const assigned = computed(() => props.matches.filter((m) => readyGroups.value.has(m.entry_group_id)))
const unassignedCount = computed(() => props.matches.length - assigned.value.length)
const totalAje = computed(() =>
  assigned.value.filter((m) => m.adjustment_type !== 'rje').reduce((s, m) => s + m.net, 0),
)
const totalRje = computed(() =>
  assigned.value.filter((m) => m.adjustment_type === 'rje').reduce((s, m) => s + m.net, 0),
)

function doApply(): void {
  const agg = new Map<string, AdjudicationAllocation>()
  const groupIds: string[] = []
  for (const m of props.matches) {
    const rowKey = targetMap.value[keyOf(m)]
    if (!rowKey || !readyGroups.value.has(m.entry_group_id)) continue
    if (!groupIds.includes(m.entry_group_id)) groupIds.push(m.entry_group_id)
    const cur = agg.get(rowKey) || { rowKey, aje: 0, rje: 0 }
    if (m.adjustment_type === 'rje') cur.rje += m.net
    else cur.aje += m.net
    agg.set(rowKey, cur)
  }
  const allocations = Array.from(agg.values()).map((a) => ({
    rowKey: a.rowKey,
    aje: roundCents(a.aje),
    rje: roundCents(a.rje),
  }))
  if (!allocations.length) {
    ElMessage.warning('请为调整分录选择带入目标行')
    return
  }
  emit('apply', { allocations, groupIds })
  emit('update:modelValue', false)
}
</script>

<style scoped>
.gt-adj-bring-in { font-size: 13px; }
.gt-abi-head { display: flex; align-items: center; gap: 8px; margin-bottom: 10px; }
.gt-abi-src { color: var(--el-color-primary); }
.gt-abi-neg { color: var(--el-color-danger); }
.gt-abi-summary { margin-top: 10px; padding: 8px 10px; background: var(--el-fill-color-light); border-radius: 6px; }
.gt-abi-hint { color: var(--el-text-color-secondary); font-size: 12px; margin-top: 4px; }
.gt-abi-warn { color: var(--el-color-warning); font-size: 12px; margin-top: 4px; }
.gt-abi-muted { color: var(--el-text-color-placeholder); }
.gt-abi-by { display: block; margin-top: 2px; font-size: 11px; color: var(--el-text-color-secondary); }
/* 目标行是本弹窗唯一要填的格：空格常显占位文字（表格内核默认只在选中格显示），否则看着像不可填 */
.gt-adj-bring-in :deep(.gt-cell-display--empty)::before { opacity: 0.8; }
</style>

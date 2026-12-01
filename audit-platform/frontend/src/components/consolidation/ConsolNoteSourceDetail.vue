<template>
  <el-dialog :model-value="modelValue" title="合并附注数据来源" width="760px" append-to-body
    @update:model-value="$emit('update:modelValue', $event)">
    <el-descriptions :column="2" border size="small" style="margin-bottom:12px">
      <el-descriptions-item label="最后写入来源">{{ sourceLabel || '未记录' }}</el-descriptions-item>
      <el-descriptions-item label="参与企业">{{ detailRows.length || subtreeRows.filter(r => r.included).length }}</el-descriptions-item>
      <el-descriptions-item v-if="detailAppliedAt" label="明细拉取时间">{{ detailAppliedAt }}</el-descriptions-item>
      <el-descriptions-item v-if="subtreeAggregatedAt" label="子树汇总时间">{{ subtreeAggregatedAt }}</el-descriptions-item>
    </el-descriptions>

    <template v-if="detailRows.length">
      <el-alert type="info" :closable="false" show-icon title="个别数来自企业树数据叶子的单体附注；底稿披露表只通过单体附注最终结果间接进入本表。" />
      <el-table :data="detailRows" border size="small" max-height="360" style="margin-top:10px">
        <el-table-column prop="entity_node_key" label="企业节点" min-width="180" show-overflow-tooltip />
        <el-table-column prop="entity_project_id" label="单体项目 ID" min-width="220" show-overflow-tooltip />
        <el-table-column label="落位明细" min-width="260" show-overflow-tooltip>
          <template #default="{ row }">{{ contributionText(row.contributions) }}</template>
        </el-table-column>
      </el-table>
    </template>

    <template v-else-if="subtreeRows.length">
      <el-alert type="info" :closable="false" show-icon title="汇总数由直接下级已保存的合并附注加差额节点组成；未计入的下级会保留原因。" />
      <el-table :data="subtreeRows" border size="small" max-height="360" style="margin-top:10px">
        <el-table-column prop="label" label="下级节点" min-width="180" show-overflow-tooltip />
        <el-table-column label="是否计入" width="90" align="center">
          <template #default="{ row }"><el-tag size="small" :type="row.included ? 'success' : 'warning'">{{ row.included ? '已计入' : '未计入' }}</el-tag></template>
        </el-table-column>
        <el-table-column prop="source" label="来源" width="130" />
        <el-table-column prop="reason" label="说明" min-width="220" show-overflow-tooltip />
      </el-table>
      <el-alert v-if="unplacedRows.length" type="warning" :closable="false" show-icon
        :title="`${unplacedRows.length} 行未能落入当前合并模板，请在明细映射中处理`" style="margin-top:10px" />
    </template>

    <el-alert v-else-if="sourceLabel.includes('公式')" type="info" :closable="false" show-icon
      title="本章节由合并附注公式写入。请使用“查看差额”查看个别数、调整、抵销和下级贡献，使用“公式管理”查看公式层级与定义。" />
    <el-empty v-else description="本章节尚无明细映射或子树汇总溯源记录" :image-size="72" />

    <template #footer><el-button @click="$emit('update:modelValue', false)">关闭</el-button></template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(defineProps<{ modelValue: boolean; data?: Record<string, any> | null; sourceLabel?: string }>(), {
  data: null,
  sourceLabel: '',
})
defineEmits<{ (event: 'update:modelValue', value: boolean): void }>()

const detailRows = computed<any[]>(() => Array.isArray(props.data?._detail_provenance) ? props.data!._detail_provenance : [])
const subtree = computed<Record<string, any>>(() => props.data?._subtree_provenance || {})
const subtreeRows = computed<any[]>(() => Array.isArray(subtree.value.children) ? subtree.value.children : [])
const unplacedRows = computed<any[]>(() => Array.isArray(subtree.value.unplaced) ? subtree.value.unplaced : [])
const detailAppliedAt = computed(() => String(props.data?._detail_applied_at || ''))
const subtreeAggregatedAt = computed(() => String(subtree.value.aggregated_at || ''))

function contributionText(contributions: any): string {
  if (!Array.isArray(contributions) || !contributions.length) return '无落位明细'
  const names = contributions.map(item => String(item?.target_name || item?.source_label || '')).filter(Boolean)
  return `${contributions.length} 行：${names.slice(0, 5).join('、')}${names.length > 5 ? '……' : ''}`
}
</script>

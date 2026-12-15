<template>
  <el-dialog :model-value="modelValue" title="合并附注数据来源" width="min(960px, 96vw)" append-to-body
    @update:model-value="$emit('update:modelValue', $event)">
    <el-alert v-if="error" type="error" :closable="false" :title="error" />
    <el-alert v-for="(issue, i) in result?.issues || []" :key="i" type="warning" :closable="false" :title="issue.reason" />
    <el-alert v-if="result?.incomplete" title="来源尚未完整核对，请复核以下原因" type="warning" :closable="false" />
    <el-table v-loading="loading" :data="rows" row-key="id" border size="small" max-height="540"
      :tree-props="{ children: 'children' }" default-expand-all>
      <el-table-column prop="label" label="节点 / 表行 / 分录" min-width="220" />
      <el-table-column prop="coordinate" label="位置" width="100" />
      <el-table-column prop="value" label="贡献 / 保留值" min-width="120" />
      <el-table-column prop="computed_value" label="计算值" min-width="120" />
      <el-table-column prop="manual_difference" label="手工差异" min-width="120" />
      <el-table-column prop="reason" label="说明" min-width="240" />
    </el-table>
    <template #footer><el-button @click="$emit('update:modelValue', false)">关闭</el-button></template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { api } from '@/services/apiProxy'

const props = defineProps<{
  modelValue: boolean; projectId: string; year: number; sectionId: string; nodeKey: string
  data?: Record<string, any> | null; sourceLabel?: string
}>()
defineEmits<{ (event: 'update:modelValue', value: boolean): void }>()
const result = ref<any>(null)
const loading = ref(false)
const error = ref('')
let sequence = 0
watch(() => [props.modelValue, props.projectId, props.year, props.sectionId, props.nodeKey], async () => {
  const ticket = ++sequence
  result.value = null
  error.value = ''
  loading.value = false
  if (!props.modelValue || !props.sectionId || !props.nodeKey) return
  loading.value = true
  try {
    const value = await api.get(`/api/consol-note-sections/source-trace/${props.projectId}/${props.year}/${props.sectionId}`,
      { params: { node_key: props.nodeKey } })
    if (ticket === sequence) result.value = value
  } catch {
    if (ticket === sequence) error.value = '来源读取失败，请重试'
  } finally {
    if (ticket === sequence) loading.value = false
  }
}, { immediate: true })
const rows = computed(() => (result.value?.cells || []).map((cell: any, i: number) => shape(cell, String(i))))
function shape(cell: any, id: string): any {
  const children = (cell.children || []).map((child: any, i: number) => shape(child, `${id}.${i}`))
  for (const [i, source] of (cell.sources || []).entries()) {
    children.push({ id: `${id}.s${i}`, label: source.source_label || '单体行', value: source.value,
      reason: [source.source_table_key || source._source_table_key, source.source_row_id || source._source_row_id,
        source.source_group || source._group,
        source.source_row_id ? '' : Number.isInteger(source.source_index) ? `来源第 ${source.source_index + 1} 行` : ''].filter(Boolean).join(' / ') })
  }
  for (const [i, entry] of (cell.entries || []).entries()) {
    children.push({ id: `${id}.e${i}`, label: `${entry.entry_no} ${entry.account_code}`, value: entry.contribution,
      reason: `借方 ${entry.debit}，贷方 ${entry.credit}` })
  }
  return { ...cell, id, children, coordinate: Number.isInteger(cell.row) ? `${cell.row + 1}行 ${cell.col + 1}列` : '',
    reason: cell.restricted ? '来源受限，金额与单体详情已隐藏' : cell.reason }
}
</script>

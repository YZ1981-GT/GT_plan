<template>
  <el-dialog :model-value="true" title="导入预览" width="720px" append-to-body @close="$emit('close')">
    <div class="gt-wbi__summary" data-testid="workbench-import-summary">
      <el-tag v-for="item in summary" :key="item.label" size="small" :type="item.type">{{ item.label }}</el-tag>
    </div>
    <el-alert v-if="result.invalid.length" type="error" :closable="false" show-icon class="gt-wbi__block"
      :title="`${result.invalid.length} 行无效，不会导入`">
      <el-table :data="result.invalid.slice(0, 200)" size="small" max-height="220">
        <el-table-column prop="sheet" label="工作表" width="90" />
        <el-table-column prop="row" label="行号" width="70" />
        <el-table-column prop="reason" label="原因" min-width="300" show-overflow-tooltip />
      </el-table>
    </el-alert>
    <el-alert v-if="result.warnings.length" type="warning" :closable="false" show-icon class="gt-wbi__block"
      :title="`${result.warnings.length} 张表还有未处理的行（导入后可在工作台补齐）`">
      <div v-for="(w, i) in result.warnings.slice(0, 8)" :key="i" class="gt-wbi__line">
        {{ entityName(w.entity_node_key) }} · {{ w.consol_section_id }}：{{ w.reason }}</div>
    </el-alert>
    <el-alert v-if="blockedReason" type="warning" :closable="false" show-icon class="gt-wbi__block"
      :title="blockedReason" />
    <p class="gt-wbi__note">「放进草稿」会用文件里的对应替换工作台当前草稿（可撤销）；在工作台点「确认映射」才真正生效。</p>
    <template #footer>
      <el-button @click="$emit('close')">取消</el-button>
      <el-button type="primary" :disabled="result.invalid.length > 0 || Boolean(blockedReason) || busy"
        :loading="busy" @click="$emit('adopt')">放进草稿</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { WbImportResult, WorkbenchData } from '@/services/consolNoteWorkbenchApi'

const props = defineProps<{ result: WbImportResult; data: WorkbenchData | null; blockedReason: string; busy: boolean }>()
defineEmits<{ (e: 'close'): void; (e: 'adopt'): void }>()

const summary = computed(() => {
  const { tables, rows } = props.result.diff
  return [
    { label: `表对应 ${props.result.table_mappings.length} 条`, type: 'info' as const },
    { label: `行对应 ${props.result.row_mappings.length} 条`, type: 'info' as const },
    { label: `表：新增 ${tables.added} / 变更 ${tables.changed} / 移除 ${tables.removed}`, type: tables.changed || tables.removed ? 'warning' as const : 'success' as const },
    { label: `行：新增 ${rows.added} / 变更 ${rows.changed} / 移除 ${rows.removed}`, type: rows.changed || rows.removed ? 'warning' as const : 'success' as const },
  ]
})

function entityName(nodeKey: string): string {
  return props.data?.entities.find((e) => e.node_key === nodeKey)?.company_name || nodeKey
}
</script>

<style scoped>
.gt-wbi__summary { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
.gt-wbi__block { margin-bottom: 10px; }
.gt-wbi__line { font-size: 12px; line-height: 1.7; }
.gt-wbi__note { margin: 0; font-size: 12px; color: var(--gt-color-text-secondary, #606266); }
</style>

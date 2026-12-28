<!-- 公式管理「用户自定义」页签（从 FormulaManagerDialog 拆出；覆盖预设/用户新增的只读清单 + 操作入口）。 -->
<template>
  <div class="gt-fm-user-formulas">
    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon />
    <el-alert type="info" :closable="false" show-icon class="gt-fm-user-alert">
      <span>这里列出本册自定义公式。点击“编辑”会自动读取对应页签的公式；取数说明和推送维护的单元格只读。</span>
      <el-button v-if="canAdd" size="small" :disabled="readOnly" @click="$emit('add')">新增当前页公式</el-button>
    </el-alert>
    <el-empty v-if="!error && !items.length" description="当前底稿没有覆盖预设的单元格" :image-size="64" />
    <el-table
      v-if="items.length"
      :data="items"
      size="small"
      border
      max-height="calc(100vh - 360px)"
      :row-class-name="userFormulaRowClass"
    >
      <el-table-column label="单元格" prop="cell_key" width="180">
        <template #default="{ row }">
          <span class="gt-fm-mono">{{ row.cell_key }}</span>
        </template>
      </el-table-column>
      <el-table-column label="公式" min-width="220">
        <template #default="{ row }">
          <code class="gt-fm-mono">{{ row.formula }}</code>
          <details v-if="row.original_preset">
            <summary>查看原预设</summary>
            <code class="gt-fm-mono">{{ row.original_preset }}</code>
          </details>
        </template>
      </el-table-column>
      <el-table-column label="类型" width="120">
        <template #default="{ row }">
          <el-tag :type="row.is_preset_override ? 'warning' : 'success'" size="small">
            {{ row.is_preset_override ? '已修改预设' : '用户新增' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="230">
        <template #default="{ row }">
          <el-button size="small" text type="primary" :disabled="readOnly || !canEditRow(row)"
            :title="canEditRow(row) ? '编辑这条自定义公式（自动定位到所在页签）' : '该公式为只读或缺少可编辑版本'"
            @click="$emit('edit', row)">编辑</el-button>
          <el-button
            v-if="row.is_preset_override"
            size="small"
            type="warning"
            text
            :disabled="readOnly"
            @click="$emit('restore-preset', row)"
          >恢复预设</el-button>
          <el-button size="small" type="danger" text :disabled="readOnly" @click="$emit('delete', row)">删除</el-button>
        </template>
      </el-table-column>
    </el-table>
  </div>
</template>

<script setup lang="ts">
defineProps<{
  items: any[]
  error: string
  readOnly: boolean
  canAdd: boolean
  canEditRow: (row: any) => boolean
}>()

defineEmits<{
  add: []
  edit: [row: any]
  'restore-preset': [row: any]
  delete: [row: any]
}>()

function userFormulaRowClass(ctx: { row: any }) {
  return ctx.row.is_preset_override ? 'gt-fm-user-override' : 'gt-fm-user-new'
}
</script>

<style scoped>
.gt-fm-user-formulas { padding: 8px; }
.gt-fm-user-alert { margin-bottom: 8px; }
.gt-fm-mono { font-family: 'Consolas', 'Monaco', monospace; font-size: 12px; color: var(--gt-color-text-regular); }
:deep(.el-table__row.gt-fm-user-override) { background: rgba(230, 244, 234, 0.5) !important; }
:deep(.el-table__row.gt-fm-user-new) { background: rgba(232, 244, 253, 0.5) !important; }
</style>

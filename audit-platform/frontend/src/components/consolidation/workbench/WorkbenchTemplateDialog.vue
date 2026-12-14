<template>
  <el-dialog :model-value="true" :title="mode === 'pick' ? '引用规则模板' : '保存为规则模板'" width="640px" append-to-body
    @close="$emit('close')">
    <template v-if="mode === 'pick'">
      <el-table v-loading="loading" :data="items" size="small" max-height="360" empty-text="没有可引用的模板（仅自己创建的与本项目组共享的可见）">
        <el-table-column prop="name" label="模板名称" min-width="160" show-overflow-tooltip />
        <el-table-column prop="share_scope_label" label="共享范围" width="90" />
        <el-table-column label="内容" width="140">
          <template #default="{ row }">{{ row.table_mapping_count }} 表 / {{ row.row_mapping_count }} 行</template>
        </el-table-column>
        <el-table-column label="操作" width="170">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="$emit('pick', row.id)">引用</el-button>
            <el-button v-if="row.can_manage" link size="small" @click="toggleScope(row)">
              {{ row.share_scope === 'team' ? '改为仅自己' : '共享给项目组' }}</el-button>
            <el-button v-if="row.can_manage" link type="danger" size="small" @click="remove(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </template>
    <el-form v-else ref="formRef" :model="form" :rules="rules" label-width="90px" @submit.prevent>
      <el-form-item label="模板名称" prop="name">
        <el-input v-model="form.name" maxlength="200" placeholder="如：集团国企口径应收账款对应规则" />
      </el-form-item>
      <el-form-item label="说明">
        <el-input v-model="form.description" type="textarea" :rows="2" maxlength="500" />
      </el-form-item>
      <el-form-item label="共享范围">
        <el-radio-group v-model="form.share_scope">
          <el-radio value="personal">仅自己</el-radio>
          <el-radio value="team">本项目组（组员在自己的其他合并项目里也能引用）</el-radio>
        </el-radio-group>
      </el-form-item>
      <p class="gt-wbt__note">保存的是当前工作台的表对应与行对应（按表名、行名与分组记录，不绑具体企业），
        共 {{ payload.table_mappings.length }} 条表对应、{{ decidedRows }} 条行对应。</p>
    </el-form>
    <template #footer>
      <el-button @click="$emit('close')">{{ mode === 'pick' ? '关闭' : '取消' }}</el-button>
      <el-button v-if="mode === 'save'" type="primary" :loading="saving" :disabled="!form.name.trim()" @click="save">保存</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox, type FormInstance, type FormRules } from 'element-plus'
import {
  deleteMappingTemplate, listMappingTemplates, saveMappingTemplate, updateMappingTemplate,
  type WbDraftPayload, type WbMappingTemplate, type WbScope,
} from '@/services/consolNoteWorkbenchApi'
import { errorMessage } from './useWorkbenchDraft'

const props = defineProps<{
  mode: 'pick' | 'save'
  projectId: string
  templateType: string
  consolParent: string
  scope: WbScope
  payload: WbDraftPayload
}>()
const emit = defineEmits<{ (e: 'close'): void; (e: 'pick', id: string): void }>()

const items = ref<WbMappingTemplate[]>([])
const loading = ref(false)
const saving = ref(false)
const form = reactive({ name: '', description: '', share_scope: 'team' as 'personal' | 'team' })
const formRef = ref<FormInstance>()
const rules: FormRules = {
  name: [{ required: true, whitespace: true, message: '请填写模板名称', trigger: 'blur' },
    { max: 200, message: '模板名称不超过 200 字', trigger: 'blur' }],
}
const decidedRows = computed(() => props.payload.row_mappings.filter((r) => r.mapping_action).length)

async function refresh() {
  loading.value = true
  try {
    items.value = await listMappingTemplates({ template_type: props.templateType || undefined, consol_parent: props.consolParent })
  } catch (err) {
    ElMessage.error(errorMessage(err, '读取模板失败'))
  } finally {
    loading.value = false
  }
}

async function save() {
  if (!(await formRef.value?.validate().catch(() => false))) return
  saving.value = true
  try {
    await saveMappingTemplate(props.projectId, props.scope, {
      name: form.name.trim(), description: form.description.trim() || undefined, share_scope: form.share_scope,
      ...props.payload,
    })
    ElMessage.success('模板已保存')
    emit('close')
  } catch (err) {
    ElMessage.error(errorMessage(err, '保存模板失败'))
  } finally {
    saving.value = false
  }
}

async function toggleScope(row: WbMappingTemplate) {
  try {
    await updateMappingTemplate(row.id, { share_scope: row.share_scope === 'team' ? 'personal' : 'team' })
    await refresh()
  } catch (err) {
    ElMessage.error(errorMessage(err, '修改共享范围失败'))
  }
}

async function remove(row: WbMappingTemplate) {
  const ok = await ElMessageBox.confirm(`删除模板「${row.name}」？已引用过它的项目不受影响。`, '删除模板',
    { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' }).then(() => true, () => false)
  if (!ok) return
  try {
    await deleteMappingTemplate(row.id)
    await refresh()
  } catch (err) {
    ElMessage.error(errorMessage(err, '删除模板失败'))
  }
}

onMounted(() => { if (props.mode === 'pick') void refresh() })
</script>

<style scoped>
.gt-wbt__note { margin: 0; font-size: 12px; color: var(--gt-color-text-secondary, #606266); line-height: 1.6; }
</style>

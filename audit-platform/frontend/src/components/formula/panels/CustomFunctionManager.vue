<!--
  CustomFunctionManager — 自定义公式函数管理（全局能力，迁移 V290；写操作 admin-only）。

  spec: tmp_formula_review2/HANDOFF_3TASKS.md 任务 1（前端入口）。
  后端：GET/POST /api/formula/custom-functions、DELETE /api/formula/custom-functions/{name}。
  此前后端写接口停用（501，进程内注册表重启丢失）；落库后开放，入口挂公式语法帮助区。

  权限：列表所有登录用户可见（只读）；注册/删除仅 admin（与后端 require_role(["admin"]) 一致，
  非 admin 按钮禁用并写明原因，避免点了才 403）。
-->
<template>
  <div class="gt-cfm">
    <div class="gt-cfm-head">
      <span class="gt-cfm-title">自定义函数</span>
      <span class="gt-cfm-sub">在公式里用自定义函数名调用，如 {{ sampleCall }}</span>
      <span style="flex: 1;" />
      <el-button size="small" :loading="loading" @click="load">刷新</el-button>
      <el-button v-if="isAdmin" size="small" type="primary" @click="openCreate">新建函数</el-button>
      <el-button v-else size="small" disabled title="仅管理员可注册自定义函数">新建函数</el-button>
    </div>

    <el-alert v-if="!loading && !functions.length" type="info" :closable="false" show-icon class="gt-cfm-empty"
      title="暂无自定义函数"
      description="示例：NET_CHANGE = TB('1001','期末余额') - TB('1001','年初余额')。管理员可新建并注册；其他成员可在公式里直接调用已注册函数。" />
    <el-table v-if="visible" :data="functions" size="small" style="width: 100%;"
      :empty-text="loading ? '加载中…' : '暂无自定义函数'">
      <el-table-column prop="name" label="函数名" width="160">
        <template #default="{ row }"><code class="gt-cfm-name">{{ row.name }}</code></template>
      </el-table-column>
      <el-table-column prop="expression" label="表达式">
        <template #default="{ row }"><code class="gt-cfm-expr">{{ row.expression }}</code></template>
      </el-table-column>
      <el-table-column label="参数" width="160">
        <template #default="{ row }">
          <span v-if="!row.param_names?.length" style="color: var(--gt-color-text-placeholder);">无参</span>
          <el-tag v-for="p in row.param_names" :key="p" size="small" effect="plain" style="margin-right: 4px;">{{ p }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="description" label="说明" width="180" show-overflow-tooltip />
      <el-table-column v-if="isAdmin" label="操作" width="80" align="center">
        <template #default="{ row }">
          <el-button size="small" link type="danger" @click="remove(row)">删除</el-button>
        </template>
      </el-table-column>
    </el-table>

    <!-- 新建对话框 -->
    <el-dialog v-model="createVisible" title="新建自定义函数" width="560px" append-to-body>
      <el-form label-width="80px">
        <el-form-item label="函数名" required>
          <el-input v-model="form.name" placeholder="大写英文/下划线，如 NET_CHANGE" />
          <div class="gt-cfm-hint">名称自动转大写；不可与内置函数（TB/SUM_TB/ROW 等）重名。</div>
        </el-form-item>
        <el-form-item label="表达式" required>
          <el-input v-model="form.expression" type="textarea" :rows="3"
            placeholder="如 TB('1001','期末余额') - TB('1001','年初余额')" />
          <div class="gt-cfm-hint">用平台公式语法；不能引用未注册函数或自身（环检测）。</div>
        </el-form-item>
        <el-form-item label="参数名">
          <el-select v-model="form.param_names" multiple filterable allow-create default-first-option
            placeholder="无参留空；有参逐个输入后回车" style="width: 100%;">
          </el-select>
          <div class="gt-cfm-hint">参数名不可重复；调用时实参个数须与此一致。</div>
        </el-form-item>
        <el-form-item label="说明">
          <el-input v-model="form.description" placeholder="可选，简述用途" />
        </el-form-item>
        <el-form-item>
          <el-button size="small" link type="primary" data-testid="cfm-fill-example" @click="fillExample">填入示例</el-button>
          <span class="gt-cfm-hint">示例：NET_CHANGE = TB('1001','期末余额') - TB('1001','年初余额')</span>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submit">注册</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import api from '@/services/apiProxy'
import { formulaCustomFunctions } from '@/services/apiPaths/formula'
import { useAuthStore } from '@/stores/auth'

const props = withDefaults(defineProps<{ visible?: boolean }>(), { visible: false })

const emit = defineEmits<{ (e: 'update:visible', v: boolean): void }>()

const authStore = useAuthStore()
const isAdmin = computed(() => (authStore.user?.role || '') === 'admin')

const functions = ref<any[]>([])
const loading = ref(false)
const saving = ref(false)
const createVisible = ref(false)
const form = ref({ name: '', expression: '', description: '', param_names: [] as string[] })

const sampleCall = computed(() => {
  const first = functions.value[0]
  return first ? `${first.name}(...)` : 'MY_FUNC(...)'
})

async function load() {
  loading.value = true
  try {
    const data = await api.get(formulaCustomFunctions.list()) as any
    functions.value = Array.isArray(data) ? data : (data?.data || [])
  } catch (e: any) {
    ElMessage.error(`加载自定义函数失败：${e?.message || '未知原因'}`)
    functions.value = []
  } finally {
    loading.value = false
  }
}

function openCreate() {
  form.value = { name: '', expression: '', description: '', param_names: [] }
  createVisible.value = true
}

function fillExample() {
  form.value = {
    name: 'NET_CHANGE',
    expression: "TB('1001','期末余额') - TB('1001','年初余额')",
    description: '某科目期末余额与年初余额的变动额',
    param_names: [],
  }
}

async function submit() {
  if (!form.value.name.trim()) { ElMessage.warning('请填写函数名'); return }
  if (!form.value.expression.trim()) { ElMessage.warning('请填写表达式'); return }
  saving.value = true
  try {
    await api.post(formulaCustomFunctions.register(), {
      name: form.value.name.trim(),
      expression: form.value.expression.trim(),
      description: form.value.description.trim(),
      param_names: form.value.param_names,
    })
    ElMessage.success(`自定义函数 ${form.value.name.trim().toUpperCase()} 已注册`)
    createVisible.value = false
    await load()
  } catch (e: any) {
    const msg = e?.response?.data?.message || e?.message || '注册失败'
    ElMessage.error(`注册失败：${typeof msg === 'string' ? msg : JSON.stringify(msg)}`)
  } finally {
    saving.value = false
  }
}

async function remove(row: any) {
  try {
    await ElMessageBox.confirm(
      `确定删除自定义函数 ${row.name} 吗？引用它的公式将求值失败。`,
      '删除确认',
      { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' },
    )
  } catch { return }
  try {
    await api.delete(formulaCustomFunctions.remove(row.name))
    ElMessage.success(`已删除 ${row.name}`)
    await load()
  } catch (e: any) {
    const msg = e?.response?.data?.message || e?.message || '删除失败'
    ElMessage.error(`删除失败：${typeof msg === 'string' ? msg : JSON.stringify(msg)}`)
  }
}

watch(() => props.visible, (v) => { if (v) load() }, { immediate: true })
</script>

<style scoped>
.gt-cfm-head { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }
.gt-cfm-title { font-size: 13px; font-weight: 600; }
.gt-cfm-sub { font-size: 11px; color: var(--gt-color-text-tertiary); }
.gt-cfm-name { color: var(--gt-color-primary); font-family: Consolas, monospace; }
.gt-cfm-expr { font-family: Consolas, monospace; font-size: 11px; }
.gt-cfm-hint { font-size: 11px; color: var(--gt-color-text-tertiary); margin-top: 2px; }
.gt-cfm-empty { margin-bottom: 8px; }
</style>
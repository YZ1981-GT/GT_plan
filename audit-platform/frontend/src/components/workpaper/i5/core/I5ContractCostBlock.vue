<script setup lang="ts">
import { ElMessageBox } from 'element-plus'
import WpAmountInput from '../../shared/WpAmountInput.vue'
import {
  i5ContractCostRowTotal,
  type I5ContractCostState,
} from '../../composables/i5ContractCostModel'

const props = defineProps<{
  state: I5ContractCostState
  readonly: boolean
}>()

const emit = defineEmits<{
  addCategory: [label: string]
  renameCategory: [id: string, label: string]
  removeCategory: [id: string]
  updateValue: [rowKey: string, categoryId: string, value: number]
  updatePolicy: [field: 'policyCapitalization' | 'policyShortTerm', value: string]
}>()

async function promptCategory(title: string, initial = ''): Promise<string | null> {
  try {
    const { value } = await ElMessageBox.prompt('请输入合同取得成本类别', title, {
      inputValue: initial,
      inputPlaceholder: '如：销售佣金、渠道服务费',
      inputPattern: /\S+/,
      inputErrorMessage: '类别名称不能为空',
    })
    return String(value || '').trim()
  } catch {
    return null
  }
}

async function addCategory(): Promise<void> {
  const label = await promptCategory('新增类别')
  if (label) emit('addCategory', label)
}

async function renameCategory(id: string, label: string): Promise<void> {
  const next = await promptCategory('修改类别名称', label)
  if (next) emit('renameCategory', id, next)
}
</script>

<template>
  <el-card shadow="never" class="contract-card">
    <template #header>
      <div class="card-header">
        <span>合同取得成本</span>
        <el-button v-if="!readonly" size="small" plain @click="addCategory">+ 类别</el-button>
      </div>
    </template>
    <p class="hint">按合同取得成本主要类别列示期初、本年增加、摊销、减值（上市）及期末余额；类别列可按项目实际增删。</p>
    <el-table :data="state.rows" border size="small">
      <el-table-column prop="label" label="项  目" min-width="160" fixed />
      <el-table-column
        v-for="category in state.categories"
        :key="category.id"
        :label="category.label"
        min-width="140"
        align="right"
      >
        <template #header>
          <span>{{ category.label }}</span>
          <el-button
            v-if="!readonly"
            link
            size="small"
            @click="renameCategory(category.id, category.label)"
          >改名</el-button>
          <el-button
            v-if="!readonly && state.categories.length > 1"
            type="danger"
            link
            size="small"
            @click="emit('removeCategory', category.id)"
          >删</el-button>
        </template>
        <template #default="{ row }">
          <WpAmountInput
            v-if="!readonly && row.key !== 'closing'"
            :model-value="row.values[category.id]"
            size="small"
            @change="(value: number) => emit('updateValue', row.key, category.id, value ?? 0)"
          />
          <span v-else>{{ Number(row.values[category.id] || 0).toLocaleString('zh-CN', { minimumFractionDigits: 2 }) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="合计" width="140" align="right">
        <template #default="{ row }"><strong>{{ i5ContractCostRowTotal(row).toLocaleString('zh-CN', { minimumFractionDigits: 2 }) }}</strong></template>
      </el-table-column>
    </el-table>
    <div class="policy-grid">
      <label>资本化判断与摊销方法</label>
      <el-input
        type="textarea"
        :model-value="state.policyCapitalization"
        :disabled="readonly"
        :autosize="{ minRows: 2, maxRows: 5 }"
        placeholder="说明确定该资产金额所作判断、可收回依据及摊销方法"
        @change="(value: string) => emit('updatePolicy', 'policyCapitalization', value)"
      />
      <label>一年内摊销政策</label>
      <el-input
        type="textarea"
        :model-value="state.policyShortTerm"
        :disabled="readonly"
        :autosize="{ minRows: 2, maxRows: 4 }"
        placeholder="说明摊销期限不超过一年的合同取得成本是否于发生时计入损益"
        @change="(value: string) => emit('updatePolicy', 'policyShortTerm', value)"
      />
    </div>
  </el-card>
</template>

<style scoped>
.contract-card { margin-top: 14px; }
.card-header { display: flex; align-items: center; justify-content: space-between; }
.hint { color: #6b7280; font-size: 12px; margin: 0 0 10px; }
.policy-grid { display: grid; grid-template-columns: 170px 1fr; gap: 10px 12px; margin-top: 12px; align-items: start; }
.policy-grid label { font-weight: 600; color: #374151; padding-top: 6px; }
</style>

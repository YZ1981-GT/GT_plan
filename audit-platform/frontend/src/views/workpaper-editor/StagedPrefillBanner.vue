<template>
  <el-alert
    v-if="!readonly && labels.length > 0"
    class="gt-staged-prefill"
    type="info"
    :closable="false"
    show-icon
    data-testid="staged-prefill-banner"
  >
    <template #title>本页有自动带入但还没保存的数据（{{ labels.join('、') }}）</template>
    <div class="gt-staged-prefill__body">
      <span>保存前，公式推送、一致性门禁和附注都看不到这些值；不保存也不会丢，下次打开会重新带入。</span>
      <el-button
        size="small"
        type="primary"
        :loading="saving"
        data-testid="staged-prefill-save"
        @click="onSave"
      >保存带入的数据</el-button>
    </div>
  </el-alert>
</template>

<script setup lang="ts">
/**
 * 底稿标题栏下的「未保存的带入数据」提示（spec page-4xx-and-open-without-write R4.4）。
 * 数据来自 `stagedPrefill` 登记表；只读时不显示。离开页面不拦截：这些值下次打开会重新带入。
 */
import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { saveStagedPrefill, stagedPrefillLabels } from '@/components/workpaper/sync/stagedPrefill'

const props = defineProps<{ wpId: string; readonly: boolean }>()

const labels = computed(() => stagedPrefillLabels(props.wpId))
const saving = ref(false)

async function onSave(): Promise<void> {
  if (saving.value) return
  saving.value = true
  try {
    await saveStagedPrefill(props.wpId)
    ElMessage.success('带入的数据已保存')
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '保存失败，请重试')
  } finally {
    saving.value = false
  }
}
</script>

<style scoped>
.gt-staged-prefill {
  margin: 8px 16px 0;
}
.gt-staged-prefill__body {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
</style>

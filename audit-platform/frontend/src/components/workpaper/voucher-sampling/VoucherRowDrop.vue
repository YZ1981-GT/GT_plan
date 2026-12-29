<script setup lang="ts">
/**
 * 底稿抽凭行拖放电子凭证（经这一处，不逐张表改）。
 * 拖到这一行即挂到该行的凭证；没有底稿上下文时不显示。
 */
import { inject } from 'vue'
import { ElMessage } from 'element-plus'
import { uploadWorkpaperEvidence } from '@/components/attachment/workpaperEvidence'
import { handleApiError } from '@/utils/errorHandler'
import { WorkpaperRuntimeContextKey } from '../composables/useWorkpaperScaffold'
import { metaOf } from '../composables/shared/voucherCheckFill'

const props = defineProps<{ row: unknown, locked?: boolean }>()
const runtime = inject(WorkpaperRuntimeContextKey, null)

async function onDrop(event: DragEvent) {
  if (props.locked || !runtime) return
  const files = [...(event.dataTransfer?.files ?? [])]
  if (!files.length) return
  const voucherKey = metaOf(props.row)?.vk ?? null
  for (const file of files) {
    try {
      await uploadWorkpaperEvidence({
        projectId: runtime.projectId.value,
        wpId: runtime.wpId.value,
        file,
        voucherKey,
        evidenceType: 'voucher',
      })
      ElMessage.success(`已挂上 ${file.name}`)
    } catch (error) {
      handleApiError(error, `挂接 ${file.name}`)
    }
  }
}
</script>

<template>
  <span
    v-if="runtime && !locked"
    class="gt-voucher-row-drop"
    title="把电子凭证拖到这里，挂到本行"
    data-testid="voucher-row-drop"
    @dragover.prevent
    @drop.prevent="onDrop"
  >拖入</span>
</template>

<style scoped>
.gt-voucher-row-drop {
  font-size: 12px;
  color: var(--gt-color-text-secondary, #909399);
  border: 1px dashed var(--gt-color-border, #dcdfe6);
  border-radius: 2px;
  padding: 0 4px;
}
</style>

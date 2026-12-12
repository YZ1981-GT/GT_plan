<template>
  <!-- 后台更新本底稿 / 保存版本冲突的提示（D5 / D6 / D7 共用；D2 / D3 / D4 宿主内联同款） -->
  <el-alert v-if="notice.notice.value" :type="notice.notice.value.kind === 'conflict' ? 'error' : 'info'"
    :closable="notice.notice.value.kind !== 'conflict'" show-icon class="wp-push-notice"
    :data-testid="testId" @close="notice.dismiss()"
    :title="notice.notice.value.kind === 'conflict'
      ? `本底稿 ${notice.notice.value.itemIds.length} 项数据已被后台或他人更新，刚才的修改没保存`
      : `后台已更新本底稿 ${notice.notice.value.itemIds.length} 项数据（调整分录带入 / 明细跟随四表）`">
    <el-button size="small" type="primary" link :loading="notice.reloading.value"
      @click="notice.loadLatest()">载入最新数据</el-button>
  </el-alert>
</template>

<script setup lang="ts">
import type { useLinkagePushNotice } from './composables/useLinkagePushNotice'

defineProps<{ notice: ReturnType<typeof useLinkagePushNotice>; testId?: string }>()
</script>

<style scoped>
.wp-push-notice { margin-bottom: 8px; }
</style>

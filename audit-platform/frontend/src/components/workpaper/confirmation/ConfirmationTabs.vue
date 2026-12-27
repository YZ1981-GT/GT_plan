<template>
  <el-tabs
    type="card"
    :model-value="activeTab"
    @update:model-value="(v: TabPaneName) => $emit('update:activeTab', String(v))"
  >
    <el-tab-pane label="全部" name="" />
    <el-tab-pane v-for="tab in tabs" :key="tab" :label="tab" :name="tab" />
  </el-tabs>
</template>

<script setup lang="ts">
import type { TabPaneName } from 'element-plus'

// 页签名全是字符串（'' = 全部），String() 只为把 el-tabs 的 string | number 收窄成 string
defineProps<{
  tabs: string[]
  activeTab: string
}>()

defineEmits<{
  (e: 'update:activeTab', tab: string): void
}>()
</script>

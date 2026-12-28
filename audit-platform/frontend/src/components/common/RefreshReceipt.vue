<script setup lang="ts">
defineProps<{ summary: string; details: string[]; warning: boolean }>()
</script>

<template>
  <details class="gt-refresh-receipt" :class="{ 'needs-review': warning }">
    <summary><span role="status">{{ summary }}</span> <span class="receipt-toggle">执行明细</span></summary>
    <slot />
    <ul><li v-for="(line, i) in details" :key="i">{{ line }}</li></ul>
  </details>
</template>

<style scoped>
.gt-refresh-receipt {
  flex: none;
  padding: 6px 12px;
  border-inline-start: 3px solid var(--el-color-success);
  background: var(--el-color-success-light-9);
  font-size: var(--gt-font-size-xs);
  line-height: 1.7;
  overflow-wrap: anywhere;
}
.gt-refresh-receipt.needs-review {
  border-color: var(--el-color-warning);
  background: var(--el-color-warning-light-9);
}
summary { cursor: pointer; }
.receipt-toggle { margin-inline-start: 8px; color: var(--el-color-primary); }
ul {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 220px), 1fr));
  gap: 0 12px;
  margin: 6px 0 0;
  padding: 0;
  list-style: none;
  max-height: 25vh;
  overflow: auto;
}
</style>

<template>
  <aside class="gt-kb-passage" role="note" aria-label="引用段落">
    <div class="gt-kb-passage__label">引用段落</div>
    <div v-if="headingPath" class="gt-kb-passage__path">{{ headingPath }}</div>
    <pre v-if="text" class="gt-kb-passage__text">{{ text }}</pre>
  </aside>
</template>

<script setup lang="ts">
defineProps<{
  headingPath?: string
  text?: string
}>()
</script>

<style scoped>
.gt-kb-passage {
  margin: 0 0 8px;
  padding: 8px 10px;
  border: 1px solid var(--gt-color-border-purple, #d3adf7);
  border-radius: 6px;
  background: var(--gt-color-bg-white, #fff);
}
.gt-kb-passage__label {
  font-weight: 600;
  font-size: var(--gt-font-size-sm, 13px);
}
.gt-kb-passage__path {
  margin-top: 4px;
  color: var(--gt-color-text-secondary, #606266);
  font-size: var(--gt-font-size-xs, 12px);
}
.gt-kb-passage__text {
  margin: 6px 0 0;
  white-space: pre-wrap;
  word-break: break-all;
  font-family: inherit;
  font-size: var(--gt-font-size-xs, 12px);
}
</style>

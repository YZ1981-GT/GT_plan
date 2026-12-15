<template>
  <el-tooltip :content="modelValue ? '再点一次隐藏已裁剪的页签' : '已裁剪的页签默认隐藏，打开后显示（页签名划线）'"
              placement="bottom">
    <el-switch :model-value="modelValue" size="small" class="gt-wp-trimmed-toggle" :active-text="`已裁剪 ${count} 张`"
               data-testid="wp-trimmed-toggle" @update:model-value="(v: string | number | boolean) => emit('update:modelValue', Boolean(v))" />
  </el-tooltip>
</template>

<script setup lang="ts">
/** 底稿页签栏的「已裁剪 N 张」开关（spec c-class-one-click-trim R4.1）。 */
defineProps<{ modelValue: boolean; count: number }>()
const emit = defineEmits<{ (e: 'update:modelValue', value: boolean): void }>()
</script>

<style scoped>
.gt-wp-trimmed-toggle { flex-shrink: 0; margin-left: 8px; }
</style>

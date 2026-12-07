<template>
  <!-- spec formula-hub-data-chain-closure R5：明细表同分组合计由后端关联写入（formula_hub.table_linkage），这里只读展示 -->
  <el-table-column :label="`明细合计(${detailCode})`" min-width="120" align="right">
    <template #default="{ row }">
      <span v-if="row.isSubtotal || row.detailAudited == null">—</span>
      <span v-else-if="row.detailMissing" title="明细表里没有该分类">明细无此项</span>
      <span v-else :title="`明细表 ${detailCode} 同分类期末审定合计`">{{ fmt(row.detailAudited) }}</span>
    </template>
  </el-table-column>
  <el-table-column label="与明细差异" min-width="110" align="right">
    <template #default="{ row }">
      <span v-if="row.isSubtotal || row.detailAudited == null || row.detailMissing">—</span>
      <span v-else :class="{ 'gt-wp-linkage-diff': Math.abs(row.audited - row.detailAudited) >= 0.01 }"
        title="审定数 − 明细合计">{{ fmt(row.audited - row.detailAudited) }}</span>
    </template>
  </el-table-column>
</template>

<script setup lang="ts">
import { fmtAmount } from '@/utils/formatters'

withDefaults(defineProps<{ detailCode: string; fmt?: (v: number) => string }>(), {
  fmt: (v: number) => fmtAmount(v),
})
</script>

<style scoped>
.gt-wp-linkage-diff { color: var(--gt-color-danger); font-weight: 600; }
</style>

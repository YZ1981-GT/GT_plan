<!--
  FormulaDiffSelfcheckPanel — 「元数据声明 vs 实际可取数」差异自检（#8，tmp_formula_review2 任务 2）。

  后端：GET /api/formula-diff-selfcheck（全局静态，登录即可，不依赖项目/年度）。
  三类判据：登记完备性 / REALTIME 理由措辞 / 说明措辞（PIN 片段对拍依赖前端 AST，留开发侧）。
  入口：公式中心覆盖度徽章条右侧「差异自检」按钮打开本对话框。
-->
<template>
  <el-dialog v-model="visible" title="公式登记差异自检" width="720px" append-to-body @open="load">
    <div v-loading="loading">
      <div v-if="summary" class="gt-dsc-summary">
        <el-tag type="info" size="small">共 {{ summary.total_subjects }} 个科目</el-tag>
        <el-tag :type="summary.subjects_with_issues ? 'warning' : 'success'" size="small">
          {{ summary.subjects_with_issues }} 个科目有登记缺口
        </el-tag>
        <el-tag type="danger" size="small" effect="plain" v-if="summary.total_issues">
          {{ summary.total_issues }} 条问题
        </el-tag>
        <span v-else class="gt-dsc-ok">全部科目登记完备、措辞合规</span>
      </div>

      <div v-if="summary && Object.keys(summary.by_kind || {}).length" class="gt-dsc-kindbar">
        <span style="font-size: 11px; color: var(--gt-color-text-tertiary);">按类：</span>
        <el-tag v-for="(n, k) in summary.by_kind" :key="k" size="small" effect="plain" style="margin-right: 4px;">
          {{ KIND_LABEL[k] || k }} × {{ n }}
        </el-tag>
      </div>

      <el-table v-if="summary?.subjects?.length" :data="summary.subjects" size="small" max-height="420px" style="width: 100%;">
        <el-table-column prop="code" label="科目" width="80" />
        <el-table-column prop="meta_count" label="条目数" width="80" />
        <el-table-column label="问题">
          <template #default="{ row }">
            <el-popover placement="right" :width="480" trigger="hover">
              <template #reference>
                <el-tag size="small" :type="row.issues.length > 5 ? 'danger' : 'warning'">
                  {{ row.issues.length }} 条
                </el-tag>
              </template>
              <div class="gt-dsc-issues">
                <div v-for="(it, i) in row.issues" :key="i" class="gt-dsc-issue">
                  <el-tag size="small" effect="plain">{{ KIND_LABEL[it.kind] || it.kind }}</el-tag>
                  <code v-if="it.id" class="gt-dsc-issue-id">{{ it.id }}</code>
                  <span class="gt-dsc-issue-detail">{{ it.detail }}</span>
                </div>
              </div>
            </el-popover>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-else-if="summary" description="无登记缺口" :image-size="60" />
    </div>
    <template #footer>
      <el-button @click="visible = false">关闭</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import api from '@/services/apiProxy'

const KIND_LABEL: Record<string, string> = {
  binding_missing: '缺值来源/勾稽登记',
  realtime_stale: 'REALTIME 登记过期',
  realtime_reason: 'REALTIME 理由措辞',
  source_identifier: '说明露英文标识符',
}

const visible = ref(false)
const loading = ref(false)
const summary = ref<any>(null)

async function load() {
  loading.value = true
  try {
    summary.value = await api.get('/api/formula-diff-selfcheck') as any
  } catch (e: any) {
    ElMessage.error(`差异自检失败：${e?.message || '未知原因'}`)
    summary.value = null
  } finally {
    loading.value = false
  }
}

function open() {
  visible.value = true
}

defineExpose({ open })
</script>

<style scoped>
.gt-dsc-summary { display: flex; align-items: center; gap: 8px; margin-bottom: 10px; flex-wrap: wrap; }
.gt-dsc-ok { font-size: 12px; color: var(--gt-color-success); }
.gt-dsc-kindbar { margin-bottom: 10px; }
.gt-dsc-issues { max-height: 360px; overflow-y: auto; }
.gt-dsc-issue { display: flex; align-items: baseline; gap: 6px; padding: 3px 0; border-bottom: 1px dashed var(--gt-color-border-extra-light, #eee); font-size: 12px; }
.gt-dsc-issue-id { color: var(--gt-color-primary); font-family: Consolas, monospace; white-space: nowrap; }
.gt-dsc-issue-detail { color: var(--gt-color-text-secondary); }
</style>
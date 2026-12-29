<template>
  <!-- 合并附注右键「查看各企业单体附注」：列出所选节点下各数据企业，点哪家跳到该企业单体附注同一章节（spec consol-five-feature-closure R5.4） -->
  <el-dialog v-model="state.visible" :title="state.title" width="560px" append-to-body destroy-on-close data-testid="consol-standalone-note-picker">
    <el-table :data="state.companies" border size="small" max-height="420" empty-text="该节点下没有数据企业">
      <el-table-column prop="label" label="企业" min-width="220" show-overflow-tooltip />
      <el-table-column label="操作" width="160" align="center">
        <template #default="{ row }">
          <el-button v-if="row.projectId" size="small" link type="primary" :data-testid="`consol-standalone-note-${row.nodeKey}`"
            @click="go(row.projectId)">打开单体附注</el-button>
          <span v-else class="gt-csnp-none">未建单户项目</span>
        </template>
      </el-table-column>
    </el-table>
  </el-dialog>
</template>

<script setup lang="ts">
import { reactive } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import type { ConsolTreeNode } from '@/services/consolidationApi'
import { findStandaloneNoteTarget, standaloneNoteRoute } from '@/components/consolidation/composables/consolEntityView'
import { nodeLabel, walkTree } from '@/components/consolidation/composables/consolTreeView'

defineOptions({ name: 'ConsolStandaloneNotePicker' })

const props = defineProps<{ root: ConsolTreeNode | null; noteTree: any[]; year: number | null }>()
const router = useRouter()

interface Company { nodeKey: string; label: string; projectId: string | null }
const state = reactive({ visible: false, title: '', section: '', companies: [] as Company[] })

/** 所选节点子树内的数据企业（先序，与企业树顺序一致） */
function dataCompanies(root: ConsolTreeNode | null): Company[] {
  return [...walkTree(root)].filter((n) => n.kind === 'data')
    .map((n) => ({ nodeKey: n.node_key, label: nodeLabel(n), projectId: n.project_id ?? null }))
}

function open(sectionId: string): void {
  if (!sectionId) {
    ElMessage.info('请先在左侧选择附注章节')
    return
  }
  const target = findStandaloneNoteTarget(props.noteTree, sectionId)
  const section = String(target?.note_section || '').trim()
  if (!section) {
    ElMessage.info('该章节是合并特有章节，单体附注没有对应章节')
    return
  }
  Object.assign(state, {
    visible: true, section, companies: dataCompanies(props.root),
    title: `各企业单体附注 — ${target?.section_title || section}`,
  })
}

function go(projectId: string): void {
  const route = standaloneNoteRoute(projectId, state.section, props.year)
  if (!route) return
  state.visible = false
  router.push(route)
}

defineExpose({ open, state })
</script>

<style scoped>
.gt-csnp-none { font-size: var(--gt-font-size-xs); color: var(--gt-color-text-secondary); }
</style>

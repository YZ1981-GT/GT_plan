<template>
  <!-- 入口：本项目编辑级成员可见（spec formula-hub-data-chain-closure R1.2，用户 2026-12-07「放给项目成员」） -->
  <el-button
    v-if="canRefreshProject"
    class="gt-rsd-entry"
    type="primary"
    :icon="Refresh"
    data-testid="global-refresh-entry"
    @click="openDialog"
  >
    全局一键刷新
  </el-button>

  <el-dialog
    v-model="visible"
    title="全局一键刷新 · 数据链路"
    width="980px"
    top="6vh"
    append-to-body
    destroy-on-close
    class="gt-refresh-scope-dialog"
  >
    <!-- 与公式管理「数据链路」页签同一个组件：统一刷新只有一套 -->
    <FormulaHubPanel
      v-if="visible"
      :project-id="projectId"
      :year="year"
      :can-edit="canRefreshProject"
      @refreshed="onRefreshed"
    />
    <template #footer>
      <el-button @click="visible = false">关闭</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
/**
 * 全局一键刷新入口（spec formula-hub-data-chain-closure R1.6）。
 *
 * 原实现自带一套勾选 + 直接提交公式运行时刷新（合伙人专属）；与项目看板的全链路刷新是两套并行入口。
 * 现在只做入口：弹窗内容 = 公式管理「数据链路」页签的 `FormulaHubPanel`，提交走唯一的
 * `/formula-hub/refresh` 耐久任务（「应用公式运行时」步骤承接原勾选范围）。
 */
import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Refresh } from '@element-plus/icons-vue'
import { MISSING_AUDIT_YEAR_MESSAGE } from '@/composables/useProjectAuditYear'
import { useRoleContextStore } from '@/stores/roleContext'
import FormulaHubPanel from './panels/FormulaHubPanel.vue'

const props = defineProps<{
  projectId: string
  /** 项目年度；项目没填审计年度为 null ⇒ 不打开 */
  year: number | null
}>()

const emit = defineEmits<{
  /** 刷新任务结束后通知宿主重载数据 */
  (e: 'refresh-complete', result: unknown): void
}>()

const roleContext = useRoleContextStore()
/** 后端提交端点按本项目 edit 判定；前端同口径，不显示点了必 403 的按钮 */
const canRefreshProject = computed(() => !!props.projectId && roleContext.canEditInProject)
const visible = ref(false)

function openDialog() {
  if (props.year == null) {
    ElMessage.warning(`${MISSING_AUDIT_YEAR_MESSAGE}（一键刷新按项目年度执行）`)
    return
  }
  visible.value = true
}

function onRefreshed() {
  emit('refresh-complete', { source: 'formula_hub' })
}

defineExpose({ openDialog, canRefreshProject, visible })
</script>

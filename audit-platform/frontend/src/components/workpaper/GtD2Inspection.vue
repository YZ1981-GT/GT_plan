<template>
  <div class="d2-inspection">
    <div v-if="showModeToolbar" class="d2-mode-toolbar">
      <el-segmented
        v-if="d2InspectionEntrySync.presentation.value.showModeSwitch"
        v-model="renderMode"
        :options="renderModeOptions"
        size="small"
      />
      <GtEntrySyncCapabilityNotice entry-id="xlsx/gt-d2-inspection" />
      <el-tag v-if="syncBusy" type="warning" size="small">同步中…</el-tag>
      <el-tooltip v-else-if="syncUnavailableReason" :content="syncUnavailableReason" placement="bottom">
        <el-tag type="danger" size="small">在线编辑不可用</el-tag>
      </el-tooltip>
      <el-tooltip v-else-if="syncFeedbackOk" :content="syncFeedbackOk" placement="bottom">
        <el-tag type="success" size="small">已同步</el-tag>
      </el-tooltip>
      <el-tag v-if="props.saving" type="info" size="small">保存中…</el-tag>
    </div>

    <!-- 🔴 必须包在带确定高度的容器里，否则 host 的 height:100% 解析成 auto、编辑区被压扁 -->
    <div v-if="renderMode === 'onlyoffice'" class="oo-container">
      <WorkpaperSyncEditorHost
        ref="syncEditorHostRef"
        :descriptor="syncOoDescriptor"
        :bridge="syncBridge"
      />
    </div>
    <slot v-else />
  </div>
</template>

<script setup lang="ts">
/**
 * GtD2Inspection.vue — D2 检查工作簿（D2-6~D2-13）的在线编辑宿主。
 *
 * 检查工作簿是独立 entry `xlsx/gt-d2-inspection`：与审定表明细表（`xlsx/gt-d2-accounts-receivable`）
 * 是两本 Excel、两套契约，所以有自己的同步桥、编辑器挂点和能力提示（第一期验收任务 10）。
 * 页面数据仍由 D2 主宿主的 formData 读写，本组件只经 props 拿两个钩子：
 *   - `flushPendingSave`：切在线编辑前把页面上没落库的编辑落库，再读服务端 store 投影；
 *   - `reloadData`：OO 里保存、服务端把抽回的投影合进 checklist_responses 之后，重新载入页面数据。
 * 结构化视图由默认插槽渲染（D2 主宿主放各检查表页签组件）。
 */
import { computed, ref, toRef } from 'vue'
import { useEntrySyncReadiness } from './sync/useEntrySyncReadiness'
import { useWorkpaperSyncBridge, WP_BRIDGE_IN_FLIGHT_STATES } from './sync/useWorkpaperSyncBridge'
import { readStoreProjection } from './sync/workpaperSyncApi'
import { capabilityForEntry } from './sync/workpaperSyncCapability'
import WorkpaperSyncEditorHost from './sync/WorkpaperSyncEditorHost.vue'
import GtEntrySyncCapabilityNotice from './sync/GtEntrySyncCapabilityNotice.vue'

type D2InspectionRenderMode = 'html' | 'onlyoffice'
const D2_INSPECTION_ENTRY_ID = 'xlsx/gt-d2-inspection'

const props = defineProps<{
  wpId: string
  projectId: string
  /** 当前检查表的后端 sheet_key（d26-managed …），随页签变。 */
  sheetKey: string
  readonly?: boolean
  saving?: boolean
  flushPendingSave: () => Promise<void>
  reloadData: () => Promise<void>
}>()

const syncEntryId = ref(D2_INSPECTION_ENTRY_ID)
const syncSwitching = ref(false)
/** 统一编辑器宿主实例 —— 切回结构化视图前用它 `forceSave()`。 */
const syncEditorHostRef = ref<{ forceSave: () => Promise<{ operationId: string }> } | null>(null)

const showModeToolbar = computed(() => props.sheetKey !== '')

const syncBridge = useWorkpaperSyncBridge({
  entryId: syncEntryId,
  wpId: toRef(props, 'wpId'),
  projectId: toRef(props, 'projectId'),
  sheetKey: toRef(props, 'sheetKey'),
  // capability 从 source-backed manifest 现算，禁止宿主内联字面量。
  capability: capabilityForEntry(syncEntryId.value),
  flushHtml: async () => {
    // 🔴 先落库再读投影：页面 debounce 未落库时服务端投影仍是旧 store。
    await props.flushPendingSave()
    const snap = await readStoreProjection({
      projectId: props.projectId,
      wpId: props.wpId,
      entryId: syncEntryId.value,
    })
    return {
      expectedRevision: snap.expectedRevision,
      projection: snap.projection,
      sheetKey: props.sheetKey,
    }
  },
  reloadHtml: async (_minimumRevision: number) => {
    await props.reloadData()
  },
})

/** 避免 `:descriptor="syncBridge.descriptor.value"` 丢失对 ref 的追踪 */
const syncOoDescriptor = computed(() => syncBridge.descriptor.value)

const syncBusy = computed(
  () =>
    syncSwitching.value
    || (WP_BRIDGE_IN_FLIGHT_STATES as readonly string[]).includes(String(syncBridge.state.value)),
)
const syncUnavailableReason = computed(() => {
  const err = syncBridge.lastError.value
  return err ? `${err.errorCode}: ${err.message}` : ''
})
const syncFeedbackOk = computed(() => {
  const fb = syncBridge.feedback.value
  return fb.kind === 'success' ? fb.message : ''
})

const renderMode = computed({
  get: (): D2InspectionRenderMode => (syncBridge.mode.value === 'oo' ? 'onlyoffice' : 'html'),
  set: (v: D2InspectionRenderMode) => {
    void switchRenderMode(v)
  },
})

const renderModeOptions = computed(() => [
  { label: '结构化视图', value: 'html' as const },
  { label: '在线编辑', value: 'onlyoffice' as const, disabled: !!props.readonly },
])

async function switchRenderMode(target: D2InspectionRenderMode): Promise<void> {
  if (target === renderMode.value) return
  syncSwitching.value = true
  try {
    if (target === 'onlyoffice') {
      await syncBridge.switchToOnlyOffice()
    } else if (String(syncBridge.state.value) === 'applied') {
      // 回写已完成但自动重载未跑完：点结构化视图时主动重载
      await syncBridge.reloadAfterApplied()
    } else if (!syncBridge.dirty.value) {
      // 一个字都没改就回结构化视图 ⇒ 不发强制保存（否则 Command Service 回「无改动」报红字）
      await syncBridge.leaveWithoutSaving()
    } else if (syncBridge.canForcesave.value && syncEditorHostRef.value) {
      await syncEditorHostRef.value.forceSave()
    } else {
      syncBridge.persistMode('html')
    }
  } catch {
    // lastError / feedback 已由桥写入；模式保持不变
  } finally {
    syncSwitching.value = false
  }
}

/**
 * 模式开关可见性来自 entry 级三层事实（静态裁决 + 运行时 readiness + 真实验收）。
 * 声明在 setup 末尾：它的 `watch(immediate)` 会立即读 props。
 */
const d2InspectionEntrySync = useEntrySyncReadiness({
  projectId: () => String(props.projectId ?? ''),
  wpId: () => String(props.wpId ?? ''),
  entryId: () => D2_INSPECTION_ENTRY_ID,
})

defineExpose({ syncEntryId: D2_INSPECTION_ENTRY_ID, renderMode })
</script>

<style scoped>
.d2-mode-toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
}

/* 在线编辑区必须拿到视口相关的确定高度（同 GtD2AccountsReceivable / D4 子页签的 .oo-container）。 */
.oo-container {
  min-height: 600px;
  height: calc(100vh - 280px);
  overflow: hidden;
  border-radius: 8px;
}
</style>

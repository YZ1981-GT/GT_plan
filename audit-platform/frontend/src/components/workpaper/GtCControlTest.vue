<template>
  <div class="c-control-test" :class="{ 'is-readonly': readonly }">
    <!-- 加载状态 -->
    <div v-if="loading" class="loading-container">
      <el-skeleton :rows="8" animated />
    </div>

    <template v-else>
      <!-- ═══════════════════════════════════════════════════════════════════
           判断当前 sheetName 是否为偏差评价 (Cx-2)
           如果是 → 直接渲染决策树（不显示汇总表）
           如果否 → 渲染 L0 汇总表主控台
           ═══════════════════════════════════════════════════════════════════ -->

      <!-- ═══ Cx-2 偏差评价独立视图（sheetName 包含 "-2"） ═══ -->
      <div v-if="isDeviationSheet" class="cct-deviation-standalone">
        <!-- 顶部信息 -->
        <div class="cct-header">
          <div class="cct-header-title">
            <span class="cct-cycle-badge">{{ wpCode }}</span>
            <span class="cct-cycle-name">{{ cycleName }} — 评价控制偏差</span>
          </div>
          <div class="cct-project-info">
            <span class="cct-info-item">客户：{{ clientName || '—' }}</span>
            <span class="cct-info-item">会计期间：{{ year }}年度</span>
          </div>
        </div>

        <!-- 双模式切换 (结构化视图 ↔ 在线编辑) -->
        <div class="cct-mode-bar">
          <el-segmented v-if="cctEntrySync.presentation.value.showModeSwitch" v-model="deviationViewMode" :options="deviationModeOptions" size="small" />
          <!-- 能力披露（AC 1.5）：开关被单源藏起来时必须讲清原因 + 下一步；entry 与门同一条 -->
          <GtEntrySyncCapabilityNotice :entry-id="SYNC_ENTRY_ID" />
        </div>

        <!-- 结构化视图 -->
        <template v-if="deviationViewMode === 'structured'">
          <!-- 蓝色渐变引导区 -->
          <div class="cct-guidance-area">
            <div class="cct-guidance-header">
              <el-icon><InfoFilled /></el-icon>
              <span>偏差评价决策树 — 6步推导控制有效性</span>
            </div>
            <div class="cct-guidance-steps">
              <div
                v-for="step in deviationGuidanceSteps"
                :key="step.num"
                class="step-item step-item--clickable"
                :class="{ 'is-active': activeGuidanceStep === step.num }"
                role="button"
                tabindex="0"
                @click="scrollToDeviationStep(step.num)"
                @keydown.enter="scrollToDeviationStep(step.num)"
              >
                <span class="step-num">{{ step.label }}</span>
                <span class="step-text">{{ step.text }}</span>
              </div>
            </div>
          </div>

          <!-- 编制提示琥珀块（偏差评价方法论上下文，readonly 也展示） -->
          <details v-if="guidanceCx2?.sections?.length" class="amber-context">
            <summary>编制提示</summary>
            <div class="amber-context__body">
              <div v-for="(sec, i) in guidanceCx2.sections" :key="i" class="amber-context__section">
                <strong>{{ guidanceSectionTitle(sec) }}</strong>
                <p style="white-space: pre-wrap;">{{ sec.content }}</p>
              </div>
            </div>
          </details>

          <!-- 决策树组件（直接渲染，非弹窗） -->
          <CControlTestDecisionTree
            ref="standaloneDecisionTreeRef"
            :wp-code="wpCode"
            :wp-id="wpId"
            :dev-index="activeDeviationIndex"
            :dev-state="activeDeviationState"
            :control-name="activeDeviationControlName"
            :control-names="allControlNames"
            :control-count="state.summaryRows.length"
            :readonly="isReadonly"
            :update-deviation-step="updateDeviationStep"
            :writeback-defect="writebackDefect"
            :build-defect-summary="buildDefectSummary"
            :exception-desc="activeExceptionDesc"
            :update-exception-desc="updateExceptionDesc"
            :ai-generate-with-ocr="aiGenerateWithOcr"
            @navigate="handleDeviationNavigateStandalone"
            @change-dev-index="handleChangeDevIndex"
          />
        </template>

        <!-- 在线编辑 -->
        <!-- 🔴 双向回写接线（Task 22-23）：capability=bidirectional 时经 sync bridge 走真双向
             （WorkpaperSyncEditorHost）；否则降级到 GtOnlyOfficeSheet 只读展示。
             C canary 当前 capability=single_onlyoffice（BP 阻塞），走降级分支；
             后端裁决 bidirectional 后自动切到 sync bridge。 -->
        <template v-else>
          <div class="cct-oo-container">
            <!-- 真双向：sync bridge editor host（capability 就绪时） -->
            <WorkpaperSyncEditorHost
              v-if="canUseSyncBridge && cSyncBridge.mode.value === 'oo'"
              ref="cSyncEditorHostRef"
              :descriptor="cSyncDescriptor"
              :bridge="cSyncBridge"
            />
            <!-- 降级：只读 OO 展示（capability 未裁决 bidirectional 时） -->
            <GtOnlyOfficeSheet
              v-else-if="wpId"
              :wp-id="wpId"
              :project-id="projectId"
              :sheet-name="sheetName || ''"
              :readonly="isReadonly"
            />
          </div>
        </template>
      </div>

      <!-- ═══ L0 Main Console — 汇总表模式（非偏差评价sheet） ═══ -->
      <template v-else>

      <!-- 顶部项目信息 + 循环上下文 -->
      <div class="cct-header">
        <div class="cct-header-title">
          <span class="cct-cycle-badge">{{ wpCode }}</span>
          <span class="cct-cycle-name">{{ cycleName }}控制测试</span>
        </div>
        <div class="cct-project-info">
          <span class="cct-info-item">客户：{{ clientName || '—' }}</span>
          <span class="cct-info-item">会计期间：{{ year }}年度</span>
        </div>
        <!-- B23/B50 快捷跳转 Chips -->
        <div class="cct-linkage-chips">
          <span class="cct-linkage-label">关联底稿：</span>
          <GtIndexChip value="B23" :context="b23Context" />
          <GtIndexChip value="B50" :context="b50Context" />
        </div>
      </div>

      <!-- 蓝色渐变引导区 (4步) -->
      <div class="cct-guidance-area">
        <div class="cct-guidance-header">
          <el-icon><InfoFilled /></el-icon>
          <span>操作流程引导</span>
        </div>
        <div class="cct-guidance-steps">
          <div class="step-item">
            <span class="step-num">①</span>
            <span class="step-text">目录汇总</span>
          </div>
          <div class="step-item">
            <span class="step-num">②</span>
            <span class="step-text">控制清单</span>
          </div>
          <div class="step-item">
            <span class="step-num">③</span>
            <span class="step-text">逐控制抽样</span>
          </div>
          <div class="step-item">
            <span class="step-num">④</span>
            <span class="step-text">偏差评价</span>
          </div>
        </div>
      </div>

      <!-- 15列控制测试汇总表（始终可见） -->
      <CControlTestSummaryTable
        :wp-code="wpCode"
        :rows="state.summaryRows"
        :readonly="isReadonly"
        :update-summary-text="updateSummaryText"
        :update-summary-enum="updateSummaryEnum"
        :update-summary-sample-size="updateSummarySampleSize"
        :add-control-point="addControlPoint"
        :remove-control-point="removeControlPoint"
        @navigate="handleSummaryNavigate"
        @add-request="openEditControlDialog(null)"
      />

      <!-- 循环整体结论 -->
      <el-card shadow="never" class="cct-cycle-conclusion-card">
        <template #header>
          <span class="cct-section-title">循环整体结论</span>
        </template>
        <div class="cct-conclusion-body">
          <el-select
            :model-value="state.cycleConclusion"
            :disabled="isReadonly"
            placeholder="选择结论"
            @change="updateCycleConclusion"
            style="width: 240px;"
          >
            <el-option label="控制有效" value="控制有效" />
            <el-option label="控制部分有效" value="控制部分有效" />
            <el-option label="控制无效" value="控制无效" />
          </el-select>
          <div v-if="hasSomeDeviation" class="cct-deviation-warning">
            <el-icon><WarningFilled /></el-icon>
            <span>存在识别出偏差的控制点，请确认整体结论</span>
          </div>
        </div>
      </el-card>

      <!-- 编制提示（底部折叠） -->
      <details class="cct-compilation-tips">
        <summary>编制提示</summary>
        <div class="cct-tips-content">
          <p>1. 控制测试旨在验证内部控制在审计期间运行的有效性。</p>
          <p>2. 汇总表需按循环列示所有被测控制点，确保覆盖认定层次重大风险所涉及的关键控制。</p>
          <p>3. 样本规模参照致同 2025 修订版样本规模区间表确定（频率×次数→最小样本量），可根据职业判断调整。</p>
          <p>4. 抽样结果中标记为「偏差」的项目，需在 Cx-2 偏差评价决策树中进一步分析其性质并推导结论。</p>
          <p>5. 如决策树推导至「控制缺陷」，应联动 A14 内控缺陷评价底稿进行缺陷等级评价。</p>
          <p>6. 循环整体结论选择后立即保存；同时打开的在建工程（H2，C7 结论）、应收票据（D1，C2 结论）底稿会同步前置状态。</p>
        </div>
      </details>

      <!-- 右下角浮动按钮：新增控制点 -->
      <div v-if="!isReadonly" class="cct-fab-container">
        <el-button type="primary" circle size="large" class="cct-fab-btn" @click="handleFabAdd">
          <el-icon><Plus /></el-icon>
        </el-button>
      </div>
      </template><!-- end inner v-else (L0 汇总表模式) -->
    </template><!-- end outer v-else (loading完成) -->

    <!-- ═══════════════════════════════════════════════════════════════════
         L0.5 新增/编辑控制点 Dialog (70% width)
         ═══════════════════════════════════════════════════════════════════ -->
    <el-dialog
      v-model="editControlDialogVisible"
      :title="editControlDialogTitle"
      width="70%"
      :close-on-click-modal="false"
      append-to-body
      class="cct-edit-dialog"
    >
      <!-- 编制提示（琥珀色块，供用户参考 + AI system context） -->
      <div class="cct-edit-tips">
        <div class="cct-edit-tips-title">📋 编制提示</div>
        <ul class="cct-edit-tips-list">
          <li>从 B23 识别的本循环关键流程中选择被测控制，确保覆盖认定层次重大错报风险</li>
          <li>控制频率决定最小样本量：每年→1，每季→2，每月→2~5，每周→5~15，每天→20~40</li>
          <li>认定须选择与该控制直接相关的财务报表认定（完整性/存在/准确性等）</li>
          <li>详细描述应包含：谁执行、什么频率、做什么、产生什么证据、如何复核</li>
          <li>上传参考资料（制度/访谈记录/流程图）可辅助AI生成更准确的控制描述</li>
        </ul>
      </div>

      <!-- 主体：左侧表单 + 右侧附件上传 -->
      <div class="cct-edit-body">
        <!-- 左侧表单区 -->
        <div class="cct-edit-form-area">
          <el-form label-position="top" class="cct-edit-form">
            <!-- Row 1: 子流程 + 控制编号 + 控制名称 -->
            <div class="cct-edit-form-grid">
              <el-form-item label="子流程">
                <el-input v-model="editForm.subProcess" :placeholder="cyclePlaceholders.subProcess" />
              </el-form-item>
              <el-form-item label="控制编号">
                <el-input v-model="editForm.controlId" :placeholder="cyclePlaceholders.controlId" />
              </el-form-item>
              <el-form-item label="控制名称" class="cct-edit-form-wide">
                <el-input v-model="editForm.controlName" placeholder="控制名称（必填）" />
              </el-form-item>
            </div>

            <!-- 详细控制描述 (AI参考编制提示+附件) -->
            <el-form-item label="详细控制描述">
              <div class="cct-field-with-ai">
                <el-input v-model="editForm.description" type="textarea" :autosize="{minRows:3,maxRows:8}" placeholder="描述控制活动的具体内容（AI可根据上传的参考资料自动生成）" />
                <el-button size="small" type="primary" plain class="cct-ai-btn" :loading="aiGenerating" @click="handleAiGenerateDescription">
                  <el-icon><MagicStick /></el-icon> AI
                </el-button>
              </div>
              <div v-if="editAttachments.length > 0" class="cct-ai-context-hint">
                <el-icon><InfoFilled /></el-icon>
                AI将参考已上传的 {{ editAttachments.length }} 份资料生成描述
              </div>
            </el-form-item>

            <!-- Row 2: 受影响交易 + 认定(多选) -->
            <div class="cct-edit-form-grid">
              <el-form-item label="受影响的交易、账户余额和披露" class="cct-edit-form-wide">
                <el-input v-model="editForm.affectedItems" :placeholder="cyclePlaceholders.affectedItems" />
              </el-form-item>
              <el-form-item label="认定">
                <el-select v-model="editForm.assertion" multiple collapse-tags placeholder="选择认定">
                  <el-option v-for="o in ASSERTION_OPTIONS" :key="o" :label="o" :value="o" />
                </el-select>
              </el-form-item>
            </div>

            <!-- Row 3: 控制属性 + 控制频率 + 风险 -->
            <div class="cct-edit-form-grid">
              <el-form-item label="控制属性">
                <el-select v-model="editForm.attribute" placeholder="选择属性">
                  <el-option v-for="o in ATTRIBUTE_OPTIONS" :key="o" :label="o" :value="o" />
                </el-select>
              </el-form-item>
              <el-form-item label="控制频率">
                <el-select v-model="editForm.frequency" placeholder="选择频率">
                  <el-option v-for="o in FREQUENCY_OPTIONS" :key="o" :label="o" :value="o" />
                </el-select>
              </el-form-item>
              <el-form-item label="与控制相关的风险">
                <el-select v-model="editForm.relatedRisk" placeholder="风险等级">
                  <el-option v-for="o in RISK_OPTIONS" :key="o" :label="o" :value="o" />
                </el-select>
              </el-form-item>
            </div>

            <!-- Row 4: 测试方法(多选) + 样本量 -->
            <div class="cct-edit-form-grid">
              <el-form-item label="测试方法" class="cct-edit-form-wide">
                <el-select v-model="editForm.testMethod" multiple collapse-tags placeholder="选择方法">
                  <el-option v-for="o in TEST_METHOD_OPTIONS" :key="o" :label="o" :value="o" />
                </el-select>
              </el-form-item>
              <el-form-item label="范围（样本量）">
                <el-input-number v-model="editForm.sampleSize" :min="0" :controls="false" placeholder="样本量" />
                <div v-if="editSampleSizeHint" class="cct-sample-hint">{{ editSampleSizeHint }}</div>
              </el-form-item>
            </div>
          </el-form>
        </div>

        <!-- 右侧附件上传区 -->
        <div class="cct-edit-attach-area">
          <div class="cct-edit-attach-title">📎 参考资料</div>
          <div class="cct-edit-attach-desc">上传制度文档、访谈记录、流程图等，OCR识别后供AI调用生成控制描述</div>
          <el-upload
            :file-list="editAttachments"
            :auto-upload="false"
            :on-change="handleEditAttachChange"
            :on-remove="handleEditAttachRemove"
            accept=".pdf,.docx,.doc,.png,.jpg,.jpeg,.tif,.tiff"
            :limit="5"
            class="cct-edit-upload"
          >
            <el-tooltip
              content="上传内控手册、流程图、访谈记录、制度文件等，OCR识别后AI可据此生成更准确的控制描述"
              placement="top"
              :show-after="300"
            >
              <el-button size="small" type="primary" plain>
                <el-icon><Upload /></el-icon> 上传文件
              </el-button>
            </el-tooltip>
            <template #tip>
              <div class="cct-upload-tip">支持 PDF/Word/图片，最多5份</div>
            </template>
          </el-upload>
          <!-- 已识别内容预览 -->
          <div v-if="editOcrTexts.length > 0" class="cct-ocr-preview">
            <div class="cct-ocr-preview-title">已识别内容：</div>
            <div v-for="(txt, ti) in editOcrTexts" :key="ti" class="cct-ocr-preview-item">
              <span class="cct-ocr-filename">{{ editAttachments[ti]?.name || `文件${ti+1}` }}</span>
              <span class="cct-ocr-snippet">{{ txt.slice(0, 80) }}{{ txt.length > 80 ? '...' : '' }}</span>
            </div>
          </div>
        </div>
      </div>

      <template #footer>
        <el-button @click="editControlDialogVisible = false">取消</el-button>
        <el-button type="primary" @click="saveEditControlPoint">保存</el-button>
      </template>
    </el-dialog>

    <!-- ═══════════════════════════════════════════════════════════════════
         L1 Control Detail Dialog (80% width)
         ═══════════════════════════════════════════════════════════════════ -->
    <el-dialog
      v-model="controlDialogVisible"
      :title="controlDialogTitle"
      width="80%"
      :close-on-click-modal="false"
      :close-on-press-escape="true"
      destroy-on-close
      append-to-body
      class="cct-l1-dialog"
    >
      <!-- 编制提示琥珀块（方法论上下文，readonly 也展示） -->
      <details v-if="guidanceL1?.sections?.length" class="amber-context">
        <summary>编制提示</summary>
        <div class="amber-context__body">
          <div v-for="(sec, i) in guidanceL1.sections" :key="i" class="amber-context__section">
            <strong>{{ guidanceSectionTitle(sec) }}</strong>
            <p style="white-space: pre-wrap;">{{ sec.content }}</p>
          </div>
        </div>
      </details>

      <CControlTestSubPage
        v-if="controlDialogVisible"
        :wp-id="wpId"
        :project-id="projectId"
        :wp-code="wpCode"
        :page-index="activeControlIndex"
        :page="activeControlPage"
        :control-name="activeControlName"
        :readonly="isReadonly"
        :update-ctrl-page-text="updateCtrlPageText"
        :update-ctrl-page-enum="updateCtrlPageEnum"
        :update-ctrl-page-sample-size="updateCtrlPageSampleSize"
        :add-sample="addSample"
        :remove-sample="removeSample"
        :update-sample-description="updateSampleDescription"
        :update-sample-result="updateSampleResult"
        :update-summary-deviation="handleDeviationBackfill"
        :ai-generate-with-ocr="aiGenerateWithOcr"
        @navigate="handleSubPageNavigate"
      />
      <template #footer>
        <div class="cct-dialog-footer">
          <el-button @click="controlDialogVisible = false">关闭</el-button>
          <el-button
            v-if="activeControlHasDeviation"
            type="warning"
            @click="openDeviationFromControl"
          >
            进入偏差评价 →
          </el-button>
        </div>
      </template>
    </el-dialog>

    <!-- ═══════════════════════════════════════════════════════════════════
         L2 Deviation Decision Tree Dialog (65% width, nested)
         ═══════════════════════════════════════════════════════════════════ -->
    <el-dialog
      v-model="deviationDialogVisible"
      :title="deviationDialogTitle"
      width="65%"
      :close-on-click-modal="false"
      :close-on-press-escape="true"
      destroy-on-close
      append-to-body
      class="cct-l2-dialog"
    >
      <!-- 编制提示琥珀块（偏差评价方法论上下文，readonly 也展示） -->
      <details v-if="guidanceCx2?.sections?.length" class="amber-context">
        <summary>编制提示</summary>
        <div class="amber-context__body">
          <div v-for="(sec, i) in guidanceCx2.sections" :key="i" class="amber-context__section">
            <strong>{{ guidanceSectionTitle(sec) }}</strong>
            <p style="white-space: pre-wrap;">{{ sec.content }}</p>
          </div>
        </div>
      </details>

      <CControlTestDecisionTree
        v-if="deviationDialogVisible"
        :wp-code="wpCode"
        :wp-id="wpId"
        :dev-index="activeDeviationIndex"
        :dev-state="activeDeviationState"
        :control-name="activeDeviationControlName"
        :control-names="allControlNames"
        :control-count="state.summaryRows.length"
        :readonly="isReadonly"
        :update-deviation-step="updateDeviationStep"
        :writeback-defect="writebackDefect"
        :build-defect-summary="buildDefectSummary"
        :exception-desc="activeExceptionDesc"
        :update-exception-desc="updateExceptionDesc"
        :ai-generate-with-ocr="aiGenerateWithOcr"
        @navigate="handleDeviationNavigate"
        @change-dev-index="handleChangeDevIndex"
      />
      <template #footer>
        <div class="cct-dialog-footer">
          <el-button @click="deviationDialogVisible = false">关闭</el-button>
        </div>
      </template>
    </el-dialog>

    <!-- ═══════════════════════════════════════════════════════════════════
         OCR 附件选择器（L1 子页 + Cx-2 偏差评价 AI 生成前共用）
         由本组件唯一持有缓存，向 picker 传入共享 ocrCache
         ═══════════════════════════════════════════════════════════════════ -->
    <OcrAttachmentPicker
      v-model:visible="ocrPickerVisible"
      :wp-id="wpId"
      :project-id="projectId"
      :ocr-cache="ocrCache"
      @confirm="handleOcrConfirm"
      @cancel="handleOcrCancel"
    />
  </div>
</template>

<script setup lang="ts">
import { ref, computed, toRef, onMounted, onBeforeUnmount, watch } from 'vue'
import { useEntrySyncReadiness } from './sync/useEntrySyncReadiness'
import { InfoFilled, Plus, WarningFilled, MagicStick, Upload } from '@element-plus/icons-vue'
import { ElMessage, type UploadRawFile } from 'element-plus'
import { useProjectStore } from '@/stores/project'
import { useCControlTestData } from '@/composables/useCControlTestData'
import { createEmptyState, type DecisionTreeState } from '@/composables/useDeviationDecisionTree'
import { CYCLE_CONFIG } from './composables/useCControlTest'
import GtIndexChip from '@/components/workpaper/GtIndexChip.vue'
import GtOnlyOfficeSheet from '@/components/workpaper/GtOnlyOfficeSheet.vue'
// C canary 双向回写接线（spec c-cycle-sync-foundation-and-first-canary Task 22-23）：
// 参照 D4 模式接入 useWorkpaperSyncBridge + WorkpaperSyncEditorHost，经 capabilityForEntry 门控。
// capability 未裁决为 bidirectional 时优雅降级到 GtOnlyOfficeSheet 只读展示（BP 阻塞解除后自动启用真双向）。
import { useWorkpaperSyncBridge, WP_BRIDGE_IN_FLIGHT_STATES } from './sync/useWorkpaperSyncBridge'
import { capabilityForEntry } from './sync/workpaperSyncCapability'
import WorkpaperSyncEditorHost from './sync/WorkpaperSyncEditorHost.vue'
import CControlTestSummaryTable from './cControlTest/CControlTestSummaryTable.vue'
import CControlTestSubPage from './cControlTest/CControlTestSubPage.vue'
import CControlTestDecisionTree from './cControlTest/CControlTestDecisionTree.vue'
import OcrAttachmentPicker from './cControlTest/OcrAttachmentPicker.vue'
import { useOcrAttachmentCache, OCR_CONTEXT_KEY } from '@/composables/useOcrAttachmentCache'
import { eventBus } from '@/utils/eventBus'

// ─── Props ───────────────────────────────────────────────────────────────────

const props = defineProps<{
  wpId: string
  projectId: string
  wpCode: string
  year: number
  readonly?: boolean
  sheetName?: string
}>()

const emit = defineEmits<{
  (e: 'save'): void
  (e: 'completed'): void
  (e: 'navigate-sheet', sheetName: string): void
}>()

// ─── Derived ─────────────────────────────────────────────────────────────────

const cycleNum = computed(() => {
  // "C14-2" → 14, "C14" → 14
  const code = props.wpCode || ''
  const m = code.match(/^C(\d+)/i)
  return m ? parseInt(m[1], 10) : 2
})
/** 检测当前 sheetName 是否为偏差评价表 (Cx-2) */
const isDeviationSheet = computed(() => {
  const sn = props.sheetName || ''
  // 匹配 "C2-2评价控制偏差" / "C14-2评价控制偏差" / 含 "-2" 的偏差sheet
  return /C\d+-2/i.test(sn) || /评价控制偏差/.test(sn)
})
const wpIdRef = toRef(props, 'wpId')
const projectIdRef = toRef(props, 'projectId')
const wpCodeRef = toRef(props, 'wpCode')
const isReadonly = computed(() => props.readonly ?? false)

const cycleName = computed(() => {
  const config = CYCLE_CONFIG[cycleNum.value]
  return config?.name || `循环${cycleNum.value}`
})

/** B23 流程编号（用于 GtIndexChip context） */
const b23Context = computed(() => {
  const config = CYCLE_CONFIG[cycleNum.value]
  if (!config) return ''
  return `${config.name} — 流程${config.b23ProcessNum}`
})

/** B50 上下文（用于 GtIndexChip context） */
const b50Context = computed(() => {
  const config = CYCLE_CONFIG[cycleNum.value]
  if (!config) return ''
  return `${config.name} — 控制风险评估`
})

// ─── Project Info ────────────────────────────────────────────────────────────

const projectStore = useProjectStore()
const clientName = computed(() => projectStore.clientName || '')

// ─── Data Composable ─────────────────────────────────────────────────────────

/**
 * 偏差评价独立底稿(Cx-2)需要加载主底稿(Cx)的checklist_responses数据。
 * 当 wpCode 为 "C14-2" 等格式时，用主底稿的 wpCode "C14" 来解析数据。
 * 但 wpId 仍然用当前底稿的 ID（数据实际存储位置）。
 *
 * 注意：account_package 合并场景下，从 C14 tab 切换到 C14-2 tab 时，
 * wpId 和 wpCode 都是 C14 的（由 GtWpRenderer 传入），不会触发此逻辑。
 * 此逻辑仅在用户直接打开 C14-2 独立底稿时触发。
 */
const effectiveWpCodeRef = computed(() => {
  // "C14-2" → "C14"（去除 -2 后缀，确保 extractCycleNumber 和数据前缀正确）
  const code = props.wpCode || ''
  return code.replace(/-\d+$/, '')
})

const { state, loading, selfLoad, flushPendingSaves,
  updateSummaryText, updateSummaryEnum, updateSummarySampleSize,
  addControlPoint, removeControlPoint,
  updateCtrlPageText, updateCtrlPageEnum, updateCtrlPageSampleSize,
  addSample, removeSample, updateSampleDescription, updateSampleResult,
  updateDeviationStep, ensureDeviationSlots, writebackDefect, buildDefectSummary,
  updateCycleConclusion } =
  useCControlTestData(wpIdRef, projectIdRef, effectiveWpCodeRef, isReadonly)

// ─── Guidance (编制提示琥珀块) ────────────────────────────────────────────────

/**
 * render-config `html_data.guidance` 琥珀块的**本地** section 形状
 * —— 不是 G-C0 wire 的 `GuidanceSection`（字段口径不同）。故显式命名，避免本地重复声明 C0 顶层符号。
 *
 * 🔴 数据真源（backend/data/wp_guidance/*.json）section 键是 title/content；
 * 历史接口设计写 heading（spec c-control-test-popup-enhance 需求 2.2），前端照抄了
 * heading ⇒ 打开 L1/Cx-2 琥珀块标题恒为空（2026-12-27 实测 402 个 JSON 0 个 heading 键）。
 * 读 title 兜底 heading 兼容两代数据。
 */
interface RenderConfigGuidanceSection {
  heading?: string
  title?: string
  content: string
}
interface GuidanceData {
  wp_code: string
  title: string
  sections: RenderConfigGuidanceSection[]
  source: string
}

/** 取 section 标题：数据真源键是 title，heading 为历史接口名兜底 */
function guidanceSectionTitle(sec: RenderConfigGuidanceSection): string {
  return sec.title ?? sec.heading ?? ''
}

/** L1 Dialog 编制提示（来自 render-config html_data.guidance） */
const guidanceL1 = ref<GuidanceData | null>(null)
/** Cx-2 偏差评价编制提示（来自 render-config html_data.guidance_cx2） */
const guidanceCx2 = ref<GuidanceData | null>(null)

/** 从 render-config 加载 guidance / guidance_cx2（缺失静默降级为 null） */
async function loadGuidance(): Promise<void> {
  if (!props.wpId) return
  try {
    const res = await http.get(
      `/api/workpapers/${props.wpId}/render-config`,
      { params: { force_component_type: 'c-control-test' }, _silent: true } as any,
    )
    const sheets = res?.data?.data?.sheets || res?.data?.sheets || []
    const htmlData = sheets[0]?.html_data || {}
    guidanceL1.value = htmlData.guidance || null
    guidanceCx2.value = htmlData.guidance_cx2 || null
  } catch {
    // 加载失败静默降级：琥珀块 v-if 隐藏
    guidanceL1.value = null
    guidanceCx2.value = null
  }
}

// ─── OCR 附件选择缓存 + AI 生成集成（Task 10.1 / 11.1 / 12.1） ─────────────────

/**
 * dialog 级 OCR 附件缓存。
 * - ocrCache：组件生命周期持久（重复 AI 生成不重复 OCR），resetListCache 不清除它
 * - attachmentList：dialog session 内缓存，dialog 关闭时 resetListCache()
 * 由本组件（父级）唯一持有，向 OcrAttachmentPicker 传入共享的 ocrCache。
 */
const {
  ocrCache,
  attachmentList,
  attachmentListLoaded,
  loadAttachments,
  resetListCache,
} = useOcrAttachmentCache()

/** OcrAttachmentPicker 显隐 */
const ocrPickerVisible = ref(false)
/** 当前挂起的取件 Promise resolver（picker confirm/cancel 时兑现） */
let ocrPickerResolve: ((payload: { ocrText: string; failedIds: string[] }) => void) | null = null

/** 打开附件选择器并等待用户确认/取消，返回 OCR 文本与失败 ID */
function pickOcrText(): Promise<{ ocrText: string; failedIds: string[] }> {
  return new Promise((resolve) => {
    ocrPickerResolve = resolve
    ocrPickerVisible.value = true
  })
}

/** picker 确认：兑现 Promise 并关闭 */
function handleOcrConfirm(payload: { ocrText: string; failedIds: string[] }): void {
  ocrPickerVisible.value = false
  if (ocrPickerResolve) {
    ocrPickerResolve(payload)
    ocrPickerResolve = null
  }
}

/** picker 取消：以空文本兑现 Promise（不阻塞 AI 生成） */
function handleOcrCancel(): void {
  ocrPickerVisible.value = false
  if (ocrPickerResolve) {
    ocrPickerResolve({ ocrText: '', failedIds: [] })
    ocrPickerResolve = null
  }
}

/**
 * 共享 AI 生成流程（供 L1 子页与 Cx-2 偏差评价复用）。
 *
 * 流程：
 * 1. 加载底稿附件列表（判断是否存在可选附件）
 * 2. 若存在附件 → 弹出 OcrAttachmentPicker，等待用户勾选并 OCR 识别 → 得到 ocrText
 *    若无附件（Req 5.4）→ 跳过选择器，直接生成
 * 3. 有 ocrText 时并入 context["参考资料（OCR识别）"]
 * 4. 调用通用端点 /ai/generate-text，返回生成文本（失败返回空串）
 *
 * @returns 生成的文本内容；失败或无返回时为空串
 */
async function aiGenerateWithOcr(params: {
  section: string
  prompt: string
  existingContent: string
  context: Record<string, string>
}): Promise<string> {
  if (!props.wpId) return ''

  const context: Record<string, string> = { ...params.context }

  // 加载附件列表以判断是否需要弹出选择器（Req 4.1 / 5.4）
  await loadAttachments(props.wpId)
  if (attachmentList.value.length > 0) {
    const { ocrText } = await pickOcrText()
    if (ocrText) {
      context[OCR_CONTEXT_KEY] = ocrText
    }
  }

  try {
    const res = await http.post(
      `/api/workpapers/${props.wpId}/ai/generate-text`,
      {
        prompt: params.prompt,
        context,
        existingContent: params.existingContent || '',
        section: params.section,
      },
      { _silent: true } as any,
    )
    return res?.data?.data?.content || res?.data?.content || res?.data?.text || ''
  } catch {
    return ''
  }
}

// ─── Dialog State ────────────────────────────────────────────────────────────

/** L1 控制测试详情弹窗 */
const controlDialogVisible = ref(false)
const activeControlIndex = ref(0)

/** L2 偏差评价弹窗 */
const deviationDialogVisible = ref(false)
const activeDeviationIndex = ref(0)

/** Cx-2 偏差评价双模式切换 */
const deviationViewMode = ref<'structured' | 'online-edit'>('structured')
const deviationModeOptions = [
  { label: '结构化视图', value: 'structured' },
  { label: '在线编辑', value: 'online-edit' },
]

// ─── C canary 双向回写桥（spec c-cycle-sync-foundation-and-first-canary Task 22-23）───
// 参照 D4：偏差评价 online-edit 从纯 GtOnlyOfficeSheet（只读展示）升级为经 sync bridge 的双向。
// 🔴 capability 门控：C canary manifest 当前 capability=single_onlyoffice（未裁决 bidirectional，
//    后端 adapter/contract 是 BP 阻塞项）。capability 非 bidirectional 时 canUseSyncBridge=false，
//    降级到 GtOnlyOfficeSheet 展示；BP 阻塞解除、后端裁决 bidirectional 后自动启用真双向。
const C_CANARY_ENTRY_ID = 'xlsx/gt-c-control-test'
const cSyncCapability = capabilityForEntry(C_CANARY_ENTRY_ID)
/**
 * capability 裁决为 bidirectional 才走 sync bridge（否则降级 OO 展示）。
 *
 * 🔴 **本判断是唯一防线，禁削弱**：bridge 内部的 `switchToOnlyOffice()` 只校验
 * `supportedModesForCapability(capability).includes('oo')`，而
 * `CAPABILITY_MODES.single_onlyoffice = ['oo']` **包含 `'oo'`** ⇒ 当前 capability
 * （`single_onlyoffice`）下 bridge **不会 refuse**，会照常尝试进 OO 并打后端
 * pending-mutation / materialize 端点 —— 而 C 域后端 adapter / contract 尚未交付
 * （BP-1 ~ BP-5、BP-7）⇒ 必然 422。故必须在**宿主侧**显式按 `=== 'bidirectional'` 拦住，
 * 不能依赖 bridge 自校验。
 */
const canUseSyncBridge = computed(() => cSyncCapability === 'bidirectional')

const cSyncEntryId = ref(C_CANARY_ENTRY_ID)
// sheetKey 按当前偏差循环编号（Cx-2）区分：c{n}-deviation-managed
const cSyncSheetKey = computed(() => `c${cycleNum.value}-deviation-managed`)
const cSyncEditorHostRef = ref<{ forceSave: () => Promise<{ operationId: string }> } | null>(null)
const cSyncSwitching = ref(false)

const cSyncBridge = useWorkpaperSyncBridge({
  entryId: cSyncEntryId,
  wpId: wpIdRef,
  projectId: projectIdRef,
  sheetKey: cSyncSheetKey,
  capability: cSyncCapability,
  flushHtml: async () => {
    // 先落盘结构化视图未保存的编辑，再交回 projection 与 expected revision。
    await flushPendingSaves()
    const snap = await readCStoreProjection()
    return {
      expectedRevision: snap.expectedRevision,
      projection: snap.projection,
      sheetKey: cSyncSheetKey.value,
    }
  },
  reloadHtml: async () => {
    // OO→HTML 后重载结构化数据（selfLoad 经 composable 重新拉底稿响应）。
    await selfLoad()
    syncDeviationViewState()
  },
  // 🔴 降级态不得引入改造前不存在的副作用：bridge 构造时会无条件
  //    `window.addEventListener('beforeunload', ...)`。capability 未裁决 bidirectional 时
  //    永不进 OO ⇒ 该监听器恒早退（dirty 为假），但仍是多余的全局监听 ⇒ 显式关掉。
  //    裁决为 bidirectional 后自动装上（届时确实需要它阻断脏数据离开）。
  installBeforeUnload: cSyncCapability === 'bidirectional',
})

const cSyncDescriptor = computed(() => cSyncBridge.descriptor.value)
const cSyncBusy = computed(
  () =>
    cSyncSwitching.value
    || (WP_BRIDGE_IN_FLIGHT_STATES as readonly string[]).includes(String(cSyncBridge.state.value)),
)

/** 读取当前 entry 的 store projection（BP 阻塞期后端未就绪时返回空投影，桥自会降级）。 */
async function readCStoreProjection(): Promise<{ expectedRevision: number; projection: unknown }> {
  try {
    const { readStoreProjection } = await import('./sync/workpaperSyncApi')
    const snap = await readStoreProjection({
      projectId: projectIdRef.value,
      wpId: wpIdRef.value,
      entryId: C_CANARY_ENTRY_ID,
    } as any)
    return { expectedRevision: (snap as any).expectedRevision, projection: (snap as any).projection }
  } catch {
    // 后端 projection 端点未就绪（BP 阻塞期）→ 返回空投影，桥拒绝进 OO 并降级。
    return { expectedRevision: 0, projection: null }
  }
}

/** 偏差 online-edit 时切换到 OO（经 sync bridge，仅 capability=bidirectional 时生效）。 */
async function switchDeviationToOnlineEdit(): Promise<void> {
  if (!canUseSyncBridge.value) return
  cSyncSwitching.value = true
  try {
    await cSyncBridge.switchToOnlyOffice()
  } catch {
    // 失败保持结构化视图；错误已由桥写入 lastError/feedback。
    deviationViewMode.value = 'structured'
  } finally {
    cSyncSwitching.value = false
  }
}

// deviationViewMode 变化时驱动 sync bridge（仅当 capability 就绪）。
watch(deviationViewMode, (mode) => {
  if (!canUseSyncBridge.value) return
  if (mode === 'online-edit') {
    void switchDeviationToOnlineEdit()
  } else if (cSyncBridge.mode.value === 'oo') {
    // 切回结构化：clean close（未改动）或强制保存后回表单。
    if (!cSyncBridge.dirty.value) {
      void cSyncBridge.leaveWithoutSaving()
    } else if (cSyncBridge.canForcesave.value && cSyncEditorHostRef.value) {
      void cSyncEditorHostRef.value.forceSave()
    } else {
      cSyncBridge.persistMode('html')
    }
  }
})

/** 偏差评价引导步骤（可点击跳转） */
const deviationGuidanceSteps = [
  { num: 1, label: '①', text: '判断控制偏差' },
  { num: 2, label: '②', text: '确定偏差性质' },
  { num: 3, label: '③', text: '确定应对措施' },
  { num: 4, label: '④', text: '扩大样本验证' },
  { num: 5, label: '⑤', text: '缺陷评价(A14)' },
  { num: 6, label: '⑥', text: '设计缺陷判断' },
] as const

const standaloneDecisionTreeRef = ref<InstanceType<typeof CControlTestDecisionTree> | null>(null)
const activeGuidanceStep = ref<number | null>(null)

function scrollToDeviationStep(step: number) {
  activeGuidanceStep.value = step
  standaloneDecisionTreeRef.value?.scrollToStep(step)
}

// ─── L0 → L1: Control Page helpers ──────────────────────────────────────────

/** 当前 L1 控制测试子页数据 */
const activeControlPage = computed(() => {
  const idx = activeControlIndex.value
  if (idx >= 0 && idx < state.value.controlPages.length) {
    return state.value.controlPages[idx]
  }
  return { attribute: '', frequency: '', relatedRisk: '', testMethod: '',
    testProcedure: '', populationDef: '', populationSource: '',
    sampleSize: null, samplingMethod: '', samplingProcess: '',
    deviationDef: '', samples: [] }
})

/** 当前 L1 控制点名称 */
const activeControlName = computed(() => {
  const idx = activeControlIndex.value
  if (idx >= 0 && idx < state.value.summaryRows.length) {
    return state.value.summaryRows[idx].controlName || ''
  }
  return ''
})

/** 当前 L1 控制点是否有偏差 */
const activeControlHasDeviation = computed(() => {
  const idx = activeControlIndex.value
  if (idx >= 0 && idx < state.value.summaryRows.length) {
    return state.value.summaryRows[idx].hasDeviation === '是'
  }
  return false
})

/** L1 Dialog 标题 */
const controlDialogTitle = computed(() => {
  const idx = activeControlIndex.value + 1
  const name = activeControlName.value
  return `${props.wpCode}-1-${idx} ${name || '控制测试'} — 控制测试详情`
})

// ─── L1 → L2: Deviation helpers ─────────────────────────────────────────────

/** 当前 L2 偏差评价状态 */
const activeDeviationState = computed<DecisionTreeState>(() => {
  const idx = activeDeviationIndex.value
  if (idx >= 0 && idx < state.value.deviationStates.length) {
    const s = state.value.deviationStates[idx]
    // 必须展开为新对象以强制 computed 追踪深层属性变化
    // 否则原地修改 step1/step2 等属性不会触发 computed 重算 → 子组件不重渲染
    return { ...s }
  }
  return createEmptyState()
})

/** 当前 L2 偏差评价控制点名称 */
const activeDeviationControlName = computed(() => {
  const idx = activeDeviationIndex.value
  if (idx >= 0 && idx < state.value.summaryRows.length) {
    return state.value.summaryRows[idx].controlName || ''
  }
  return ''
})

/** L2 Dialog 标题 */
const deviationDialogTitle = computed(() => {
  const idx = activeDeviationIndex.value + 1
  const name = activeDeviationControlName.value
  return `${props.wpCode}-2 评价控制偏差 — 控制点${idx}: ${name || ''}`
})

/** 全部控制点名称列表 */
const allControlNames = computed(() => {
  return state.value.summaryRows.map(r => r.controlName || '')
})

/** 是否有任意控制点存在偏差 */
const hasSomeDeviation = computed(() => {
  return state.value.summaryRows.some(r => r.hasDeviation === '是')
})

// ─── 控制例外描述 (持久化) ───────────────────────────────────────────────────

/** 当前选中控制点的例外描述 */
const activeExceptionDesc = computed(() => {
  const idx = activeDeviationIndex.value
  if (idx >= 0 && idx < state.value.deviationStates.length) {
    return (state.value.deviationStates[idx] as any)?.exceptionDesc || ''
  }
  return ''
})

/** 更新控制点的例外描述（持久化到 checklist_responses） */
function updateExceptionDesc(devIndex: number, desc: string) {
  if (isReadonly.value) return
  // 利用 updateDeviationStep 来保存例外描述（复用 deviation 持久化通道）
  updateDeviationStep(devIndex, 'exceptionDesc', desc)
}

// ─── Navigation Handlers ─────────────────────────────────────────────────────

/**
 * 汇总表 @navigate 事件处理
 * - `ctrl-{m}` → 打开 L1 Dialog
 * - `directory` → 忽略（L0 始终可见）
 */
function handleSummaryNavigate(view: string) {
  const ctrlMatch = view.match(/^ctrl-(\d+)$/)
  if (ctrlMatch) {
    const idx = parseInt(ctrlMatch[1], 10) - 1
    openControlDialog(idx)
    return
  }
  // 'directory' 等其他事件在 L0 模式下忽略
}

/**
 * 子页 @navigate 事件处理
 * - `summary` / `directory` → 关闭 L1 Dialog
 * - `deviation-{m}` → 打开 L2 Dialog
 */
function handleSubPageNavigate(view: string) {
  if (view === 'summary' || view === 'directory') {
    controlDialogVisible.value = false
    return
  }
  const devMatch = view.match(/^deviation-(\d+)$/)
  if (devMatch) {
    const idx = parseInt(devMatch[1], 10) - 1
    openDeviationDialog(idx)
    return
  }
}

/**
 * 偏差评价 @navigate 事件处理
 * - `summary` / `directory` → 关闭 L2 Dialog
 */
function handleDeviationNavigate(view: string) {
  if (view === 'summary' || view === 'directory') {
    deviationDialogVisible.value = false
    return
  }
}

/** 切换偏差评价的控制点索引 */
function handleChangeDevIndex(index: number) {
  activeDeviationIndex.value = index
}

/** 独立偏差评价视图的导航处理 */
function handleDeviationNavigateStandalone(view: string) {
  if (view !== 'summary' && view !== 'directory') return
  const code = props.wpCode || ''
  // 独立 Cx-2 底稿（无合并包汇总 tab）→ 浏览器后退
  if (/-\d+$/.test(code)) {
    window.history.back()
    return
  }
  // 合并包：切回 Cx 汇总表 tab
  emit('navigate-sheet', `C${cycleNum.value}控制测试`)
}

// ─── Dialog Openers ──────────────────────────────────────────────────────────

/** 打开 L1 控制测试详情 Dialog */
function openControlDialog(index: number) {
  activeControlIndex.value = index
  controlDialogVisible.value = true
}

/** 打开 L2 偏差评价 Dialog */
function openDeviationDialog(index: number) {
  activeDeviationIndex.value = index
  deviationDialogVisible.value = true
}

/** 从 L1 的 "进入偏差评价" 按钮打开 L2 */
function openDeviationFromControl() {
  openDeviationDialog(activeControlIndex.value)
}

// ─── Deviation Backfill ──────────────────────────────────────────────────────

/** 偏差回填汇总表 */
function handleDeviationBackfill(pageIndex: number, hasDeviation: '是' | '否') {
  if (isReadonly.value) return
  if (pageIndex >= 0 && pageIndex < state.value.summaryRows.length) {
    // 同值不保存由 updateSummaryEnum 统一处理（重载样本等引起的回填）
    updateSummaryEnum(pageIndex, 'hasDeviation', hasDeviation)
  }
}

// ─── Edit Control Point Dialog (L0.5) ────────────────────────────────────────

/** 命名区域下拉常量 */
const ASSERTION_OPTIONS = ['存在/发生', '完整性', '准确性/计价和分摊', '权利和义务', '截止', '分类', '列报']
const ATTRIBUTE_OPTIONS = ['人工的', '自动化的', '人工依赖信息系统控制']
const FREQUENCY_OPTIONS = ['每笔交易', '每天', '每周', '每半月', '每月', '每季度', '每年', '非常规/低运行频率', '其他']
const RISK_OPTIONS = ['高', '中', '低']
const TEST_METHOD_OPTIONS = ['询问', '检查', '观察', '重新执行', '前期', '前推', '利用内部审计工作', '利用服务机构的审计报告']

interface EditFormData {
  subProcess: string
  controlId: string
  controlName: string
  description: string
  affectedItems: string
  assertion: string[]
  attribute: string
  frequency: string
  relatedRisk: string
  testMethod: string[]
  sampleSize: number | null
  hasDeviation: string
  remediation: string
  defect: string
}

function createEmptyEditForm(): EditFormData {
  return {
    subProcess: '', controlId: '', controlName: '', description: '',
    affectedItems: '', assertion: [], attribute: '', frequency: '',
    relatedRisk: '', testMethod: [], sampleSize: null, hasDeviation: '',
    remediation: '', defect: '',
  }
}

const editControlDialogVisible = ref(false)
const editControlIndex = ref<number | null>(null) // null = new, number = edit existing
const editForm = ref<EditFormData>(createEmptyEditForm())

const editControlDialogTitle = computed(() =>
  editControlIndex.value === null ? '新增控制点' : `编辑控制点 — ${editForm.value.controlName || ''}`,
)

/** 各循环对应的placeholder示例（动态按wpCode区分） */
const cyclePlaceholders = computed(() => {
  const placeholders: Record<number, { subProcess: string; controlId: string; affectedItems: string }> = {
    2:  { subProcess: '如：销售订单处理', controlId: '如：SO-001', affectedItems: '如：销售收入、应收账款' },
    3:  { subProcess: '如：现金收付流程', controlId: '如：CM-001', affectedItems: '如：货币资金、银行存款' },
    4:  { subProcess: '如：采购订单审批', controlId: '如：PO-001', affectedItems: '如：应付账款、采购成本' },
    5:  { subProcess: '如：投资决策审批', controlId: '如：INV-001', affectedItems: '如：长期股权投资、投资收益' },
    6:  { subProcess: '如：固定资产购置', controlId: '如：FA-001', affectedItems: '如：固定资产、累计折旧' },
    7:  { subProcess: '如：工程项目立项', controlId: '如：CIP-001', affectedItems: '如：在建工程、工程物资' },
    8:  { subProcess: '如：无形资产确认', controlId: '如：IA-001', affectedItems: '如：无形资产、长期待摊费用' },
    9:  { subProcess: '如：研发立项审批', controlId: '如：RD-001', affectedItems: '如：研发费用、开发支出' },
    10: { subProcess: '如：薪酬计提发放', controlId: '如：HR-001', affectedItems: '如：应付职工薪酬、管理费用' },
    11: { subProcess: '如：费用报销审批', controlId: '如：ADM-001', affectedItems: '如：管理费用、其他应收款' },
    12: { subProcess: '如：纳税申报', controlId: '如：TAX-001', affectedItems: '如：应交税费、税金及附加' },
    13: { subProcess: '如：借款合同管理', controlId: '如：DEBT-001', affectedItems: '如：短期借款、应付利息' },
    14: { subProcess: '如：租赁合同签订', controlId: '如：LEASE-001', affectedItems: '如：使用权资产、租赁负债' },
    15: { subProcess: '如：关联交易审批', controlId: '如：RP-001', affectedItems: '如：关联方应收/应付、关联交易' },
  }
  return placeholders[cycleNum.value] || placeholders[2]
})

/** 样本量提示（基于频率） */
const editSampleSizeHint = computed(() => {
  const freq = editForm.value.frequency
  if (!freq) return ''
  const hints: Record<string, string> = {
    '每年': '建议: 1',
    '每季度': '建议: 2',
    '每月': '建议: 2~5',
    '每周': '建议: 5~15',
    '每半月': '建议: 10%~20%(最多40)',
    '每天': '建议: 20~40',
    '每笔交易': '建议: 25~60',
  }
  return hints[freq] || ''
})

/** 打开编辑控制点 Dialog */
function openEditControlDialog(index: number | null) {
  // 重置附件和OCR状态
  editAttachments.value = []
  editOcrTexts.value = []

  if (index !== null && index >= 0 && index < state.value.summaryRows.length) {
    // Edit existing
    const row = state.value.summaryRows[index]
    editForm.value = {
      subProcess: row.subProcess || '',
      controlId: row.controlId || '',
      controlName: row.controlName || '',
      description: row.description || '',
      affectedItems: row.affectedItems || '',
      assertion: row.assertion ? row.assertion.split(',').map(s => s.trim()).filter(Boolean) : [],
      attribute: row.attribute || '',
      frequency: row.frequency || '',
      relatedRisk: row.relatedRisk || '',
      testMethod: row.testMethod ? row.testMethod.split(',').map(s => s.trim()).filter(Boolean) : [],
      sampleSize: row.sampleSize ?? null,
      hasDeviation: row.hasDeviation || '',
      remediation: row.remediation || '',
      defect: row.defect || '',
    }
    editControlIndex.value = index
  } else {
    // New
    editForm.value = createEmptyEditForm()
    editControlIndex.value = null
  }
  editControlDialogVisible.value = true
}

/** 保存编辑控制点 */
function saveEditControlPoint() {
  const form = editForm.value
  if (!form.controlName?.trim()) {
    ElMessage.warning('控制名称不能为空')
    return
  }

  if (editControlIndex.value === null) {
    // New: add row then update all fields
    addControlPoint(form.controlName.trim())
    const idx = state.value.summaryRows.length - 1
    applyEditFormToRow(idx, form)
  } else {
    // Edit existing: update all fields
    applyEditFormToRow(editControlIndex.value, form)
  }

  editControlDialogVisible.value = false
  ElMessage.success(editControlIndex.value === null ? '控制点已添加' : '控制点已更新')
}

/** 将表单数据写入指定行 */
function applyEditFormToRow(idx: number, form: EditFormData) {
  // Text fields
  const textFields = ['subProcess', 'controlId', 'controlName', 'description', 'affectedItems', 'remediation', 'defect'] as const
  for (const key of textFields) {
    if (form[key]) updateSummaryText(idx, key, form[key])
  }
  // Enum fields (multi-select stored as comma-separated)
  if (form.assertion.length) updateSummaryEnum(idx, 'assertion', form.assertion.join(','))
  if (form.testMethod.length) updateSummaryEnum(idx, 'testMethod', form.testMethod.join(','))
  // Single enum fields
  if (form.attribute) updateSummaryEnum(idx, 'attribute', form.attribute)
  if (form.frequency) updateSummaryEnum(idx, 'frequency', form.frequency)
  if (form.relatedRisk) updateSummaryText(idx, 'relatedRisk', form.relatedRisk)
  if (form.hasDeviation) updateSummaryEnum(idx, 'hasDeviation', form.hasDeviation)
  // Sample size
  if (form.sampleSize !== null) updateSummarySampleSize(idx, form.sampleSize)
}

// ─── 附件上传 + OCR + AI 生成 ────────────────────────────────────────────────

import http from '@/utils/http'

/** 作为 el-upload 的 file-list 回传，raw 用 el-upload 自己的文件类型（File + uid） */
interface EditAttachFile {
  name: string
  raw?: UploadRawFile
  uid?: number
}

const editAttachments = ref<EditAttachFile[]>([])
const editOcrTexts = ref<string[]>([])
const aiGenerating = ref(false)

function handleEditAttachChange(file: any) {
  // el-upload on-change callback
  const raw = file.raw || file
  if (!raw) return
  editAttachments.value.push({ name: raw.name || file.name, raw, uid: file.uid })
  // 自动OCR识别
  doOcrForAttach(editAttachments.value.length - 1, raw)
}

function handleEditAttachRemove(file: any) {
  const idx = editAttachments.value.findIndex(f => f.uid === file.uid || f.name === file.name)
  if (idx >= 0) {
    editAttachments.value.splice(idx, 1)
    editOcrTexts.value.splice(idx, 1)
  }
}

/** OCR识别单个附件 */
async function doOcrForAttach(index: number, rawFile: File): Promise<void> {
  const formData = new FormData()
  formData.append('file', rawFile)
  try {
    const res = await http.post(
      `/api/workpapers/${props.wpId}/d4/contract-ocr`,
      formData,
      { headers: { 'Content-Type': 'multipart/form-data' }, _silent: true } as any,
    )
    const data = res?.data?.data ?? res?.data
    // 原文在 ocr_text；extracted_fields 是合同字段（编号 / 对方 / 金额…），原先把它们拼起来当原文交给 AI
    const text = data?.ocr_text || data?.extracted_fields?.full_text || ''
    // 确保 editOcrTexts 与 editAttachments 索引对齐
    while (editOcrTexts.value.length <= index) editOcrTexts.value.push('')
    editOcrTexts.value[index] = String(text).slice(0, 2000) // 截断防过长
  } catch {
    // OCR失败静默处理，附件已保留
    while (editOcrTexts.value.length <= index) editOcrTexts.value.push('')
    editOcrTexts.value[index] = ''
  }
}

/** AI生成控制描述（参考编制提示 + 已填字段 + 附件OCR文本） */
async function handleAiGenerateDescription(): Promise<void> {
  if (aiGenerating.value) return
  aiGenerating.value = true
  try {
    const form = editForm.value
    // 构建context
    const context: Record<string, string> = {}
    if (form.subProcess) context['子流程'] = form.subProcess
    if (form.controlName) context['控制名称'] = form.controlName
    if (form.controlId) context['控制编号'] = form.controlId
    if (form.attribute) context['控制属性'] = form.attribute
    if (form.frequency) context['控制频率'] = form.frequency
    if (form.affectedItems) context['受影响交易'] = form.affectedItems
    if (form.assertion.length) context['认定'] = form.assertion.join('、')
    if (form.testMethod.length) context['测试方法'] = form.testMethod.join('、')

    // 附件OCR文本作为参考资料
    const ocrMaterial = editOcrTexts.value.filter(t => t.trim()).join('\n---\n')
    if (ocrMaterial) context[OCR_CONTEXT_KEY] = ocrMaterial.slice(0, 3000)

    // 编制提示作为system指令的一部分
    const systemHint = '请根据以下信息，生成一段专业的内部控制活动描述（100~200字），需包含：谁执行、什么频率、做什么、产生什么证据、如何复核。'

    const res = await http.post(
      `/api/workpapers/${props.wpId}/ai/generate-text`,
      {
        prompt: systemHint,
        context,
        existingContent: form.description || '',
        section: 'control-description',
      },
      { _silent: true } as any,
    )
    const generated = res?.data?.data?.content || res?.data?.content || res?.data?.text || ''
    if (generated) {
      editForm.value.description = generated
      ElMessage.success('AI已生成控制描述')
    } else {
      ElMessage.info('AI未返回内容，请手动填写')
    }
  } catch {
    ElMessage.warning('AI服务暂不可用，请手动填写')
  } finally {
    aiGenerating.value = false
  }
}

// ─── FAB: 新增控制点 ────────────────────────────────────────────────────────

function handleFabAdd() {
  openEditControlDialog(null)
}

// ─── Lifecycle ───────────────────────────────────────────────────────────────

/**
 * 附件上传事件：使附件列表缓存失效，下次加载时刷新（Req 6.4 / Task 12.1）。
 * 仅重置列表加载标志，ocrCache 保留（组件生命周期持久）。
 */
function onAttachmentUploaded(): void {
  attachmentListLoaded.value = false
}

onMounted(async () => {
  await selfLoad()
  syncDeviationViewState()
  loadGuidance()
  // 订阅附件上传事件 → 刷新附件列表缓存
  eventBus.on('attachment:uploaded', onAttachmentUploaded)
})

watch(
  () => [isDeviationSheet.value, props.sheetName, loading.value] as const,
  () => {
    if (!loading.value) syncDeviationViewState()
  },
)

/**
 * L1 / Cx-2 弹窗生命周期缓存管理（Task 12.1）：
 * - 打开时 loadAttachments 预热附件列表
 * - 关闭时 resetListCache 清列表缓存（ocrCache 保留）
 */
watch(
  () => controlDialogVisible.value || deviationDialogVisible.value,
  (open) => {
    if (open) {
      if (props.wpId) loadAttachments(props.wpId)
    } else {
      resetListCache()
    }
  },
)

/** 进入 Cx-2 视图时补齐偏差槽位（修复合并包 tab 切换后单选无法编辑） */
function syncDeviationViewState() {
  if (!isDeviationSheet.value) return
  ensureDeviationSlots()
}

onBeforeUnmount(() => {
  flushPendingSaves()
  eventBus.off('attachment:uploaded', onAttachmentUploaded)
})
/**
 * 同步能力单源（spec workpaper-html-onlyoffice-bidirectional-writeback-closure
 * · task 3.5 / AC 1.4）：模式开关可见性来自 entry 级三层事实，不由本宿主判断。
 * 声明位置在 setup 末尾是有意的（`watch(immediate)` 会立即读 props，放前面会撞 TDZ）。
 */
const SYNC_ENTRY_ID = 'xlsx/gt-c-control-test'
const cctEntrySync = useEntrySyncReadiness({
  projectId: () => String(props.projectId ?? ''),
  wpId: () => String(props.wpId ?? ''),
  entryId: () => SYNC_ENTRY_ID,
})

</script>

<style scoped>
.c-control-test {
  padding: 16px;
  max-width: 1200px;
  margin: 0 auto;
  font-size: var(--wp-font-size, 13px);
  position: relative;
}

.c-control-test.is-readonly {
  pointer-events: auto;
}

.loading-container {
  padding: 24px;
}

/* ─── Header ─── */
.cct-header {
  margin-bottom: 16px;
}

.cct-header-title {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 8px;
}

.cct-cycle-badge {
  background: #e6f7ff;
  color: #1890ff;
  padding: 4px 12px;
  border-radius: 4px;
  font-size: var(--wp-font-size, 13px);
  font-weight: 600;
}

.cct-cycle-name {
  font-size: 18px;
  font-weight: 600;
  color: #1f2937;
}

.cct-project-info {
  display: flex;
  gap: 24px;
  color: #6b7280;
  font-size: var(--wp-font-size, 13px);
}

.cct-info-item {
  display: inline-flex;
  align-items: center;
}

/* ─── Linkage Chips (B23/B50) ─── */
.cct-linkage-chips {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 8px;
}

.cct-linkage-label {
  font-size: 12px;
  color: #9ca3af;
}

/* ─── Guidance Area ─── */
.cct-guidance-area {
  background: linear-gradient(135deg, #e8f4fd 0%, #d6eaf8 100%);
  border: 1px solid #b3d9f2;
  border-radius: 8px;
  padding: 14px 20px;
  margin-bottom: 20px;
}

.cct-guidance-header {
  display: flex;
  align-items: center;
  gap: 6px;
  font-weight: 500;
  color: #1a73e8;
  margin-bottom: 10px;
  font-size: var(--wp-font-size, 13px);
}

.cct-guidance-steps {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 8px 24px;
}

.step-item {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: var(--wp-font-size, 13px);
  color: #374151;
}

.step-item--clickable {
  cursor: pointer;
  border-radius: 6px;
  padding: 4px 6px;
  margin: -4px -6px;
  transition: background 0.15s;
}

.step-item--clickable:hover,
.step-item--clickable.is-active {
  background: rgba(26, 115, 232, 0.12);
}

.step-item--clickable.is-active .step-num {
  background: #0d47a1;
}

.step-num {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border-radius: 50%;
  background: #1a73e8;
  color: #fff;
  font-size: 11px;
  font-weight: 600;
}

.step-text {
  font-size: var(--wp-font-size, 13px);
}

/* ─── Cycle Conclusion Card ─── */
.cct-cycle-conclusion-card {
  margin-top: 20px;
}

.cct-cycle-conclusion-card :deep(.el-card__header) {
  padding: 12px 20px;
  background: #f9fafb;
  border-bottom: 1px solid #e5e7eb;
}

.cct-section-title {
  font-size: 14px;
  font-weight: 600;
  color: #374151;
}

.cct-conclusion-body {
  display: flex;
  align-items: center;
  gap: 16px;
  flex-wrap: wrap;
}

.cct-deviation-warning {
  display: flex;
  align-items: center;
  gap: 6px;
  color: #d97706;
  font-size: var(--wp-font-size, 13px);
  background: #fffbeb;
  border: 1px solid #fde68a;
  padding: 6px 12px;
  border-radius: 4px;
}

.cct-deviation-warning .el-icon {
  color: #f59e0b;
}

/* ─── FAB (Floating Action Button) ─── */
.cct-fab-container {
  position: fixed;
  bottom: 32px;
  right: 32px;
  z-index: 100;
}

/* ─── Mode Bar (Cx-2 双模式) ─── */
.cct-mode-bar {
  display: flex;
  align-items: center;
  margin-bottom: 16px;
}

/* ─── OO Container ─── */
.cct-oo-container {
  min-height: 600px;
  height: calc(100vh - 280px);
  border-radius: 8px;
  overflow: hidden;
}

.cct-fab-btn {
  width: 48px;
  height: 48px;
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.15);
}

/* ─── L1/L2 Dialog 样式 ─── */
.cct-l1-dialog :deep(.el-dialog__header) {
  padding: 16px 20px;
  border-bottom: 1px solid #e5e7eb;
  margin-right: 0;
}

.cct-l1-dialog :deep(.el-dialog__body) {
  padding: 16px 20px;
  max-height: 70vh;
  overflow-y: auto;
}

.cct-l1-dialog :deep(.el-dialog__footer) {
  padding: 12px 20px;
  border-top: 1px solid #e5e7eb;
}

.cct-l2-dialog :deep(.el-dialog__header) {
  padding: 16px 20px;
  border-bottom: 1px solid #e5e7eb;
  margin-right: 0;
}

.cct-l2-dialog :deep(.el-dialog__body) {
  padding: 16px 20px;
  max-height: 65vh;
  overflow-y: auto;
}

.cct-l2-dialog :deep(.el-dialog__footer) {
  padding: 12px 20px;
  border-top: 1px solid #e5e7eb;
}

.cct-dialog-footer {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}

/* ─── Readonly 铁律：全局禁止编辑 ─── */
.c-control-test.is-readonly :deep(.el-input__inner),
.c-control-test.is-readonly :deep(.el-textarea__inner),
.c-control-test.is-readonly :deep(.el-select .el-input__inner),
.c-control-test.is-readonly :deep(.el-input-number) {
  cursor: not-allowed;
}

/* readonly 隐藏增删操作按钮（保留导航按钮） */
.c-control-test.is-readonly :deep(.cct-view-actions) {
  display: none;
}

/* ─── 编制提示 <details> 折叠 ─── */
.cct-compilation-tips {
  margin-top: 24px;
  border: 1px solid #e5e7eb;
  border-radius: 6px;
  overflow: hidden;
}

.cct-compilation-tips summary {
  padding: 10px 16px;
  font-size: var(--wp-font-size, 13px);
  font-weight: 500;
  color: #6b7280;
  background: #f9fafb;
  cursor: pointer;
  user-select: none;
}

.cct-compilation-tips summary:hover {
  background: #f3f4f6;
}

.cct-compilation-tips[open] summary {
  border-bottom: 1px solid #e5e7eb;
}

.cct-tips-content {
  padding: 12px 16px;
  font-size: 12px;
  color: #4b5563;
  line-height: 1.8;
}

.cct-tips-content p {
  margin: 0 0 4px;
}

/* ─── 编制提示琥珀块 (.amber-context) ─── */
.amber-context {
  margin-bottom: 12px;
  border-left: 4px solid #d97706; /* amber-600 */
  background: #fffbeb; /* amber-50 */
  border-radius: 4px;
  font-size: 12px;
  line-height: 1.6;
}

.amber-context > summary {
  padding: 8px 12px;
  font-weight: 600;
  cursor: pointer;
  color: #92400e; /* amber-800 */
}

.amber-context__body {
  padding: 0 12px 10px;
}

.amber-context__section {
  margin-bottom: 8px;
}

.amber-context__section strong {
  display: block;
  margin-bottom: 2px;
  color: #78350f; /* amber-900 */
}

.amber-context__section p {
  margin: 0;
  color: #451a03; /* amber-950 */
}

/* ─── L0.5 Edit Control Dialog ─── */
.cct-edit-dialog :deep(.el-dialog__header) {
  padding: 16px 20px;
  border-bottom: 1px solid #e5e7eb;
  margin-right: 0;
}

.cct-edit-dialog :deep(.el-dialog__body) {
  padding: 20px 24px;
  max-height: 70vh;
  overflow-y: auto;
}

.cct-edit-dialog :deep(.el-dialog__footer) {
  padding: 12px 20px;
  border-top: 1px solid #e5e7eb;
}

.cct-edit-form-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 0 16px;
}

.cct-edit-form-grid .cct-edit-form-wide {
  grid-column: span 2;
}

.cct-edit-form :deep(.el-form-item__label) {
  font-size: var(--wp-font-size, 13px);
  font-weight: 500;
  color: #374151;
}

.cct-edit-form :deep(.el-select) {
  width: 100%;
}

.cct-field-with-ai {
  display: flex;
  gap: 8px;
  align-items: flex-start;
  width: 100%;
}

.cct-field-with-ai .el-input {
  flex: 1;
}

.cct-ai-btn {
  flex-shrink: 0;
  margin-top: 4px;
}

.cct-sample-hint {
  font-size: 12px;
  color: #f59e0b;
  margin-top: 4px;
}

/* ─── 编制提示（琥珀色块） ─── */
.cct-edit-tips {
  border-left: 3px solid #f59e0b;
  background: #fffbeb;
  padding: 10px 14px;
  margin-bottom: 16px;
  border-radius: 0 6px 6px 0;
}

.cct-edit-tips-title {
  font-weight: 600;
  font-size: var(--wp-font-size, 13px);
  color: #92400e;
  margin-bottom: 6px;
}

.cct-edit-tips-list {
  margin: 0;
  padding-left: 18px;
  font-size: 12px;
  color: #78350f;
  line-height: 1.8;
}

.cct-edit-tips-list li {
  margin-bottom: 2px;
}

/* ─── 主体布局：左表单 + 右附件 ─── */
.cct-edit-body {
  display: flex;
  gap: 20px;
  align-items: flex-start;
}

.cct-edit-form-area {
  flex: 1 1 auto;
  min-width: 0;
}

.cct-edit-attach-area {
  flex: 0 0 220px;
  background: #f9fafb;
  border: 1px solid #e5e7eb;
  border-radius: 8px;
  padding: 14px;
}

.cct-edit-attach-title {
  font-weight: 600;
  font-size: var(--wp-font-size, 13px);
  color: #374151;
  margin-bottom: 6px;
}

.cct-edit-attach-desc {
  font-size: 12px;
  color: #6b7280;
  margin-bottom: 10px;
  line-height: 1.5;
}

.cct-edit-upload :deep(.el-upload-list) {
  margin-top: 8px;
}

.cct-upload-tip {
  font-size: 11px;
  color: #9ca3af;
  margin-top: 4px;
}

.cct-ai-context-hint {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  color: #2563eb;
  margin-top: 4px;
}

/* ─── OCR预览 ─── */
.cct-ocr-preview {
  margin-top: 12px;
  border-top: 1px dashed #e5e7eb;
  padding-top: 8px;
}

.cct-ocr-preview-title {
  font-size: 11px;
  color: #6b7280;
  font-weight: 500;
  margin-bottom: 4px;
}

.cct-ocr-preview-item {
  font-size: 11px;
  color: #4b5563;
  margin-bottom: 4px;
  line-height: 1.4;
}

.cct-ocr-filename {
  font-weight: 500;
  color: #1f2937;
  display: block;
}

.cct-ocr-snippet {
  color: #6b7280;
  font-style: italic;
}

/* ─── Print ─── */
@media print {
  .cct-guidance-area {
    display: none;
  }
  .cct-compilation-tips {
    display: none;
  }
  .cct-fab-container {
    display: none;
  }
}
</style>

<!--
  GtAProgramConsole.vue — A 类程序表中控台组件

  按 design §3.3 实现：
  - 程序行展开显示完整描述 + 历史决策
  - 状态切换（执行/裁剪/已完成）+ 必填理由
  - 关联底稿索引号渲染为 GtIndexChip 可点击
  - 类别筛选（常规★/IPO 加项/备选程序/舞弊应对）
  - 批量裁剪（多选 + 填理由 → 写回 ProcedureInstance.status='not_applicable'）
  - 进度条（17/20 完成 / 2 已裁 / 1 进行中）
  - 5 项认定 checkmark 展示（存在/完整性/权利义务/准确性/列报）

  锚定 spec workpaper-html-renderer Task 3.9
  Validates: Requirements 1.1（D2A 痛点 7 项）+ 3.2（A 程序表详细需求）

  ─── cross-ref:updated 订阅契约（Task 13.2）──────────────────────────────────
  本组件**不直接订阅** eventBus 'cross-ref:updated' 事件。跨底稿引用变化由
  `useWpRenderer.ts`（GtWpRenderer 父组件持有）统一监听 + 重拉 renderConfig，
  本组件通过 props 接收最新 htmlData 自动更新（单一订阅入口避免内存泄漏）。
  Layer 4 联动复用 `useStaleImpact` composable（WorkpaperEditor 已接入）。
-->

<template>
  <div class="gt-a-program-console">
    <!-- B30 等仅限合并审计：standalone 项目不适用覆盖层 -->
    <div v-if="isNotApplicable" class="gt-a-program-console__not-applicable">
      <el-result icon="info" title="不适用">
        <template #sub-title>
          <span>本底稿仅适用于合并审计项目（当前项目为单体审计）</span>
        </template>
      </el-result>
    </div>

    <template v-else>
    <!-- 程序行为空但有网格兜底数据 → 显示只读模板原样（替代程序检查表等非程序行结构） -->
    <div v-if="gridFallback" class="gt-a-program-console__grid-fallback">
      <GtGridSheet
        :wp-id="wpId"
        :sheet-name="sheetName"
        :html-data="gridFallback"
        :readonly="true"
      />
    </div>
    <template v-else>
    <!-- ─── 顶部：进度条 + 工具栏 ─── -->
    <div class="gt-a-program-console__header">
      <!-- 进度条（循环 *A 程序表对齐 D4A：仅保留状态标签，隐藏灰色进度条） -->
      <div class="gt-a-program-console__progress">
        <el-progress
          v-if="!cycleSheetMode"
          :percentage="progressPercentage"
          :stroke-width="18"
          :text-inside="true"
          :format="progressFormat"
        />
        <div class="gt-a-program-console__progress-detail">
          <el-tag type="success" size="small" effect="plain">
            {{ completedCount }} 已完成
          </el-tag>
          <el-tag type="info" size="small" effect="plain">
            {{ trimmedCount }} 已裁剪
          </el-tag>
          <el-tag type="warning" size="small" effect="plain">
            {{ inProgressCount }} 进行中
          </el-tag>
          <el-tag size="small" effect="plain">
            {{ pendingCount }} 待执行
          </el-tag>
        </div>
        <!-- 阶段分组进度条 -->
        <div v-if="hasPhaseGroups" class="gt-a-program-console__phase-progress">
          <div v-for="group in phaseGroups" :key="group.phase" class="phase-chip">
            <span class="phase-label">{{ group.label }}</span>
            <el-progress
              :percentage="group.progress"
              :stroke-width="8"
              :show-text="false"
              :color="group.progress === 100 ? '#67C23A' : '#4b2d77'"
              style="width: 60px; display: inline-flex; margin-left: 6px"
            />
            <span class="phase-pct">{{ group.progress }}%</span>
          </div>
        </div>
      </div>

      <!-- 工具栏：类别筛选 + 批量操作 -->
      <div class="gt-a-program-console__toolbar">
        <div v-if="!hideCategories && hasCategory" class="gt-a-program-console__filters">
          <el-radio-group v-model="activeCategory" size="small">
            <el-radio-button label="">全部</el-radio-button>
            <el-radio-button
              v-for="cat in availableCategories"
              :key="cat"
              :label="cat"
            >
              {{ cat }}
            </el-radio-button>
          </el-radio-group>
        </div>

        <div class="gt-a-program-console__actions">
          <!-- Sprint 4 Task 17.7: 审计逻辑图折叠按钮 -->
          <el-button text size="small" @click="flowGraphExpanded = !flowGraphExpanded" title="审计逻辑图">
            🗺️ {{ flowGraphExpanded ? '收起' : '审计逻辑图' }}
          </el-button>
          <!-- Sprint 4 Task 14.3: 重新触发引导按钮 -->
          <el-button text size="small" @click="triggerGuide" title="使用引导">?</el-button>
          <el-button
            v-if="!readonly && rowFullPower"
            type="primary"
            size="small"
            @click="openAddDialog"
          >
            + 新增程序
          </el-button>
          <el-button
            v-if="!readonly && canTrim && selectedIds.length > 0"
            type="warning"
            size="small"
            @click="openBatchTrimDialog"
          >
            批量裁剪 ({{ selectedIds.length }})
          </el-button>
          <el-button size="small" @click="exportProgramTable">📥 导出 Excel</el-button>
          <el-switch v-if="trimmedCount > 0" v-model="showTrimmedRows" size="small" data-testid="apc-show-trimmed"
                     :active-text="`显示已裁剪（${trimmedCount}）`" />
        </div>
      </div>
    </div>

    <!-- Sprint 4 Task 17.7: 审计逻辑流程图 -->
    <GtAuditFlowGraph
      v-if="wpId && projectId"
      :wp-id="wpId"
      :project-id="projectId"
      :expanded="flowGraphExpanded"
      :programs="programs"
      @scroll-to-program="scrollToProgramRow"
    />

    <!-- 行级权限读不到：整表只读，给原因与重试（R7；原先读不到按全权放开） -->
    <el-alert v-if="rowAccessState === 'error'" type="warning" :closable="false" show-icon class="gt-a-program-console__access-error">
      <span>无法读取本表的行级权限（{{ rowAccessError }}），为避免误改暂时只读</span>
      <el-button size="small" @click="loadRowAccess()">重试</el-button>
    </el-alert>

    <!-- ─── 程序清单表格 ─── -->
    <el-table
      ref="tableRef"
      :data="filteredPrograms"
      border
      row-key="id"
      empty-text="暂无审计程序，请点击上方「+ 新增程序」添加"
      :expand-row-keys="expandedRowKeys"
      :row-class-name="tableRowClassName"
      @expand-change="handleExpandChange"
      @selection-change="handleSelectionChange"
      class="gt-a-program-console__table gt-tb-font-md"
    >
      <!-- 多选列（只用于批量裁剪 ⇒ 只给项目委派人） -->
      <el-table-column
        v-if="!readonly && canTrim"
        type="selection"
        width="40"
        :selectable="isRowSelectable"
      />

      <!-- 展开列：子步骤明细 + 历史决策（默认折叠，点击展开） -->
      <el-table-column v-if="hasExpandContent" type="expand">
        <template #default="{ row }">
          <div class="gt-a-program-console__expand-content">
            <!-- 子步骤（二级明细）：从 content 解析的 （N）... 编号子程序 -->
            <div v-if="row.sub_steps && row.sub_steps.length > 0" class="gt-a-program-console__sub-steps">
              <h4>子程序步骤（{{ row.sub_steps.length }}项）</h4>
              <ol class="gt-a-program-console__sub-list">
                <li v-for="step in row.sub_steps" :key="step.no" class="gt-a-program-console__sub-item">
                  {{ step.text }}
                </li>
              </ol>
            </div>
            <!-- 原始完整描述（无子步骤时显示，或作为补充） -->
            <div v-if="!row.sub_steps || row.sub_steps.length === 0" class="gt-a-program-console__expand-desc">
              <h4>程序描述</h4>
              <p>{{ row.program_desc }}</p>
            </div>
            <div
              v-if="row.history && row.history.length > 0"
              class="gt-a-program-console__expand-history"
            >
              <h4>历史决策</h4>
              <el-timeline>
                <el-timeline-item
                  v-for="(item, idx) in row.history"
                  :key="idx"
                  :timestamp="item.timestamp"
                  :type="historyItemType(item.action)"
                  placement="top"
                >
                  <span>{{ item.user }} — {{ item.action }}</span>
                  <span v-if="item.reason" class="gt-a-program-console__history-reason">
                    （{{ item.reason }}）
                  </span>
                </el-timeline-item>
              </el-timeline>
            </div>
          </div>
        </template>
      </el-table-column>

      <!-- 序号 -->
      <el-table-column
        label="序号"
        prop="program_no"
        width="60"
        align="center"
      />

      <!-- 程序描述（截断显示） -->
      <el-table-column
        label="程序描述"
        prop="program_desc"
        min-width="300"
        show-overflow-tooltip
      />

      <!-- 类别（仅当有非空分类数据时显示；A1 等总括程序表此列全空则隐藏） -->
      <el-table-column
        v-if="hasCategory"
        label="类别"
        prop="program_category"
        width="110"
        align="center"
      >
        <template #header>
          <el-tooltip content="程序分类：常规★/IPO加项/备选程序/舞弊应对" placement="top">
            <span>类别</span>
          </el-tooltip>
        </template>
        <template #default="{ row }">
          <el-tag
            :type="categoryTagType(row.program_category)"
            size="small"
            effect="plain"
          >
            {{ row.program_category }}
          </el-tag>
        </template>
      </el-table-column>

      <!-- 5 项认定列（仅当程序行含 assertions 数据时显示；A1 等总括程序表无此列） -->
      <el-table-column v-if="hasAssertions" label="存在" width="50" align="center" :resizable="false">
        <template #header>
          <el-tooltip content="存在或发生" placement="top"><span>存在</span></el-tooltip>
        </template>
        <template #default="{ row }">
          <span v-if="row.assertions?.existence" class="gt-a-program-console__check">√</span>
        </template>
      </el-table-column>
      <el-table-column v-if="hasAssertions" label="完整" width="50" align="center" :resizable="false">
        <template #header>
          <el-tooltip content="完整性" placement="top"><span>完整</span></el-tooltip>
        </template>
        <template #default="{ row }">
          <span v-if="row.assertions?.completeness" class="gt-a-program-console__check">√</span>
        </template>
      </el-table-column>
      <el-table-column v-if="hasAssertions" label="权利" width="50" align="center" :resizable="false">
        <template #header>
          <el-tooltip content="权利和义务" placement="top"><span>权利</span></el-tooltip>
        </template>
        <template #default="{ row }">
          <span v-if="row.assertions?.rights" class="gt-a-program-console__check">√</span>
        </template>
      </el-table-column>
      <el-table-column v-if="hasAssertions" label="准确" width="50" align="center" :resizable="false">
        <template #header>
          <el-tooltip content="准确性、计价和分摊" placement="top"><span>准确</span></el-tooltip>
        </template>
        <template #default="{ row }">
          <span v-if="row.assertions?.accuracy" class="gt-a-program-console__check">√</span>
        </template>
      </el-table-column>
      <el-table-column v-if="hasAssertions" label="列报" width="50" align="center" :resizable="false">
        <template #header>
          <el-tooltip content="列报和披露" placement="top"><span>列报</span></el-tooltip>
        </template>
        <template #default="{ row }">
          <span v-if="row.assertions?.presentation" class="gt-a-program-console__check">√</span>
        </template>
      </el-table-column>

      <!-- 关联底稿（I 列 GtIndexChip）— 展示型子组件 GtAProgramLinkedChips -->
      <el-table-column label="关联底稿" min-width="140">
        <template #default="{ row }">
          <GtAProgramLinkedChips
            :row="row"
            :inline-popup-wp-codes="INLINE_POPUP_WP_CODES"
            :popup-completion-status="popupCompletionStatus"
            :a16-recommended-code="a16RecommendedCode"
            :a16-other-versions="a16OtherVersions"
            v-model:a16-expanded="a16OtherExpanded"
            v-model:a17-expanded="a17OtherExpanded"
            :is-a16-seq2-row="isA16Seq2Row"
            :is-row-chip-disabled="isRowChipDisabled"
            :is-a17-seq5-row="isA17Seq5Row"
            :a17-applicable-refs="a17ApplicableRefs"
            :a17-inapplicable-refs="a17InapplicableRefs"
            :parse-linked-workpapers="parseLinkedWorkpapers"
            :review-chip-display-value="reviewChipDisplayValue"
            :is-a17_5-chip-disabled="isA17_5ChipDisabled"
            :is-review-chip-disabled="isReviewChipDisabled"
            :a17_5-badge="a17_5Badge"
            :a17_5-disabled-reason="a17_5DisabledReason"
            :review-chip-badge="reviewChipBadge"
            :chip-completion-key="chipCompletionKey"
            :cycle-code="props.cycleCode"
            :cycle-audit-year="cycleAuditYear"
            :project-id="projectId"
            @chip-click="handleIndexChipClick"
          />
        </template>
      </el-table-column>

      <!-- 执行说明（可编辑，失焦保存到 FieldOverrideService） -->
      <el-table-column label="执行说明" min-width="180" show-overflow-tooltip>
        <template #default="{ row }">
          <el-input
            v-if="!readonly && canEditRow(row)"
            v-model="row.execution_summary"
            size="small"
            placeholder="填写执行情况"
            @blur="saveExecutionSummary(row)"
          />
          <span v-else>{{ row.execution_summary || '—' }}</span>
        </template>
      </el-table-column>

      <!-- 程序任务（task overlay 委派/执行态：仅 PROCEDURE_ROW_TASKS_ENABLED 注入 overlay 时显示） -->
      <el-table-column v-if="taskOverlayActive" label="程序任务" min-width="220" align="center">
        <template #default="{ row }">
          <!-- 未物化：只展示不可写 -->
          <div v-if="rowIsUnmaterialized(row)" class="gt-a-program-console__task-cell">
            <el-tag size="small" type="info" effect="plain">未生成任务（只展示）</el-tag>
          </div>
          <div v-else class="gt-a-program-console__task-cell">
            <div class="gt-a-program-console__task-status">
              <el-tag size="small" :type="rowWorkflowTagType(row)">{{ rowWorkflowLabel(row) }}</el-tag>
              <span v-if="row.assignee_staff_id" class="gt-a-program-console__task-who">
                执行：{{ staffName(row.assignee_staff_id) }}
              </span>
            </div>
            <div class="gt-a-program-console__task-actions">
              <el-button
                v-for="act in rowMemberActions(row)"
                :key="act.key"
                size="small" link :type="act.type || 'primary'"
                :loading="taskActing"
                @click="runTaskAction(row, act.key)"
              >{{ act.label }}</el-button>
              <el-button
                v-if="!readonly && canTrim && row.task_id"
                size="small" link
                @click="openDelegate(row)"
              >委派</el-button>
              <el-button
                v-if="row.task_id"
                size="small" link type="info"
                @click="openReviewPanel(row)"
              >复核对话</el-button>
            </div>
          </div>
        </template>
      </el-table-column>

      <!-- 状态（legacy：无 task overlay 时保留原有下拉编辑） -->
      <el-table-column v-if="!taskOverlayActive" label="状态" width="120" align="center">
        <template #default="{ row }">
          <!-- 适用行：待执行 / 执行中 / 已完成（委派人另可裁剪）；不适用行只显示状态，恢复走「恢复执行」（R4） -->
          <el-dropdown
            v-if="!readonly && canEditRow(row) && row.status !== PROC_STATUS.NOT_APPLICABLE"
            trigger="click"
            @command="(cmd: string) => handleStatusChange(row, cmd)"
          >
            <el-tag
              :type="statusTagType(row.status)"
              size="small"
              class="gt-a-program-console__status-tag"
            >
              {{ statusLabel(row.status) }}
              <el-icon class="el-icon--right"><ArrowDown /></el-icon>
            </el-tag>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="pending">待执行</el-dropdown-item>
                <el-dropdown-item command="in_progress">执行中</el-dropdown-item>
                <el-dropdown-item command="completed">已完成</el-dropdown-item>
                <el-dropdown-item v-if="canTrim" command="not_applicable" divided>裁剪</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
          <el-tag v-else :type="statusTagType(row.status)" size="small">
            {{ statusLabel(row.status) }}
          </el-tag>
          <!-- 执行人：受限用户看别人的行时显示；委派人（canTrim）看全部已委派的行 -->
          <div v-if="!readonly && (!canEditRow(row) || canTrim) && assigneeOf(row)" class="gt-a-program-console__task-who">
            执行：{{ assigneeOf(row) }}
          </div>
          <!-- 逐行委派（开关关闭也可用：按需建这一行的任务，spec procedure-chain-followup-closure R2.2） -->
          <el-button
            v-if="!readonly && canTrim && row.status !== PROC_STATUS.NOT_APPLICABLE && !String(row.id).startsWith('custom-')"
            size="small" link type="primary" class="gt-a-program-console__row-delegate"
            @click="openDelegateForProgramRow(row)"
          >委派</el-button>
        </template>
      </el-table-column>

      <!-- 证据附件 -->
      <el-table-column label="证据" width="70" align="center">
        <template #default="{ row }">
          <el-badge :value="row.attachment_count" :hidden="!row.attachment_count" :max="9">
            <el-button text size="small" @click="openAttachment(row)">📎</el-button>
          </el-badge>
        </template>
      </el-table-column>

      <!-- 裁剪理由（仅裁剪状态显示；无理由时给 A17 灰显人话） -->
      <el-table-column label="裁剪/灰显说明" min-width="160">
        <template #default="{ row }">
          <span
            v-if="row.status === 'not_applicable' || isA17_5ChipDisabledHint(row)"
            class="gt-a-program-console__trim-reason"
            :title="rowApplicabilityHint(row)"
          >
            {{ rowApplicabilityHint(row) }}
          </span>
          <el-button
            v-if="!readonly && canTrim && row.status === PROC_STATUS.NOT_APPLICABLE && !isDerivedTrim(row)"
            size="small" link type="primary" class="gt-a-program-console__row-restore"
            @click="restoreProgramRow(row)"
          >恢复执行</el-button>
        </template>
      </el-table-column>
    </el-table>

    <!-- ─── 裁剪理由弹窗（单条） ─── -->
    <el-dialog
      v-model="trimDialogVisible"
      title="裁剪理由"
      width="480px"
      :close-on-click-modal="false"
    >
      <el-form ref="trimFormRef" :model="trimForm" :rules="trimRules" label-width="80px">
        <el-form-item label="程序">
          <span>{{ trimForm.programDesc }}</span>
        </el-form-item>
        <el-form-item label="理由" prop="reason" required>
          <el-input
            v-model="trimForm.reason"
            type="textarea"
            :rows="3"
            placeholder="请输入裁剪理由（必填）"
            maxlength="500"
            show-word-limit
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="trimDialogVisible = false">取消</el-button>
        <el-button
          type="primary"
          :disabled="!trimForm.reason.trim()"
          @click="confirmTrim"
        >
          确认裁剪
        </el-button>
      </template>
    </el-dialog>

    <!-- ─── 批量裁剪弹窗 ─── -->
    <el-dialog
      v-model="batchTrimDialogVisible"
      title="批量裁剪"
      width="520px"
      :close-on-click-modal="false"
    >
      <el-form ref="batchTrimFormRef" :model="batchTrimForm" :rules="batchTrimRules" label-width="80px">
        <el-form-item label="选中程序">
          <span>共 {{ selectedIds.length }} 条程序</span>
        </el-form-item>
        <el-form-item label="理由" prop="reason" required>
          <el-input
            v-model="batchTrimForm.reason"
            type="textarea"
            :rows="3"
            placeholder="请输入批量裁剪理由（必填，将应用到所有选中程序）"
            maxlength="500"
            show-word-limit
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="batchTrimDialogVisible = false">取消</el-button>
        <el-button
          type="primary"
          :disabled="!batchTrimForm.reason.trim()"
          @click="confirmBatchTrim"
        >
          确认批量裁剪 ({{ selectedIds.length }})
        </el-button>
      </template>
    </el-dialog>

    <!-- ─── 新增程序弹窗 ─── -->
    <el-dialog
      v-model="addDialogVisible"
      title="新增审计程序"
      width="560px"
      :close-on-click-modal="false"
    >
      <el-form ref="addFormRef" :model="addForm" :rules="addRules" label-width="90px">
        <el-form-item label="程序描述" prop="desc" required>
          <el-input
            v-model="addForm.desc"
            type="textarea"
            :rows="4"
            placeholder="请输入审计程序描述（必填）"
            maxlength="1000"
            show-word-limit
          />
        </el-form-item>
        <el-form-item label="类别">
          <el-select v-model="addForm.category" placeholder="选择类别" style="width: 100%">
            <el-option label="常规★" value="常规★" />
            <el-option label="备选" value="备选" />
            <el-option label="IPO/上市公司/新三板/舞弊应对" value="IPO/上市公司/新三板/舞弊应对" />
          </el-select>
        </el-form-item>
        <el-form-item label="关联底稿">
          <el-input
            v-model="addForm.linkedWorkpapers"
            placeholder="可选，多个底稿索引用 / 分隔，如 D1-1/D1-2"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="addDialogVisible = false">取消</el-button>
        <el-button
          type="primary"
          :disabled="!addForm.desc.trim()"
          @click="confirmAdd"
        >
          确认新增
        </el-button>
      </template>
    </el-dialog>

    <!-- Sprint 4 Task 14.1: 首次使用引导 el-tour -->
    <el-tour v-model="showGuide">
      <el-tour-step
        v-for="(step, idx) in guideSteps"
        :key="idx"
        :target="step.target"
        :title="step.title"
        :description="step.description"
      />
    </el-tour>

    <!-- 子底稿弹窗（A1-11/A1-12/A1-17/A1-18） -->
    <WpInlinePopup
      v-model:visible="showPopup"
      :wp-code="popupWpCode"
      :wp-id="wpId"
      :project-id="projectId"
      :project-info="projectInfo"
      @save="onPopupSave"
    />

    <!-- ─── 程序任务：提交复核对话框（Task 14；执行说明 + 证据引用非空校验，需求 6.7） ─── -->
    <el-dialog v-model="submitTaskDialog.visible" title="提交复核" width="520px">
      <el-form label-width="90px">
        <el-form-item label="执行说明" required>
          <el-input v-model="submitTaskDialog.summary" type="textarea" :autosize="{ minRows: 4 }"
            placeholder="请说明本程序的执行过程与结论" />
        </el-form-item>
        <el-form-item label="证据引用" required>
          <el-input v-model="submitTaskDialog.evidence"
            placeholder="填写底稿/附件索引，多个用逗号分隔，如 D2-1, 附件3" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="submitTaskDialog.visible = false">取消</el-button>
        <el-button type="primary" :loading="taskActing" @click="confirmTaskSubmit">提交</el-button>
      </template>
    </el-dialog>

    <!-- ─── 管理者行级委派对话框（Task 14；服务端 preview → 真实 applied/unchanged/conflict + TTL） ─── -->
    <el-dialog v-model="delegateDialog.visible" title="程序行委派" width="560px">
      <el-form label-width="100px">
        <el-form-item :label="ROLE_TERMS.procedureAssignee" required>
          <el-select v-model="delegateDialog.assigneeId" placeholder="选择程序执行人" filterable clearable style="width:100%">
            <el-option v-for="m in teamMembers" :key="m.staff_id"
              :label="m.staff_name + (m.role_label ? ` (${m.role_label})` : '')" :value="m.staff_id" />
          </el-select>
        </el-form-item>
        <el-form-item :label="ROLE_TERMS.operationReviewer">
          <el-select v-model="delegateDialog.reviewerId" placeholder="选择操作复核人（可留空自动回退）" filterable clearable style="width:100%">
            <el-option v-for="m in teamMembers" :key="m.staff_id"
              :label="m.staff_name + (m.role_label ? ` (${m.role_label})` : '')" :value="m.staff_id" />
          </el-select>
        </el-form-item>
      </el-form>

      <!-- 服务端预览统计（真实 target/conflict；不伪造） -->
      <div v-if="delegateDialog.previewStats" class="gt-a-program-console__preview">
        <el-descriptions :column="2" size="small" border>
          <!-- 计数在嵌套的 summary 里（顶层 target_count / conflict_count / assigned_count 后端不存在，原先恒显示「—」/ 0） -->
          <el-descriptions-item label="目标数">{{ delegateDialog.previewStats.summary?.targets ?? '—' }}</el-descriptions-item>
          <el-descriptions-item label="冲突数">{{ delegateDialog.previewStats.summary?.conflict ?? '—' }}</el-descriptions-item>
          <el-descriptions-item label="已分配">{{ delegateDialog.previewStats.summary?.already_assigned ?? '—' }}</el-descriptions-item>
          <el-descriptions-item label="预览状态">{{ delegateDialog.previewStats.status || 'ready' }}</el-descriptions-item>
          <el-descriptions-item v-if="delegateDialog.ttl" label="有效期至" :span="2">{{ delegateDialog.ttl }}</el-descriptions-item>
        </el-descriptions>
        <el-alert
          v-if="delegateDialog.previewStats.summary?.targets === 0"
          type="warning"
          :closable="false"
          show-icon
          :title="delegateDialog.previewStats.hint || '没有可委派的程序行'"
        />
        <el-alert v-if="delegateScopeGapText" type="warning" :closable="false" show-icon :title="delegateScopeGapText" />
        <div class="gt-a-program-console__preview-tip">预览为一次性凭证：过期/篡改/目标版本变化时应用将被拒绝（409），需重新预览。</div>
      </div>

      <template #footer>
        <el-button @click="delegateDialog.visible = false">取消</el-button>
        <el-button v-if="!delegateDialog.previewId" type="primary" :loading="delegateDialog.loading" @click="runDelegatePreview">预览</el-button>
        <el-button
          v-else
          type="primary"
          :loading="delegateDialog.loading"
          :disabled="delegateDialog.previewStats?.summary?.targets === 0"
          @click="runDelegateApply"
        >确认委派</el-button>
      </template>
    </el-dialog>

    <!-- ─── 程序行一级复核抽屉（Task 14；复用 ProcedureReviewPanel） ─── -->
    <el-drawer v-model="reviewDrawer.visible" title="程序行一级复核" size="440px" :destroy-on-close="true">
      <ProcedureReviewPanel
        v-if="reviewDrawerTaskId"
        :project-id="projectId"
        :task-id="reviewDrawerTaskId"
        :name-map="staffNameMap"
      />
    </el-drawer>
    </template><!-- end: inner v-else (program table) -->
    </template><!-- end: outer v-else (not isNotApplicable) -->
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'
import { useRoute } from 'vue-router'
import { ArrowDown } from '@element-plus/icons-vue'
import GtAProgramLinkedChips from '@/components/workpaper/GtAProgramLinkedChips.vue'
import GtAuditFlowGraph from '@/components/workpaper/GtAuditFlowGraph.vue'
import GtGridSheet from '@/components/workpaper/GtGridSheet.vue'
import WpInlinePopup from '@/components/workpaper/WpInlinePopup.vue'
import { api } from '@/services/apiProxy'
import type { ResolvedIndexRef } from '@/utils/parseIndexRef'
import { useWpOnboardingGuide } from '@/composables/useWpOnboardingGuide'
import { useAProgramReview } from '@/composables/useAProgramReview'
import { useAProgramData } from '@/composables/useAProgramData'
import { useAProgramPopups } from '@/composables/useAProgramPopups'
import { useProgramOverrideTarget } from '@/composables/useProgramOverrideTarget'
import { normalizeAProgramRows } from '@/components/workpaper/composables/parseProgramSubSteps'
import { displayedProgramRows, isDerivedTrim } from '@/components/workpaper/composables/trimRowVisibility'
import { injectTrimHiddenByDefault, showTrimmedToggle } from '@/composables/trimmedSheets'
import { INLINE_POPUP_WP_CODES } from '@/components/workpaper/wpPopupDocxConfigs'
import { isReviewRoleRef } from '@/components/workpaper/reviewWpResolve'
import type { CycleCode } from '@/components/workpaper/composables/cycleCrossRef'
import { useProjectStore } from '@/stores/project'
import { resolveEffectiveAuditYear } from '@/utils/resolveAuditYear'
// procedure-delegation-notification / Task 14：task overlay 委派/执行/一级复核
import ProcedureReviewPanel from '@/components/workpaper/ProcedureReviewPanel.vue'
import {
  hasTaskOverlay,
  isUnmaterialized,
  resolveDeepLink,
  memberActions,
  workflowLabel,
  workflowTagType,
  newRequestId,
  ROLE_TERMS,
  type OverlayRow,
  type ProcedureActionKey,
} from '@/components/workpaper/composables/procedureConsoleOverlay'
import {
  listProjectProcedureRowTasks,
  transitionProcedureRowTask,
  type ProcedureRowTaskItem,
} from '@/services/commonApi'
import { listAssignments } from '@/services/staffApi'
import { ElMessage as _ElMsg, ElMessageBox as _ElBox } from 'element-plus'
import { useProgramRowDelegate } from '@/composables/useProgramRowDelegate'
// 行归属（只能改派给自己的行）+ 按行裁剪 / 恢复落到程序行任务（同 spec 需求 6 / 7）
import { restoredRowText, useProgramRowControl } from '@/composables/useProgramRowControl'
import { PROCEDURE_EXECUTION_STATUS as PROC_STATUS } from '@/constants/statusEnum'

// ─── Types ───
interface ProgramAssertions {
  existence?: boolean
  completeness?: boolean
  rights?: boolean
  accuracy?: boolean
  presentation?: boolean
}

interface ProgramHistoryItem {
  timestamp: string
  user: string
  action: string
  reason?: string
}

interface ProgramRow {
  id: string
  program_no: number
  program_desc: string
  program_category: string
  assertions?: ProgramAssertions
  linked_workpapers?: string
  execution_summary?: string
  status: string
  trim_reason?: string
  history?: ProgramHistoryItem[]
  attachment_count?: number
  phase?: string
  sub_steps?: { no: number; text: string }[]
}

interface TrimDecision {
  programId: string
  reason: string
  timestamp?: string
  user?: string
}

interface AProgramSchema {
  fixed_cells?: Record<string, string>
  programs?: Array<Record<string, any>>
  assertions?: string[]
  [key: string]: any
}

interface AProgramHtmlData {
  programs: ProgramRow[]
  trim_decisions: TrimDecision[]
  signatures?: Array<{ role: string; name: string; date: string }>
  /** render-config 读字段覆盖用的 scope（写状态 / 执行说明以它为准） */
  override_scope?: string
  /** 非标准程序表的网格兜底内容 */
  grid_fallback?: unknown
}

// ─── Props / Emits ───
const props = withDefaults(defineProps<{
  wpId: string
  sheetName: string
  schema: AProgramSchema
  htmlData: AProgramHtmlData
  readonly?: boolean
  hideCategories?: boolean
  /** 循环底稿 *A 程序表（D4A 样式）：隐藏类别筛选/类别列/五项认定列 */
  cycleSheetMode?: boolean
  /** S34/S35 bundle 才设置；用于外部 chip 只读审定额 hover */
  cycleCode?: CycleCode
}>(), {
  readonly: false,
  hideCategories: false,
  cycleSheetMode: false,
})

const emit = defineEmits<{
  'program-trim': [payload: { programId: string; reason: string }]
  'program-status-change': [payload: { programId: string; status: string }]
  'jump-to-workpaper': [wpCode: string]
  'save': [data: AProgramHtmlData]
  'open-attachment': [payload: { wpId: string; sheetName: string; rowRef: string }]
  'program-add': [payload: { programId: string; description: string }]
}>()

// ─── State ───
const route = useRoute()
const activeCategory = ref('')
const selectedIds = ref<string[]>([])
const expandedRowKeys = ref<string[]>([])
const tableRef = ref<any>(null)

// Sprint 4 Task 17.7: 审计逻辑图展开状态
const flowGraphExpanded = ref(false)
const projectId = computed(() => (route.params.projectId as string) || '')

// ─── 项目信息 + 适用性（composable: useAProgramData）───
const {
  projectInfo,
  applicableWhen,
  isNotApplicable,
  loadProjectInfo,
} = useAProgramData(projectId)

// ─── 字段覆盖写入位置：scope 以 render-config 回传为准、年度取项目审计年度（audit-year R0）───
const { adoptScope: adoptOverrideScope, ensureAuditYear, writeField: writeProgramField } = useProgramOverrideTarget({
  projectId, htmlData: () => props.htmlData, sheetName: () => props.sheetName,
})

const projectStore = useProjectStore()
const cycleAuditYear = computed(() => resolveEffectiveAuditYear({
  routeYear: route.query.year,
  storeAuditYear: projectStore.auditYear,
  storeYear: projectStore.year,
  periodEnd: projectInfo.value?.audit_period_end,
  periodStart: projectInfo.value?.audit_period_start,
  projectName: projectInfo.value?.name ?? projectInfo.value?.client_name,
}))

// ─── 程序行加载 + 弹窗完成状态 + A16 推荐版本 + 导出（composable: useAProgramPopups）───
const {
  programs,
  popupCompletionStatus,
  a16RecommendedCode,
  a16OtherExpanded,
  a16OtherVersions,
  isA16Seq2Row,
  initData,
  loadPopupCompletionStatus,
  fetchA16RecommendedVersion,
  exportProgramTable,
} = useAProgramPopups({
  wpId: () => props.wpId,
  sheetName: () => props.sheetName,
  projectId,
  htmlData: () => props.htmlData,
  applicableWhen,
  parseLinkedWorkpapers,
  statusLabel,
  getYear: ensureAuditYear,
})

// 行归属 + 按行裁剪 / 恢复（composable: useProgramRowControl）
const {
  fullPower: rowFullPower, canTrim, canEditRow, assigneeOf, loadAccess: loadRowAccess, applyRows,
  accessState: rowAccessState, accessError: rowAccessError,
} = useProgramRowControl({ projectId: () => projectId.value, wpId: () => props.wpId, sheetName: () => props.sheetName })
watch(() => [props.wpId, props.sheetName], () => { loadRowAccess() }, { immediate: true })

// 子底稿弹窗状态
const showPopup = ref(false)
const popupWpCode = ref('')

// ─── 复核子码解析 + A17 版本适用性（composable: useAProgramReview）───
const {
  reviewTemplates,
  a17_5Versions,
  a17OtherExpanded,
  isA1Table,
  isA17Table,
  resolveReviewWpCode,
  reviewChipDisplayValue,
  isReviewChipDisabled,
  reviewChipBadge,
  chipCompletionKey,
  isA17_5Ref,
  isA17_5ChipDisabled,
  a17_5Badge,
  a17_5DisabledReason,
  isA17Seq5Row,
  a17ApplicableRefs,
  a17InapplicableRefs,
  fetchReviewTemplates,
  fetchA17ApplicableVersions,
} = useAProgramReview({
  sheetName: () => props.sheetName,
  projectId,
  parseLinkedWorkpapers,
})

function isRowChipDisabled(row: ProgramRow): boolean {
  return row.status === 'not_applicable'
}

/** 灰显/裁剪人话：裁剪理由优先；A17 无理由时说明业务类别；含不适用 A17-5 版本时提示 */
function rowApplicabilityHint(row: ProgramRow): string {
  if (row.trim_reason && row.trim_reason.trim()) return row.trim_reason
  if (row.status === 'not_applicable' && isA17Table.value) {
    return '当前业务类别不适用本步骤（A17 默认仅 A 类强制；B/C 类可裁剪）'
  }
  if (row.status === 'not_applicable') {
    return '本步骤已标为不适用'
  }
  // A17-5 行：若有不适用版本折叠，给一句说明
  if (isA17Seq5Row(row) && a17InapplicableRefs(row).length > 0) {
    const codes = a17InapplicableRefs(row).join('、')
    return `不适用版本已灰显：${codes}（展开「不适用版本」可查看；与当前业务类型不匹配）`
  }
  return '—'
}

function isA17_5ChipDisabledHint(row: ProgramRow): boolean {
  return isA17Seq5Row(row) && a17InapplicableRefs(row).length > 0 && row.status !== 'not_applicable'
}

onMounted(() => {
  loadPopupCompletionStatus()
  fetchA16RecommendedVersion()
  fetchA17ApplicableVersions()
  fetchReviewTemplates()
  loadProjectInfo()
})

// Sprint 4 Task 14.1: 首次使用引导
const { showGuide, guideSteps, triggerGuide } = useWpOnboardingGuide('a-program-console')

// Trim dialog (single)
const trimDialogVisible = ref(false)
const trimForm = ref({
  programId: '',
  programDesc: '',
  reason: '',
})
const trimFormRef = ref<any>(null)
const trimRules = {
  reason: [{ required: true, message: '请输入裁剪理由', trigger: 'blur' }],
}

// Batch trim dialog
const batchTrimDialogVisible = ref(false)
const batchTrimForm = ref({
  reason: '',
})
const batchTrimFormRef = ref<any>(null)
const batchTrimRules = {
  reason: [{ required: true, message: '请输入批量裁剪理由', trigger: 'blur' }],
}

// Add program dialog
const addDialogVisible = ref(false)
const addForm = ref({
  desc: '',
  category: '常规★',
  linkedWorkpapers: '',
})
const addFormRef = ref<any>(null)
const addRules = {
  desc: [{ required: true, message: '请输入审计程序描述', trigger: 'blur' }],
}

// Auto-save debounce
let saveTimer: ReturnType<typeof setTimeout> | null = null

initData()

function syncCycleExpandKeys() {
  if (!props.cycleSheetMode) return
  const firstWithSteps = programs.value.find(p => p.sub_steps && p.sub_steps.length > 0)
  if (firstWithSteps && expandedRowKeys.value.length === 0) {
    expandedRowKeys.value = [firstWithSteps.id]
  }
}

watch(() => props.htmlData, () => {
  initData()
  syncCycleExpandKeys()
}, { deep: true })

watch(programs, () => {
  syncCycleExpandKeys()
}, { deep: true })

// ─── Self-load: 当 htmlData.programs 为空时从 render-config 加载 ───
async function selfLoad() {
  if (props.htmlData?.programs?.length) return
  try {
    const res = await api.get<any>(
      `/api/workpapers/${props.wpId}/render-config?force_component_type=a-program-console`,
      { _silent: true } as any,
    )
    const data = res?.sheets?.[0]?.html_data
    adoptOverrideScope(data?.override_scope)
    if (data?.programs?.length) {
      programs.value = normalizeAProgramRows(data.programs.map((p: any, i: number) => ({
        id: p.id || `row-${i + 1}`,
        program_no: p.program_no ?? i + 1,
        program_desc: p.program_desc || '',
        program_category: p.program_category || '',
        linked_workpapers: p.linked_workpapers || '',
        execution_summary: p.execution_summary || '',
        status: p.status || 'pending',
        trim_reason: p.trim_reason || '',
        summary: p.summary || '',
        sub_steps: p.sub_steps || [],
        assertions: p.assertions || {},
        phase: p.phase || '',
      }))) as typeof programs.value
    }
  } catch { /* silent — 降级显示空态 */ }
}

onMounted(() => {
  selfLoad()
  syncCycleExpandKeys()
})

// ─── Computed ───
const availableCategories = computed(() => {
  const cats = new Set<string>()
  programs.value.forEach(p => {
    if (p.program_category) cats.add(p.program_category)
  })
  return Array.from(cats)
})

// 有生效的 C 类一键裁剪 ⇒ 默认隐藏不适用的程序行，否则照常显示（spec c-class-one-click-trim R4.4）
const showTrimmedRows = showTrimmedToggle(injectTrimHiddenByDefault())
const filteredPrograms = computed(() => {
  const rows = displayedProgramRows(programs.value, showTrimmedRows.value)
  if (!activeCategory.value) return rows
  return rows.filter(p => p.program_category === activeCategory.value)
})

const completedCount = computed(() =>
  programs.value.filter(p => p.status === 'completed').length
)

const trimmedCount = computed(() =>
  programs.value.filter(p => p.status === 'not_applicable').length
)

const inProgressCount = computed(() =>
  programs.value.filter(p => p.status === 'in_progress').length
)

const pendingCount = computed(() =>
  programs.value.filter(p => !p.status || p.status === 'pending').length
)

const progressPercentage = computed(() => {
  // 不适用（裁剪）不计入分子分母（spec procedure-trim-generation-delegation-chain 需求 6.5），全部不适用按完成
  const total = programs.value.length - trimmedCount.value
  if (programs.value.length === 0) return 0
  return total <= 0 ? 100 : Math.round((completedCount.value / total) * 100)
})

/** 当任意程序行有非空 assertions 时显示认定列（循环 *A 程序表强制隐藏，对齐 D4A） */
const hasAssertions = computed(() =>
  !props.cycleSheetMode
  && programs.value.some(p => p.assertions && Object.values(p.assertions).some(Boolean))
)

/** 阶段分组标签映射 */
const PHASE_LABELS: Record<string, string> = {
  planning: '📋 计划阶段',
  execution: '⚙️ 执行阶段',
  completion: '📝 完成总结',
  signoff: '✍️ 复核签发',
}

/** 是否有 phase 数据（有则按分组渲染） */
const hasPhaseGroups = computed(() =>
  programs.value.some((p: any) => p.phase)
)

/** 按 phase 分组的程序行 */
const phaseGroups = computed(() => {
  if (!hasPhaseGroups.value) return []
  const order = ['planning', 'execution', 'completion', 'signoff']
  const grouped = new Map<string, ProgramRow[]>()
  for (const phase of order) {
    grouped.set(phase, [])
  }
  for (const p of programs.value) {
    const phase = (p as any).phase || 'completion'
    const list = grouped.get(phase)
    if (list) list.push(p)
    else grouped.set(phase, [p])
  }
  return order
    .filter(phase => (grouped.get(phase)?.length ?? 0) > 0)
    .map(phase => {
      const items = grouped.get(phase)!
      const done = items.filter(i => i.status === 'completed' || i.status === 'not_applicable').length
      return {
        phase,
        label: PHASE_LABELS[phase] || phase,
        items,
        progress: items.length > 0 ? Math.round((done / items.length) * 100) : 0,
      }
    })
})

/** 当任意程序行有历史决策记录或子步骤时显示展开列（sub_steps 为二级明细） */
const hasExpandContent = computed(() =>
  programs.value.some(p => (p.history && p.history.length > 0) || (p.sub_steps && p.sub_steps.length > 0))
)

/** 程序行为空时的网格兜底数据（替代程序检查表等非标准程序行结构，后端 grid_fallback 字段） */
const gridFallback = computed(() => {
  if (programs.value.length > 0) return null
  return props.htmlData?.grid_fallback ?? null
})

/** 当任意程序行有非空类别时显示类别列（有分类数据则显示，便于 F2-21A 等按常规★/备选筛选与裁剪） */
const hasCategory = computed(() =>
  programs.value.some(p => p.program_category && p.program_category.trim() !== '')
)

// ─── Methods ───
function progressFormat(percentage: number): string {
  const total = programs.value.length - trimmedCount.value
  return `${completedCount.value}/${Math.max(total, 0)} (${percentage}%)`
}

function categoryTagType(category: string): 'primary' | 'success' | 'warning' | 'danger' | 'info' {
  switch (category) {
    case '常规★': return 'primary'
    case 'IPO 加项': return 'warning'
    case '备选程序':
    case '备选': return 'info'
    case '舞弊应对': return 'danger'
    default:
      if (category.includes('IPO') || category.includes('舞弊')) return 'warning'
      return 'info'
  }
}

function statusTagType(status: string): 'primary' | 'success' | 'warning' | 'danger' | 'info' {
  switch (status) {
    case 'completed': return 'success'
    case 'in_progress': return 'warning'
    case 'not_applicable': return 'info'
    default: return 'primary'
  }
}

function statusLabel(status: string): string {
  switch (status) {
    case 'completed': return '已完成'
    case 'in_progress': return '执行中'
    case 'not_applicable': return '已裁剪'
    default: return '待执行'
  }
}

function historyItemType(action: string): 'primary' | 'success' | 'warning' | 'danger' | 'info' {
  if (action.includes('完成')) return 'success'
  if (action.includes('裁剪')) return 'info'
  if (action.includes('执行')) return 'warning'
  return 'primary'
}

function isRowSelectable(row: ProgramRow): boolean {
  // Only allow selecting rows that are not already trimmed
  return row.status !== 'not_applicable' && row.status !== 'completed'
}

function parseLinkedWorkpapers(value: string): string[] {
  if (!value) return []
  // Split by common separators (EN + CN): / , ; 、 ， ； and newline
  const parts = value.split(/[/,;、，；\n]/).map(s => s.trim()).filter(Boolean)
  const out: string[] = []

  for (const token of parts) {
    // 支持区间写法：D1-13至D1-16 / D1-13到16 / D1-13~16 / D1-13～D1-16
    const m = token.match(/^([A-Z]\d+)-(\d+)\s*(?:到|至|~|～|-)\s*(?:([A-Z]\d+)-)?(\d+)$/i)
    if (m) {
      const base1 = (m[1] || '').toUpperCase()
      const start = Number(m[2])
      const base2 = (m[3] || base1).toUpperCase()
      const end = Number(m[4])
      if (base1 === base2 && Number.isFinite(start) && Number.isFinite(end) && end >= start && end - start <= 50) {
        for (let i = start; i <= end; i += 1) out.push(`${base1}-${i}`)
        continue
      }
    }
    out.push(token)
  }
  // 去重（保序）
  return out.filter((v, i) => out.indexOf(v) === i)
}

function handleExpandChange(row: ProgramRow, expandedRows: ProgramRow[]) {
  expandedRowKeys.value = expandedRows.map(r => r.id)
}

// Sprint 4 Task 17.7: 滚动到指定程序行（含高亮）
function scrollToProgramRow(programNo: number, opts?: { highlight?: boolean }) {
  const row = programs.value.find(p => p.program_no === programNo)
  if (!row) return false
  if (tableRef.value) {
    tableRef.value.setCurrentRow(row)
  }
  if (opts?.highlight !== false) {
    highlightRowId.value = row.id
    setTimeout(() => {
      if (highlightRowId.value === row.id) highlightRowId.value = ''
    }, 4000)
  }
  const el = tableRef.value?.$el?.querySelector(`[data-row-key="${row.id}"]`)
  if (el) {
    el.scrollIntoView({ behavior: 'smooth', block: 'center' })
  }
  return true
}

/** 会话内跳转：按 program_no 定位（definition_key 优先；无 key 时才用序号） */
function focusProgramByNos(programNos: number[]): boolean {
  for (const no of programNos) {
    if (scrollToProgramRow(no, { highlight: true })) return true
  }
  return false
}

function onProcedureFocusEvent(ev: Event): void {
  const detail = (ev as CustomEvent).detail || {}
  const sheetCode = String(detail.sheetCode || '')
  const sheetName = String(detail.sheetName || '')
  // 仅响应指向本程序表的事件（sheetCode 匹配 props.sheetName，或 sheetName 含 sheetName）
  const self = String(props.sheetName || '')
  if (sheetCode && self && sheetCode !== self && !self.includes(sheetCode)) return
  if (sheetName && self && sheetName !== self && !self.includes(sheetName) && !sheetName.includes(self)) {
    // sheetName 全名与短码不一致时仍允许 sheetCode 命中
    if (!(sheetCode && (self === sheetCode || self.includes(sheetCode)))) return
  }
  const nos = Array.isArray(detail.programNos)
    ? detail.programNos.map((n: unknown) => Number(n)).filter((n: number) => Number.isFinite(n) && n > 0)
    : []
  if (!nos.length) return
  // 延迟一帧，等待可能刚完成的 status 刷新
  nextTick(() => { focusProgramByNos(nos) })
}

function handleSelectionChange(selection: ProgramRow[]): void {
  selectedIds.value = selection.map(r => r.id)
}

/** 执行说明失焦保存到 FieldOverrideService */
async function saveExecutionSummary(row: ProgramRow) {
  if (props.readonly) return
  persistProgramField(row.program_no, 'execution_summary', row.execution_summary || '')
}

/** 通用：持久化程序行字段到 FieldOverrideService（位置 / 年度取不到时不写并提示，见 useProgramOverrideTarget） */
async function persistProgramField(programNo: number, field: string, value: any) {
  try {
    await writeProgramField(programNo, field, value)
  } catch {
    // 请求失败：全局拦截器已提示
  }
}

async function handleStatusChange(row: ProgramRow, newStatus: string) {
  if (newStatus === 'not_applicable') {
    // Open trim reason dialog
    trimForm.value = {
      programId: row.id,
      programDesc: row.program_desc?.slice(0, 80) + (row.program_desc?.length > 80 ? '...' : ''),
      reason: '',
    }
    trimDialogVisible.value = true
    return
  }

  // Direct status change (no reason required for non-trim)
  const idx = programs.value.findIndex(p => p.id === row.id)
  if (idx >= 0) {
    // 不适用行不经下拉改状态：恢复是独立动作（restoreProgramRow），恢复后待执行、须重新委派（R4）
    if (programs.value[idx].status === PROC_STATUS.NOT_APPLICABLE) return
    programs.value[idx].status = newStatus
    emit('program-status-change', { programId: row.id, status: newStatus })
    // 持久化到 FieldOverrideService（跨模块可读，如 A1 进度联动）
    persistProgramField(row.program_no, 'status', newStatus)
    debounceSave()
  }
}

/** 恢复执行：先落到程序行任务（任务回到待委派），成功才改页面；状态置待执行并提示重新委派（R4） */
async function restoreProgramRow(row: ProgramRow) {
  const res = await applyRows('restore', [row])
  if (!res.done.size) return
  row.status = PROC_STATUS.PENDING
  row.trim_reason = ''
  emit('program-status-change', { programId: row.id, status: row.status })
  _ElMsg.success(restoredRowText(res))
  debounceSave()
  await refreshRowViews()
}

/** 裁剪 / 恢复后执行人变了：重读行归属，有任务视图时同步重拉任务字段（不显示过期执行人，R4） */
const refreshRowViews = async () => { await loadRowAccess(); if (taskOverlayActive.value) await refreshOverlayFromServer() }

async function confirmTrim() {
  const { programId, reason } = trimForm.value
  if (!reason.trim()) return

  const idx = programs.value.findIndex(p => p.id === programId)
  // 先落到程序行任务（委派 / 可见性都认它），成功才改页面；失败保持原状（已提示）
  if (idx < 0 || !(await applyRows('trim', [programs.value[idx]], reason.trim())).done.size) return
  programs.value[idx].status = 'not_applicable'
  programs.value[idx].trim_reason = reason.trim()

  emit('program-trim', { programId, reason: reason.trim() })
  trimDialogVisible.value = false
  debounceSave()
  await refreshRowViews()
}

function openBatchTrimDialog() {
  batchTrimForm.value.reason = ''
  batchTrimDialogVisible.value = true
}

function openAddDialog() {
  addForm.value = { desc: '', category: '常规★', linkedWorkpapers: '' }
  addDialogVisible.value = true
}

function confirmAdd() {
  const desc = addForm.value.desc.trim()
  if (!desc) return

  // 生成新程序行：序号取当前最大值 +1，id 用自定义前缀避免与模板行冲突
  const maxNo = programs.value.reduce((m, p) => Math.max(m, p.program_no || 0), 0)
  const newId = `custom-${Date.now()}`
  const newRow: ProgramRow = {
    id: newId,
    program_no: maxNo + 1,
    program_desc: desc,
    program_category: addForm.value.category || '常规★',
    assertions: {},
    linked_workpapers: addForm.value.linkedWorkpapers.trim(),
    status: 'pending',
  }
  programs.value.push(newRow)

  emit('program-add', { programId: newId, description: desc })
  addDialogVisible.value = false
  debounceSave()
}

async function confirmBatchTrim() {
  const reason = batchTrimForm.value.reason.trim()
  if (!reason) return

  const rows = programs.value.filter(p => selectedIds.value.includes(p.id))
  const { done } = await applyRows('trim', rows, reason) // 逐行落到程序行任务，只改成功的
  rows.filter(r => done.has(String(r.program_no))).forEach(r => {
    r.status = 'not_applicable'
    r.trim_reason = reason
    emit('program-trim', { programId: r.id, reason })
  })

  selectedIds.value = []
  batchTrimDialogVisible.value = false
  debounceSave()
  if (done.size) await refreshRowViews()
}

function handleIndexChipClick(resolved: ResolvedIndexRef) {
  if (resolved.ns === 'wp' && resolved.target) {
    let target = resolved.target
    if (isA17_5Ref(target) && isA17_5ChipDisabled(target)) return
    if (isReviewRoleRef(target)) {
      if (isReviewChipDisabled(target)) return
      target = resolveReviewWpCode(target)
    }
    // 弹窗式子底稿：拦截跳转，改为弹窗展示
    if (INLINE_POPUP_WP_CODES.has(target)) {
      popupWpCode.value = target
      showPopup.value = true
      return
    }
    emit('jump-to-workpaper', target)
  }
}

/** 弹窗保存/关闭后刷新数据 */
function onPopupSave() {
  debounceSave()
  loadPopupCompletionStatus()
}

function openAttachment(row: ProgramRow) {
  emit('open-attachment', {
    wpId: props.wpId,
    sheetName: props.sheetName,
    rowRef: `${props.sheetName}:${row.program_no}`,
  })
}

function debounceSave() {
  if (saveTimer) clearTimeout(saveTimer)
  saveTimer = setTimeout(() => {
    const data: AProgramHtmlData = {
      programs: programs.value,
      trim_decisions: programs.value
        .filter(p => p.status === 'not_applicable' && p.trim_reason)
        .map(p => ({
          programId: p.id,
          reason: p.trim_reason!,
        })),
      signatures: props.htmlData?.signatures,
    }
    emit('save', data)
  }, 1500)
}

// ══════════════════════════════════════════════════════════════════════════
// procedure-delegation-notification / Task 14：task overlay 委派/执行/一级复核 + 深链
//
// render-config 在 PROCEDURE_ROW_TASKS_ENABLED=True 时为程序行注入 task overlay 字段
// （task_id / materialization_required / workflow_status / applicability_status /
//  assignee_staff_id / reviewer_staff_id / assignment_version / lock_version / due_at /
//  definition_key）。关闭时无这些字段 → taskOverlayActive=false，控制台回退既有展示。
// 未物化行只展示不可写；已物化行由成员按状态动作（transition 单一入口）。
// ══════════════════════════════════════════════════════════════════════════

/** 是否进入 task overlay 委派/执行态。 */
const taskOverlayActive = computed(() => hasTaskOverlay(programs.value as unknown as OverlayRow[]))

// task_id → 我的角色 & 最新版本（复用 Task 12 项目级查询，backend 计算 my_role）。
const taskRoleMap = ref<Record<string, ProcedureRowTaskItem>>({})
// staff_id/user_id → 显示名（发送人/执行人展示）。
const staffNameMap = ref<Record<string, string>>({})

async function loadTaskRoles() {
  if (!taskOverlayActive.value || !projectId.value) return
  try {
    const res = await listProjectProcedureRowTasks(projectId.value, { pageSize: 200 })
    const map: Record<string, ProcedureRowTaskItem> = {}
    for (const t of res?.items || []) map[t.task_id] = t
    taskRoleMap.value = map
  } catch { /* 静默：overlay 增强失败不阻塞渲染 */ }
}

async function loadStaffNames() {
  if (!projectId.value) return
  try {
    const list = await listAssignments(projectId.value)
    const map: Record<string, string> = {}
    for (const a of (Array.isArray(list) ? list : [])) {
      if (a.staff_id) map[a.staff_id] = a.staff_name || a.staff_id.slice(0, 8)
    }
    staffNameMap.value = map
  } catch { /* 静默 */ }
}

/** 合并 overlay 行与 my_role（供动作派生）。 */
function overlayRow(row: ProgramRow): OverlayRow & { my_role?: 'assignee' | 'reviewer' | null } {
  const o = row as unknown as OverlayRow
  const t = o.task_id ? taskRoleMap.value[o.task_id] : undefined
  return { ...o, my_role: t?.my_role ?? null }
}

function rowIsUnmaterialized(row: ProgramRow): boolean {
  return isUnmaterialized(row as unknown as OverlayRow)
}

function rowMemberActions(row: ProgramRow) {
  return memberActions(overlayRow(row))
}

function rowWorkflowLabel(row: ProgramRow): string {
  return workflowLabel((row as unknown as OverlayRow).workflow_status)
}

function rowWorkflowTagType(row: ProgramRow) {
  return workflowTagType((row as unknown as OverlayRow).workflow_status)
}

function staffName(id: string | null | undefined): string {
  if (!id) return '—'
  return staffNameMap.value[id] || id.slice(0, 8)
}

// ── 成员状态动作（ack/start/submit/review/request_changes）→ transition 单一入口 ──
const submitTaskDialog = ref<{ visible: boolean; row: ProgramRow | null; summary: string; evidence: string }>({
  visible: false, row: null, summary: '', evidence: '',
})
const taskActing = ref(false)

async function runTaskAction(row: ProgramRow, action: ProcedureActionKey) {
  const o = row as unknown as OverlayRow
  if (!o.task_id) return
  if (action === 'submit') {
    submitTaskDialog.value = { visible: true, row, summary: '', evidence: '' }
    return
  }
  if (action === 'request_changes') {
    try {
      const { value } = await _ElBox.prompt('请填写退回原因', '退回修改', {
        inputType: 'textarea',
        inputValidator: (v: string) => (!!v && v.trim().length >= 1) || '退回原因必填',
      })
      await doTaskTransition(row, 'request_changes', { reason: value.trim() })
    } catch { /* 取消 */ }
    return
  }
  if (action === 'review') {
    try {
      await _ElBox.confirm('确认本程序一级复核通过？（不影响业务合伙人/QC/EQCR 高阶复核）', '复核通过', { type: 'success' })
      await doTaskTransition(row, 'review')
    } catch { /* 取消 */ }
    return
  }
  await doTaskTransition(row, action)
}

async function confirmTaskSubmit() {
  const row = submitTaskDialog.value.row
  if (!row) return
  const summary = submitTaskDialog.value.summary.trim()
  const evidence = submitTaskDialog.value.evidence.split(',').map(s => s.trim()).filter(Boolean)
  if (!summary) { _ElMsg.warning('执行说明必填'); return }
  if (!evidence.length) { _ElMsg.warning('证据引用必填'); return }
  const ok = await doTaskTransition(row, 'submit', { execution_summary: summary, evidence_snapshot: evidence })
  if (ok) submitTaskDialog.value.visible = false
}

async function doTaskTransition(row: ProgramRow, action: string, extra: Record<string, any> = {}): Promise<boolean> {
  const o = row as unknown as OverlayRow
  if (!o.task_id) return false
  taskActing.value = true
  try {
    const body: any = {
      action,
      request_id: newRequestId(),
      expected_lock_version: o.lock_version,
      ...extra,
    }
    if (action === 'acknowledge') body.expected_assignment_version = o.assignment_version
    await transitionProcedureRowTask(projectId.value, o.task_id, body)
    _ElMsg.success('操作成功')
    await refreshOverlayFromServer()
    return true
  } catch (e: any) {
    if (e?.response?.status === 409) {
      _ElMsg.warning('任务状态已变化，请刷新后重试')
      await refreshOverlayFromServer()
    } else {
      _ElMsg.error(e?.response?.data?.message || e?.message || '操作失败')
    }
    return false
  } finally {
    taskActing.value = false
  }
}

/** 转换后重新拉取 render-config overlay + my_role（保持真源一致）。 */
async function refreshOverlayFromServer() {
  await loadTaskRoles()
  try {
    const res = await api.get<any>(
      `/api/workpapers/${props.wpId}/render-config?force_component_type=a-program-console`,
      { _silent: true } as any,
    )
    const data = res?.sheets?.find((s: any) => s.sheet_name === props.sheetName)?.html_data
      ?? res?.sheets?.[0]?.html_data
    adoptOverrideScope(data?.override_scope)
    if (data?.programs?.length) {
      const fresh = data.programs
      // 仅回填 overlay 字段，保留本地展示行序/子步骤
      const byNo: Record<string, any> = {}
      for (const p of fresh) byNo[String(p.program_no ?? '')] = p
      for (const p of programs.value) {
        const src = byNo[String(p.program_no ?? '')]
        if (!src) continue
        const anyP = p as any
        for (const k of ['task_id', 'materialization_required', 'workflow_status', 'applicability_status',
          'assignee_staff_id', 'reviewer_staff_id', 'assignment_version', 'lock_version', 'due_at', 'definition_key']) {
          if (k in src) anyP[k] = src[k]
        }
      }
    }
  } catch { /* 静默 */ }
}

// ── 管理者行级委派（materialized 行；未物化行只展示不可写；预览 → 应用，执行人看不到循环时填理由扩大可见范围）──
const {
  delegateDialog, delegateScopeGapText, teamMembers, openDelegate, openDelegateForProgramRow, runDelegatePreview, runDelegateApply,
} = useProgramRowDelegate({
  projectId: () => projectId.value, wpId: () => props.wpId, sheetName: () => props.sheetName,
  // 开关关闭时行上的执行人来自行归属接口 ⇒ 委派后一并刷新
  onApplied: async () => { await refreshOverlayFromServer(); await loadRowAccess() },
})

// ── 一级复核面板抽屉 ──
const reviewDrawer = ref<{ visible: boolean; row: ProgramRow | null }>({ visible: false, row: null })
function openReviewPanel(row: ProgramRow) {
  reviewDrawer.value = { visible: true, row }
}
const reviewDrawerTaskId = computed(() => {
  const r = reviewDrawer.value.row as unknown as OverlayRow | null
  return r?.task_id || ''
})

// ── 深链：清筛选 → 展开 → 滚动 → 高亮；失配提示“模板已变化”（需求 9.6）──
const deepLinkDefinitionKey = ref<string>('')
const highlightRowId = ref<string>('')

function readDeepLinkQuery() {
  deepLinkDefinitionKey.value = (route.query.definition_key as string) || ''
}

function tableRowClassName({ row }: { row: ProgramRow }): string {
  return highlightRowId.value && row.id === highlightRowId.value ? 'gt-proc-deeplink-hl' : ''
}

async function applyDeepLink() {
  const defKey = deepLinkDefinitionKey.value
  if (defKey && programs.value.length) {
    const resolution = resolveDeepLink(
      programs.value as unknown as OverlayRow[],
      (route.query.sheet_key as string) || null,
      defKey,
    )
    if (resolution.templateChanged) {
      _ElMsg.warning('未能定位到目标程序行：模板可能已变化（不按序号猜测）')
      return
    }
    if (!resolution.matched || !resolution.row) return
    const targetId = (resolution.row as any).id
    activeCategory.value = ''
    await nextTick()
    if (hasExpandContent.value && !expandedRowKeys.value.includes(targetId)) {
      expandedRowKeys.value = [...expandedRowKeys.value, targetId]
    }
    highlightRowId.value = targetId
    await nextTick()
    const el = tableRef.value?.$el?.querySelector(`[data-row-key="${targetId}"]`)
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' })
    setTimeout(() => { if (highlightRowId.value === targetId) highlightRowId.value = '' }, 4000)
    return
  }

  // 无 definition_key 时：支持显式 program_no 会话跳转（如 G8-4 回填后定位）
  const rawNo = route.query.program_no
  if (rawNo != null && String(rawNo).trim() !== '') {
    const nos = String(rawNo)
      .split(/[,，/\s]+/)
      .map((s) => Number(s))
      .filter((n) => Number.isFinite(n) && n > 0)
    if (nos.length) {
      await nextTick()
      focusProgramByNos(nos)
    }
  }
}

// 初始化 + 数据变化后重跑 overlay 加载与深链
onMounted(async () => {
  readDeepLinkQuery()
  await loadTaskRoles()
  await loadStaffNames()
  await nextTick()
  await applyDeepLink()
  window.addEventListener('procedure:focus-program', onProcedureFocusEvent)
})

onBeforeUnmount(() => {
  window.removeEventListener('procedure:focus-program', onProcedureFocusEvent)
})

watch(programs, async () => {
  if (taskOverlayActive.value && !Object.keys(taskRoleMap.value).length) {
    await loadTaskRoles()
  }
  await nextTick()
  await applyDeepLink()
}, { deep: false })
</script>

<style scoped>
.gt-a-program-console {
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.gt-a-program-console__header {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.gt-a-program-console__progress {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.gt-a-program-console__progress-detail {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.gt-a-program-console__phase-progress {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  margin-top: 8px;
}

.gt-a-program-console__phase-progress .phase-chip {
  display: inline-flex;
  align-items: center;
  font-size: 12px;
  color: var(--gt-color-text-secondary, #666);
}

.gt-a-program-console__phase-progress .phase-label {
  white-space: nowrap;
}

.gt-a-program-console__phase-progress .phase-pct {
  margin-left: 4px;
  font-weight: 600;
  font-size: 11px;
  color: var(--gt-purple, #4b2d77);
}

.gt-a-program-console__toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}

.gt-a-program-console__filters {
  flex: 1;
}

.gt-a-program-console__table {
  width: 100%;
}

/* 程序表专属行高——非密集数据表，需要舒适阅读体验 */
.gt-a-program-console__table :deep(th.el-table__cell) {
  background: #f3eef8;
  color: #4b2d77;
  font-weight: 600;
  font-size: var(--wp-font-size, 13px);
  padding: 8px 0 !important;
  height: 38px !important;
}

.gt-a-program-console__table :deep(td.el-table__cell) {
  padding: 6px 0 !important;
  height: 36px !important;
}

.gt-a-program-console__table :deep(.cell) {
  padding: 4px 10px !important;
  line-height: 1.5 !important;
  font-size: var(--wp-font-size, 13px);
}

/* 序号列居中 */
.gt-a-program-console__table :deep(.el-table__body td:nth-child(1) .cell),
.gt-a-program-console__table :deep(.el-table__body td:nth-child(2) .cell) {
  text-align: center;
}

/* 状态列下拉样式优化 */
.gt-a-program-console__table :deep(.el-dropdown) {
  width: 100%;
}

/* 斑马纹（偶数行微灰底） */
.gt-a-program-console__table :deep(.el-table__row:nth-child(even) td) {
  background: #fafafa;
}

/* hover 行高亮 */
.gt-a-program-console__table :deep(.el-table__body tr:hover > td) {
  background-color: #f5f0fa !important;
}

.gt-a-program-console__check {
  color: var(--el-color-success);
  font-weight: bold;
  font-size: 16px;
}

.gt-a-program-console__status-tag {
  cursor: pointer;
}

.gt-a-program-console__trim-reason {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.gt-a-program-console__expand-content {
  padding: 12px 24px;
}

.gt-a-program-console__sub-steps {
  margin-bottom: 12px;
}

.gt-a-program-console__sub-steps h4 {
  margin: 0 0 8px;
  font-size: var(--wp-font-size, 13px);
  color: var(--el-text-color-regular);
}

.gt-a-program-console__sub-list {
  margin: 0;
  padding-left: 20px;
  list-style: decimal;
}

.gt-a-program-console__sub-item {
  font-size: var(--wp-font-size, 13px);
  line-height: 1.8;
  color: var(--el-text-color-regular);
  padding: 2px 0;
  border-bottom: 1px dashed var(--el-border-color-lighter);
}

.gt-a-program-console__sub-item:last-child {
  border-bottom: none;
}

.gt-a-program-console__expand-content h4 {
  margin: 0 0 8px;
  font-size: var(--wp-font-size, 13px);
  color: var(--el-text-color-primary);
}

.gt-a-program-console__expand-content p {
  margin: 0 0 16px;
  font-size: var(--wp-font-size, 13px);
  line-height: 1.6;
  color: var(--el-text-color-regular);
  white-space: pre-wrap;
}

.gt-a-program-console__expand-history {
  margin-top: 12px;
}

.gt-a-program-console__history-reason {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

/* ── Task 14: task overlay 委派/执行 + 深链高亮 ── */
.gt-a-program-console__task-cell {
  display: flex;
  flex-direction: column;
  gap: 4px;
  align-items: center;
}
.gt-a-program-console__task-status {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  justify-content: center;
}
.gt-a-program-console__task-who {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.gt-a-program-console__task-actions {
  display: flex;
  align-items: center;
  gap: 2px;
  flex-wrap: wrap;
  justify-content: center;
}
.gt-a-program-console__preview {
  margin-top: 12px;
}
.gt-a-program-console__preview-tip {
  margin-top: 8px;
  font-size: 12px;
  color: var(--el-color-warning);
}
/* 深链目标行高亮（清筛选→展开→滚动→高亮） */
.gt-a-program-console__table :deep(.gt-proc-deeplink-hl > td) {
  background-color: #fff7e6 !important;
  animation: gt-proc-deeplink-flash 1.2s ease-in-out 0s 2;
}
@keyframes gt-proc-deeplink-flash {
  0%, 100% { background-color: #fff7e6; }
  50% { background-color: #ffe7ba; }
}
</style>

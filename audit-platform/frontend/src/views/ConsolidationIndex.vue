<template>
  <div class="gt-consol gt-fade-in">
    <!-- F5 合并页 stale 实时感知（需求 7 / ADR-CONSOL-304）：子公司数据变更后 SSE 提示，warning 不阻断 -->
    <el-alert
      v-if="consolStale"
      type="warning"
      :closable="true"
      show-icon
      style="margin-bottom: 12px"
      @close="consolStale = false"
    >
      <template #title>
        <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap">
          <span>子公司数据已更新，建议重新汇总以获取最新合并结果</span>
          <el-button size="small" type="primary" @click="onReaggregateNow">立即重新汇总</el-button>
        </div>
      </template>
    </el-alert>

    <!-- 合并推送过期/失败与旧附注重新汇总是两种语义：过期必须重新推送，不能只切换附注页 -->
    <el-alert v-if="consolPushStatus?.is_stale" type="warning" :closable="false" show-icon
      style="margin-bottom: 12px" data-testid="consol-push-stale-banner">
      <template #title>
        <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap">
          <span>子企业数据已变化，建议重新推送<span v-if="consolPushStatus.stale_rows">（{{ consolPushStatus.stale_rows }} 行待更新）</span></span>
          <el-button size="small" type="primary" :loading="consolPushQueuing" @click="queueConsolPush">立即重新推送</el-button>
        </div>
      </template>
    </el-alert>
    <el-alert v-if="consolPushFailure" type="error" :closable="true" show-icon style="margin-bottom: 12px"
      data-testid="consol-push-failure-banner" :title="consolPushFailure" @close="consolPushFailure = ''" />

    <!-- 企业树诊断（需求 9.4）：脱挂、口径冲突、母公司未建单户、未归属分录等，警告在前 -->
    <el-alert
      v-if="treeDiagnostics.length && !diagnosticsDismissed"
      :type="treeWarnings.length ? 'warning' : 'info'"
      show-icon
      :closable="true"
      style="margin-bottom: 12px"
      data-testid="consol-tree-diagnostics"
      @close="diagnosticsDismissed = true"
    >
      <template #title>
        {{ treeWarnings.length ? `企业树有 ${treeWarnings.length} 条需要关注的提示` : `企业树说明（${treeDiagnostics.length} 条）` }}
      </template>
      <ul class="gt-consol-diag-list">
        <li v-for="(d, i) in visibleDiagnostics" :key="`${d.code}-${i}`" :class="`gt-consol-diag--${d.level}`">
          {{ d.message }}
        </li>
      </ul>
      <el-link v-if="treeDiagnostics.length > DIAG_PREVIEW" type="primary" style="font-size: var(--gt-font-size-xs)"
        @click="showAllDiagnostics = !showAllDiagnostics">
        {{ showAllDiagnostics ? '收起' : `展开全部 ${treeDiagnostics.length} 条` }}
      </el-link>
    </el-alert>

    <!-- 年度与准则是项目级计算口径：这里只读展示，避免本地切换造成“界面变了、后端没变”。 -->
    <GtPageHeader title="集团合并工作台" @back="$router.push('/consolidation')">
      <GtInfoBar
        :badges="[
          { label: '年度', value: projectInfo.year ? `${projectInfo.year}年` : '未设置' },
          { label: '模板', value: projectInfo.standard === 'listed' ? '上市版' : '国企版' },
          { label: '金额单位', value: displayPrefs.unitSuffix },
        ]"
      >
        <el-button link class="gt-consol-settings-link" @click="openProjectSettings">修改项目口径</el-button>
      </GtInfoBar>
      <template #actions>
        <GtToolbar :show-formula="true" @formula="onOpenFormula">
          <template #left>
            <el-tooltip
              content="合并方式按下级企业的与上级关系自动识别：只有子公司为母子合并，只有分公司为总分汇总，两者都有则同时进行"
              placement="bottom"
            >
              <el-tag size="small" :type="treeMode === 'none' ? 'warning' : 'info'" effect="plain" style="margin-right: 8px" data-testid="consol-mode-tag">
                合并方式：{{ consolModeLabel }}
              </el-tag>
            </el-tooltip>
            <el-tooltip content="选中单元格后点击，查看该数值的汇总明细过程" placement="bottom">
              <el-button size="small" @click="openCellDrillDown">📊 查看</el-button>
            </el-tooltip>
          </template>
          <template #right-extra>
            <el-button size="small" type="primary" :loading="refreshAllLoading" title="全量刷新通常需要数分钟，提交后可在后台执行，完成后显示回执" @click="onRefreshAll">更新合并结果</el-button>
            <span v-if="refreshState.note === 'failed' || refreshState.note === 'skipped'" class="gt-consol-refresh-note-status" data-testid="consol-note-refresh-status">
              附注{{ refreshState.note === 'failed' ? '刷新失败' : '已跳过' }}：{{ refreshState.noteReason }}
            </span>
            <span v-if="refreshProgress.visible" role="status" data-testid="consol-refresh-progress" style="font-size: var(--gt-font-size-xs); color: var(--gt-color-text-tertiary); margin: 0 8px;">{{ refreshProgress.step }}<template v-if="refreshProgress.total"> · 已完成 {{ refreshProgress.current }}/{{ refreshProgress.total }} 步</template><template v-if="refreshProgress.node"> · {{ refreshProgress.node }}</template></span>
            <el-button size="small" :loading="reaggregateLoading || !!reaggregateJobId" :disabled="!!reaggregateJobId" @click="onReaggregateNotes">📝 重新汇总附注</el-button>
          </template>
        </GtToolbar>
      </template>
    </GtPageHeader>

    <RefreshReceipt v-if="refreshReceipt && !refreshProgress.visible" class="gt-consol-receipt" :summary="refreshReceipt.summary" :details="refreshReceipt.details" :warning="refreshReceipt.warning" />
    <ConsolReadinessBar ref="consolReadinessBarRef"
      :project-id="projectId" :year="effectiveConsolYear()"
      data-testid="consol-readiness-bar" />
    <PlatformJobProgress
      v-if="reaggregateJobId"
      class="gt-consol-job-progress"
      :project-id="reaggregateJobProjectId"
      :job-id="reaggregateJobId"
      title="合并附注重新汇总"
      @update:job-id="onReaggregateJobId"
      @completed="onReaggregateCompleted"
      @failed="onReaggregateFailed"
    />

    <!-- 合并页只保留布局中栏一棵企业树（spec consol-autotree-linkage-closure R7.1，原页内常驻侧栏已删）；
         节点相关的三页（试算 / 报表 / 附注）顶部显示当前节点与口径（R7.3） -->
    <div class="gt-consol-content">
      <ConsolNodeContextBar
        v-if="NODE_TABS.has(activeTab)"
        :node="currentNode"
        :is-root="currentEntityNodeKey === groupTree[0]?.node_key"
        @open-elim="openElimPanel"
        @enter-project="onEnterProject"
        @go-root="groupTree[0] && setCurrentNode(groupTree[0])"
      />

    <el-tabs v-model="activeTab" class="gt-consol-tabs" :before-leave="beforeConsolTabLeave">
      <!-- Tab 0: 合并工作底稿 -->
      <el-tab-pane label="合并工作底稿" name="worksheets">
        <ConsolWorksheetTabs
          v-if="worksheetContextReady && consolYear != null"
          :key="worksheetContextKey"
          ref="consolWorksheetTabsRef"
          :project-id="projectId"
          :year="consolYear"
          :consol-mode="treeMode"
          :readonly-reason="workspaceReadonlyReason"
          :is-root-selection="currentConsolEntity.nodeKey === groupTree[0]?.node_key"
        />
      </el-tab-pane>

      <!-- Tab 1: 集团架构 -->
      <el-tab-pane label="集团架构" name="structure">
        <div class="gt-tab-content">
          <!-- 工具栏 -->
          <div class="gt-ctb-toolbar" style="margin-bottom:12px">
            <div class="gt-ctb-toolbar-left">
              <el-button size="small" :type="orgViewMode === 'chart' ? 'primary' : ''" @click="orgViewMode = 'chart'">📊 组织结构图</el-button>
              <el-button size="small" :type="orgViewMode === 'tree' ? 'primary' : ''" @click="orgViewMode = 'tree'">🌳 树形列表</el-button>
              <span class="gt-ctb-sep" />
              <el-button size="small" @click="orgZoom = Math.min(orgZoom + 0.1, 2)">🔍+</el-button>
              <el-button size="small" @click="orgZoom = Math.max(orgZoom - 0.1, 0.4)">🔍-</el-button>
              <el-button size="small" @click="orgZoom = 1">1:1</el-button>
            </div>
            <div class="gt-ctb-toolbar-right">
              <!-- 自动建树 5.4：手动刷新树兜底（CONSOL_SCOPE_CHANGED 事件丢失时，EH4） -->
              <el-button size="small" :loading="treeRefreshing" @click="refreshGroupTree">🔄 刷新树</el-button>
              <el-button size="small" @click="showScopeConfirmDialog = true" data-testid="scope-confirm-entry">📋 企业树版本</el-button>
              <span style="font-size: var(--gt-font-size-xs);color: var(--gt-color-text-secondary);margin-left:8px">{{ orgNodeCount }} 个节点 · 最大 {{ orgMaxDepth }} 层</span>
            </div>
          </div>

          <!-- 组织结构图模式 -->
          <div v-if="orgViewMode === 'chart'" class="org-chart-wrapper" :style="{ transform: `scale(${orgZoom})`, transformOrigin: 'top left' }">
            <div v-if="groupTree.length" class="org-chart">
              <org-node :node="groupTree[0]" :depth="0" @select="onTreeNodeClick" @enter-project="onEnterProject" :selected-key="selectedNode?.node_key" />
            </div>
            <el-empty v-else :description="treeEmptyText" />
          </div>

          <!-- 树形列表模式（节点键 node_key：同一企业的合并户与母公司户是两个节点） -->
          <div v-else class="gt-structure-layout">
            <div class="gt-structure-tree">
              <el-tree :data="groupTree" :props="{ label: 'display_name', children: 'children' }"
                default-expand-all node-key="node_key" highlight-current @node-click="onTreeNodeClick">
                <template #default="{ data }">
                  <span class="gt-tree-node" :data-node-key="data.node_key">
                    <span>{{ nodeLabel(data) }}</span>
                    <el-tag v-if="relationLabel(data.relation)" size="small" effect="plain" style="margin-left:8px">{{ relationLabel(data.relation) }}</el-tag>
                    <el-tag v-for="tag in flagTags(data)" :key="tag.code" size="small" effect="plain" :type="tag.type" style="margin-left:4px">{{ tag.label }}</el-tag>
                    <!-- 双向导航 4.2：只对有项目的节点显示（阻止冒泡，避免触发 node-click） -->
                    <el-link
                      v-if="canEnterProject(data)"
                      type="primary"
                      style="margin-left:8px;font-size: var(--gt-font-size-xs)"
                      @click.stop="onEnterProject(data)"
                    >进入项目</el-link>
                  </span>
                </template>
              </el-tree>
              <el-empty v-if="!groupTree.length" :description="treeEmptyText" />
            </div>
            <div v-if="selectedNode" class="gt-structure-card">
              <el-descriptions :column="1" border size="small" title="节点信息">
                <el-descriptions-item label="节点">{{ nodeLabel(selectedNode) }}</el-descriptions-item>
                <el-descriptions-item label="企业代码">{{ selectedNode.company_code || '—' }}</el-descriptions-item>
                <el-descriptions-item label="角色">{{ roleLabel(selectedNode.role, selectedNode.kind) || '—' }}</el-descriptions-item>
                <el-descriptions-item v-if="relationLabel(selectedNode.relation)" label="与上级关系">{{ relationLabel(selectedNode.relation) }}</el-descriptions-item>
                <el-descriptions-item v-if="viaLabel(selectedNode, treeNames)" label="持有方式">{{ viaLabel(selectedNode, treeNames) }}</el-descriptions-item>
              </el-descriptions>
              <el-button v-if="canOpenSubConsol(selectedNode)" type="primary" size="small" style="margin-top:12px" @click="goToProject(selectedNode)">查看该企业合并</el-button>
              <el-button v-if="isElimNode(selectedNode)" type="warning" plain size="small" style="margin-top:12px" data-testid="structure-elim-entries" @click="openElimPanel(selectedNode)">📝 差额分录</el-button>
            </div>
          </div>

          <!-- 选中节点信息卡（组织图模式） -->
          <div v-if="orgViewMode === 'chart' && selectedNode" class="org-detail-card">
            <h4 style="margin:0 0 8px;color: var(--gt-color-primary)">{{ nodeLabel(selectedNode) }}</h4>
            <p style="font-size: var(--gt-font-size-xs);color: var(--gt-color-text-secondary);margin:4px 0">代码：{{ selectedNode.company_code || '—' }}</p>
            <p v-if="roleLabel(selectedNode.role, selectedNode.kind)" style="font-size: var(--gt-font-size-xs);color: var(--gt-color-text-secondary);margin:4px 0">角色：{{ roleLabel(selectedNode.role, selectedNode.kind) }}<template v-if="relationLabel(selectedNode.relation)"> · {{ relationLabel(selectedNode.relation) }}</template></p>
            <p v-if="viaLabel(selectedNode, treeNames)" style="font-size: var(--gt-font-size-xs);color: var(--gt-color-text-secondary);margin:4px 0">{{ viaLabel(selectedNode, treeNames) }}</p>
            <p v-if="selectedNode.children?.length" style="font-size: var(--gt-font-size-xs);color: var(--gt-color-text-tertiary);margin:4px 0">下级节点：{{ selectedNode.children.length }} 个</p>
            <el-button v-if="canOpenSubConsol(selectedNode)" type="primary" size="small" style="margin-top:8px" @click="goToProject(selectedNode)">查看该企业合并</el-button>
            <el-button v-if="isElimNode(selectedNode)" type="warning" plain size="small" style="margin-top:8px" @click="openElimPanel(selectedNode)">📝 差额分录</el-button>
          </div>
        </div>
      </el-tab-pane>

      <!-- Tab: 试算平衡表（独立组件） -->
      <el-tab-pane label="试算平衡表" name="consol_tb">
        <!-- 只读：按报表行次读时计算五列净额（与合并报表同一求值）；年度取企业树的审计年度 -->
        <ConsolTrialBalanceTab
          ref="consolTbTabRef"
          :project-id="projectId"
          :year="effectiveConsolYear()"
          :tree="groupTree[0] || null"
          :selected-node-key="currentEntityNodeKey"
          @audit="onTbAudit"
          @cell-context-menu="onTbCellContextMenu"
          @node-change="onChildNodeChange"
          @enter-project="onTrialEnterProject" @open-standalone="onOpenStandaloneReport"
        />
      </el-tab-pane>

      <!-- Tab 5: 合并报表 -->
      <el-tab-pane label="合并报表" name="consol_report">
        <div class="gt-tab-content">
          <!-- 报表类型标签 -->
          <div class="gt-report-type-tabs" style="margin-bottom:0">
            <div class="gt-report-type-tabs-left">
              <span v-for="item in reportNavItems" :key="item.key"
                class="gt-report-type-tag" :class="{ 'gt-report-type-tag--active': consolReportType === item.key }"
                @click="selectConsolReportType(item.key)">
                {{ item.label }}
              </span>
            </div>
          </div>
          <!-- 工具栏 -->
          <div class="gt-ctb-toolbar" style="margin-top:8px">
            <div class="gt-ctb-toolbar-left">
              <!-- 差额表（需求 5.4）：所选汇总节点下各直接子节点对每一行的贡献，与合并报表同一求值 -->
              <el-radio-group :model-value="consolReportView" size="small" data-testid="consol-report-view"
                @change="(v: any) => setConsolReportView(v)">
                <el-radio-button value="report">合并报表</el-radio-button>
                <el-radio-button value="breakdown">差额表</el-radio-button>
              </el-radio-group>
              <el-radio-group v-if="consolReportView === 'report' && !currentStandalone"
                :model-value="consolReportMode" size="small" data-testid="consol-report-mode"
                @change="(v: any) => setConsolReportMode(v)">
                <el-radio-button value="published" :disabled="!publishedNode.publishable.value">正式结果</el-radio-button>
                <el-radio-button value="preview">实时预览</el-radio-button>
              </el-radio-group>
              <el-tag v-if="consolReportView === 'report' && !currentStandalone"
                :type="publishedNode.stale.value ? 'danger' : consolReportIsPublished ? 'success' : 'warning'" size="small" effect="plain"
                data-testid="consol-report-run-tag">
                {{ consolReportIsPublished ? `${publishedNode.stale.value ? '已过期 · ' : ''}正式运行 ${consolReportRunId?.slice(0, 8)}` : '未发布预览' }}
              </el-tag>
              <span v-if="consolReportIsPublished" class="gt-run-meta"
                :title="`operation=${consolReportOperationId} · row_digest=${consolReportRowDigest}`">
                第 {{ consolReportOperationRevision }} 版
              </span>
              <span v-if="consolReportView === 'report' && !currentStandalone" style="font-size: var(--gt-font-size-xs);color: var(--gt-color-text-secondary)">{{ consolReportRows.length }} 行 · {{ currentReportLabel }}</span>
              <span v-else-if="consolReportView === 'breakdown'" style="font-size: var(--gt-font-size-xs);color: var(--gt-color-text-secondary)">{{ currentReportLabel }} · 差额表</span>
            </div>
            <div v-if="consolReportView === 'report' && !currentStandalone" class="gt-ctb-toolbar-right">
              <el-button size="small" type="primary" @click="loadConsolReport(true)" :loading="consolReportLoading">🔄 重新读取</el-button>
              <el-button size="small" :disabled="!!publishedNode.exportBlockedReason.value" :loading="consolReportExporting"
                :title="publishedNode.exportBlockedReason.value" data-testid="consol-report-export"
                @click="exportConsolReport">📤 导出正式运行</el-button>
              <el-button size="small" :disabled="!!publishedNode.exportBlockedReason.value" :loading="publishedNode.noteExporting.value"
                :title="publishedNode.exportBlockedReason.value || '按当前节点导出合并附注 Word'" data-testid="consol-note-word-export"
                @click="publishedNode.exportNoteWord">📄 导出附注 Word</el-button>
            </div>
          </div>
          <el-alert v-if="consolReportView === 'report' && !currentStandalone && consolReportNotice"
            :type="consolReportIsPublished && !publishedNode.stale.value ? 'success' : 'warning'" :closable="false" show-icon
            :title="consolReportNotice" style="margin-bottom:6px" data-testid="consol-report-mode-notice">
            <el-button v-if="publishedNode.stale.value && !workspaceReadonlyReason" size="small" type="warning" link
              data-testid="consol-report-stale-refresh" @click="onRefreshAll">更新合并结果</el-button>
          </el-alert>
          <el-alert v-if="consolReportError" type="error" :closable="false" show-icon
            :title="consolReportError" description="已保留上次成功读取的数据；请稍后重新读取。"
            style="margin-bottom:6px" data-testid="consol-report-error" />
          <el-alert v-if="consolReportView === 'report' && !currentStandalone && priorBlankBanner" type="info" :closable="false"
            show-icon style="margin-bottom:6px" :title="`${reportColumnLabels.prior}整列留空：${priorBlankBanner.replace(/^合并上期留空：/, '')}`"
            data-testid="consol-prior-blank-banner" />
          <ConsolReportBreakdownView
            v-if="consolReportView === 'breakdown'"
            ref="consolBreakdownViewRef"
            :project-id="projectId"
            :year="effectiveConsolYear()"
            :report-type="consolReportType"
            :tree="groupTree[0] || null"
            :selected-node-key="currentEntityNodeKey"
            @node-change="onChildNodeChange"
          />
          <!-- 数据节点（本部单体户 / 单体母公司户 / 子公司 / 分公司）：直接显示该企业单体项目的报表（R6），不拿合并口径冒充 -->
          <ConsolEntityStandalonePanel
            v-else-if="currentStandalone"
            mode="report"
            :entity="currentStandalone"
            :year="effectiveConsolYear()"
            :report-type="consolReportType"
            @enter-project="onEnterProject(currentNode)"
          />
          <!-- 权益变动表 — 与单户 ReportEquityTable 共用 eq_matrix 契约 -->
          <div v-else-if="consolReportType === 'equity_statement' && consolReportRows.length" v-loading="consolReportLoading" class="gt-consol-equity-matrix">
            <ReportEquityTable
              :rows="consolReportRows"
              :eq-columns="eqColumns"
              :eq-total-cols="eqTotalCols"
              :year="effectiveConsolYear()"
              :table-max-height="consolEquityTableHeight"
              :cell-class-name="() => ''"
              :font-size="displayPrefs.fontConfig.tableFont"
              :equity-span-method="equitySpanMethod"
              :eq-row-class-name="eqRowClassName"
              :eq-cell-val="eqCellVal"
              :is-consolidated="true"
            />
          </div>

          <!-- 资产减值准备表 — el-table 矩阵视图 -->
          <div v-else-if="consolReportType === 'impairment_provision' && consolReportRows.length" v-loading="consolReportLoading">
            <el-table :data="consolReportRows" border size="small" max-height="calc(100vh - 280px)" style="width:100%"
              :header-cell-style="{ background: '#f4f0fa', fontSize: '12px', whiteSpace: 'nowrap' }"
              :cell-style="{ padding: '2px 8px', fontSize: '13px' }"
              :row-class-name="impairRowClassName">
              <el-table-column prop="row_name" label="项目" fixed="left" min-width="200">
                <template #default="{ row }">
                  <span style="white-space:nowrap" :style="{ paddingLeft: (row.indent_level || 0) * 14 + 'px' }">{{ row.row_name }}</span>
                </template>
              </el-table-column>
              <el-table-column prop="opening_balance" label="年初账面余额" min-width="120" align="right">
                <template #default="{ row }"><GtAmountCell :value="row.opening_balance" /></template>
              </el-table-column>
              <el-table-column label="本期增加额">
                <el-table-column prop="provision" label="本期计提额" min-width="110" align="right">
                  <template #default="{ row }"><span class="gt-amt">{{ fmtAmt(row.provision) }}</span></template>
                </el-table-column>
                <el-table-column prop="merge_add" label="合并增加额" min-width="110" align="right">
                  <template #default="{ row }"><span class="gt-amt">{{ fmtAmt(row.merge_add) }}</span></template>
                </el-table-column>
                <el-table-column prop="other_add" label="其他原因增加额" min-width="120" align="right">
                  <template #default="{ row }"><span class="gt-amt">{{ fmtAmt(row.other_add) }}</span></template>
                </el-table-column>
                <el-table-column prop="add_total" label="合计" min-width="100" align="right">
                  <template #default="{ row }"><GtAmountCell :value="row.add_total" style="font-weight:600" /></template>
                </el-table-column>
              </el-table-column>
              <el-table-column label="本期减少额">
                <el-table-column prop="reversal" label="转回额" min-width="100" align="right">
                  <template #default="{ row }"><span class="gt-amt">{{ fmtAmt(row.reversal) }}</span></template>
                </el-table-column>
                <el-table-column prop="writeoff" label="转销额" min-width="100" align="right">
                  <template #default="{ row }"><span class="gt-amt">{{ fmtAmt(row.writeoff) }}</span></template>
                </el-table-column>
                <el-table-column prop="merge_dec" label="合并减少额" min-width="110" align="right">
                  <template #default="{ row }"><span class="gt-amt">{{ fmtAmt(row.merge_dec) }}</span></template>
                </el-table-column>
                <el-table-column prop="other_dec" label="其他原因减少额" min-width="120" align="right">
                  <template #default="{ row }"><span class="gt-amt">{{ fmtAmt(row.other_dec) }}</span></template>
                </el-table-column>
                <el-table-column prop="dec_total" label="合计" min-width="100" align="right">
                  <template #default="{ row }"><GtAmountCell :value="row.dec_total" style="font-weight:600" /></template>
                </el-table-column>
              </el-table-column>
              <el-table-column prop="closing_balance" label="期末账面余额" min-width="120" align="right">
                <template #default="{ row }"><GtAmountCell :value="row.closing_balance" style="font-weight:700" /></template>
              </el-table-column>
            </el-table>
          </div>

          <!-- 普通报表（资产负债表/利润表/现金流量表/现金流附表） -->
          <el-table ref="consolTableRef" v-else-if="consolReportRows.length" :data="consolReportRows" border size="small" max-height="calc(100vh - 260px)" style="width:100%"
            class="gt-consol-report-table"
            :style="{ fontSize: displayPrefs.fontConfig.tableFont }"
            :header-cell-style="{ background: '#f8f6fb', fontSize: '12px', padding: '4px 0' }"
            :cell-style="{ padding: '2px 8px', fontSize: '12px', lineHeight: '1.4' }"
            :cell-class-name="reportCellClassName"
            :row-class-name="consolReportRowClass"
            @cell-click="onReportCellClick"
            @cell-contextmenu="onReportCellContextMenu">
            <el-table-column prop="row_code" label="行次" width="80" align="center">
              <template #default="{ row }">
                <!-- 报表行 account 引用经 ACNR TB 域可解析 → GtIndexChip（REPORT/TB 域，Req 20.1/20.2）；miss 回退纯文本（Req 20.7/20.9） -->
                <GtIndexChip
                  v-if="reportAccountChip(row)"
                  :value="reportAccountChip(row) as string"
                  :context-project-id="projectId"
                  context="经 ACNR TB 域解析跳转到试算表科目"
                />
                <span v-else style="white-space:nowrap">{{ row.row_code }}</span>
              </template>
            </el-table-column>
            <el-table-column prop="row_name" label="项目" min-width="300">
              <template #default="{ row }">
                <span style="white-space:nowrap" :style="{ paddingLeft: (row.indent_level || 0) * 14 + 'px', fontWeight: row.is_total_row ? 700 : 400 }">{{ row.row_name }}</span>
              </template>
            </el-table-column>
            <el-table-column :label="reportColumnLabels.current" min-width="130" align="right">
              <template #default="{ row, $index }">
                <CommentTooltip :comment="consolComments.getComment(`consol_report_${consolReportType}`, $index, 2)">
                <span style="white-space:nowrap">{{ fmtAmt(row.current_period_amount) }}</span>
                </CommentTooltip>
              </template>
            </el-table-column>
            <el-table-column :label="reportColumnLabels.prior" min-width="130" align="right">
              <template #default="{ row, $index }">
                <!-- 上期留空写明原因（R8.1）：整表留空的原因在表上方说明一次，这里只标逐行原因 -->
                <el-tooltip v-if="row.prior_period_amount == null && row.prior_blank_reason && row.formula_used && !priorBlankBanner"
                  :content="row.prior_blank_reason" placement="top">
                  <span class="gt-consol-prior-blank" :data-testid="`consol-prior-blank-${row.row_code}`">留空</span>
                </el-tooltip>
                <CommentTooltip v-else :comment="consolComments.getComment(`consol_report_${consolReportType}`, $index, 3)">
                <span style="white-space:nowrap">{{ fmtAmt(row.prior_period_amount) }}</span>
                </CommentTooltip>
              </template>
            </el-table-column>
          </el-table>
          <el-empty v-else-if="!consolReportLoading && !consolReportError" description="当前报表暂无数据" />
        </div>
      </el-tab-pane>

      <!-- Tab 6: 合并附注 -->
      <el-tab-pane label="合并附注" name="consol_note">
        <el-alert v-if="consolNoteTreeError" type="error" :closable="false" show-icon
          :title="consolNoteTreeError" description="已保留上次成功读取的附注目录。"
          style="margin-bottom:8px" data-testid="consol-note-tree-error" />
        <!-- 数据节点：显示该企业单体项目的附注（目录 + 表格只读，按单体模板表头，R6）；合并附注组件保持挂载、不改保存目标 -->
        <ConsolEntityStandalonePanel
          v-if="currentStandalone"
          mode="note"
          :entity="currentStandalone"
          :year="effectiveConsolYear()" :target="standaloneNoteTarget"
          @enter-project="onEnterProject(currentNode, { noteSection: $event })"
        />
        <!-- v-show 放在包裹元素上：ConsolNoteTab 有多个根节点（弹窗），组件上的 v-show 不生效（浏览器实测两块同时显示） -->
        <div v-show="!currentStandalone" class="gt-consol-note-host">
          <ConsolNoteTab
            v-if="consolYear != null"
            ref="consolNoteTabRef"
            :project-id="projectId"
            :year="consolYear"
            :standard="consolNoteTemplateType"
            :current-entity="noteEntity"
            :group-tree="groupTree"
            :consol-note-tree="consolNoteTree"
            :readonly-reason="workspaceReadonlyReason"
            @revert-standard="consolNoteTemplateType = $event"
            @restore-note-context="restoreNoteContext"
            @open-standalone-notes="standaloneNotePickerRef?.open($event)"
          />
          <ConsolStandaloneNotePicker ref="standaloneNotePickerRef" :note-tree="consolNoteTree" :year="effectiveConsolYear()"
            :root="currentNode?.kind === 'aggregate' ? currentNode : (groupTree[0] ?? null)" />
        </div>
      </el-tab-pane>

      <!-- Tab 7: 签字锁定（批 7 任务 7.4：快照列表 / 完整性 / 对比 / 下载 + 签字锁定）-->
      <el-tab-pane label="签字锁定" name="consol_snapshot">
        <div class="gt-tab-content">
          <ConsolSnapshotPanel
            ref="consolSnapshotPanelRef"
            :project-id="projectId"
            :year="effectiveConsolYear()"
            :readonly-reason="workspaceReadonlyReason"
            data-testid="consol-snapshot-tab"
            @locked="onSnapshotLocked"
            @created="onSnapshotCreated"
          />
        </div>
      </el-tab-pane>
    </el-tabs>
    </div><!-- .gt-consol-content -->


    <!-- 单元格汇总穿透查看弹窗 -->
    <el-dialog v-model="showCellDrillDown" :title="drillDownTitle" width="80%" top="4vh" append-to-body destroy-on-close>
      <div style="display:flex;gap:10px;margin-bottom:10px;align-items:center">
        <el-tag type="info" size="small">{{ drillDownCell.itemName }}</el-tag>
        <el-tag size="small">{{ drillDownCell.colName }}</el-tag>
        <span style="font-size: var(--gt-font-size-sm);font-weight:700;color: var(--gt-color-primary)">合计：{{ fmtAmt(drillDownCell.totalValue) }}</span>
        <span style="flex:1" />
        <el-switch v-model="drillDownTransposed" active-text="转置" size="small" style="margin-right:6px" />
        <el-radio-group v-model="drillDownLevel" size="small">
          <el-radio-button value="direct">直接下级</el-radio-button>
          <el-radio-button value="leaf">末级明细</el-radio-button>
        </el-radio-group>
        <el-tooltip content="复制表格到剪贴板" placement="bottom">
          <el-button size="small" @click="copyDrillDownTable">📋 复制</el-button>
        </el-tooltip>
        <el-button size="small" @click="exportDrillDown">📤 导出</el-button>
        <!-- consolBreakdown drill：经 ACNR TB 域解析取 jump_route 后跳转到试算表科目（Req 20.1）；miss 时不显示 -->
        <el-tooltip v-if="drillDownJumpRoute" content="经 ACNR TB 域跳转到该科目试算表" placement="bottom">
          <el-button size="small" type="primary" @click="onConsolBreakdownJump">🔗 跳转科目</el-button>
        </el-tooltip>
      </div>

      <el-alert
        v-if="drillDownTarget?.period === 'prior'"
        type="info"
        :closable="false"
        show-icon
        title="上期数取自上年合并报表，不按当前企业树穿透"
        style="margin-bottom:10px"
      />

      <!-- 正常视图 -->
      <template v-if="!drillDownTransposed">
        <!-- 直接下级汇总 -->
        <el-table v-if="drillDownLevel === 'direct'" ref="drillDownTableRef" :data="drillDownDirectRows" border size="small" max-height="55vh" style="width:100%"
          show-summary :summary-method="drillDownSummary"
          :header-cell-style="{ background: '#f0edf5', fontSize: '12px' }"
          :cell-style="{ padding: '2px 8px', fontSize: '12px' }">
          <el-table-column type="index" label="序号" width="50" align="center" />
          <el-table-column prop="company_name" label="企业名称" min-width="200" />
          <el-table-column prop="company_code" label="企业代码" width="180" />
          <el-table-column prop="amount" label="金额" width="150" align="right">
            <template #default="{ row }">
              <GtAmountCell :value="row.amount" />
            </template>
          </el-table-column>
          <el-table-column prop="ratio" label="占比" width="90" align="right">
            <template #default="{ row }">{{ row.ratio }}%</template>
          </el-table-column>
          <el-table-column prop="source" label="数据来源" width="120" />
        </el-table>

        <!-- 末级明细 -->
        <el-table v-else ref="drillDownTableRef" :data="drillDownLeafRows" border size="small" max-height="55vh" style="width:100%"
          show-summary :summary-method="drillDownSummary"
          :header-cell-style="{ background: '#f0edf5', fontSize: '12px' }"
          :cell-style="{ padding: '2px 8px', fontSize: '12px' }">
          <el-table-column type="index" label="序号" width="50" align="center" />
          <el-table-column prop="company_name" label="末级企业" min-width="200" />
          <el-table-column prop="company_code" label="企业代码" width="180" />
          <el-table-column prop="parent_name" label="上级单位" width="160" />
          <el-table-column prop="amount" label="金额" width="150" align="right">
            <template #default="{ row }">
              <GtAmountCell :value="row.amount" />
            </template>
          </el-table-column>
          <el-table-column prop="ratio" label="占比" width="90" align="right">
            <template #default="{ row }">{{ row.ratio }}%</template>
          </el-table-column>
        </el-table>
      </template>

      <!-- 转置视图：列变行 — el-table -->
      <template v-else>
        <el-table :data="drillDownTransposedRows" border size="small" max-height="55vh" style="width:100%"
          :header-cell-style="{ background: '#f0edf5', fontSize: '12px', whiteSpace: 'nowrap' }"
          :cell-style="{ padding: '2px 8px', fontSize: '12px' }">
          <el-table-column prop="field" label="字段" fixed="left" min-width="120" />
          <el-table-column v-for="(row, ri) in currentDrillDownRows" :key="ri" :label="row.company_name" min-width="120" align="right">
            <template #default="{ row: transRow }">
              <span :style="{ color: transRow.field === '金额' && Number(transRow['col_' + ri]) < 0 ? '#f56c6c' : '' }">
                {{ transRow['col_' + ri] }}
              </span>
            </template>
          </el-table-column>
          <el-table-column label="合计" min-width="120" align="right">
            <template #default="{ row: transRow }">
              <span :style="{ fontWeight: transRow.field === '金额' ? '700' : '600' }">{{ transRow.total }}</span>
            </template>
          </el-table-column>
        </el-table>
      </template>

      <el-empty v-if="!drillDownDirectRows.length && !drillDownLoading && drillDownTarget?.period !== 'prior'" description="当前金额暂无企业树构成" />
    </el-dialog>

    <!-- 右键菜单（统一组件） -->
    <CellContextMenu
      :visible="consolCtx.contextMenu.visible"
      :x="consolCtx.contextMenu.x"
      :y="consolCtx.contextMenu.y"
      :item-name="consolCtx.contextMenu.itemName"
      :value="consolCtx.selectedCells.value.length === 1 ? consolCtx.selectedCells.value[0]?.value : undefined"
      :multi-count="consolCtx.selectedCells.value.length"
      @copy="onConsolCtxCopy"
      @formula="onConsolCtxFormula"
      @trust-score="onConsolCtxTrustScore"
      @sum="onConsolCtxSum"
      @compare="onConsolCtxCompare"
    >
      <div class="gt-ucell-ctx-item" @click="onConsolCtxDrillDown"><span class="gt-ucell-ctx-icon">📊</span> 汇总穿透</div>
      <div class="gt-ucell-ctx-item" @click="onConsolCtxCellTrace"><span class="gt-ucell-ctx-icon">🔍</span> 数字溯源</div>
      <div v-for="a in CONSOL_CELL_ACTIONS" :key="a.kind" class="gt-ucell-ctx-item" :data-testid="`consol-ctx-${a.kind}`"
        @click="onConsolCellAction(a.kind)"><span class="gt-ucell-ctx-icon">{{ a.icon }}</span> {{ a.label }}</div>
    </CellContextMenu>
    <ConsolRowDrillDialog ref="consolRowDrillRef" :project-id="projectId" :year="effectiveConsolYear()"
      @enter-project="onTrialEnterProject" @open-standalone="onOpenStandaloneReport" />
    <CellFormulaDetail :visible="consolFormula.visible" module="REPORT" :wp-code="consolFormula.code" sheet-name=""
      :label="consolFormula.label" @update:visible="(v: boolean) => consolFormula.visible = v" @navigate="onConsolCellDetailNavigate" />

    <!-- 选中区域状态栏 -->
    <SelectionBar :stats="consolCtx.selectionStats()" />
    <!-- 右键「数字信任度」（与单体试算 / 报表同一面板） -->
    <TrustScorePanel ref="consolTrustPanelRef" :project-id="projectId" />

    <!-- 数字溯源弹窗（lineage endpoint） -->
    <el-dialog v-model="consolTraceDialogVisible" title="🔍 数字溯源" width="700px" append-to-body destroy-on-close>
      <div v-loading="consolTraceLoading" style="min-height:120px">
        <template v-if="consolTraceResult">
          <div v-if="consolTraceResult.upstream.length || consolTraceResult.downstream.length">
            <h4 style="margin:0 0 8px">上游来源</h4>
            <el-table v-if="consolTraceResult.upstream.length" :data="consolTraceResult.upstream" size="small" border stripe max-height="200">
              <el-table-column prop="wp_code" label="底稿编码" width="120" />
              <el-table-column prop="label" label="描述" min-width="200" />
              <el-table-column label="操作" width="80">
                <template #default="{ row }">
                  <el-button v-if="row.wp_code" size="small" link type="primary" @click="onConsolTraceLocate(row)">定位</el-button>
                </template>
              </el-table-column>
            </el-table>
            <el-empty v-else description="无上游来源" :image-size="40" />
            <h4 style="margin:16px 0 8px">下游引用</h4>
            <el-table v-if="consolTraceResult.downstream.length" :data="consolTraceResult.downstream" size="small" border stripe max-height="200">
              <el-table-column prop="wp_code" label="底稿编码" width="120" />
              <el-table-column prop="label" label="描述" min-width="200" />
              <el-table-column label="操作" width="80">
                <template #default="{ row }">
                  <el-button v-if="row.wp_code" size="small" link type="primary" @click="onConsolTraceLocate(row)">定位</el-button>
                </template>
              </el-table-column>
            </el-table>
            <el-empty v-else description="无下游引用" :image-size="40" />
          </div>
          <el-empty v-else description="该数字暂无溯源信息" :image-size="60" />
        </template>
      </div>
    </el-dialog>

    <!-- 差额分录面板（需求 9.3）：点击企业树的合并差额 / 母分差额节点打开 -->
    <ConsolElimNodePanel
      v-model="elimPanelVisible"
      :project-id="projectId"
      :year="effectiveConsolYear()"
      :node="elimPanelNode"
      :tree="groupTree[0] || null"
      @changed="onElimChanged"
    />

    <!-- 企业树版本（spec consol-autotree-linkage-closure R1：推送时自动记录，可手动记录为新版本） -->
    <ConsolScopeConfigDialog
      v-model="showScopeConfirmDialog"
      :project-id="projectId"
      @recorded="onScopeConfirmed"
    />
    <ConsolWorkspaceGuardDialog
      :state="workspaceGuard.state"
      @decide="workspaceGuard.decide"
    />
    <ConsolTreeConflictDialog
      v-model="treeConflictDialogVisible"
      :diagnostics="treeConflictDialogDiagnostics"
      @acknowledged="acknowledgeTreeConflicts"
    />

  </div>
</template>

<script setup lang="ts">
import { copyText } from '@/utils/clipboard'
import { ref, reactive, computed, nextTick, onMounted, onUnmounted, watch } from 'vue'
import { useRoute, useRouter, onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { ElMessage, ElNotification } from 'element-plus'
import { MISSING_AUDIT_YEAR_MESSAGE } from '@/composables/useProjectAuditYear'
import { exportMultiSheetData } from '@/composables/useExcelIO'
import {
  getConsolPushStatus,
  getWorksheetTree,
  pushConsolidation,
  createConsolArtifact,
  consolArtifactDownloadUrl,
  type ConsolMode,
  type ConsolPushStatus,
  type ConsolReportMode,
  type ConsolTreeDiagnostic,
  type ConsolTreeNode,
  type CurrentConsolEntity,
  type ConsolTrialColumnKey,
} from '@/services/consolidationApi'
import { api } from '@/services/apiProxy'
import type { PlatformJobSnapshot } from '@/services/platformJobs'
import { newUuid } from '@/utils/uuid'
import { openWorkpaperCell } from '@/services/openWorkpaperCell'
import { projects as P_proj, reportConfig as P_rc, consolidation as P_consol } from '@/services/apiPaths'
import { subscribeProjectEvent, type ProjectEventSubscription } from '@/services/sse/projectEventStream'
import ConsolWorksheetTabs from '@/components/consolidation/worksheets/ConsolWorksheetTabs.vue'
import ConsolNoteTab from '@/components/consolidation/ConsolNoteTab.vue'
import { reaggregateSummary } from '@/components/consolidation/composables/consolNoteView'
import ConsolScopeConfigDialog from '@/components/wizard/ConsolScopeConfigDialog.vue'
import ConsolTrialBalanceTab from '@/components/consolidation/ConsolTrialBalanceTab.vue'
import ConsolReportBreakdownView from '@/components/consolidation/ConsolReportBreakdownView.vue'
import ConsolReadinessBar from '@/components/consolidation/ConsolReadinessBar.vue'
import ConsolSnapshotPanel from '@/components/consolidation/ConsolSnapshotPanel.vue'
import PlatformJobProgress from '@/components/common/PlatformJobProgress.vue'
import OrgNode from '@/components/consolidation/OrgNode.vue'
import ConsolElimNodePanel from '@/components/consolidation/ConsolElimNodePanel.vue'
import ConsolNodeContextBar from '@/components/consolidation/ConsolNodeContextBar.vue'
import ConsolEntityStandalonePanel from '@/components/consolidation/ConsolEntityStandalonePanel.vue'
import {
  buildNameIndex,
  canEnterProject,
  countNodes,
  currentConsolEntityForNode,
  findNodeByKey,
  flagTags,
  isElimNode,
  maxDepth,
  modeLabel,
  nodeLabel,
  roleLabel,
  sortDiagnostics,
  standaloneEntityOf,
  viaLabel,
} from '@/components/consolidation/composables/consolTreeView'
import { findStandaloneNoteTarget, standaloneNoteRoute } from '@/components/consolidation/composables/consolEntityView'
import {
  conflictSignature,
  confirmPushDespiteConflicts,
  rememberConflictSignature,
  shouldShowTreeConflicts,
  treeConflicts,
} from '@/components/consolidation/composables/consolTreeConflicts'
import { relationLabel } from '@/utils/groupRelation'
import ConsolWorkspaceGuardDialog from '@/components/consolidation/ConsolWorkspaceGuardDialog.vue'
import ConsolTreeConflictDialog from '@/components/consolidation/ConsolTreeConflictDialog.vue'
import { provideConsolWorkspaceGuard } from '@/components/consolidation/composables/useConsolWorkspaceGuard'
import { useConsolWorkspaceAccess } from '@/components/consolidation/composables/useConsolWorkspaceAccess'
import { useCellSelection } from '@/composables/useCellSelection'
import CellContextMenu from '@/components/common/CellContextMenu.vue'
import CellFormulaDetail from '@/components/CellFormulaDetail.vue'
import ConsolRowDrillDialog from '@/components/consolidation/ConsolRowDrillDialog.vue'
import ConsolStandaloneNotePicker from '@/components/consolidation/ConsolStandaloneNotePicker.vue'
import { useConsolCellActions, type ConsolCellAction } from '@/components/consolidation/composables/useConsolCellActions'
import { navigateCellDetailUri } from '@/views/composables/cellDetailNavigate'
import TrustScorePanel from '@/components/trust/TrustScorePanel.vue'
import CommentTooltip from '@/components/common/CommentTooltip.vue'
import SelectionBar from '@/components/common/SelectionBar.vue'
import TableSearchBar from '@/components/common/TableSearchBar.vue'
import { useCellComments } from '@/composables/useCellComments'
import { useTableSearch } from '@/composables/useTableSearch'
import { useDisplayPrefsStore } from '@/stores/displayPrefs'
import { eventBus } from '@/utils/eventBus'
import type { ConsolTreeSelectPayload, ConsolCatalogSelectPayload, ConsolRefreshEntityPayload } from '@/utils/eventBus'
import GtPageHeader from '@/components/common/GtPageHeader.vue'
import GtInfoBar from '@/components/common/GtInfoBar.vue'
import GtToolbar from '@/components/common/GtToolbar.vue'
import GtAmountCell from '@/components/common/GtAmountCell.vue'
import GtIndexChip from '@/components/workpaper/GtIndexChip.vue'
import { useConsolReportAddress } from '@/components/consolidation/composables/useConsolReportAddress'
import { useConsolContentLoaders } from '@/components/consolidation/composables/useConsolContentLoaders'
import { isPublishableReportNode, useConsolPublishedNode } from '@/components/consolidation/composables/useConsolPublishedNode'
import { createConsolRequestGuard, isAborted } from '@/components/consolidation/composables/consolRequestGuard'
import { resolveRefreshedConsolNode } from '@/components/consolidation/composables/consolNodeRefresh'
import {
  consolDrillTargetKey,
  createReportConsolDrillTarget,
  createTbConsolDrillTarget,
  isConsolDrillTargetCurrent,
  type ConsolDrillTarget,
  type ConsolDrillTargetContext,
} from '@/components/consolidation/composables/consolDrillTarget'
import ReportEquityTable from '@/components/report/ReportEquityTable.vue'
import { useReportColumns } from '@/views/composables/useReportColumns'
import { handleApiError } from '@/utils/errorHandler'
import { downloadFile, isRequestCancelled } from '@/utils/http'
import RefreshReceipt from '@/components/common/RefreshReceipt.vue'
import { useNavigationStack } from '@/composables/useNavigationStack'
import { useProjectEvents } from '@/composables/useProjectEvents'
import {
  CONSOL_PUSH_EVENTS,
  isCurrentConsolPushEvent,
  isNotesOnlyPush,
  nextPushFailureMessage,
  pushDoneFeedback,
  pushFailedFeedback,
  type ConsolPushEventPayload,
} from '@/components/consolidation/composables/consolPushEvents'

const route = useRoute()
const router = useRouter()
const { push: navPush } = useNavigationStack()
const projectId = computed(() => route.params.projectId as string)
// 自动建树 5.3：项目级事件流（含 CONSOL_SCOPE_CHANGED）
const consolEvents = useProjectEvents(projectId)
const year = computed<number | null>(() => {
  const value = Number(route.query.year)
  return Number.isFinite(value) && value > 0 ? value : null
})
const workspaceGuard = provideConsolWorkspaceGuard()
const workspaceAccess = useConsolWorkspaceAccess(projectId)
const workspaceReadonlyReason = workspaceAccess.readonlyReason

// 批 7 任务 7.4：签字锁定 Tab（快照面板）与 readiness 栏引用
const consolReadinessBarRef = ref<InstanceType<typeof ConsolReadinessBar> | null>(null)
const consolSnapshotPanelRef = ref<InstanceType<typeof ConsolSnapshotPanel> | null>(null)

/** 签字锁定成功：刷新项目锁状态（工作区立即转只读）+ 重算 readiness 栏 */
function onSnapshotLocked() {
  void workspaceAccess.refreshLockStatus()
  eventBus.emit('consol-lock:detected' as any)
  consolReadinessBarRef.value?.load()
}

/** 创建任意快照后（含诊断）：readiness 的 lifecycle 域可能变化，刷新 readiness 栏 */
function onSnapshotCreated() {
  consolReadinessBarRef.value?.load()
}

function openProjectSettings() {
  router.push(`/projects/${projectId.value}/settings`)
}

async function beforeConsolTabLeave(next: string | number, current: string | number): Promise<boolean> {
  if (next === current) return true
  return workspaceGuard.confirmTransition('切换合并功能前，请处理未保存修改。')
}

function onConsolBeforeUnload(event: BeforeUnloadEvent) {
  if (!workspaceGuard.hasDirty.value && !workspaceGuard.hasPendingSave.value) return
  event.preventDefault()
  event.returnValue = ''
}

onBeforeRouteLeave(() => workspaceGuard.confirmTransition('离开集团合并工作台前，请处理未保存修改。'))
onBeforeRouteUpdate(() => workspaceGuard.confirmTransition('切换项目或年度前，请处理未保存修改。'))

// ─── 批注与复核持久化（合并报表/试算表共用） ─────────────────────────────────
const consolComments = useCellComments(() => projectId.value, effectiveConsolYear, 'consol_report')

const activeTab = ref('worksheets')

// 企业树版本弹窗（原「合并范围确认」：V206 起计算不需要确认，手动记录为新版本后刷新树与中栏版本标签）
const showScopeConfirmDialog = ref(false)
function openScopeDialog() { showScopeConfirmDialog.value = true }
function onScopeConfirmed() {
  refreshGroupTree()
  notifyTreeChanged()
}
const projectInfoLoaded = ref(false)
const groupTreeLoaded = ref(false)
const worksheetContextReady = computed(() => (
  projectInfoLoaded.value
  && groupTreeLoaded.value
  && Boolean(projectId.value && effectiveConsolYear())
))
const worksheetContextKey = computed(() => `${projectId.value}:${effectiveConsolYear()}`)
const consolWorksheetTabsRef = ref<InstanceType<typeof ConsolWorksheetTabs> | null>(null)
const consolNoteTabRef = ref<InstanceType<typeof ConsolNoteTab> | null>(null)
const consolTbTabRef = ref<InstanceType<typeof ConsolTrialBalanceTab> | null>(null)

// ─── F5 合并页 stale 实时感知（需求 7 / ADR-CONSOL-304）────────────────────────
const consolStale = ref(false)

// ─── 合并推送状态与 raw SSE（spec consol-elimination-single-source-push 任务 14）────────
const consolPushStatus = ref<ConsolPushStatus | null>(null)
const consolPushQueuing = ref(false)
const consolPushFailure = ref('')
let consolPushSubs: ProjectEventSubscription[] = []
let pushStatusSequence = 0

/** 合并口径年度：企业树年度 → 信息栏年度 → 路由 / 项目年度；都没有为 null（不按今年兜底） */
function effectiveConsolYear(): number | null {
  return treeYear.value ?? projectInfo.year ?? year.value
}
/** 模板用：函数调用结果在模板里收窄不了，v-if 判非空后再传给只收 number 的子组件 */
const consolYear = computed<number | null>(() => effectiveConsolYear())

async function loadConsolPushStatus() {
  const requestedProjectId = projectId.value
  const requestedYear = effectiveConsolYear()
  const sequence = ++pushStatusSequence
  if (!requestedProjectId || !requestedYear) return
  try {
    const status = await getConsolPushStatus(requestedProjectId, requestedYear)
    if (
      sequence !== pushStatusSequence
      || requestedProjectId !== projectId.value
      || requestedYear !== effectiveConsolYear()
    ) return
    consolPushStatus.value = status
    consolPushFailure.value = nextPushFailureMessage(status, consolPushFailure.value)
  } catch {
    if (sequence === pushStatusSequence) consolPushStatus.value = null
  }
}

async function queueConsolPush() {
  if (consolPushQueuing.value) return
  if (!(await workspaceGuard.confirmTransition('推送合并结果前，请先处理未保存修改。'))) return
  const pushYear = effectiveConsolYear()
  if (pushYear == null) { ElMessage.warning(MISSING_AUDIT_YEAR_MESSAGE); return }
  if (!(await confirmPushDespiteConflicts(projectId.value))) return
  consolPushQueuing.value = true
  try {
    const ack = await pushConsolidation(projectId.value, pushYear, 'manual')
    if (ack.queued) ElMessage.success(ack.message || '已开始推送，完成后自动刷新')
    else ElMessage.info(ack.message || '已有推送在排队，本次请求已并入')
    // 不能提前清过期：等 pushed 后查权威 push-status，确认 stale 已归零再清
  } finally {
    consolPushQueuing.value = false
  }
}

async function refreshCurrentAfterConsolPush(
  options: {
    treeAlreadyLoaded?: boolean
    noteSection?: NoteSectionSelection
    navigationEpoch?: number
  } = {},
) {
  if (activeTab.value === 'worksheets') await consolWorksheetTabsRef.value?.reload()
  else if (activeTab.value === 'structure') {
    if (!options.treeAlreadyLoaded) await refreshGroupTree()
  }
  else if (activeTab.value === 'consol_tb') loadConsolTb()
  else if (activeTab.value === 'consol_report') await reloadConsolReportView(true)
  else if (activeTab.value === 'consol_note') {
    await loadConsolNoteTree(true)
    await nextTick()
    if (
      options.noteSection?.section_id
      && options.navigationEpoch === userNavigationEpoch
    ) {
      await consolNoteTabRef.value?.onNoteNodeClick?.(options.noteSection)
    }
  }
}

async function onConsolPushEvent(raw: unknown, eventName: string) {
  if (!raw || typeof raw !== 'object') return
  const payload = raw as ConsolPushEventPayload
  const eventYear = effectiveConsolYear()
  if (eventYear == null || !isCurrentConsolPushEvent(payload, projectId.value, eventYear)) return
  const eventContext = { projectId: String(projectId.value), year: eventYear }
  if (eventName === CONSOL_PUSH_EVENTS.stale) {
    // 子企业审定数变了：后端已把正式报表运行标过期。原先只重读推送状态，开着的页面仍显示缓存的「正式结果」
    contentLoaders.clearReports()
    consolReadinessBarRef.value?.load?.()
    await loadConsolPushStatus()
    if (activeTab.value === 'consol_report') await reloadConsolReportView(true)
    return
  }
  if (eventName === CONSOL_PUSH_EVENTS.failed) {
    const feedback = pushFailedFeedback(payload) // 仅附注刷新失败只发通知，横幅只表示完整推送失败
    if (!isNotesOnlyPush(payload)) consolPushFailure.value = feedback.message
    ElNotification({ ...feedback, type: 'error', duration: 8000 })
    await loadConsolPushStatus()
    return
  }
  if (eventName !== CONSOL_PUSH_EVENTS.pushed) return
  notifyTreeChanged() // 推送已记录企业树版本：中栏版本标签与结构变化提示随之更新
  let noteSection: NoteSectionSelection = null
  const navigationEpoch = userNavigationEpoch
  const treeLoaded = await loadGroupTree({
    beforeNodeCommit: () => { noteSection = captureCurrentNoteSection() },
  })
  if (!isRefreshScopeCurrent(eventContext)) return
  if (!treeLoaded) {
    await loadConsolPushStatus()
    ElMessage.warning('合并推送已完成，但企业树或当前视图未刷新；请处理未保存修改后手动重试')
    return
  }
  await Promise.all([
    loadConsolPushStatus(),
    refreshCurrentAfterConsolPush({ treeAlreadyLoaded: true, noteSection, navigationEpoch }),
  ])
  if (!isRefreshScopeCurrent(eventContext)) return
  const done = pushDoneFeedback(payload)
  if (done.partial) ElMessage.warning(done.message)
  else ElMessage.success(done.message)
}

function stopConsolPushEvents() {
  for (const sub of consolPushSubs) sub.close()
  consolPushSubs = []
}

async function recoverConsolPushAfterReconnect() {
  const reconnectYear = effectiveConsolYear()
  if (!reconnectYear) return
  const context = { projectId: String(projectId.value), year: reconnectYear }
  // 先提交 fresh 企业树，再按 fresh nodeKey 校准当前内容，避免树提交取消并行请求。
  let noteSection: NoteSectionSelection = null
  const navigationEpoch = userNavigationEpoch
  const treeLoaded = await loadGroupTree({
    beforeNodeCommit: () => { noteSection = captureCurrentNoteSection() },
  })
  if (!isRefreshScopeCurrent(context)) return
  await Promise.allSettled([
    loadConsolPushStatus(),
    treeLoaded
      ? refreshCurrentAfterConsolPush({ treeAlreadyLoaded: true, noteSection, navigationEpoch })
      : Promise.resolve(),
  ])
}

function bindConsolPushEvents() {
  stopConsolPushEvents()
  for (const eventName of Object.values(CONSOL_PUSH_EVENTS)) {
    consolPushSubs.push(subscribeProjectEvent(
      projectId.value,
      eventName,
      onConsolPushEvent,
      { onReconnect: recoverConsolPushAfterReconnect },
    ))
  }
}

// ─── F3 一键刷新全部 + 重新汇总附注（需求 9 / Phase 2 A5 + V2 接线）──────────────
import {
  useConsolRefreshTracking,
  type RefreshContext,
  type RefreshPartStatus,
} from '@/components/consolidation/composables/useConsolRefreshTracking'
import { roundCents } from '@/utils/decimal'

const refreshAllLoading = ref(false)
let refreshSubmitSequence = 0
const reaggregateLoading = ref(false)
let reaggregateSubmitSequence = 0
const reaggregateJobId = ref('')
const reaggregateContext = ref<RefreshContext | null>(null)
const reaggregateJobProjectId = computed(() => reaggregateContext.value?.projectId || projectId.value)

const refreshTracking = useConsolRefreshTracking({
  reloadReportView: () => reloadConsolReportView(),
  loadGroupTree: () => loadGroupTree(),
  isContextCurrent: (ctx) => isRefreshScopeCurrent(ctx),
  onSettled: () => { refreshAllLoading.value = false },
  reloadNoteForRefresh: (ctx) => reloadNoteForRefresh(ctx),
  captureRefreshContext: () => captureRefreshContext(),
  getActiveTab: () => activeTab.value,
})
const { state: refreshState, progress: refreshProgress, receipt: refreshReceipt } = refreshTracking

/**
 * 一键级联刷新全部（需求 9 / Phase 2 A5）。
 * POST refresh-all 入队后台 worker 返回 job_id；进度经既有 events/stream SSE
 * 推送（consol.refresh.progress/completed/error），SSE 不可用时轮询 refresh-status 兜底（EH6）。
 */
async function onRefreshAll() {
  if (refreshAllLoading.value) return
  if (!(await workspaceGuard.confirmTransition('更新合并结果前，请先处理未保存修改。'))) return
  if (!projectId.value) {
    refreshAllLoading.value = false
    refreshProgress.visible = false
    return
  }
  // 冻结刷新上下文：完成回调只向该快照提交（设计 §六 / 需求 6.1）；年度未就绪不发起
  const context = captureRefreshContext()
  if (!context) {
    refreshAllLoading.value = false
    refreshProgress.visible = false
    ElMessage.warning(MISSING_AUDIT_YEAR_MESSAGE)
    return
  }
  const submitSequence = ++refreshSubmitSequence
  refreshAllLoading.value = true
  refreshProgress.visible = true
  refreshProgress.step = '正在提交'
  refreshProgress.current = 0
  refreshProgress.total = 0
  refreshProgress.node = ''
  let trackingStarted = false
  try {
    const res: any = await api.post(P_consol.refreshAll(context.projectId, context.year))
    if (submitSequence !== refreshSubmitSequence || !isRefreshScopeCurrent(context)) return
    const jobId = res?.job_id || ''
    const resPid = String(res?.project_id || '')
    const resYear = Number(res?.year || 0)
    // 校验后端返回的项目/年度与冻结上下文一致
    if (!jobId || (resPid && resPid !== context.projectId) || (resYear && resYear !== context.year)) {
      refreshAllLoading.value = false
      refreshProgress.visible = false
      refreshState.tree = 'failed'
      refreshState.treeReason = '刷新任务返回异常'
      refreshState.note = 'failed'
      refreshState.noteReason = '刷新任务返回异常'
      ElMessage.error('一键刷新返回数据异常，请重试')
      return
    }
    ElMessage.success(res.status === 'running' ? '正在更新合并结果（通常需要数分钟，完成后显示回执）…' : '已提交合并全量刷新任务（通常需要数分钟，可在后台执行）')
    refreshTracking.start(jobId, context, res.status)
    trackingStarted = true
  } catch (e) {
    if (submitSequence !== refreshSubmitSequence || !isRefreshScopeCurrent(context)) return
    refreshAllLoading.value = false
    refreshProgress.visible = false
    refreshState.tree = 'failed'
    refreshState.treeReason = '请求失败'
    refreshState.note = 'failed'
    refreshState.noteReason = '请求失败'
    handleApiError(e, '一键刷新全部')
  } finally {
    if (
      !trackingStarted
      && submitSequence === refreshSubmitSequence
      && !isRefreshScopeCurrent(context)
    ) {
      refreshAllLoading.value = false
      refreshProgress.visible = false
    }
  }
}

/**
 * 重新汇总合并附注（需求 9 / V2 接线 / 需求 6.5）。
 * POST notes/reaggregate 消费子公司单体附注重新汇总；成功后重读当前章节，
 * 只有当前章节持久化 GET 返回 done 才清除 consolStale。
 */
async function onReaggregateNotes() {
  if (reaggregateLoading.value || reaggregateJobId.value) return
  if (!(await workspaceGuard.confirmTransition('重新汇总附注前，请先处理未保存修改。'))) return
  const context = captureRefreshContext()
  if (!context) { ElMessage.warning(MISSING_AUDIT_YEAR_MESSAGE); return }
  const submitSequence = ++reaggregateSubmitSequence
  reaggregateLoading.value = true
  try {
    const body: Record<string, unknown> = {
      section_ids: context.sectionId ? [context.sectionId] : [],
      node_key: context.nodeKey || null,
      standard: consolNoteTemplateType.value,
      template_type: consolNoteTemplateType.value,
      operation_id: newUuid(),
    }
    const res: any = await api.post(P_consol.notes.reaggregateAsync(context.projectId, context.year), body)
    if (submitSequence !== reaggregateSubmitSequence || !isRefreshScopeCurrent(context)) return
    if (!res?.accepted || !res?.job_id) throw new Error('重新汇总任务未返回 job_id')
    reaggregateContext.value = context
    reaggregateJobId.value = String(res.job_id)
    ElMessage.info('附注重新汇总已提交，正在后台执行')
  } catch (e) {
    if (submitSequence === reaggregateSubmitSequence && isRefreshScopeCurrent(context)) {
      handleApiError(e, '重新汇总附注')
    }
  } finally {
    if (submitSequence === reaggregateSubmitSequence) reaggregateLoading.value = false
  }
}

function onReaggregateJobId(jobId: string): void {
  if (reaggregateContext.value && isRefreshScopeCurrent(reaggregateContext.value)) {
    reaggregateJobId.value = jobId
  }
}

async function onReaggregateCompleted(job: PlatformJobSnapshot): Promise<void> {
  const context = reaggregateContext.value
  const result: any = job.result_ref?.result ?? {}
  reaggregateJobId.value = ''
  reaggregateContext.value = null
  if (!context || !isRefreshScopeCurrent(context)) return
  const summary = reaggregateSummary(result)
  ElMessage[summary.ok && !summary.warn ? 'success' : 'warning'](summary.text)
  activeTab.value = 'consol_note'
  await loadConsolNoteTree(true)
  const noteResult = await reloadNoteForRefresh(context)
  if (summary.ok) {
    if (noteResult?.status === 'done') {
      consolStale.value = false
    } else {
      const reason = noteResult?.reason || '附注章节重读未完成'
      ElMessage.warning(`重新汇总完成，但章节重读${noteResult?.status === 'failed' ? '失败' : '跳过'}：${reason}`)
    }
  } else if (noteResult?.status === 'failed') {
    ElMessage.warning(`重新汇总未完全完成，章节重读失败：${noteResult.reason || '未知原因'}`)
  }
}

function onReaggregateFailed(job: PlatformJobSnapshot): void {
  const context = reaggregateContext.value
  reaggregateJobId.value = ''
  reaggregateContext.value = null
  if (!context || !isRefreshScopeCurrent(context)) return
  ElMessage.error(job.error_message || '附注重新汇总失败，请重试')
}

// ─── 合并方式与企业树诊断（consol-tree-three-code-autobuild 需求 4.4 / 9.4）────────────
// 不再手工切换：按下级企业的与上级关系自动识别（项目配置接口写 consolidation_type 已返回 400）。
// 识别结果与诊断都取企业树接口；取数失败时显示「自动识别」。
const treeMode = ref<ConsolMode | null>(null)
const treeModeLabel = ref<string | null>(null)
const treeYear = ref<number | null>(null)
const treeMessage = ref('')
const treeDiagnostics = ref<ConsolTreeDiagnostic[]>([])
const diagnosticsDismissed = ref(false)
const showAllDiagnostics = ref(false)
const treeConflictDialogVisible = ref(false)
const treeConflictDialogDiagnostics = ref<ConsolTreeDiagnostic[]>([])
const treeConflictDialogSignature = ref('')
const DIAG_PREVIEW = 5
const consolModeLabel = computed(() => modeLabel(treeMode.value, treeModeLabel.value) || '自动识别')
const treeWarnings = computed(() => treeDiagnostics.value.filter((d) => d.level !== 'info'))
const visibleDiagnostics = computed(() => {
  const sorted = sortDiagnostics(treeDiagnostics.value)
  return showAllDiagnostics.value ? sorted : sorted.slice(0, DIAG_PREVIEW)
})

function maybeShowTreeConflicts(): void {
  const conflicts = treeConflicts(treeDiagnostics.value)
  const treeConflictYear = treeYear.value ?? effectiveConsolYear()
  if (!shouldShowTreeConflicts(projectId.value, treeConflictYear, conflicts)) return

  treeConflictDialogDiagnostics.value = conflicts
  treeConflictDialogSignature.value = conflictSignature(conflicts)
  treeConflictDialogVisible.value = true
}

function acknowledgeTreeConflicts(): void {
  if (!projectId.value || !treeConflictDialogSignature.value) return
  rememberConflictSignature(
    projectId.value,
    treeYear.value ?? effectiveConsolYear(),
    treeConflictDialogSignature.value,
  )
  treeConflictDialogVisible.value = false
}

// ─── 项目基本信息 ─────────────────────────────────────────────────────────────
const projectInfo = reactive({
  clientName: '',
  year: null as number | null,
  standard: 'soe' as 'soe' | 'listed',
})

function onOpenFormula() {
  // 年度未就绪时公式管理按项目口径打开（不传 null）
  const effectiveYear = effectiveConsolYear() ?? undefined
  if (activeTab.value === 'consol_note') {
    const section = consolNoteTabRef.value?.selectedNoteSection
    eventBus.emit('open-formula-manager', {
      nodeKey: 'consol_note', scope: 'consol_note', projectId: projectId.value, year: effectiveYear,
      templateType: consolNoteTemplateType.value, noteSection: section?.section_id, noteSectionTitle: section?.title,
    })
    return
  }
  if (activeTab.value === 'worksheets') {
    eventBus.emit('open-formula-manager', {
      nodeKey: 'consolidation', scope: 'consol_worksheet', projectId: projectId.value, year: effectiveYear,
      templateType: consolReportTemplateType.value,
    })
    return
  }
  const reportType = activeTab.value === 'consol_tb' ? consolTbType.value : consolReportType.value
  eventBus.emit('open-formula-manager', {
    nodeKey: 'consol_report', scope: 'consol_report', projectId: projectId.value, year: effectiveYear,
    templateType: consolReportTemplateType.value, initialReportType: reportType,
  })
}

// ─── 单元格汇总穿透查看 ──────────────────────────────────────────────────────
const showCellDrillDown = ref(false)
const drillDownLoading = ref(false)
const drillDownLevel = ref<'direct' | 'leaf'>('direct')
const drillDownTarget = ref<ConsolDrillTarget | null>(null)
const EMPTY_DRILL_CELL = Object.freeze({ itemName: '', colName: '', totalValue: null as number | null })
const drillDownCell = computed(() => drillDownTarget.value ?? EMPTY_DRILL_CELL)
// consolBreakdown drill：当前穿透科目的 ACNR TB 域 jump_route（Req 20.1），miss 时为 null
const drillDownAccountCode = ref('')
const drillDownJumpRoute = ref<string | null>(null)
const drillDownDirectRows = ref<any[]>([])
const drillDownLeafRows = ref<any[]>([])
const drillDownTransposed = ref(false)
const drillDownTableRef = ref<any>(null)

// ─── 单元格选中与右键菜单（统一 composable） ──────────────────────────────
const consolCtx = useCellSelection()
const consolTableRef = ref<any>(null)
consolCtx.setupTableDrag(consolTableRef, (rowIdx: number, colIdx: number) => {
  const row = consolReportRows.value[rowIdx]
  if (!row) return null
  if (colIdx === 0) return row.row_code
  if (colIdx === 1) return row.row_name
  if (colIdx === 2) return row.current_period_amount
  if (colIdx === 3) return row.prior_period_amount
  return null
})
// 试算平衡表在子组件内；把它的真实 el-table 根登记给同一门面，右键菜单与 SelectionBar 才读取该表内核的选区。
consolCtx.followTables(() => {
  const root = (consolTbTabRef.value as any)?.$el as HTMLElement | undefined
  return [root?.querySelector('[data-testid="ctb-table"]')].filter(Boolean)
})

// ─── 显示偏好（全局单位/字号） ──────────────────────────────────────────────
const displayPrefs = useDisplayPrefsStore()
/** 格式化金额（跟随全局单位设置） */
const fmt = (v: any) => displayPrefs.fmt(v)

// ─── 表格内搜索（Ctrl+F） ──────────────────────────────────────────────────
const consolSearch = useTableSearch(computed(() => []), ['row_name'])

// 兼容别名（右键菜单仍读取统一选区；穿透请求不再从选区反推目标）
const selectedCells = consolCtx.selectedCells

function currentConsolDrillContext(): ConsolDrillTargetContext {
  if (activeTab.value === 'consol_tb') {
    return { source: 'tb', reportType: consolTbType.value, nodeKey: consolTbNodeKey.value }
  }
  if (activeTab.value === 'consol_report' && consolReportView.value === 'report') {
    return { source: 'report', reportType: consolReportType.value, nodeKey: currentEntityNodeKey.value }
  }
  return { source: null, reportType: '', nodeKey: '' }
}

const drillDownRequestGuard = createConsolRequestGuard(() => ({
  projectId: projectId.value,
  year: effectiveConsolYear(),
  ...currentConsolDrillContext(),
  targetKey: consolDrillTargetKey(drillDownTarget.value),
}))

function clearDrillDownResults(): void {
  drillDownDirectRows.value = []
  drillDownLeafRows.value = []
  drillDownJumpRoute.value = null
  drillDownAccountCode.value = ''
}

function setConsolDrillTarget(target: ConsolDrillTarget | null): void {
  drillDownRequestGuard.abort()
  drillDownTarget.value = target
  drillDownLoading.value = false
  clearDrillDownResults()
}

function resetConsolDrillDown(): void {
  drillDownRequestGuard.abort()
  drillDownTarget.value = null
  showCellDrillDown.value = false
  drillDownLoading.value = false
  clearDrillDownResults()
}

const currentDrillDownRows = computed(() => {
  return drillDownLevel.value === 'direct' ? drillDownDirectRows.value : drillDownLeafRows.value
})
const drillDownTitle = computed(() => {
  return `汇总穿透 — ${drillDownCell.value.itemName} / ${drillDownCell.value.colName}`
})

const consolEquityTableHeight = ref(600)
function updateConsolEquityTableHeight() {
  consolEquityTableHeight.value = Math.max(400, window.innerHeight - 280)
}
function impairRowClassName({ row }: { row: any }): string {
  if (row.is_total_row) return 'gt-cm-total-row'
  return ''
}

// ─── 穿透转置视图 el-table 辅助 ──────────────────────────────────────────────
const drillDownTransposedRows = computed(() => {
  const rows: any[] = []
  const items = currentDrillDownRows.value
  // 企业代码行
  const codeRow: any = { field: '企业代码', total: '—' }
  items.forEach((r, i) => { codeRow['col_' + i] = r.company_code })
  rows.push(codeRow)
  // 上级单位行（仅末级明细）
  if (drillDownLevel.value === 'leaf') {
    const parentRow: any = { field: '上级单位', total: '—' }
    items.forEach((r, i) => { parentRow['col_' + i] = r.parent_name || '—' })
    rows.push(parentRow)
  }
  // 金额行
  const amtRow: any = { field: '金额', total: fmtAmt(drillDownCell.value.totalValue) }
  items.forEach((r, i) => { amtRow['col_' + i] = fmtAmt(r.amount) })
  rows.push(amtRow)
  // 占比行
  const ratioRow: any = { field: '占比', total: '100%' }
  items.forEach((r, i) => { ratioRow['col_' + i] = r.ratio + '%' })
  rows.push(ratioRow)
  // 数据来源行（仅直接下级）
  if (drillDownLevel.value === 'direct') {
    const srcRow: any = { field: '数据来源', total: '—' }
    items.forEach((r, i) => { srcRow['col_' + i] = r.source })
    rows.push(srcRow)
  }
  return rows
})

function openCellDrillDown() {
  // 合并附注：走新附注差额内核（四度量 + 子节点贡献），不再读旧 info JSON / 持股比例估算
  const noteTab = consolNoteTabRef.value
  if (activeTab.value === 'consol_note') {
    if (!noteTab?.selectedNoteSection) {
      ElMessage.info('请先打开一个附注表格并选中单元格')
      return
    }
    noteTab.openNoteBreakdownForSelection()
    return
  }

  const target = drillDownTarget.value
  if (!isConsolDrillTargetCurrent(target, currentConsolDrillContext())) {
    ElMessage.info('请先在合并试算表或合并报表的金额格上选择汇总穿透')
    return
  }
  showCellDrillDown.value = true
  void loadDrillDownData(target)
}

async function loadDrillDownData(target: ConsolDrillTarget | null = drillDownTarget.value) {
  clearDrillDownResults()
  if (!target || target !== drillDownTarget.value) return
  if (!isConsolDrillTargetCurrent(target, currentConsolDrillContext())) return

  if (target.period === 'prior') {
    ElMessage.info('上期数取自上年合并报表，不按企业树穿透')
    return
  }
  const requestYear = effectiveConsolYear()
  if (requestYear == null) {
    ElMessage.warning(MISSING_AUDIT_YEAR_MESSAGE)
    return
  }

  const ticket = drillDownRequestGuard.startRequest()
  drillDownLoading.value = true
  drillDownAccountCode.value = target.accountCode ?? ''

  if (target.accountCode) {
    void consolReportAddr.resolveAccountJump(target.accountCode).then((result) => {
      if (drillDownRequestGuard.isStale(ticket)) return
      drillDownJumpRoute.value = result.found ? result.jumpRoute : null
    }).catch(() => {
      if (!drillDownRequestGuard.isStale(ticket)) drillDownJumpRoute.value = null
    })
  }

  try {
    const result: any = await api.post(P_rc.drillDown, {
      project_id: projectId.value,
      year: requestYear,
      report_type: target.reportType,
      row_code: target.rowCode,
      node_key: target.nodeKey,
    }, { signal: ticket.signal })
    if (drillDownRequestGuard.isStale(ticket)) return

    const toRow = (row: any) => ({
      company_name: row.company_name,
      company_code: row.company_code,
      amount: row.amount == null ? null : Number(row.amount),
      ratio: row.pct == null ? 0 : Number(row.pct),
      source: row.reason ? `${row.source}（${row.reason}）` : row.source,
      parent_name: row.parent_name || '',
    })
    drillDownDirectRows.value = (result?.rows || []).map(toRow)
    drillDownLeafRows.value = (result?.leaf_rows || []).map(toRow)
    if (result?.note) ElMessage.info(result.note)
  } catch (error: any) {
    if (drillDownRequestGuard.isStale(ticket) || isRequestCancelled(error)) return
    clearDrillDownResults()
    handleApiError(error, '汇总穿透')
  } finally {
    if (!drillDownRequestGuard.isStale(ticket)) drillDownLoading.value = false
  }
}

/**
 * consolBreakdown drill 跳转：使用 ACNR TB 域解析得到的 jump_route 打开试算表科目（Req 20.1/20.2）。
 * jump_route 由 `resolveAccountJump` 经 ACNR 统一出口取得（不自行拼底稿路由，R7.3 铁律）；
 * 含 {project_id} 占位符则替换。miss 时按钮不显示，故此处 route 必非空。
 */
function onConsolBreakdownJump() {
  const route = drillDownJumpRoute.value
  if (!route) { ElMessage.warning('该科目地址已失效'); return }
  const finalRoute = route.replace('{project_id}', projectId.value)
  window.open(finalRoute, '_blank', 'noopener')
}

function drillDownSummary({ columns, data }: any) {
  const sums: string[] = []
  columns.forEach((col: any, idx: number) => {
    if (idx === 0) { sums.push('合计'); return }
    if (col.property === 'amount') {
      const total = data.reduce((s: number, r: any) => s + (Number(r.amount) || 0), 0)
      sums.push(fmtAmt(total))
    } else if (col.property === 'ratio') {
      const total = data.reduce((s: number, r: any) => s + (Number(r.ratio) || 0), 0)
      sums.push(`${roundCents(total)}%`)
    } else {
      sums.push('')
    }
  })
  return sums
}

async function copyDrillDownTable() {
  const rows = currentDrillDownRows.value
  if (!rows.length) { ElMessage.warning('无数据可复制'); return }
  const isLeaf = drillDownLevel.value === 'leaf'
  const headers = isLeaf ? ['末级企业', '企业代码', '上级单位', '金额', '占比'] : ['企业名称', '企业代码', '金额', '占比', '数据来源']
  const lines = [headers.join('\t')]
  for (const r of rows) {
    const vals = isLeaf
      ? [r.company_name, r.company_code, r.parent_name, r.amount ?? '', `${r.ratio}%`]
      : [r.company_name, r.company_code, r.amount ?? '', `${r.ratio}%`, r.source]
    lines.push(vals.join('\t'))
  }
  await copyText(lines.join('\n'))
  ElMessage.success('已复制到剪贴板（可粘贴到 Excel）')
}

async function exportDrillDown() {
  const rows = currentDrillDownRows.value
  if (!rows.length) return
  const isLeaf = drillDownLevel.value === 'leaf'
  const headers = isLeaf
    ? ['序号', '末级企业', '企业代码', '上级单位', '金额', '占比']
    : ['序号', '企业名称', '企业代码', '金额', '占比', '数据来源']
  const dataRows = rows.map((r: any, i: number) => isLeaf
    ? [i + 1, r.company_name, r.company_code, r.parent_name, r.amount, `${r.ratio}%`]
    : [i + 1, r.company_name, r.company_code, r.amount, `${r.ratio}%`, r.source]
  )
  // 走 useExcelIO 单一入口（B7 批）。
  await exportMultiSheetData({
    sheets: [{
      sheetName: '汇总穿透',
      rows: [headers, ...dataRows],
      colWidths: headers.map(() => ({ wch: 16 })),
    }],
    fileName: `汇总穿透_${drillDownCell.value.itemName}.xlsx`,
    applyStyles: false,
    successMessage: false,
  })
  ElMessage.success('已导出')
}

async function loadProjectInfo(): Promise<boolean> {
  const requestedProjectId = projectId.value
  projectInfoLoaded.value = false
  try {
    const data = await api.get(P_proj.detail(requestedProjectId), { validateStatus: (s: number) => s < 600 })
    if (requestedProjectId !== projectId.value) return false
    const p = data
    if (p) {
      projectInfo.clientName = p.client_name || p.name || ''
      projectInfo.year = p.audit_year || year.value
      // 合并报表 / 附注模板随项目口径（与后端 resolve_consol_standard 同读 template_type；详情接口没有 applicable_standard）
      projectInfo.standard = p.template_type === 'listed' || p.template_type === 'soe'
        ? p.template_type : ((p.applicable_standard || '').includes('listed') ? 'listed' : 'soe')
      consolReportTemplateType.value = projectInfo.standard
      consolNoteTemplateType.value = projectInfo.standard
      eventBus.emit('standard-change', { standard: projectInfo.standard })
      // 非合并项目不应进入合并模块，弹提示并跳回
      const scope = p.report_scope || p.scope || ''
      if (scope && scope !== 'consolidated') {
        ElMessage.warning('当前为单体项目，无合并报表功能')
        router.push(`/projects/${projectId.value}`)
        return false
      }
    }
    projectInfoLoaded.value = true
    return true
  } catch {
    if (requestedProjectId !== projectId.value) return false
    projectInfoLoaded.value = false
    return false
  }
}

// ─── Tab 1: 集团架构（企业树只渲染后端三码推导结果，需求 9.1）─────────────────────
const groupTree = ref<ConsolTreeNode[]>([])
const selectedNode = ref<ConsolTreeNode | null>(null)
const treeRequestGuard = createConsolRequestGuard(() => ({
  projectId: projectId.value,
  routeYear: year.value,
}))
const orgViewMode = ref<'chart' | 'tree'>('chart')
const orgZoom = ref(0.85)

const orgNodeCount = computed(() => countNodes(groupTree.value[0]))
const orgMaxDepth = computed(() => maxDepth(groupTree.value[0]))
const treeNames = computed(() => buildNameIndex(groupTree.value[0]))
const treeEmptyText = computed(() => treeMessage.value || '暂无企业树：请在各子公司/分公司项目的基本信息中填写上级代码')

// ─── 差额分录面板（需求 9.3）──────────────────────────────────────────────────
const elimPanelVisible = ref(false)
const elimPanelNode = ref<ConsolTreeNode | null>(null)

function openElimPanel(node: ConsolTreeNode) {
  elimPanelNode.value = node
  elimPanelVisible.value = true
}

/** 差额分录变更（新增/修改/审批…）后重读企业树：未归属分录诊断可能变化；分录汇总表与中栏同步重读 */
async function onElimChanged() {
  await refreshGroupTree()
  notifyTreeChanged()
  consolWorksheetTabsRef.value?.reloadEntrySummary()
}

// 自动建树 5.3/5.4：手动刷新 + CONSOL_SCOPE_CHANGED 事件自动刷新的状态标记
const treeRefreshing = ref(false)

/**
 * 自动建树 5.4：手动刷新企业树（EH4 兜底，事件丢失时用户可手动触发）。
 * 同时复用为 5.3 SSE 事件回调的实现。
 */
let treeRefreshSequence = 0
async function refreshGroupTree() {
  const sequence = ++treeRefreshSequence
  let noteSection: NoteSectionSelection = null
  treeRefreshing.value = true
  try {
    if (await loadGroupTree({
      beforeNodeCommit: () => { noteSection = captureCurrentNoteSection() },
    })) {
      await reloadCurrentNodeContent(noteSection)
    }
  } finally {
    if (sequence === treeRefreshSequence) treeRefreshing.value = false
  }
}

/**
 * 自动建树 5.3：CONSOL_SCOPE_CHANGED 事件回调 → 自动刷新企业树。
 * F5 6A.2：consol.note_stale 事件 → 显示"建议重新汇总"提示（warning 不阻断）。
 * 仅响应合并相关事件（其他项目事件忽略；项目过滤由 useProjectEvents 完成）。
 */
async function onConsolScopeChanged(evt: { event_type: string }) {
  if (evt.event_type === 'consol.scope_changed') {
    await refreshGroupTree()
    notifyTreeChanged()
  } else if (evt.event_type === 'consol.note_stale') {
    // F5：子公司数据变更导致母项目 stale → 提示重新汇总
    consolStale.value = true
  } else if (evt.event_type === 'consol.note_mapping_confirmed') {
    // P2：映射确认 → 通知合并附注 Tab 刷新（供其他在线用户实时看到变更）
    eventBus.emit('consol-note-mapping-changed' as any)
  }
}

/**
 * F5 6A.3：立即重新汇总快捷入口 → 跳合并附注 Tab 并真正调用重新汇总 API（需求 6.5）。
 */
async function onReaggregateNow() {
  activeTab.value = 'consol_note'
  await nextTick()
  await onReaggregateNotes()
}

/**
 * 读取企业树（三码推导）+ 合并方式 + 诊断 + 年度。
 * 不再回退 listChildProjects：项目列表接口不支持按上级项目过滤，回退结果是全部可见项目（F13）。
 */
async function loadGroupTree(
  options: { beforeNodeCommit?: () => void } = {},
): Promise<boolean> {
  const requestedProjectId = projectId.value
  const hadCommittedTree = groupTree.value.length > 0
  const ticket = treeRequestGuard.startRequest()
  groupTreeLoaded.value = false
  try {
    const res = await getWorksheetTree(requestedProjectId, ticket.signal)
    if (treeRequestGuard.isStale(ticket)) return false

    const freshRoot = res?.tree || null
    const currentKey = currentConsolEntity.value.nodeKey
    const resolved = resolveRefreshedConsolNode(freshRoot, currentKey)
    const nodeChanged = (resolved?.node_key || ROOT_CONSOL_NODE_KEY) !== currentKey

    const commitTree = () => {
      options.beforeNodeCommit?.()
      contentLoaders.clearAll()
      groupTree.value = freshRoot ? [freshRoot] : []
      treeMode.value = res?.mode ?? null
      treeModeLabel.value = res?.mode_label ?? null
      treeYear.value = res?.year ?? null
      treeMessage.value = freshRoot ? '' : (res?.message || '')
      treeDiagnostics.value = Array.isArray(res?.diagnostics) ? res.diagnostics : []
      diagnosticsDismissed.value = false
      groupTreeLoaded.value = true
      commitResolvedNode(resolved)
      if (elimPanelNode.value) {
        elimPanelNode.value = findNodeByKey(freshRoot, elimPanelNode.value.node_key)
        if (!elimPanelNode.value) elimPanelVisible.value = false
      }
      maybeShowTreeConflicts()
    }

    if (nodeChanged) {
      const committed = await workspaceGuard.runTransition(
        '企业树已变化，当前节点将切换到新的企业树位置。请先处理未保存修改。',
        commitTree,
      )
      if (!committed) {
        groupTreeLoaded.value = hadCommittedTree
        return false
      }
    } else {
      commitTree()
    }
    return true
  } catch (e: any) {
    if (treeRequestGuard.isStale(ticket) || isAborted(e) || isRequestCancelled(e)) return false
    // 网络失败保留上次成功树和当前节点，不能把脏附注切到不可恢复的空节点。
    treeMessage.value = '加载企业树失败，请稍后重试'
    groupTreeLoaded.value = hadCommittedTree
    return false
  }
}

async function onTreeNodeClick(data: ConsolTreeNode) {
  // 差额户也切为当前节点（右侧显示本级调整与抵销），不再自动弹分录抽屉：用「📝 差额分录」打开（R7.2）
  await setCurrentNode(data)
}

/** 下级合并企业（不是本项目）可以跳到它自己的合并页 */
function canOpenSubConsol(node: ConsolTreeNode | null): boolean {
  return !!node && node.role === 'consol' && !!node.project_id && node.project_id !== projectId.value
}

function goToProject(node: ConsolTreeNode | null) {
  if (!canOpenSubConsol(node)) return
  // 年度为空不带 year（原先 String(null) 带成 year=null）：目标页按项目审计年度口径
  const y = effectiveConsolYear()
  router.push({ path: `/projects/${node!.project_id}/consolidation`, query: y == null ? {} : { year: String(y) } })
}

/**
 * 双向导航 4.2：从合并树节点进入对应项目（合并节点 = 合并项目，数据节点 = 单户项目）。
 * 跳转前 push 当前路由到导航栈（direction:'down' 下钻），支持 Backspace 返回（T3）。
 * 差额节点与有分公司的汇总节点没有自己的项目，不显示入口。
 */
function onEnterProject(node: Pick<ConsolTreeNode, 'project_id'> | null, opts: { noteSection?: string } = {}) {
  const targetId = node?.project_id
  if (!targetId) {
    ElMessage.info('该节点没有对应的项目')
    return
  }
  const cur = router.currentRoute.value
  navPush({
    source_view: cur.path,
    label: '合并项目',
    direction: 'down',
    scroll_position: window.scrollY,
    query: cur.query as Record<string, string>,
  })
  // 合并附注里正打开某单体章节 ⇒ 直达该企业附注页并定位；否则单体默认落地页（entry 按角色重定向）
  router.push(standaloneNoteRoute(targetId, opts.noteSection, effectiveConsolYear()) ?? { path: `/projects/${targetId}/entry` })
}

/** 试算页个别数穿透「进入项目」（R10.3） */
function onTrialEnterProject(target: { projectId: string }) {
  onEnterProject({ project_id: target.projectId })
}

function fmtAmt(v: any): string {
  return fmt(v)
}

// ─── 合并试算平衡表（ConsolTrialBalanceTab：只读，按报表行次读时计算） ──────────
// 兼容别名：供「汇总穿透」等逻辑引用当前表的行与报表类型
const consolTbRows = computed(() => consolTbTabRef.value?.rows || [])
const consolTbType = computed(() => consolTbTabRef.value?.reportType || 'balance_sheet')
const consolTbNodeKey = computed(() => consolTbTabRef.value?.nodeKey || currentEntityNodeKey.value)

function loadConsolTb() {
  consolTbTabRef.value?.load()
}

function onTbAudit(results: any[]) {
  noteAuditResults.value = results
  noteAuditSummary.totalSections = 1
  noteAuditSummary.totalChecks = results.length
  noteAuditSummary.passCount = results.filter(r => r.level === 'pass').length
  noteAuditSummary.errorCount = results.filter(r => r.level === 'error').length
  noteAuditSummary.warnCount = results.filter(r => r.level === 'warn').length
  showNoteAuditDialog.value = true
}

/** 试算页右键：「汇总穿透」按合并审定数看企业树构成（单元格本身点开是分录 / 个别数穿透） */
function onTbCellContextMenu(e: MouseEvent, row: any, ri: number, measure: ConsolTrialColumnKey | null = null) {
  consolCtxMeasure.value = measure
  const target = createTbConsolDrillTarget(row, {
    reportType: consolTbType.value,
    nodeKey: consolTbNodeKey.value,
    accountCode: consolReportAddr.accountForRow(row),
  })
  setConsolDrillTarget(target)
  const value = target?.totalValue ?? null
  selectedCells.value = [{ row: ri, col: 2, value }]
  consolCtx.openContextMenu(e, target?.itemName || row.row_name || '', row)
}

// ─── Tab 5: 合并报表 ─────────────────────────────────────────────────────────
const consolReportTemplateType = ref('soe')
const consolReportType = ref('balance_sheet')
const consolReportLoading = ref(false)
const consolReportError = ref('')
const consolReportMode = ref<ConsolReportMode>('published')
const consolReportOperationId = ref<string | null>(null)
const consolReportOperationRevision = ref<number | null>(null)
const consolReportRunId = ref<string | null>(null)
const consolReportRowDigest = ref<string | null>(null)
const consolReportNotice = ref('')
const consolReportExporting = ref(false)
const consolReportIsPublished = computed(() => (
  consolReportMode.value === 'published' && !!consolReportRunId.value
))

// 当前选中的合并主体（树形节点），每个合并节点有独立的报表和附注
const ROOT_CONSOL_NODE_KEY = 'root:consol'
const currentConsolEntity = ref<CurrentConsolEntity>({ code: '', name: '', nodeKey: ROOT_CONSOL_NODE_KEY })
let userNavigationEpoch = 0

function effectiveEntityYear(): number | null {
  return treeYear.value ?? projectInfo.year ?? year.value
}

const currentEntityNodeKey = computed((): string => {
  return currentConsolEntity.value.nodeKey || groupTree.value[0]?.node_key || ROOT_CONSOL_NODE_KEY
})

// ─── 当前节点（spec consol-autotree-linkage-closure R6 / R7）──────────────────────
// 中栏 / 组织图 / 树形列表 / 试算页 / 差额表切换节点都经 setCurrentNode；页面广播 consol-current-node，中栏同步高亮。
const NODE_TABS = new Set(['consol_tb', 'consol_report', 'consol_note'])
const currentNode = computed(() => findNodeByKey(groupTree.value[0], currentEntityNodeKey.value))
// 正式结果：根节点与中间层汇总节点可看；过期可看不可导出（spec consol-five-feature-closure R1 / R2）
const publishedNode = useConsolPublishedNode({
  projectId, year: computed(() => effectiveEntityYear() ?? 0), currentNode,
  rootKey: () => groupTree.value[0]?.node_key, isPublished: consolReportIsPublished,
})
/** 数据节点 ⇒ 右侧显示该企业单体项目的报表 / 附注（R6）；汇总户 / 差额户为 null（仍按合并口径读时计算） */
const currentStandalone = computed(() => standaloneEntityOf(currentNode.value))
const standaloneNoteTarget = computed(() => findStandaloneNoteTarget(consolNoteTree.value, consolNoteTabRef.value?.selectedNoteSection?.section_id))
/** 差额户的报表列名为「调整抵销本期 / 上期」（R7.3） */
const reportColumnLabels = computed(() => (isElimNode(currentNode.value)
  ? { current: '调整抵销本期', prior: '调整抵销上期' }
  : { current: '合并本期', prior: '合并上期' }))
/** 合并上期整表留空（无上年合并项目 / 上年树没有该节点 / 口径不同）⇒ 表上方一条说明，不逐格重复 */
const priorBlankBanner = computed(() => {
  const rows = consolReportRows.value
  if (!rows.length || rows.some((r: any) => r.prior_period_amount !== null && r.prior_period_amount !== undefined)) return ''
  return rows.find((r: any) => r.prior_blank_reason)?.prior_blank_reason || ''
})
/** 合并附注组件的主体：数据节点改显示单体附注面板，合并附注组件保留上一个合并口径节点（不改它的保存目标） */
const noteEntity = ref<CurrentConsolEntity>({ ...currentConsolEntity.value })
watch([currentConsolEntity, currentStandalone], () => {
  if (!currentStandalone.value) noteEntity.value = { ...currentConsolEntity.value }
}, { deep: true })

function commitResolvedNode(node: ConsolTreeNode | null): void {
  selectedNode.value = node
  currentConsolEntity.value = node
    ? currentConsolEntityForNode(node)
    : { code: '', name: projectInfo.clientName || '', nodeKey: ROOT_CONSOL_NODE_KEY }
  if (!node || !standaloneEntityOf(node)) {
    noteEntity.value = { ...currentConsolEntity.value }
  }
  if (node && !isPublishableReportNode(node, groupTree.value[0]?.node_key) && consolReportMode.value === 'published') {
    consolReportMode.value = 'preview'
    consolReportOperationId.value = null
    consolReportOperationRevision.value = null
    consolReportRunId.value = null
    consolReportRowDigest.value = null
  }
}

function restoreNoteContext(context: { projectId: string; year: number; nodeKey: string; variant: string }) {
  if (context.projectId !== projectId.value || context.year !== effectiveConsolYear()) return
  consolNoteTemplateType.value = context.variant === 'listed' ? 'listed' : 'soe'
  const node = findNodeByKey(groupTree.value[0], context.nodeKey)
  if (!node) return
  commitResolvedNode(node)
}

type NoteSectionSelection = { section_id: string; title?: string } | null

function captureCurrentNoteSection(): NoteSectionSelection {
  const section = consolNoteTabRef.value?.selectedNoteSection
  return section?.section_id
    ? { section_id: section.section_id, title: section.title }
    : null
}

async function setCurrentNode(
  node: ConsolTreeNode,
  opts: { reload?: boolean; force?: boolean; reportType?: string } = {},
): Promise<boolean> {
  const changed = currentEntityNodeKey.value !== node.node_key
  if (!changed && !opts.force && !opts.reportType) return true
  const noteSection = captureCurrentNoteSection()
  return workspaceGuard.runTransition(
    `切换到“${nodeLabel(node)}”前，请处理未保存修改。`,
    async () => {
      userNavigationEpoch += 1
      if (opts.reportType) consolReportType.value = opts.reportType
      commitResolvedNode(node)
      if (opts.reload !== false && (changed || opts.force || Boolean(opts.reportType))) {
        await reloadCurrentNodeContent(noteSection)
      }
    },
  )
}

/** 当前节点变化后重读本页；试算页与差额表监听 selectedNodeKey 自行重读，这里不重复发请求 */
async function reloadCurrentNodeContent(noteSection: NoteSectionSelection = captureCurrentNoteSection()) {
  if (activeTab.value === 'consol_report') {
    if (consolReportView.value === 'report') await loadConsolReport()
    return
  }
  if (activeTab.value !== 'consol_note' || currentStandalone.value) return
  await nextTick()
  if (noteSection?.section_id) {
    await consolNoteTabRef.value?.onNoteNodeClick?.(noteSection)
  } else {
    await loadConsolNoteTree()
  }
}

/** 试算页 / 差额表自己切换了节点（已按新节点重读）⇒ 回写当前节点，中栏同步高亮（R7.1 / R10.2） */
function onChildNodeChange(key: string) {
  const node = findNodeByKey(groupTree.value[0], key)
  if (node) void setCurrentNode(node, { reload: false })
}

function broadcastCurrentNode() {
  eventBus.emit('consol-current-node', { projectId: String(projectId.value || ''), nodeKey: currentEntityNodeKey.value })
}
watch(currentEntityNodeKey, broadcastCurrentNode)

/** 冻结刷新上下文；年度未就绪为 null（调用方提示后不发起） */
function captureRefreshContext(): RefreshContext | null {
  const contextYear = effectiveConsolYear()
  if (!contextYear) return null
  return {
    projectId: String(projectId.value || ''),
    year: contextYear,
    nodeKey: currentEntityNodeKey.value,
    sectionId: String(consolNoteTabRef.value?.selectedNoteSection?.section_id || ''),
    navigationEpoch: userNavigationEpoch,
  }
}

function isRefreshScopeCurrent(context: Pick<RefreshContext, 'projectId' | 'year'>): boolean {
  return String(projectId.value || '') === context.projectId
    && effectiveConsolYear() === context.year
}

function isRefreshBaseContextCurrent(context: RefreshContext): boolean {
  return isRefreshScopeCurrent(context)
    && currentEntityNodeKey.value === context.nodeKey
    && (
      context.navigationEpoch == null
      || context.navigationEpoch === userNavigationEpoch
    )
}

async function reloadNoteForRefresh(context: RefreshContext): Promise<any> {
  if (workspaceGuard.hasDirty.value || workspaceGuard.hasPendingSave.value) {
    return { status: 'skipped', reason: '当前存在未保存修改，已跳过自动重读' }
  }
  if (!context.sectionId) {
    return { status: 'skipped', reason: '刷新开始时未选择附注章节' }
  }
  if (!isRefreshBaseContextCurrent(context)) {
    return { status: 'skipped', reason: '刷新期间合并节点已切换' }
  }
  await nextTick()
  const child = consolNoteTabRef.value
  if (!child) {
    return { status: 'failed', reason: '附注组件未挂载' }
  }
  const selectedSectionId = String(child.selectedNoteSection?.section_id || '')
  if (selectedSectionId !== context.sectionId) {
    if (!child.onNoteNodeClick) {
      return { status: 'failed', reason: '附注组件未提供章节导航方法' }
    }
    return child.onNoteNodeClick({ section_id: context.sectionId })
  }
  if (!child.reloadCurrentSectionAfterRefresh) {
    return { status: 'failed', reason: '附注组件未提供持久化重读方法' }
  }
  return child.reloadCurrentSectionAfterRefresh({
    projectId: context.projectId,
    year: context.year,
    nodeKey: context.nodeKey,
    sectionId: context.sectionId,
    variant: consolNoteTemplateType.value,
  })
}

const reportNavItems = [
  { key: 'balance_sheet', label: '资产负债表', desc: '合并资产负债表', icon: '📋' },
  { key: 'income_statement', label: '利润表', desc: '合并利润表', icon: '📈' },
  { key: 'cash_flow_statement', label: '现金流量表', desc: '合并现金流量表', icon: '💰' },
  { key: 'equity_statement', label: '权益变动表', desc: '合并所有者权益变动表', icon: '📊' },
  { key: 'cash_flow_supplement', label: '现金流附表', desc: '现金流量表补充资料', icon: '📑' },
  { key: 'impairment_provision', label: '资产减值准备表', desc: '合并资产减值准备明细', icon: '⚠️' },
]
const currentReportLabel = computed(() => {
  return reportNavItems.find(i => i.key === consolReportType.value)?.label || '合并报表'
})
const consolReportRows = ref<any[]>([])

// ─── Tab 6: 合并附注目录状态 ──────────────────────────────────────────────────
const consolNoteTemplateType = ref('soe')
const consolNoteLoading = ref(false)
const consolNoteTreeError = ref('')
const consolNoteTree = ref<any[]>([])

// 合并报表页视图：合并报表 / 差额表（需求 5.4，默认显示根合并节点）
const consolReportView = ref<'report' | 'breakdown'>('report')
const consolBreakdownViewRef = ref<InstanceType<typeof ConsolReportBreakdownView> | null>(null)

/** 正式结果支持根节点与中间层汇总节点；差额户 / 数据节点只有实时预览，预览不产生可导出 run。 */
function setConsolReportMode(mode: ConsolReportMode) {
  if (mode === 'published' && !publishedNode.publishable.value) {
    ElMessage.info('差额户与单体企业节点没有正式结果，只能查看实时预览')
    return
  }
  if (consolReportMode.value === mode) return
  consolReportMode.value = mode
  consolReportOperationId.value = null
  consolReportOperationRevision.value = null
  consolReportRunId.value = null
  consolReportRowDigest.value = null
  consolReportNotice.value = ''
  loadConsolReport(true)
}

/** 切报表类型：合并报表视图读正式 run 或显式实时预览；差额表视图由组件监听报表类型自行重读 */
function selectConsolReportType(key: string) {
  consolReportType.value = key
  if (consolReportView.value === 'report') loadConsolReport()
}

async function setConsolReportView(view: 'report' | 'breakdown') {
  if (consolReportView.value === view) return
  consolReportView.value = view
  if (view === 'report') {
    loadConsolReport()
    return
  }
  await nextTick()
  consolBreakdownViewRef.value?.load()
}

/** 刷新合并报表页的当前视图（推送完成等场景）。 */
async function reloadConsolReportView(force = false): Promise<void> {
  if (consolReportView.value === 'breakdown') {
    await Promise.resolve(consolBreakdownViewRef.value?.load())
    return
  }
  await loadConsolReport(force)
}

// ─── 合并报表 报表行 / account 引用 → ACNR REPORT/TB 域（Req 20.1/20.2/20.7/20.9）──
// 报表行地址/坐标名称真源收敛到 ACNR-backed 注册表；account 引用经 TB 域解析取 jump_route。
// 仅改地址/跳转来源，不改报表数值/生成/balance-check 逻辑（Req 20.9）。
const consolReportAddr = useConsolReportAddress()
/** 报表行 行次 单元格：可经 ACNR TB 域解析的 account 引用 → GtIndexChip 索引语法；否则 null 回退纯文本。 */
function reportAccountChip(row: any): string | null {
  return consolReportAddr.accountIndexRef(consolReportAddr.accountForRow(row))
}

const consolIsConsolidated = computed(() => true)
const {
  eqColumns, eqTotalCols, equitySpanMethod, eqRowClassName, eqCellVal,
} = useReportColumns({ isConsolidated: consolIsConsolidated, activeTab, rows: consolReportRows })

const contentLoaders = useConsolContentLoaders({
  projectId: () => projectId.value, year: effectiveEntityYear,
  nodeKey: () => currentEntityNodeKey.value,
  isStandalone: () => Boolean(currentStandalone.value),
  isPublishableReportNode: () => publishedNode.publishable.value,
  reportType: () => consolReportType.value,
  reportTemplateType: () => consolReportTemplateType.value, reportMode: consolReportMode,
  report: {
    loading: consolReportLoading, error: consolReportError, rows: consolReportRows,
    operationId: consolReportOperationId, operationRevision: consolReportOperationRevision,
    runId: consolReportRunId, rowDigest: consolReportRowDigest, notice: consolReportNotice,
    stale: publishedNode.stale, isRoot: publishedNode.isRootRun,
  },
  loadReportComments: (sheetKey) => { void consolComments.loadComments(sheetKey) },
  noteTemplateType: () => consolNoteTemplateType.value,
  note: { loading: consolNoteLoading, error: consolNoteTreeError, tree: consolNoteTree },
})
const loadConsolReport = contentLoaders.loadReport
const loadConsolNoteTree = contentLoaders.loadNoteTree
const clearEntityCache = contentLoaders.clearEntity

function consolReportRowClass({ row }: { row: any }) {
  if (row.is_total_row) return 'gt-total-row'
  return ''
}

function reportCellClassName({ rowIndex, columnIndex }: any) {
  const classes: string[] = []
  const selClass = consolCtx.cellClassName({ rowIndex, columnIndex })
  if (selClass) classes.push(selClass)
  const sheetKey = `report_${consolReportType.value}`
  const ccClass = consolComments.commentCellClass(sheetKey, rowIndex, columnIndex)
  if (ccClass) classes.push(ccClass)
  return classes.join(' ')
}

function reportColumnIndex(label: string): number {
  if (label === '行次') return 0
  if (label === '项目') return 1
  if (label === reportColumnLabels.value.current) return 2
  if (label === reportColumnLabels.value.prior) return 3
  return -1
}

function reportDrillTarget(row: any, column: any): ConsolDrillTarget | null {
  return createReportConsolDrillTarget(row, {
    label: column?.label,
    currentLabel: reportColumnLabels.value.current,
    priorLabel: reportColumnLabels.value.prior,
  }, {
    reportType: consolReportType.value,
    nodeKey: currentEntityNodeKey.value,
    accountCode: consolReportAddr.accountForRow(row),
  })
}

function onReportCellClick(row: any, column: any, _cell: HTMLElement, event: MouseEvent) {
  consolCtx.closeContextMenu()
  const rowIdx = consolReportRows.value.indexOf(row)
  const colIdx = reportColumnIndex(column.label)
  if (rowIdx < 0 || colIdx < 0) return
  const value = colIdx === 2 ? row.current_period_amount : colIdx === 3 ? row.prior_period_amount : row.row_name
  consolCtx.selectCell(rowIdx, colIdx, value, event.ctrlKey || event.metaKey, event.shiftKey)
  setConsolDrillTarget(consolCtx.selectedCells.value.length === 1 ? reportDrillTarget(row, column) : null)
}

function onReportCellContextMenu(row: any, column: any, _cell: HTMLElement, event: MouseEvent) {
  consolCtxMeasure.value = null
  const rowIdx = consolReportRows.value.indexOf(row)
  const colIdx = reportColumnIndex(column.label)
  if (rowIdx < 0 || colIdx < 0) return
  const value = colIdx === 2 ? row.current_period_amount : colIdx === 3 ? row.prior_period_amount : row.row_name
  // 经典方式点到选区外才改为单选；Excel / 单击编辑方式由内核在 contextmenu capture 阶段先选好。
  if (!consolCtx.kernelActive() && !consolCtx.isCellSelected(rowIdx, colIdx)) {
    consolCtx.selectCell(rowIdx, colIdx, value, false)
  }
  // 穿透目标永远冻结本次右键的格；即使右键发生在多选区第二行，也不读取 selectedCells[0]。
  const target = reportDrillTarget(row, column)
  setConsolDrillTarget(target)
  consolCtx.openContextMenu(event, target?.itemName || row.row_name || '', row)
}

function onConsolCtxCopy() {
  consolCtx.closeContextMenu()
  consolCtx.copySelectedValues()
  ElMessage.success('已复制')
}

function onConsolCtxDrillDown() {
  consolCtx.closeContextMenu()
  openCellDrillDown()
}

// ─── 数字溯源：调 lineage 端点展示 upstream/downstream ───
const consolTraceDialogVisible = ref(false)
const consolTraceLoading = ref(false)
const consolTraceResult = ref<{ upstream: any[]; downstream: any[] } | null>(null)

async function onConsolCtxCellTrace() {
  consolCtx.closeContextMenu()
  const row = consolCtx.contextMenu.rowData as any
  const objectType = row?.row_code ? 'report_row' : row?.standard_account_code ? 'tb_row' : null
  const objectId = row?.row_code || row?.standard_account_code
  if (!objectType || !objectId) {
    ElMessage.info('请在数据行上右键')
    return
  }
  consolTraceDialogVisible.value = true
  consolTraceLoading.value = true
  consolTraceResult.value = null
  try {
    const data: any = await api.get(
      `/api/projects/${projectId.value}/lineage`,
      { params: { object_type: objectType, object_id: objectId, direction: 'both', ...(objectType === 'tb_row' && year.value != null ? { year: year.value } : {}) } },
    )
    const upstream = data?.upstream || []
    const downstream = data?.downstream || []
    consolTraceResult.value = { upstream, downstream }
    if (!upstream.length && !downstream.length) {
      consolTraceDialogVisible.value = false
      ElMessage[data?.errors?.length ? 'warning' : 'info'](data?.errors?.[0]?.message || '该数字暂无溯源信息') // 子源失败如实说（R8.3）
    }
  } catch (e: any) {
    consolTraceDialogVisible.value = false
    handleApiError(e, '数字溯源')
  } finally {
    consolTraceLoading.value = false
  }
}

// 本页没有底稿渲染器，定位事件无人接收：按编码取本项目底稿实例打开编辑器（deepLinkEntryGuard）；非底稿节点不出「定位」
async function onConsolTraceLocate(node: any) {
  consolTraceDialogVisible.value = false
  const reason = await openWorkpaperCell(router, { projectId: projectId.value, wpId: node?.wp_id, wpCode: node?.wp_code, sheet: node?.sheet_name, cell: node?.cell_ref })
  if (reason) ElMessage.warning(reason)
}

// ─── 右键业务动作（与单体报表右键对齐，spec consol-five-feature-closure R5） ─────────────
const CONSOL_CELL_ACTIONS: ReadonlyArray<{ kind: ConsolCellAction; icon: string; label: string }> = [
  { kind: 'entries', icon: '🧾', label: '查看抵销分录' }, { kind: 'individual', icon: '🏢', label: '各企业个别数' },
  { kind: 'note', icon: '📝', label: '跳转合并附注' }, { kind: 'worksheet', icon: '📂', label: '打开合并底稿页签' },
  { kind: 'formula', icon: 'ƒ', label: '查看公式来源' },
]
const consolCtxMeasure = ref<ConsolTrialColumnKey | null>(null)
const consolRowDrillRef = ref<InstanceType<typeof ConsolRowDrillDialog> | null>(null)
const standaloneNotePickerRef = ref<InstanceType<typeof ConsolStandaloneNotePicker> | null>(null)
const consolFormula = reactive({ visible: false, code: '', label: '' })
const consolCellActions = useConsolCellActions({
  projectId: () => projectId.value, year: effectiveConsolYear, row: () => consolCtx.contextMenu.rowData,
  measure: () => (activeTab.value === 'consol_tb' ? consolCtxMeasure.value : null),
  reportType: () => (activeTab.value === 'consol_tb' ? consolTbType.value : consolReportType.value),
  nodeKey: () => (activeTab.value === 'consol_tb' ? consolTbNodeKey.value : currentEntityNodeKey.value),
  noteTree: consolNoteTree, drill: () => consolRowDrillRef.value,
  openNoteSection: async (s) => { activeTab.value = 'consol_note'; await loadConsolNoteTree(); await nextTick(); return onNoteNodeClick(s) },
  openWorksheet: async (sheet) => { activeTab.value = 'worksheets'; await nextTick(); return consolWorksheetTabsRef.value?.requestSheetChange(sheet) },
  openFormulaSource: (code, label) => Object.assign(consolFormula, { visible: true, code, label }),
})
function onConsolCellAction(kind: ConsolCellAction) {
  consolCtx.closeContextMenu()
  void consolCellActions.run(kind)
}
/** 各企业个别数 ⇒ 打开该企业单体报表并定位本行（单体报表页读 ?tab=&highlight=） */
function onOpenStandaloneReport(t: { projectId: string; reportType: string; rowCode: string }) {
  const year = effectiveConsolYear()
  router.push({ path: `/projects/${t.projectId}/reports`, query: { tab: t.reportType, highlight: t.rowCode, ...(year == null ? {} : { year: String(year) }) } })
}
async function onConsolCellDetailNavigate(uri: string) {
  consolFormula.visible = false
  const reason = await navigateCellDetailUri(router, projectId.value, uri)
  if (reason) ElMessage.warning(reason)
}

function onConsolCtxFormula() {
  consolCtx.closeContextMenu()
  onOpenFormula()
}

// 共用菜单固定有「数字信任度」：原先合并页没接，点了没反应、菜单也不关
const consolTrustPanelRef = ref<InstanceType<typeof TrustScorePanel> | null>(null)
function onConsolCtxTrustScore() {
  consolCtx.closeContextMenu()
  const row = consolCtx.contextMenu.rowData as any
  const reportType = activeTab.value === 'consol_tb' ? consolTbType.value : consolReportType.value
  const context = row?.row_code ? `report:${reportType}|${row.row_code}`
    : row?.standard_account_code ? `tb:${row.standard_account_code}` : ''
  if (!context) { ElMessage.info('请在数据行上右键'); return }
  consolTrustPanelRef.value?.open(context)
}

function onConsolCtxSum() {
  consolCtx.closeContextMenu()
  const sum = consolCtx.sumSelectedValues()
  ElMessage.info(`选中 ${consolCtx.selectedCells.value.length} 格，合计：${fmtAmt(sum)}`)
}

function onConsolCtxCompare() {
  consolCtx.closeContextMenu()
  if (consolCtx.selectedCells.value.length < 2) return
  const vals = consolCtx.selectedCells.value.map(c => Number(c.value) || 0)
  const diff = vals[0] - vals[1]
  ElMessage.info(`差异：${fmtAmt(diff)}`)
}

async function exportConsolReport() {
  const exportYear = effectiveEntityYear()
  if (exportYear == null) { ElMessage.warning(MISSING_AUDIT_YEAR_MESSAGE); return }
  if (publishedNode.exportBlockedReason.value || !consolReportRunId.value) {
    ElMessage.warning(publishedNode.exportBlockedReason.value || '实时预览不能正式导出，请切换到“正式结果”并完成更新合并结果')
    return
  }
  consolReportExporting.value = true
  try {
    const artifact = await createConsolArtifact(
      projectId.value, exportYear, consolReportRunId.value, 'report_excel',
    )
    if (artifact.status !== 'ready') {
      ElMessage.info('正式报表文件正在生成，请稍后重试')
      return
    }
    await downloadFile(consolArtifactDownloadUrl(projectId.value, exportYear, artifact.id), {
      fileName: artifact.file_name || `合并正式报表_${exportYear}.xlsx`,
    })
  } catch (e) {
    handleApiError(e, '导出合并正式报表')
  } finally {
    consolReportExporting.value = false
  }
}

function _getConsolReportConfigData(): Record<string, any> {
  return { rows: consolReportRows.value, template_type: consolReportTemplateType.value, report_type: consolReportType.value }
}

function _onConsolReportTemplateApplied(_data: Record<string, any>) {
  loadConsolReport()
}

// ─── 附注全审（delegated to ConsolNoteTab, kept for TB audit reuse） ─────────
const noteAuditResults = ref<any[]>([])
const noteAuditSummary = reactive({ totalSections: 0, totalChecks: 0, passCount: 0, errorCount: 0, warnCount: 0 })
const showNoteAuditDialog = ref(false)
const _noteAuditLoading = ref(false)

function _auditRowClass({ row }: { row: any }) {
  if (row.level === 'error') return 'gt-audit-row-error'
  if (row.level === 'warn') return 'gt-audit-row-warn'
  return ''
}

function _getConsolNoteConfigData(): Record<string, any> {
  return { template_type: consolNoteTemplateType.value }
}

function _onConsolNoteTemplateApplied(_data: Record<string, any>) {
  loadConsolNoteTree()
}

// Delegate note node click to child component
function onNoteNodeClick(data: any) {
  return consolNoteTabRef.value?.onNoteNodeClick?.(data)
}

// noteTreeSearch/noteTreeRef kept for compatibility but search moved to ConsolCatalog


// 中栏企业树选择节点（含右键「查看报表 / 查看附注」）：一律切为当前节点（差额户不再自动弹抽屉，R7.2）
async function onConsolTreeSelect(data: ConsolTreeSelectPayload) {
  if (!data) return
  const node = findNodeByKey(groupTree.value[0], data.nodeKey)
  if (!node) return
  const tab = data.isReport ? 'consol_report' : data.switchTab
  if (!(await setCurrentNode(node, {
    reload: !tab || tab === activeTab.value,
    force: Boolean(data.isReport),
    reportType: data.isReport ? data.reportType : undefined,
  }))) return
  if (tab && tab !== activeTab.value) activeTab.value = tab
}

/** 中栏右键 / 上下文条「📝 差额分录」：打开差额户的分录面板（并切为当前节点） */
async function onOpenElimPanelEvent(payload: { nodeKey: string }) {
  const node = findNodeByKey(groupTree.value[0], payload?.nodeKey)
  if (!node || !isElimNode(node)) return
  if (await setCurrentNode(node)) openElimPanel(node)
}

/** 企业树变化（推送完成 / 分录变化 / 范围变化）⇒ 通知中栏重读（版本标签、结构变化提示、诊断） */
function notifyTreeChanged() {
  eventBus.emit('consol-refresh-done', { projectId: String(projectId.value || ''), year: effectiveConsolYear() })
}

// route.query.tab 别名 → 真实 el-tab-pane name（A3 中控台 route: chip 跳转用）
const TAB_ALIAS: Record<string, string> = {
  scope: 'structure',
  structure: 'structure',
  eliminations: 'worksheets',
  'internal-trade': 'worksheets',
  worksheets: 'worksheets',
  trial: 'consol_tb',
  consol_tb: 'consol_tb',
  report: 'consol_report',
  consol_report: 'consol_report',
  notes: 'consol_note',
  consol_note: 'consol_note',
}

function syncTabFromQuery() {
  const q = route.query.tab
  if (typeof q === 'string' && TAB_ALIAS[q]) {
    activeTab.value = TAB_ALIAS[q]
  }
}

onMounted(async () => {
  window.addEventListener('beforeunload', onConsolBeforeUnload)
  syncTabFromQuery()
  updateConsolEquityTableHeight()
  window.addEventListener('resize', updateConsolEquityTableHeight)
  await loadProjectInfo()
  // 默认合并主体为项目本身（集团层面）；树加载后原子提交后端根节点稳定身份。
  commitResolvedNode(null)
  eventBus.on('consol-current-node-request', broadcastCurrentNode)
  await loadGroupTree()
  // 就绪门：带 ?tab= 进入时，树与年度就绪后才加载当前页（R7.4）
  loadActiveTabContent()
  bindConsolPushEvents()
  await loadConsolPushStatus()
  // 项目看板「合并全量刷新」带 autoRefresh=1 进入：自动提交一次全量刷新，并清掉参数避免刷新页面重复触发
  if (route.query.autoRefresh === '1') {
    const { autoRefresh: _drop, ...rest } = route.query
    void router.replace({ path: route.path, query: rest })
    void onRefreshAll()
  }
  // P3 防误用标记：获取模块开发状态
  try {
    const status = await api.get(`/api/consolidation/${projectId.value}/module-status`)
    // dev_mode banner removed — module is production-ready
  } catch {
    // 静默忽略（端点不可用时不影响页面）
  }
  eventBus.on('consol-tree-select', onConsolTreeSelect)
  eventBus.on('consol-catalog-select', onConsolCatalogSelect)
  eventBus.on('consol-refresh-entity', onConsolRefreshEntity)
  eventBus.on('consol-open-scope-confirm', openScopeDialog)
  eventBus.on('consol-open-elim-panel', onOpenElimPanelEvent)
  eventBus.on('consol-request-push', queueConsolPush)
  // 自动建树 5.3：监听 CONSOL_SCOPE_CHANGED（SSE）→ 自动刷新企业树（ADR-CONSOL-303）
  consolEvents.onAnyEvent(onConsolScopeChanged)
})

onUnmounted(() => {
  window.removeEventListener('beforeunload', onConsolBeforeUnload)
  workspaceGuard.cancelPending()
  window.removeEventListener('resize', updateConsolEquityTableHeight)
  eventBus.off('consol-tree-select', onConsolTreeSelect)
  eventBus.off('consol-catalog-select', onConsolCatalogSelect)
  eventBus.off('consol-refresh-entity', onConsolRefreshEntity)
  eventBus.off('consol-open-scope-confirm', openScopeDialog)
  eventBus.off('consol-open-elim-panel', onOpenElimPanelEvent)
  eventBus.off('consol-request-push', queueConsolPush)
  eventBus.off('consol-current-node-request', broadcastCurrentNode)
  treeRequestGuard.abort()
  contentLoaders.clearAll()
  resetConsolDrillDown()
  refreshTracking.stop()
  stopConsolPushEvents()
})

// 监听树形节点刷新事件
async function onConsolRefreshEntity(detail: ConsolRefreshEntityPayload) {
  if (!detail) return
  const { nodeKey, types } = detail
  const noteSection = captureCurrentNoteSection()

  const entityNode = resolveRefreshedConsolNode(groupTree.value[0], nodeKey)
  if (!entityNode || !(await setCurrentNode(entityNode, { reload: false, force: true }))) return
  await nextTick()

  // 清除该节点的缓存
  clearEntityCache(nodeKey, types)

  // 按选择的类型强制刷新
  const hasReports = types.includes('all_reports') || types.some(t =>
    ['balance_sheet','income_statement','cash_flow_statement','equity_statement','cash_flow_supplement','impairment_provision'].includes(t)
  )
  if (hasReports) {
    const specificReport = types.find(t => t !== 'all_reports' && t !== 'notes' && t !== 'worksheet' &&
      ['balance_sheet','income_statement','cash_flow_statement','equity_statement','cash_flow_supplement','impairment_provision'].includes(t))
    if (specificReport) consolReportType.value = specificReport
    loadConsolReport(true)
  }
  if (types.includes('notes')) {
    await loadConsolNoteTree(true)
    if (noteSection?.section_id) {
      await consolNoteTabRef.value?.onNoteNodeClick?.(noteSection)
    }
  }
}

// 监听四栏 catalog 选择事件
async function onConsolCatalogSelect(data: ConsolCatalogSelectPayload) {
  if (!data) return
  if (data.type === 'report' && data.reportType) {
    const alreadyOnReport = activeTab.value === 'consol_report'
    consolReportType.value = data.reportType
    if (data.standard) consolReportTemplateType.value = data.standard
    activeTab.value = 'consol_report'
    if (alreadyOnReport) await loadConsolReport()
  } else if (data.type === 'note' && data.sectionId) {
    userNavigationEpoch += 1
    if (data.standard) consolNoteTemplateType.value = data.standard
    activeTab.value = 'consol_note'
    // 父页是 catalog 唯一消费入口；等待 Tab 和 standard props 提交后只导航一次。
    await nextTick()
    await onNoteNodeClick({ section_id: data.sectionId, title: data.title })
  } else if (data.type === 'refresh-all') {
    // 全部刷新：报表+目录+当前章节
    reloadConsolReportView()
    await loadConsolNoteTree()
    const section = consolNoteTabRef.value?.selectedNoteSection
    if (section?.section_id) {
      consolNoteTabRef.value?.onNoteNodeClick({ section_id: section.section_id, title: section.title })
    }
  } else if (data.type === 'refresh-report' && data.reportType) {
    // 刷新单个报表
    consolReportType.value = data.reportType
    activeTab.value = 'consol_report'
    reloadConsolReportView()
  } else if (data.type === 'refresh-note' && data.sectionId) {
    // 刷新单个附注：加载目录后重读指定章节
    activeTab.value = 'consol_note'
    await loadConsolNoteTree()
    onNoteNodeClick({ section_id: data.sectionId, title: data.title })
  }
}

/**
 * 就绪门（spec consol-autotree-linkage-closure R7.4）：企业树与审计年度就绪前不取数 ——
 * 带 ?tab= 直接进入时，原先在树加载前就发 `reports/{pid}/null` ⇒ 422 且不再重试。就绪后由 onMounted 补加载当前页。
 */
const consolContentReady = computed(() => groupTreeLoaded.value && Boolean(projectId.value && effectiveConsolYear()))

function loadActiveTabContent(tab = activeTab.value) {
  if (!consolContentReady.value) return
  // 差额表读时计算：每次进入都按最新分录与子企业数据重读
  if (tab === 'consol_report') reloadConsolReportView()
  if (tab === 'consol_note' && !consolNoteTree.value.length) loadConsolNoteTree()
  // 试算页读时计算：每次进入都按最新分录与子企业数据重读
  if (tab === 'consol_tb') loadConsolTb()
}

watch(activeTab, (tab) => {
  // 进入合并附注页自动显示附注目录（四栏，R7.5）；布局只转发一次给目录（_relayed），不再自我重发
  if (tab === 'consol_note') eventBus.emit('four-col-switch', { tab: 'notes' })
  loadActiveTabContent(tab)
})

// 穿透目标绑定创建它的完整视图上下文；任何维度变化都关闭旧弹窗并使飞行中响应失效。
watch([
  () => projectId.value,
  () => effectiveConsolYear(),
  () => activeTab.value,
  () => consolReportType.value,
  () => currentEntityNodeKey.value,
  () => consolTbType.value,
  () => consolTbNodeKey.value,
  () => consolReportView.value,
], resetConsolDrillDown)

let routeScopeSequence = 0
async function reloadRouteScope() {
  const sequence = ++routeScopeSequence
  treeRefreshSequence += 1; treeRefreshing.value = false; pushStatusSequence += 1
  refreshTracking.stop(); refreshSubmitSequence += 1
  refreshProgress.visible = false; refreshAllLoading.value = false
  reaggregateLoading.value = false; reaggregateSubmitSequence += 1
  reaggregateJobId.value = ''; reaggregateContext.value = null
  consolPushStatus.value = null; consolPushFailure.value = ''; consolStale.value = false
  treeRequestGuard.abort()
  contentLoaders.resetScope()
  groupTree.value = []; treeYear.value = null; groupTreeLoaded.value = false
  commitResolvedNode(null)
  projectInfo.clientName = ''; projectInfo.year = null
  if (!(await loadProjectInfo()) || sequence !== routeScopeSequence) return
  commitResolvedNode(null)
  if (!(await loadGroupTree()) || sequence !== routeScopeSequence) return
  loadActiveTabContent()
}

watch(() => [projectId.value, year.value] as const, ([pid, routeYear], old) => {
  if (!pid || (old && old[0] === pid && old[1] === routeYear)) return
  void reloadRouteScope()
})

watch(() => [projectId.value, effectiveConsolYear()] as const, ([pid, y], old) => {
  if (!pid || !y || (old && old[0] === pid && old[1] === y)) return
  contentLoaders.resetScope()
  bindConsolPushEvents()
  loadConsolPushStatus()
})

// 在合并页内通过 route: chip 二次跳转（query.tab 变化但组件不重挂载）时同步 Tab
watch(() => route.query.tab, syncTabFromQuery)
</script>

<style>
/* 全局：确保 MessageBox 和 Select 下拉在所有弹窗之上 */
.el-overlay.is-message-box { z-index: 10010 !important; }
.el-select__popper { z-index: 10005 !important; }
</style>

<style scoped>
.gt-consol { padding: 12px; overflow: hidden; }
.gt-consol-tabs { margin-top: 8px; }

.gt-consol-content {
  min-width: 0;
  overflow: hidden;
  min-height: calc(100vh - 200px);
}
.gt-consol-prior-blank { font-size: var(--gt-font-size-xs); color: var(--gt-color-wheat); cursor: help; }

.gt-tab-content { padding: var(--gt-space-3) 0; }

/* 共享工具栏样式（试算表/报表/集团架构通用） */
.gt-ctb-toolbar {
  display: flex; align-items: center; justify-content: space-between;
  padding: 8px 12px; margin-bottom: 8px;
  background: var(--gt-color-bg-elevated, #faf9fd);
  border: 1px solid var(--gt-color-border-light, #f0f0f5);
  border-radius: var(--gt-radius-md, 8px);
}
.gt-ctb-toolbar-left, .gt-ctb-toolbar-right {
  display: flex; align-items: center; gap: 6px; flex-wrap: wrap;
}
.gt-ctb-sep {
  display: inline-block; width: 1px; height: 20px;
  background: var(--gt-color-border, #e5e5ea); margin: 0 4px;
}
.gt-run-meta { font-size: var(--gt-font-size-xs); color: var(--gt-color-text-secondary); cursor: help; }

.gt-structure-layout { display: flex; gap: 24px; }
.gt-structure-tree { flex: 1; min-width: 300px; }
.gt-structure-card { width: 320px; flex-shrink: 0; }
.gt-tree-node { display: flex; align-items: center; }
.gt-consol-diag-list { margin: 4px 0 0; padding-left: 18px; font-size: var(--gt-font-size-xs); line-height: 1.7; }
.gt-consol-diag--info { color: var(--gt-color-text-secondary); }

/* ── 组织结构图 ── */
.org-chart-wrapper {
  overflow: auto; padding: 20px; min-height: 300px;
  background: linear-gradient(135deg, #fafafa 0%, #f5f3f8 100%);
  border: 1px solid var(--gt-color-border-purple); border-radius: 10px;
  transition: transform 0.2s ease;
}
/* 内容宽于容器时按内容撑宽（向右溢出可滚动）；居中只在内容窄于容器时生效，否则左侧节点会溢出到滚动不到的负区 */
.org-chart { display: flex; justify-content: center; width: max-content; min-width: 100%; }
.org-detail-card {
  position: fixed; bottom: 20px; right: 20px; z-index: 100;
  background: var(--gt-color-bg-white); border: 1px solid var(--gt-color-border-purple); border-radius: 10px;
  padding: 14px 18px; box-shadow: 0 4px 20px rgba(75,45,119,0.12);
  min-width: 200px; max-width: 280px;
}

/* ── 合并报表左右布局 ── */
.gt-report-layout { display: flex; gap: 0; height: calc(100vh - 200px); margin: -12px 0; }
.gt-report-nav {
  width: 240px; flex-shrink: 0; background: var(--gt-color-bg); border-right: 1px solid var(--gt-color-border-purple);
  display: flex; flex-direction: column; overflow: hidden;
}
.gt-report-nav-header {
  padding: 10px 12px; border-bottom: 1px solid var(--gt-color-border-purple); display: flex;
  justify-content: space-between; align-items: center; flex-shrink: 0;
}
.gt-report-tree { flex: 1; overflow-y: auto; padding: 6px; }
.gt-report-tree-node { display: flex; align-items: center; font-size: var(--gt-font-size-xs); }
.gt-report-tree-node--diff { color: var(--gt-color-wheat); font-style: italic; }

/* 报表类型切换栏（底部） */
.gt-report-type-bar {
  display: flex; flex-wrap: wrap; gap: 4px; padding: 8px; border-top: 1px solid var(--gt-color-border-purple);
  background: var(--gt-color-primary-bg); flex-shrink: 0;
}
.gt-report-type-item {
  display: flex; align-items: center; gap: 3px; padding: 4px 8px; border-radius: 4px;
  cursor: pointer; font-size: var(--gt-font-size-xs); color: var(--gt-color-text-secondary); transition: all 0.15s;
}
.gt-report-type-item:hover { background: rgba(75,45,119,0.06); }
.gt-report-type-item--active { background: var(--gt-color-primary); color: var(--gt-color-text-inverse); }

.gt-report-nav-list { flex: 1; overflow-y: auto; padding: 8px; }
.gt-report-content { flex: 1; min-width: 0; padding: 12px 16px; overflow: auto; }

/* ── 合并报表/附注内容区工具栏 ── */
.gt-report-toolbar {
  display: flex; align-items: center; justify-content: space-between;
  margin-bottom: 10px; gap: 8px;
}
.gt-report-title {
  margin: 0; font-size: var(--gt-font-size-sm); font-weight: 600; color: var(--gt-color-text-primary);
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.gt-report-actions { display: flex; gap: 6px; flex-shrink: 0; }

/* 当前合并主体标识 */
.gt-entity-badge {
  display: inline-block; padding: 2px 8px; margin-right: 6px;
  background: linear-gradient(135deg, #4b2d77, #7c5caa); color: #fff;
  border-radius: 4px; font-size: var(--gt-font-size-xs); font-weight: 600; white-space: nowrap;
  vertical-align: middle;
}

/* 报表类型标签切换（紧凑） */
.gt-report-type-tabs {
  display: flex; align-items: center; justify-content: space-between;
  margin-bottom: 10px; border-bottom: 2px solid var(--gt-color-border-purple);
}
.gt-report-type-tabs-left {
  display: flex; gap: 0;
}
.gt-report-type-tag {
  padding: 8px 20px; font-size: var(--gt-font-size-sm); color: var(--gt-color-text-secondary); cursor: pointer;
  border-bottom: 2px solid transparent; margin-bottom: -2px;
  transition: all 0.15s; white-space: nowrap; user-select: none;
  letter-spacing: 0.5px;
}
.gt-report-type-tag:hover { color: #4b2d77; background: rgba(75,45,119,0.04); border-radius: 6px 6px 0 0; }
.gt-report-type-tag--active {
  color: var(--gt-color-primary); font-weight: 600;
  border-bottom-color: var(--gt-color-primary);
  background: rgba(75,45,119,0.03); border-radius: 6px 6px 0 0;
}

/* ── 合并报表表格紧凑样式 ── */
.gt-consol-report-table :deep(.el-table__row td) {
  height: 32px; line-height: 1.3;
}
.gt-consol-report-table :deep(.el-table__header th) {
  height: 34px;
}

/* ── 合并报表 el-table 行样式 ── */
:deep(.gt-cm-total-row td) { font-weight: 700; background: var(--gt-color-primary-bg) !important; }
:deep(.gt-cm-category td) { font-weight: 600; color: var(--gt-color-primary); }
.gt-tb-editable { cursor: text; border-bottom: 1px dashed var(--gt-color-border, #e5e5ea); padding: 2px 6px; border-radius: 2px; display: inline-block; min-width: 70px; text-align: right; }
.gt-tb-editable:hover { background: var(--gt-color-primary-bg, #f4f0fa); }
.gt-tb-audited { font-weight: 700; color: #4b2d77; background: rgba(75,45,119,0.06); }

/* 审核结果行样式 */
:deep(.gt-audit-row-error td) { background: var(--gt-bg-danger) !important; }
:deep(.gt-audit-row-warn td) { background: var(--gt-bg-warning) !important; }


</style>

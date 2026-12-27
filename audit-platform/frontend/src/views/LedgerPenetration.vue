<template>
  <div class="gt-penetration" :class="{ 'gt-penetration--fullscreen': isFullscreen }" ref="penetrationRef">
    <!-- 全屏模式下的退出提示 -->
    <!-- 账套信息栏 -->
    <div class="gt-ledger-header">
      <div class="gt-ledger-title">
        <el-tag size="large" type="warning" effect="dark" style="font-size: var(--gt-font-size-xl); padding: 8px 20px; font-weight: 600">{{ currentProject?.name || currentProject?.client_name || '—' }}</el-tag>
      </div>
      <div class="gt-ledger-switches">
        <el-select
          v-model="selectedProjectId"
          size="small"
          style="width: 200px"
          placeholder="切换单位"
          @change="onProjectChange"
        >
          <el-option
            v-for="p in projectList"
            :key="p.id"
            :label="`${p.client_name || p.name}`"
            :value="p.id"
          />
        </el-select>
        <el-select
          v-model="selectedYear"
          size="small"
          style="width: 100px"
          placeholder="年度"
          @change="onYearChange"
        >
          <el-option v-for="y in yearOptions" :key="y" :value="y">
            <span>{{ y }}年</span>
            <el-tag v-if="availableYearsSet.has(y)" size="small" type="success" style="margin-left: 6px; transform: scale(0.85)">有数据</el-tag>
            <el-tag v-else-if="siblingYearMap[y]" size="small" type="warning" style="margin-left: 6px; transform: scale(0.85)">{{ siblingYearMap[y] }}</el-tag>
          </el-option>
        </el-select>
        <el-button size="small" @click="goToImport">
          <el-icon style="margin-right: 2px"><Upload /></el-icon> 导入数据
        </el-button>
        <el-button size="small" plain @click="goToImportHistory">导入历史</el-button>
        <el-button size="small" plain @click="dataManagerVisible = true">
          <el-icon style="margin-right: 2px"><Setting /></el-icon> 数据管理
        </el-button>
        <el-button size="small" @click="runValidation" :loading="validating" type="warning" plain>
          <el-icon style="margin-right: 2px"><Warning /></el-icon> 数据校验
        </el-button>
        <el-button size="small" @click="runDedup" :loading="deduping" type="danger" plain>
          <el-icon style="margin-right: 2px"><Delete /></el-icon> 数据去重
        </el-button>
      </div>
    </div>

    <!-- 面包屑导航 -->
    <div class="gt-breadcrumb">
      <span
        v-for="(crumb, i) in breadcrumbs"
        :key="i"
        class="gt-crumb"
        :class="{ 'gt-crumb--active': i === breadcrumbs.length - 1 }"
        @click="navigateTo(i)"
      >
        {{ crumb.label }}
        <span v-if="i < breadcrumbs.length - 1" class="gt-crumb-sep">/</span>
      </span>
    </div>

    <!-- ═══ 第一层：账簿查询 / 辅助余额表 ═══ -->
    <template v-if="currentLevel === 'balance'">
      <!-- Tab 切换 -->
      <div class="gt-balance-tabs">
        <span
          class="gt-balance-tab"
          :class="{ 'gt-balance-tab--active': balanceTab === 'account' }"
          @click="switchToAccountTab"
        >科目余额表</span>
        <span
          class="gt-balance-tab"
          :class="{ 'gt-balance-tab--active': balanceTab === 'aux' }"
          @click="switchToAuxTab"
        >辅助余额表</span>
        <span
          class="gt-balance-tab"
          :class="{ 'gt-balance-tab--active': balanceTab === 'ledger' }"
          @click="switchToLedgerTab"
        >序时账</span>
        <span
          class="gt-balance-tab"
          :class="{ 'gt-balance-tab--active': balanceTab === 'aux_detail' }"
          @click="switchToAuxDetailTab"
        >辅助明细账</span>
      </div>

      <!-- 账簿查询筛选栏 -->
      <div v-if="balanceTab === 'account'" class="gt-filter-row">
        <el-input
          v-model="searchKeyword"
          placeholder="搜索科目编号或名称..."
          size="small"
          clearable
          :prefix-icon="Search"
          style="width: 200px"
        />
        <el-select v-model="balanceFilter" size="small" style="width: 180px" placeholder="数据筛选">
          <el-option label="全部科目" value="all" />
          <el-option label="期末有数" value="closing" />
          <el-option label="期初有数" value="opening" />
          <el-option label="期初+期末都有数" value="both" />
          <el-option label="全部有数（期初+变动+期末）" value="all_nonzero" />
          <el-option label="本期有变动" value="changed" />
          <el-option label="借方有发生额" value="debit" />
          <el-option label="贷方有发生额" value="credit" />
          <el-option label="仅一级科目" value="level1" />
        </el-select>
        <el-button size="small" :type="treeMode ? 'primary' : ''" @click="treeMode = !treeMode">
          {{ treeMode ? '扁平视图' : '树形视图' }}
        </el-button>
        <el-button v-if="treeMode" size="small" @click="toggleExpandAll">
          {{ allExpanded ? '全部收起' : '全部展开' }}
        </el-button>
        <div class="gt-filter-spacer" />
        <el-tag type="info" size="small">账簿查询</el-tag>
        <!-- R8 / AC-14：数据集单位三态（存储单位 / 历史声明 / 未确认）。
             只有 normalized_v1 显示「存储单位：元」+ 因子，其余按 design 文案显示。 -->
        <el-tag
          size="small"
          :type="_ledgerDatasetClassification === 'normalized_v1' ? 'success' : 'info'"
          :title="datasetUnitTitle"
          data-testid="ledger-dataset-unit"
        >{{ datasetUnitLabel }}</el-tag>
        <el-select v-model="displayUnit" size="small" style="width: 100px" title="金额显示单位">
          <el-option label="元" value="yuan" />
          <el-option label="万元" value="wan" />
          <el-option label="千元" value="qian" />
        </el-select>
        <el-tag size="small">{{ filteredFlatCount }} / {{ balanceData.length }}</el-tag>
        <el-button size="small" @click="refresh" :loading="loading">刷新</el-button>
        <el-button size="small" plain @click="copySelectedRows" :disabled="selectedRows.length === 0" title="复制选中行到剪贴板">复制选中</el-button>
        <el-button size="small" plain @click="exportBalanceExcel">导出Excel</el-button>
        <el-button size="small" plain @click="toggleFullscreen" :title="isFullscreen ? '退出全屏' : '全屏查看'">
          {{ isFullscreen ? '退出全屏' : '全屏' }}
        </el-button>
      </div>

      <!-- 空状态 -->
      <div v-if="balanceTab === 'account' && !loading && balanceData.length === 0" class="gt-empty-state">
        <template v-if="isImportActive">
          <div style="font-size: 32px /* allow-px: special */; margin-bottom: 12px">⏳</div>
          <p style="font-size: var(--gt-font-size-base); color: var(--gt-color-primary); font-weight: 500">数据处理中...</p>
          <p style="font-size: var(--gt-font-size-sm); color: var(--gt-color-info)">后台正在导入账套数据，完成后此处将自动显示。可在顶栏查看进度。</p>
          <el-button size="small" style="margin-top: 12px" @click="refresh">刷新查看</el-button>
        </template>
        <template v-else>
          <el-empty description="暂无账套数据，请先导入账套" :image-size="120">
            <div style="display: flex; flex-direction: column; align-items: center; gap: 8px">
              <el-button type="primary" @click="navigateToLedgerImport">
                <el-icon style="margin-right: 4px"><Upload /></el-icon> 前往导入账套
              </el-button>
              <p style="font-size: var(--gt-font-size-sm); color: var(--gt-color-text-placeholder); margin: 0">
                支持上传包含科目余额表和序时账的 Excel/CSV 文件
              </p>
            </div>
          </el-empty>
        </template>
      </div>

      <!-- 余额表 -->
      <el-table
        v-if="balanceTab === 'account' && balanceData.length > 0"
        ref="balanceTableRef"
        :data="treeMode ? treeBalance : filteredBalance"
        :row-key="treeMode ? 'account_code' : undefined"
        :tree-props="treeMode ? { children: 'children' } : undefined"
        :default-expand-all="false"
        border
        size="small"
        class="gt-account-balance-table"
        :max-height="tableHeight"
        style="width: 100%"
        highlight-current-row
        @row-dblclick="drillToLedger"
        @row-contextmenu="onRowContextMenu"
        @selection-change="onSelectionChange"
        :row-style="balanceRowStyle"
        :indent="24"
      >
        <el-table-column type="selection" width="40" align="center" />
        <el-table-column prop="account_code" label="科目编号" width="200" sortable>
          <template #default="{ row }">
            <span class="gt-link gt-amt" @click.stop="drillToLedger(row)">{{ row.account_code }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="account_name" label="科目名称" min-width="180" show-overflow-tooltip />
        <el-table-column label="方向" width="60" align="center">
          <template #default="{ row }">
            {{ resolveDir(row, 'opening') }}
          </template>
        </el-table-column>
        <el-table-column prop="opening_balance" label="期初余额" width="200" min-width="180" align="right" sortable :sort-method="numericSortMethod('opening_balance')">
          <template #default="{ row }">
            <el-tooltip v-if="balanceTip(row, 'opening')" :content="balanceTip(row, 'opening')" placement="top" :show-after="200">
              <span class="gt-tip-wrap"><GtAmountCell :value="row.opening_balance" /></span>
            </el-tooltip>
            <GtAmountCell v-else :value="row.opening_balance" />
          </template>
        </el-table-column>
        <el-table-column prop="debit_amount" label="借方发生额" width="200" min-width="180" align="right" sortable :sort-method="numericSortMethod('debit_amount')">
          <template #default="{ row }"><GtAmountCell :value="row.debit_amount" /></template>
        </el-table-column>
        <el-table-column prop="credit_amount" label="贷方发生额" width="200" min-width="180" align="right" sortable :sort-method="numericSortMethod('credit_amount')">
          <template #default="{ row }"><GtAmountCell :value="row.credit_amount" /></template>
        </el-table-column>
        <el-table-column label="方向" width="60" align="center">
          <template #default="{ row }">
            {{ resolveDir(row, 'closing') }}
          </template>
        </el-table-column>
        <el-table-column prop="closing_balance" label="期末余额" width="200" min-width="180" align="right" sortable :sort-method="numericSortMethod('closing_balance')">
          <template #default="{ row }">
            <el-tooltip v-if="balanceTip(row, 'closing')" :content="balanceTip(row, 'closing')" placement="top" :show-after="200">
              <span class="gt-tip-wrap"><GtAmountCell :value="row.closing_balance" :clickable="true" @click="drillToLedger(row)" /></span>
            </el-tooltip>
            <GtAmountCell v-else :value="row.closing_balance" :clickable="true" @click="drillToLedger(row)" />
          </template>
        </el-table-column>
      </el-table>

      <!-- ═══ 辅助余额表视图 ═══ -->
      <div v-if="balanceTab === 'aux'">
        <!-- 控制区域（可折叠） -->
        <div class="gt-aux-toolbar">
          <div class="gt-aux-toolbar-header">
            <el-select v-model="displayUnit" size="small" style="width: 100px" title="金额显示单位">
              <el-option label="元" value="yuan" />
              <el-option label="万元" value="wan" />
              <el-option label="千元" value="qian" />
            </el-select>
            <el-tag size="small">{{ auxDisplayCount }} / {{ auxTotalRecords }}</el-tag>
            <el-button size="small" :type="auxTreeMode ? 'primary' : ''" @click="toggleAuxTreeMode">
              {{ auxTreeMode ? '扁平视图' : '树形视图' }}
            </el-button>
            <el-button size="small" :type="auxSummaryOnly ? 'warning' : ''" @click="onToggleSummaryOnly">
              {{ auxSummaryOnly ? '显示明细' : '仅小计' }}
            </el-button>
            <el-button v-if="auxTreeMode" size="small" @click="toggleAuxExpandAll">
              {{ auxAllExpanded ? '全部收起' : '全部展开' }}
            </el-button>
            <div class="gt-filter-spacer" />
            <el-button size="small" @click="loadAllAuxBalance" :loading="loading">刷新</el-button>
            <el-button size="small" plain @click="copySelectedRows" :disabled="selectedRows.length === 0" title="复制选中行到剪贴板">复制选中</el-button>
            <el-button size="small" plain @click="exportAuxBalanceExcel">导出Excel</el-button>
            <el-button size="small" plain @click="toggleFullscreen" :title="isFullscreen ? '退出全屏' : '全屏查看'">{{ isFullscreen ? '退出全屏' : '全屏' }}</el-button>
            <el-button size="small" text @click="auxToolbarCollapsed = !auxToolbarCollapsed" style="padding: 4px 6px; min-width: auto">
              {{ auxToolbarCollapsed ? '展开筛选 ▼' : '收起筛选 ▲' }}
            </el-button>
          </div>

          <div v-show="!auxToolbarCollapsed">
            <div class="gt-filter-row" style="margin-top: 6px">
              <el-input
                v-model="auxSearchKeyword"
                placeholder="搜索科目、辅助名称或编码..."
                size="small"
                clearable
                :prefix-icon="Search"
                style="width: 220px"
                @input="onAuxSearchInput"
                @clear="onAuxSearchInput"
              />
              <el-select v-model="auxFilter" size="small" style="width: 140px" @change="onAuxFilterChange">
                <el-option label="全部" value="all" />
                <el-option label="期末有数" value="closing" />
                <el-option label="期初有数" value="opening" />
                <el-option label="本期有变动" value="changed" />
              </el-select>
            </div>

            <!-- 维度类型标签 -->
            <div v-if="auxDimTypes.length > 0" class="gt-dim-tabs">
              <span
                v-for="dt in auxDimTypes" :key="dt.type"
                class="gt-dim-tab"
                :class="{ 'gt-dim-tab--active': auxSelectedDimType === dt.type }"
                @click="onAuxDimTypeChange(dt.type)"
              >
                {{ dt.type }}
                <el-tag size="small" type="info" style="margin-left: 4px; transform: scale(0.85)">{{ dt.count.toLocaleString() }}</el-tag>
              </span>
            </div>
          </div>
        </div>

        <!-- 空状态 -->
        <div v-if="!loading && auxSummaryData.length === 0 && auxPagedRows.length === 0 && treeAuxBalance.length === 0" class="gt-empty-state">
          <template v-if="isImportActive">
            <div style="font-size: 32px /* allow-px: special */; margin-bottom: 12px">⏳</div>
            <p style="font-size: var(--gt-font-size-base); color: var(--gt-color-primary); font-weight: 500">数据处理中...</p>
            <p style="font-size: var(--gt-font-size-sm); color: var(--gt-color-info)">后台正在导入账套数据，完成后此处将自动显示。</p>
            <el-button size="small" style="margin-top: 12px" @click="loadAllAuxBalance">刷新查看</el-button>
          </template>
          <template v-else>
            <el-empty description="暂无辅助余额数据，请先导入账套" :image-size="100">
              <el-button type="primary" size="small" @click="navigateToLedgerImport">
                <el-icon style="margin-right: 4px"><Upload /></el-icon> 前往导入账套
              </el-button>
            </el-empty>
          </template>
        </div>

        <el-table
          v-else
          ref="auxBalanceTableRef"
          :key="_auxTableKey"
          :data="auxTreeMode ? treeAuxBalance : auxFlatDisplayRows"
          :row-key="auxTreeMode ? '_tree_key' : undefined"
          :tree-props="auxTreeMode ? { children: 'children', hasChildren: '_hasChildren' } : undefined"
          :lazy="auxTreeMode && !auxAllExpanded"
          :load="auxTreeMode && !auxAllExpanded ? loadAuxTreeChildren : undefined"
          :default-expand-all="auxAllExpanded"
          border
          size="small"
          class="gt-aux-balance-table"
          :max-height="tableHeight"
          style="width: 100%"
          highlight-current-row
          @row-dblclick="drillToAuxLedgerFromBalance"
          @row-contextmenu="onRowContextMenu"
          @selection-change="onSelectionChange"
          :row-style="auxRowStyle"
        >
          <template #empty>
            <div v-if="isImportActive" style="padding: 40px 0; text-align: center">
              <div style="font-size: 32px /* allow-px: special */; margin-bottom: 12px">⏳</div>
              <p style="font-size: var(--gt-font-size-base); color: var(--gt-color-primary); font-weight: 500; margin: 0">数据处理中...</p>
              <p style="font-size: var(--gt-font-size-sm); color: var(--gt-color-info); margin: 8px 0 12px">后台正在导入账套数据，完成后此处将自动显示。</p>
              <el-button size="small" @click="loadAllAuxBalance">刷新查看</el-button>
            </div>
            <div v-else style="padding: 40px 0; text-align: center; color: var(--gt-color-text-tertiary)">
              暂无数据
            </div>
          </template>
          <el-table-column type="selection" width="40" align="center" />
          <el-table-column prop="account_code" label="科目编号" width="130" sortable>
            <template #default="{ row }"><span class="gt-amt">{{ row.account_code }}</span></template>
          </el-table-column>
          <el-table-column prop="account_name" label="科目名称" width="150" show-overflow-tooltip />
          <el-table-column v-if="!auxTreeMode" prop="aux_type" label="辅助类型" width="90" />
          <el-table-column prop="aux_code" label="辅助编码" width="100" show-overflow-tooltip>
            <template #default="{ row }">
              <span v-if="auxSummaryOnly && row._isSubtotal" class="gt-link" @click.stop="toggleAuxExpand(row)">
                {{ auxExpandedKeys.has(`${row.account_code}|${row.aux_code}`) ? '−' : '+' }} {{ row.aux_code }}
              </span>
              <span v-else>{{ row.aux_code }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="aux_name" label="辅助名称" min-width="160" show-overflow-tooltip>
            <template #default="{ row }">
              <span v-if="!row._isGroup" class="gt-link" @click.stop="drillToAuxLedgerFromBalance(row)">{{ row.aux_name }}</span>
              <span v-else style="font-weight: 600; color: var(--gt-color-primary)">{{ row.aux_name }}</span>
            </template>
          </el-table-column>
          <el-table-column label="关联维度" min-width="200" show-overflow-tooltip>
            <template #default="{ row }">
              <span v-if="!row._isGroup && row.aux_dimensions_raw" style="color: var(--gt-color-text-tertiary)">
                {{ formatOtherDims(row.aux_dimensions_raw, row.aux_type || auxSelectedDimType) }}
              </span>
            </template>
          </el-table-column>
          <el-table-column prop="opening_balance" label="期初余额" width="200" min-width="180" align="right" sortable :sort-method="numericSortMethod('opening_balance')">
            <template #default="{ row }">
              <el-tooltip v-if="balanceTip(row, 'opening')" :content="balanceTip(row, 'opening')" placement="top" :show-after="200">
                <span class="gt-tip-wrap"><GtAmountCell :value="row.opening_balance" /></span>
              </el-tooltip>
              <GtAmountCell v-else :value="row.opening_balance" />
            </template>
          </el-table-column>
          <el-table-column prop="debit_amount" label="借方发生额" width="200" min-width="180" align="right" sortable :sort-method="numericSortMethod('debit_amount')">
            <template #default="{ row }">
              <GtAmountCell :value="row.debit_amount" />
            </template>
          </el-table-column>
          <el-table-column prop="credit_amount" label="贷方发生额" width="200" min-width="180" align="right" sortable :sort-method="numericSortMethod('credit_amount')">
            <template #default="{ row }">
              <GtAmountCell :value="row.credit_amount" />
            </template>
          </el-table-column>
          <el-table-column prop="closing_balance" label="期末余额" width="200" min-width="180" align="right" sortable :sort-method="numericSortMethod('closing_balance')">
            <template #default="{ row }">
              <el-tooltip v-if="!row._isGroup && balanceTip(row, 'closing')" :content="balanceTip(row, 'closing')" placement="top" :show-after="200">
                <span class="gt-tip-wrap"><GtAmountCell :value="row.closing_balance" :clickable="true" @click="drillToAuxLedgerFromBalance(row)" /></span>
              </el-tooltip>
              <GtAmountCell v-else-if="!row._isGroup" :value="row.closing_balance" :clickable="true" @click="drillToAuxLedgerFromBalance(row)" />
              <GtAmountCell v-else :value="row.closing_balance" />
            </template>
          </el-table-column>
        </el-table>
        <div class="gt-pagination" v-if="!auxTreeMode && auxFlatTotal > auxPageSize">
          <el-pagination
            v-model:current-page="auxPage"
            v-model:page-size="auxPageSize"
            :page-sizes="auxPageSizeOptions"
            :total="auxFlatTotal"
            layout="sizes, total, prev, pager, next, jumper"
            size="small"
            @size-change="onAuxPageSizeChange"
            @current-change="loadAuxBalancePage"
          />
        </div>
      </div>
    </template>

    <!-- ═══ 序时账 Tab（顶层直查，不需穿透） ═══ -->
    <template v-if="currentLevel === 'balance' && balanceTab === 'ledger'">
      <div class="gt-filter-row">
        <el-select
          v-model="tabLedgerAccount"
          filterable
          clearable
          placeholder="选择或搜索科目..."
          size="small"
          style="width: 280px"
          @change="onTabLedgerAccountChange"
        >
          <el-option
            v-for="item in balanceData"
            :key="item.account_code"
            :label="`${item.account_code} ${item.account_name || ''}`"
            :value="item.account_code"
          />
        </el-select>
        <el-date-picker
          v-model="tabLedgerDateRange"
          type="daterange"
          size="small"
          start-placeholder="开始日期"
          end-placeholder="结束日期"
          value-format="YYYY-MM-DD"
          style="width: 260px"
          @change="loadTabLedger"
        />
        <LedgerBrowseFilters
          v-model:keyword="tabLedgerKeyword"
          v-model:amount-dir="tabLedgerAmountDir"
          placeholder="搜索摘要 / 凭证号 / 对方科目..."
          @search="loadTabLedger()"
        />
        <div class="gt-filter-spacer" />
        <el-tooltip v-if="!tabLedgerAccount" content="浏览全部科目时不显示余额；选择具体科目后显示期初、累计余额和月合计" placement="bottom">
          <el-tag type="warning" size="small" effect="plain">浏览模式 · 无余额</el-tag>
        </el-tooltip>
        <el-tag type="info" size="small">{{ tabLedgerAccount ? `${tabLedgerAccount} 序时账` : '全部科目序时账' }}</el-tag>
        <LedgerWindowPager
          :range-text="tabLedgerWindow.rangeText.value"
          :has-previous="tabLedgerWindow.hasPrevious.value"
          :has-next="tabLedgerWindow.hasNext.value"
          :loading="loading"
          @previous="moveTabLedgerWindow('previous')"
          @next="moveTabLedgerWindow('next')"
        />
        <el-button size="small" @click="loadTabLedger(true)" :loading="loading">刷新</el-button>
        <el-button size="small" plain @click="copySelectedRows" :disabled="selectedRows.length === 0" title="复制选中行到剪贴板">复制选中</el-button>
        <el-button size="small" plain @click="exportTabLedgerExcel">导出Excel</el-button>
        <el-button size="small" plain @click="toggleFullscreen" :title="isFullscreen ? '退出全屏' : '全屏查看'">{{ isFullscreen ? '退出全屏' : '全屏' }}</el-button>
      </div>
      <!-- 🔴 densityMetrics 是组合式函数返回的普通对象，其字段是 ComputedRef；
           模板不会自动解包嵌套在普通对象里的 ref，必须显式 .value ——
           漏写 .value 时 estimated-row-height 收到对象（isNumber=false）、
           header-height 使 fixedTableHeight 变 NaN，虚拟列表渲染 0 行整表空白（实测复现） -->
      <el-table-v2
        v-if="tabLedgerDisplay.length > 1000"
        :columns="tabLedgerVirtualColumns"
        :data="tabLedgerDisplay"
        :width="tableWidth"
        :height="tableHeight || 600"
        :estimated-row-height="densityMetrics.estimatedRowHeight.value"
        :header-height="densityMetrics.headerHeight.value"
        :key="densityMetrics.remountKey.value"
        :row-class="ledgerVirtualRowClass"
        :row-event-handlers="tabVirtualRowEventHandlers"
        fixed
      />
      <el-table
        v-else
        v-loading="loading"
        :data="tabLedgerDisplay"
        border
        size="small"
        :max-height="tableHeight"
        style="width: 100%"
        highlight-current-row
        @row-dblclick="drillToVoucherFromTab"
        @selection-change="onSelectionChange"
        :row-class-name="ledgerRowClass"
      >
        <el-table-column type="selection" width="40" align="center" />
        <el-table-column prop="voucher_date" label="日期" width="110">
          <template #default="{ row }">
            <span class="gt-amt">
              <span v-for="f in ledgerRowFlags(row)" :key="f.icon" class="gt-flag-icon" :title="f.tip">{{ f.icon }}</span>
              {{ row.voucher_date }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="voucher_no" label="凭证号" width="90">
          <template #default="{ row }">
            <span v-if="row._type === 'normal'" class="gt-link gt-amt" @click.stop="drillToVoucherFromTab(row)">{{ row.voucher_no }}</span>
          </template>
        </el-table-column>
        <el-table-column v-if="!tabLedgerAccount" prop="account_code" label="科目" min-width="200" show-overflow-tooltip>
          <template #default="{ row }">{{ row.account_code }} {{ row.account_name }}</template>
        </el-table-column>
        <el-table-column prop="summary" label="摘要" min-width="280" class-name="gt-summary-col">
          <template #default="{ row }"><span class="gt-summary-cell">{{ row.summary }}</span></template>
        </el-table-column>
        <el-table-column prop="debit_amount" label="借方" width="160" align="right">
          <template #default="{ row }"><GtAmountCell :value="row.debit_amount" /></template>
        </el-table-column>
        <el-table-column prop="credit_amount" label="贷方" width="160" align="right">
          <template #default="{ row }"><GtAmountCell :value="row.credit_amount" /></template>
        </el-table-column>
        <el-table-column v-if="tabLedgerAccount" prop="balance" label="余额" width="160" align="right">
          <template #default="{ row }"><GtAmountCell :value="row.balance" /></template>
        </el-table-column>
      </el-table>
    </template>

    <!-- ═══ 辅助明细账 Tab（顶层直查，按科目+维度） ═══ -->
    <template v-if="currentLevel === 'balance' && balanceTab === 'aux_detail'">
      <div class="gt-filter-row">
        <el-select
          v-model="tabAuxAccount"
          filterable
          clearable
          placeholder="选择科目..."
          size="small"
          style="width: 240px"
          @change="onTabAuxAccountChange"
        >
          <el-option
            v-for="item in balanceData"
            :key="item.account_code"
            :label="`${item.account_code} ${item.account_name || ''}`"
            :value="item.account_code"
          />
        </el-select>
        <el-select
          v-model="tabAuxType"
          filterable
          clearable
          placeholder="辅助类型"
          size="small"
          style="width: 160px"
          @change="onTabAuxTypeChange"
        >
          <el-option v-for="t in (tabAuxAccount ? tabAuxTypeOptions : tabAuxProjectTypes)" :key="t" :label="t" :value="t" />
        </el-select>
        <el-select
          v-model="tabAuxCode"
          filterable
          clearable
          placeholder="辅助编码/名称"
          size="small"
          style="width: 240px"
          :disabled="!tabAuxType"
          @change="loadTabAuxLedger"
        >
          <el-option
            v-for="item in tabAuxCodeFiltered"
            :key="`${item.aux_code}`"
            :label="`${item.aux_code} ${item.aux_name || ''}`"
            :value="item.aux_code"
          />
        </el-select>
        <LedgerBrowseFilters
          v-model:keyword="tabAuxKeyword"
          v-model:amount-dir="tabAuxAmountDir"
          placeholder="搜索摘要 / 凭证号 / 辅助名称..."
          @search="loadTabAuxLedger()"
        />
        <div class="gt-filter-spacer" />
        <el-tooltip v-if="!(tabAuxAccount && tabAuxType)" content="未同时选定科目和辅助类型时不显示余额，且同一凭证可能因多个维度重复出现，合计仅供浏览" placement="bottom">
          <el-tag type="warning" size="small" effect="plain">浏览模式 · 无余额</el-tag>
        </el-tooltip>
        <el-tag type="info" size="small">{{ tabAuxAccount || '全部科目' }}{{ tabAuxType ? ' / ' + tabAuxType : '' }}{{ tabAuxCode ? ' / ' + tabAuxCode : '' }} 辅助明细</el-tag>
        <LedgerWindowPager
          :range-text="tabAuxWindow.rangeText.value"
          :has-previous="tabAuxWindow.hasPrevious.value"
          :has-next="tabAuxWindow.hasNext.value"
          :loading="loading"
          @previous="moveTabAuxWindow('previous')"
          @next="moveTabAuxWindow('next')"
        />
        <el-button size="small" @click="loadTabAuxLedger(true)" :loading="loading">刷新</el-button>
        <el-button size="small" plain @click="copySelectedRows" :disabled="selectedRows.length === 0" title="复制选中行到剪贴板">复制选中</el-button>
        <el-button size="small" plain @click="exportTabAuxLedgerExcel">导出Excel</el-button>
        <el-button size="small" plain @click="toggleFullscreen" :title="isFullscreen ? '退出全屏' : '全屏查看'">{{ isFullscreen ? '退出全屏' : '全屏' }}</el-button>
      </div>
      <el-table-v2
        v-if="tabAuxLedgerDisplay.length > 1000"
        :columns="tabAuxVirtualColumns"
        :data="tabAuxLedgerDisplay"
        :width="tableWidth"
        :height="tableHeight || 600"
        :estimated-row-height="densityMetrics.estimatedRowHeight.value"
        :header-height="densityMetrics.headerHeight.value"
        :key="densityMetrics.remountKey.value"
        :row-class="ledgerVirtualRowClass"
        :row-event-handlers="tabVirtualRowEventHandlers"
        fixed
      />
      <el-table
        v-else
        v-loading="loading"
        :data="tabAuxLedgerDisplay"
        border
        size="small"
        :max-height="tableHeight"
        style="width: 100%"
        highlight-current-row
        @row-dblclick="drillToVoucherFromTab"
        @selection-change="onSelectionChange"
        :row-class-name="ledgerRowClass"
      >
        <el-table-column type="selection" width="40" align="center" />
        <el-table-column prop="voucher_date" label="日期" width="110">
          <template #default="{ row }">
            <span class="gt-amt">
              <span v-for="f in ledgerRowFlags(row)" :key="f.icon" class="gt-flag-icon" :title="f.tip">{{ f.icon }}</span>
              {{ row.voucher_date }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="voucher_no" label="凭证号" width="90">
          <template #default="{ row }">
            <span v-if="row._type === 'normal'" class="gt-link gt-amt" @click.stop="drillToVoucherFromTab(row)">{{ row.voucher_no }}</span>
          </template>
        </el-table-column>
        <el-table-column v-if="!tabAuxAccount" prop="account_code" label="科目" min-width="180" show-overflow-tooltip>
          <template #default="{ row }">{{ row.account_code }} {{ row.account_name }}</template>
        </el-table-column>
        <el-table-column v-if="!tabAuxType" prop="aux_type" label="辅助类型" width="110" show-overflow-tooltip />
        <el-table-column prop="aux_name" label="辅助名称" width="150" show-overflow-tooltip />
        <el-table-column prop="summary" label="摘要" min-width="200" class-name="gt-summary-col">
          <template #default="{ row }"><span class="gt-summary-cell">{{ row.summary }}</span></template>
        </el-table-column>
        <el-table-column prop="debit_amount" label="借方" width="160" align="right">
          <template #default="{ row }"><GtAmountCell :value="row.debit_amount" /></template>
        </el-table-column>
        <el-table-column prop="credit_amount" label="贷方" width="160" align="right">
          <template #default="{ row }"><GtAmountCell :value="row.credit_amount" /></template>
        </el-table-column>
        <el-table-column v-if="tabAuxAccount && tabAuxType" prop="balance" label="余额" width="160" align="right">
          <template #default="{ row }"><GtAmountCell :value="row.balance" /></template>
        </el-table-column>
      </el-table>
    </template>

    <!-- ═══ 第二层：序时账明细 ═══ -->
    <template v-if="currentLevel === 'ledger'">
      <div class="gt-filter-row">
        <el-date-picker
          v-model="dateRange"
          type="daterange"
          size="small"
          start-placeholder="开始日期"
          end-placeholder="结束日期"
          value-format="YYYY-MM-DD"
          style="width: 260px"
          @change="loadLedger"
        />
        <el-button size="small" @click="drillToAuxBalance">辅助余额</el-button>
        <div class="gt-filter-spacer" />
        <el-tag type="info" size="small">{{ currentAccount }} 序时账</el-tag>
        <LedgerWindowPager
          :range-text="mainLedgerWindow.rangeText.value"
          :has-previous="mainLedgerWindow.hasPrevious.value"
          :has-next="mainLedgerWindow.hasNext.value"
          :loading="loading"
          @previous="moveMainLedgerWindow('previous')"
          @next="moveMainLedgerWindow('next')"
        />
        <el-button size="small" @click="reloadLedgerWindow" :loading="loading">刷新</el-button>
        <el-button size="small" plain @click="copySelectedRows" :disabled="selectedRows.length === 0" title="复制选中行到剪贴板">复制选中</el-button>
        <el-button size="small" plain @click="exportLedgerExcel">导出Excel</el-button>
        <el-popover v-if="ledgerExtraAllKeys.length" placement="bottom-end" :width="220" trigger="click">
          <template #reference>
            <el-button size="small" plain title="额外列显隐设置">⚙ 额外列</el-button>
          </template>
          <div class="gt-extra-col-prefs">
            <div class="gt-extra-col-prefs__head">
              <span>额外列显隐</span>
              <el-button size="small" text type="primary" @click="showAllExtraCols">全显</el-button>
            </div>
            <el-checkbox
              v-for="k in ledgerExtraAllKeys"
              :key="k"
              :model-value="!hiddenExtraCols.has(k)"
              @change="toggleExtraCol(k, $event as boolean)"
            >{{ k }}</el-checkbox>
          </div>
        </el-popover>
        <el-button size="small" plain @click="toggleFullscreen" :title="isFullscreen ? '退出全屏' : '全屏查看'">{{ isFullscreen ? '退出全屏' : '全屏' }}</el-button>
      </div>
      <!-- V3 Req 12.2.1: 虚拟滚动模式（数据量 > 1000 行时自动切换 el-table-v2） -->
      <!-- V3 Req 12.2.2: 虚拟滚动模式下提供筛选条 -->
      <div v-if="ledgerTotal > 1000" class="gt-virtual-toolbar">
        <el-input
          v-model="ledgerSearchKeyword"
          size="small"
          placeholder="搜索摘要/凭证号"
          clearable
          style="width: 200px"
          :prefix-icon="Search"
        />
        <el-select v-model="ledgerAmountDir" size="small" style="width: 120px">
          <el-option label="全部方向" value="all" />
          <el-option label="仅借方" value="debit" />
          <el-option label="仅贷方" value="credit" />
        </el-select>
        <el-button
          v-if="ledgerSearchKeyword || ledgerAmountDir !== 'all'"
          size="small"
          plain
          @click="clearLedgerFilters"
        >清筛选</el-button>
        <span class="gt-virtual-stats">
          当前窗口 {{ ledgerItems.length.toLocaleString() }} 条 · 借方合计 {{ mainLedgerWindow.summary.value?.debit_total || '0.00' }} · 贷方合计 {{ mainLedgerWindow.summary.value?.credit_total || '0.00' }}
        </span>
      </div>
      <el-table-v2
        v-if="ledgerTotal > 1000"
        :columns="ledgerVirtualColumns"
        :data="ledgerVirtualDisplay"
        :width="tableWidth"
        :height="tableHeight || 600"
        :estimated-row-height="densityMetrics.estimatedRowHeight.value"
        :header-height="densityMetrics.headerHeight.value"
        :key="densityMetrics.remountKey.value"
        :row-class="ledgerVirtualRowClass"
        :row-event-handlers="virtualRowEventHandlers"
        fixed
      />
      <!-- 标准模式（≤1000 行使用 el-table） -->
      <el-table
        v-else
        :data="ledgerDisplay"
        border
        size="small"
        :max-height="tableHeight"
        style="width: 100%"
        highlight-current-row
        @row-dblclick="drillToVoucher"
        @row-contextmenu="onRowContextMenu"
        @selection-change="onSelectionChange"
        :row-class-name="ledgerRowClass"
      >
        <el-table-column type="selection" width="40" align="center" />
        <el-table-column prop="voucher_date" label="日期" width="110">
          <template #default="{ row }">
            <span class="gt-amt">
              <span v-for="f in ledgerRowFlags(row)" :key="f.icon" class="gt-flag-icon" :title="f.tip">{{ f.icon }}</span>
              {{ row.voucher_date }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="voucher_no" label="凭证号" width="90">
          <template #default="{ row }">
            <span v-if="row._type === 'normal'" class="gt-link gt-amt" @click.stop="drillToVoucher(row)">{{ row.voucher_no }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="summary" label="摘要" min-width="280" class-name="gt-summary-col">
          <template #default="{ row }"><span class="gt-summary-cell">{{ row.summary }}</span></template>
        </el-table-column>
        <el-table-column prop="debit_amount" label="借方" width="150" align="right">
          <template #default="{ row }"><GtAmountCell :value="row.debit_amount" /></template>
        </el-table-column>
        <el-table-column prop="credit_amount" label="贷方" width="150" align="right">
          <template #default="{ row }"><GtAmountCell :value="row.credit_amount" /></template>
        </el-table-column>
        <el-table-column prop="balance" label="余额" width="150" align="right">
          <template #default="{ row }">
            <GtAmountCell :value="row.balance" />
          </template>
        </el-table-column>
        <!-- 非关键列（导入时保留的 raw_extra 业务字段）动态列 -->
        <el-table-column
          v-for="k in ledgerExtraColumns"
          :key="`ef-${k}`"
          :label="k"
          :prop="`extra_fields.${k}`"
          min-width="120"
          show-overflow-tooltip
          class-name="gt-ef-col"
          label-class-name="gt-ef-col-hd"
        >
          <template #default="{ row }"><span class="gt-ef-cell">{{ fmtExtraCell(row.extra_fields?.[k]) }}</span></template>
        </el-table-column>
      </el-table>
      <!-- 每次最多 200 条业务行；余额/月小计由服务端按完整查询口径计算。 -->
    </template>

    <!-- ═══ 第三层：凭证分录 ═══ -->
    <template v-if="currentLevel === 'voucher'">
      <div class="gt-filter-row">
        <div class="gt-filter-spacer" />
        <el-tag type="info" size="small">凭证 {{ voucherLabel(currentVoucherType, currentVoucher) }}</el-tag>
        <VoucherLinkTags
          v-if="!voucherAmbiguity && voucherItems.length"
          :links="voucherLinks.linksOfKey(currentVoucherEvidenceKey)"
          :evidence-status="voucherLinks.evidenceStatusOf(currentVoucherEvidenceKey)"
          :link-status="voucherLinks.linkStatusOf(currentVoucherEvidenceKey)"
          @retry="voucherLinks.retryEvidence(currentVoucherEvidenceKey)"
          @retry-links="voucherLinks.refresh([currentVoucherEvidenceKey])"
          @open-wp="(id: string) => onNavigateToWp({ workpaperId: id }, false)"
        />
        <el-button size="small" plain :disabled="!!voucherAmbiguity" @click="copyCurrentVoucher" title="复制本凭证所有分录到剪贴板">复制本凭证</el-button>
        <el-button size="small" type="warning" plain :disabled="!!voucherAmbiguity" @click="attachCurrentVoucher" title="将本凭证挂入某张底稿的凭证检查表（同号多张凭证时先在下方选定一张）">挂凭到底稿</el-button>
        <el-button size="small" plain @click="copySelectedRows()" :disabled="selectedRows.length === 0" title="复制选中行到剪贴板">复制选中</el-button>
        <el-button size="small" plain @click="exportVoucherExcel">导出Excel</el-button>
        <el-popover v-if="voucherExtraAllKeys.length" placement="bottom-end" :width="220" trigger="click">
          <template #reference>
            <el-button size="small" plain title="额外列显隐设置">⚙ 额外列</el-button>
          </template>
          <div class="gt-extra-col-prefs">
            <div class="gt-extra-col-prefs__head">
              <span>额外列显隐</span>
              <el-button size="small" text type="primary" @click="showAllExtraCols">全显</el-button>
            </div>
            <el-checkbox
              v-for="k in voucherExtraAllKeys"
              :key="k"
              :model-value="!hiddenExtraCols.has(k)"
              @change="toggleExtraCol(k, $event as boolean)"
            >{{ k }}</el-checkbox>
          </div>
        </el-popover>
        <el-button size="small" plain @click="toggleFullscreen" :title="isFullscreen ? '退出全屏' : '全屏查看'">{{ isFullscreen ? '退出全屏' : '全屏' }}</el-button>
      </div>
      <VoucherKeyCandidates
        v-if="voucherAmbiguity"
        :candidates="voucherAmbiguity.candidates"
        :message="voucherAmbiguity.message"
        :truncated="voucherAmbiguity.truncated"
        @pick="pickVoucherCandidate"
      />
      <el-table
        v-else
        :data="voucherItems"
        border
        stripe
        size="small"
        :max-height="tableHeight"
        style="width: 100%"
        @selection-change="onSelectionChange"
        @row-contextmenu="onRowContextMenu"
      >
        <el-table-column type="selection" width="40" align="center" />
        <el-table-column prop="account_code" label="科目编号" width="120">
          <template #default="{ row }"><span class="gt-amt">{{ row.account_code }}</span></template>
        </el-table-column>
        <el-table-column prop="account_name" label="科目名称" min-width="200" show-overflow-tooltip />
        <el-table-column prop="debit_amount" label="借方" width="200" min-width="180" align="right">
          <template #default="{ row }"><GtAmountCell :value="row.debit_amount" /></template>
        </el-table-column>
        <el-table-column prop="credit_amount" label="贷方" width="200" min-width="180" align="right">
          <template #default="{ row }"><GtAmountCell :value="row.credit_amount" /></template>
        </el-table-column>
        <el-table-column prop="summary" label="摘要" min-width="200" class-name="gt-summary-col">
          <template #default="{ row }"><span class="gt-summary-cell">{{ row.summary }}</span></template>
        </el-table-column>
        <!-- 非关键列（导入时保留的 raw_extra 业务字段）动态列 -->
        <el-table-column
          v-for="k in voucherExtraColumns"
          :key="`ef-${k}`"
          :label="k"
          :prop="`extra_fields.${k}`"
          min-width="120"
          show-overflow-tooltip
          class-name="gt-ef-col"
          label-class-name="gt-ef-col-hd"
        >
          <template #default="{ row }"><span class="gt-ef-cell">{{ fmtExtraCell(row.extra_fields?.[k]) }}</span></template>
        </el-table-column>
      </el-table>
    </template>

    <!-- ═══ 辅助余额 ═══ -->
    <template v-if="currentLevel === 'aux_balance'">
      <div class="gt-filter-row">
        <div class="gt-filter-spacer" />
        <el-tag type="info" size="small">{{ currentAccount }} 辅助余额</el-tag>
        <el-button size="small" plain @click="copySelectedRows" :disabled="selectedRows.length === 0" title="复制选中行到剪贴板">复制选中</el-button>
        <el-button size="small" plain @click="toggleFullscreen" :title="isFullscreen ? '退出全屏' : '全屏查看'">{{ isFullscreen ? '退出全屏' : '全屏' }}</el-button>
      </div>
      <el-table :data="auxBalanceItems" border stripe size="small" :max-height="tableHeight" style="width: 100%" @row-dblclick="drillToAuxLedger" @row-contextmenu="onRowContextMenu" @selection-change="onSelectionChange">
        <el-table-column type="selection" width="40" align="center" />
        <el-table-column prop="aux_type" label="辅助类型" width="100" />
        <el-table-column prop="aux_code" label="编号" width="120" />
        <el-table-column prop="aux_name" label="名称" min-width="200" show-overflow-tooltip>
          <template #default="{ row }">
            <span class="gt-link">{{ row.aux_name }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="opening_balance" label="期初" width="200" min-width="180" align="right">
          <template #default="{ row }"><GtAmountCell :value="row.opening_balance" /></template>
        </el-table-column>
        <el-table-column prop="debit_amount" label="借方" width="200" min-width="180" align="right">
          <template #default="{ row }"><GtAmountCell :value="row.debit_amount" /></template>
        </el-table-column>
        <el-table-column prop="credit_amount" label="贷方" width="200" min-width="180" align="right">
          <template #default="{ row }"><GtAmountCell :value="row.credit_amount" /></template>
        </el-table-column>
        <el-table-column prop="closing_balance" label="期末" width="200" min-width="180" align="right">
          <template #default="{ row }"><GtAmountCell :value="row.closing_balance" /></template>
        </el-table-column>
      </el-table>
    </template>

    <!-- ═══ 辅助明细 ═══ -->
    <template v-if="currentLevel === 'aux_ledger'">
      <div class="gt-filter-row">
        <div class="gt-filter-spacer" />
        <el-tag type="info" size="small">{{ currentAccount }} / {{ currentAuxCode }} 辅助明细</el-tag>
        <LedgerWindowPager
          :range-text="auxDrillWindow.rangeText.value"
          :has-previous="auxDrillWindow.hasPrevious.value"
          :has-next="auxDrillWindow.hasNext.value"
          :loading="loading"
          @previous="moveAuxDrillWindow('previous')"
          @next="moveAuxDrillWindow('next')"
        />
        <el-button size="small" @click="loadAuxLedger(true)" :loading="loading">刷新</el-button>
        <el-button size="small" plain @click="copySelectedRows" :disabled="selectedRows.length === 0" title="复制选中行到剪贴板">复制选中</el-button>
        <el-button size="small" plain @click="exportAuxLedgerExcel">导出Excel</el-button>
        <el-popover v-if="auxLedgerExtraAllKeys.length" placement="bottom-end" :width="220" trigger="click">
          <template #reference>
            <el-button size="small" plain title="额外列显隐设置">⚙ 额外列</el-button>
          </template>
          <div class="gt-extra-col-prefs">
            <div class="gt-extra-col-prefs__head">
              <span>额外列显隐</span>
              <el-button size="small" text type="primary" @click="showAllExtraCols">全显</el-button>
            </div>
            <el-checkbox
              v-for="k in auxLedgerExtraAllKeys"
              :key="k"
              :model-value="!hiddenExtraCols.has(k)"
              @change="toggleExtraCol(k, $event as boolean)"
            >{{ k }}</el-checkbox>
          </div>
        </el-popover>
        <el-button size="small" plain @click="toggleFullscreen" :title="isFullscreen ? '退出全屏' : '全屏查看'">{{ isFullscreen ? '退出全屏' : '全屏' }}</el-button>
      </div>
      <el-table
        :data="auxLedgerDisplay"
        border
        size="small"
        :max-height="tableHeight"
        style="width: 100%"
        highlight-current-row
        @row-dblclick="drillToVoucher"
        @row-contextmenu="onRowContextMenu"
        @selection-change="onSelectionChange"
        :row-class-name="ledgerRowClass"
      >
        <el-table-column type="selection" width="40" align="center" />
        <el-table-column prop="voucher_date" label="日期" width="110">
          <template #default="{ row }">
            <span class="gt-amt">
              <span v-for="f in ledgerRowFlags(row)" :key="f.icon" class="gt-flag-icon" :title="f.tip">{{ f.icon }}</span>
              {{ row.voucher_date }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="voucher_no" label="凭证号" width="90">
          <template #default="{ row }">
            <span v-if="row._type === 'normal'" class="gt-link gt-amt" @click.stop="drillToVoucher(row)">{{ row.voucher_no }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="aux_name" label="辅助名称" width="150" show-overflow-tooltip />
        <el-table-column prop="summary" label="摘要" min-width="280" class-name="gt-summary-col">
          <template #default="{ row }"><span class="gt-summary-cell">{{ row.summary }}</span></template>
        </el-table-column>
        <el-table-column prop="debit_amount" label="借方" width="150" align="right">
          <template #default="{ row }"><GtAmountCell :value="row.debit_amount" /></template>
        </el-table-column>
        <el-table-column prop="credit_amount" label="贷方" width="150" align="right">
          <template #default="{ row }"><GtAmountCell :value="row.credit_amount" /></template>
        </el-table-column>
        <el-table-column prop="balance" label="余额" width="150" align="right">
          <template #default="{ row }">
            <GtAmountCell :value="row.balance" />
          </template>
        </el-table-column>
        <!-- 非关键列（导入时保留的 raw_extra 业务字段）动态列 -->
        <el-table-column
          v-for="k in auxLedgerExtraColumns"
          :key="`ef-${k}`"
          :label="k"
          :prop="`extra_fields.${k}`"
          min-width="120"
          show-overflow-tooltip
          class-name="gt-ef-col"
          label-class-name="gt-ef-col-hd"
        >
          <template #default="{ row }"><span class="gt-ef-cell">{{ fmtExtraCell(row.extra_fields?.[k]) }}</span></template>
        </el-table-column>
      </el-table>
      <!-- 辅助明细每次最多 200 条业务行；完整导出走服务端。 -->
    </template>

  </div>

  <!-- ── 右键上下文菜单 ── -->
  <Teleport to="body">
    <div
      v-if="contextMenu.visible"
      class="gt-context-menu"
      :style="{ left: contextMenu.x + 'px', top: contextMenu.y + 'px' }"
      @click="contextMenu.visible = false"
    >
      <div class="gt-context-menu__item" @click="onContextAction('drill')">
        穿透到明细
      </div>
      <div v-if="contextMenu.row?.account_code" class="gt-context-menu__item" @click="onContextAction('workpaper')">
        跳转到底稿（审定表）
      </div>
      <div class="gt-context-menu__item" @click="onContextAction('copy')">
        复制选中行
      </div>
      <div class="gt-context-menu__item gt-context-menu__divider" />
      <div class="gt-context-menu__item" @click="onContextAction('voucher')">
        挂凭到底稿
      </div>
    </div>
  </Teleport>

  <!-- ── 挂凭到底稿弹窗 ── -->
  <AttachVoucherToWpDialog
    v-model="attachDialogVisible"
    :project-id="projectId"
    :year="year"
    :vouchers="attachVouchers"
    :all-account-codes="attachAllAccountCodes"
    @attached="onVouchersAttached"
    @navigate-to-wp="onNavigateToWp"
  />

  <!-- ── 智能导入弹窗 ── -->
  <el-dialog
    v-model="importDialogVisible"
    title="账套导入"
    width="720px"
    append-to-body
    destroy-on-close
    :close-on-click-modal="!previewing"
    :close-on-press-escape="!previewing"
    :show-close="!previewing"
    :before-close="onDialogBeforeClose"
  >
    <!-- 进度条放在 dialog 顶部（header 下方，不被 v-loading 遮罩覆盖） -->
    <template #header>
      <span style="font-size: var(--gt-font-size-md); font-weight: 600">账套导入</span>
      <el-progress
        v-if="previewing || importing"
        :percentage="Math.round(importProgressPct)"
        :stroke-width="8"
        :show-text="true"
        :format="(pct: number) => pct < 100 ? `${pct}%` : '完成'"
        :status="importProgressPct >= 100 ? 'success' : ''"
        color="#4b2d77"
        style="margin-top: 8px"
      />
    </template>
    <div v-loading="previewing || importing"
         :element-loading-text="previewing ? '正在解析文件，请稍候...' : importing ? '正在导入数据，请稍候...' : ''"
         element-loading-background="rgba(255,255,255,0.85)">
    <!-- 步骤1：上传文件 -->
    <div v-if="importStep === 'upload'">
      <el-alert
        v-if="incrementalUploadRequest"
        type="info"
        :closable="false"
        show-icon
        style="margin-bottom: 12px"
      >
        <template #title>增量追加不会修改当前账套</template>
        文件月份：{{ incrementalUploadRequest.filePeriods.join('、') || '待文件解析确认' }}；
        策略：{{ incrementalUploadRequest.strategy === 'overwrite' ? '重叠月份使用文件版本' : '重叠月份保留上一版本' }}。
        只有新 staged 完整合并并通过校验后才会激活。
      </el-alert>
      <el-upload
        ref="uploadRef"
        drag
        multiple
        :auto-upload="false"
        accept=".xlsx,.csv"
        :on-change="onImportFileChange"
      >
        <el-icon style="font-size: 40px /* allow-px: special */; color: var(--gt-color-text-placeholder)"><Upload /></el-icon>
        <div style="margin-top: 8px; color: var(--gt-color-text-secondary)">拖拽文件到此处，或点击选择</div>
        <div style="font-size: var(--gt-font-size-xs); color: var(--gt-color-text-tertiary); margin-top: 4px">
          支持多个文件（如余额表 + 多个序时账），自动识别合并
        </div>
      </el-upload>
      <div style="margin-top: 12px">
        <span style="font-size: var(--gt-font-size-sm); color: var(--gt-color-text-secondary)">年度：</span>
        <el-input-number v-model="importYear" :min="2000" :max="2099" size="small" style="width: 120px" />
        <span style="font-size: var(--gt-font-size-xs); color: var(--gt-color-text-tertiary); margin-left: 8px">不填则自动从文件内容提取</span>
      </div>

      <!-- P2-1.3 + P2: 耗时预估 + 关注事项 -->
      <el-alert
        v-if="importFiles.length > 0"
        :type="importIsLargeFile ? 'warning' : 'info'"
        :closable="false"
        show-icon
        style="margin-top: 12px"
      >
        <template #title>
          <b>预计耗时 {{ importEstimateText }}</b>
          <span v-if="importIsLargeFile"> · 建议上传后使用"关闭（后台继续）"</span>
        </template>
        <div style="font-size: var(--gt-font-size-xs); line-height: 1.8; margin-top: 4px">
          <div>• 总大小 <b>{{ formatFileSize(importTotalBytes) }}</b>，共 {{ importFiles.length }} 个文件</div>
          <div>• 耗时 = 上传 + 识别 + 入库（按网速 20Mbps 估算，实际可能有波动）</div>
          <div>• 损益类科目期末结转后 opening/closing 为空属正常；辅助维度按单一类型聚合应等于主表</div>
          <div v-if="importIsLargeFile">• 大文件（&gt;50MB）识别阶段较慢，前端若无响应 3-5 秒属正常</div>
          <div>• 请确保：同一项目年度无进行中的导入作业，否则 submit 会被阻塞</div>
        </div>
      </el-alert>

      <!-- FAQ 折叠面板 -->
      <el-collapse style="margin-top: 12px">
        <el-collapse-item title="常见问题" name="faq">
          <div style="font-size: var(--gt-font-size-xs); line-height: 1.8; color: var(--gt-color-text-regular)">
            <p><b>Q：为什么损益类科目 opening_balance 为空？</b><br/>
            A：会计准则规定损益类期末结转到本年利润，opening/closing 天然为 NULL，只有 debit/credit 有值。余额树形"有金额"过滤器已按此差异化处理。</p>
            <p><b>Q：辅助维度为什么同一笔金额出现在多行？</b><br/>
            A：一行多维度（如客户+项目+成本中心）在 tb_aux_balance 冗余存 N 条，每条记原行金额。按单一 aux_type 分组求和应 = 主表（这是正确的立体坐标存储）。</p>
            <p><b>Q：点"关闭（后台继续）"后如何看进度？</b><br/>
            A：顶栏"导入中"进度环会持续更新，鼠标悬停看阶段 + 剩余耗时；点击该图标跳回此 dialog。</p>
            <p><b>Q：导入失败怎么办？</b><br/>
            A：错误提示会区分"数据关联错误 / 字段格式错误 / 必填为空"等类型。点"导入历史"查看详细 diagnostics。</p>
          </div>
        </el-collapse-item>
      </el-collapse>
    </div>

    <!-- 步骤2：预览确认 -->
    <div v-if="importStep === 'preview'" style="max-height: 500px; overflow-y: auto">
      <el-alert
        v-if="previewResult?.preview_mode"
        title="预览模式说明"
        type="info"
        :closable="false"
        style="margin-bottom: 12px"
        :description="`仅解析前 ${previewResult?.preview_rows || 50} 行用于确认列映射，实际数据量以后台导入结果为准。`"
        show-icon
      />

      <!-- P0-U1: 列映射完成率警告 -->
      <el-alert
        v-if="mappingCoverage.hasLow"
        :type="mappingCoverage.isWarning ? 'warning' : 'info'"
        :closable="false"
        style="margin-bottom: 12px"
        show-icon
      >
        <template #title>
          <b>列映射完成率：{{ mappingCoverage.mapped }}/{{ mappingCoverage.total }} ({{ mappingCoverage.rate }}%)</b>
          <span v-if="mappingCoverage.isWarning"> · 建议检查下方未识别列</span>
        </template>
        <div style="font-size: var(--gt-font-size-xs); line-height: 1.8; margin-top: 4px">
          <div v-for="(info, idx) in mappingCoverage.sheets" :key="idx">
            • {{ info.sheet }} ({{ info.data_type }}): {{ info.mapped }}/{{ info.total }} ({{ info.rate }}%)
            <span v-if="info.unmapped.length > 0" style="color: var(--gt-color-info)">
              未识别 {{ info.unmapped.length }} 列：{{ info.unmapped.slice(0, 5).join('、') }}{{ info.unmapped.length > 5 ? '…' : '' }}
            </span>
          </div>
          <div style="color: var(--gt-color-info); margin-top: 4px">
            未识别列将不被写入四表，如有需要请在下方"列映射调整"中手动设置。
          </div>
        </div>
      </el-alert>

      <el-descriptions :column="2" size="small" border style="margin-bottom: 12px">
        <el-descriptions-item label="识别年度">{{ previewResult?.year }}</el-descriptions-item>
        <el-descriptions-item label="余额表">{{ previewResult?.summary?.balance || 0 }} 行</el-descriptions-item>
        <el-descriptions-item label="辅助余额表">{{ previewResult?.summary?.aux_balance || 0 }} 行</el-descriptions-item>
        <el-descriptions-item label="序时账">{{ previewResult?.summary?.ledger || 0 }} 行</el-descriptions-item>
        <el-descriptions-item label="辅助明细账">{{ previewResult?.summary?.aux_ledger || 0 }} 行</el-descriptions-item>
      </el-descriptions>

      <!-- 文件诊断 -->
      <div style="margin-bottom: 8px">
        <div style="font-weight: 600; margin-bottom: 6px; font-size: var(--gt-font-size-sm)">文件解析诊断</div>
        <div v-for="(d, i) in previewResult?.diagnostics" :key="i"
             style="font-size: var(--gt-font-size-xs); padding: 3px 0; color: var(--gt-color-text-secondary)">
          <el-tag :type="d.status === 'ok' ? 'success' : d.status === 'error' ? 'danger' : 'info'" size="small" style="margin-right: 4px">
            {{ d.data_type || '?' }}
          </el-tag>
          {{ d.file }} / {{ d.sheet }} — {{ d.row_count?.toLocaleString() || 0 }} 行
          <span v-if="d.company_code" style="color: var(--gt-color-success); margin-left: 4px">{{ d.company_code }}</span>
          <span v-if="d.year" style="color: var(--gt-color-success); margin-left: 2px">{{ d.year }}年</span>
          <span v-if="d.balance_count_est != null" style="color: var(--gt-color-teal)">（估算余额 {{ d.balance_count_est.toLocaleString() }}）</span>
          <span v-if="d.ledger_count_est != null" style="color: var(--gt-color-teal)">（估算序时账 {{ d.ledger_count_est.toLocaleString() }}）</span>
          <span v-if="d.balance_count != null" style="color: var(--gt-color-teal)">（余额{{ d.balance_count }}, 辅助{{ d.aux_balance_count }}）</span>
          <span v-if="d.ledger_count != null" style="color: var(--gt-color-teal)">（序时账{{ d.ledger_count?.toLocaleString() }}, 辅助{{ d.aux_ledger_count?.toLocaleString() }}）</span>
          <el-tag v-if="d.wide_table_detected" size="small" type="warning" style="margin-left: 4px">宽表格式</el-tag>
        </div>
      </div>

      <!-- 列映射手动调整 -->
      <div v-for="(d, i) in previewResult?.diagnostics" :key="`map-${i}`" style="margin-bottom: 12px">
        <div style="font-weight: 600; margin-bottom: 6px; font-size: var(--gt-font-size-sm)">
          列映射调整 — {{ d.file }}
          <el-tag v-if="d.wide_table_detected" size="small" type="warning" style="margin-left: 4px">检测到宽表格式（前数据后列名）</el-tag>
        </div>
        <el-table :data="d.headers || []" size="small" border style="width: 100%" max-height="300">
          <el-table-column type="index" width="50" />
          <el-table-column label="原始列名" prop="header" width="200">
            <template #default="{ row }">
              <span :style="{ color: (d.column_mapping || {})[row] ? '#333' : '#999' }">{{ row }}</span>
            </template>
          </el-table-column>
          <el-table-column label="识别方式" width="100">
            <template #default="{ row }">
              <el-tag v-if="(d.content_inferred || {})[row]" size="small" type="warning">内容推断</el-tag>
              <el-tag v-else-if="(d.column_mapping || {})[row]" size="small" type="success">表头匹配</el-tag>
              <el-tag v-else size="small" type="info">未识别</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="映射到标准字段" min-width="200">
            <template #default="{ row }">
              <el-select
                v-model="userColumnMapping[`${d.file}/${d.sheet}`][row]"
                size="small"
                clearable
                placeholder="选择标准字段（不映射则留空）"
                style="width: 100%"
              >
                <el-option
                  v-for="opt in STANDARD_FIELDS"
                  :key="opt.value"
                  :label="opt.label"
                  :value="opt.value"
                />
              </el-select>
            </template>
          </el-table-column>
        </el-table>
      </div>

      <el-alert
        v-if="incrementalUploadRequest"
        type="warning"
        :closable="false"
        show-icon
        style="margin-top: 12px"
      >
        <template #title>余额表沿用确认</template>
        <el-checkbox v-model="balanceCarryConfirmed">
          我已知悉：如果本次文件没有余额表，系统会沿用上一版本余额表；新增月份不会自动改写余额表口径。
        </el-checkbox>
      </el-alert>
    </div>

    <!-- 步骤3：导入中 -->
    <div v-if="importStep === 'importing'" style="text-align: center; padding: 40px 0">
      <el-icon class="is-loading" style="font-size: 32px /* allow-px: special */; color: var(--gt-color-teal)"><Loading /></el-icon>
      <div style="margin-top: 12px; color: var(--gt-color-text-secondary)">
        正在后台写入数据库，可关闭弹窗继续操作…<br>
        <span style="font-size: var(--gt-font-size-xs); color: var(--gt-color-text-tertiary)">{{ bgImportMessage }}</span>
      </div>
    </div>

    <!-- 步骤4：完成 -->
    <div v-if="importStep === 'done'" style="text-align: center; padding: 30px 0">
      <ImportCompletionSummary
        title="导入完成"
        :summary-entries="importedResultSummaryEntries"
        :validation-summary="importValidationSummary"
        :grouped-validation-items="groupedImportValidationItems"
        :validation-title="importValidationSummaryTitle"
        :validation-alert-type="importValidationSummaryAlertType"
        :show-success-icon="true"
        :append-report="importedResult?.append"
        :voucher-diff="importedResult?.voucher_diff"
        container-style="text-align: center; padding: 30px 0"
        validation-panel-style="margin-top: 16px; text-align: left"
      />

      <!-- P3-U3: 导入成功后的下一步引导卡片 -->
      <div class="gt-completion-guide">
        <div class="guide-title">下一步操作建议</div>
        <div class="guide-cards">
          <div class="guide-card" @click="onGuideViewTree">
            <div class="guide-card-icon">📊</div>
            <div class="guide-card-title">查看余额树形</div>
            <div class="guide-card-desc">按维度核对科目余额是否符合原表</div>
          </div>
          <div class="guide-card" @click="onGuideValidate">
            <div class="guide-card-icon">✓</div>
            <div class="guide-card-title">运行数据一致性校验</div>
            <div class="guide-card-desc">检查四表之间的借贷平衡与辅助关系</div>
          </div>
          <div class="guide-card" @click="onGuideHistory">
            <div class="guide-card-icon">📜</div>
            <div class="guide-card-title">查看导入历史</div>
            <div class="guide-card-desc">查看完整的 diagnostics 和处理记录</div>
          </div>
        </div>
      </div>
    </div>

    </div><!-- v-loading wrapper -->

    <template #footer>
      <el-button v-if="importStep === 'upload'" @click="importDialogVisible = false">取消</el-button>
      <el-button v-if="importStep === 'upload'" type="primary" :disabled="importFiles.length === 0" :loading="previewing" @click="doPreview">
        解析预览
      </el-button>
      <el-button v-if="importStep === 'preview'" @click="importStep = 'upload'">返回修改</el-button>
      <el-button v-if="importStep === 'preview'" type="primary" :loading="importing" :disabled="!!incrementalUploadRequest && !balanceCarryConfirmed" @click="doImport">
        确认导入
      </el-button>
      <el-button v-if="importStep === 'importing'" @click="onMoveToBackground">关闭（后台继续）</el-button>
      <el-button v-if="importStep === 'done'" type="primary" @click="onImportDone">完成</el-button>
    </template>
  </el-dialog>

  <!-- 数据校验弹窗 -->
  <el-dialog v-model="validateDialogVisible" title="数据一致性校验" width="650px" append-to-body>
    <div v-loading="validating" element-loading-text="正在校验...">
      <div v-if="validateResult">
        <!-- 概览卡片 -->
        <div style="display: flex; gap: 12px; margin-bottom: 16px">
          <div style="flex: 1; padding: 12px; background: var(--gt-color-primary-bg); border-radius: 8px; text-align: center">
            <div style="font-size: 20px /* allow-px: special */; font-weight: 600; color: var(--gt-color-primary)">{{ validateResult.summary?.balance_count || 0 }}</div>
            <div style="font-size: var(--gt-font-size-xs); color: var(--gt-color-info)">余额表科目</div>
          </div>
          <div style="flex: 1; padding: 12px; background: var(--gt-color-primary-bg); border-radius: 8px; text-align: center">
            <div style="font-size: 20px /* allow-px: special */; font-weight: 600; color: var(--gt-color-primary)">{{ validateResult.summary?.aux_account_count || 0 }}</div>
            <div style="font-size: var(--gt-font-size-xs); color: var(--gt-color-info)">辅助核算科目</div>
          </div>
          <div style="flex: 1; padding: 12px; background: var(--gt-color-primary-bg); border-radius: 8px; text-align: center">
            <div style="font-size: 20px /* allow-px: special */; font-weight: 600; color: var(--gt-color-primary)">{{ validateResult.summary?.ledger_account_count || 0 }}</div>
            <div style="font-size: var(--gt-font-size-xs); color: var(--gt-color-info)">序时账科目</div>
          </div>
        </div>

        <!-- 校验结果 -->
        <div v-for="(f, idx) in validateResult.findings" :key="idx"
          style="margin-bottom: 8px; padding: 8px 12px; border-radius: 6px; font-size: var(--gt-font-size-sm); display: flex; align-items: center; gap: 8px"
          :style="{
            background: f.level === 'error' ? '#fef0f0' : f.level === 'warning' ? '#fdf6ec' : '#f0f9eb',
            border: `1px solid ${f.level === 'error' ? '#fbc4c4' : f.level === 'warning' ? '#f5dab1' : '#c2e7b0'}`,
          }"
        >
          <span style="font-size: var(--gt-font-size-md); flex-shrink: 0">{{ f.level === 'error' ? '❌' : f.level === 'warning' ? '⚠️' : '✅' }}</span>
          <span style="font-weight: 500; min-width: 120px; flex-shrink: 0; color: var(--gt-color-text-regular)">{{ f.category }}</span>
          <span style="color: var(--gt-color-text-primary)">{{ f.message }}</span>
        </div>

        <!-- 全部通过 -->
        <div v-if="validateResult.summary?.errors === 0 && validateResult.summary?.warnings === 0"
          style="text-align: center; padding: 20px; color: var(--gt-color-success); font-size: var(--gt-font-size-base); font-weight: 500">
          🎉 数据一致性校验全部通过
        </div>
      </div>
    </div>
  </el-dialog>

  <!-- ── 账表数据管理弹窗 ── -->
  <LedgerDataManager
    v-if="projectId"
    v-model="dataManagerVisible"
    :project-id="projectId"
    @data-changed="onDataChanged"
    @request-incremental-upload="onIncrementalUpload"
  />

  <!-- ── 导入历史弹窗 ── -->
  <el-dialog v-model="importHistoryVisible" title="导入历史" width="900px" append-to-body destroy-on-close>
    <div v-loading="importHistoryLoading">
      <el-tabs>
        <el-tab-pane label="导入作业">
          <el-empty v-if="importHistoryJobs.length === 0" description="暂无导入记录" />
          <el-table v-else :data="importHistoryJobs" border size="small" style="width: 100%">
            <el-table-column prop="status" label="状态" width="110">
              <template #default="{ row }">
                <el-tag :type="row.status === IMPORT_JOB_STATUS.COMPLETED ? 'success' : row.status === IMPORT_JOB_STATUS.FAILED ? 'danger' : row.status === IMPORT_JOB_STATUS.RUNNING ? 'warning' : 'info'" size="small">{{ row.status }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="progress_pct" label="进度" width="140">
              <template #default="{ row }">
                <el-progress :percentage="Math.max(0, Math.min(row.progress_pct || 0, 100))" :stroke-width="14" />
              </template>
            </el-table-column>
            <el-table-column prop="progress_message" label="阶段" min-width="180" show-overflow-tooltip />
            <el-table-column prop="created_by_name" label="导入人" width="90" />
            <el-table-column prop="created_at" label="时间" width="140">
              <template #default="{ row }"><span class="gt-amt">{{ row.created_at ? new Date(row.created_at).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }) : '—' }}</span></template>
            </el-table-column>
            <el-table-column prop="error_message" label="错误" min-width="180" show-overflow-tooltip>
              <template #default="{ row }">
                <span v-if="row.error_message" style="color: var(--gt-color-coral)">{{ row.error_message }}</span>
                <span v-else style="color: var(--gt-color-text-tertiary)">—</span>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>
        <el-tab-pane label="数据集版本">
          <el-empty v-if="importHistoryDatasets.length === 0" description="暂无数据集" />
          <el-table v-else :data="importHistoryDatasets" border size="small" style="width: 100%">
            <el-table-column prop="status" label="状态" width="110">
              <template #default="{ row }">
                <el-tag :type="row.status === 'active' ? 'success' : row.status === 'failed' ? 'danger' : 'info'" size="small">{{ row.status }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="id" label="ID" width="100" show-overflow-tooltip>
              <template #default="{ row }"><span class="gt-amt">{{ row.id?.slice(0, 8) }}</span></template>
            </el-table-column>
            <el-table-column prop="record_summary" label="数据量" min-width="260">
              <template #default="{ row }">{{ formatRecordSummary(row.record_summary) }}</template>
            </el-table-column>
            <el-table-column prop="activated_at" label="激活时间" width="140">
              <template #default="{ row }"><span class="gt-amt">{{ row.activated_at ? new Date(row.activated_at).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }) : '—' }}</span></template>
            </el-table-column>
            <el-table-column label="操作" width="130" fixed="right">
              <template #default="{ row }">
                <el-button
                  v-if="row.status === 'active' && row.previous_dataset_id"
                  type="warning"
                  link
                  @click="rollbackDataset(row)"
                >
                  回滚到上一版本
                </el-button>
                <span v-else style="color: var(--gt-color-text-tertiary)">—</span>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>
      </el-tabs>
    </div>
  </el-dialog>
</template>

<script setup lang="ts">
import { copyText } from '@/utils/clipboard'
import { ref, computed, onMounted, onUnmounted, onBeforeUnmount, watch, provide, h, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useLedgerUrlSync } from '@/composables/useLedgerUrlSync'
import { Search, Upload, Loading, Warning, Setting, Delete } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox, ElNotification } from 'element-plus'
import { openAccountWorkpaper } from '@/composables/useLedgerAccountWorkpaper'
import LedgerBrowseFilters from '@/components/ledger/LedgerBrowseFilters.vue'
import { ALL_ACCOUNTS, onlyBusinessRows } from '@/utils/ledgerBrowse'
import { MISSING_AUDIT_YEAR_MESSAGE } from '@/composables/useProjectAuditYear'
import { api } from '@/services/apiProxy'
import { ledger as P_ledger, projects as P_proj, materiality as P_mat } from '@/services/apiPaths'
import { fmtAmount, fmtAmountUnit } from '@/utils/formatters'
import { IMPORT_JOB_STATUS } from '@/constants/statusEnum'
import ImportCompletionSummary from '@/components/ImportCompletionSummary.vue'
import { appendFormFields, type IncrementalUploadRequest, type LedgerAppendReport, type VoucherDiffReport } from '@/components/ledger-import/ledgerAppendResult'
import LedgerDataManager from '@/components/ledger-import/LedgerDataManager.vue'
import { buildImportFormData } from '@/utils/importFormData'
import { applyImportPreviewSuccess, buildImportPreviewFormData, buildImportPreviewUrl, resolveImportPreviewSuccess } from '@/utils/importPreview'
import { buildImportJobUrl, fetchImportQueueStatus } from '@/utils/importJobRequest'
import { applyImportSuccess, resolveImportSuccess } from '@/utils/importSuccess'
import { resolveImportCompletionToast, resolveImportFailureMessage, shouldFinishImportPolling, hasImportFailed } from '@/utils/useImportJobFlow'
import { runImportPollingFlow } from '@/utils/useImportPollingFlow'
import { useImportValidation } from '@/utils/useImportValidation'
import { getActiveLedgerDataset, getImportJob, rollbackLedgerDataset, smartPreviewLedgerImport, submitSmartLedgerImport } from '@/services/ledgerImportApi'
import { usePenetrate } from '@/composables/usePenetrate'
import { useFullscreen } from '@/composables/useFullscreen'
import { useDecimalCalc } from '@/composables/useDecimalCalc'
import { numericSortMethod } from '@/utils/numericSort'
import { materializeLedgerWindow } from '@/utils/ledgerDisplay'
import { useLedgerWindow } from '@/composables/useLedgerWindow'
import { downloadLedgerWindow, type LedgerWindowQuery } from '@/services/ledgerWindowApi'
import { buildExtraColumns, buildClipboardTable, fmtExtraCell } from '@/views/ledgerExtraColumns'
import GtAmountCell from '@/components/common/GtAmountCell.vue'
import LedgerWindowPager from '@/components/ledger/LedgerWindowPager.vue'
import AttachVoucherToWpDialog from '@/views/ledger/AttachVoucherToWpDialog.vue'
import { workpaperRouteFromLedger } from '@/utils/voucherLedgerRoute'
import VoucherKeyCandidates from '@/views/ledger/VoucherKeyCandidates.vue'
import VoucherLinkTags from '@/views/ledger/VoucherLinkTags.vue'
import { useVoucherLinkTags } from '@/views/ledger/useVoucherLinkTags'
import { voucherKeyAmbiguityOf, voucherLabel, type VoucherKeyAmbiguity, type VoucherKeyCandidate } from '@/utils/voucherIdentity'
// Domain-split composables (platform-global-hardening Req 6.1/6.3)
import { useLedgerImport } from '@/views/composables/useLedgerImport'
import { useLedgerBalance, resolveDir as _resolveDir, balanceTip as _balanceTip } from '@/views/composables/useLedgerBalance'
import { useLedgerNavigation } from '@/views/composables/useLedgerNavigation'
import { isTextEntryTarget } from '@/utils/shortcuts'

import { handleApiError } from '@/utils/errorHandler'
import { logger } from '@/utils/logger'
import { useAuditContext } from '@/composables/useAuditContext'
import { useProjectStore } from '@/stores/project'
import { parseAuditYear } from '@/utils/resolveAuditYear'

const route = useRoute()
const router = useRouter()
const { syncToUrl, readFromUrl } = useLedgerUrlSync()
const penetrate = usePenetrate()
const { add: decAdd, sub: decSub, sum: decSum } = useDecimalCalc()
const { onContextChange } = useAuditContext()
const projectStore = useProjectStore()
const projectId = computed(() => route.params.projectId as string)
// 年度：路由 ?year= → 项目审计年度（DefaultLayout 的 ProjectContextGate 定下来后才挂本页）；都没有为 null，不按日历猜。
// 原先只读路由：仪表盘、导入完成、报表空态等入口不带 ?year=，四张表请求都缺 year ⇒ 422、整页空白。
const year = computed<number | null>(() => parseAuditYear(route.query.year) ?? projectStore.year)
const mainLedgerWindow = useLedgerWindow()
const tabLedgerWindow = useLedgerWindow()
const tabAuxWindow = useLedgerWindow()
const auxDrillWindow = useLedgerWindow()
const voucherLinks = useVoucherLinkTags(projectId, year) // 已挂 / 已抽于哪些底稿（任务 14，需求 5.2）

// 金额单位（从 active dataset 的 source_summary.amount_unit 读取）
const amountUnit = ref<string>('')
// 数据集来源摘要（供 useDatasetUnitPresentation 消费）
const datasetSourceSummary = ref<Record<string, unknown> | null>(null)

// ─── 数据集单位三态 presenter ──────────────────────────────────────────
import { classifyDatasetUnit } from '@/composables/classifyDatasetUnit'
import { useDatasetUnitPresentation, type DatasetUnitClass } from '@/composables/useDatasetUnitPresentation'

const _ledgerDatasetClassification = computed<DatasetUnitClass>(() =>
  classifyDatasetUnit(datasetSourceSummary.value),
)
const { label: datasetUnitLabel } = useDatasetUnitPresentation(
  _ledgerDatasetClassification,
  datasetSourceSummary,
)

/** 数据集单位的悬停说明：normalized 时给出换算因子（来源单位 → 存储元）。 */
const datasetUnitTitle = computed<string>(() => {
  if (_ledgerDatasetClassification.value !== 'normalized_v1') {
    return '该数据集没有可验证的单位归一合同，按原始数值显示'
  }
  const norm = (datasetSourceSummary.value?.unit_normalization ?? null) as
    | { contract?: { source_unit?: string; factor?: string | number } }
    | null
  const contract = norm?.contract
  const factor = contract?.factor
  const sourceUnit = contract?.source_unit
  if (!factor || !sourceUnit) return '存储单位：元'
  const label = sourceUnit === 'wan' ? '万元' : sourceUnit === 'qian' ? '千元' : '元'
  return `来源单位：${label}，已按 ×${factor} 换算为元存储`
})
// 显示单位切换 — 直接操作 displayPrefs store（全局持久化）
import { useDisplayPrefsStore } from '@/stores/displayPrefs'
import { useTableDensityMetrics } from '@/composables/useTableDensityMetrics'
const displayPrefs = useDisplayPrefsStore()
const densityMetrics = useTableDensityMetrics()
const displayUnit = computed({
  get: () => displayPrefs.amountUnit as 'yuan' | 'wan' | 'qian',
  set: (v: string) => displayPrefs.setUnit(v as any),
})

// ── 账套/年度切换 ──
interface ProjectInfo { id: string; name: string; client_name?: string; wizard_state?: any }
const projectList = ref<ProjectInfo[]>([])
const currentProject = ref<ProjectInfo | null>(null)
const selectedProjectId = ref('')
// 原先 ref(2025)：下面的 watch(immediate) 立即用路由年度覆盖，路由没带时实际是 null（类型却写成 number）
const selectedYear = ref<number | null>(null)

// 保持 selectedYear 与路由 query.year 同步（切换年度后选择器显示正确年份）
watch(year, (newYear) => {
  if (newYear !== selectedYear.value) {
    selectedYear.value = newYear
  }
}, { immediate: true })

const yearOptions = computed(() => {
  const cur = new Date().getFullYear()
  const defaultYears = Array.from({ length: 5 }, (_, i) => cur - i)
  // 合并实际有数据的年度 + 同客户其他项目有数据的年度
  const siblingYearNums = siblingYears.value.map(s => s.year)
  const all = new Set([...defaultYears, ...availableYears.value, ...siblingYearNums])
  return [...all].sort((a, b) => b - a)
})

const availableYears = ref<number[]>([])
const siblingYears = ref<Array<{ year: number; project_id: string; project_name: string }>>([])

// 🔴 优化：把 availableYears 转为 Set，避免每次 includes() 遍历
const availableYearsSet = computed(() => new Set(availableYears.value))

// 同客户其他项目年份映射（供年度选择器显示"其他项目"提示）
const siblingYearMap = computed(() => {
  const map: Record<number, string> = {}
  const availSet = availableYearsSet.value  // 使用 Set 加速查找
  for (const s of siblingYears.value) {
    if (!availSet.has(s.year)) {
      // 取项目名最后的年份部分去掉，只显示简短标识
      map[s.year] = '其他项目'
    }
  }
  return map
})

async function loadAvailableYears() {
  if (!projectId.value) return
  try {
    const data = await api.get(P_ledger.years(projectId.value), {
      validateStatus: (s: number) => s === 200 || s === 404,
    })
    // 404 = 新项目无数据，静默处理
    if (!data || data?.detail) {
      availableYears.value = []
      siblingYears.value = []
      return
    }
    const result = data
    availableYears.value = result?.years ?? []
    siblingYears.value = result?.sibling_years ?? []
    // URL 无 ?year= 时（如导入完成跳转），用最新可用年份回填路由，
    // 避免 loadBalance 以 year=null 发请求 → 后端 422（year 必填）。
    if (!year.value && availableYears.value.length > 0) {
      const latest = Math.max(...availableYears.value)
      router.replace({ query: { ...route.query, year: latest } })
      selectedYear.value = latest
    }
    // 把同客户其他项目的年份也加入 yearOptions（通过合并进 availableYears 的计算）
  } catch {
    availableYears.value = []
    siblingYears.value = []
  }
}

async function loadProjectList() {
  try {
    const data = await api.get(P_proj.list)
    const list = data ?? []
    projectList.value = Array.isArray(list) ? list : []
  } catch {
    projectList.value = []
  }
}

async function loadCurrentProject() {
  if (!projectId.value) return
  try {
    const data = await api.get(P_proj.wizard(projectId.value))
    const ws = data
    const basicInfo = ws?.steps?.basic_info?.data || {}
    currentProject.value = {
      id: projectId.value,
      name: basicInfo.client_name ? `${basicInfo.client_name}_${basicInfo.audit_year || ''}` : projectId.value,
      client_name: basicInfo.client_name || '',
    }
    // 选择器显示当前实际查看的年度（路由 / 默认有数据年度），项目审计年度只作兜底：
    // 原先反过来优先用审计年度，查看 2026 年数据时选择器却显示 2098
    selectedYear.value = year.value ?? (basicInfo.audit_year || null)
  } catch {
    // 回退：从项目列表中找
    const found = projectList.value.find(p => p.id === projectId.value)
    if (found) currentProject.value = found
  }
  selectedProjectId.value = projectId.value
  // 需求 25.1~25.3：加载执行重要性水平和审计期末用于序时账视觉标记
  loadProjectMaterialityAndPeriod()
}

// ── 序时账视觉标记所需数据（需求 25.1~25.3） ──
const performanceMateriality = ref<number>(0)
const auditPeriodEnd = ref<string>('')  // "YYYY-MM-DD"

async function loadProjectMaterialityAndPeriod() {
  if (!projectId.value) return
  try {
    // 获取项目基本信息（含 audit_period_end）
    const proj = await api.get(P_proj.detail(projectId.value))
    if (proj?.audit_period_end) {
      auditPeriodEnd.value = proj.audit_period_end
    }
  } catch { /* ignore */ }
  try {
    // 获取重要性水平（含 performance_materiality）；项目没填审计年度不拼 year=null
    if (selectedYear.value == null) return
    const mat = await api.get(
      `${P_mat.get(projectId.value)}?year=${selectedYear.value}`
    )
    if (mat?.performance_materiality) {
      performanceMateriality.value = Number(mat.performance_materiality) || 0
    }
  } catch { /* ignore */ }
}

function onProjectChange(newId: string) {
  if (newId && newId !== projectId.value) {
    // 年度为空不带 year（原先 String(null) 带成 year=null）
    router.push({ path: `/projects/${newId}/ledger`, query: selectedYear.value == null ? {} : { year: String(selectedYear.value) } })
  }
}

async function onYearChange(newYear: number) {
  // 如果选择的年份在同客户其他项目中（而非当前项目）→ 确认跳转
  const sibling = siblingYears.value.find(s => s.year === newYear)
  if (sibling && !availableYears.value.includes(newYear)) {
    try {
      await ElMessageBox.confirm(
        `${newYear} 年数据在项目「${sibling.project_name}」中，是否跳转到该项目查看？`,
        '跨项目年度切换',
        { confirmButtonText: '跳转', cancelButtonText: '取消', type: 'info' },
      )
      router.push({ path: `/projects/${sibling.project_id}/ledger`, query: { year: String(newYear) } })
    } catch {
      // 用户取消，恢复原年度
      selectedYear.value = year.value
    }
    return
  }
  selectedYear.value = newYear
  router.push({ path: `/projects/${projectId.value}/ledger`, query: { year: String(newYear) } })
}

function goToImport() {
  openImportDialog()
}

/** 跳转到独立账套导入页 */
function navigateToLedgerImport() {
  router.push(`/projects/${projectId.value}/ledger-import`)
}

function goToImportHistory() {
  importHistoryVisible.value = true
  loadImportHistory()
}

// ── 智能导入 ──
const importDialogVisible = ref(false)

// P2-1.3: 耗时预估 computed
const importTotalBytes = computed(() =>
  importFiles.value.reduce((sum, f) => sum + (f.size || 0), 0)
)
const importTotalMB = computed(() => importTotalBytes.value / (1024 * 1024))
const importIsLargeFile = computed(() => importTotalMB.value > 50)
const importEstimateSeconds = computed(() => {
  const mb = importTotalMB.value
  const uploadSec = Math.round(mb / 2.5)  // 20Mbps = 2.5 MB/s
  let processSec: number
  if (mb < 1) processSec = 10
  else if (mb < 5) processSec = Math.round(mb * 11)
  else if (mb < 20) processSec = Math.round(mb * 12)
  else if (mb < 100) processSec = Math.round(mb * 14)
  else processSec = Math.round(mb * 16)
  return uploadSec + processSec
})
const importEstimateText = computed(() => {
  const s = importEstimateSeconds.value
  if (s < 60) return `约 ${s} 秒`
  if (s < 600) return `约 ${Math.round(s / 60)} 分钟`
  return `约 ${Math.round(s / 60)} 分钟（强烈建议后台继续）`
})

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

// P0-U1: 列映射完成率汇总（preview 后用于警告低质量映射）
interface SheetMappingInfo {
  sheet: string
  data_type: string
  mapped: number
  total: number
  rate: number
  unmapped: string[]
}
const mappingCoverage = computed(() => {
  const sheets: SheetMappingInfo[] = []
  let totalMapped = 0
  let totalHeaders = 0
  for (const d of (previewResult.value?.diagnostics || [])) {
    const headers: string[] = d.headers || d.raw_headers || []
    const mapping = d.column_mapping || {}
    const mapped = Object.keys(mapping).length
    const total = headers.length
    const unmapped = headers.filter((h: string) => !mapping[h])
    sheets.push({
      sheet: `${d.file || ''} / ${d.sheet || ''}`,
      data_type: d.data_type || '未知',
      mapped,
      total,
      rate: total > 0 ? Math.round(mapped * 100 / total) : 0,
      unmapped,
    })
    totalMapped += mapped
    totalHeaders += total
  }
  const rate = totalHeaders > 0 ? Math.round(totalMapped * 100 / totalHeaders) : 0
  // 任一 sheet 低于 70% 或整体低于 70% → 触发警告
  const hasLow = sheets.some((s) => s.rate < 70) || rate < 70
  return {
    sheets,
    mapped: totalMapped,
    total: totalHeaders,
    rate,
    hasLow,
    isWarning: hasLow,
  }
})

// ── 数据校验 ──
const validateDialogVisible = ref(false)
const validating = ref(false)
const validateResult = ref<any>(null)

async function runValidation() {
  if (selectedYear.value == null) {
    ElMessage.warning(MISSING_AUDIT_YEAR_MESSAGE)
    return
  }
  validating.value = true
  validateDialogVisible.value = true
  validateResult.value = null
  try {
    const data = await api.get(
      `${P_ledger.validate(projectId.value)}?year=${selectedYear.value}`
    )
    validateResult.value = data
  } catch (e: any) {
    handleApiError(e, '校验')
  } finally {
    validating.value = false
  }
}

// ── 数据去重 ──
const deduping = ref(false)

async function runDedup() {
  if (!projectId.value) return
  if (selectedYear.value == null) {
    ElMessage.warning(MISSING_AUDIT_YEAR_MESSAGE)
    return
  }
  deduping.value = true
  try {
    // 1. 先 dry_run 预览将删除的重复行数
    const preview: any = await api.post(P_ledger.data.dedup(projectId.value), {
      year: selectedYear.value,
      dry_run: true,
    })
    const total = preview?.total_deleted ?? 0
    if (total === 0) {
      ElMessage.success('未检测到重复数据，无需去重')
      return
    }
    const detail = ['tb_balance', 'tb_ledger', 'tb_aux_balance', 'tb_aux_ledger']
      .map((t) => {
        const label = { tb_balance: '余额表', tb_ledger: '序时账', tb_aux_balance: '辅助余额', tb_aux_ledger: '辅助明细' }[t]
        return preview[t] ? `${label}: ${preview[t].toLocaleString()} 行` : null
      })
      .filter(Boolean)
      .join('，')
    // 2. 确认
    await ElMessageBox.confirm(
      `检测到 ${total.toLocaleString()} 行整行完全相同的重复数据（${detail}）。\n` +
        `去重将保留每组首条、删除其余完全相同的行（任一字段有差异的行不会被删，删除的数据进回收站可恢复）。是否继续？`,
      '数据去重确认',
      { type: 'warning', confirmButtonText: '确认去重', cancelButtonText: '取消' }
    )
    // 3. 实际执行（默认软删，进回收站可恢复）
    const result: any = await api.post(P_ledger.data.dedup(projectId.value), {
      year: selectedYear.value,
      dry_run: false,
    })
    const deleted = result?.total_deleted ?? 0
    ElMessage.success(
      `去重完成，共清理 ${deleted.toLocaleString()} 行重复数据（已进回收站，可在"数据管理"中恢复）`
    )
    // 刷新当前视图
    if (currentLevel.value === 'balance') {
      await loadBalance()
    }
  } catch (e: any) {
    if (e === 'cancel' || e === 'close') return
    handleApiError(e, '去重')
  } finally {
    deduping.value = false
  }
}
const importStep = ref<'upload' | 'preview' | 'importing' | 'done'>('upload')
const incrementalUploadRequest = ref<IncrementalUploadRequest | null>(null)
const balanceCarryConfirmed = ref(false)

// 账表数据管理弹窗
const dataManagerVisible = ref(false)

// 导入历史弹窗
const importHistoryVisible = ref(false)
const importHistoryLoading = ref(false)
const importHistoryJobs = ref<any[]>([])
const importHistoryDatasets = ref<any[]>([])

async function loadImportHistory() {
  importHistoryLoading.value = true
  try {
    const [jobsData, datasetsData] = await Promise.allSettled([
      api.get(P_ledger.import.jobs(projectId.value), { params: { year: year.value } }),
      api.get(P_ledger.import.datasets(projectId.value), { params: { year: year.value } }),
    ])
    importHistoryJobs.value = jobsData.status === 'fulfilled' ? (jobsData.value ?? []) : []
    importHistoryDatasets.value = datasetsData.status === 'fulfilled' ? (datasetsData.value ?? []) : []
  } finally {
    importHistoryLoading.value = false
  }
}

async function rollbackDataset(row: { id: string; previous_dataset_id?: string | null }) {
  if (selectedYear.value == null) {
    ElMessage.warning(MISSING_AUDIT_YEAR_MESSAGE)
    return
  }
  try {
    await ElMessageBox.confirm(
      '确认回滚到上一版本？当前版本仍会保留在导入历史中。',
      '回滚数据集',
      { type: 'warning', confirmButtonText: '确认回滚', cancelButtonText: '取消' },
    )
    await rollbackLedgerDataset(
      projectId.value,
      row.id,
      selectedYear.value,
      '用户从导入历史回滚',
    )
    ElMessage.success('回滚成功，已恢复上一版本账套')
    await loadImportHistory()
    await getActiveLedgerDataset(projectId.value, selectedYear.value)
    onDataChanged()
  } catch (error) {
    if (error === 'cancel' || error === 'close') return
    handleApiError(error, '回滚')
  }
}

function formatRecordSummary(summary: Record<string, unknown> | null | undefined) {
  if (!summary) return '—'
  const parts: string[] = []
  if (summary.tb_balance) parts.push(`余额 ${summary.tb_balance}`)
  if (summary.tb_aux_balance) parts.push(`辅助余额 ${summary.tb_aux_balance}`)
  if (summary.tb_ledger) parts.push(`序时账 ${summary.tb_ledger}`)
  if (summary.tb_aux_ledger) parts.push(`辅助明细 ${summary.tb_aux_ledger}`)
  return parts.length > 0 ? parts.join(' / ') : '—'
}

function onDataChanged() {
  // 数据被删除/追加后刷新页面数据
  loadBalance()
  loadAuxBalance()
}

function onIncrementalUpload(request: IncrementalUploadRequest) {
  dataManagerVisible.value = false
  incrementalUploadRequest.value = request
  balanceCarryConfirmed.value = false
  importDialogVisible.value = true
  importStep.value = 'upload'
  importFiles.value = []
  importYear.value = request.year
  ElNotification({
    title: '增量追加模式',
    message: `请上传 ${request.year} 年文件；新版本会继承未覆盖月份，当前账套在成功激活前不会改动`,
    type: 'info',
    duration: 6000,
  })
}
const importFiles = ref<File[]>([])
const importYear = ref<number | undefined>(undefined)
const previewResult = ref<any>(null)
interface ImportValidationItem {
  file?: string | null
  sheet?: string | null
  rule_code: string
  severity: 'fatal' | 'error' | 'warning' | 'info' | string
  message: string
  blocking?: boolean
}

interface ImportValidationSummary {
  total: number
  blocking_count: number
  has_blocking?: boolean
  by_severity: Record<string, number>
}

interface LedgerImportResultPayload {
  imported?: Record<string, number>
  year?: number | null
  diagnostics?: Array<Record<string, unknown>>
  validation?: ImportValidationItem[]
  validation_summary?: ImportValidationSummary
  errors?: string[]
  batch_id?: string | null
  append?: LedgerAppendReport | null
  voucher_diff?: VoucherDiffReport | null
}

const importedResult = ref<LedgerImportResultPayload | null>(null)
const uploadToken = ref('')
const previewing = ref(false)
const importing = ref(false)
const importProgressPct = ref(0)
const uploadRef = ref()

const DATA_TYPE_LABELS: Record<string, string> = {
  tb_balance: '余额表',
  tb_ledger: '序时账',
  tb_aux_balance: '辅助余额',
  tb_aux_ledger: '辅助明细',
}

const importedResultSummaryEntries = computed(() => {
  const imported = importedResult.value?.imported || {}
  return Object.entries(imported).map(([key, value]) => ({
    key,
    label: DATA_TYPE_LABELS[key] || key,
    value: `${typeof value === 'number' ? value.toLocaleString() : value} 条`,
  }))
})

const {
  validationSummary: importValidationSummary,
  groupedValidationItems: groupedImportValidationItems,
  validationSummaryAlertType: importValidationSummaryAlertType,
  validationSummaryTitle: importValidationSummaryTitle,
} = useImportValidation<ImportValidationItem, ImportValidationSummary>(
  () => importedResult.value?.validation,
  () => importedResult.value?.validation_summary,
)

// ── 列映射手动调整 ──
const userColumnMapping = ref<Record<string, Record<string, string>>>({})
// key: "filename/sheet", value: {原始列名: 标准字段名}

const STANDARD_FIELDS = [
  { value: '', label: '（不映射）' },
  { value: 'account_code', label: '科目编码' },
  { value: 'account_name', label: '科目名称' },
  { value: 'voucher_date', label: '凭证日期' },
  { value: 'voucher_no', label: '凭证号' },
  { value: 'debit_amount', label: '借方金额' },
  { value: 'credit_amount', label: '贷方金额' },
  { value: 'opening_balance', label: '期初余额' },
  { value: 'closing_balance', label: '期末余额' },
  { value: 'aux_dimensions', label: '核算维度（混合）' },
  { value: 'aux_type', label: '辅助类型' },
  { value: 'aux_code', label: '辅助编码' },
  { value: 'aux_name', label: '辅助名称' },
  { value: 'summary', label: '摘要' },
  { value: 'direction', label: '借贷方向' },
  { value: 'preparer', label: '制单人' },
  { value: 'accounting_period', label: '会计期间' },
]

function initColumnMapping() {
  userColumnMapping.value = {}
  if (!previewResult.value?.diagnostics) return
  for (const d of previewResult.value.diagnostics) {
    const key = `${d.file}/${d.sheet}`
    const mapping: Record<string, string> = {}
    if (d.column_mapping) {
      for (const [col, field] of Object.entries(d.column_mapping)) {
        if (field) mapping[col] = field as string
      }
    }
    userColumnMapping.value[key] = mapping
  }
}

// ── 后台导入轮询状态 ──
const bgImportPolling = ref(false)
const bgImportMessage = ref('')

// 是否有正在进行的导入（用于空状态提示）
const isImportActive = ref(false)

// ── 导入状态后台轮询（需求 22.1、22.2） ──
let _importStatusTimer: ReturnType<typeof setInterval> | null = null
let _importStatusPollCount = 0
const MAX_IMPORT_POLL_COUNT = 200  // 200 × 3s = 10 分钟

function startImportStatusPolling(jobId: string) {
  stopImportStatusPolling()
  _importStatusPollCount = 0
  _importStatusTimer = setInterval(async () => {
    _importStatusPollCount++
    if (_importStatusPollCount > MAX_IMPORT_POLL_COUNT) {
      stopImportStatusPolling()
      ElNotification({
        title: '导入超时',
        message: '导入任务超过 10 分钟未完成，请稍后在导入历史中查看结果',
        type: 'warning',
        duration: 6000,
      })
      return
    }
    try {
      // 实际后端路由：GET /api/projects/{project_id}/ledger-import/jobs/{job_id}
      const status = await getImportJob(projectId.value, jobId)
      const jobStatus = status?.status
      if (jobStatus === IMPORT_JOB_STATUS.COMPLETED) {
        stopImportStatusPolling()
        ElNotification({
          title: '导入完成',
          message: status?.message || status?.progress_message || '账套数据已成功导入',
          type: 'success',
          duration: 5000,
        })
        // 需求 22.2：自动刷新余额表
        _auxBalanceLoadedKey.value = ''
        loadAvailableYears()
        loadBalance()
        if (balanceTab.value === 'aux') {
          loadAllAuxBalance()
        }
      } else if (jobStatus === 'failed' || jobStatus === 'timed_out' || jobStatus === 'canceled') {
        stopImportStatusPolling()
        ElNotification({
          title: '导入失败',
          message: status?.message || status?.error_message || '账套数据导入失败，请检查文件格式',
          type: 'error',
          duration: 8000,
        })
      }
    } catch {
      // 网络错误时继续轮询，不中断
    }
  }, 3000)
}

function stopImportStatusPolling() {
  if (_importStatusTimer !== null) {
    clearInterval(_importStatusTimer)
    _importStatusTimer = null
  }
  _importStatusPollCount = 0
}

function openImportDialog(options: { autoRecoverActiveJob?: boolean } = {}) {
  incrementalUploadRequest.value = null
  balanceCarryConfirmed.value = false
  importDialogVisible.value = true
  importStep.value = 'upload'
  importFiles.value = []
  importYear.value = selectedYear.value || year.value || undefined
  previewResult.value = null
  importedResult.value = null
  uploadToken.value = ''
  importing.value = false
  previewing.value = false
  bgImportPolling.value = false
  bgImportMessage.value = ''
  uploadRef.value?.clearFiles?.()
  // P1-2.1: 检查活跃 job
  // - 顶栏跳转回来（autoRecoverActiveJob=true）：直接静默跳 importing step
  // - 用户主动开新导入（默认）：弹对话框让用户选择处理方式
  if (options.autoRecoverActiveJob) {
    void recoverActiveImportJobSilent()
  } else {
    void checkActiveJobBeforeUpload()
  }
}

/**
 * 静默恢复进度（顶栏跳转场景）：
 * - 有活跃 job：跳 importing step 显示进度
 * - 最近 5 分钟内 failed：提示错误
 * - 其他：保持 upload step
 */
async function recoverActiveImportJobSilent() {
  if (!projectId.value) return
  try {
    const resp: any = await api.get(
      P_ledger.import.activeJob(projectId.value),
      { validateStatus: (s: number) => s < 600 },
    )
    if (resp?.status === 'processing' && resp.job_id) {
      importStep.value = 'importing'
      bgImportPolling.value = true
      bgImportMessage.value = `[${resp.progress ?? 0}%] ${resp.message || '后台导入中...'}（从后台恢复）`
      startImportStatusPolling(resp.job_id)
    } else if (resp?.status === 'failed' && resp.job_id) {
      ElNotification({
        title: '导入失败',
        message: `最近一次导入失败：${resp.message || '未知错误'}`,
        type: 'error',
        duration: 6000,
      })
    }
    // completed/canceled 不提示（顶栏 pollImportQueue 已经弹过 toast）
  } catch {
    // ignore
  }
}

/**
 * 上传前检测是否已有活跃 job。
 * 修复 P0：弹确认框让用户选，而非强制跳进度视图——
 * - 查看进度：跳 importing step 追踪旧 job
 * - 取消旧作业：先 cancel 再留在 upload step 让用户重新提交
 * - 稍后：仅提示，保持 upload step，用户自行等待
 */
async function checkActiveJobBeforeUpload() {
  if (!projectId.value) return
  try {
    const resp: any = await api.get(
      P_ledger.import.activeJob(projectId.value),
      { validateStatus: (s: number) => s < 600 },
    )
    if (resp?.status !== 'processing' || !resp.job_id) return

    const pct = resp.progress ?? 0
    const phase = resp.phase || 'writing'
    const activeJobId = resp.job_id

    try {
      const result: any = await ElMessageBox({
        title: '检测到导入作业进行中',
        message: `当前项目已有导入作业进行中（${phase} ${pct}%）。请选择如何处理：`,
        showCancelButton: true,
        showConfirmButton: true,
        distinguishCancelAndClose: true,
        confirmButtonText: '查看进度',
        cancelButtonText: '取消旧作业并新建',
        type: 'warning',
      })
      // Element Plus MessageBoxData 类型是 `{value, action} & Action` 交叉类型，
      // TS 塌陷为 never，需 any 断言；resolve 时 result 可能是 'confirm' 字符串
      // 或 {action:'confirm', value}，兼容处理
      const action = typeof result === 'string' ? result : result?.action
      if (action === 'confirm') {
        // 查看进度
        importStep.value = 'importing'
        bgImportPolling.value = true
        bgImportMessage.value = `[${pct}%] ${resp.message || '后台导入中...'}`
        startImportStatusPolling(activeJobId)
      }
    } catch (err: any) {
      // reject 时 err 通常是 'cancel' | 'close' 字符串（Element Plus 默认行为）
      const action = typeof err === 'string' ? err : err?.action
      if (action === 'cancel') {
        // 用户选"取消旧作业"
        try {
          await api.post(
            P_ledger.import.jobCancel(projectId.value, activeJobId),
          )
          ElMessage.success('旧作业已取消，可开始新导入')
        } catch (e: any) {
          handleApiError(e, '取消旧作业')
        }
      }
      // action === 'close'：稍后 → 什么都不做
    }
  } catch {
    // 网络异常不影响 dialog 正常打开
  }
}

function openImportDialogFromRoute() {
  // 顶栏跳回时静默恢复进度，不弹"请选择"对话框打扰用户
  openImportDialog({ autoRecoverActiveJob: true })
  const nextQuery = { ...route.query }
  delete nextQuery.import
  router.replace({ path: route.path, query: nextQuery })
}

function onImportFileChange(file: any) {
  if (file?.raw) {
    uploadToken.value = ''
    importFiles.value.push(file.raw)
    // 百万行优化：大文件提示建议使用 CSV 格式（Excel 全量加载内存，CSV 可流式处理）
    const sizeMB = (file.raw.size || 0) / (1024 * 1024)
    const isExcel = /\.xlsx?$/i.test(file.raw.name || '')
    if (sizeMB > 50 && isExcel) {
      ElMessage.warning({
        message: `文件较大（${sizeMB.toFixed(0)} MB），建议将 Excel 另存为 CSV 格式后上传，可显著加快导入速度并降低内存占用`,
        duration: 8000,
        showClose: true,
      })
    }
  }
}

async function doPreview() {
  if (!importFiles.value.length) return
  previewing.value = true
  importProgressPct.value = 0
  ;(globalThis as any).__suppressTimeoutToast = true
  // 上传进度占 0~70%，后端解析占 70~100%
  const parseTimer = { id: null as ReturnType<typeof setInterval> | null }
  try {
    const formData = buildImportPreviewFormData(importFiles.value)
    const url = buildImportPreviewUrl({
      basePath: P_ledger.smartPreview(projectId.value),
      year: importYear.value,
      previewRows: 50,
    })
    const data = await api.post(url, formData, {
      timeout: 600000,
      _silent: true,
      onUploadProgress: (evt: any) => {
        // 上传阶段：0~70%
        if (evt.total) {
          importProgressPct.value = Math.min(70, Math.round((evt.loaded / evt.total) * 70))
        }
      },
    } as any)
    // 上传完成，后端解析中 70~95%（模拟，因为无法获取后端进度）
    importProgressPct.value = 75
    parseTimer.id = setInterval(() => {
      if (importProgressPct.value < 95) {
        importProgressPct.value += 2
      }
    }, 500)
    // 实际结果已返回
    if (parseTimer.id) clearInterval(parseTimer.id)
    importProgressPct.value = 100
    const previewSuccess = resolveImportPreviewSuccess({
      result: data,
      nextStage: 'preview' as const,
      getUploadToken: result => result?.upload_token,
      getYear: result => result?.year,
    })
    await applyImportPreviewSuccess({
      previewSuccess,
      applyUploadToken: (value) => { uploadToken.value = value },
      applyPayload: (payload) => { previewResult.value = payload },
      enterStage: (stage) => { importStep.value = stage },
      afterEnterStage: async ({ payload, nextStage, uploadToken: landedUploadToken, year: landedYear }) => {
        void payload
        void nextStage
        void landedUploadToken
        void landedYear
        initColumnMapping()
      },
    })
  } catch (e: any) {
    if (!e?.response) {
      handleApiError(e, '解析')
    }
  } finally {
    if (parseTimer.id) clearInterval(parseTimer.id)
    importProgressPct.value = 0
    previewing.value = false
    ;(globalThis as any).__suppressTimeoutToast = false
  }
}

async function doImport() {
  if ((!importFiles.value.length && !uploadToken.value) || !projectId.value) return
  importing.value = true
  _importPollingAborted = false
  importStep.value = 'importing'
  bgImportPolling.value = true

  try {
    const yr = previewResult.value?.year || importYear.value
    const mappingParam = Object.keys(userColumnMapping.value).length > 0
      ? JSON.stringify(userColumnMapping.value)
      : ''
    const formData = buildImportFormData({
      files: importFiles.value,
      uploadToken: uploadToken.value,
      mappingFieldName: 'custom_mapping',
      mappingPayload: mappingParam,
    })
    for (const [key, value] of Object.entries(
      appendFormFields(incrementalUploadRequest.value, balanceCarryConfirmed.value),
    )) {
      formData.append(key, value)
    }
    const url = buildImportJobUrl({
      basePath: P_ledger.smartImport(projectId.value),
      year: yr,
      uploadToken: uploadToken.value,
    })
    const data = await submitSmartLedgerImport(projectId.value, url, formData)
    uploadToken.value = data?.upload_token || uploadToken.value
    const importJobId = data?.job_id || null
    if (!importJobId) {
      throw new Error('导入任务提交成功但未返回 job_id，请刷新后在导入历史查看任务状态')
    }

    // 需求 22.1：启动后台状态轮询（用户关闭弹窗后继续通知）
    startImportStatusPolling(importJobId)

    await runImportPollingFlow({
      maxPolls: 400,
      timeoutMessage: '导入任务仍在后台运行，请稍后刷新页面查看结果',
      onWait: () => new Promise<void>(resolve => setTimeout(resolve, 3000)),
      fetchStatus: () => {
        // 用户已点"关闭（后台继续）"，中断前台轮询
        if (_importPollingAborted) throw new Error('__ABORTED__')
        return fetchImportQueueStatus(() => getImportJob(projectId.value, importJobId))
      },
      onStatus: (status) => {
        if (status && typeof status === 'object') {
          const pct = status.progress ?? 0
          const msg = status.message || ''
          bgImportMessage.value = `[${pct}%] ${msg}`
        }
      },
      shouldFinish: (status) => shouldFinishImportPolling(status),
      hasFailed: (status) => hasImportFailed(status),
      getFailureMessage: (status) => status?.message || '导入失败',
      shouldIgnoreError: (error) => (error as Error)?.message === '__ABORTED__',
      onSuccessStatus: (status) => {
        const payload = status?.result
        const importSuccess = resolveImportSuccess({
          result: payload,
          nextStage: 'done' as const,
        })
        const completionToast = resolveImportCompletionToast(
          status?.message || null,
          payload?.validation_summary as any,
        )
        if (completionToast.type === 'warning') {
          ElMessage.warning(completionToast.message)
        } else {
          ElMessage.success(completionToast.message)
        }
        return applyImportSuccess({
          success: importSuccess,
          applyResult: (result: any) => { importedResult.value = result },
          enterStage: (stage) => { importStep.value = stage },
          afterEnterStage: async () => {
            // 导入已在前台完成，停止后台轮询避免重复通知
            stopImportStatusPolling()
            _auxBalanceLoadedKey.value = ''
            await getActiveLedgerDataset(projectId.value, yr)
            loadAvailableYears()
            loadBalance()
            if (balanceTab.value === 'aux') {
              loadAllAuxBalance()
            }
          },
        })
      },
    })
  } catch (e: any) {
    const errValidation = e?.response?.data?.validation as ImportValidationItem[] | undefined
    const errMsg = resolveImportFailureMessage(
      errValidation,
      e?.response?.data?.detail || e?.message || '导入失败',
    )
    handleApiError(e, '操作')
    stopImportStatusPolling()
    importStep.value = 'preview'
    // P1-U4: 失败后主动询问下一步（不强推，关闭即视为"留在预览"自行决定）
    _showFailureActionPrompt(errMsg)
  } finally {
    importing.value = false
    bgImportPolling.value = false
  }
}

/** flag：避免 before-close 钩子和 onMoveToBackground 重复弹 toast */
const _closingAsBackground = ref(false)
/** flag：用户点"关闭（后台继续）"后中断前台轮询循环 */
let _importPollingAborted = false
/** 组件销毁时清理未触发的弹框计时器 */
let _completionPromptTimer: number | null = null

/**
 * P1-U4: 失败后提示用户下一步操作。
 * 不阻断用户在 preview 继续手动调映射后"确认导入"重试，也提供"导入历史"入口查看完整 diagnostics。
 */
function _showFailureActionPrompt(errMsg: string) {
  ElMessageBox({
    title: '导入失败',
    message: `${errMsg.slice(0, 300)}\n\n可选操作：\n• 返回预览调整列映射后重新导入\n• 查看导入历史查看完整诊断`,
    showCancelButton: true,
    showConfirmButton: true,
    distinguishCancelAndClose: true,
    confirmButtonText: '返回预览重试',
    cancelButtonText: '查看导入历史',
    type: 'error',
  }).catch((err: any) => {
    const action = typeof err === 'string' ? err : err?.action
    if (action === 'cancel') {
      goToImportHistory()
    }
    // close: 什么都不做
  })
}

function onMoveToBackground() {
  // worker 后端继续跑，关闭 dialog；顶栏进度环持续追踪
  // 设 flag 避免 before-close 钩子重复弹 toast
  _closingAsBackground.value = true
  // 中断前台 runImportPollingFlow 循环，避免后续 canceled/failed 弹错误弹窗
  _importPollingAborted = true
  importDialogVisible.value = false
  ElMessage.success({
    message: '已转入后台，顶栏"导入中"进度环可追踪进度',
    duration: 4000,
  })
}

// P3-U3: 导入成功引导卡片的 3 个入口
function onGuideViewTree() {
  importDialogVisible.value = false
  _auxBalanceLoadedKey.value = ''
  loadAvailableYears()
  loadBalance()
  dataManagerVisible.value = true  // 打开余额树形 Tab
}
function onGuideValidate() {
  importDialogVisible.value = false
  validateDialogVisible.value = true
  runValidation()
}
function onGuideHistory() {
  importDialogVisible.value = false
  goToImportHistory()
}

/**
 * dialog 关闭前钩子：importing 态下关闭视同"放后台继续"，弹 toast 引导。
 * 若由 onMoveToBackground 主动触发则跳过 toast（那边已经弹过）。
 */
function onDialogBeforeClose(done: () => void) {
  if (_closingAsBackground.value) {
    _closingAsBackground.value = false
    done()
    return
  }
  if (importStep.value === 'importing' && !importing.value) {
    // × / Esc 关闭 importing dialog → 视同放后台，中断前台轮询
    _importPollingAborted = true
    // × / Esc 关闭 importing dialog → 视同放后台
    ElMessage.success({
      message: '已转入后台，顶栏"导入中"进度环可追踪进度',
      duration: 4000,
    })
  }
  done()
}

function onImportDone() {
  importDialogVisible.value = false
  // 清除缓存，强制重新加载
  _auxBalanceLoadedKey.value = ''
  loadAvailableYears()
  loadBalance()
  // 如果当前在辅助余额表 Tab，也刷新
  if (balanceTab.value === 'aux') {
    loadAllAuxBalance()
  }
  // P2-5.2: 询问是否立即查看树形视图验证数据
  // 延迟 350ms（元素 dialog 关闭动画 ~300ms）再弹确认框，避免两层 dialog 叠加
  _completionPromptTimer = window.setTimeout(() => {
    _completionPromptTimer = null
    if (!importDialogVisible.value && projectId.value) {
      ElMessageBox.confirm(
        '账套导入完成。是否立即打开"账表数据管理 · 余额树形"验证数据正确性？',
        '导入完成',
        {
          confirmButtonText: '打开树形视图',
          cancelButtonText: '稍后',
          type: 'success',
        },
      ).then(() => {
        dataManagerVisible.value = true
      }).catch(() => {
        // 用户选稍后，什么都不做
      })
    }
  }, 350)
}

// 路由变化时重新加载（不在初始化时触发，由 onMounted 处理）
let _initialized = false

// V3 Req 5.1：上下文（projectId/year）变化时自动重载（替代原 watch）
onContextChange(() => {
  if (!_initialized) return
  // 上下文去重（2026-10-27）：URL 年度回填（loadAvailableYears 的 router.replace）
  // 会再次触发本回调，若不拦截会与 switchToAuxTab 首次加载竞态——
  // 先发的辅助余额请求返回后被这里的重置逻辑清掉 → 需点两次 tab 才有数据。
  // 同一 pid+year 不重复清缓存/重载；项目或年度真的变了才走完整重置。
  const ctxKey = `${projectId.value}_${year.value ?? selectedYear.value}`
  if (ctxKey === _lastAuxCtx) return
  _lastAuxCtx = ctxKey
  if (projectId.value) {
    _auxBalanceLoadedKey.value = ''  // 清除辅助余额表缓存
    mainLedgerWindow.clear()
    tabLedgerWindow.clear()
    tabAuxWindow.clear()
    auxDrillWindow.clear()
    tabLedgerAccount.value = ''
    tabLedgerItems.value = []
    tabAuxAccount.value = ''
    tabAuxType.value = ''
    tabAuxCode.value = ''
    tabAuxLedgerItems.value = []
    tabLedgerKeyword.value = ''
    tabAuxKeyword.value = ''
    tabLedgerAmountDir.value = 'all'
    tabAuxAmountDir.value = 'all'
    tabAuxProjectTypes.value = []
    loadCurrentProject()
    loadAvailableYears()
    currentLevel.value = 'balance'
    breadcrumbs.value = [{ label: '账簿查询', level: 'balance' }]
    loadBalance()
    loadActiveBrowseTab()
  }
})

watch(() => route.query.import, (val) => {
  if (!_initialized) return
  if (val === '1') {
    openImportDialogFromRoute()
  }
})

const loading = ref(false)
const tableHeight = ref(Math.max(400, window.innerHeight - 240))

// ── 全屏模式 ──
const { isFullscreen, toggleFullscreen } = useFullscreen()
const penetrationRef = ref<HTMLElement | null>(null)

// 全屏切换时调整表格高度
watch(isFullscreen, (val) => {
  if (val) {
    tableHeight.value = window.innerHeight - 140
  } else {
    tableHeight.value = Math.max(400, window.innerHeight - 240)
  }
})

// ── 行选择 ──
const selectedRows = ref<any[]>([])

function onSelectionChange(rows: any[]) {
  selectedRows.value = rows
}

// ── 右键菜单 ──
const contextMenu = ref({ visible: false, x: 0, y: 0, row: null as any })

function onRowContextMenu(row: any, _col: any, event: MouseEvent) {
  event.preventDefault()
  contextMenu.value = { visible: true, x: event.clientX, y: event.clientY, row }
  // 点击其他地方关闭
  const close = () => { contextMenu.value.visible = false; document.removeEventListener('click', close) }
  setTimeout(() => document.addEventListener('click', close), 0)
}

function onContextAction(action: string) {
  const row = contextMenu.value.row
  if (!row) return
  if (action === 'drill') {
    if (currentLevel.value === 'balance') drillToLedger(row)
    else if (currentLevel.value === 'ledger') drillToVoucher(row)
  } else if (action === 'copy') {
    copySelectedRows(row)
  } else if (action === 'voucher') {
    openAttachToWorkpaper(row)
  } else if (action === 'workpaper') {
    void openAccountWorkpaper(router, projectId.value, row?.account_code)
  }
}

// ── 挂凭到底稿（序时账 ↔ 底稿凭证检查联动）──
const attachDialogVisible = ref(false)
const attachVouchers = ref<Array<{ voucherNo: string; voucherDate?: string | null; voucherType?: string | null; companyCode?: string | null; accountCode?: string | null }>>([])
/** 当前凭证所有分录涉及的科目编码（去重），供弹窗推荐底稿 */
const attachAllAccountCodes = ref<string[]>([])

/** 从当前行/选中行/当前凭证收集待挂凭证并打开弹窗 */
function openAttachToWorkpaper(fallbackRow?: any) {
  // 候选行：优先选中行 → 回退右键行；凭证层则用当前凭证
  const pool: any[] = selectedRows.value.length > 0
    ? selectedRows.value
    : (fallbackRow ? [fallbackRow] : [])

  const seen = new Set<string>()
  const list: Array<{ voucherNo: string; voucherDate?: string | null; voucherType?: string | null; companyCode?: string | null; accountCode?: string | null }> = []
  for (const r of pool) {
    const vno = String(r?.voucher_no || '').trim()
    if (!vno) continue
    // 🔴 去重键 = 主体 + 日期 + 凭证字 + 号：凭证号跨日重复（单号最多对应 83 个日期），同日同号也可能是
    //    多张凭证（FY-0003 / ZZ-0003），一套账还可能有两个主体。少一样就会把两张凭证并成一条，只挂进去一张。
    const vdate = normalizeVoucherDate(r?.voucher_date)
    const vtype = rowVoucherType(r)
    const key = `${vno}@${vdate || ''}@${vtype ?? '?'}@${r?.company_code ?? '?'}`
    if (seen.has(key)) continue
    seen.add(key)
    list.push({
      voucherNo: vno,
      voucherDate: vdate,
      voucherType: vtype,
      companyCode: r?.company_code ?? null,
      accountCode: r?.account_code || currentAccount.value || null,
    })
  }
  // 凭证层：右键行无 voucher_no 时用当前凭证兜底（带当前穿透的日期与凭证字）
  if (list.length === 0 && currentLevel.value === 'voucher' && currentVoucher.value) {
    list.push({
      voucherNo: currentVoucher.value,
      voucherDate: currentVoucherDate.value || null,
      voucherType: currentVoucherType.value,
      companyCode: currentVoucherCompany.value,
      accountCode: currentAccount.value || null,
    })
  }

  if (list.length === 0) {
    ElMessage.warning('请在明细账/凭证层选择带凭证号的行后再挂凭')
    return
  }
  attachVouchers.value = list
  // 从当前凭证所有分录提取涉及的科目（多对多凭证推荐所有相关底稿）
  attachAllAccountCodes.value = extractAllAccountCodes()
  attachDialogVisible.value = true
}

/** 从当前凭证分录中提取所有涉及的科目编码（去重） */
function extractAllAccountCodes(): string[] {
  const codes = new Set<string>()
  // 凭证层：从 voucherItems 取所有分录的科目
  for (const row of voucherItems.value) {
    const code = String(row?.account_code ?? '').trim()
    if (code && row?._type !== 'subtotal' && row?._type !== 'view_subtotal') {
      codes.add(code)
    }
  }
  // 如果不在凭证层（如从明细账层挂凭），voucherItems 可能为空，
  // 退化为从当前穿透的科目取
  if (codes.size === 0 && currentAccount.value) {
    codes.add(currentAccount.value)
  }
  return [...codes]
}

/** 挂凭到当前凭证（凭证层工具栏按钮） */
function attachCurrentVoucher() {
  if (!currentVoucher.value) {
    ElMessage.warning('请先穿透到某张凭证')
    return
  }
  attachVouchers.value = [{
    voucherNo: currentVoucher.value,
    voucherDate: currentVoucherDate.value || null,
    voucherType: currentVoucherType.value,
    companyCode: currentVoucherCompany.value,
    accountCode: currentAccount.value || null,
  }]
  // 从当前凭证所有分录提取涉及的科目（多对多凭证推荐所有相关底稿）
  attachAllAccountCodes.value = extractAllAccountCodes()
  attachDialogVisible.value = true
}

/** 挂凭后只重查这几张凭证的已挂标识 */
const onVouchersAttached = (p: { voucherKeys: string[] }) => void voucherLinks.refresh(p.voucherKeys)
/**
 * 打开底稿（挂凭结果「打开底稿」/ 已挂标签）：带返回地址（当前穿透现场在地址里），挂凭结果打开时再带来源标记，
 * 底稿顶部的待导入提示据此默认展开（spec voucher-workflow-linkage-lineage-closure R3.2 / R3.3）
 */
function onNavigateToWp(payload: { workpaperId: string }, fromAttach = true) {
  router.push(workpaperRouteFromLedger(projectId.value, payload.workpaperId, { returnTo: route.fullPath, fromAttach }))
}

/** 复制/导出排除的内部字段（含 raw_extra / extra_fields 对象本身，避免 [object Object]）。 */
const COPY_EXCLUDE_KEYS = ['_type', '_isGroup', '_isSubtotal', '_tree_key', '_hasChildren', 'children', 'id', 'project_id', 'dataset_id', 'is_deleted', 'company_code', 'currency_code', 'raw_extra', 'extra_fields']

/** 复制选中行到剪贴板（Tab 分隔，可直接粘贴到 Excel） */
async function copySelectedRows(fallbackRow?: any) {
  const rows = selectedRows.value.length > 0 ? selectedRows.value : (fallbackRow ? [fallbackRow] : [])
  if (rows.length === 0) return
  const { lines } = buildClipboardTable(rows, COPY_EXCLUDE_KEYS)
  const text = lines.join('\n')
  void copyText(text).then(() => {
    ElMessage.success(`已复制 ${rows.length} 行`)
  })
}

/** 复制本凭证全部分录到剪贴板（Tab 分隔，可直接粘贴到 Excel） */
async function copyCurrentVoucher() {
  const rows = voucherItems.value.filter(r => r._type !== 'subtotal' && r._type !== 'view_subtotal')
  if (rows.length === 0) {
    ElMessage.warning('本凭证无分录可复制')
    return
  }
  const { header, lines } = buildClipboardTable(rows, COPY_EXCLUDE_KEYS)
  const text = [header, ...lines].join('\n')
  void copyText(text).then(() => {
    ElMessage.success(`已复制凭证 ${currentVoucher.value} 共 ${rows.length} 条分录`)
  })
}

// 「抽中本凭证」已删除（spec voucher-workflow-linkage-lineage-closure R3.1）：它登记的凭证不属于任何底稿，没有后续落点；
// 挂凭只经「挂凭到底稿」
type Level = 'balance' | 'ledger' | 'voucher' | 'aux_balance' | 'aux_ledger'
const currentLevel = ref<Level>('balance')
const currentAccount = ref('')
const currentAccountOpening = ref(0)  // 穿透时记录期初余额
const currentAuxOpening = ref(0)  // 辅助明细穿透时记录期初余额
const currentVoucher = ref('')
const currentVoucherMonth = ref<number | null>(null)
// 🔴 凭证号在真实数据中不唯一（实测 8 个项目里 7 个跨月/跨日重复，单号最多对应
// 83 个不同日期）。(voucher_date, voucher_no) 才唯一对应一张凭证，故穿透时带上日期。
const currentVoucherDate = ref<string>('')
// 凭证字：同日同号也可能是多张凭证（四川物流 2025-01-07 的 FY-0003 与 ZZ-0003）。null = 不知道，
// 交给后端判断；命中多张时后端回 409 + 候选（voucherCandidates），用户选一张再穿透，不合并分录。
const currentVoucherType = ref<string | null>(null)
// 主体：一套账两个主体同日同号同凭证字时（真库 3 个已软删的性能测试项目各 92 组），选候选不带主体会再次 409、永远打不开
const currentVoucherCompany = ref<string | null>(null)
const voucherAmbiguity = ref<VoucherKeyAmbiguity | null>(null)
const currentAuxType = ref('')
const currentAuxCode = ref('')
const searchKeyword = ref('')
const balanceFilter = ref('all')
const treeMode = ref(false)
type BalanceTab = 'account' | 'aux' | 'ledger' | 'aux_detail'
const BALANCE_TABS: readonly string[] = ['account', 'aux', 'ledger', 'aux_detail']
// 切页签会写 URL（多窗口现场恢复），DefaultLayout 按 fullPath 给页面加 key ⇒ 每次切页签都整页重挂、从 URL 恢复。
// 页签在建实例时就按 URL 定（原先挂载完才恢复：先闪一下科目余额表和「暂无账套数据」）；URL 里的非法值按科目余额表处理
const _urlBalanceTab = readFromUrl().balanceTab
const balanceTab = ref<BalanceTab>(BALANCE_TABS.includes(_urlBalanceTab) ? _urlBalanceTab as BalanceTab : 'account')
const auxSearchKeyword = ref('')
const auxFilter = ref('all')
const auxPage = ref(1)
const auxPageSize = ref(100)
const auxPageSizeOptions = [50, 100, 200, 500]
const dateRange = ref<string[] | null>(null)

interface Crumb {
  label: string; level: Level; account?: string; voucher?: string; auxType?: string; auxCode?: string
  voucherDate?: string; voucherType?: string | null; voucherCompany?: string | null; voucherMonth?: number | null
}
const breadcrumbs = ref<Crumb[]>([{ label: '账簿查询', level: 'balance' }])

// ── 数据 ──
const balanceData = ref<any[]>([])
const ledgerItems = ref<any[]>([])
const ledgerTotal = ref(0)
// V3 Req 12.2.1: el-table-v2 虚拟滚动列定义（数据量 > 1000 行时启用）
// V3 Req 12.2.2: 支持列宽拖拽 / 行选择 / 右键菜单 / 排序 / 筛选
const tableWidth = ref(1200)

// 列宽状态（支持拖拽，初始值与默认一致）
const ledgerColumnWidths = ref<Record<string, number>>({
  __selection: 44,
  voucher_date: 110,
  voucher_no: 100,
  summary: 360,
  debit_amount: 140,
  credit_amount: 140,
  balance: 140,
})

// 服务端窗口固定采用规范账序；客户端不再对当前窗口局部排序。

// 筛选状态（摘要关键字 + 借/贷方向）
const ledgerSearchKeyword = ref('')
const ledgerAmountDir = ref<'all' | 'debit' | 'credit'>('all')

// 虚拟滚动列定义（响应式，重算依赖列宽 + 排序态）
const ledgerVirtualColumns = computed(() => {
  const w = ledgerColumnWidths.value
  const sortKey: string | undefined = undefined
  // 选择列（自定义渲染 + 表头全选）
  const cols: any[] = [
    {
      key: '__selection',
      dataKey: '__selection',
      title: '',
      width: w.__selection,
      align: 'center',
      cellRenderer: ({ rowData }: any) =>
        h('input', {
          type: 'checkbox',
          class: 'gt-ledger-vrow-checkbox',
          checked: ledgerSelectedKeys.value.has(rowKeyOf(rowData)),
          onClick: (e: Event) => e.stopPropagation(),
          onChange: (e: Event) => toggleVirtualRowSelection(rowData, (e.target as HTMLInputElement).checked),
        }),
      headerCellRenderer: () =>
        h('input', {
          type: 'checkbox',
          class: 'gt-ledger-vrow-checkbox',
          checked: virtualAllSelected.value,
          indeterminate: virtualPartialSelected.value,
          onClick: (e: Event) => e.stopPropagation(),
          onChange: (e: Event) => toggleVirtualSelectAll((e.target as HTMLInputElement).checked),
        }),
    },
    makeResizableCol('voucher_date', '日期', w.voucher_date, sortKey, {
      cellRenderer: ({ rowData }: any) => {
        const flags = ledgerRowFlags(rowData)
        const children: any[] = flags.map(f =>
          h('span', { class: 'gt-flag-icon', title: f.tip }, f.icon),
        )
        children.push(rowData.voucher_date || '')
        return h('span', { class: 'gt-amt' }, children)
      },
    }),
    makeResizableCol('voucher_no', '凭证号', w.voucher_no, sortKey),
    makeResizableCol('summary', '摘要', w.summary, sortKey, {
      flexGrow: 1,
      cellRenderer: ({ cellData }: any) =>
        h('div', { class: 'gt-summary-cell', style: 'padding: 4px 0' }, cellData ?? ''),
    }),
    makeResizableCol('debit_amount', '借方', w.debit_amount, sortKey, { align: 'right', cellRenderer: amountCellRenderer }),
    makeResizableCol('credit_amount', '贷方', w.credit_amount, sortKey, { align: 'right', cellRenderer: amountCellRenderer }),
    makeResizableCol('balance', '余额', w.balance, sortKey, { align: 'right', cellRenderer: amountCellRenderer }),
    // 非关键列（导入时保留的 raw_extra 业务字段）动态列：固定列（余额）后追加；空数组自然不产出
    ...ledgerExtraColumns.value.map((k) =>
      makeResizableCol(`ef_${k}`, k, w[`ef_${k}`] ?? 140, sortKey, {
        // 额外列纯展示：窗口固定规范账序，不支持把局部页排序伪装成全量排序。
        sortable: false,
        // 额外列视觉区分（Task 8.3*）：与固定列不同底色 class
        class: 'gt-ef-vcell',
        headerClass: 'gt-ef-vcell-hd',
        // el-table-v2 的 dataKey 浅取字段不解析点路径，必须用 cellRenderer 从 rowData.extra_fields 取值渲染为文本；
        // 合成行（期初/月小计）无 extra_fields → fmtExtraCell(undefined) 返回空；非标量值 JSON.stringify（Task 8.3*）
        cellRenderer: ({ rowData }: any) =>
          h('span', { class: 'gt-amt gt-ef-cell' }, fmtExtraCell(rowData?.extra_fields?.[k])),
      }),
    ),
  ]
  return cols
})

/**
 * 虚拟滚动金额单元格渲染器：千分位 + 跟随 displayPrefs 单位/小数位。
 * el-table-v2 不走 <template>，必须用 cellRenderer 显式格式化，
 * 否则直接渲染原始数值（无千分符）。与标准表 GtAmountCell 口径一致。
 */
function amountCellRenderer({ cellData }: any) {
  const txt = fmtAmountUnit(cellData, displayPrefs.amountUnit as any, displayPrefs.decimals, displayPrefs.showZero)
  const negative = typeof cellData === 'number' ? cellData < 0 : Number(cellData) < 0
  return h(
    'span',
    {
      class: ['gt-amt', { 'gt-amount--negative': displayPrefs.negativeRed && negative }],
      style: { fontVariantNumeric: 'tabular-nums', whiteSpace: 'nowrap' },
    },
    txt,
  )
}

/** 构造可调整列宽的列定义（headerCellRenderer 注入 resize handle） */
function makeResizableCol(
  key: string,
  label: string,
  width: number,
  sortKey: string | undefined,
  extra: Record<string, any> = {},
) {
  return {
    key,
    dataKey: key,
    title: label,
    width,
    sortable: false,
    ...extra,
    headerCellRenderer: ({ column }: any) =>
      h(
        'div',
        { class: 'gt-vcol-header', style: { textAlign: extra.align || 'left' } },
        [
          h('span', { class: 'gt-vcol-title' }, sortHeader(label, sortKey, key)),
          h('span', {
            class: 'gt-vcol-resizer',
            onMousedown: (e: MouseEvent) => startColumnResize(e, key, column?.width || width),
            onClick: (e: Event) => e.stopPropagation(),
          }),
        ],
      ),
  }
}

/** 列宽拖拽：mousedown 起始 → mousemove 计算 delta → mouseup 落定 */
function startColumnResize(event: MouseEvent, columnKey: string, startWidth: number) {
  event.preventDefault()
  event.stopPropagation()
  const startX = event.clientX

  function onMove(e: MouseEvent) {
    const delta = e.clientX - startX
    const next = Math.max(60, Math.min(800, startWidth + delta))
    ledgerColumnWidths.value = { ...ledgerColumnWidths.value, [columnKey]: next }
  }

  function onUp() {
    document.removeEventListener('mousemove', onMove)
    document.removeEventListener('mouseup', onUp)
    document.body.style.cursor = ''
  }

  document.body.style.cursor = 'col-resize'
  document.addEventListener('mousemove', onMove)
  document.addEventListener('mouseup', onUp)
}

/** 窗口固定规范账序，表头不显示局部排序状态。 */
function sortHeader(label: string, _currentKey: string | undefined, _columnKey: string) {
  return label
}

/** 行唯一标识（用于选择集去重） */
function rowKeyOf(row: any): string {
  if (!row) return ''
  // 业务行用 id；增强行（期初/小计）用 _type + index 占位（无 id）
  if (row.id) return `id:${row.id}`
  if (row._type) return `${row._type}:${row.voucher_date || ''}:${row.summary || ''}`
  return `${row.voucher_date || ''}:${row.voucher_no || ''}:${row.summary || ''}`
}

/** 选择行 key 集合（虚拟滚动模式专用，不参与 el-table 的 selection-change） */
const ledgerSelectedKeys = ref<Set<string>>(new Set())

/** 全选 / 部分选状态（仅业务行可选，期初/小计不算） */
const virtualSelectableRows = computed(() => ledgerVirtualDisplay.value.filter((r) => r._type === 'normal' || !r._type))
const virtualAllSelected = computed(() => {
  const all = virtualSelectableRows.value
  return all.length > 0 && all.every((r) => ledgerSelectedKeys.value.has(rowKeyOf(r)))
})
const virtualPartialSelected = computed(() => {
  const all = virtualSelectableRows.value
  const selected = all.filter((r) => ledgerSelectedKeys.value.has(rowKeyOf(r))).length
  return selected > 0 && selected < all.length
})

function toggleVirtualRowSelection(row: any, checked: boolean) {
  const key = rowKeyOf(row)
  const next = new Set(ledgerSelectedKeys.value)
  if (checked) next.add(key)
  else next.delete(key)
  ledgerSelectedKeys.value = next
  syncVirtualSelectedRows()
}

function toggleVirtualSelectAll(checked: boolean) {
  const next = new Set<string>()
  if (checked) {
    for (const r of virtualSelectableRows.value) next.add(rowKeyOf(r))
  }
  ledgerSelectedKeys.value = next
  syncVirtualSelectedRows()
}

/** 把虚拟滚动选择集同步到 selectedRows（驱动顶栏"复制选中"按钮） */
function syncVirtualSelectedRows() {
  const keys = ledgerSelectedKeys.value
  selectedRows.value = ledgerVirtualDisplay.value.filter((r) => keys.has(rowKeyOf(r)))
}

/** 虚拟滚动行事件 handlers（右键菜单 + 双击穿透） */
const virtualRowEventHandlers = {
  onContextmenu: ({ rowData, event }: { rowData: any; event: Event }) => {
    onRowContextMenu(rowData, null, event as MouseEvent)
  },
  onDblclick: ({ rowData }: { rowData: any }) => {
    drillToVoucher(rowData)
  },
}

function clearLedgerFilters() {
  ledgerSearchKeyword.value = ''
  ledgerAmountDir.value = 'all'
}

let ledgerFilterTimer: number | null = null
watch([ledgerSearchKeyword, ledgerAmountDir], () => {
  if (!_initialized || currentLevel.value !== 'ledger' || !currentAccount.value) return
  if (ledgerFilterTimer !== null) window.clearTimeout(ledgerFilterTimer)
  ledgerFilterTimer = window.setTimeout(() => {
    ledgerFilterTimer = null
    void loadLedger()
  }, 250)
})

function ledgerVirtualRowClass({ rowData }: { rowData: any }) {
  if (rowData._type === 'opening') return 'gt-ledger-opening'
  if (rowData._type === 'subtotal' || rowData._type === 'view_subtotal') return 'gt-ledger-subtotal'
  return ''
}

/** 序时账窗口展示：服务端给运行余额/月小计，浏览器只物化本窗口。 */
const ledgerDisplay = computed(() =>
  materializeLedgerWindow(mainLedgerWindow.response.value, {
    includeOpening: mainLedgerWindow.position.value === 0,
    syntheticExtra: { account_code: '' },
  }),
)

/** 筛选已进入服务端查询，虚拟表不得再对当前窗口做局部重排。 */
const ledgerVirtualDisplay = computed(() => ledgerDisplay.value)

/**
 * 额外列（extra_fields 业务键）显隐偏好：存「隐藏键集合」到 localStorage（新键默认显示）。
 * 序时账/凭证/辅助明细三处表格共用同一可见集合（Task 8.1*）。
 */
const EXTRA_COL_PREFS_KEY = 'ledger-extra-column-prefs'
const hiddenExtraCols = ref<Set<string>>(new Set())
try {
  const raw = localStorage.getItem(EXTRA_COL_PREFS_KEY)
  if (raw) hiddenExtraCols.value = new Set(JSON.parse(raw))
} catch { /* ignore corrupt prefs */ }
function persistExtraColPrefs() {
  try { localStorage.setItem(EXTRA_COL_PREFS_KEY, JSON.stringify([...hiddenExtraCols.value])) } catch { /* ignore */ }
}
/** 过滤掉被隐藏的额外列键（默认全显）。 */
function visibleExtra(keys: string[]): string[] {
  return hiddenExtraCols.value.size === 0 ? keys : keys.filter((k) => !hiddenExtraCols.value.has(k))
}
/** 切换某额外列显隐并持久化。 */
function toggleExtraCol(key: string, visible: boolean) {
  const next = new Set(hiddenExtraCols.value)
  if (visible) next.delete(key)
  else next.add(key)
  hiddenExtraCols.value = next
  persistExtraColPrefs()
}
/** 全部额外列显示（清空隐藏集合）。 */
function showAllExtraCols() {
  hiddenExtraCols.value = new Set()
  persistExtraColPrefs()
}

/** 序时账明细「非关键列」全部键（未过滤，供 ⚙ 显隐设置列表）。 */
const ledgerExtraAllKeys = computed(() =>
  mainLedgerWindow.extraColumns.value.length
    ? mainLedgerWindow.extraColumns.value
    : buildExtraColumns(ledgerItems.value),
)
/** 序时账明细「非关键列」动态列：键并集经显隐过滤（固定列后追加，空则不追加）。 */
const ledgerExtraColumns = computed(() => visibleExtra(ledgerExtraAllKeys.value))

const voucherItems = ref<any[]>([])
const currentVoucherEvidenceKey = computed<string | null>(() =>
  voucherItems.value.find((row: any) => row.voucher_key)?.voucher_key ?? null,
)
/** 凭证明细「非关键列」全部键（未过滤，供 ⚙ 显隐设置列表）。 */
const voucherExtraAllKeys = computed(() => buildExtraColumns(voucherItems.value))
/** 凭证明细「非关键列」动态列：键并集经显隐过滤（固定列后追加，空则不追加）。 */
const voucherExtraColumns = computed(() => visibleExtra(voucherExtraAllKeys.value))
const auxBalanceItems = ref<any[]>([])
const auxLedgerItems = ref<any[]>([])
const auxLedgerTotal = ref(0)

/** 辅助明细账增强显示：期初行 + 每笔余额 + 月小计行 */
/** 辅助明细账「非关键列」全部键（未过滤，供 ⚙ 显隐设置列表）。 */
const auxLedgerExtraAllKeys = computed(() =>
  auxDrillWindow.extraColumns.value.length
    ? auxDrillWindow.extraColumns.value
    : buildExtraColumns(auxLedgerItems.value),
)
/** 辅助明细账「非关键列」动态列：键并集经显隐过滤（固定列后追加，空则不追加）。 */
const auxLedgerExtraColumns = computed(() => visibleExtra(auxLedgerExtraAllKeys.value))

const auxLedgerDisplay = computed(() =>
  materializeLedgerWindow(auxDrillWindow.response.value, {
    includeOpening: auxDrillWindow.position.value === 0,
    syntheticExtra: { aux_name: '', account_code: '' },
  }),
)

// ── 余额表筛选 + 树形构建 ──
const balanceTableRef = ref<any>(null)
const allExpanded = ref(false)

// 数据溯源：滚动到指定科目并高亮
function _scrollToAccount(accountCode: string) {
  let retries = 0
  const maxRetries = 10

  function tryScroll() {
    retries++
    const tableEl = balanceTableRef.value
    if (!tableEl || !filteredBalance.value.length) {
      if (retries < maxRetries) setTimeout(tryScroll, 300)
      return
    }

    // 在余额数据中找到匹配的行（精确匹配或前缀匹配）
    const rows = filteredBalance.value
    let targetIdx = rows.findIndex((r: any) => r.account_code === accountCode)
    if (targetIdx < 0) {
      targetIdx = rows.findIndex((r: any) => r.account_code?.startsWith(accountCode))
    }
    if (targetIdx < 0) {
      if (retries < maxRetries) setTimeout(tryScroll, 300)
      return
    }

    // 高亮该行
    tableEl.setCurrentRow(rows[targetIdx])

    // 滚动到该行
    setTimeout(() => {
      const tbody = tableEl.$el?.querySelector('.el-table__body-wrapper')
      const rowEls = tbody?.querySelectorAll('tr.el-table__row')
      const rowEl = rowEls?.[targetIdx]
      if (rowEl) {
        rowEl.scrollIntoView({ behavior: 'smooth', block: 'center' })
        // 闪烁高亮
        rowEl.style.transition = 'background 0.3s'
        rowEl.style.background = '#fff3cd'
        setTimeout(() => { rowEl.style.background = '' }, 4000)
      }
    }, 100)
  }

  setTimeout(tryScroll, 500)
}

function toggleExpandAll() {
  allExpanded.value = !allExpanded.value
  // el-table tree 不支持动态切换 default-expand-all，需要手动操作
  if (balanceTableRef.value) {
    const rows = filteredBalance.value
    for (const row of rows) {
      balanceTableRef.value.toggleRowExpansion(row, allExpanded.value)
    }
  }
}

/** 获取科目级次：优先用后端返回的 level 字段，否则从编码推断 */
function getLevel(row: any): number {
  if (row.level != null && row.level > 0) return row.level
  const code = row.account_code || ''
  if (code.includes('.')) return code.split('.').length
  if (code.length <= 4) return 1
  if (code.length <= 6) return 2
  return 3
}

/** 获取科目的父编码（通用规则）
 * 点号分隔：1002.001 → 1002, 1002.001.01 → 1002.001
 * 纯数字：4位为一级，6位为二级（前4位是父），8位为三级（前6位是父）
 */
function getParentCode(code: string): string | null {
  if (code.includes('.')) {
    const lastDot = code.lastIndexOf('.')
    if (lastDot <= 0) return null
    return code.substring(0, lastDot)
  }
  if (code.length > 6) return code.substring(0, 6)
  if (code.length > 4) return code.substring(0, 4)
  return null
}

const filteredBalance = computed(() => {
  let rows = balanceData.value

  // 关键词搜索时不做树形（直接扁平展示搜索结果）
  if (searchKeyword.value) {
    const kw = searchKeyword.value.toLowerCase()
    rows = rows.filter(r =>
      (r.account_code || '').toLowerCase().includes(kw) ||
      (r.account_name || '').toLowerCase().includes(kw)
    )
  }

  // 数据筛选
  const f = balanceFilter.value
  if (f === 'closing') {
    rows = rows.filter(r => num(r.closing_balance) !== 0)
  } else if (f === 'opening') {
    rows = rows.filter(r => num(r.opening_balance) !== 0)
  } else if (f === 'both') {
    rows = rows.filter(r => num(r.opening_balance) !== 0 && num(r.closing_balance) !== 0)
  } else if (f === 'all_nonzero') {
    // 损益类科目期末结转后 opening/closing 天然为 0，只判断有变动
    rows = rows.filter(r => {
      const hasMovement = num(r.debit_amount) !== 0 || num(r.credit_amount) !== 0
      const code = String(r.account_code || '')
      const isIncomeExpense = code.startsWith('5') || code.startsWith('6')
      if (isIncomeExpense) {
        return hasMovement
      }
      return num(r.opening_balance) !== 0 && hasMovement && num(r.closing_balance) !== 0
    })
  } else if (f === 'changed') {
    rows = rows.filter(r => num(r.debit_amount) !== 0 || num(r.credit_amount) !== 0)
  } else if (f === 'debit') {
    rows = rows.filter(r => num(r.debit_amount) !== 0)
  } else if (f === 'credit') {
    rows = rows.filter(r => num(r.credit_amount) !== 0)
  } else if (f === 'level1') {
    rows = rows.filter(r => getLevel(r) === 1)
  }

  return rows
})

const filteredFlatCount = computed(() => filteredBalance.value.length)

/** 将扁平数据构建为树形结构 */
const treeBalance = computed(() => {
  if (!treeMode.value) return []  // 非树形模式不计算

  const rows = filteredBalance.value
  if (rows.length === 0) return []
  if (balanceFilter.value === 'level1') return rows

  // 简单高效的树构建：只用 account_code 的点号分隔判断父子
  const map = new Map<string, any>()
  const roots: any[] = []

  // 1. 创建所有节点
  for (const row of rows) {
    map.set(row.account_code, { ...row, children: [] })
  }

  // 2. 挂载父子关系
  for (const row of rows) {
    const node = map.get(row.account_code)!
    const pc = getParentCode(row.account_code)
    if (pc && map.has(pc)) {
      map.get(pc)!.children.push(node)
    } else {
      roots.push(node)
    }
  }

  // 3. 清理空 children（不显示展开箭头）
  for (const [, node] of map) {
    if (node.children.length === 0) delete node.children
  }

  return roots.length > 0 ? roots : rows
})

function num(v: any): number { return Number(v) || 0 }

/**
 * 余额方向判定（显示用）：
 * 优先级 1. 后端 direction 字段（导入时从源文件提取的权威方向）
 *        2. 字段为空（旧数据）→ 按科目编码类别推断：负债/权益/收入类(2/3/4/6开头)默认贷，其余默认借
 *        3. 同时参考余额正负（红字冲销等异常方向）
 */
function resolveDir(row: any, period: 'opening' | 'closing'): string {
  const dirField = row[`${period}_direction`]
  if (dirField === 'credit') return '贷'
  if (dirField === 'debit') return '借'
  // 字段为空（旧数据）→ 按科目类别推断默认方向
  const code = String(row.account_code || '')
  const firstChar = code.charAt(0)
  // 负债(2)、共同(3)、权益(4/所有者权益)、损益贷方类常为贷方科目
  const creditCategory = firstChar === '2' || firstChar === '3' || firstChar === '4'
  const bal = row[`${period}_balance`] ?? 0
  if (creditCategory) {
    // 贷方类：余额>=0 显示贷，<0（异常借方）显示借
    return bal >= 0 ? '贷' : '借'
  }
  // 借方类（资产1/成本5/费用6借方）：余额>=0 借，<0 贷
  return bal >= 0 ? '借' : '贷'
}

/**
 * 余额负值含义说明（悬停提示）：
 * tb_balance 存储采用"类别自然正数"口径——正常方向的余额存正数，
 * 当科目出现与正常方向相反的余额（如资产类出现贷方余额、负债类出现借方余额）时，
 * 归一后为负数。此时方向列已显示实际方向（贷/借），负号是与"科目正常方向"相反的标记。
 * 返回空串表示无需提示（正常正值）。
 */
function balanceTip(row: any, period: 'opening' | 'closing'): string {
  const bal = num(row[`${period}_balance`])
  if (bal >= 0) return ''
  const dir = resolveDir(row, period)
  const periodLabel = period === 'opening' ? '期初' : '期末'
  const absStr = fmtAmount(Math.abs(bal))
  // 科目正常方向（与实际方向相反）
  const normalDir = dir === '贷' ? '借' : '贷'
  return `${periodLabel}实际为${dir}方余额 ${absStr} 元。该科目正常为${normalDir}方，出现${dir}方余额属异常方向（如红字冲销/多收退款等），负号仅表示与科目正常方向相反，金额绝对值即为${dir}方实际余额。`
}

const fmtAmt = fmtAmount

/** 从原始维度字符串中提取当前维度以外的其他维度信息 */
function formatOtherDims(raw: string, currentDimType: string): string {
  if (!raw) return ''
  const parts = raw.split(/[;；]/).map(s => s.trim()).filter(Boolean)
  const others: string[] = []
  for (const part of parts) {
    const colonIdx = part.indexOf(':')
    if (colonIdx < 0) continue
    const dimType = part.substring(0, colonIdx).trim()
    if (dimType === currentDimType) continue
    const value = part.substring(colonIdx + 1).trim()
    // 简化显示：类型:名称（去掉编码）
    const commaIdx = value.indexOf(',')
    const displayName = commaIdx > 0 ? value.substring(commaIdx + 1).trim() : value
    others.push(`${dimType}:${displayName}`)
  }
  return others.join(' | ')
}

function ledgerRowClass({ row }: { row: any }): string {
  if (row._type === 'opening') return 'gt-ledger-opening'
  if (row._type === 'subtotal' || row._type === 'view_subtotal') return 'gt-ledger-subtotal'
  if (row._type !== 'normal') return ''

  const classes: string[] = []

  // 需求 25.3：借方或贷方金额为负数 → 红色文字（红字冲销）
  const debit = Number(row.debit_amount) || 0
  const credit = Number(row.credit_amount) || 0
  if (debit < 0 || credit < 0) {
    classes.push('gt-ledger-row--red-reversal')
  }

  // 需求 25.1：借方或贷方金额绝对值超过执行重要性水平 → 橙色背景
  if (performanceMateriality.value > 0) {
    if (Math.abs(debit) > performanceMateriality.value || Math.abs(credit) > performanceMateriality.value) {
      classes.push('gt-ledger-row--over-materiality')
    }
  }

  // 需求 25.2：凭证日期在审计期末最后 6 天内 → 截止标记
  if (auditPeriodEnd.value && row.voucher_date) {
    const periodEnd = new Date(auditPeriodEnd.value)
    const voucherDate = new Date(row.voucher_date)
    const sixDaysBefore = new Date(periodEnd)
    sixDaysBefore.setDate(sixDaysBefore.getDate() - 6)
    if (voucherDate >= sixDaysBefore && voucherDate <= periodEnd) {
      classes.push('gt-ledger-row--period-end')
    }
  }

  return classes.join(' ')
}

/** 返回序时账行的异常标记提示信息（用于 tooltip 悬停） */
function ledgerRowFlags(row: any): { icon: string; tip: string }[] {
  if (row._type !== 'normal') return []
  const flags: { icon: string; tip: string }[] = []
  const debit = Number(row.debit_amount) || 0
  const credit = Number(row.credit_amount) || 0
  if (performanceMateriality.value > 0) {
    if (Math.abs(debit) > performanceMateriality.value || Math.abs(credit) > performanceMateriality.value) {
      const amt = Math.max(Math.abs(debit), Math.abs(credit))
      flags.push({ icon: '⚠️', tip: `金额 ${amt.toLocaleString()} 超过执行重要性水平 ${performanceMateriality.value.toLocaleString()}，需关注是否存在重大错报风险` })
    }
  }
  if (debit < 0 || credit < 0) {
    flags.push({ icon: '🔴', tip: '红字冲销分录（金额为负），需关注冲销原因是否合理' })
  }
  if (auditPeriodEnd.value && row.voucher_date) {
    const periodEnd = new Date(auditPeriodEnd.value)
    const voucherDate = new Date(row.voucher_date)
    const sixDaysBefore = new Date(periodEnd)
    sixDaysBefore.setDate(sixDaysBefore.getDate() - 6)
    if (voucherDate >= sixDaysBefore && voucherDate <= periodEnd) {
      flags.push({ icon: '📅', tip: `凭证日期在审计期末最后 6 天内（${row.voucher_date}），属于截止测试关注范围` })
    }
  }
  const linked = voucherLinks.flagOfRow(row) // 📎 已挂 / 已抽于哪些底稿
  return linked ? [...flags, linked] : flags
}

function balanceRowStyle({ row }: { row: any }) {
  const level = getLevel(row)
  const style: Record<string, string> = {}
  if (level === 1) {
    style.fontWeight = '600'
    style.background = '#f8f5fc'
  }
  // 筛选模式下，补充的祖先节点用浅灰色
  if (row._isAncestor) {
    style.color = '#999'
    style.fontStyle = 'italic'
  }
  return style
}

// ── 加载数据 ──
async function loadBalance() {
  if (!projectId.value) {
    logger.warn('[Ledger] projectId is empty, skip loading')
    return
  }
  // year 必填守卫：URL 无 ?year= 且可用年份未加载完时，回落到 selectedYear
  // （默认 2025 并由 loadAvailableYears 回填）。仍为空则跳过本次请求，
  // 等年度就绪后由 watch(onContextChange) 重新触发，绝不发 year=null → 422。
  if (!year.value && !selectedYear.value) {
    logger.warn('[Ledger] year not resolved yet, skip loadBalance')
    return
  }
  loading.value = true
  try {
    const data = await api.get(P_ledger.balance(projectId.value), {
      params: { year: year.value ?? selectedYear.value },
      validateStatus: (s: number) => s === 200 || s === 404,
    })
    // 404 = 新项目无账套数据，静默处理（不弹 toast）
    if (!data || data?.detail || (data?.status === 404)) {
      balanceData.value = []
      checkImportActive()
      return
    }
    balanceData.value = data ?? []
    // 数据为空时检测是否有正在进行的导入
    if (balanceData.value.length === 0) {
      checkImportActive()
    } else {
      isImportActive.value = false
      // 加载金额单位（从 active dataset 的 source_summary 读取）
      loadAmountUnit()
    }
  } catch (e: any) {
    // 404 静默处理（新项目无数据）
    if (e?.response?.status === 404 || e?.status === 404) {
      balanceData.value = []
      checkImportActive()
      return
    }
    logger.error('[Ledger] loadBalance failed:', e)
    balanceData.value = []
    checkImportActive()
  }
  finally { loading.value = false }
}

/** 从 active dataset 读取金额单位 */
async function loadAmountUnit() {
  if (year.value == null) { amountUnit.value = ''; datasetSourceSummary.value = null; return }
  try {
    const ds = await getActiveLedgerDataset(projectId.value, year.value)
    const unit = ds?.source_summary?.amount_unit || ''
    amountUnit.value = unit
    datasetSourceSummary.value = ds?.source_summary ?? null
    // 显示单位由全局 effective displayPrefs 驱动，不随数据集加载重置
  } catch {
    amountUnit.value = ''
    datasetSourceSummary.value = null
  }
}

/** 检测是否有正在进行的导入任务 */
async function checkImportActive() {
  try {
    const resp: any = await api.get(
      P_ledger.import.activeJob(projectId.value),
      { validateStatus: (s: number) => s === 200 || s === 404 },
    )
    // 404 = 新项目无导入任务，静默处理
    if (!resp || resp?.detail) {
      isImportActive.value = false
      return
    }
    isImportActive.value = resp?.status === 'processing' || resp?.status === 'queued'
  } catch {
    isImportActive.value = false
  }
}

/**
 * 全量拉取某科目的序时账（游标分页循环）。
 *
 * 明细账的运行余额/月小计必须基于**整个科目本期全部分录**计算，
 * 不能按页（offset 分页第 2 页起会从期初重算余额→全错）。
 * 后端 get_ledger_entries_cursor 是 keyset 分页，10 万+行性能稳定；
 * 首页返回 total，后续页靠 next_cursor 续取。
 */
function mainLedgerQuery(): LedgerWindowQuery | null {
  if (!projectId.value || !year.value || !currentAccount.value) return null
  return {
    kind: 'ledger', projectId: projectId.value, year: year.value,
    accountCode: currentAccount.value, limit: 200,
    dateFrom: dateRange.value?.[0] || null, dateTo: dateRange.value?.[1] || null,
    keyword: ledgerSearchKeyword.value || null, amountDir: ledgerAmountDir.value,
  }
}

function syncMainLedgerWindow() {
  const result = mainLedgerWindow.response.value
  ledgerItems.value = result?.entries ?? []
  ledgerTotal.value = result?.summary.total ?? 0
  currentAccountOpening.value = num(result?.summary.range_opening)
  ledgerSelectedKeys.value = new Set()
  selectedRows.value = []
}

async function loadLedger() {
  const query = mainLedgerQuery()
  if (!query) return
  loading.value = true
  try {
    await mainLedgerWindow.loadFirst(query)
    syncMainLedgerWindow()
    nextTick(() => {
      const wrapper = document.querySelector('.el-table-v2 .el-vl__wrapper')
      if (wrapper) wrapper.scrollTop = 0
    })
  } catch (e: any) {
    ledgerItems.value = []
    ledgerTotal.value = 0
    handleApiError(e, '加载序时账窗口')
  } finally { loading.value = false }
}

async function reloadLedgerWindow() {
  if (!mainLedgerWindow.response.value) return await loadLedger()
  loading.value = true
  try { await mainLedgerWindow.reload(); syncMainLedgerWindow() }
  catch (e: any) { handleApiError(e, '刷新序时账窗口') }
  finally { loading.value = false }
}

async function moveMainLedgerWindow(direction: 'previous' | 'next') {
  loading.value = true
  try {
    await mainLedgerWindow[direction]()
    syncMainLedgerWindow()
  } catch (e: any) { handleApiError(e, '序时账翻页') }
  finally { loading.value = false }
}

async function loadVoucher() {
  loading.value = true
  voucherAmbiguity.value = null
  try {
    const params: Record<string, unknown> = { year: year.value }
    // 优先用完整日期，无日期时退化为月份过滤；凭证字已知才传（空串 = 凭证字为空的那张）
    if (currentVoucherDate.value) params.voucher_date = currentVoucherDate.value
    else if (currentVoucherMonth.value != null) params.month = currentVoucherMonth.value
    if (currentVoucherType.value != null) params.voucher_type = currentVoucherType.value
    if (currentVoucherCompany.value) params.company_code = currentVoucherCompany.value
    // _silent：409（命中多张凭证）由本处列候选，其余错误由 handleApiError 提示一次
    const data = await api.get(
      P_ledger.voucher(projectId.value, currentVoucher.value),
      { params, _silent: true } as any
    )
    voucherItems.value = data ?? []
  } catch (e: any) {
    voucherItems.value = []
    voucherAmbiguity.value = voucherKeyAmbiguityOf(e)
    if (!voucherAmbiguity.value) handleApiError(e, '加载凭证分录')
  }
  finally { loading.value = false }
}

/** 从 409 候选里选一张凭证：带上日期与凭证字重新穿透，并把面包屑改成这张凭证。 */
function pickVoucherCandidate(c: VoucherKeyCandidate) {
  currentVoucherDate.value = c.voucher_date
  currentVoucherType.value = c.voucher_type
  currentVoucherCompany.value = c.company_code || null
  currentVoucherMonth.value = Number(c.voucher_date.slice(5, 7)) || null
  const crumb = breadcrumbs.value[breadcrumbs.value.length - 1]
  if (crumb?.level === 'voucher') {
    Object.assign(crumb, {
      label: `凭证 ${voucherLabel(c.voucher_type, c.voucher_no)}（${c.voucher_date}）`,
      voucherDate: c.voucher_date, voucherType: c.voucher_type, voucherCompany: currentVoucherCompany.value,
      voucherMonth: currentVoucherMonth.value,
    })
  }
  loadVoucher()
  _syncLedgerToUrl() // 选定的凭证写进 URL：刷新 / 新窗口打开回到这张凭证，不再列候选
}

async function loadAuxBalance() {
  loading.value = true
  try {
    const data = await api.get(
      P_ledger.auxBalance(projectId.value, currentAccount.value),
      { params: { year: year.value } }
    )
    auxBalanceItems.value = data ?? []
  } catch { auxBalanceItems.value = [] }
  finally { loading.value = false }
}

// ── 辅助余额表（全量，Tab 视图用） ──
const allAuxBalanceData = ref<any[]>([])  // 保留用于降级，但不主动加载
const auxTotalRecords = computed(() =>
  auxDimTypesFromServer.value.reduce((s: number, d: any) => s + (d.total_records || 0), 0)
)
const auxTreeMode = ref(false)
const auxSummaryOnly = ref(false)
const auxExpandedKeys = ref(new Set<string>())
const auxToolbarCollapsed = ref(false)  // 仅小计模式下已展开的 key
const auxAllExpanded = ref(false)
const auxSelectedDimType = ref('')

/** 切换树形/扁平模式 */
function toggleAuxTreeMode() {
  auxTreeMode.value = !auxTreeMode.value
  if (auxTreeMode.value) {
    // 进入树形模式时，自动选中数据量最大的维度类型
    const types = auxDimTypes.value.filter(t => t.type !== '全部')
    if (types.length > 0) {
      auxSelectedDimType.value = types[0].type
      loadAuxSummaryForDim()  // 加载该维度的汇总数据
    }
  } else {
    // 回到扁平模式，重新加载分页数据
    loadAuxBalancePage()
  }
}

/** 维度类型列表（优先用后端预计算，降级用前端计算） */
const auxDimTypes = computed(() => {
  // 后端有汇总数据时直接用
  if (auxDimTypesFromServer.value.length > 0) {
    const types: { type: string; count: number }[] = []
    if (!auxTreeMode.value) {
      const total = auxDimTypesFromServer.value.reduce((s: number, d: any) => s + d.total_records, 0)
      types.push({ type: '全部', count: total })
    }
    for (const d of auxDimTypesFromServer.value) {
      types.push({ type: d.type, count: d.total_records })
    }
    return types
  }

  // 降级：从原始数据计算
  const counts = new Map<string, number>()
  for (const r of allAuxBalanceData.value) {
    const t = r.aux_type || '?'
    counts.set(t, (counts.get(t) || 0) + 1)
  }
  const types: { type: string; count: number }[] = []
  if (!auxTreeMode.value) {
    types.push({ type: '全部', count: allAuxBalanceData.value.length })
  }
  for (const [t, c] of [...counts.entries()].sort((a, b) => b[1] - a[1])) {
    types.push({ type: t, count: c })
  }
  return types
})

/** 当前显示的数据条数 */
const auxDisplayCount = computed(() => {
  if (auxTreeMode.value) {
    // 树形模式用汇总数据的维度记录数
    const dt = auxSelectedDimType.value
    const dim = auxDimTypesFromServer.value.find((d: any) => d.type === dt)
    return dim ? dim.total_records : 0
  }
  return auxFlatTotal.value
})

/** 预计算：按维度类型+科目编号的分组汇总（优先用后端汇总数据） */
const _auxGroupCache = computed(() => {
  const cache = new Map<string, Map<string, { name: string; count: number; opening: number; debit: number; credit: number; closing: number }>>()
  const useSummary = auxSummaryData.value.length > 0
  const source = useSummary ? auxSummaryData.value : allAuxBalanceData.value

  for (const row of source) {
    const dimType = useSummary ? row.dim_type : (row.aux_type || '?')
    if (!cache.has(dimType)) cache.set(dimType, new Map())
    const groups = cache.get(dimType)!
    const code = row.account_code || '?'
    if (!groups.has(code)) {
      groups.set(code, { name: row.account_name || '', count: 0, opening: 0, debit: 0, credit: 0, closing: 0 })
    }
    const g = groups.get(code)!
    g.count += useSummary ? (row.record_count || 1) : 1
    g.opening = Number(decAdd(String(g.opening), String(num(row.opening_balance))))
    g.debit = Number(decAdd(String(g.debit), String(num(row.debit_amount))))
    g.credit = Number(decAdd(String(g.credit), String(num(row.credit_amount))))
    g.closing = Number(decAdd(String(g.closing), String(num(row.closing_balance))))
  }
  return cache
})

/** 辅助余额表树形视图：从预计算缓存取科目汇总行。
 *  全部展开时用汇总数据构建完整二级树（不用 lazy），收起时只返回一级节点（用 lazy）。
 */
const treeAuxBalance = computed(() => {
  if (!auxTreeMode.value) return []
  const dimType = auxSelectedDimType.value
  if (!dimType) return []

  const groups = _auxGroupCache.value.get(dimType)
  if (!groups) return []

  // 搜索关键词
  const kw = auxSearchKeyword.value.trim().toLowerCase()

  // 全部展开模式：用汇总数据构建完整二级树
  const buildChildren = auxAllExpanded.value
  const summaryByCode = buildChildren ? _buildSummaryByCode(dimType) : null

  const tree: any[] = []
  for (const [code, g] of groups) {
    // 搜索过滤：科目编号或名称匹配
    if (kw) {
      const codeMatch = code.toLowerCase().includes(kw)
      const nameMatch = (g.name || '').toLowerCase().includes(kw)
      if (!codeMatch && !nameMatch) continue
    }

    const node: any = {
      _tree_key: code,
      _isGroup: true,
      _level: 'account',
      _hasChildren: g.count > 0,
      account_code: code,
      account_name: g.name,
      aux_type: '',
      aux_code: '',
      aux_name: `${g.count} 条明细`,
      opening_balance: g.opening,
      debit_amount: g.debit,
      credit_amount: g.credit,
      closing_balance: g.closing,
    }

    if (buildChildren && summaryByCode) {
      const auxItems = summaryByCode.get(code) || []
      node.children = auxItems.map((item: any) => ({
        _tree_key: `${code}_${item.aux_code}_group`,
        _isGroup: item.record_count > 1,
        _level: 'aux',
        _hasChildren: item.record_count > 1,
        _parentCode: code,
        _auxKey: item.aux_code || item.aux_name || '?',
        account_code: code,
        account_name: g.name,
        aux_type: dimType,
        aux_code: item.aux_code,
        aux_name: item.record_count > 1 ? `${item.aux_name} (${item.record_count}条)` : item.aux_name,
        opening_balance: item.opening_balance,
        debit_amount: item.debit_amount,
        credit_amount: item.credit_amount,
        closing_balance: item.closing_balance,
      }))
    }

    tree.push(node)
  }

  return tree
})

/** 从汇总数据按科目分组（全部展开时用） */
function _buildSummaryByCode(dimType: string): Map<string, any[]> {
  const map = new Map<string, any[]>()
  const source = auxSummaryData.value.length > 0 ? auxSummaryData.value : []
  for (const row of source) {
    if ((row.dim_type || row.aux_type) !== dimType) continue
    const code = row.account_code || '?'
    if (!map.has(code)) map.set(code, [])
    map.get(code)!.push(row)
  }
  return map
}

/** 懒加载树形子节点（两级），从后端按需查询 */
function loadAuxTreeChildren(row: any, _treeNode: any, resolve: (data: any[]) => void) {
  const dimType = auxSelectedDimType.value

  if (row._isGroup && row._level === 'account') {
    // 第一级展开科目：从汇总数据中取该科目的辅助编码列表
    const code = row.account_code
    const items = auxSummaryData.value.filter(r => r.dim_type === dimType && r.account_code === code)

    const children: any[] = items.map(item => {
      if (item.record_count <= 1) {
        return { ...item, _tree_key: `${code}_${item.aux_code}_single`, _isGroup: false, aux_type: dimType }
      }
      return {
        _tree_key: `${code}_${item.aux_code}_group`, _isGroup: true, _level: 'aux',
        _hasChildren: true, _parentCode: code, _auxKey: item.aux_code,
        account_code: code, account_name: row.account_name, aux_type: dimType,
        aux_code: item.aux_code, aux_name: `${item.aux_name} (${item.record_count}条)`,
        opening_balance: item.opening_balance, debit_amount: item.debit_amount,
        credit_amount: item.credit_amount, closing_balance: item.closing_balance,
      }
    })
    resolve(children)

  } else if (row._isGroup && row._level === 'aux') {
    // 第二级展开辅助编码：从后端按需查询明细
    const code = row._parentCode
    const auxCode = row._auxKey
    api.get(P_ledger.auxBalanceDetail(projectId.value), {
      params: { year: year.value, account_code: code, dim_type: dimType, aux_code: auxCode }
    }).then((data: any) => {
      const items = (data ?? []).map((item: any, idx: number) => ({
        ...item, _tree_key: `${code}_${auxCode}_${idx}`, _isGroup: false,
      }))
      resolve(items)
    }).catch(() => resolve([]))

  } else {
    resolve([])
  }
}

function toggleAuxExpandAll() {
  auxAllExpanded.value = !auxAllExpanded.value
  // 切换展开/收起时强制重建 table（lazy 模式不支持批量展开）
  _auxTableKey.value++
}

function onAuxDimTypeChange(dimType: string) {
  auxSelectedDimType.value = dimType
  auxExpandedKeys.value = new Set()
  _auxExpandedDetails.value = new Map()
  auxPage.value = 1
  if (auxTreeMode.value || auxSummaryOnly.value) {
    // 树形模式和仅小计模式都需要加载该维度的汇总数据
    loadAuxSummaryForDim().then(() => {
      _auxTableKey.value++  // 强制重建表格确保数据刷新
    })
  } else {
    loadAuxBalancePage()
  }
}

let _auxSearchTimer: any = null
function onAuxSearchInput() {
  clearTimeout(_auxSearchTimer)
  _auxSearchTimer = setTimeout(() => {
    auxPage.value = 1
    if (!auxTreeMode.value && !auxSummaryOnly.value) {
      loadAuxBalancePage()
    }
    // 仅小计模式和树形模式下搜索靠前端过滤（computed 自动响应 auxSearchKeyword 变化）
  }, 400)
}

function onAuxFilterChange() {
  auxPage.value = 1
  if (!auxTreeMode.value && !auxSummaryOnly.value) {
    loadAuxBalancePage()
  }
}

function onToggleSummaryOnly() {
  auxSummaryOnly.value = !auxSummaryOnly.value
  auxPage.value = 1
  auxExpandedKeys.value = new Set()
  _auxExpandedDetails.value = new Map()
  if (auxSummaryOnly.value) {
    // 进入仅小计模式，加载当前维度的汇总数据
    loadAuxSummaryForDim().then(() => {
      _auxTableKey.value++  // 强制重建表格
    })
  } else if (!auxTreeMode.value) {
    loadAuxBalancePage()
  }
}

// 用于强制重建 el-table 的 key
const _auxTableKey = ref(0)

function auxRowStyle({ row }: { row: any }) {
  if (row._isGroup) {
    return { background: '#f8f5fc', fontWeight: '600' }
  }
  if (row._isSubtotal) {
    return { background: '#fef6e6', fontWeight: '600', borderTop: '1px solid #e6a23c' }
  }
  if (row._isDetail) {
    return { background: '#f9f9f9', paddingLeft: '20px' }
  }
  return {}
}

// 仅小计模式下已展开的明细数据缓存
const _auxExpandedDetails = ref(new Map<string, any[]>())

async function toggleAuxExpand(row: any) {
  const key = `${row.account_code}|${row.aux_code}`
  const newSet = new Set(auxExpandedKeys.value)
  if (newSet.has(key)) {
    newSet.delete(key)
  } else {
    // 从后端加载明细
    if (!_auxExpandedDetails.value.has(key)) {
      try {
        const data = await api.get(
          P_ledger.auxBalanceDetail(projectId.value),
          { params: { year: year.value, account_code: row.account_code, dim_type: auxSelectedDimType.value, aux_code: row.aux_code } }
        )
        _auxExpandedDetails.value.set(key, (data ?? []).map((r: any) => ({ ...r, _isDetail: true })))
      } catch { _auxExpandedDetails.value.set(key, []) }
    }
    newSet.add(key)
  }
  auxExpandedKeys.value = newSet
}

const auxFlatTotal = computed(() => {
  if (auxSummaryOnly.value) {
    let rows = auxSummaryData.value
    const dimType = auxSelectedDimType.value
    if (dimType && dimType !== '全部') {
      rows = rows.filter(r => r.dim_type === dimType)
    }
    const kw = auxSearchKeyword.value.trim().toLowerCase()
    if (kw) {
      rows = rows.filter(r =>
        (r.account_code || '').toLowerCase().includes(kw) ||
        (r.account_name || '').toLowerCase().includes(kw) ||
        (r.aux_code || '').toLowerCase().includes(kw) ||
        (r.aux_name || '').toLowerCase().includes(kw)
      )
    }
    return rows.length
  }
  return auxPagedTotal.value
})

/** 扁平视图显示数据 */
const auxFlatDisplayRows = computed(() => {
  if (auxTreeMode.value) return []

  // 仅小计模式：用后端汇总数据分页显示
  if (auxSummaryOnly.value) {
    let rows = auxSummaryData.value
    const dimType = auxSelectedDimType.value
    if (dimType && dimType !== '全部') {
      rows = rows.filter(r => r.dim_type === dimType)
    }
    // 前端搜索过滤
    const kw = auxSearchKeyword.value.trim().toLowerCase()
    if (kw) {
      rows = rows.filter(r =>
        (r.account_code || '').toLowerCase().includes(kw) ||
        (r.account_name || '').toLowerCase().includes(kw) ||
        (r.aux_code || '').toLowerCase().includes(kw) ||
        (r.aux_name || '').toLowerCase().includes(kw)
      )
    }
    const start = (auxPage.value - 1) * auxPageSize.value
    const page = rows.slice(start, start + auxPageSize.value)

    // 构建显示行（含展开的明细）
    const display: any[] = []
    for (const r of page) {
      const isMulti = (r.record_count || 1) > 1
      const summaryRow = {
        ...r,
        aux_type: r.dim_type || r.aux_type,
        _isSubtotal: isMulti,
        aux_name: isMulti ? `${r.aux_name} (${r.record_count}条)` : r.aux_name,
      }
      display.push(summaryRow)

      // 插入已展开的明细行
      if (isMulti) {
        const key = `${r.account_code}|${r.aux_code}`
        if (auxExpandedKeys.value.has(key)) {
          const details = _auxExpandedDetails.value.get(key) || []
          display.push(...details)
        }
      }
    }
    return display
  }

  // 普通模式：直接用后端分页数据
  return auxPagedRows.value
})

async function loadAllAuxBalance() {
  if (!projectId.value) return
  // 年度兜底：URL year 未解析时用 selectedYear（2026-10-27 修复：
  // 导入完成跳转后直接点辅助余额表 → year=null → 两个接口 422 → 空态，
  // 点「刷新」才恢复的时序竞态）
  const effectiveYear = year.value ?? selectedYear.value
  if (!effectiveYear) return
  // in-flight 去重：防止 URL 回填触发的 contextChange 并发发起第二趟加载
  if (_auxLoadInflight) return
  _auxLoadInflight = true
  loading.value = true
  try {
    // 只加载维度类型列表（轻量，不加载全部汇总行）
    const summaryData = await api.get(
      P_ledger.auxBalanceSummary(projectId.value),
      { params: { year: effectiveYear, dim_type: '__types_only__' }, validateStatus: (s: number) => s === 200 || s === 404 }
    )
    // 404 = 新项目无数据，静默处理
    if (!summaryData || summaryData?.detail) {
      auxDimTypesFromServer.value = []
      auxSummaryData.value = []; auxPagedRows.value = []
      return
    }
    const summary = summaryData
    auxDimTypesFromServer.value = summary.dim_types || []

    // 设置默认选中维度
    if (!auxSelectedDimType.value || auxSelectedDimType.value === '') {
      auxSelectedDimType.value = '全部'
    }
    // 🔴 缓存键必须用 effectiveYear（与 switchToAuxTab 的计算口径一致）：
    // 用 year.value 时 URL 回填前是 null，键变成 pid_null，下次点击算出
    // pid_2025 ≠ pid_null 会再触发一次加载——这就是「要点两次才有数据」。
    _auxBalanceLoadedKey.value = `${projectId.value}_${effectiveYear}`

    // 加载当前维度的汇总数据（用于树形视图）
    await loadAuxSummaryForDim()
    // 加载扁平视图第一页
    await loadAuxBalancePage()
  } catch (e: any) {
    // 404 静默处理（新项目无数据）
    if (e?.response?.status === 404 || e?.status === 404) {
      auxSummaryData.value = []; auxPagedRows.value = []
      return
    }
    logger.error('loadAllAuxBalance error:', e)
    auxSummaryData.value = []; auxPagedRows.value = []
  }
  finally {
    _auxLoadInflight = false
    loading.value = false
    // 数据为空时检测是否有正在进行的导入
    if (auxSummaryData.value.length === 0 && auxPagedRows.value.length === 0) {
      checkImportActive()
    }
  }
}

/** 加载指定维度的汇总数据（树形视图和仅小计模式用） */
async function loadAuxSummaryForDim() {
  const dimType = auxSelectedDimType.value
  if (!dimType || (!auxTreeMode.value && !auxSummaryOnly.value)) {
    return
  }
  const params: any = { year: year.value ?? selectedYear.value }
  if (dimType !== '全部') {
    params.dim_type = dimType
  }
  try {
    loading.value = true
    const data = await api.get(
      P_ledger.auxBalanceSummary(projectId.value),
      { params, validateStatus: (s: number) => s === 200 || s === 404 }
    )
    // 404 = 新项目无数据，静默处理
    if (!data || data?.detail) {
      auxSummaryData.value = []
      return
    }
    const result = data
    auxSummaryData.value = result.rows || []
    // 同时更新维度类型列表
    if (result.dim_types) {
      auxDimTypesFromServer.value = result.dim_types
    }
  } catch { auxSummaryData.value = [] }
  finally { loading.value = false }
}

// 后端预计算的汇总数据
const auxSummaryData = ref<any[]>([])
const auxDimTypesFromServer = ref<any[]>([])

// 扁平视图后端分页数据
const auxPagedRows = ref<any[]>([])
const auxPagedTotal = ref(0)

async function loadAuxBalancePage() {
  try {
    const params: any = { year: year.value ?? selectedYear.value, page: auxPage.value, page_size: auxPageSize.value }
    if (auxSelectedDimType.value && auxSelectedDimType.value !== '全部') {
      params.dim_type = auxSelectedDimType.value
    }
    if (auxSearchKeyword.value) params.search = auxSearchKeyword.value
    if (auxFilter.value && auxFilter.value !== 'all') params.filter = auxFilter.value

    const data = await api.get(
      P_ledger.auxBalancePaged(projectId.value),
      { params, validateStatus: (s: number) => s === 200 || s === 404 }
    )
    // 404 = 新项目无数据，静默处理
    if (!data || data?.detail) {
      auxPagedRows.value = []
      auxPagedTotal.value = 0
      return
    }
    const result = data
    auxPagedRows.value = result.rows || []
    auxPagedTotal.value = result.total || 0
    if (auxPagedRows.value.length === 0 && auxSummaryData.value.length === 0) {
      checkImportActive()
    }
  } catch { auxPagedRows.value = [] }
}

function onAuxPageSizeChange(size: number) {
  auxPageSize.value = size
  auxPage.value = 1
  loadAuxBalancePage()
}

// 缓存标记：project_id + year 组合，避免重复加载
const _auxBalanceLoadedKey = ref('')
// 辅助余额 in-flight 去重（2026-10-27）：URL 年度回填触发 onContextChange 与
// switchToAuxTab 首次加载竞态——先发的请求返回后被 context 回调清空，
// 用户需点两次 tab 才有数据。in-flight 期间不重复发起、context 去重不误清。
let _auxLoadInflight = false
// 记录上一次已处理的项目/年度上下文，onContextChange 用于去重
let _lastAuxCtx = ''

function switchToAccountTab() {
  balanceTab.value = 'account'
  _syncLedgerToUrl()
}

function switchToAuxTab() {
  balanceTab.value = 'aux'
  // in-flight 去重：正在加载时不重复发起（首次点击的请求已在路上）
  if (_auxLoadInflight) return
  // 年度守卫：year 未解析（URL 无 ?year= 且可用年份未回填）时先回落 selectedYear，
  // 避免 loadAllAuxBalance 发 year=null → aux-balance-summary/aux-balance-paged 422
  // → catch 清空数据 → 空态；点「刷新」时年度已就绪才显示数据的竞态。
  const effectiveYear = year.value ?? selectedYear.value
  const key = `${projectId.value}_${effectiveYear}`
  if (_auxBalanceLoadedKey.value !== key) {
    loadAllAuxBalance()
  }
  _syncLedgerToUrl()
}

// ── 序时账 Tab 状态 ──
const tabLedgerAccount = ref('')
const tabLedgerDateRange = ref<string[] | null>(null)
const tabLedgerKeyword = ref('')
const tabLedgerAmountDir = ref<'all' | 'debit' | 'credit'>('all')
const tabLedgerItems = ref<any[]>([])
const tabLedgerOpening = ref(0)
const tabLedgerDisplay = computed(() => onlyBusinessRows(
  materializeLedgerWindow(tabLedgerWindow.response.value, {
    includeOpening: tabLedgerWindow.position.value === 0,
    syntheticExtra: { account_code: '' },
  }),
  !!tabLedgerAccount.value,
))

// 窗口加载由 useLedgerWindow 管理；不再显示“全量加载 x/total”的误导性进度。

// ── Tab 虚拟滚动勾选状态（序时账 tab + 辅助明细 tab 共用） ──
const tabSelectedKeys = ref<Set<string>>(new Set())
const tabSelectableRows = computed(() => {
  const source = balanceTab.value === 'aux_detail' ? tabAuxLedgerDisplay.value : tabLedgerDisplay.value
  return source.filter((r: any) => r._type === 'normal' || !r._type)
})
const tabAllSelected = computed(() => {
  const all = tabSelectableRows.value
  return all.length > 0 && all.every((r: any) => tabSelectedKeys.value.has(rowKeyOf(r)))
})
const tabPartialSelected = computed(() => {
  const all = tabSelectableRows.value
  const n = all.filter((r: any) => tabSelectedKeys.value.has(rowKeyOf(r))).length
  return n > 0 && n < all.length
})
function toggleTabRowSelection(row: any, checked: boolean) {
  const next = new Set(tabSelectedKeys.value)
  if (checked) next.add(rowKeyOf(row)); else next.delete(rowKeyOf(row))
  tabSelectedKeys.value = next
  syncTabSelectedRows()
}
function toggleTabSelectAll(checked: boolean) {
  const next = new Set<string>()
  if (checked) { for (const r of tabSelectableRows.value) next.add(rowKeyOf(r)) }
  tabSelectedKeys.value = next
  syncTabSelectedRows()
}
function syncTabSelectedRows() {
  const keys = tabSelectedKeys.value
  const source = balanceTab.value === 'aux_detail' ? tabAuxLedgerDisplay.value : tabLedgerDisplay.value
  selectedRows.value = source.filter((r: any) => keys.has(rowKeyOf(r)))
}

// 序时账 Tab 虚拟滚动列定义（复用穿透层 amountCellRenderer，但凭证号穿透走 drillToVoucherFromTab）
const tabLedgerVirtualColumns = computed(() => [
  {
    key: '__selection', dataKey: '__selection', title: '', width: 44, align: 'center' as const,
    cellRenderer: ({ rowData }: any) =>
      h('input', {
        type: 'checkbox', class: 'gt-ledger-vrow-checkbox',
        checked: tabSelectedKeys.value.has(rowKeyOf(rowData)),
        onClick: (e: Event) => e.stopPropagation(),
        onChange: (e: Event) => toggleTabRowSelection(rowData, (e.target as HTMLInputElement).checked),
      }),
    headerCellRenderer: () =>
      h('input', {
        type: 'checkbox', class: 'gt-ledger-vrow-checkbox',
        checked: tabAllSelected.value, indeterminate: tabPartialSelected.value,
        onClick: (e: Event) => e.stopPropagation(),
        onChange: (e: Event) => toggleTabSelectAll((e.target as HTMLInputElement).checked),
      }),
  },
  {
    key: 'voucher_date', dataKey: 'voucher_date', title: '日期', width: 120,
    cellRenderer: ({ rowData }: any) => {
      const flags = ledgerRowFlags(rowData)
      const children: any[] = flags.map(f => h('span', { class: 'gt-flag-icon', title: f.tip }, f.icon))
      children.push(rowData.voucher_date || '')
      return h('span', { class: 'gt-amt' }, children)
    },
  },
  { key: 'voucher_no', dataKey: 'voucher_no', title: '凭证号', width: 90 },
  ...(tabLedgerAccount.value ? [] : [{
    key: 'account_code', dataKey: 'account_code', title: '科目', width: 220,
    cellRenderer: ({ rowData }: any) => h('span', {}, `${rowData.account_code ?? ''} ${rowData.account_name ?? ''}`),
  }]),
  {
    key: 'summary', dataKey: 'summary', title: '摘要', width: 360, flexGrow: 1,
    cellRenderer: ({ cellData }: any) =>
      h('div', { class: 'gt-summary-cell', style: 'padding: 4px 0' }, cellData ?? ''),
  },
  { key: 'debit_amount', dataKey: 'debit_amount', title: '借方', width: 140, align: 'right' as const, cellRenderer: amountCellRenderer },
  { key: 'credit_amount', dataKey: 'credit_amount', title: '贷方', width: 140, align: 'right' as const, cellRenderer: amountCellRenderer },
  ...(tabLedgerAccount.value
    ? [{ key: 'balance', dataKey: 'balance', title: '余额', width: 140, align: 'right' as const, cellRenderer: amountCellRenderer }]
    : []),
])

// 辅助明细账 Tab 虚拟滚动列定义
const tabAuxVirtualColumns = computed(() => [
  {
    key: '__selection', dataKey: '__selection', title: '', width: 44, align: 'center' as const,
    cellRenderer: ({ rowData }: any) =>
      h('input', {
        type: 'checkbox', class: 'gt-ledger-vrow-checkbox',
        checked: tabSelectedKeys.value.has(rowKeyOf(rowData)),
        onClick: (e: Event) => e.stopPropagation(),
        onChange: (e: Event) => toggleTabRowSelection(rowData, (e.target as HTMLInputElement).checked),
      }),
    headerCellRenderer: () =>
      h('input', {
        type: 'checkbox', class: 'gt-ledger-vrow-checkbox',
        checked: tabAllSelected.value, indeterminate: tabPartialSelected.value,
        onClick: (e: Event) => e.stopPropagation(),
        onChange: (e: Event) => toggleTabSelectAll((e.target as HTMLInputElement).checked),
      }),
  },
  { key: 'voucher_date', dataKey: 'voucher_date', title: '日期', width: 120,
    cellRenderer: ({ rowData }: any) => {
      const flags = ledgerRowFlags(rowData)
      const children: any[] = flags.map(f => h('span', { class: 'gt-flag-icon', title: f.tip }, f.icon))
      children.push(rowData.voucher_date || '')
      return h('span', { class: 'gt-amt' }, children)
    },
  },
  { key: 'voucher_no', dataKey: 'voucher_no', title: '凭证号', width: 90 },
  ...(tabAuxAccount.value ? [] : [{
    key: 'account_code', dataKey: 'account_code', title: '科目', width: 200,
    cellRenderer: ({ rowData }: any) => h('span', {}, `${rowData.account_code ?? ''} ${rowData.account_name ?? ''}`),
  }]),
  ...(tabAuxType.value ? [] : [{ key: 'aux_type', dataKey: 'aux_type', title: '辅助类型', width: 110 }]),
  { key: 'aux_name', dataKey: 'aux_name', title: '辅助名称', width: 150 },
  {
    key: 'summary', dataKey: 'summary', title: '摘要', width: 360, flexGrow: 1,
    cellRenderer: ({ cellData }: any) =>
      h('div', { class: 'gt-summary-cell', style: 'padding: 4px 0' }, cellData ?? ''),
  },
  { key: 'debit_amount', dataKey: 'debit_amount', title: '借方', width: 140, align: 'right' as const, cellRenderer: amountCellRenderer },
  { key: 'credit_amount', dataKey: 'credit_amount', title: '贷方', width: 140, align: 'right' as const, cellRenderer: amountCellRenderer },
  ...(tabAuxAccount.value && tabAuxType.value
    ? [{ key: 'balance', dataKey: 'balance', title: '余额', width: 140, align: 'right' as const, cellRenderer: amountCellRenderer }]
    : []),
])

const tabVirtualRowEventHandlers = {
  onDblclick: ({ rowData }: { rowData: any }) => {
    drillToVoucherFromTab(rowData)
  },
}

function switchToLedgerTab() {
  balanceTab.value = 'ledger'
  tabSelectedKeys.value = new Set()
  selectedRows.value = []
  _syncLedgerToUrl()
  if (!tabLedgerWindow.response.value) void loadTabLedger()
}

/** 当前停在序时账 / 辅助明细账页签时，按当前筛选（默认全部）加载第一窗。 */
function loadActiveBrowseTab() {
  if (balanceTab.value === 'ledger') void loadTabLedger()
  else if (balanceTab.value === 'aux_detail') {
    void loadTabAuxLedger()
    void loadTabAuxProjectTypes()
  }
}

/** 全部科目下的辅助类型下拉：取项目内所有辅助维度类型（轻量接口，只返回类型列表） */
async function loadTabAuxProjectTypes() {
  if (!projectId.value || year.value == null || tabAuxProjectTypes.value.length) return
  try {
    const data: any = await api.get(P_ledger.auxBalanceSummary(projectId.value), {
      params: { year: year.value, dim_type: '__types_only__' },
      validateStatus: (s: number) => s === 200 || s === 404,
    })
    tabAuxProjectTypes.value = ((data?.dim_types ?? []) as any[]).map((d) => String(d.type)).filter(Boolean)
  } catch { tabAuxProjectTypes.value = [] }
}

function onTabLedgerAccountChange() {
  tabLedgerWindow.clear()
  tabLedgerItems.value = []
  tabLedgerOpening.value = 0
  loadTabLedger()
}

function tabLedgerQuery(): LedgerWindowQuery | null {
  if (!projectId.value || !year.value) return null
  return {
    kind: 'ledger', projectId: projectId.value, year: year.value,
    accountCode: tabLedgerAccount.value || ALL_ACCOUNTS, limit: 200,
    dateFrom: tabLedgerDateRange.value?.[0] || null,
    dateTo: tabLedgerDateRange.value?.[1] || null,
    keyword: tabLedgerKeyword.value.trim() || null,
    amountDir: tabLedgerAmountDir.value,
  }
}

function syncTabLedgerWindow() {
  const result = tabLedgerWindow.response.value
  tabLedgerItems.value = result?.entries ?? []
  tabLedgerOpening.value = num(result?.summary.range_opening)
  tabSelectedKeys.value = new Set()
  selectedRows.value = []
}

async function loadTabLedger(forceRefresh: unknown = false) {
  const query = tabLedgerQuery()
  if (!query) return
  loading.value = true
  try {
    await tabLedgerWindow.loadFirst(query, forceRefresh === true)
    syncTabLedgerWindow()
  } catch (e: any) {
    tabLedgerItems.value = []
    handleApiError(e, '加载序时账窗口')
  } finally { loading.value = false }
}

async function moveTabLedgerWindow(direction: 'previous' | 'next') {
  loading.value = true
  try { await tabLedgerWindow[direction](); syncTabLedgerWindow() }
  catch (e: any) { handleApiError(e, '序时账翻页') }
  finally { loading.value = false }
}

// ── 辅助明细账 Tab 状态 ──
const tabAuxAccount = ref('')
const tabAuxType = ref('')
const tabAuxCode = ref('')
const tabAuxKeyword = ref('')
const tabAuxAmountDir = ref<'all' | 'debit' | 'credit'>('all')
/** 未选科目时辅助类型下拉的选项：项目内所有辅助维度类型 */
const tabAuxProjectTypes = ref<string[]>([])
const tabAuxTypeOptions = ref<string[]>([])
const tabAuxCodeOptions = ref<any[]>([])
const tabAuxLedgerItems = ref<any[]>([])
const tabAuxOpening = ref(0)
const tabAuxLedgerDisplay = computed(() => onlyBusinessRows(
  materializeLedgerWindow(tabAuxWindow.response.value, {
    includeOpening: tabAuxWindow.position.value === 0,
    syntheticExtra: { aux_name: '', account_code: '' },
  }),
  !!tabAuxAccount.value && !!tabAuxType.value,
))
// 明细表 / 凭证层读入后按行上凭证键补查已挂标识（查过的键不再查）
watch([ledgerItems, auxLedgerItems, tabLedgerItems, tabAuxLedgerItems, voucherItems], lists => lists.forEach(l => void voucherLinks.loadForRows(l)))

// useLedgerWindow 内部用最多 5 个窗口的 LRU；不再按科目保存无界全量数组。

function switchToAuxDetailTab() {
  balanceTab.value = 'aux_detail'
  tabSelectedKeys.value = new Set()
  selectedRows.value = []
  _syncLedgerToUrl()
  if (!tabAuxWindow.response.value) void loadTabAuxLedger()
  void loadTabAuxProjectTypes()
}

async function onTabAuxAccountChange() {
  tabAuxType.value = ''
  tabAuxCode.value = ''
  tabAuxTypeOptions.value = []
  tabAuxCodeOptions.value = []
  tabAuxLedgerItems.value = []
  tabAuxWindow.clear()
  loadTabAuxLedger()
  if (!tabAuxAccount.value) return
  // 拉取该科目的辅助余额，提取辅助类型列表
  try {
    const data = await api.get(
      P_ledger.auxBalance(projectId.value, tabAuxAccount.value),
      { params: { year: year.value } },
    )
    const rows: any[] = data ?? []
    const types = [...new Set(rows.map((r: any) => r.aux_type).filter(Boolean))]
    tabAuxTypeOptions.value = types
    // 缓存辅助余额数据用于后续选编码
    tabAuxCodeOptions.value = rows
  } catch { tabAuxTypeOptions.value = [] }
  // 必须先选一个辅助类型：跨类型会把同一凭证按多个维度重复累计。
}

function onTabAuxTypeChange() {
  tabAuxCode.value = ''
  tabAuxLedgerItems.value = []
  tabAuxWindow.clear()
  loadTabAuxLedger()
}

const tabAuxCodeFiltered = computed(() =>
  tabAuxCodeOptions.value.filter((r: any) => r.aux_type === tabAuxType.value),
)

function tabAuxQuery(): LedgerWindowQuery | null {
  if (!projectId.value || !year.value) return null
  return {
    kind: 'aux_ledger', projectId: projectId.value, year: year.value,
    accountCode: tabAuxAccount.value || ALL_ACCOUNTS, auxType: tabAuxType.value || null,
    auxCode: tabAuxCode.value || null, limit: 200,
    keyword: tabAuxKeyword.value.trim() || null,
    amountDir: tabAuxAmountDir.value,
  }
}

function syncTabAuxWindow() {
  const result = tabAuxWindow.response.value
  tabAuxLedgerItems.value = result?.entries ?? []
  tabAuxOpening.value = num(result?.summary.range_opening)
  tabSelectedKeys.value = new Set()
  selectedRows.value = []
}

async function loadTabAuxLedger(forceRefresh: unknown = false) {
  const query = tabAuxQuery()
  if (!query) {
    tabAuxWindow.clear()
    tabAuxLedgerItems.value = []
    return
  }
  loading.value = true
  try {
    await tabAuxWindow.loadFirst(query, forceRefresh === true)
    syncTabAuxWindow()
  } catch (e: any) {
    tabAuxLedgerItems.value = []
    handleApiError(e, '加载辅助明细窗口')
  } finally { loading.value = false }
}

async function moveTabAuxWindow(direction: 'previous' | 'next') {
  loading.value = true
  try { await tabAuxWindow[direction](); syncTabAuxWindow() }
  catch (e: any) { handleApiError(e, '辅助明细翻页') }
  finally { loading.value = false }
}

/** 从顶层 Tab 的序时账/辅助明细表格双击凭证号穿透到凭证详情 */
function drillToVoucherFromTab(row: any) {
  if (!row.voucher_no || row._type !== 'normal') return
  // 切换到穿透模式
  const acct = tabLedgerAccount.value || tabAuxAccount.value || String(row.account_code || '')
  currentAccount.value = acct
  currentVoucher.value = row.voucher_no
  currentVoucherDate.value = normalizeVoucherDate(row.voucher_date)
  currentVoucherType.value = rowVoucherType(row)
  currentVoucherCompany.value = rowVoucherCompany(row)
  const m = currentVoucherDate.value ? Number(currentVoucherDate.value.slice(5, 7)) : null
  currentVoucherMonth.value = (m && m >= 1 && m <= 12) ? m : null
  currentLevel.value = 'voucher'
  breadcrumbs.value = [
    { label: '账簿查询', level: 'balance' },
    { label: `${acct} 序时账`, level: 'ledger', account: acct },
    {
      label: currentVoucherDate.value
        ? `凭证 ${voucherLabel(currentVoucherType.value, row.voucher_no)}（${currentVoucherDate.value}）`
        : `凭证 ${row.voucher_no}`,
      level: 'voucher', voucher: row.voucher_no, voucherDate: currentVoucherDate.value,
      voucherType: currentVoucherType.value, voucherCompany: currentVoucherCompany.value,
    },
  ]
  loadVoucher()
  _syncLedgerToUrl()
}

async function exportAuxBalanceExcel() {
  try {
    const params: any = { year: year.value }
    if (auxSelectedDimType.value && auxSelectedDimType.value !== '全部') {
      params.dim_type = auxSelectedDimType.value
    }
    // 搜索和筛选条件也传给后端（当前视图条件）
    if (auxSearchKeyword.value) params.search = auxSearchKeyword.value
    if (auxFilter.value && auxFilter.value !== 'all') params.filter = auxFilter.value

    const blobResult = await api.get(
      P_ledger.exportAuxBalance(projectId.value),
      { params, responseType: 'blob' }
    )
    // apiProxy 直接返回 data，对 blob 响应即为 Blob 本身
    const blobData = blobResult instanceof Blob ? blobResult : new Blob([blobResult])
    const url = URL.createObjectURL(blobData)
    const a = document.createElement('a')
    a.href = url
    a.download = `辅助余额表_${auxSelectedDimType.value || '全部'}_${year.value}.xlsx`
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
    URL.revokeObjectURL(url)
    ElMessage.success('导出成功')
  } catch (e: any) {
    handleApiError(e, '导出')
  }
}

/** 导出科目余额表为 Excel */
async function exportBalanceExcel() {
  try {
    const blobResult = await api.get(
      P_ledger.exportBalance(projectId.value),
      { params: { year: year.value }, responseType: 'blob' }
    )
    const blobData = blobResult instanceof Blob ? blobResult : new Blob([blobResult])
    const url = URL.createObjectURL(blobData)
    const a = document.createElement('a')
    a.href = url
    a.download = `科目余额表_${currentProject.value?.client_name || ''}_${year.value}.xlsx`
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
    URL.revokeObjectURL(url)
    ElMessage.success('导出成功')
  } catch (e: any) {
    handleApiError(e, '导出')
  }
}

function saveLedgerBlob(blob: Blob, fileName: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = fileName
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
}

async function exportWindowQuery(query: LedgerWindowQuery, fileName: string) {
  try {
    saveLedgerBlob(await downloadLedgerWindow(query), fileName)
    ElMessage.success('完整账簿导出成功')
  } catch (e: any) { handleApiError(e, '导出完整账簿') }
}

/** 导出当前普通序时账查询的完整结果（服务端流式取数）。 */
async function exportLedgerExcel() {
  const query = mainLedgerQuery()
  if (!query) return
  await exportWindowQuery(query, `序时账_${currentAccount.value.replace('*', '')}_${year.value}.xlsx`)
}

/** 导出序时账 Tab 的完整查询结果；不依赖当前 200 行窗口。 */
async function exportTabLedgerExcel() {
  const query = tabLedgerQuery()
  if (!query) return
  await exportWindowQuery(query, `序时账_${tabLedgerAccount.value || '全部科目'}_${year.value}.xlsx`)
}

/** 导出辅助明细 Tab 的完整查询结果；不依赖当前窗口。 */
async function exportTabAuxLedgerExcel() {
  const query = tabAuxQuery()
  if (!query) return
  const suffix = tabAuxCode.value ? `_${tabAuxCode.value}` : ''
  await exportWindowQuery(query, `辅助明细账_${tabAuxAccount.value || '全部科目'}${suffix}_${year.value}.xlsx`)
}

/** 导出凭证明细为 Excel */
async function exportVoucherExcel() {
  const rows = voucherItems.value.filter(r => r._type !== 'subtotal' && r._type !== 'view_subtotal')
  if (rows.length === 0) { ElMessage.warning('暂无数据可导出'); return }
  const { exportData } = await import('@/composables/useExcelIO')
  await exportData({
    data: rows,
    columns: [
      { key: 'account_code', header: '科目编号', width: 14 },
      { key: 'account_name', header: '科目名称', width: 20 },
      { key: 'debit_amount', header: '借方', width: 16 },
      { key: 'credit_amount', header: '贷方', width: 16 },
      { key: 'summary', header: '摘要', width: 50 },
    ],
    numericColumnKeys: ['debit_amount', 'credit_amount'],
    sheetName: `凭证 ${currentVoucher.value}`,
    fileName: `凭证_${currentVoucher.value}_${year.value}.xlsx`,
    successMessage: `已导出 ${rows.length} 条分录`,
  })
}

/** 导出辅助穿透的完整查询结果。 */
async function exportAuxLedgerExcel() {
  const query = auxDrillQuery()
  if (!query) return
  await exportWindowQuery(query, `辅助明细_${currentAccount.value}_${currentAuxCode.value}_${year.value}.xlsx`)
}

function drillToAuxLedgerFromBalance(row: any) {
  currentAccount.value = row.account_code
  currentAuxType.value = row.aux_type || ''
  currentAuxCode.value = row.aux_code || ''
  currentAuxOpening.value = num(row.opening_balance)
  currentLevel.value = 'aux_ledger'
  breadcrumbs.value = [
    { label: '账簿查询', level: 'balance' },
    {
      label: `${row.account_code} ${row.aux_name || row.aux_code || ''}`,
      level: 'aux_ledger',
      account: currentAccount.value,
      auxType: currentAuxType.value,
      auxCode: currentAuxCode.value,
    },
  ]
  loadAuxLedger()
}

function auxDrillQuery(): LedgerWindowQuery | null {
  if (!projectId.value || !year.value || !currentAccount.value || !currentAuxType.value) return null
  return {
    kind: 'aux_ledger', projectId: projectId.value, year: year.value,
    accountCode: currentAccount.value, auxType: currentAuxType.value,
    auxCode: currentAuxCode.value || null, limit: 200,
  }
}

function syncAuxDrillWindow() {
  const result = auxDrillWindow.response.value
  auxLedgerItems.value = result?.entries ?? []
  auxLedgerTotal.value = result?.summary.total ?? 0
  currentAuxOpening.value = num(result?.summary.range_opening)
  selectedRows.value = []
}

async function loadAuxLedger(forceRefresh: unknown = false) {
  const query = auxDrillQuery()
  if (!query) return
  loading.value = true
  try {
    await auxDrillWindow.loadFirst(query, forceRefresh === true)
    syncAuxDrillWindow()
  } catch (e: any) {
    auxLedgerItems.value = []
    auxLedgerTotal.value = 0
    handleApiError(e, '加载辅助明细窗口')
  } finally { loading.value = false }
}

async function moveAuxDrillWindow(direction: 'previous' | 'next') {
  loading.value = true
  try { await auxDrillWindow[direction](); syncAuxDrillWindow() }
  catch (e: any) { handleApiError(e, '辅助明细翻页') }
  finally { loading.value = false }
}

// ── 穿透导航 ──

/** 穿透后同步当前状态到 URL query（多窗口查账现场恢复） */
function _syncLedgerToUrl() {
  syncToUrl({
    level: currentLevel.value,
    account: currentAccount.value,
    voucherNo: currentVoucher.value,
    voucherDate: currentVoucherDate.value, voucherType: currentVoucherType.value,
    voucherCompany: currentVoucherCompany.value ?? '',
    dateFrom: dateRange.value?.[0] || '',
    dateTo: dateRange.value?.[1] || '',
    auxType: currentAuxType.value,
    auxCode: currentAuxCode.value,
    balanceTab: balanceTab.value,
  })
}

function drillToLedger(row: any) {
  const code = row.account_code
  // 内部穿透：从余额表下钻到序时账（不跳转路由，切换内部 level）
  // 外部穿透统一使用 penetrate.toLedger(code)
  const hasChildren = balanceData.value.some(r =>
    r.account_code !== code && (r.account_code.startsWith(code + '.') || (r.account_code.startsWith(code) && r.account_code.length > code.length && !code.includes('.')))
  )
  currentAccount.value = hasChildren ? code + '*' : code
  currentAccountOpening.value = num(row.opening_balance)
  currentLevel.value = 'ledger'
  dateRange.value = null
  // V3 Req 12.2.2: 切换账户时清虚拟滚动状态
  resetLedgerVirtualState()
  const label = hasChildren
    ? `${code} ${row.account_name || ''} (含明细)`
    : `${code} ${row.account_name || ''}`
  breadcrumbs.value = [
    { label: '账簿查询', level: 'balance' },
    { label, level: 'ledger', account: currentAccount.value },
  ]
  loadLedger()
  // 多窗口：穿透状态写入 URL（multi-window-ledger-workbench Task 6）
  _syncLedgerToUrl()
}

/** V3 Req 12.2.2: 重置虚拟滚动模式的临时状态（切换账户/穿透时调用） */
function resetLedgerVirtualState() {
  ledgerSearchKeyword.value = ''
  ledgerAmountDir.value = 'all'
  ledgerSelectedKeys.value = new Set()
}

/**
 * 把行上的 voucher_date 归一化为 `YYYY-MM-DD`（后端按 date 列等值比较）。
 * 取不到或格式不符一律返回 ''，由调用方退化为「不按日期区分」。
 */
function normalizeVoucherDate(raw: unknown): string {
  const s = String(raw ?? '')
  if (!s) return ''
  const d = s.length >= 10 ? s.slice(0, 10) : s
  return /^\d{4}-\d{2}-\d{2}$/.test(d) ? d : ''
}

/** 行上带了凭证字列就算已知（NULL = 凭证字为空，按空串）；没有这一列返回 null，交给后端判歧义。 */
function rowVoucherType(row: any): string | null {
  // 辅助明细账行（带 aux_type）常常没有凭证字列，空值不代表「凭证字为空的那张」：
  // 按空串去查会查不到主序时账里凭证字为「记账凭证」的同一张凭证，返回 null 交给后端按凭证号+日期定位。
  if (row && 'aux_type' in row && !String(row.voucher_type ?? '').trim()) return null
  return row && 'voucher_type' in row ? String(row.voucher_type ?? '').trim() : null
}
/** 行上的主体编码；没有这一列或为空返回 null（= 不限主体，交给后端判歧义）。 */
function rowVoucherCompany(row: any): string | null {
  return String(row?.company_code ?? '').trim() || null
}

function drillToVoucher(row: any) {
  if (!row.voucher_no) return
  currentVoucher.value = row.voucher_no
  currentVoucherDate.value = normalizeVoucherDate(row.voucher_date)
  currentVoucherType.value = rowVoucherType(row)
  currentVoucherCompany.value = rowVoucherCompany(row)
  const m = currentVoucherDate.value ? Number(currentVoucherDate.value.slice(5, 7)) : null
  currentVoucherMonth.value = (m && m >= 1 && m <= 12) ? m : null
  currentLevel.value = 'voucher'
  breadcrumbs.value.push({
    label: currentVoucherDate.value
      ? `凭证 ${voucherLabel(currentVoucherType.value, row.voucher_no)}（${currentVoucherDate.value}）`
      : `凭证 ${row.voucher_no}`,
    level: 'voucher',
    voucher: row.voucher_no,
    voucherDate: currentVoucherDate.value,
    voucherType: currentVoucherType.value,
    voucherCompany: currentVoucherCompany.value,
    voucherMonth: currentVoucherMonth.value,
  })
  loadVoucher()
  _syncLedgerToUrl()
}

function drillToAuxBalance() {
  // 从序时账跳到辅助余额（去掉 * 后缀）
  const code = currentAccount.value.replace('*', '')
  currentAccount.value = code
  currentLevel.value = 'aux_balance'
  breadcrumbs.value.push({
    label: `${code} 辅助余额`, level: 'aux_balance', account: code,
  })
  loadAuxBalance()
  _syncLedgerToUrl()
}

function drillToAuxLedger(row: any) {
  currentAuxType.value = row.aux_type
  currentAuxCode.value = row.aux_code
  currentAuxOpening.value = num(row.opening_balance)
  currentLevel.value = 'aux_ledger'
  breadcrumbs.value.push({
    label: `${row.aux_name || row.aux_code}`,
    level: 'aux_ledger',
    account: currentAccount.value,
    auxType: currentAuxType.value,
    auxCode: currentAuxCode.value,
  })
  loadAuxLedger()
  _syncLedgerToUrl()
}

function navigateTo(index: number) {
  const crumb = breadcrumbs.value[index]
  breadcrumbs.value = breadcrumbs.value.slice(0, index + 1)
  currentLevel.value = crumb.level
  if (crumb.level === 'balance') loadBalance()
  else if (crumb.level === 'ledger') { currentAccount.value = crumb.account || ''; loadLedger() }
  else if (crumb.level === 'voucher') {
    currentVoucher.value = crumb.voucher || ''; currentVoucherDate.value = crumb.voucherDate || ''; currentVoucherType.value = crumb.voucherType ?? null
    currentVoucherCompany.value = crumb.voucherCompany ?? null; currentVoucherMonth.value = crumb.voucherMonth ?? null; loadVoucher()
  }
  else if (crumb.level === 'aux_balance') { currentAccount.value = crumb.account || ''; loadAuxBalance() }
  else if (crumb.level === 'aux_ledger') {
    currentAccount.value = crumb.account || currentAccount.value
    currentAuxType.value = crumb.auxType || currentAuxType.value
    currentAuxCode.value = crumb.auxCode || currentAuxCode.value
    loadAuxLedger()
  }
  _syncLedgerToUrl()
}

function refresh() {
  if (currentLevel.value === 'balance') {
    loadBalance()
    if (balanceTab.value === 'ledger') loadTabLedger(true)
    else if (balanceTab.value === 'aux_detail') loadTabAuxLedger(true)
  }
  else if (currentLevel.value === 'ledger') loadLedger()
  else if (currentLevel.value === 'voucher') loadVoucher()
  else if (currentLevel.value === 'aux_balance') loadAuxBalance()
  else if (currentLevel.value === 'aux_ledger') loadAuxLedger()
}

// ── 键盘快捷键：Enter 返回上一级 / Backspace 返回上一页 ──
function onKeyDown(e: KeyboardEvent) {
  // 如果焦点在输入框内，不拦截（表格承接框不算输入框：选中单元格时照常返回）
  if (isTextEntryTarget(e.target)) return

  if (e.key === 'Enter' && currentLevel.value !== 'balance') {
    e.preventDefault()
    const idx = breadcrumbs.value.length - 2
    if (idx >= 0) navigateTo(idx)
  }
  // Backspace：返回上一页（浏览器后退）
  if (e.key === 'Backspace') {
    e.preventDefault()
    router.back()
  }
  // Escape：同样返回上一页
  if (e.key === 'Escape') {
    router.back()
  }
}
onMounted(async () => {
  document.addEventListener('keydown', onKeyDown)
  // 从 URL 恢复到辅助余额表（切页签后整页重挂 / F5 / 新窗口打开）：先加载它的维度列表和数据。
  // 原先只恢复页签、不加载 ⇒ 新实例只剩「全部 0」、没有各维度可选（多窗口查账 2026-10-13 起）。
  if (balanceTab.value === 'aux') await loadAllAuxBalance()
  await loadProjectList()
  await loadCurrentProject()
  await loadAvailableYears()
  // 入口没带 ?year=（仪表盘 / 导入完成 / 报表空态等）且默认年度（项目审计年度）没有账套数据：
  // 改用最近一个有数据的年度，避免一进来就是「暂无账套数据」。显式带了年度的入口不动。
  const dataYears = availableYears.value.filter((y) => Number.isFinite(y))
  if (route.query.year == null && year.value != null && dataYears.length && !dataYears.includes(year.value)) {
    await router.replace({ path: route.path, query: { ...route.query, year: String(Math.max(...dataYears)) } })
  }
  await loadBalance()
  _initialized = true
  loadActiveBrowseTab()
  if (route.query.import === '1') {
    openImportDialogFromRoute()
  }
  // 多窗口：从 URL query 恢复完整穿透现场（multi-window-ledger-workbench Task 6）
  const urlState = readFromUrl()
  if (urlState.level !== 'balance' && urlState.account) {
    currentAccount.value = urlState.account
    currentLevel.value = urlState.level as any
    if (urlState.dateFrom && urlState.dateTo) {
      dateRange.value = [urlState.dateFrom, urlState.dateTo]
    }
    if (urlState.level === 'voucher' && urlState.voucherNo) {
      currentVoucher.value = urlState.voucherNo
      currentVoucherDate.value = urlState.voucherDate
      currentVoucherType.value = urlState.voucherType ?? null // 现场带凭证字 / 主体：同日同号多张时不再先弹候选
      currentVoucherCompany.value = urlState.voucherCompany || null
      breadcrumbs.value = [
        { label: '账簿查询', level: 'balance' },
        { label: `${urlState.account} 序时账`, level: 'ledger', account: urlState.account },
        { label: `凭证 ${voucherLabel(currentVoucherType.value, urlState.voucherNo)}`, level: 'voucher', voucher: urlState.voucherNo, voucherDate: urlState.voucherDate, voucherType: currentVoucherType.value, voucherCompany: currentVoucherCompany.value },
      ]
      loadVoucher()
    } else if (urlState.level === 'ledger') {
      breadcrumbs.value = [
        { label: '账簿查询', level: 'balance' },
        { label: `${urlState.account} 序时账`, level: 'ledger', account: urlState.account },
      ]
      loadLedger()
    } else if (urlState.level === 'aux_balance') {
      breadcrumbs.value = [
        { label: '账簿查询', level: 'balance' },
        { label: `${urlState.account} 辅助余额`, level: 'aux_balance', account: urlState.account },
      ]
      loadAuxBalance()
    } else if (urlState.level === 'aux_ledger' && urlState.auxType && urlState.auxCode) {
      currentAuxType.value = urlState.auxType
      currentAuxCode.value = urlState.auxCode
      breadcrumbs.value = [
        { label: '账簿查询', level: 'balance' },
        { label: `${urlState.account} 辅助余额`, level: 'aux_balance', account: urlState.account },
        { label: `${urlState.auxCode}`, level: 'aux_ledger', account: urlState.account, auxType: urlState.auxType, auxCode: urlState.auxCode },
      ]
      loadAuxLedger()
    }
  } else if (route.query.account) {
    // 数据溯源：从试算表跳转过来时自动定位到指定科目（保留旧行为）
    _scrollToAccount(route.query.account as string)
  }
  // 页签已在建实例时按 URL 定好（见 balanceTab 声明处），辅助余额表的数据在 onMounted 开头加载，这里不再恢复
})
onUnmounted(() => {
  document.removeEventListener('keydown', onKeyDown)
})
onBeforeUnmount(() => {
  // 需求 22.1：组件卸载时清理导入状态轮询定时器
  stopImportStatusPolling()
  // 清理窗口筛选防抖
  if (ledgerFilterTimer !== null) {
    window.clearTimeout(ledgerFilterTimer)
    ledgerFilterTimer = null
  }
  // 清理完成提示延时器（防止销毁后回调误触发）
  if (_completionPromptTimer !== null) {
    clearTimeout(_completionPromptTimer)
    _completionPromptTimer = null
  }
})
</script>

<style scoped>
.gt-tip-wrap { display: inline-block; }
.gt-penetration { padding: var(--gt-space-4); height: 100%; display: flex; flex-direction: column; }

/* 全屏模式 */
.gt-penetration--fullscreen {
  position: fixed;
  inset: 0;
  z-index: 2000;
  background: var(--gt-color-bg-white);
  padding: var(--gt-space-4);
  overflow-y: auto;
}
.gt-fullscreen-topbar {
  display: flex;
  align-items: center;
  padding: 8px 16px;
  background: var(--gt-color-primary-dark, #4b2d77);
  color: var(--gt-color-text-inverse);
  font-size: var(--gt-font-size-sm);
  font-weight: 500;
  border-radius: var(--gt-radius-md);
  margin-bottom: var(--gt-space-3);
}

/* 加载进度条 */
.gt-load-progress {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 24px 0;
  justify-content: center;
}
.gt-load-progress__text {
  font-size: var(--gt-font-size-sm);
  color: var(--gt-color-text-secondary);
}

/* 右键菜单 */
.gt-context-menu {
  position: fixed;
  z-index: 9999;
  background: var(--gt-color-bg-white);
  border: 1px solid var(--gt-color-border-lighter);
  border-radius: 6px;
  box-shadow: 0 4px 16px rgba(0, 0, 0, 0.12);
  padding: 4px 0;
  min-width: 160px;
}
.gt-context-menu__item {
  padding: 8px 16px;
  font-size: var(--gt-font-size-sm);
  cursor: pointer;
  color: var(--gt-color-text-primary);
  transition: background 0.15s;
}
.gt-context-menu__item:hover {
  background: var(--gt-color-primary-bg, #f0ecf7);
  color: var(--gt-color-primary);
}
.gt-context-menu__divider {
  height: 1px;
  background: var(--gt-color-border-light);
  margin: 4px 0;
  padding: 0;
  cursor: default;
}
.gt-context-menu__divider:hover {
  background: var(--gt-color-border-light);
  color: var(--gt-color-text-primary);
}

.gt-ledger-header {
  display: flex; align-items: center; justify-content: space-between;
  margin-bottom: var(--gt-space-3); padding: 10px 16px;
  background: linear-gradient(135deg, #f8f5fc 0%, #f0ecf7 100%);
  border-radius: var(--gt-radius-md); border: 1px solid var(--gt-color-primary-lighter, #e0d4f0);
}
.gt-ledger-title { display: flex; align-items: center; }
.gt-ledger-company {
  font-size: var(--gt-font-size-md); font-weight: 600; color: var(--gt-color-primary-dark);
}
.gt-ledger-switches { display: flex; align-items: center; gap: 8px; }

.gt-balance-tabs {
  display: flex; gap: 0; margin-bottom: var(--gt-space-2);
  border-bottom: 2px solid var(--gt-color-border-light);
}
.gt-balance-tab {
  padding: 8px 20px; cursor: pointer; font-size: var(--gt-font-size-sm); font-weight: 500;
  color: var(--gt-color-text-secondary); border-bottom: 2px solid transparent; margin-bottom: -2px;
  transition: all 0.2s;
}
.gt-balance-tab:hover { color: var(--gt-color-primary); }
.gt-balance-tab--active {
  color: var(--gt-color-primary); border-bottom-color: var(--gt-color-primary);
  font-weight: 600;
}

.gt-breadcrumb {
  display: flex; align-items: center; gap: 2px;
  margin-bottom: var(--gt-space-3); font-size: var(--gt-font-size-sm);
}
.gt-crumb {
  cursor: pointer; color: var(--gt-color-primary); padding: 2px 6px;
  border-radius: var(--gt-radius-sm); transition: background var(--gt-transition-fast);
}
.gt-crumb:hover { background: var(--gt-color-primary-bg); }
.gt-crumb--active { color: var(--gt-color-text); font-weight: 600; cursor: default; }
.gt-crumb--active:hover { background: transparent; }
.gt-crumb-sep { color: var(--gt-color-text-tertiary); margin: 0 2px; }

.gt-filter-row {
  display: flex; align-items: center; gap: var(--gt-space-2);
  margin-bottom: var(--gt-space-3); flex-shrink: 0;
}
.gt-filter-spacer { flex: 1; }

.gt-link { color: var(--gt-color-primary); cursor: pointer; }
.gt-link:hover { text-decoration: underline; }

.gt-amt {
  font-family: 'Arial Narrow', Arial, sans-serif;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}

/* 摘要列：折行显示 + 缩小字号 */
.gt-summary-cell {
  font-size: 10px /* allow-px: special */;
  line-height: 1.4;
  white-space: normal;
  overflow-wrap: anywhere;
  display: block;
}
:deep(.gt-summary-col .cell) {
  white-space: normal !important;
  overflow: visible !important;
  text-overflow: unset !important;
  line-height: 1.4;
  padding-top: 6px !important;
  padding-bottom: 6px !important;
}

/* 表格单元格字号统一 13px */
:deep(.el-table .el-table__cell) {
  font-size: var(--gt-font-size-sm);
}
:deep(.el-table .el-table__header-wrapper th) {
  font-size: var(--gt-font-size-sm);
}

.gt-pagination { margin-top: var(--gt-space-3); display: flex; justify-content: flex-end; }

.gt-empty-state {
  display: flex; flex-direction: column; align-items: center; justify-content: center;
  min-height: 300px; border: 1px dashed var(--gt-color-border-light); border-radius: var(--gt-radius-md);
  background: var(--gt-color-bg);
}

/* 序时账特殊行样式 */
:deep(.gt-ledger-opening) {
  background: var(--gt-color-primary-bg) !important;
  font-weight: 600;
  font-style: italic;
}
:deep(.gt-ledger-subtotal) {
  background: var(--gt-bg-warning) !important;
  font-weight: 600;
  border-top: 1px solid var(--gt-color-wheat);
}

/* V3 Req 12.2.2: 虚拟滚动模式工具栏 + 选择列样式 */
.gt-virtual-toolbar {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 8px;
  background: var(--gt-color-bg-soft, #fafafa);
  border: 1px solid var(--gt-color-border, #e4e7ed);
  border-bottom: none;
  border-radius: 4px 4px 0 0;
  font-size: var(--gt-font-size-xs);
}
.gt-virtual-toolbar .gt-virtual-stats {
  margin-left: auto;
  color: var(--gt-color-text-secondary, #909399);
  font-size: var(--gt-font-size-xs);
}
.gt-ledger-vrow-checkbox {
  cursor: pointer;
  width: 14px;
  height: 14px;
  accent-color: var(--gt-color-primary, #4b2d77);
}

/* V3 Req 12.2.2: 虚拟滚动表头列宽拖拽 handle */
.gt-vcol-header {
  position: relative;
  display: flex;
  align-items: center;
  width: 100%;
  height: 100%;
  padding-right: 6px;
  user-select: none;
}
.gt-vcol-title {
  flex: 1;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.gt-vcol-resizer {
  position: absolute;
  right: 0;
  top: 0;
  bottom: 0;
  width: 6px;
  cursor: col-resize;
  background: transparent;
  transition: background 0.15s;
}
.gt-vcol-resizer:hover,
.gt-vcol-resizer:active {
  background: var(--gt-color-primary, #4b2d77);
  opacity: 0.4;
}

/* 任务 12.8.1：异常凭证视觉标记（需求 25） */
:deep(.gt-ledger-row--over-materiality) {
  background: var(--gt-bg-warning) !important;
}
:deep(.gt-ledger-row--period-end) {
  background: var(--gt-color-wheat-light) !important;
}
/* tooltip 图标样式 */
.gt-flag-icon {
  cursor: help;
  margin-right: 2px;
  font-size: var(--gt-font-size-sm);
}
:deep(.gt-ledger-row--red-reversal) td {
  color: var(--gt-color-coral) !important;
}

/* 辅助余额表维度标签 */
.gt-aux-toolbar {
  margin-bottom: var(--gt-space-2);
}

/* 辅助余额表字体统一 12px（表头 + 单元格） */
:deep(.gt-aux-balance-table .el-table__cell) {
  font-size: 12px /* allow-px: special */;
}
:deep(.gt-aux-balance-table .el-table__cell .cell) {
  font-size: 12px /* allow-px: special */;
}
:deep(.gt-aux-balance-table .gt-amt) {
  font-size: 12px /* allow-px: special */;
}

/* 科目余额表字体统一 12px（表头 + 单元格） */
:deep(.gt-account-balance-table .el-table__cell) {
  font-size: 12px /* allow-px: special */;
}
:deep(.gt-account-balance-table .el-table__cell .cell) {
  font-size: 12px /* allow-px: special */;
}
:deep(.gt-account-balance-table .gt-amt) {
  font-size: 12px /* allow-px: special */;
}

/* 选中行样式：浅蓝背景，无左边框竖线 */
:deep(.el-table__body tr.current-row > td.el-table__cell) {
  background: var(--gt-bg-info) !important;
  border-left: none !important;
}

/* hover 行样式：更浅的蓝灰色 */
:deep(.el-table__body tr:hover > td.el-table__cell) {
  background: var(--gt-color-primary-bg) !important;
}

/* 选中行 + hover 同时生效 */
:deep(.el-table__body tr.current-row:hover > td.el-table__cell) {
  background: var(--gt-bg-info) !important;
}

/* 去掉 el-table 默认的选中行左边框效果 */
:deep(.el-table__body tr.current-row > td.el-table__cell::after) {
  display: none !important;
}

.gt-aux-toolbar-header {
  display: flex; align-items: center; gap: var(--gt-space-2); flex-wrap: wrap;
}
.gt-dim-tabs {
  display: flex; flex-wrap: wrap; gap: 4px;
  margin-bottom: var(--gt-space-2); padding: 6px 0;
}
.gt-dim-tab {
  display: inline-flex; align-items: center;
  padding: 4px 12px; font-size: var(--gt-font-size-sm); cursor: pointer;
  border-radius: var(--gt-radius-sm); border: 1px solid var(--gt-color-border-light);
  color: var(--gt-color-text-secondary); background: var(--gt-color-bg); transition: all 0.15s;
}
.gt-dim-tab:hover { border-color: var(--gt-color-primary-lighter); color: var(--gt-color-primary); }
.gt-dim-tab--active {
  background: var(--gt-color-primary-bg, #f0ecf7);
  border-color: var(--gt-color-primary);
  color: var(--gt-color-primary);
  font-weight: 600;
}

/* P3-U3: 导入成功引导卡片 */
.gt-completion-guide {
  margin-top: 24px;
  padding-top: 20px;
  border-top: 1px dashed var(--gt-color-border-purple-light);
}
.gt-completion-guide .guide-title {
  font-size: var(--gt-font-size-sm);
  color: var(--gt-color-text-regular);
  margin-bottom: 12px;
  font-weight: 500;
}
.gt-completion-guide .guide-cards {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 12px;
}
.gt-completion-guide .guide-card {
  padding: 14px 12px;
  border: 1px solid var(--gt-color-border-purple-light);
  border-radius: 6px;
  cursor: pointer;
  text-align: center;
  transition: all 0.15s ease;
  background: var(--gt-color-bg-white);
}
.gt-completion-guide .guide-card:hover {
  border-color: var(--gt-color-primary);
  background: var(--gt-color-primary-bg, #f8f5ff);
  transform: translateY(-2px);
}
.gt-completion-guide .guide-card-icon {
  font-size: 24px /* allow-px: special */;
  margin-bottom: 6px;
}
.gt-completion-guide .guide-card-title {
  font-size: var(--gt-font-size-sm);
  font-weight: 600;
  color: var(--gt-color-text-primary);
  margin-bottom: 4px;
}
.gt-completion-guide .guide-card-desc {
  font-size: var(--gt-font-size-xs);
  color: var(--gt-color-info);
  line-height: 1.5;
}

/* 额外列（extra_fields 业务字段）视觉区分 —— 与固定列不同底色，标识为「扩展」列（Task 8.3*） */
:deep(.gt-ef-col-hd) {
  background: var(--gt-color-fill-light, #f5f7fa) !important;
  color: var(--gt-color-info, #909399) !important;
}
:deep(.gt-ef-col) {
  background: var(--gt-color-fill-lighter, #fafcff) !important;
}
.gt-ef-cell {
  color: var(--gt-color-text-regular, #606266);
}
/* el-table-v2 虚拟滚动额外列表头/单元格视觉区分 */
:deep(.gt-ef-vcell-hd) {
  background: var(--gt-color-fill-light, #f5f7fa);
  color: var(--gt-color-info, #909399);
}
:deep(.gt-ef-vcell) {
  background: var(--gt-color-fill-lighter, #fafcff);
}

/* 额外列显隐设置 popover（Task 8.1*） */
.gt-extra-col-prefs {
  display: flex;
  flex-direction: column;
  gap: 2px;
  max-height: 320px;
  overflow-y: auto;
}
.gt-extra-col-prefs__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: var(--gt-font-size-sm, 13px);
  font-weight: 600;
  color: var(--gt-color-text-primary);
  padding-bottom: 6px;
  margin-bottom: 4px;
  border-bottom: 1px solid var(--gt-color-border-lighter, #ebeef5);
}
</style>

/* 导入进度条 — Teleport 到 body，fixed 定位在屏幕顶部 */
:global(.gt-import-progress-overlay) {
  position: fixed;
  top: 52px;
  left: 0;
  right: 0;
  z-index: 9999;
  padding: 8px 20%;
  background: rgba(255, 255, 255, 0.95);
  box-shadow: 0 2px 8px rgba(0,0,0,0.08);
}

# 公式管理 P0 可信度收口 — 设计

## 1. 事实裁决

共享库只读盘点显示，七条被巡检报 dead 的 check 中，真实项目多数只具备同科目其他页签数据：F3/F5 只有推送 TB 键和抽凭行，I2/I4/I6 是截止/抽凭等其他页签，N4 仅和平药房有 `N4-1-rows` 且无 N4-2 明细。因此不以“让七条强行产出”为目标，而是修真实断点并让巡检准确归类。

## 2. 统一响应装配

新增 `consistency_gate/_subject_entries.py`：

- 查询项目内 `wp_code == code` 或 `wp_code LIKE code-%` 的未删底稿；
- 每个编码只取最近实例；
- 先合并子底稿，再合并主底稿，使主底稿同键覆盖；
- 只返回 `remark`，保持现行 producer 契约；
- 无任何底稿、无响应分别返回原有中文 reason。

F/G/I/N gate loader 改委托该 helper。这样正式门禁与 formula_push 的 F 系兄弟底稿合并语义一致，也覆盖尚未归一的 I/N 子底稿。

## 3. Producer 取数

### F3/F5

在 `f_extra_checks.py` 增加标量候选和 TB 行读取辅助。F3 按旧手工键→canonical push 键→2201 TB；F5 按旧手工键→canonical push 键→6401+6402 TB。`_TB_CODES['F5']` 同步为两码。

### G1/G4/G5

让 producer 真正消费 `tb_rows`。G1 先认页面键，再 canonical，再 TB；G4/G5 先 canonical，再 TB。保留左侧 rows 必需条件。

### N4

`n4_detail_cross_validation_check` 优先解析 `N4-2-detail-rows`，按 `taxBasis × taxRate` 现算；没有明细才读旧 subtotal。导入导出用显式 `_SHEET_ITEM_IDS`，禁止 `N4-{sheet_key}-rows` 拼接。导入 N4-2 同事务写 subtotal。

## 4. 活性巡检

增加 `CHECK_INPUTS` 登记，给七条 P0 check 声明 `entry_any/entry_all/tb_required`。巡检逐 check 判断输入是否准备好：

- 输入齐且从不产出才是 dead blocking；
- 科目有其他数据但本 check 缺输入，列为“具体输入未准备好”；
- 报告缺失 key 和 TB 状态。

登记只用于巡检分类，不参与生产门禁计算。

## 5. 五态统计单一来源

后端在 `_models.py` 增加 `execution_summary(checks)`，输出五态 counts、executed、not_executed、unavailable、not_applicable、pass_rate、execution_rate。`ConsistencyCheckService` 复用它，删除重复计数。

前端 `consistencyStatus.ts` 增加强类型 DTO 和 `executionSummary()`；未知状态归 error；`summaryText()` 分开显示未执行与不可用。项目看板、一致性页和公式健康面板复用。

## 6. 公式健康面板

`formula_health_service.compute_health()` 增加 `consistency_gate_summary`，直接运行 ConsistencyGate 并调用统一投影；整体失败返回 `available=false`，不伪装成未运行。

六维度面板把原“表间审核通过率”保留为报表表间审核，并另显示门禁执行统计。综合分在门禁无已执行项或不可用时显示 `—`，不按 100 分。

`formula-settings/health` 面板只改名为配置概览，不冒充运行健康。

## 7. 验证

- 后端：现有 F/G/I/N producer、gate branch、N4 导入导出、formula health 测试；
- 前端：现有 consistencyStatus、ProjectDashboard、formulaHealthTwoCalibers、FormulaHealthPanel 测试；
- 运行 `check_gate_check_liveness.py --check`，确认七条不再被错误归类为 dead；
- 浏览器打开公式管理，只验证文案、配置覆盖面板和门禁统计，无写请求。
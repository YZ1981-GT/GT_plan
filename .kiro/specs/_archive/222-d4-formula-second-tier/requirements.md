# D4 公式管理第二档：后端勾稽伴生模块 + 截止日持久化（需求）

> 立项：2026-12-16，用户拍板（范围事实来源 `tmp_d4_formula_fixes/SPEC_HANDOFF_d4_tier2.md`）。
> 前置：D4 第一档（`formula-center-subject-rollout` 批 1）已齐——元数据 57 条 = 值绑定 14 + 勾稽绑定 0 + REALTIME 43；
> 第一档简单改进（D4-4 借贷平衡后端出值，7 文件）已验证未提交，属本 spec 的实施基线之一。

## 问题陈述

1. **D4 勾稽层全空**：`d4_value_bindings.CHECK_BINDINGS = {}`，`formula_subjects.SUBJECTS["D4"]` 没有
   `check_producer` ⇒ 公式中心 57 条里 43 条靠 REALTIME 理由兜底，后端不做任何与页面同口径的核对；
   D1 有 9 条 `d1_extra_checks`、D2/D5 已有 Check_Producer，D4 是缺口最大的收入科目。
2. **D4-17/18 跨期判定与天数后端算不出**：截止日 `cutoffDate` 是宿主本地 ref（默认 `2025-12-31`），
   `persistAll` 只落 `D4-17-rows` / `-note` / `-conclusion` 三键 ⇒ `checklist_responses` 里没有截止日，
   后端写入方 `checklist_value_sources._compute_d4_cutoff_days` 拿不到真实截止日时整表不记（宁缺勿造），
   `d4-17.is-cross-period-forward` / `d4-18.is-cross-period-backward` 只能停留 REALTIME。
3. **硬约束**：`checklist_value_sources.py` 现 792 行、行数上限 800 ⇒ 勾稽与新增写入逻辑一律进伴生模块，
   不得让主模块超限。

## 需求

### R1 后端勾稽伴生模块（照 `d1_extra_checks.py` / `d5_extra_checks.py` 样板）

- R1.1 新建 `backend/app/services/formula_hub/d4_extra_checks.py`：纯函数，输入 checklist 快照
  `{条目: remark}`（推送叠加层）与试算表行 `tb_rows`；`subject_checks(entries, tb_rows)` 为产出入口；
  勾稽结果 `warn=False`（只进运行记录 `detail.checks` 与公式中心，不新增推送告警，同 D5 样板）。
- R1.2 候选勾稽（设计阶段逐项核实两侧数据是否齐备后取舍，宁缺勿造）：
  - D4-2 / D4-3 明细合计与试算表 6001 / 6051 核对（元数据 `d4-2.tb-check` / `d4-3.tb-check`，
    页面权威 `verificationRow`，容差 0.005）——依赖 `tb_rows`；
  - D4-1 主营 / 其他小计与 D4-2 / D4-3 明细合计交叉核对（元数据 `d4-1.main-cross-validation` /
    `d4-1.other-cross-validation`，页面权威 `mainCrossValidation` / `otherCrossValidation`，
    口径「未审 + 审计调整」，容差 0.005）——两侧数据均在 checklist；
  - D4-19 折扣比例与收入的表级核对（如两侧数据齐才做）；
  - D4-4 借贷平衡已有值绑定（第一档已做）——是否再登记勾稽出口，设计时定，避免同 id 双登记。
- R1.3 登记链完整：`formula_subjects.SUBJECTS["D4"].check_producer` 登记 +
  `d4_value_bindings.CHECK_BINDINGS` 逐条映射（meta_id → check_id）+ 从 REALTIME 删除已转勾稽的条目
  （三集合两两不相交，parity 守卫 `binding_completeness_problems` 必须绿）。
- R1.4 每条勾稽有独立守卫用例：一致 / 不一致 / 一侧缺数不产出 三态；`CHECK_BINDINGS` 的值必须全部在
  `EXTRA_CHECK_IDS`（照 `test_d5_extra_checks.py` 钉两边相等）；既有 REALTIME 理由不得残留已转勾稽的 id。

### R2 D4-17/18 截止日持久化

- R2.1 前端把截止日显式落库：`D4TabCutoffForward.vue` / `D4TabCutoffBackward.vue` 的 `cutoffDate` ref
  随 `persistAll` 写入 `checklist_responses` 键 `D4-17-cutoff-date` / `D4-18-cutoff-date`（remark 纯文本
  `YYYY-MM-DD`）；初始化时优先读回已落库值，读不到才回退现有默认 `2025-12-31`；
  只读态不回写。🔴 **不按默认值反推落库**——审计师没改过截止日时不落库（与「宁缺勿造」一致），
  只有用户显式设定（改动触发 persist）才写。
- R2.2 后端消费链复用现状：`checklist_aggregates._d4_cutoff_date` 已只认显式落库键、
  `checklist_value_sources` D4 分支已接 `_compute_d4_cutoff_days` ⇒ 本需求不新增写入逻辑，
  只补前端写入方 + 测试。截止日键不进 `prune_prefixes` 的逐行清理（它是标量条目、由 linkage 常规
  responses 同步覆盖，不是值来源键）——实施时核对该判断。
- R2.3 落地效果：截止日已落库的底稿，统一刷新后 `crossPeriodDays` 值来源键开始有记录；
  `d4-17.is-cross-period-forward` / `d4-18.is-cross-period-backward` 按「跨期布尔是页面 recalcAll
  时随截止日现算」的性质决定转值绑定（后端按 `isCrossPeriodForward/Backward` 同口径重算）或维持
  REALTIME 并把理由文本改成准确表述（「截止日已随底稿保存；跨期判定页面按截止日现算」之类平实中文），
  设计阶段定，理由文本不得含开发备注。

### R3 守卫与验证

- R3.1 formula_management D4 parity 全套 + `test_rollout_value_bindings[D4]` + 中文名守卫
  （`test_value_source_labels_chinese.py`）全绿；新增写入方产生新键则键清单 `fixtures/value_source_keys/d4.txt`
  重采。
- R3.2 formula_hub 全量回归：当前工作区有并发会话红（D1 域预存 + D5/G 系列在改），必须对照 HEAD
  基线 worktree 做失败集合差集，本批新增红 = 0；`checklist_value_sources.py` 行数门复查（改后 ≤ 800）。
- R3.3 真实项目实测：【测试】安徽（`64a7549f`）有 D4 数据——设截止日 → 保存 → 统一刷新 →
  值来源出现 `crossPeriodDays` 记录、公式中心 D4 勾稽/带值显示正确；浏览器实测控制台 0 error。
  其余真实项目不写数据。

### R4 收口纪律

- R4.1 提交只挑本 spec 文件（工作区混 D3 中文化 / D5 值绑定 / G1~G14 并发脏文件 + 第一档 7 文件）；
  与第一档 7 文件的提交顺序 / 合并方式实施时定。
- R4.2 与 `formula-center-subject-rollout` 批 8（ROI 评估）有关联但独立，本 spec 不阻塞该批。
- R4.3 三件套 ≤ 1500 行；任务按交付单元合并；临时产物放仓库根 `tmp_d4_formula_fixes/`。

## 验收标准

1. `d4_extra_checks.py` 落地且 `subject_checks` 产出与页面权威函数同口径（对拍用例点名前端函数名）；
   `check_producer` / `CHECK_BINDINGS` / REALTIME 三处登记一致，parity 守卫绿。
2. D4-17/18 截止日显式落库 → 后端 `crossPeriodDays` 有记录；未落库时行为与现状完全一致（整表不记）。
3. 三态守卫 + 两边相等守卫（`CHECK_BINDINGS` ↔ `EXTRA_CHECK_IDS`）+ 磁盘变异点名生效。
4. 回归差集新增红 = 0；`checklist_value_sources.py` ≤ 800 行。
5. 【测试】安徽浏览器实测：截止日设定 → 刷新 → 值来源 / 公式中心显示正确，控制台 0 error。
# 设计：真实项目实测缺陷收口

证据：`tmp_fm_eval_1222/`（REPORT.md、a_* / b_* / c_* / d_* 探针与结果）。

## D1 可见范围认成员行角色（R1）
- 现状：`wp_visibility/effective_scope.resolve_member_scope` 只按 `project_assignments.role` 判主管；创建者另有 R8 分支。
  `resolve_project_context` 的审批权限却来自系统角色，于是经理能批准却看不到分录。`continuous_audit_service`
  建下一年度项目只复制 `project_users`，不复制委派（代码现扫）。
- 改法：成员行查询多取 `ProjectUser.role`；**没有有效委派 ∧ 恰好一行成员行 ∧ 成员行角色 ∈ {partner, manager, qc, eqcr}**
  ⇒ 主管。新常量 `MEMBER_SUPERVISOR_ROLES`，不改 `SUPERVISOR_ROLES`（契约常量不变）。有委派时委派说了算。
- 测试：`test_creator_visibility.py` 原「非创建者经理成员无委派 ⇒ 受限」随用户裁定改为主管，并补审计员成员、
  成员行重复、委派为审计员三个反例；契约 `member-scope` 用例加一条成员行经理用例（夹具读 `member_role`）。

## D2 报表平衡按行次（R2）
- 现状：`_impl.check_bs_balance` 用子串匹配，「非流动资产合计」含「资产合计」且后匹配覆盖；「负债和所有者权益总计」
  不含「合计」⇒ 恒 0。各准则模板 BS-039 = 资产总计、BS-099 = 负债和所有者权益总计（is_total_row，现扫 report_config）。
- 改法：伴生模块 `consistency_gate/_balance_checks.py::pick_bs_totals`：先行次后准确名称；缺行 ⇒ 复用
  `bs_balance.1.missing` 未执行。`_impl.py` 只改调用处（分支 ID 字面量仍留 `_impl`，AST 双射不变）。

## D3 试算平衡口径（R3）
- 现状：`check_tb_balance` 用纯叶子（`leaf_code_set`），资产类备抵按加项，只按「未结转」公式。
  复算（`c_tb_gate_root.py`）：叶子规则 + 备抵减项后，和平物流 / 四川物流的差额恰好等于本年净利润（已结账账套）。
  （初稿还写了医疗器械 / 华氏，那是探针按项目科目表方向判备抵所致；这 4 个项目科目表把累计折旧记成借方，平台方向函数按
  备抵名称纠正，实施后以平台函数为准，见 tasks 2.2。）
- 改法：`_balance_checks.tb_category_sums` 每类用 `tb_leaf_codes.select_leaves`（与报表取数同一规则），方向用
  `direction_resolver.resolve_direction_with_project_override`（与试算表生成同一函数，项目标准科目表 direction + 备抵名称）；
  返回原样合计（判口径用）与方向化合计。`_tb_sign.balance_diff` 增加已结转口径（资产 − 负债 − 权益）与未结转口径，
  取绝对值小者；旧单参数调用语义不变。PG 金标准用例按新口径独立重算。

## D4 现金流量表未编制（R4）
- 现状：soe 现金流量表 84 行里 52 行无公式、32 行只是小计；8 个项目主表全 0，门禁按 0 比对报失败。
  主表本应由现金流量表工作底稿（`cfs_worksheet_engine`）编制，平台未写回 financial_report。
- 改法：`_balance_checks.cfs_main_compiled` 判主表是否有非零行；未编制 ⇒ 两条规则复用 `.1.missing` / `.3.missing`
  分支判未执行。规则 3（E1-1 对试算表）不变。

## D5 离屏产物自动重建（R5）
- 现状：`note_headless_refresh_service.run_headless_refresh` 遇退出码 3 直接抛 `HeadlessRefreshUnavailable`；
  未构建时 `_runner_script` 直接抛。12-21 22:00 至 12-22 07:30 共 17 个刷新任务附注步骤因此失败。
- 改法：新增 `rebuild_runner()`：进程内 `asyncio.Lock` + 运行器目录锁文件（跨进程，超时视为陈旧锁）串行一次
  `node node_modules/vite/bin/vite.js build --config tools/headless-disclosure/vite.config.ts`（cwd = audit-platform/frontend，
  超时 10 分钟，子进程放线程里跑，与执行器同一做法）；过期 / 未构建时调用后重试一次。结果附 `rebuilt` / `rebuild_ms`；
  `_notes_step` 摘要透传。`GT_HEADLESS_AUTO_REBUILD=0` 关闭。

## D6 混批复核人（R6）
- 现状：`adjustment_review_service.submit_for_review` 只要批内有一笔合伙人级就把整批复核人收窄成合伙人。
- 改法：先算基础复核人（所选或全部候选，去掉提交人），逐笔按风险取「基础」或「基础 ∩ 合伙人」，空则按原错误码拒绝；
  通知按复核人集合分组发送。

## D7 损益未结转提示（R7）
- 现状：AJE 计入 6xxx 后报表差额随之扩大（实测 58,000），只有 M6 底稿「从试算表取数 + 发布」能结转；刷新与门禁都不提示。
- 改法：`formula_hub/pl_carryforward.py`：叶子口径算收入类与费用类的调整合计（aje + rje），净额 = 收入 − 费用；
  未分配利润已发布调整 = 4104 / 3201 族叶子 `wp_adjustment` 合计；差额 > 0.01 ⇒ 中文提示。`run_refresh` 在重算试算表后把
  提示放进摘要 `notices`；门禁报表平衡失败时详情附同一句。前端 `FormulaHubPanel.summaryText` 与
  `useNoteRefresh._hubStepsToExtra` 显示 `notices`。不写试算表（TB 回写只走显式发布门）。

## 验证
- 单测：上述各项新增 / 调整用例；门禁、可见性、离屏、复核相关既有测试回归差集新增红 0。
- 真库：重药安徽四角色可见性探针 + 浏览器；8 个项目门禁复跑对比；改一个离屏源文件触发自动重建再还原；
  重药安徽混批提交与损益调整提示实测，测试分录用后撤回删除。

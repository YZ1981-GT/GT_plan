# 任务：真实项目实测缺陷收口

- [x] 1. 可见范围认成员行角色（R1 / D1）
  - [x] 1.1 `effective_scope.resolve_member_scope` 加成员行主管分支 + `role_classifier` 文档同步
    （实施中补一条：判据用「本项目从未有过委派（含已软删）」而非「当前无有效委派」——移出团队不撤销成员行，
    只看有效委派会让被移出的经理凭残留成员行重新放行）
  - [x] 1.2 `test_creator_visibility.py` 改用例并补反例（审计员成员 / 委派为审计员 / 移出团队残留成员行）；契约 member-scope
    加 2 条用例（夹具读 `member_role`）。SQLite 83 例 + PG 委派可见性 494 例过，3 红与本改动无关（任务 7 基线确认）
- [x] 2. 门禁报表平衡与试算平衡（R2 R3 / D2 D3）
  - [x] 2.1 伴生 `consistency_gate/_balance_checks.py`（pick_bs_totals / tb_category_sums）+ `_tb_sign.balance_diff` 双口径
  - [x] 2.2 `_impl.check_bs_balance` / `check_tb_balance` 改调用；单测与 PG 金标准用例按新口径更新
    （PG 151 例 + SQLite 64 例过；`test_data_quality_debit_credit_balance` 6 红在 HEAD 基线同样红）
    真库复跑：和平物流 / 四川物流试算平衡、报表平衡转通过；其余 5 家门禁资产合计 = 报表资产总计，差额即报表不平额（真实数据问题）。
    🔴 纠正设计稿 R3.4 的验收预期：医疗器械 / 华氏并不平——设计阶段探针按项目科目表方向判备抵（这 4 个项目科目表把累计折旧记成借方），
    与平台方向函数（备抵名称优先）不一致，得出的「差额恰等于净利润」是巧合；以平台方向函数为准
- [x] 3. 现金流量表未编制判未执行（R4 / D4）
  - [x] 3.1 `cfs_main_compiled` + `check_e1_cfs_reconciliation` 接入；单测（8 项目 E1↔现金流量表误报 2 条全部解除）
- [x] 4. 离屏产物自动重建（R5 / D5）
  - [x] 4.1 `rebuild_runner` + 过期 / 未构建重试 + 开关；`_notes_step` 摘要透传；单测
    （`note_headless_refresh_service` 加 `_build` / `rebuild_runner`（asyncio 锁 + 运行目录 `.auto-rebuild.lock` 文件锁）
    / `_rebuild_or_raise` / `auto_rebuild_enabled`（`GT_HEADLESS_AUTO_REBUILD=0` 关）；每次重试各自铸令牌。
    34 例过；本会话实测产物自 12-21 22:00 起已过期，重建后刷新恢复）
- [x] 5. 混批复核人按笔分配（R6 / D6）
  - [x] 5.1 `submit_for_review` 逐笔复核人 + 分组通知；单测
    （先剔除提交人再判合伙人 ⇒ 合伙人级分录在所选人里没有提交人以外的合伙人时整批 PARTNER_REVIEWER_REQUIRED；
    通知改「每人一条、只列派给他的分录」。新 `test_adjustment_review_mixed_batch.py` 3 例（混批逐笔分配 + 经理真能批经理级那笔 /
    无合伙人整批拒 + 零任务 / 合伙人自提需另一合伙人）；42 个 adjustment 测试文件 517 passed，8 红在基线同样红、新增 0）
- [x] 6. 损益未结转提示（R7 / D7）
  - [x] 6.1 `formula_hub/pl_carryforward.py` + `run_refresh` 接入 + 门禁报表平衡详情；单测
    （净额 = Σ收入类(aje+rje) − Σ费用类(aje+rje)，权益侧 = Σ未分配利润族(aje+rje+wp)，均按 `select_leaves` 叶子规则；
    差额 = 净额 − 权益侧 **恰等于资产负债表两侧差额**（三类分录推演验证）。`run_refresh` 在 recalc_tb 后经
    `_pl_carryforward_notice` 把提示放进摘要 `notices`；`check_bs_balance` 不平时详情附同一句。只读、不写试算表。
    `test_pl_carryforward_notice.py` 10 例 + 5 处变异全部打红（差额改求和 / 容差改 >= / 不按叶子 / 漏 wp_adjustment /
    不吞异常），还原后 sha256 一致）
  - [x] 6.2 前端 `FormulaHubPanel` / `useNoteRefresh` 显示 notices；vitest
    （🔴 顺带修好 R5：`_notes_step` 的重建提示也在顶层 `notices`，而 `summaryText` 把数组当 object 跳过
    ⇒ 自动重建提示原本根本显示不出来。新增 `stepNoticeText`（面板说明列）与 `_hubStepsToExtra` 的 notices 分支
    （附注「全部刷新」提示 + warn）；两处各一条 vitest，去掉接线后 2 例打红）
- [x] 7. 回归与真库验收
  - [x] 7.1 相关后端 / 前端测试回归差集（对 HEAD 基线）新增红 0
    - SQLite 13 文件：工作区 203 passed / 4 skipped；共同 7 文件两侧失败均 0（`_regress_delta.txt`）
    - PG（连共享库）3 组：两侧同红 3 条、新增红 0（`_regress_pg_delta.txt`）——3 条与本改动无关：
      `test_effective_scope_consumers::…cycle_codes_unreadable`（TypeError Query>Query）、
      `test_task9_core_route_gate::test_checklist_put_allow_admin`（MissingGreenlet）、
      `test_v113_schema_contract::test_rollback_r113_transactional`（DependentObjectsStillExist）
    - 前端 vitest（formula / views·composables / adjustment）161 文件 2127 passed；vue-tsc 本批两文件 0 错
    - 🔴 差集脚本首版把新测试文件复制进基线，它们 import 基线没有的生产模块 ⇒ 收集期 3 errors 中止整轮
      （基线 9.8 秒「一个用例没跑」），差集全假。已改为「基线只跑它自己有的文件」
  - [x] 7.2 真库：可见性探针 + 浏览器、8 项目门禁复跑、自动重建实测、混批与损益提示实测（测试分录用后清理）
    - R1：`d_scope_probe.py` 经理 / 合伙人 / 质控 / EQCR 成员行各 196 行试算表 + 166 节附注，审计员 0/0；
      `h_ui_visibility.mjs` 浏览器同结论（201 行 / 「暂无数据」），0 console error。
      🔴 首轮探针报「经理 0 行」是**探针口径错**：试算表冷缓存且有 v1 符号残留时返回 `{"data": […]}` 而非裸列表
      （`routers/trial_balance.py` 结尾），只认 items / rows 把 196 读成 0。已修探针并在文件头写明
    - R2 R3 R4：8 项目门禁复跑（`c_gate_after.txt` / `c_gate_compare_after.txt`）——E1↔CFS 两条误报 8 个项目全部解除；
      和平物流 / 四川物流试算平衡 + 报表平衡转通过（blocking 5→1）；其余仍拦截的都是真实数据问题（D3 / D4 / H1 / K1 勾稽、真不平）
    - R5：`g_rebuild_live.py` 改离屏源文件 → 刷新 `refresh_notes` **completed** 且摘要 `rebuilt=true` /
      `rebuild_ms=3375` / notices「构建产物已过期，本次已自动重建（耗时 3 秒）」；源文件还原 sha256 一致；
      第三次刷新不再重建（证明只在过期时触发）
    - R6 R7：`f_mixed_and_pl.py` 重药安徽混批（2,000 经理级 + 100,000 合伙人级）——任务指派
      小额 = 经理+合伙人 / 大额 = 仅合伙人；**经理成功批准经理级那笔**（原实现此处 NOT_ASSIGNED_REVIEWER）、
      大额正确拒（NOT_ASSIGNED_REVIEWER）、合伙人豁免批准；刷新摘要 notices 与门禁报表平衡详情都带
      「损益类调整净额 -102,000.00 …… 请到 M6 未分配利润底稿」；`i_ui_notice.mjs` 浏览器在「说明」列看到同一句、0 error
    - 清理：`f_cleanup.py` / `i_teardown.py` 撤回 + 删除（role_preparer 无 `adjustment:delete` ⇒ 403 回落 admin）+ 再刷新 ⇒
      TB 与测试前**零差异**、无遗留测试分录（total=0）、notices 空、门禁详情不再带该句
    - 🔴 顺带发现并修的界面缺陷：提示自带句号、面板再拼一个 ⇒「……未分配利润。。」，已改拼接并加 vitest 断言
    - 🔴 与本 spec 无关的真库变化（**另一并发会话**的备抵方向修复，`direction_resolver` / `report_engine` /
      `trial_balance_service` 工作区未提交）：本次刷新是该改动后第一次 `generate_reports`，重药安徽
      BS-027 / 028 / 032 / 038 / 039 与减值、现金流补充共 13 行按新口径重算（累计折旧不再被加回），
      附注 八、22 / 八、27 随之变。与本 spec 改动无关，不回退；清理后残留差异正是这 13 行
- [x] 8. 收口：INDEX / CATALOG / memory 同步，报告写进 `tmp_fm_eval_1222/FIX_REPORT.md`
  - INDEX 活跃表补本 spec 一行（守卫 23 passed）；CATALOG 生成器补 `OVERRIDES` 特例
    （🔴 新 spec 不补就落「未归类」，守卫 `test_catalog_is_not_drifted` 打红——memory 里的已知坑第四次复现）后重生成，
    `--check` exit 0、两守卫 27 passed
  - memory 待拍板节的 12-22 实测锚点改为本 spec 收口态（159 行，未超 300 行硬约束）
  - `tmp_fm_eval_1222/FIX_REPORT.md` 写完；基线 worktree 已 unlock + remove + prune
    （`tmp_consol_realrun/` 下 4 个是并发会话的，未动）；一次性脚本与大体积中间产物已删，证据 txt / json 保留
  - 🔴 未提交未推送（用户未要求）。**提交依赖**见 FIX_REPORT「遗留」：本批依赖另一并发会话未提交的
    `resolve_direction_with_project_override(..., standard_name=…)`，不能单独提交

## 推送记录（2026-12-23，用户「推送」）

- 随本会话推送批提交（分离头 worktree 只挑本会话文件与 hunk；版本号见该提交上的 `v1.0.N` 附注标签）
- 提交依赖的处理：推送版 `_balance_checks.py` 与 `test_tb_balance_sign_convention.py` **不传** `standard_name`
  （HEAD 的方向函数没有这个参数）；主工作区版本多出的这一实参随并发会话的备抵方向修复一起提交。
  推送版在共享库只读复跑 23 passed（含 PG 对照用例：门禁与独立 SQL 同一方向函数，两边一致）
- 推送前回归差集（候选 642 文件 vs HEAD 基线 636 文件，隔离库）：新增红 1、转绿 1。
  新增红 = `advanced_query_linkage/test_aql_builder_access.py::test_access_counts_the_builder_scope_and_explains_empty_scope`：
  它拿「经理成员行、本项目没有任何委派」当循环受限样本，R1 之后这种身份按主管对待（有意行为变化）⇒
  受限样本改为「经理成员行 + 一条审计员委派、未勾选循环」（链路唯一、委派说了算 ⇒ 受限且循环范围为空），
  断言不变。转绿 = `test_formula_push_owned_keys_baseline.py::test_e1_owned_key_references_only_in_baseline`
  （e1 spec 附带修复三）

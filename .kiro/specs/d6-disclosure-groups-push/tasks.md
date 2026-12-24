# d6-disclosure-groups-push 任务

- [x] 1. 前置核实：`D6-note-listed-section4-groups` 的 lossRate 往返口径（设计 §4）。**复现**：2.5 重载三次变 250,000,000；已修 `persistGroupedDetails` 落库存分数（÷100），守卫 `d6GroupedLossRateRoundTrip.spec.ts` 3 例；共享库该键仅 1 行空数据，无需迁移
- [x] 2. 后端取数：`d6_disclosure_extract.py`（取数 / 投影规范化 / 合并写入）+ 单测 `test_d6_disclosure_groups.py` 23 例（空来源、archived、上年列保留、手工组合不动、期末三列全 0 视为空）
- [x] 3. 规则与分派：`D6.disc.listed.groups` + `tier_a` 分派 / `apply` 合并分支 + 国企不写 + 规则唯一性断言
- [x] 4. 来源与目录：来源记录已 emit（`wp_table:D6-8-groups`）；公式管理目录条目已由后继 spec 补齐。
  - ✅ 状态同步（2026-12-17 只读核实）：D6 公式中心目录 36 条（`formula_meta/d6.json`）+ parity 守卫 `test_d6_surfaced_catalog_parity.py`（3 用例态 + standard_suite 接线）+ `SUBJECTS["D6"]` 登记，全部已由 `d6-value-coverage-and-crosscheck`（53ac91490 / v1.0.576）与 `formula-center-subject-rollout` 批 1（cd422f34c / v1.0.557）入库推送；旧静态目录 `wp_surfaced_d.py` 的 `CATALOG["D6"]` 段已退役（全仓 0 引用）；取数来源链 `d6_disclosure_extract.py`（DISC_KEY=D6-note-listed-section4-groups ← D6-8-groups）与附注推送值绑定 `note.listed-groups-push`（d6_value_bindings REALTIME 理由）均在库
- [x] 5. 变异检验：取数 / 投影 / 合并 / 三态 / 规则 policy / 模板判定 / 分派共 9 组，单测 + 引擎级合起来 9/9 打红；引擎级集成 `test_d6_disclosure_groups_engine.py` 4 例（SQLite 真 ORM 跑 `push.run_and_commit`，上市项目）。前后端对拍夹具未做（前端不读该推送值的计算，只读存储键）
- [x] 6. 真库实测（2026-12-23 收口，一次性 PG 库 `gt_d6_real` V296 schema，生产 `run_and_commit` 全链路无 mock，16/16 断言 PASS，证据 `tmp_d6_real/evidence.md`）：A 首推 write（期末段三列写入、手录上年列/rowId/手工行/手工组合保留、新账龄段追加、第二组合写入、运行记录 succeeded written=1）→ B 再推 unchanged → C 来源变化 + 只改上年列 = write（期末段跟随 2000、上年列 777 保留）→ D 人改期末段 keep_manual（人工值不被覆盖）→ E 国企模板 skipped（真库读取链拿 soe，原因「国企模板没有按组合明细表」）。模板类型权威读取链 `wizard_state.steps.basic_info.data.template_type`（非 projects.template_type 列）。一次性库已删（residual=0）、共享库零污染（checklist/projects 均为 0）；脚本 `tmp_d6_real/s1~s9*.py`
- [x] 7. 无来源数据预设（用户 2026-12-12 放行）：【测试】安徽 D6 上年计提情况 / 上年单项 / 重大变动 / 披露键手录上年列 + 手工组合、D6-8 追加第 2 组合；D5 质押 / 背书贴现 / 减值变动第 2 行；脚本备份可 restore，读回对账全绿（`tmp_d56_note_fill`，用后即删，备份落 `backup.json` 前先转存）

- 状态同步（2026-12-23）：**7/7 全部完成** —— 任务 6 原卡点「无上市项目可做真库写入验证」已用一次性 PG 库（gt_d6_real，V296 schema，create_all 基线 + 全量迁移）+ 临时上市模板项目绕开：生产 `push.run_and_commit` 五场景 16/16 PASS（首推 write 保留手录上年列与手工组合 / 再推 unchanged / 来源变化跟随 / 人改期末段 keep_manual / 国企 skipped），全程真实 load_sources 与 CAS 写适配器无 mock；实测后库已删、共享库零污染。证据 `tmp_d6_real/evidence.md`。

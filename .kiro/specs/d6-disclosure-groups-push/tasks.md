# d6-disclosure-groups-push 任务

- [x] 1. 前置核实：`D6-note-listed-section4-groups` 的 lossRate 往返口径（设计 §4）。**复现**：2.5 重载三次变 250,000,000；已修 `persistGroupedDetails` 落库存分数（÷100），守卫 `d6GroupedLossRateRoundTrip.spec.ts` 3 例；共享库该键仅 1 行空数据，无需迁移
- [x] 2. 后端取数：`d6_disclosure_extract.py`（取数 / 投影规范化 / 合并写入）+ 单测 `test_d6_disclosure_groups.py` 23 例（空来源、archived、上年列保留、手工组合不动、期末三列全 0 视为空）
- [x] 3. 规则与分派：`D6.disc.listed.groups` + `tier_a` 分派 / `apply` 合并分支 + 国企不写 + 规则唯一性断言
- [ ] 4. 来源与目录：来源记录已 emit（`wp_table:D6-8-groups`）；**公式管理目录条目未做**（推送规则页自动可见，D6 静态目录条目 + parity 守卫待补）
- [x] 5. 变异检验：取数 / 投影 / 合并 / 三态 / 规则 policy / 模板判定 / 分派共 9 组，单测 + 引擎级合起来 9/9 打红；引擎级集成 `test_d6_disclosure_groups_engine.py` 4 例（SQLite 真 ORM 跑 `push.run_and_commit`，上市项目）。前后端对拍夹具未做（前端不读该推送值的计算，只读存储键）
- [ ] 6. 真库实测：共享库 9 个项目全是国企模板，**无上市项目可做真库写入验证**；已做：真库统一刷新成功、新规则对国企返回 skipped（原因「国企模板没有按组合明细表」）、浏览器 D6 上市披露 tab 显示上年段 / 重大变动、控制台 0 error。上市项目端到端靠引擎级集成用例，**代码已改但真库未实测上市写入**
- [x] 7. 无来源数据预设（用户 2026-12-12 放行）：【测试】安徽 D6 上年计提情况 / 上年单项 / 重大变动 / 披露键手录上年列 + 手工组合、D6-8 追加第 2 组合；D5 质押 / 背书贴现 / 减值变动第 2 行；脚本备份可 restore，读回对账全绿（`tmp_d56_note_fill`，用后即删，备份落 `backup.json` 前先转存）

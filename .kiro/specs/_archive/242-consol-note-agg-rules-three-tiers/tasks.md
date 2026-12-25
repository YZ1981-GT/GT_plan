# 合并附注汇总三档规则 — 任务

## Task Dependency Graph

Wave 1: 1（纯函数模块）
Wave 2: 2, 3（求和链路接入 + 载荷/前端展示）
Wave 3: 4（前端设置弹层）、5（确认回报）
Wave 4: 6（回归 + 实测）
Wave 5: 7, 9（复盘①归并列建议收编 + 复盘③校验口径反转，文件不相交可并行）
Wave 6: 8, 10（复盘②溯源消费 + 复盘④降级告警）
Wave 7: 11（复盘⑤⑥⑦文档收口 + 变异补做）
Wave 8: 12（全家族回归 + 浏览器复测）

- [x] 1. 后端纯函数模块 `consol_note_agg_rules.py`：`classify_table_kind`（骨架=固定/来源多出=浮动/混合）、`resolve_scope`（direct/all/picked → node_key 集合，差额节点不进）、`suggest_merge_column`（headers 含「单位」→单位列、含「类型/性质/种类」→类型列，全无→None）+ `merge_group_key`（列值归一化，复用 `_label_key` 口径）；单测含边界（空 headers、差额节点、picked 超树）
  - _需求：R1、R3.4、R4、R8.2_
- [x] 2. 后端求和链路：`consol_note_agg_apply.py`（平汇铺开 + 按列归并行构造，溯源 `_agg_provenance`）+ `apply_detail_refresh` 加可选参 `agg_options`（范围过滤绑定、浮动行区插最后合计行前、固定行区零改动）；集成用例走真 SQLite ORM 世界夹具（仿 workbench_generate 测试）：固定表回归不变 / 混合表两区共存 / flatten 金额照抄带企业标识 / by_column 每组一行合计且合计重算 / 单行组也成行 / 范围过滤生效 / 幂等重算；变异打红
  - _需求：R2、R3、R5、R8.1~R8.4_
- [x] 3. 载荷与持久化：`load_workbench` targets 加 `agg_kind`；`WbDraftPayload.agg_options` 前后端类型；confirm 把 agg_options 落 `ConsolNoteMappingRule`（JSONB 键）；草稿保存/加载回带；缺省=现状行为回归用例
  - _需求：R1.2、R6_
- [x] 4. 前端汇总设置：`WorkbenchAggSettings.vue`（范围三选 + 企业勾选树 + 归并方式单选/列下拉带「自动识别」标注）+ 目标表节点档位徽标（固定/浮动/混合）+ 外壳接线；挂载与交互测试
  - _需求：R7.1、R7.2_
- [x] 5. 确认回报：confirm 返回 `agg_report`（每表范围 N 家/平汇 X 行/归并 Y 组，中文），外壳展示；错误码中文提示（MERGE_COLUMN_NOT_FOUND / NODE_NOT_IN_TREE / 0 来源跳过）
  - _需求：R7.3、R7.4_
- [x] 6. 回归与实测：后端 consol_note 全家族 pytest + 前端 workbench vitest + vue-tsc scoped；浏览器实测（127.0.0.1，【测试】公式同步集团 或真库合并项目选一个科目）：混合表平汇→按单位归并→范围改直接下属→确认并汇总回报，控制台 0 error
  - _需求：全部_
  - 验收聚合摘要（2026-12-17 任务 11 补，不逐条展开）：后端 consol_note 全家族 pytest 绿（agg_rules / agg_apply / confirm_report / payload_persistence / source_trace 五文件为该批核心选集）；前端 workbench vitest 绿（WorkbenchAggSettings 挂载交互 + 外壳确认回报 + 接线断言）；vue-tsc scoped 新增 0；浏览器 127.0.0.1 实测混合表「平汇→按单位归并→范围改直接下属→确认并汇总」全链路回报明细出现、档位徽标/告警条正常、控制台 0 error（原始记录见 2026-12-15 会话 tasks 备注与复盘①~④条目）。

## 复盘补齐批次（2026-12-15，缺口①~⑧逐项对应，先 7~10 后 11~12）

- [x] 7. 复盘①归并列建议收编单一来源：load_workbench 每表 target 增 suggested_merge_columns（后端 suggest_merge_column 现算，消灭幽灵函数）；前端 WorkbenchAggSettings.vue 删除 TS 重实现的启发式、改用载荷值（无值回退现有提示文案）；后端单测 + 前端 spec 同步（含「后端改了规则前端自动跟随」的接线断言）
  - _需求：R3.4、R7.2_
- [x] 8. 复盘②浮动行区溯源消费：gg_report（或 confirm 回报条目）带上归并/平汇明细——by_column 每组列 merged_from（企业+来源行名，中文），平汇态逐行企业标识可见；外壳在确认回报里展示（如「按『单位名称』归并 5 组：A公司 2 行、B公司 3 行…」按行数上限截断）；_agg_provenance 不再只写不读；单测 + 外壳 spec
  - _需求：R5.2、R7.3_
- [x] 9. 复盘③merge_column_found 校验口径反转：header 文本为主权威、index 仅辅助——模板表头变更后 index 仍合法但列文本对不上 ⇒ 422 MERGE_COLUMN_NOT_FOUND（不再静默按错列归并）；边界：headers 空表不拦维持、空列名/重名列有明确判定；测试覆盖「index 合法但文本不符 ⇒ 拦」
  - _需求：R3.3、design §7_
- [x] 10. 复盘④gg_kind 降级告警：来源行并集非空但章节键匹配 0 行 ⇒ _agg_kinds 不再静默缺省 fixed，targets 带降级标记（如 gg_kind_degraded: true），外壳徽标或提示条给中文告警「来源行与章节未对上，档位可能不准」；单测（造章节不匹配场景）+ 外壳 spec
  - _需求：R1.2、R7.1_
- [x] 11. 复盘⑤⑥⑦文档收口 + 变异：design.md 决策表同步实际实现（D8 改为「独立可空列 + V288，mappings 是 list 放不下同级键」；agg_report 落点改为 applied[] 逐表条目）；tasks 任务 6 验收记录补聚合摘要、实测报告关键结论沉淀进本 spec 目录（evidence/，不依赖 tmp_*）；对 consol_note_agg_apply.py 与 consol_note_agg_rules.py 核心分支补内存变异并记录（金额求和错、组序不稳、合计重算跳过、校验反转、降级告警失效各自打红）
  - _需求：全部（流程收口）_
  - ✅ 2026-12-17 收口（编排会话实施）：①design 修正核对——D8（L120 实施修正：mappings 是 list 放不下同级键 ⇒ ConsolNoteMappingRule 独立可空 JSONB 列 agg_options + V288）与 agg_report 落点（L96~98：confirm 返回 applied[] 逐表条目 {section_id,title,status,agg_report,applied_entity_count}）**已在 design 正文且与实现一致**（V288__consol_note_rule_agg_options.sql + R288 回滚 + 模型列 consol_note_mapping_models.agg_options；后端 consol_note_mapping_workbench.py L244 confirmed 条目带 agg_report_line；前端 ConsolNoteMappingWorkbench.vue L695 消费 entries.map(a=>a.agg_report||a.message)）——无需再改。②任务 6 验收聚合摘要已补（上方）。③evidence/ 沉淀——本目录新建 evidence/consol_note_agg_rules_three_tiers/consol_note_agg_rules_three_tiers_evidence.md（关键结论从 2026-12-15 会话备注与复盘条目归档，不依赖 tmp_*）。④五组内存变异全打红（测试选集 backend/tests，隔离运行，sha256 前后一致证明磁盘未改）：金额求和错(+1)→test_consol_note_agg_apply RED；组序不稳(reversed)→test_merge_group_order_is_first_appearance RED；合计重算跳过(首项不累加)→test_merge_sums_all_group_members RED；校验反转(文本不符也认 merge_column_found 恒 True)→RED；降级告警失效(agg_kind_degraded 恒 False)→test_consol_note_agg_payload_persistence RED。变异输出 _agg_mut_result.txt / _agg_mut_result2.txt（tmp_formula_center_rollout/，一次性）。
- [x] 12. 全家族回归 + 浏览器复测：consol_note 后端全家族 pytest + 前端 workbench vitest + 浏览器 127.0.0.1 复测（徽标/告警条/确认回报明细出现、控制台 0 error）；产出最终验收摘要写入 tasks
  - _需求：全部_
  - ✅ 后端全家族回归（2026-12-17，隔离库）：`-k "consol_note_agg or consol_note_workbench or consol_note_mapping or consol_note_source_trace"` **245 passed / 2 skipped**（`--ignore=tests/services/test_attachment_content_extractor.py`，该文件收集错误属并发会话域与本 spec 无关）。
  - ✅ 前端 workbench vitest（2026-12-17，npm install 补齐 node_modules 残缺后）：5 文件 **68 passed**（WorkbenchAggSettings + ConsolNoteMappingWorkbench 外壳含确认回报/拦截/接线断言）。
  - ⚠️ 浏览器复测部分达成（2026-12-17，无头 Playwright 只读，真库合并项目重庆医药 76fecd78）：合并页附注 tab「🔄 重新汇总附注」入口 + 档位徽标文案（固定/浮动/混合）检出 ✓、三轮复测控制台 0 error / 0 4xx ✓、截图 `tmp_formula_center_rollout/shots/agg_task12_*.png`。
  - 未达成项及原因（外部条件，非缺陷）：①「确认并汇总」回报明细 = 写操作（改 mappings/agg_options 落库），本会话只读约束不执行；工作台面板入口按钮在 `noteSourceMode === 'mixed'` 分支渲染，该项目为 formula 模式 + 0 分录空集团（无 floatable 来源行）⇒ 面板前提不成立；②告警条 = 依赖 agg_kind_degraded 场景（章节键不匹配），该项目无浮动来源行不会触发；③【测试】安徽 64a7549f 为单体测试项目打开合并页恒 422（非合并项目，预期）。替代证据：确认回报链路（agg_report 落 applied[] 逐表条目 + 前端 entries.map(a=>a.agg_report||a.message) 消费）由前端 spec 68 例覆盖（315 行「逐表回报中文汇总口径摘要」用例）；agg_kind_degraded 由 payload_persistence 后端用例 + 降级告警变异打红覆盖。
  - 结论：任务 12 标 `[ ]*`（代码与自动化验证全绿；「确认并汇总」浏览器端到端写路径待授权后有 floatable 来源行的合并项目再补测）。
  - ✅ 2026-12-24 写路径补测收口（用户授权写真实集团重庆医药 76fecd78；无头 Playwright 脚本，证据 `tmp_agg_task12/e2e_result.json` + 截图）：
    - **复测暴露并修复读取层真缺陷**：确认并汇总 400「13 处未通过校验」，其中 7 处是五-5-2「金额列与合并表一列都没对上」。根因 = 工作台确认先写表对应、同事务内重读来源时走 forced 选表，旧实现只保留被选中的那张表（`table_data = {"_tables": [tables[index]]}`），丢掉了「（续：期初数）」列续表 ⇒ 单体主表没有期间信息，金额列全对不上 ⇒ unreadable。自动认表会合并续表所以页面上看着正常，只在确认时暴露。修法（`consol_note_standalone_reader.py`）：forced 分支保留完整表格列表，只把主表钉成工作台确认的那张（`forced_primary` → `_unit` 合并其列续表）；且必须无条件钉住，不能只在自动认表失败时才钉（首版这样写过，测试世界 B 公司同名错表被自动认表选中，4 例回归打红）。
    - 新测试 `test_consol_note_forced_table.py` +2 例（主表+列续表 forced 读取六列；自动认表按结构选中另一张时 forced 仍生效），变异 2/2 打红（M1 旧实现只读单表 / M2 只在认表失败时钉主表），sha256 还原一致。
    - 回归：干净 HEAD worktree + 本修复，consol_note 相关选集 **412 passed / 2 failed**，2 例 `test_consol_note_pull_e2e`（受限货币资金第二张表、上市集团读国企子企业）在干净 HEAD 上同样红 ⇒ 预存。主工作区另有 10 例 `test_consol_note_agg_apply_integration` 红，换回 HEAD 版读取层仍红、干净 HEAD 全绿 ⇒ 来自并发会话未提交的 `consol_note_writers` / `consol_note_subtree_reaggregate` 改动，非本修复。
    - 浏览器写路径：未处理行 4 → 0 逐个忽略；确认并汇总后剩 6 处「该合并表未绑定明细模板」（五-5-4/6/7/8/10/11，真实数据缺口）。解除这 7 张未绑模板表（含五-5-5）的 36 条自动预设表对应后再确认 ⇒ **200**，五-5-1/2/3/9 四表 applied 各 7 家企业，逐表中文回报出现在汇总通知里，控制台 0 error。落库：五-5-1 规则 v4→v5（agg_options all+flatten 沿用）、五-5-9 v1→v2（by_column「应收账款性质」沿用）、五-5-2/五-5-3 新建 v1。独立复算五-5-2「按单项计提坏账准备」合并节点期末 3,791,113,726.86、期初 3,195,464,954.75 = 7 家企业单体之和（期初列来自续表，修复前取不到）。
    - 发现未修（属 `consol-note-mapping-workbench` 范围）：未绑定明细模板的合并表被工作台自动预设了表对应，确认时整批拦住，已就绪的表也无法确认；用户须手动逐条解除。建议确认时跳过未绑模板表并在回报里列出，或预设阶段不给未绑模板表建对应。
    - ✅ 同日已修（用户要求）：行对应预设（`row_presets`）与前端未处理行计数本来就跳过未绑模板表，只有后端确认把它当硬错误，三处口径不一致。`confirm_workbench` 改为：未绑模板且**没有行处理**的表跳过、只保存表对应，回报 `skipped[]`（表名 + 原因），不进汇总；用户对这类表做过浮动 / 忽略的仍报错（原因写明处理行数与「按来源生成行」出路），避免悄悄丢掉用户意图。前端确认提示降为警告并在汇总通知里逐张列出跳过的表。测试：后端 +2 例（跳过并保存表对应 / 有行处理仍拦截），变异 2/2 打红（一律报错 / 一律跳过）；前端 +1 例，变异打红。回归选集 414 passed，余 2 例 `pull_e2e` 预存；workbench vitest 69 passed。真实集团复测：**不手动解除任何表对应**直接确认并汇总 ⇒ 200，五-5-1/2/3/9 汇总成功，6 张未绑模板表逐张列在通知里，控制台 0 error；64 条表对应全部保存，规则只建在 4 张已绑模板表上（五-5-1 v6 / 五-5-2 v2 / 五-5-3 v2 / 五-5-9 v3）。顺带：前端 `node_modules` 缺 `@csstools/css-calc`（jsdom 依赖，锁文件里有），vitest 收集期全报错，已按锁文件 `npm install` 补齐，`package.json` / 锁文件无变化。

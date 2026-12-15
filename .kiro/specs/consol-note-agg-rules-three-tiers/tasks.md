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

## 复盘补齐批次（2026-12-15，缺口①~⑧逐项对应，先 7~10 后 11~12）

- [x] 7. 复盘①归并列建议收编单一来源：load_workbench 每表 target 增 suggested_merge_columns（后端 suggest_merge_column 现算，消灭幽灵函数）；前端 WorkbenchAggSettings.vue 删除 TS 重实现的启发式、改用载荷值（无值回退现有提示文案）；后端单测 + 前端 spec 同步（含「后端改了规则前端自动跟随」的接线断言）
  - _需求：R3.4、R7.2_
- [x] 8. 复盘②浮动行区溯源消费：gg_report（或 confirm 回报条目）带上归并/平汇明细——by_column 每组列 merged_from（企业+来源行名，中文），平汇态逐行企业标识可见；外壳在确认回报里展示（如「按『单位名称』归并 5 组：A公司 2 行、B公司 3 行…」按行数上限截断）；_agg_provenance 不再只写不读；单测 + 外壳 spec
  - _需求：R5.2、R7.3_
- [x] 9. 复盘③merge_column_found 校验口径反转：header 文本为主权威、index 仅辅助——模板表头变更后 index 仍合法但列文本对不上 ⇒ 422 MERGE_COLUMN_NOT_FOUND（不再静默按错列归并）；边界：headers 空表不拦维持、空列名/重名列有明确判定；测试覆盖「index 合法但文本不符 ⇒ 拦」
  - _需求：R3.3、design §7_
- [x] 10. 复盘④gg_kind 降级告警：来源行并集非空但章节键匹配 0 行 ⇒ _agg_kinds 不再静默缺省 fixed，targets 带降级标记（如 gg_kind_degraded: true），外壳徽标或提示条给中文告警「来源行与章节未对上，档位可能不准」；单测（造章节不匹配场景）+ 外壳 spec
  - _需求：R1.2、R7.1_
- [ ] 11. 复盘⑤⑥⑦文档收口 + 变异：design.md 决策表同步实际实现（D8 改为「独立可空列 + V288，mappings 是 list 放不下同级键」；agg_report 落点改为 applied[] 逐表条目）；tasks 任务 6 验收记录补聚合摘要、实测报告关键结论沉淀进本 spec 目录（evidence/，不依赖 tmp_*）；对 consol_note_agg_apply.py 与 consol_note_agg_rules.py 核心分支补内存变异并记录（金额求和错、组序不稳、合计重算跳过、校验反转、降级告警失效各自打红）
  - _需求：全部（流程收口）_
- [ ] 12. 全家族回归 + 浏览器复测：consol_note 后端全家族 pytest + 前端 workbench vitest + 浏览器 127.0.0.1 复测（徽标/告警条/确认回报明细出现、控制台 0 error）；产出最终验收摘要写入 tasks
  - _需求：全部_

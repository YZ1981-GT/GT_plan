# 合并附注汇总三档规则 — 任务

## Task Dependency Graph

Wave 1: 1（纯函数模块）
Wave 2: 2, 3（求和链路接入 + 载荷/前端展示）
Wave 3: 4（前端设置弹层）、5（确认回报）
Wave 4: 6（回归 + 实测）

- [x] 1. 后端纯函数模块 `consol_note_agg_rules.py`：`classify_table_kind`（骨架=固定/来源多出=浮动/混合）、`resolve_scope`（direct/all/picked → node_key 集合，差额节点不进）、`suggest_merge_column`（headers 含「单位」→单位列、含「类型/性质/种类」→类型列，全无→None）+ `merge_group_key`（列值归一化，复用 `_label_key` 口径）；单测含边界（空 headers、差额节点、picked 超树）
  - _需求：R1、R3.4、R4、R8.2_
- [x] 2. 后端求和链路：`consol_note_agg_apply.py`（平汇铺开 + 按列归并行构造，溯源 `_agg_provenance`）+ `apply_detail_refresh` 加可选参 `agg_options`（范围过滤绑定、浮动行区插最后合计行前、固定行区零改动）；集成用例走真 SQLite ORM 世界夹具（仿 workbench_generate 测试）：固定表回归不变 / 混合表两区共存 / flatten 金额照抄带企业标识 / by_column 每组一行合计且合计重算 / 单行组也成行 / 范围过滤生效 / 幂等重算；变异打红
  - _需求：R2、R3、R5、R8.1~R8.4_
- [x] 3. 载荷与持久化：`load_workbench` targets 加 `agg_kind`；`WbDraftPayload.agg_options` 前后端类型；confirm 把 agg_options 落 `ConsolNoteMappingRule`（JSONB 键）；草稿保存/加载回带；缺省=现状行为回归用例
  - _需求：R1.2、R6_
- [-] 4. 前端汇总设置：`WorkbenchAggSettings.vue`（范围三选 + 企业勾选树 + 归并方式单选/列下拉带「自动识别」标注）+ 目标表节点档位徽标（固定/浮动/混合）+ 外壳接线；挂载与交互测试
  - _需求：R7.1、R7.2_
- [~] 5. 确认回报：confirm 返回 `agg_report`（每表范围 N 家/平汇 X 行/归并 Y 组，中文），外壳展示；错误码中文提示（MERGE_COLUMN_NOT_FOUND / NODE_NOT_IN_TREE / 0 来源跳过）
  - _需求：R7.3、R7.4_
- [~] 6. 回归与实测：后端 consol_note 全家族 pytest + 前端 workbench vitest + vue-tsc scoped；浏览器实测（127.0.0.1，【测试】公式同步集团 或真库合并项目选一个科目）：混合表平汇→按单位归并→范围改直接下属→确认并汇总回报，控制台 0 error
  - _需求：全部_
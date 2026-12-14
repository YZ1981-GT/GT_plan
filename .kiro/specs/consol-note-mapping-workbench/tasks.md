# 合并附注明细映射工作台 — 任务

- [x] 1. 迁移与模型：`consol_note_table_mapping` / `consol_note_workbench_draft` / `consol_note_mapping_template`（V+R 配对，取号按实施时现扫）；ORM `Mapped[]` 三层一致
  - V287 / R287（磁盘与共享库最高均为 V286）；ORM `models/consol_note_workbench_models.py`；共享库回滚事务内执行 V287 两遍 + R287 通过；迁移守卫 57 例过
  - _需求：R2.5、R5、R7_
- [x] 2. 工作台来源读取 `consol_note_workbench_source.py`：科目下全部单体表（含分组、本期金额）+ 合并表与模板行；读不到来源的企业带原因
  - 单测 12 例；共享库只读探针（重庆医药集团合并项目「应收账款」）：11 张合并表均未绑定模板、7 家企业 4 家未生成 / 3 家待刷新 ⇒ 真库目前无可用来源，浏览器实测需先刷新子企业附注或造测试数据
  - _需求：R1.2、R1.3、R1.5_
- [x] 3. 表对应预设 `consol_note_table_presets.py` + 行对应预设接入（按表对应逐对喂 `suggest_template_rows`）；单测覆盖各匹配方式与内容辅助
  - 表级 confirmed / template / static_map（含跨口径）/ name_exact 可自动确认，title_path / title_similar 只作建议且一张单体表只建议给最像的合并表；行级模板命中优先、目标 id 不在当前模板时按行名回落、`normalize_merge` 按（企业, 合并表, 目标行）推导合并映射；单测 9 例
  - 2026-12-14 深夜用户反馈「逐表匹配不遗漏」收口：①无预设命中的单体表产出 `match_type=unmatched` 条目（consol_section_id 空、auto=False、带中文 reason），不静默缺席；②映射文件 continuation 目标先配（`_continuation_match`，匹配前剥「（续：…）/续表」后缀，只是建议不自动确认），避免续表被主表 fuzzy 抢走；③fuzzy 仍全局贪心一对一（逐来源表排序实测会让泛名表抢走合并表，见代码注释）；④统计排除 unmatched（`workbench_stats` real 过滤 + `table_unmatched` 计数）；⑤确认 / 导入校验丢弃 unmatched 条目；⑥前端 unmatched 只驱动左栏「未匹配」徽标与顶栏计数，不进草稿（load 过滤）、不产连线（buildLinks 过滤）、草稿建立对应后徽标消失
  - 前端表身份改（表名归一化键, 列结构签名）：「货币资金」与「受限」列结构相同也各自成表（用户 2026-12-14 第三反馈）；树形 spec 补同列名异表用例、外壳 spec 补未匹配徽标用例（含 reopen 后草稿取代旧预设徽标消失）
  - 验证：后端工作台 5 文件 41 passed（table_presets 13 + source 7 + service + excel + linkage-gaps 6）；前端 workbench vitest 26 passed
  - _需求：R3、R1.4_
- [x] 4. 读取层强制选表：`read_source_table(forced_table=…)`、`scan_all_entities` 查已确认表对应、表已不存在 ⇒ stale；回归既有拉数 / 重新汇总测试
  - `load_source_tables(consol_project_id=…)` 经 `confirmed_table_choices` 取表对应（保存点隔离，V287 未落库时退回自动认表）；四个调用方（scan / apply / 重新汇总预取 / 前 N 名）都传合并项目 id；表身份键 `table_identity_keys` 工作台与读取层同源；单测 6 例；18 个读取相关测试文件 275 过，唯一失败为基线已红的迁移回滚用例（需真 PG）
  - _需求：R7_
- [x] 5. 工作台服务与路由：载荷组装、草稿 CAS、确认（表对应写库 + 逐合并表 `confirm_mappings`，失败整体回滚）、可选汇总；`router_registry` 登记；端点鉴权表驱动测试
  - `consol_note_workbench_service.py`（load / suggest_rows / save_draft / confirm）+ 路由 `consol_note_mapping_workbench.py`（另加 `POST …/row-presets`：改表对应后重算行建议）；确认时行选择器按读取层现读行重定位（折叠进合计的行不进规则），同结构企业行对应须一致；端到端 4 例（B 自动认表选错数表 → 工作台改选 → 汇总取到 15 / 27 而非 999）；权限世界真发鉴权 5 身份 × 5 端点 + 模板端点登录 3 例
  - _需求：R1.4、R2.5、R7.1_
- [x] 6. 规则模板服务与路由：保存（personal / team）、可见性、修改删除权限、套用生成差异；可见性表驱动测试（含成员在另一合并项目引用）
  - 服务 `consol_note_workbench_template_service.py`、路由 `/api/consol-note-workbench-templates`（**不用** `consol-note-mapping-templates` / `consol_note_mapping_template_service`：V202 退役守卫 `test_consol_note_v202_retired` 禁用这两个名字）；引用走工作台 GET / row-presets 的 `template_id`；成员判定复用公式模板 `Viewer`（`project_users`）；单测 8 例
  - _需求：R5_
- [x] 7. Excel 导出（空 / 半成品，带下拉与说明页）与导入（解析、校验、差异预览）；往返测试
  - `consol_note_workbench_excel.py`：说明 / 表对应 / 行对应 + 隐藏选项清单，技术列（企业节点 / 表名键 / 分组键）隐藏，不含金额（导出面登记 `template` 分类）；导入逐行中文原因、未处理行提示、相对当前工作台的表 / 行差异；单测 5 例（半成品原样导入 0 差异）+ 导出 / 导入鉴权
  - _需求：R6_
- [x] 8. 前端外壳与两栏树：`ConsolNoteMappingWorkbench.vue`、`WorkbenchPane.vue`、`consolNoteWorkbenchApi.ts`；合并附注页科目入口；组件挂载测试
  - 外壳挂载测试 `__tests__/ConsolNoteMappingWorkbench.spec.ts` 11 例全过（打开载入 / 统计 / 不可用企业横幅 / 顶底栏工具 / 表拖拽建表对应 + 行拖表头分流提示 / 未处理行拦截 / 确认成功链路 / 导出 downloadFile / 导入预览放进草稿 / 模板弹窗 / 关闭二次确认）；2026-12-14 用户拍板改版已实施：左栏第一层 = 科目（章节标题行，跨企业同科目按列结构归并，列结构不同才分表、行带企业标识 chip），右栏第一层 = 合并附注章节标题行；表头行（kind=header）在表内可见；`workbenchTree.ts` 重写 + `WorkbenchPane.vue` / `useWorkbenchKeyboard.ts` / 外壳 open() 适配；workbench 全目录 vitest 23 passed、vue-tsc scoped workbench 0 错
  - 2026-12-14 晚二次返工（用户反馈「标题行建树形，但根本没有」）：科目与表之间补**各级标题行节点**——后端 `_source_tables` 对多表章节在每张表前产出 `_kind=heading` 条目（表名即编号标题，与 Word 导出表前 H4 同口径），sections 载荷新增 `items`（heading/table 有序序列）、`tables` 仍只含表条目（确认 / 校验 / 预设 / 导出口径不变）；前端 `workbenchTree.ts` 加 `heading` 节点（不可选、可折叠，表按出现顺序挂到对应标题下，老载荷无 items 回退 tables），面板 caret / 点击折叠 / 键盘 ↑↓←→ / 默认展开均含 heading；验证：后端工作台 7 文件 83 passed（source 测试补 heading/items/单表不插标题 3 处断言）、workbench vitest 24 passed（新增 items 标题树用例：节点序 / 祖先 / 折叠隐藏 / anchor 键不变）、vue-tsc scoped 无新增错
  - _需求：R1_
- [x] 9. 前端对应操作：`useWorkbenchDraft.ts`（拖拽、多选合并映射、跨表拦截、撤销、草稿保存与 CAS 冲突）、`useWorkbenchKeyboard.ts`；单测
  - `workbenchModel.spec.ts` 6 例（合并映射归一 / 跨表拦截 CrossTableError / 撤销栈等纯数据层）+ 外壳 spec 的 CAS 冲突中文提示、拖拽分流、键盘 `workbenchKeyboardTree.spec.ts` 5 例（科目 → 表 → 分组 → 行导航 / Tab 切栏 / Ctrl+Z / 空格选中 / Enter 对应 / Delete / I / 输入框不拦截）
  - _需求：R2_
- [x] 10. 连线与双向定位：`WorkbenchLinks.vue`、`useWorkbenchFocus.ts`；可视裁剪、专用高亮色；单测
  - 外壳 spec「行对应到目标行后可双向定位高亮」：dragstart→drop 建对应后点右栏目标行 ⇒ 左栏对端 `.gt-wb-node--paired` 专用高亮 + `svg.gt-wb-links` 连线在 DOM；连线 anchor 走 `data-wb-key`（科目改版后 sourceTableId / sourceRowId / targetTableId / targetRowId 键口径不变）
  - _需求：R4_
- [x] 11. 前端模板与导入导出：`WorkbenchTemplateDialog.vue`、`WorkbenchImportPreview.vue`、导出下载；单测
  - 外壳 spec：「引用模板弹窗打开并列出模板」（异步列表 + api.get 断言）、「导入文件 → 预览弹窗显示差异 → 放进草稿」（invalid 中文原因 / 表行差异计数 / adoptImport 成功提示）、「导出空模板走 downloadFile」（api 封装层，el-dropdown jsdom 不展开菜单）
  - _需求：R5、R6_
- [~] 12. 浏览器实测（127.0.0.1 与内网地址）：【测试】公式同步集团有限公司_2025 选一个科目走完拖拽 / 键盘 / 连线 / 双向定位 / 导出导入 / 模板保存与跨项目引用，控制台 0 error；vue-tsc 与相关 vitest、pytest 全过
  - 2026-12-14 深夜已实测（内网 192.168.20.60:3030，重庆医药集团 76fecd78 · 应收账款）：标题树形 heading 节点 11 个在位、「货币资金/受限制」分表探针验证（五-1-1/五-1-2 各自成表）、未匹配徽标 2（（7）继续涉入 + （2）续表）、统计「表对应 9（需复核 0）/未匹配 2/未处理行 0」正确、点右栏目标行 ⇒ 左栏 paired 高亮 + `svg.gt-wb-links` 12 条连线、键盘 Tab 切栏生效（合成事件验证）、控制台 0 error/warn
  - 🔴 未逐一实测（如实记录）：拖拽建表/行对应、导出导入、模板保存与跨项目引用、127.0.0.1 复测、pytest/vitest 最终回归复跑（前棒已全绿：后端 41 passed + 前端 26 passed）
  - 2026-12-15 补测（127.0.0.1:3030，同项目应收账款）：右栏未绑定表「点我按来源生成行」入口在位、生成对话框打开即预览（五-5-2 骨架 8 行、同构提示）、采用生成成功（提示 + 右栏重载出模板行）、控制台 0 error/warn；详见任务 13 实施记录
  - _需求：R1~R7_
- [~] 13. 🔴 右侧目标表行动态生成（用户 2026-12-14 深夜新需求，实施前须先与用户过方案）：右栏合并表不再卡「未绑定明细模板」，**两档规则**——
  - **档 ①（合并模板有该表骨架 / 已绑定明细模板版本）**：兼容模板模式，按模板行生成右栏行（现状 `suggest_detail_rows` 骨架 + 来源并集路径，即「⚡ 自动映射」同款）；
  - **档 ②（合并模板没有该表 / 未绑定且模板骨架缺该表）**：按左栏同科目同标题来源表动态生成目标行——各企业来源同构（列结构 + 行内容一致，如账龄表）⇒ 自动生成（未来汇总同名行对下属企业求和）；异构（三年段/五年段/自定义账龄段）⇒ 先让用户确认选哪种目标表结构，确认后再行匹配
  - 详细现状分析、候选方案与决策点见 `tmp_workbench/HANDOFF2.md`「右侧动态行」节
  - **四决策点用户已拍板（2026-12-14 深夜）**：
    1. **同构判定口径**：结构组仅一个（`group_entities_by_structure` 全部来源同 hash）= 同构，可自动建模板；**列结构以目前目标（合并）模板的列结构为准**——来源列结构与合并模板列不一致不构成「异构」（异构只看结构组数）；合并模板没有该表（档②）时列结构以来源列为准（无模板可对齐）
    2. **多结构组默认选项**：默认选「家数最多」的组（家数相同取第一组，按企业树先序稳定排序）；用户仍可改选其他组
    3. **命名与归属**：仿「（自动映射）」命名——模板名 `{section_id}（自动映射）`，change_note 标明由工作台生成，created_by = 操作人（与 `consol_note_auto_mapping._bound_version` 同款）
    4. **同构生成前预览确认**：要——同构时也展示生成结果预览（非阻断：预览即接口返回，不二次弹确认框；用户看一眼行清单后点「采用」才落库绑定）
  - _需求：R1.4、R2、R3、R1.6（新增）_
  - **实施记录（2026-12-14 深夜~12-15 凌晨，未提交）**：后端 `consol_note_workbench_generate.py`（preview/apply 两态、结构组判定 `group_entities_by_structure`、topn/无来源跳过回报中文原因、同操作人已有模板追加版本而非新建、已绑定 409 ALREADY_BOUND）+ 路由 `POST /consol-note-workbench/generate-target`（edit 级 + 合并锁 + 路由统一 commit）；四决策点全部按拍板实现（同构=单组、默认家数最多、命名 `{section_id}（自动映射）`、同构也先预览非阻断）。前端：树节点 `templateBound`（未绑定表可点、提示「未绑定明细模板，点我按来源生成行」）+ `WorkbenchGenerateDialog.vue`（打开即拉预览、多结构组单选默认组、采用生成）+ 外壳接线（生成成功重载、有草稿改动先确认）。验证：后端生成服务测试 6 例 + 工作台全家 8 文件 93 passed + 鉴权表驱动 43 passed（补 generate-target 行）；前端 workbench vitest 28 passed（外壳 spec 补 2 例生成流程：预览→采用→重载 / 已绑定不触发）
  - 🔴 余量（如实记录）：~~vue-tsc scoped 未跑~~ ✅ 2026-12-15 已跑（`tsconfig._wb_a.json` 全量，workbench / consolNoteWorkbenchApi 相关 0 错，筛出的 3 条 RoleWorkbenchShell / WorkpaperWorkbenchView 均为平台基线红）；~~任务 12 浏览器实测未含本功能~~ ✅ 2026-12-15 已端到端实测（127.0.0.1:3030 · 应收账款五-5-2：未绑定表可点「按来源生成行」→ 生成对话框预览 8 行（档①骨架+同构提示）→ 采用生成 → 提示 + 右栏重载出模板行 → 共享库 `consol_note_template_binding` 实查五-5-2 绑定「明细对应工作台按来源生成」8 行 created_by=admin、既有五-5-1 绑定未动 → 控制台 0 error/warn）；「平汇/按企业/按类型/三档汇总范围」等汇总侧规则拆到新 spec `consol-note-agg-rules-three-tiers`（本 spec 只负责「生成行 + 建立对应」，不负责「怎么汇总」）
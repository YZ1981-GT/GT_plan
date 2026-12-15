# 合并附注明细映射工作台 — 设计

## 1. 现状（2026-12-14 grep 确认）

| 环节 | 代码 | 现状 |
|---|---|---|
| 合并表 ↔ 单体表 | `consol_note_section_mapping.json`（国企 251 条，每条 = 一张合并表；48 个单体章节对多张合并表）+ `consol_note_standalone_reader.choose_unit`（name / structure / single_table / transposed） | 纯自动，无项目级覆盖；认不到 ⇒ 该企业 `status` 非 found，汇总跳过 |
| 行映射 UI | `ConsolNoteMappingDialog.vue`（一张合并表一个弹窗，el-table + el-select） | 无拖拽 / 键盘 / 连线 / 双向定位 |
| 规则 | V186 五表：模板 / 模板版本 / 项目绑定 / 规则（项目 + 合并表 + 模板版本 + 来源结构指纹，`mappings` JSONB）/ 企业绑定 | 规则只在本项目生效；`_validate_source_coverage` 闭合校验可复用 |
| 预设 | `consol_note_detail_suggest._suggest_template_rows_for_group` 10 级 | 只看行名与表内分组 |
| 模板可见性 | 明细模板 `visibility` 存了但 `api_list_templates` 不过滤 | 本 spec 的规则模板不沿用它 |
| 共享口径参照 | `formula_settings/template_access.Viewer`（personal / team / group / firm，按 `ProjectUser` 成员与集团根判定） | 复用 `Viewer.load` 取成员项目 |
| 退役教训 | V202 规则模板库：前端 0 调用方、端点只校验登录 ⇒ V253 删除 | 每个端点必须有前端调用方 + 项目鉴权 |
| Excel | openpyxl 3.1.5 已装 | 不引新依赖 |
| 迁移 | 当前最高 V286 | 实施时按 `max(磁盘, 共享库已应用) + 1` 取号 |

## 2. 数据模型（新迁移 V0XX + R0XX，CREATE 均 IF NOT EXISTS）

1. `consol_note_table_mapping`（表对应，项目级）：`id, project_id, year, consol_section_id, entity_node_key, entity_project_id, standalone_note_section, source_table_key`（表名归一化）`, source_table_ordinal`（同名表第几张）`, match_type, status`（draft / confirmed）`, confirmed_by, confirmed_at, is_active, created_at`。唯一键 `(project_id, year, consol_section_id, entity_node_key, source_table_key, source_table_ordinal)`（active）。一张单体表可出现在多张合并表下（一对多）。
2. `consol_note_workbench_draft`（工作台草稿）：`id, project_id, year, node_key, consol_parent, payload JSONB`（表对应 + 行对应草稿 + 撤销基线摘要）`, version`（CAS）`, updated_by, updated_at`；唯一 `(project_id, year, node_key, consol_parent)`。
3. `consol_note_mapping_template`（规则模板）：`id, name, description, template_type, consol_parent, share_scope`（personal / team）`, owner_user_id, owner_project_id, payload JSONB, version, created_by, updated_by, created_at, updated_at, is_deleted`。`payload = {table_mappings:[{standalone_section_title, source_table_key, consol_section_id}], row_mappings:[{consol_section_id, source_table_key, source_label, source_group, source_group_occurrence, target_canonical_name, target_row_id, mapping_action, ignore_reason}], template_versions:{consol_section_id: version_id}}`。行对应同时存目标行名，引用到绑定了别的模板版本的项目时按行名回落。

行对应确认后仍落现有 `consol_note_mapping_rule` + `consol_note_mapping_binding`（逐合并表调用 `confirm_mappings`），不另建规则存储，汇总链路不变。

## 3. 后端

新服务（每个 ≤ 800 行，超出抽伴生模块）：
- `consol_note_workbench_source.py`：按科目列出范围内每家企业单体章节的**全部**表（`_tables_of` 读法，含表名、表头、表内分组 `row_groups`、行、本期金额），以及合并科目下全部合并表与其绑定模板行。
- `consol_note_table_presets.py`：表对应预设（R3.1 顺序），输出 `{entity_node_key, source_table_key, source_table_ordinal, consol_section_id, match_type, confidence, reasons}`；内容辅助分 = 列表头语义键 Jaccard × 0.5 + 行名 Jaccard × 0.5，只用于在标题相似度并列或 0.6~0.85 区间时加减置信度。
- `consol_note_workbench_service.py`：组装载荷（左栏、右栏、预设、已确认、草稿、统计）、草稿 CAS 保存、确认（表对应写库 → 逐合并表按企业重算来源行 → `confirm_mappings`；任一表闭合校验失败整体回滚并返回逐企业问题）。
- `consol_note_workbench_excel.py`：导出空模板 / 半成品、导入解析与差异预览（只读，不落库）。
- `consol_note_mapping_template_service.py`：模板增删改查、可见性（personal：所有者；team：`owner_project_id ∈ Viewer.member_projects`）、套用（生成预设差异，不落库）。

读取层改动：`read_source_table(..., forced_table=(source_table_key, ordinal))`；`scan_all_entities` 先查 `consol_note_table_mapping`（confirmed、active），有就强制选该表；表已不存在 ⇒ `status="stale"`、原因「单体附注里已没有对应的表『…』」（R7.2）。

路由 `routers/consol_note_mapping_workbench.py`，在 `router_registry` 合并分组登记：

| 方法 | 路径 | 鉴权 | 前端调用方 |
|---|---|---|---|
| GET | `/api/projects/{pid}/consol-note-workbench?year&node_key&consol_parent` | 项目 readonly | 打开工作台 |
| PUT | `…/consol-note-workbench/draft` | 项目 edit | 保存草稿 |
| POST | `…/consol-note-workbench/confirm`（`apply` 可选） | 项目 edit | 确认 / 确认并汇总 |
| GET | `…/consol-note-workbench/export?kind=blank|prefilled` | 项目 readonly | 导出按钮 |
| POST | `…/consol-note-workbench/import`（multipart） | 项目 edit | 导入按钮 |
| POST | `…/consol-note-workbench/apply-template` | 项目 edit | 引用模板 |
| POST | `…/consol-note-workbench/row-presets` | 项目 readonly | 改表对应后重算行建议 |
| GET | `/api/consol-note-workbench-templates` | 登录 + 可见性过滤 | 模板列表 |
| POST | `/api/projects/{pid}/consol-note-workbench-templates` | 项目 edit | 保存为模板 |
| PATCH / DELETE | `/api/consol-note-workbench-templates/{id}` | 所有者或管理员 | 模板管理 |

（实施时改名：`consol-note-mapping-templates` 与 `consol_note_mapping_template_service` 是 V202 退役名，退役守卫禁止复用。）

鉴权级别以实施时既有合并附注明细路由（`consol_note_detail_templates.py`）为准对齐；鉴权测试除 401 外必须测「项目 edit 成员能保存」「非成员看不到 team 模板」「成员在自己另一个合并项目能引用」。

### 3.1 按来源生成目标行（任务 13，2026-12-14 追加）

新伴生服务 `consol_note_workbench_generate.py`（≤800 行），路由 `POST …/consol-note-workbench/generate-target`（edit，`check_consol_lock`）：

请求 `{year, consol_section_id, structure_hash?}`；响应两段：
- `preview=true`（或不带 hash 的探测）：返回 `mode`（`skeleton` 档① / `by_source` 档②）、`groups[]`（结构组：hash、家数、代表行清单 `[{label,row_type}]`、默认组标记）、`suggested_rows[]`（默认组口径下将生成的模板行 `[{canonical_name,aliases,row_type,frequency,entity_total}]`）、`entity_sources[]`、`topn` 跳过原因；
- `apply=true` + 选定 `structure_hash`：按该组来源行建模板版本并绑定（`create_template/add_version + bind_template_version(confirm=True)`；命名 `{section_id}（自动映射）`、created_by=操作人；已有同 section 模板则追加版本），返回生成后的 `template_version_id / template_rows`。

判定与复用（ponytail 第 2 级）：
- 结构组 = `scan_all_entities` + `group_entities_by_structure`（三年段/五年段天然按 v2 hash 分组），**同构 = 仅一个组**（用户拍板）；默认组 = 家数最多（并列取企业树先序第一组）；
- 建议行 = `suggest_detail_rows(find_table(template_type, section_id) or {}, 选定组各企业来源行)`——档①有骨架走骨架分支、档②无骨架走「按来源出现顺序、合计行放最后」分支，同一函数覆盖两档；
- 列结构以合并模板现有列为准（档②合并模板没有该表时以来源列为准），不参与同构判定；
- `section_topn_limit` 命中 ⇒ 跳过（前 N 名表按单位重排，不需行模板）；一家来源企业都没读到 ⇒ 跳过并回报原因；
- 生成后右栏行 = `_targets` 读绑定版本（现有路径），行预设由前端重新 `load` / `row-presets` 得到——确认链路（`_confirm_section`、`confirm_mapping`、apply 求和）零改动。

## 4. 前端

组件（`components/consolidation/workbench/`，单文件 ≤ 800 行）：
- `ConsolNoteMappingWorkbench.vue`：全屏弹窗外壳；顶栏统计与「引用模板 / 保存为模板 / 导出空模板 / 导出半成品 / 导入」；底栏保存、确认。
- `WorkbenchPane.vue`：左右栏共用的树（企业组 → 标题 → 表 → 分组 → 行），默认折叠到表一级；节点带 `data-wb-key` 供连线定位；HTML5 原生拖拽（不引依赖）。
- `WorkbenchLinks.vue`：两栏之间的 SVG 层；按两端节点 `getBoundingClientRect` 画三次贝塞尔线；`requestAnimationFrame` 节流，监听两栏滚动、展开折叠、`ResizeObserver`。
- `WorkbenchTemplateDialog.vue`：模板列表（仅自己 / 本项目组）、保存为模板、套用差异确认。
- `WorkbenchImportPreview.vue`：导入差异预览（新增 / 变更 / 冲突 / 无效）。

组合式函数：
- `useWorkbenchDraft.ts`：草稿状态（表对应、行对应）、撤销栈、多选、合并映射推导（多来源落同一目标 ⇒ `map_merge`）、跨表拖行拦截、保存 CAS 冲突提示。
- `useWorkbenchKeyboard.ts`：R2.2 键位；焦点在输入框内时不拦截。
- `useWorkbenchFocus.ts`：双向定位：选中一端 ⇒ 求对端节点集合 ⇒ 展开父链 ⇒ `scrollIntoView({block:'nearest'})` ⇒ 两端加 `gt-wb-paired` 类（专用高亮色，与悬停、选中三态可区分）。
- API 放 `services/consolNoteWorkbenchApi.ts`；文件下载走既有下载工具。

样式：线色用 CSS 变量（已确认 / 需复核 / 忽略三种），不在 JS 写死颜色；全部文案中文。

## 5. 预设算法要点

- 表名归一化：去编号前缀（「（1）」「1.」「一、」）、去空白与全半角差异、套全局别名库。
- 标题路径 = 单体章节标题 + 表名归一化；与合并 `consol_parent + consol_title` 比 `SequenceMatcher`，≥ 0.85 记 `title_path`，0.6~0.85 记 `title_similar` 并参考内容分。
- 表级可自动确认：`confirmed`（本项目已确认）/ `template` / `static_map` / `name_exact`；其余为建议。
- 行级沿用 `suggest_template_rows`，按表对应把「合并表 + 该企业该表的来源行」逐对喂入；引用模板的行对应作为第 0 级历史传入（`history_mappings`）。

## 6. 测试

- 后端：表对应预设单测（各匹配方式、内容辅助加减分、一对多）；读取层强制选表与「表已不存在 ⇒ stale」；确认流程闭合失败整体回滚；草稿 CAS；Excel 导出列结构与下拉、导入差异分类与无效行原因（往返：导出半成品 → 原样导入 ⇒ 0 差异）；模板可见性表驱动（所有者 / 同项目成员 / 非成员 / 成员在另一合并项目 / 管理员）；端点鉴权表驱动。
- 前端：草稿与撤销、合并映射推导、跨表拖行拦截、键盘键位、双向定位（选左 ⇒ 右侧对端高亮且展开）、连线数量与可视裁剪；挂载测试覆盖弹窗主要按钮。
- 浏览器实测：【测试】公式同步集团有限公司_2025（合并项目）选一个科目，拖拽 / 键盘 / 连线 / 双向定位 / 导出导入 / 模板保存与另一合并项目引用全链路，控制台 0 error；内网地址再测一遍拖拽与下载。

## 7. 风险与取舍

- 一个科目来源可能上万行：左栏默认折叠到表，行级节点按需渲染；连线只画可视区。
- 引用模板跨项目时目标模板版本可能不同：行对应按 `target_row_id` 找不到就按目标行名回落，仍找不到列为冲突，不静默丢。
- 表对应改变后旧规则的来源指纹会变：确认时按新选表重算来源行再闭合校验，旧绑定自然转为 stale。

# Requirements Document

D3 公式中心接入试点 · 需求

## Introduction

D3 预收账款（2203）的公式中心仍读手写静态目录 `CYCLE_SHEET_FORMULAS["D3"]`（9 张表 30 条，2026-12-14 现扫），没有当前值。本 spec 按接入指南 `docs/proposals/formula-center-subject-onboarding-guide.md` 把 D3 接入公式元数据机制，并把 D3 当作指南的第三个试用者：照指南逐步做，凡指南没写、写错或写得不够照做的地方，记入「指南勘误」，最后回改指南。

接入分两档（本 spec 写进指南）：
- **第一档 机制接入**（D2 做法）：标签迁移、生成物、科目登记、页签解析、已有值来源记录登记绑定、其余登记页面实时、守卫改用骨架、旧目录退役。
- **第二档 覆盖面**（D1 做法）：写入方补同口径记录、前端真函数对拍夹具、新增勾稽。

D3 本期：第一档全做；第二档只做后端已有同口径函数、两侧都有数的项，其余登记页面实时并写理由（逐项取舍见 design「第二档取舍」）。

条目编号 R1~R11，任务按编号引用。

## Glossary

- **Guide**：接入指南 `docs/proposals/formula-center-subject-onboarding-guide.md`。
- **Guide_Errata**：本 spec 记录的指南勘误清单（design「指南勘误」表），每条有编号 G1、G2…
- **Static_Catalog**：`backend/app/routers/wp_surfaced_d.py` 中 `CATALOG["D3"]`，经 `CYCLE_SHEET_FORMULAS` 供公式中心读取。
- **Meta_Generator**：`backend/scripts/gen/gen_formula_meta.py`。
- **D3_Meta**：生成物 `backend/data/formula_meta/d3.json`。
- **Sheet_Label_Map**：`audit-platform/frontend/src/components/workpaper/composables/d3SheetLabels.ts` 的 `D3_SHEET_LABEL_MAP`。
- **Front_Sheet_Router**：前端 `composables/useD3SheetRouting.ts` 的 `resolveD3SheetCode`。
- **Sheet_Resolver**：后端 `formula_hub/d3_formula_instance.resolve_d3_sheet_code`（Front_Sheet_Router 的移植）。
- **Subject_Registry**：`formula_hub/formula_subjects.SUBJECTS`。
- **Instance_Service**：`formula_hub/formula_instance.py`。
- **Value_Binding**：`formula_hub/d3_value_bindings.py` 中 `BINDINGS` / `CHECK_BINDINGS`。
- **Realtime_Registry**：`d3_value_bindings.REALTIME`（只在页面实时计算、写明理由的元数据 id）。
- **Value_Source_Writer**：`formula_hub/d3_value_sources.py`。
- **Value_Record**：`formula_value_provenance` 中 `wp:{wp_id}:{item}:{row}:{field}` 一条记录。
- **Parity_Guard**：`backend/tests/formula_management/test_d3_surfaced_catalog_parity.py`。
- **Parity_Skeleton**：`backend/tests/formula_management/meta_parity_skeleton.py`。
- **Parity_Fixture**：前端真函数生成的对拍夹具 `backend/tests/fixtures/formula_meta_value_parity_d3.json`。
- **Reconcile_Report**：新旧目录对账报告 `tmp_d3_formula_onboarding/d3_reconcile.md`。
- **Backend_Owned_Entry**：执行代码只在后端、前端没有声明可挂标签的元数据条目（D3-3「已审批调整带入明细」）。
- **Host_WP**：【测试】安徽（项目 64a7549f-a20a-434a-a027-5ac8d4baaf80）D3 宿主底稿，`working_paper.id` = af38d218-2038-4abd-a822-881aca1d9ad5。
- **Shared_DB**：本机共享 PG 库 `audit_platform`。
- **Isolated_DB**：测试时设置的不存在库名 `nonexistent_iso_db`。

## Requirements

### Requirement 1: 页签标签表与页签解析

**User Story:** 作为开发者，我想让 D3 的合法页签只有一个来源、前后端页签判定一致，以便标签、实例清单与页面落在同一张表上。

#### Acceptance Criteria

1. THE Sheet_Label_Map SHALL 只含挂公式的页签（D3A、D3-1~D3-7、附注上市、附注国企），键序即生成物的表顺序。
2. THE 宿主 `GtD3PrepaidAccounts.vue` 的 `KNOWN_HTML_SHEETS` SHALL 由 Sheet_Label_Map 派生，集合与改动前相同。
3. FOR ALL Sheet_Label_Map 的键，Front_Sheet_Router 对该键的默认 sheet 名 SHALL 返回该键（往返性质）。
4. THE Sheet_Resolver SHALL 按 Front_Sheet_Router 的判定顺序实现，FOR ALL 页签名 Sheet_Resolver 与 Front_Sheet_Router 返回相同结果。
5. IF 一个页签名不能归到 Sheet_Label_Map 的任何键，THEN THE Sheet_Resolver SHALL 返回与 Front_Sheet_Router 相同的非编码结果（skip / directory / D3 / 原名）。

### Requirement 2: 标签迁移与生成物

**User Story:** 作为维护公式的开发者，我想让 D3 公式文字只写在执行它的前端代码旁，以便文字与代码不再两处维护。

#### Acceptance Criteria

1. THE D3 公式文字、项目名、分类、所属表、表内顺序 SHALL 只写在 D3 前端声明正上方的 JSDoc 标签中。
2. WHERE 一条公式的执行函数在跨循环共用模块中，THE 标签 SHALL 挂在 D3 模块内的调用点上，并以 `@symbol` / `@owner` 指明共用函数与模块。
3. WHERE 一条公式是 Backend_Owned_Entry，THE 标签 SHALL 写在 D3 声明文件中，并登记其后端实现位置与理由。
4. WHEN Meta_Generator 以 `--subject D3 --write` 运行，THE Meta_Generator SHALL 生成 D3_Meta（按「表 → `@order` → id」排序、LF、无时间戳）。
5. WHEN 标签与 D3_Meta 不一致，THE Meta_Generator `--check` SHALL 返回 2 并点名新增 / 删除 / 改动的 id。
6. THE D1 / D2 生成物 SHALL 在本 spec 前后逐字节相同。

### Requirement 3: 新旧目录对账与新增条目

**User Story:** 作为审计师，我想在旧目录退役前看到新旧差异并确认，以便不丢条目、不悄悄改文字。

#### Acceptance Criteria

1. THE Reconcile_Report SHALL 按 `(row_code, sheet_codes, row_name, formula, formula_category, formula_description, formula_source)` 与全册顺序比较 Static_Catalog 与 D3_Meta 的输出，每条差异给出原因。
2. THE Reconcile_Report SHALL 单列 D3 页面上有计算但 Static_Catalog 没有条目的项（候选新增条目），每项写代码位置与口径。
3. THE Reconcile_Report SHALL 列出元数据文字与代码口径不一致的项（如阈值写法），不在迁移时改文字。
4. WHILE 用户未确认 Reconcile_Report，THE 实施 SHALL 保留 Static_Catalog，不删除、不改开关。

### Requirement 4: 科目登记、开关与旧目录退役

**User Story:** 作为平台维护者，我想让 D3 登记即接入、可一键回退，以便出问题时只影响 D3。

#### Acceptance Criteria

1. THE Subject_Registry SHALL 含 D3 一项（页签解析、共用页签、值绑定、条目前缀 `D3-`；无展开插件、无事实读取、无勾稽产出）。
2. WHEN `FORMULA_INSTANCE_SUBJECTS` 含 D3，THE `GET /api/workpapers/{wp}/formulas` SHALL 对 D3 底稿返回实例条目（id 前缀 `D3:`）。
3. WHEN `FORMULA_INSTANCE_SUBJECTS` 不含 D3，THE `GET /api/workpapers/{wp}/formulas` SHALL 对 D3 底稿返回 D3_Meta 原样条目，不读取实例。
4. WHEN 用户确认 Reconcile_Report，THE 同一批提交 SHALL 删除 Static_Catalog 的 D3 段、把 D3 加入 `FORMULA_INSTANCE_SUBJECTS` 默认值、带上 D3_Meta 与改写后的 Parity_Guard。
5. THE `wp_formula.py` SHALL 不被修改。

### Requirement 5: 第一档值绑定

**User Story:** 作为审计师，我想在公式中心看到后端已经算过的 D3 值，以便少打开页面核对。

#### Acceptance Criteria

1. WHERE 一条 D3 元数据在 Host_WP 已有同口径 Value_Record，THE Value_Binding SHALL 登记该绑定。
2. IF 一条 Value_Record 的写入方在值为 0 时不写记录，THEN THE Value_Binding SHALL 不把该字段作为固定段登记。
3. WHERE 一条 D3 元数据只有页面实现，或只有一侧取数在后端，THE Realtime_Registry SHALL 登记该 id 并写明理由。
4. THE Value_Binding、Check_Binding 与 Realtime_Registry SHALL 覆盖 D3_Meta 的全部 id 且两两不相交。

### Requirement 6: 第二档覆盖面

**User Story:** 作为审计师，我想让后端已有同口径函数的 D3 值也显示在公式中心，以便 D3-2 列合计与审定表交叉核对不必开页面看。

#### Acceptance Criteria

1. WHEN 统一刷新处理 D3 宿主底稿，THE Value_Source_Writer SHALL 写入 D3-2 明细期初审定（H）、期末余额（O）、期末审定（T）三列合计记录，算出 0 也写。
2. WHEN 统一刷新处理 D3 宿主底稿，THE Value_Source_Writer SHALL 写入审定表「按性质合计期末审定 − 按账龄合计期末审定」差额记录，算出 0 也写。
3. FOR ALL Parity_Fixture 中的输入，Value_Source_Writer 新增记录的值 SHALL 等于页面真函数对同一输入算出的值（按两位小数）。
4. FOR ALL 输入，Value_Source_Writer 改动后产出的记录 SHALL 包含改动前产出的全部记录且键与值不变。
5. THE 新增记录的来源标签与原子名 SHALL 只含中文与白名单术语。

### Requirement 7: 勾稽与告警

**User Story:** 作为平台维护者，我想让 D3 接入不改变既有运行告警，以便对外契约不变。

#### Acceptance Criteria

1. THE D3 运行告警文字（`d3_note_main.warnings`）SHALL 在本 spec 前后逐字一致。
2. THE D3 SHALL 不登记勾稽产出；页面上的逻辑审核条目 SHALL 登记 Realtime_Registry 或绑定已有值记录。

### Requirement 8: 守卫

**User Story:** 作为质控，我想让 D3 与 D1 / D2 用同一套「文字 = 代码」判据，并且后端实现的条目也受检查。

#### Acceptance Criteria

1. THE Parity_Guard SHALL 读 D3_Meta，判据全部调用 Parity_Skeleton（函数在用、owner、算式钉死与覆盖率 ≥ 0.9、页面常数、声明文件登记、表全覆盖、「无计算」可证伪、绑定完备性）。
2. THE Parity_Guard SHALL 保留 D3 既有专有判据（已删符号不复活、D3-2 期末余额以期初未审起算）。
3. WHERE 一条元数据是 Backend_Owned_Entry，THE Parity_Skeleton SHALL 校验其登记的后端模块与属性可导入，并对该条免去前端在用与 owner 判据。
4. IF 一条元数据既无 Value_Binding、也无 Check_Binding、也不在 Realtime_Registry，THEN THE Parity_Guard SHALL 失败并点名该 id。

### Requirement 9: 真库与浏览器验收

**User Story:** 作为审计师，我想在真实数据上确认 D3 公式中心显示的值与页面一致。

#### Acceptance Criteria

1. WHEN Host_WP 完成统一刷新，THE 公式中心 SHALL 对 Value_Binding 中有至少一条 Value_Record 的每个元数据 id 给出当前值、多段值或行数，且带值 id 集合与有记录 id 集合相等。
2. THE `GET /api/workpapers/{wp}/formulas` 对 Host_WP 预热 1 次后 5 次请求的中位响应时间 SHALL 低于 300 ms。
3. THE 公式中心对 D3 每张表显示的条目、值与 API 逐行一致，本机与内网地址各测一次，浏览器控制台 0 error。
4. THE D1、D2 底稿的 `GET /formulas` 输出与值来源标签 SHALL 在本 spec 前后相同（运行 id / 时间除外）。

### Requirement 10: 指南勘误与分档

**User Story:** 作为接手 D4~D7 的开发者，我想让指南反映 D3 试用中发现的问题，以便下一个科目不重踩。

#### Acceptance Criteria

1. THE Guide_Errata SHALL 记录每处指南没写、写错或不够照做的地方，每条写现象、D3 的处理与指南应改成什么。
2. WHEN 本 spec 实施完成，THE Guide SHALL 按 Guide_Errata 逐条回改，每条勘误在 Guide 中有对应改动或写明不改的理由。
3. THE Guide SHALL 写明接入两档的定义、各档必做项与验收口径，并以 D1、D2、D3 各自做到哪一档为例。
4. THE Guide 第七节 SHALL 把 D3 改为「已接入」并写明档位与数字（条数、绑定、页面实时）。

### Requirement 11: 兼容、测试与交付纪律

**User Story:** 作为平台维护者，我想让本 spec 的改动可回退、回归可证、交付走 PR。

#### Acceptance Criteria

1. THE 后端回归 SHALL 在基线 worktree 与改动后同批运行，按失败集合做差集，新增失败为 0。
2. WHEN 写 Shared_DB，THE 实施 SHALL 先备份涉及的 checklist 键（不存在的键标「原来无」）并提供还原命令；完成后按备份还原。
3. THE 变异检验 SHALL 只改内存中的源码文本，不写磁盘。
4. THE 性质测试 SHALL 使用 hypothesis `max_examples=5`、fast-check `numRuns: 5`。
5. THE 提交 SHALL 走工作分支 + PR 合入 dev1.0，推送用 `push_version.py` 打版本。
6. THE 本 spec SHALL 不新增数据库迁移。

## 范围外

| 项 | 原因 |
|---|---|
| D3 勾稽产出（试算表核对、CAS14 判定） | 页面试算表差异按「按账龄合计」核对，后端 `d3_note_main.tb_gap` 按「按性质合计」核对，口径不同；推送路径不带账龄段。见 design「第二档取舍」 |
| D3-3 / D3-4 / D3-5 / D3-6 / D3-7 检查表层值来源 | 后端无读取函数；D3 检查表层按既有决定不接 `checklist_value_sources` |
| 统一 D3 页面与后端的试算表核对口径 | 属页面计算改动，另立 spec |
| D4~D7 接入 | 各自另立 spec |

# Requirements Document

公式中心机制通用化与 D1 覆盖面 · 需求

## Introduction

D1 应收票据的公式管理已形成一套完整机制（前端 JSDoc 标签 → 元数据生成物 → 实例清单 → 值绑定 / 值组装 → 勾稽结果 → 公式中心行视图，配套守卫），但每一层都写死在 D1。其他科目仍是手写静态目录（`CYCLE_SHEET_FORMULAS`），公式文字与代码靠 parity 守卫事后核对，没有当前值。D1 自身也只有 84 条元数据中 20 个 id 登记了值或勾稽绑定，29 条逻辑审核只有 2 条有后端结果。

本 spec 有两个目标：

- **通用化**：把上述机制按「底稿编码（科目）」参数化，D1 改为第一个接入方且行为不变；D2 应收账款作为第二个接入方，静态目录退役，证明通用层可复用。D3~D7 / E1 / F1~F3 只产出接入清单，不在本 spec 接入。
- **覆盖面**：以 D1 为准，逐条元数据决定「绑定已有值 / 接入后端已有同口径计算 / 保持页面实时计算并写理由」；顺带修全循环值来源标签里的英文字段名，并处理公式中心「说明」列显示函数名的问题。

附带产出新科目接入指南。条目编号 R1~R13，任务按编号引用。

## Glossary

- **Subject**：一个接入公式元数据机制的底稿编码（如 D1、D2），即「科目」。
- **Subject_Registry**：后端按 Subject 登记各层配置（元数据路径、页签解析、展开维度、值绑定、勾稽产出）的登记处。
- **Meta_Generator**：通用元数据生成器，按 Subject 配置扫描前端 JSDoc 标签，输出 Meta_File。
- **Meta_File**：`backend/data/formula_meta/{subject}.json` 生成物。
- **Instance_Service**：通用实例服务，按 Subject 把 Meta_File 与一张底稿实例组装成 Instance_Entry 清单。
- **Instance_Entry**：`GET /api/workpapers/{wp}/formulas` 响应 `surfaced` 中由 Instance_Service 产出的一条。
- **Expand_Plugin**：Instance_Service 的展开维度实现（D1 的 `noteType`、`agingSegment`）。
- **Value_Binding**：「元数据 id ↔ 值来源键」登记，按 Subject 注册。
- **Check_Binding**：「元数据 id ↔ 勾稽标识」登记，按 Subject 注册。
- **Check_Producer**：统一刷新时为某 Subject 产出结构化勾稽结果的函数。
- **Value_Record**：`formula_value_provenance` 中 `wp:{wp_id}:{item}:{row}:{field}` 一条记录。
- **Value_Source_Writer**：写 Value_Record 的后端模块（`d1_value_sources`、`checklist_value_sources`、`checklist_aggregates`、`checklist_f*_sources`、`d2_value_sources` 等）。
- **Source_Label**：Value_Record 的展示名、口径说明与输入原子名。
- **Realtime_Registry**：登记「只在页面实时计算、后端不出值」的元数据 id 及理由的表。
- **Parity_Skeleton**：按 Subject 参数化的守卫判据集合（标签定位、算式钉死、覆盖率、声明登记、页面常数）。
- **Static_Catalog**：`backend/app/routers/wp_surfaced_*.py` 中手写的 `CYCLE_SHEET_FORMULAS` 条目。
- **Formula_Center_Dialog**：`audit-platform/frontend/src/components/formula/FormulaManagerDialog.vue`。
- **Row_View_Module**：`audit-platform/frontend/src/components/formula/formulaSurfacedRowView.ts`。
- **Parity_Fixture**：由前端真实函数生成、供后端断言同值的夹具（如 `checklist_value_parity_d1.json`）。
- **Isolated_DB**：测试时设置的不存在的 PG 库名 `nonexistent_iso_db`。

## Requirements

### Requirement 1: 通用元数据生成器

**User Story:** 作为维护公式的开发者，我想用同一个生成器为任何科目生成元数据，以便新科目接入不再复制一份 D1 生成器。

#### Acceptance Criteria

1. THE Meta_Generator SHALL 按 Subject 配置（扫描范围、合法页签来源、展开维度白名单、输出路径）运行，配置只在一处登记。
2. WHEN 以 D1 配置运行，THE Meta_Generator SHALL 产出与改动前 `gen_d1_formula_meta.py` 逐字节相同的 `d1.json`。
3. WHEN 以 `--check` 运行且生成物与标签不一致，THE Meta_Generator SHALL 返回 2 并点名该 Subject 新增、删除、改动的 id。
4. WHEN 不指定 Subject 运行，THE Meta_Generator SHALL 依次处理全部已登记 Subject，任一 Subject 出错即返回非 0。
5. THE 仓库 SHALL 以 LF 存储 `backend/data/formula_meta/*.json`。
6. FOR ALL 合法元数据条目列表，渲染后再解析 SHALL 得到相同的条目列表（往返性质）。

### Requirement 2: 通用实例服务与展开维度插件

**User Story:** 作为开发者，我想让实例清单的组装与科目无关、展开维度可插拔，以便 D2 及后续科目只写自己的页签解析与展开插件。

#### Acceptance Criteria

1. THE Instance_Service SHALL 从 Subject_Registry 取该 Subject 的元数据路径、页签名解析函数、共用页签声明、Expand_Plugin 与实例事实读取函数。
2. FOR ALL D1 元数据子集与实例快照，THE Instance_Service 以 D1 配置产出的清单 SHALL 与改动前 `d1_formula_instance.build_entries` 的输出相等。
3. WHEN 元数据条目的 `expand` 不在该 Subject 已注册的 Expand_Plugin 中，THE Instance_Service SHALL 让该条回退为带 `degraded: true` 的原样条目，并记录 warning。
4. THE Instance_Entry 的稳定 id SHALL 为 `{Subject}:{sheet}:{元数据 id}[:{实例键}]`。
5. WHEN Instance_Service 读取页签清册、checklist、值来源或运行记录，THE Instance_Service SHALL 在各自的 savepoint 内执行读取。

### Requirement 3: 通用值绑定与值组装

**User Story:** 作为开发者，我想让每个科目各自登记值绑定并共用同一套值组装逻辑，以便当前值、多段值与行数的展示规则全平台一致。

#### Acceptance Criteria

1. THE Value_Binding 登记 SHALL 按 Subject 分开，同一 Subject 内是「元数据 id ↔ 值来源键」关系的唯一登记。
2. THE 值绑定模块与字段中文名登记模块 SHALL 只依赖 Python 标准库。
3. IF 某 Subject 的 Value_Binding 引用的元数据 id 不在该 Subject 的 Meta_File 中，或段号越界，THEN THE 守卫 SHALL 失败并点名该 Subject 与 id。
4. IF 两个 Subject 的 Value_Binding 登记了相同的 `(条目, 字段)`，THEN THE 守卫 SHALL 失败。
5. WHEN Instance_Service 组装 Instance_Entry，THE Instance_Service SHALL 按该 Subject 的 Value_Binding 产出 `current_value` / `current_values` / `value_summary`，语义与 D1 现状相同。

### Requirement 4: 通用勾稽结果

**User Story:** 作为审计师，我想在任何接入科目的逻辑审核条目上看到最近一次刷新的勾稽结果，以便不只 D1 能看到「一致 / 差异」。

#### Acceptance Criteria

1. WHEN 统一刷新的公式推送处理一张底稿且该 Subject 登记了 Check_Producer，THE 推送 SHALL 把 Check_Producer 的结果写入运行记录 `detail.checks`，每项带 `wp_code`。
2. THE 运行记录 `detail.warnings` 的文字 SHALL 与改动前一致。
3. WHERE 一条元数据在该 Subject 的 Check_Binding 中有勾稽标识，THE Instance_Entry SHALL 带 `check_status`，取自最近一次含该 Subject 底稿的已完成运行。
4. THE `GET /api/workpapers/{wp}/formulas` SHALL 只读取已有运行记录，不触发刷新。

### Requirement 5: 开关、回退与性能

**User Story:** 作为平台维护者，我想按科目一键回退实例清单，以便某个科目出问题时不影响其他科目。

#### Acceptance Criteria

1. THE 系统 SHALL 提供按 Subject 列表配置的实例清单开关，并兼容现有 `D1_INSTANCE_CATALOG_ENABLED`：两者任一关闭 D1，D1 即走元数据原样。
2. WHILE 某 Subject 的实例清单开关为关，THE Instance_Service SHALL 输出该 Subject 元数据原样，不读实例、不读值来源、不读运行记录。
3. WHILE D1 实例清单开关为关，THE `GET /formulas` 对 D1 底稿的响应 SHALL 与改动前逐字节一致。
4. IF 元数据读取、实例读取或组装失败，THEN THE Instance_Service SHALL 按 D1 现有三级回退（空列表 / 原样带 `degraded` / 单条 `degraded`）返回，不抛 500。
5. THE `GET /api/workpapers/{wp}/formulas` 对【测试】安徽 D1 与 D2 底稿各 5 次请求的中位响应时间 SHALL 低于 300 ms。

### Requirement 6: 通用守卫骨架

**User Story:** 作为质控，我想让每个接入科目都有同一套「文字 = 代码」守卫，以便新科目不会少一类判据。

#### Acceptance Criteria

1. THE Parity_Skeleton SHALL 提供按 Subject 参数化的判据：按 `file` 定位实现、算式钉死覆盖率、声明文件登记、页面常数登记、表全覆盖与「无计算」可证伪。
2. WHEN D1 守卫改用 Parity_Skeleton，THE D1 守卫 SHALL 保留改动前的全部判据与阈值（PIN 覆盖率不低于 0.9）。
3. THE D2 守卫 SHALL 使用 Parity_Skeleton，并保留现有 D2 守卫的四条判据（函数在用、算式钉住、表全覆盖、无计算可证伪）。
4. IF 一条元数据既无 Value_Binding、也无 Check_Binding、也不在 Realtime_Registry 中，THEN THE 该 Subject 的守卫 SHALL 失败并点名该 id。

### Requirement 7: D2 接入

**User Story:** 作为审计师，我想让 D2 应收账款的公式中心与 D1 一样读底稿实例并显示当前值，以便两个往来科目口径与体验一致。

#### Acceptance Criteria

1. THE D2 公式文字、分类、所属表、表内顺序 SHALL 只写在 D2 前端代码旁的 JSDoc 标签中，并生成 `d2.json`。
2. WHEN D2 接入完成，THE `CYCLE_SHEET_FORMULAS` SHALL 不再含 D2 条目。
3. WHEN D2 接入前后对同一 D2 底稿调用 `GET /formulas`，THE D2 条目 SHALL 在页签归属、项目名、公式、分类、说明、来源与顺序上一致，`id` 除外；不一致处 SHALL 逐条列出并经用户确认。
4. WHERE 一条 D2 元数据在值来源库中已有同口径 Value_Record，THE D2 Value_Binding SHALL 登记该绑定。
5. WHEN D2 审定表与试算表核对产生告警，THE D2 Check_Producer SHALL 产出对应结构化勾稽结果，并绑定到对应的 D2 元数据条目。

### Requirement 8: D1 值覆盖面

**User Story:** 作为审计师，我想让 D1 公式中心里后端已经算过的值都显示出来，以便减少「—」。

#### Acceptance Criteria

1. WHERE 一条 D1 元数据在值来源库中已有同口径 Value_Record，THE D1 Value_Binding SHALL 登记该绑定。
2. WHERE 一条 D1 元数据没有 Value_Record 但后端已有同口径计算函数，THE Value_Source_Writer SHALL 新增该值的 Value_Record，并登记 Value_Binding。
3. WHEN 新增 Value_Record 的值由前端也会计算，THE Parity_Fixture SHALL 覆盖该值，后端产出 SHALL 与前端真实函数在夹具上逐值相等。
4. WHERE 一条 D1 元数据只有前端实现，THE Realtime_Registry SHALL 登记该 id 与理由，后端不新写第二份实现。
5. WHEN 【测试】安徽 D1 宿主底稿完成统一刷新，THE 公式中心 SHALL 对 Value_Binding 中有至少一条 Value_Record 的每个元数据条目给出当前值、多段值或行数。

### Requirement 9: D1 勾稽覆盖面

**User Story:** 作为审计师，我想让两侧数都在后端的逻辑审核条目显示刷新结果，以便少依赖打开页面。

#### Acceptance Criteria

1. WHERE 一条 D1 逻辑审核元数据的两侧取数后端都已有同口径值，THE D1 Check_Producer SHALL 产出该勾稽，并登记 Check_Binding。
2. THE 新增勾稽结果的 `diff` 方向 SHALL 与所绑定元数据的公式文字同向（左侧减右侧）。
3. WHEN 新增勾稽结果不一致，THE 运行记录告警文字 SHALL 保持改动前内容（新增勾稽不新增告警）。

### Requirement 10: 值来源标签全中文

**User Story:** 作为审计师，我想让任何科目的值来源面板都只显示中文项目名，以便不需要认英文字段名。

#### Acceptance Criteria

1. THE Source_Label SHALL 不含 ASCII 标识符（驼峰、下划线或纯小写英文单词），技术术语白名单（TB、AJE、RJE、ECL、CAS、MUS、SQL、PDF、LLM、API、UUID）除外。
2. WHERE 字段没有元数据名称，THE Value_Source_Writer SHALL 从按条目登记的字段中文名表取名，该表覆盖 D1~D7、E1、F1~F3 全部已产出字段。
3. FOR ALL 各 Subject Value_Source_Writer 的随机输入行，产出的 Source_Label SHALL 满足 R10.1。

### Requirement 11: 说明列与来源列不露代码标识符

**User Story:** 作为审计师，我想让公式中心「说明」「来源」两列显示业务文字，以便不被函数名干扰。

#### Acceptance Criteria

1. WHEN 一条只读投影行的说明以「（标识符[、标识符…]）」结尾，THE Formula_Center_Dialog SHALL 在说明列只显示前面的文字，并把标识符放进悬浮提示「实现：…」。
2. WHEN 一条只读投影行的来源是代码模块名，THE Formula_Center_Dialog SHALL 在来源列显示「{所属表}页面计算」，模块名放进悬浮提示。
3. THE Row_View_Module SHALL 承载 R11.1、R11.2 的拆分判定；元数据与 Static_Catalog 的文字不改。

### Requirement 12: 新科目接入指南

**User Story:** 作为接手下一个科目的开发者，我想有一份按步骤写的接入指南，以便不重踩 D1 的坑。

#### Acceptance Criteria

1. THE 文档 `docs/proposals/formula-center-subject-onboarding-guide.md` SHALL 以 D1、D2 为例写明接入步骤、验收清单、守卫清单与常见坑。
2. THE 文档 SHALL 含 D3~D7、E1、F1~F3 的接入清单（静态目录条数、值来源现状、前端模块位置、建议顺序）。

### Requirement 13: 兼容、测试与交付纪律

**User Story:** 作为平台维护者，我想让本 spec 的改动可回退、回归可证、交付走 PR，以便不影响并发会话与其他科目。

#### Acceptance Criteria

1. THE Instance_Entry 的既有字段名与语义 SHALL 不变；新增字段均为可选。
2. THE 本 spec 的后端自动化测试 SHALL 在 Isolated_DB 下运行；hypothesis `max_examples=5`，fast-check `numRuns: 5`；变异检验只改内存文本。
3. THE 每个交付批次 SHALL 使 `tests/formula_management`、`tests/formula_hub` 全量与推送相关测试相对基线的失败集合差集为空。
4. THE 交付 SHALL 走工作分支并经 PR 合入 dev1.0，推送使用 `.git-hooks/push_version.py`。
5. THE `backend/app/routers/wp_formula.py` 行数 SHALL 不超过行数门禁上限；Formula_Center_Dialog 只新增模板绑定与对 Row_View_Module 的调用。
6. THE 本 spec SHALL 不新增数据库迁移。

## 范围外

| 项 | 原因 |
|---|---|
| D3~D7 / E1 / F1~F3 接入 | 本 spec 只产出接入清单（R12.2），逐科目另立 spec |
| D2 的「后端新增同口径值」与「页面实时登记」 | D2 本期只做已有值绑定与一条勾稽；其余按接入指南在 D2 后续 spec 做 |
| 模板变动率（`calcTemplateChangeRate`）后端移植 | 后端无同口径实现，全循环共用，单独评估 |
| D1-3、D1-11 等无后端实现的表的值 | 宁缺勿造，登记 Realtime_Registry |
| OO 在线编辑侧公式 | 用户 2026-12-12 裁定暂搁 |

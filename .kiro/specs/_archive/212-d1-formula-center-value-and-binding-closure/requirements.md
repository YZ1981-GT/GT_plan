# Requirements Document

D1 公式中心：值可追溯与文字绑定收口 · 需求

## Introduction

上游 spec `d1-formula-center-instance-driven`（9/9）让 D1 公式中心改读底稿实例，批 0（提交，PR #31，v1.0.509）与批 1（D1-10 结论白名单、D1-16 未判定提示，v1.0.510）已完成。复盘（`docs/proposals/d1-formula-management-fix-plan-2026-12-13.md`）留下两类缺口：

- **文字与代码没绑死**：33 条元数据写在声明文件里，离执行它的代码很远；`FORMULA_PIN` 只钉约 19 个 id，改算式不改标签没有测试会红。
- **值和勾稽结果大多不可见**：「元数据 id ↔ 值来源键」写了两份且已不一致；93 条实例条目只有 10 条带当前值，而该底稿值来源库有 100 条记录；零值与「无记录」混淆；逻辑审核条目看不到「一致 / 差异」；降级条目没有提示。

本 spec 覆盖方案批 2（F3、F4）、批 3（F5~F8）与批 4 小项（F9、F10、F12）以及新增 F15（生成物行尾）。条目编号 R1~R12，任务按编号引用。

## Glossary

- **Meta_Generator**：`backend/scripts/gen/gen_d1_formula_meta.py`，扫描前端 JSDoc 标签生成 `backend/data/formula_meta/d1.json`。
- **Meta_File**：生成物 `backend/data/formula_meta/d1.json`（82 条元数据）。
- **Declaration_File**：`audit-platform/frontend/src/components/workpaper/composables/d1FormulaDeclarations.ts`，现承载 33 条标签。
- **Declaration_Registry**：登记「必须留在 Declaration_File」的元数据 id 及理由的表。
- **Parity_Guard**：`backend/tests/formula_management/test_d1_surfaced_catalog_parity.py`，含 `FORMULA_PIN`。
- **PIN_Candidate**：分类为「计算」或「logic_check」且公式文字含运算符的元数据条目。
- **Value_Bindings**：新模块 `backend/app/services/formula_hub/d1_value_bindings.py`，「元数据 id ↔ 值来源键」的唯一登记。
- **Instance_Service**：`backend/app/services/formula_hub/d1_formula_instance.py`，产出实例公式清单。
- **Instance_Entry**：实例公式清单中的一条，经 `GET /api/workpapers/{wp}/formulas` 的 `surfaced` 返回。
- **Value_Source_Writer**：`backend/app/services/formula_hub/d1_value_sources.py`，写 D1 审定表段的值来源记录。
- **Value_Record**：`formula_value_provenance` 中 `wp:{wp_id}:{item}:{row}:{field}` 一条记录。
- **Expanded_Kind**：Instance_Service 按票据种类展开时产出的种类（不含「未识别种类」）。
- **Check_Producer**：后端统一刷新中产出 D1 勾稽告警的代码（`d1_disclosure_extract` 经推送绑定的 `entry_warnings`）。
- **Push_Run_Record**：`formula_push_run` 表的一条运行记录，`detail` 为 JSONB。
- **Formula_Center_Dialog**：`audit-platform/frontend/src/components/formula/FormulaManagerDialog.vue`。
- **Row_View_Module**：新前端模块，承载 Instance_Entry 的展示判定（计算值文本、徽标、提示）。
- **Guidance_Constant**：D1 页面编制提示文案里与公式口径相关的常数或阈值（如 365、0.5、0.005）。
- **Isolated_DB**：测试时设置的不存在的 PG 库名，防止用例写共享库。

## Requirements

### Requirement 1: 标签紧贴执行代码（F3）

**User Story:** 作为维护 D1 公式的开发者，我想让每条标签写在执行它的代码正上方，以便改算式时同一屏看到要同步改的文字。

#### Acceptance Criteria

1. THE Declaration_File SHALL 只包含 Declaration_Registry 中登记的元数据条目。
2. WHEN 一条元数据的 `symbol` 在其所属模块里以 `const` / `let` / `function` 声明（含缩进在 composable 函数体内的声明），THE 该条标签 SHALL 位于该声明正上方的 JSDoc 块内。
3. IF Declaration_File 中出现未登记在 Declaration_Registry 的条目，或登记表中有已不在 Declaration_File 的条目，THEN THE Parity_Guard SHALL 失败并点名该 id。
4. WHEN 标签迁移完成并重新生成，THE Meta_File SHALL 与迁移前逐条一致，`file` 字段除外。
5. WHEN Parity_Guard 为一条元数据定位实现代码，THE Parity_Guard SHALL 在该条 `file` 字段指向的文件中查找 `symbol`。

### Requirement 2: 算式钉死覆盖（F3）

**User Story:** 作为审计质控，我想让含运算的公式都有「文字 = 代码」守卫，以便口径改动不会只改一边。

#### Acceptance Criteria

1. THE Parity_Guard SHALL 由 Meta_File 现算 PIN_Candidate 集合，不写死条数。
2. THE Parity_Guard SHALL 断言被 `FORMULA_PIN` 覆盖的 PIN_Candidate 占全部 PIN_Candidate 的比例不低于 0.9。
3. IF 一个 PIN_Candidate 既不在 `FORMULA_PIN` 中也不在豁免表中（豁免表每条写理由），THEN THE Parity_Guard SHALL 失败并点名该 id。
4. IF 豁免表中的 id 已不是 PIN_Candidate 或已被 `FORMULA_PIN` 覆盖，THEN THE Parity_Guard SHALL 失败。
5. WHEN 一个原在 Declaration_File 的条目对应的代码算式被改动而标签未改，THE Parity_Guard SHALL 失败。

### Requirement 3: 值映射只登记一处（F4）

**User Story:** 作为开发者，我想让「元数据 id ↔ 值来源键」只写一份，以便来源标签与公式中心当前值不再各自漂移。

#### Acceptance Criteria

1. THE Value_Bindings SHALL 是 D1「元数据 id ↔ 值来源键」关系的唯一登记，来源标签取名与 Instance_Service 取值都从 Value_Bindings 派生。
2. WHEN F4 完成，THE 代码库 SHALL 不再定义 `D1_LABEL_META` 与 `VALUE_KEY_TEMPLATES`。
3. THE Value_Bindings SHALL 只依赖 Python 标准库。
4. IF Value_Bindings 中某条的元数据 id 不在 Meta_File 中，或段号超出该条 `name` 按「 / 」拆分的段数，THEN THE 守卫 SHALL 失败。
5. IF Value_Bindings 中某条的 `(条目, 字段)` 不在 D1 值来源产出（`checklist_value_sources` 与 Value_Source_Writer 对夹具的记录）中出现，THEN THE 守卫 SHALL 失败。
6. WHEN 仅完成 F4（尚未做 F5），THE 来源标签文字与 Instance_Entry 的 `current_value` / `value_key` SHALL 与合并前对同一夹具的输出一致。

### Requirement 4: 多段与逐行条目的当前值（F5）

**User Story:** 作为审计师，我想在公式中心看到值来源库里已有的每个值或行数，以便不用逐表打开就知道这条公式算出了什么。

#### Acceptance Criteria

1. WHERE 一条元数据在 Value_Bindings 中只绑定一个非逐行的值，THE Instance_Entry SHALL 在该 Value_Record 存在时带 `current_value` 与 `value_key`，语义与现状相同。
2. WHERE 一条元数据绑定多个非逐行的值，THE Instance_Entry SHALL 在至少一个 Value_Record 存在时带 `current_values`，每段含 `label`、`value`、`value_key`，无记录的段 `value` 为 null。
3. WHERE 一条元数据绑定逐行值，THE Instance_Entry SHALL 在至少一行有 Value_Record 时带 `value_summary`，含行数与值来源键前缀。
4. THE Instance_Service SHALL 只用 Value_Record 中存在的值组装上述字段，不为逐行条目挑选单行充当 `current_value`。
5. WHEN Formula_Center_Dialog 显示一条无执行结果的 Instance_Entry，THE Row_View_Module SHALL 按 `current_value` → `current_values`（各段金额以「 / 」拼接，null 段显示「—」）→ `value_summary`（显示「N 行」）的顺序决定「计算值」列文本。
6. WHEN 用户点击带 `value_key` 或 `value_summary` 的计算值，THE Formula_Center_Dialog SHALL 切到「数据链路」页签并定位到对应值来源（单值）或按键前缀筛出的值来源列表（逐行）。
7. WHEN 打开【测试】安徽 D1 宿主底稿（449c1fc8）的公式中心，THE Instance_Service SHALL 对 Value_Bindings 中有至少一条 Value_Record 的每个元数据条目都给出当前值、多段值或行数。
8. THE `GET /api/workpapers/{wp}/formulas` SHALL 在 F5 后对该底稿的 5 次请求中位响应时间低于 300 ms。

### Requirement 5: 零值与无记录区分（F6）

**User Story:** 作为审计师，我想让页面显示为 0 的值在公式中心也显示 0，以便不误以为没算。

#### Acceptance Criteria

1. WHEN Value_Source_Writer 写审定表段的值来源，THE Value_Source_Writer SHALL 为每个 Expanded_Kind 写入该段记录，金额全为 0 时也写入。
2. THE Value_Source_Writer SHALL 保留现有「审定表持久行存在即写入」的记录集合（写入集合只增不减）。
3. FOR ALL D1 实例（任意票据种类组合与金额，含全零），Instance_Service 为 Expanded_Kind 产出的候选值来源键 SHALL 全部出现在 Value_Source_Writer 的产出记录中。
4. WHEN 【测试】安徽统一刷新后，THE 财务公司承兑汇票坏账段 SHALL 有值为 0 的 Value_Record，公式中心对应条目显示 0.00。

### Requirement 6: 勾稽结果可见（F7）

**User Story:** 作为审计师，我想在逻辑审核条目上看到最近一次刷新的「一致 / 差异」，以便直接看到勾稽是否通过。

#### Acceptance Criteria

1. WHEN 统一刷新的公式推送处理 D1 底稿，THE Check_Producer SHALL 产出结构化勾稽结果（勾稽标识、是否一致、差异金额、说明文字），并写入 Push_Run_Record 的 `detail.checks`。
2. THE Check_Producer SHALL 由同一份结构化结果派生现有告警文字，告警文字内容与改动前一致。
3. WHERE 一条逻辑审核元数据在 Value_Bindings 的勾稽绑定中有对应勾稽标识，THE Instance_Entry SHALL 带 `check_status`，含 `ok`、`diff`、`at`（该运行记录完成时间）。
4. IF 最近一次含 D1 底稿的 Push_Run_Record 不含 `detail.checks`，或不存在这样的记录，THEN THE Instance_Entry SHALL 带 `check_status.ok = null` 表示未刷新。
5. THE `GET /api/workpapers/{wp}/formulas` SHALL 只读取已有运行记录，不触发刷新、不重算勾稽。
6. WHEN Formula_Center_Dialog 显示带 `check_status` 的条目，THE Row_View_Module SHALL 给出徽标：一致（成功色）/ 差异 X（危险色，金额两位小数）/ 未刷新（信息色），并显示「截至 {时间}」。
7. WHERE 一条逻辑审核元数据没有勾稽绑定，THE Row_View_Module SHALL 显示「页面实时计算」提示，悬浮说明在对应表查看。
8. WHEN D1-4 本期核销与 D1-16 核销区合计相差 30,000.00 且完成一次统一刷新，THE 公式中心对应条目 SHALL 显示「差异 30,000.00」及运行时间。

### Requirement 7: 降级与模板引用可见（F8）

**User Story:** 作为审计师，我想知道某条公式是本底稿实例的还是通用公式，以便判断能否直接引用。

#### Acceptance Criteria

1. WHEN 一条 Instance_Entry 带 `degraded: true`，THE Formula_Center_Dialog SHALL 在该行显示标签「未读到本底稿，显示通用公式」。
2. WHEN 一条 Instance_Entry 带 `template_ref`，THE Formula_Center_Dialog SHALL 在说明列悬浮提示中显示「模板单元格：{template_ref}」。
3. WHEN 一条 Instance_Entry 带 `instance_key`，THE Formula_Center_Dialog SHALL 以缩进显示该行，`instance_key` 本身不显示。
4. THE Row_View_Module SHALL 承载 R4.5、R6.6、R6.7、R7.1~R7.3 的展示判定，Formula_Center_Dialog 只新增模板绑定与对该模块的调用。

### Requirement 8: 页面编制提示常数守卫（F9）

**User Story:** 作为开发者，我想让页面提示里的口径常数与元数据一起被守卫，以便改口径时不漏改页面文案。

#### Acceptance Criteria

1. THE Parity_Guard SHALL 维护 `GUIDANCE_PIN`：元数据 id → [(页面文件, Guidance_Constant)]，只登记常数或阈值，不登记整句。
2. IF 登记的 Guidance_Constant 在剔除注释后的页面文件中不存在，THEN THE Parity_Guard SHALL 失败。
3. IF 登记的 Guidance_Constant 不出现在该 id 的元数据 `formula` 中（规范化后比较），THEN THE Parity_Guard SHALL 失败。

### Requirement 9: 实例键稳定性边界（F10）

**User Story:** 作为开发者，我想写清并守住稳定 id 的稳定范围，以便同名种类与中文 rowId 不产生歧义或静默丢失。

#### Acceptance Criteria

1. THE Instance_Service 模块文档 SHALL 写明：银行承兑与商业承兑两类实例键固定；动态种类实例键由 D1-2 行 rowId 派生，删行重建与整键导入会改变实例键。
2. WHEN D1-2 中两行或以上的票据种类名称相同，THE Instance_Service SHALL 为这些展开条目的名称追加「（第 N 行）」，N 为该名称在同名行中的出现序号（从 1 开始），并在说明中写明「D1-2 有 M 行同为 {名称}」。
3. WHEN D1-2 中一行有金额且其 rowId 与种类名派生不出实例键（如全中文 rowId），THE Instance_Service SHALL 把该行计入「未识别种类」条目并在说明中点名行名。

### Requirement 10: 清册读取隔离（F12）

**User Story:** 作为开发者，我想让页签清册读取失败不污染本请求事务，以便同一请求后续查询仍可执行。

#### Acceptance Criteria

1. WHEN Instance_Service 读取 render-config 页签清册，THE Instance_Service SHALL 在 savepoint 内执行该读取。
2. IF 页签清册读取抛出数据库错误，THEN THE 同一数据库会话 SHALL 在回退到降级清单后仍能执行后续查询。

### Requirement 11: 生成物行尾稳定（F15）

**User Story:** 作为开发者，我想在 `core.autocrlf=true` 的全新检出上 `--check` 也通过，以便漂移守卫不因行尾误报。

#### Acceptance Criteria

1. WHEN 在 `core.autocrlf=true` 的全新检出上运行 `gen_d1_formula_meta.py --check`，THE Meta_Generator SHALL 返回 0。
2. THE 仓库 SHALL 以 LF 存储 `backend/data/formula_meta/*.json`，规则加入后 `git ls-files --eol` 显示索引与工作区均为 LF。

### Requirement 12: 兼容、回退与测试纪律

**User Story:** 作为平台维护者，我想让本 spec 的改动向后兼容且可回退，以便不影响其他循环与已有调用方。

#### Acceptance Criteria

1. THE Instance_Entry 新增字段（`current_values`、`value_summary`、`check_status`）SHALL 均为可选，既有字段名与语义不变。
2. WHILE 开关 `D1_INSTANCE_CATALOG_ENABLED` 为关，THE Instance_Service SHALL 输出元数据原样，不读值来源、不读运行记录、不带新增字段。
3. IF 读取值来源或运行记录失败，THEN THE Instance_Service SHALL 返回不含该类字段的实例清单并记录 warning，不抛 500。
4. THE 本 spec 的自动化测试 SHALL 在 Isolated_DB 下运行，连共享库的用例单独运行并回滚；hypothesis 用例 `max_examples=5`；变异检验在进程内改内存文本。

## 范围外

| 项 | 原因 |
|---|---|
| F2 D1-16 核销超计提的对比口径 | 模板 D1-16 无该比较；候选 a = D1-4 本期计提合计、b = D1-15 期末应计提合计，待用户拍板。批 1 已把无基准改为显式「未判定」提示 |
| F11 `agingSegment` 展开去留 | 元数据无条目使用，补条目或删除待用户决定 |
| F13 共享库测试数据清理 | 全部验收完成后单独做 |
| F14 他人 spec 的 INDEX 登记 | 属另一会话的 `d6-disclosure-groups-push` |
| D2~D7 / E / F 推广 | D1 范式稳定后另立 spec |
| 后端重写前端实时勾稽 | 会形成第二份实现；R6 只挂后端已有结果 |
| 实例清单缓存 | 现测中位 130 ms，加缓存引入失效问题 |

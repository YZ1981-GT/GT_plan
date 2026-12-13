# D1 公式中心：值可追溯与文字绑定收口 · 设计

## Overview

本设计只写「怎么做」，需求条目见 requirements.md（R1~R12）。改动分三层：

- **文字层**（R1、R2、R8、R11）：标签搬回代码旁，守卫按 `file` 定位实现、按运算符现算钉死候选，生成物固定 LF。
- **值层**（R3、R4、R5）：新模块 `d1_value_bindings.py` 统一登记值绑定；实例服务一次读出本底稿全部值来源，组装单值 / 多段 / 逐行三种字段；写入方为每个展开种类写记录（含 0）。
- **勾稽与展示层**（R6、R7）：推送绑定产出结构化勾稽结果写进运行记录，实例服务只读最近一次；前端新增行视图模块，对话框只加绑定。

批 4 小项（R9、R10）是实例服务内的局部改动。

## 现状 grep 确认（2026-12-13）

| 事项 | 现状 | 对设计的影响 |
|---|---|---|
| 分支 | `origin/spec/d1-formula-center-instance-driven` 头 `ca30e7141`（v1.0.510，批 1），其下 `e81a07e45`（v1.0.509，批 0），叠在 E1 分支 da4d81af2 上；PR #31 未合入 dev1.0 | 见「提交与分支」 |
| 声明文件 | 33 条（`@owner` 计数：useD1Adjudication 5、useD1BadDebt / Adjustment / CrossSheet / InventoryCount / WriteoffCheck 各 3、MemoReconciliation / RelatedPartyCheck / PledgeCheck / SamplingVouching / EclCalc 各 2、EndorsementDetail / InterestCheck / Disclosure 各 1）；分类 logic_check 17、计算 13、取数 3 | 迁移涉及 14 个模块，只动注释 |
| 扫描器 | `_DECL_RE` 以 `\s*` 开头，可匹配缩进 `const`；`SCAN_GLOBS` = `useD1*.ts`、`d1*.ts`、`d1/*.vue` 等；`--check` 用 `read_bytes().decode()` 比原始文本 | R1 无需改扫描器；R11 的根因在此 |
| 元数据 | 82 条：计算 48、logic_check 29、取数 5 | PIN_Candidate 现算，约 55~65 条 |
| `FORMULA_PIN` | 约 19 个 id；`_definition_block(symbol)` 在固定文件列表里取第一个命中 | R1.5 改为按 `file` 定位 |
| 两份映射 | `checklist_aggregates.D1_LABEL_META` 约 22 个键（含逐行字段如 `D1-interest-rows.calculatedInterest`、多段 `d1-5.debit-credit-total` 段 0/1）；`d1_formula_instance.VALUE_KEY_TEMPLATES` 5 条；守卫 `test_d1_formula_text_single_source.py` 引用前者与 `LABEL_FIELDS_KEPT` | F4 合并后两个名字消失，守卫改引新模块 |
| 当前值读取 | `_read_values` 按候选键 `IN` 分批查；唯一约束 `(project_id, year, domain, value_key)` | F5 改为按前缀一次读 |
| 零值不记 | `d1_value_sources.adjudication_records`：`all(abs(v) < TOLERANCE) and row_key not in existing` 时 `continue`，`existing` = 审定表持久行 rowId | F6 改判定 |
| 勾稽告警 | `d1_disclosure_extract.disclosure_warnings` 产出两类文字：`provision_gap`（审定表坏账按种类 ≠ D1-4 合计）与「D1-4 本期核销 X 与 D1-16 核销区合计 Y 不一致」；经 `tier_a` 绑定 `entry_warnings` → `engine.py:618 result.add_warning` → `formula_push_run.detail.warnings`（字符串列表）；`panel.py` 已有「按 wp_code 找最近运行」 | F7 在产出处加结构化结果 |
| 前端 | `FormulaManagerDialog.vue` 4486 行；`surfacedCurrentValue` / `surfacedCurrentValueTitle` 在主文件内；「数据链路」页签 `FormulaHubPanel` 接 `hubSourceTarget`，并有「本底稿值来源」列表（`/formula-hub/sources?wp_id=`） | 展示逻辑迁出到新模块；下钻复用 `hubSourceTarget` |
| 行数门禁 | `wp_formula.py` 1532（≤1534）；`d1_formula_instance.py` 445 | 不改 `wp_formula.py`；值与勾稽组装放伴生模块 |
| 行尾 | `.gitattributes` 已有 8 处同类 `eol=lf` 规则（契约、注册表、ACNR、authz 等），`formula_meta/` 未覆盖 | R11 选方案见决策 D4 |
| 性能 | `GET /formulas` 中位 130 ms | F5、F7 各加至多一次查询 |

## Architecture

```mermaid
flowchart LR
  subgraph 前端标签
    C[composable 内 computed 上方 JSDoc] --> G[gen_d1_formula_meta.py]
    DF[d1FormulaDeclarations.ts\n仅登记条目] --> G
  end
  G --> M[(formula_meta/d1.json\neol=lf)]
  M --> PG[Parity_Guard\nFORMULA_PIN + GUIDANCE_PIN]
  VB[d1_value_bindings.py\nBINDINGS + CHECK_BINDINGS] --> CA[checklist_aggregates\n来源标签]
  VB --> FV[d1_formula_values.py\n值与勾稽组装]
  VS[d1_value_sources.py\n展开种类全写] --> P[(formula_value_provenance)]
  DX[d1_disclosure_extract\ndisclosure_checks] --> E[formula_push engine] --> R[(formula_push_run.detail.checks)]
  M --> I[d1_formula_instance.py]
  P --> I
  R --> I
  FV --> I
  I --> API[GET /formulas surfaced]
  API --> RV[formulaSurfacedRowView.ts] --> D[FormulaManagerDialog 模板绑定]
```

## Components and Interfaces

### C1 标签迁移与声明文件登记（R1）

- 逐条把声明文件的标签块剪切到 `@owner` 模块里 `@symbol` 声明正上方，删去 `@owner` / `@symbol`；同一声明对应多组标签时合并为一个注释块（多个 `@formula` 分隔）。只动注释，不动函数体。
- 不能迁的条目（例如 symbol 不在扫描范围内的共用文件、或页面上没有对应声明的跨表勾稽）留在声明文件，写进 `DECLARATION_REGISTRY: dict[str, str]`（id → 理由），放在 Parity_Guard 内。不把共用文件加入 `SCAN_GLOBS`，避免扫到其他循环的标签。
- `_definition_block(symbol, file)`：优先在元数据 `file` 指向的文件里找声明；找不到才失败（不再回退到第一个命中），通用名（`summaryRow`、`sumAmount`）因此不会取错文件。
- 迁移对账：迁移前把 `d1.json` 拷到 `tmp_d1_value_binding/meta_before.json`，迁移后按 id 比较除 `file` 外全部字段，差异必须为 0。扫描器续行拼接规则（两侧中文直接拼接，否则加空格）会因断行位置改变结果，所以逐字段比，不只比条数。

### C2 PIN 覆盖率（R2）

```python
_OPERATOR = re.compile(r"[+\-−×÷*/<>≤≥≠Σ]|\bIF\(|\bMAX\(|\bMIN\(")
def pin_candidates(meta) -> set[str]:
    return {e["id"] for e in meta if e["category"] in ("计算", "logic_check") and _OPERATOR.search(e["formula"])}
PIN_EXEMPT: dict[str, str] = {...}   # id → 理由（如「算式在页面模板表达式里，无可钉的 TS 片段」）
```

断言：`covered / candidates ≥ 0.9`；`candidates − FORMULA_PIN − PIN_EXEMPT == ∅`；`PIN_EXEMPT ∩ FORMULA_PIN == ∅` 且 `PIN_EXEMPT ⊆ candidates`。片段写法沿用现有规范化（去空白、÷→/、−→-），代码片段取函数实现而非注释。

### C3 值绑定模块（R3）

```python
# backend/app/services/formula_hub/d1_value_bindings.py（只 import dataclasses / typing）
ADJ_ROWS_KEY = "D1-adj-rows"   # 守卫断言 == linkage_d1.ADJ_ROWS_KEY

@dataclass(frozen=True)
class Binding:
    meta_id: str
    item: str            # checklist 条目
    row: str             # "_aggregate" | 含 "{k}" 的模板 | "*"（逐行）
    field: str           # 原样保存，不做大小写归一（D1-adj-rows 用 current-unadj）
    part: int | None = None        # name 按「 / 」拆分的段号
    label: str | None = None       # 多段显示名覆盖（如 d1-13 三个例外率）
    labels_source: bool = True     # False：来源标签由 d1_value_sources 自拼（D1-adj-rows）

BINDINGS: tuple[Binding, ...] = (...)
CHECK_BINDINGS: dict[str, str] = {...}   # 元数据 id → 勾稽标识（F7）

def label_ref(item: str, field: str) -> tuple[str, int | None] | None: ...
def bindings_for(meta_id: str) -> tuple[Binding, ...]: ...
def value_shape(meta_id: str) -> Literal["single", "parts", "rows", "none"]: ...
```

- `label_ref` 只看 `labels_source=True` 的条目，`(item, field)` 在其中唯一（守卫断言）；替代 `D1_LABEL_META`。
- `value_shape`：恰好一条非逐行绑定 → single；≥2 条非逐行 → parts；含 `row="*"` → rows。替代 `VALUE_KEY_TEMPLATES`。
- 合并时以真库已有键为准：对 `wp:449c1fc8…` 下全部 `item:row:field` 去重列表逐条核对 `row` 是 `_aggregate` 还是逐行。
- `LABEL_FIELDS_KEPT`（行内录入原值）保留在守卫里，不进 `BINDINGS`。
- F4 单独交付时实例服务只消费 `value_shape == "single"`，所以输出与合并前相同（R3.6）；parts / rows 在 F5 才接上。

### C4 值组装与单次读取（R4）

- 新伴生模块 `backend/app/services/formula_hub/d1_formula_values.py`（纯函数，供实例服务调用）：

```python
def attach_values(entry: dict, meta_id: str, wp_id: str, instance_key: str | None,
                  values: Mapping[str, Any]) -> dict: ...
def attach_check(entry: dict, meta_id: str, checks: Mapping[str, CheckResult] | None,
                 at: str | None) -> dict: ...
```

  - single：同现状，`{k}` 遇「未识别种类」不出值。
  - parts：每段 `{label: label or name 第 part 段, value, value_key}`；全无记录则不带字段。
  - rows：`value_summary = {count, value_key_prefixes}`，`count` = 有任一绑定字段记录的不同 row 数；逐行条目不带 `current_value`。
- `load_snapshot` 中 `_read_values(keys)` 换成 `_read_wp_values(db, project_id, year, wp_id)`：一条 `SELECT value_key, value WHERE project_id=… AND year=… AND domain='wp' AND value_key LIKE 'wp:{wp_id}:%'`，在 `begin_nested` 内。唯一约束前三列等值收窄范围，单底稿约 100 行；实施时 `EXPLAIN` 确认走 `uq_formula_value_provenance_key`，未走则仍可接受（行数小），在验收记录里写明。
- 前端下钻：单值 → 现有 `hubSourceTarget = {domain:'wp', key}` 并切到 `data_chain` 页签；逐行 → `FormulaHubPanel` 新增可选 prop `sourcePrefixes: string[]`，只筛「本底稿值来源」列表，不新建面板。

### C5 展开种类全写（R5）

`adjudication_records` 的跳过条件改为：

```python
expanded = {c["slug"] for c in m.read_categories(responses) if c["slug"]}
if all_zero and row_key not in existing and slug not in expanded:
    continue
```

- 与实例服务 `note_kinds`（`_kinds_of(m.read_categories(...))`）同源，不另写种类推导；一致性由性质 P3 守住。
- 写入集合只增：`existing` 条件保留。实施时 grep `prune_wp_values` 的保留集合来源，确认新增 0 值键在保留集合内、未误删他键；grep 确认 `adjudication_records` 的判定无其他复用方。

### C6 结构化勾稽（R6）

- 产出：`d1_disclosure_extract.disclosure_checks(responses) -> list[CheckResult]`，`CheckResult = {check_id, ok, diff, message}`；`disclosure_warnings` 改为 `[c["message"] for c in disclosure_checks(r) if not c["ok"]]`，文字由同一结果派生。初定两个标识：
  - `d1.writeoff_d14_vs_d16`：差额 = D1-16 核销区合计 − D1-4 本期核销（与元数据 `d1-16.writeoff-diff` 公式同向），容差 0.005；
  - `d1.provision_gap`：差额 = 审定表坏账准备合计（`adjudication_totals(...)["provisionTotal"]`，D1-4 明细行按票据种类求和并合并人工覆盖）− D1-4 坏账准备合计（`bad_debt_totals`，单项 + 组合全部行）；先比期末审定、期末一致再比期初审定，取第一个超容差 0.005 的一侧，两侧都一致时取期末一侧；没有 D1-4 行不产出（不解析文字）。
- 传递：`tier_a` 绑定新增 `entry_checks(overlay)`；`engine.py` 在 `entry_warnings` 调用处旁加 `for c in getattr(binding, "entry_checks", lambda _o: [])(overlay): result.add_check(wp_code, c)`，其他绑定无需改。`RunResult.checks` 进 `detail()`（键 `checks`，形如 `[{wp_code, check_id, ok, diff, message}]`），不进 payload。
- 读取：实例服务 `load_snapshot` 加 `_latest_d1_checks(db, project_id, year)`：按 `idx_formula_push_run_project_year` 取最近 20 条已完成运行，选第一条 `detail.wp` 含 D1 的；返回 `({check_id: CheckResult}, finished_at)`；该条无 `checks` 键 → `({}, finished_at)` 表示未刷新；在 `begin_nested` 内，失败则不带 `check_status`（R12.3）。
- 映射 `CHECK_BINDINGS` 定稿（任务 8.2）：`d1-16.writeoff-diff → d1.writeoff_d14_vs_d16`；`d1-1.bad-debt-vs-d1-4 → d1.provision_gap`。判定：`provision_gap` 两侧是「审定表坏账准备合计（按票据种类求和并合并人工覆盖）」与「D1-4 单项 + 组合全部行合计」，`d1-1.bad-debt-vs-d1-4`（前端 `crossCheckRows`：`provisionTotal − readD1BadDebtTotal`）两侧相同、减法方向相同；`d1-4.note-type-check` 比的是 D1-4 表内「按票据种类小计 − 本表小计」，左侧不含审定表人工覆盖，口径不同，不绑。残余差异：元数据写「期末未审」，`provision_gap` 比期末审定、期末一致再比期初审定（两侧调整额一致时两种比法结论相同）。`d1.prior_adjustment_not_rolled` 在元数据中没有对应条目，不登记。两个勾稽的 `diff` 方向都与绑定的元数据公式一致：`d1.writeoff_d14_vs_d16` = D1-16 − D1-4（元数据「本表核销合计 − D1-4 本期核销合计」），`d1.provision_gap` = 审定表 − D1-4（元数据「审定表坏账小计 − D1-4 合计」）；方向在产出处定，`attach_check` 原样输出、不取反。

### C7 前端行视图模块（R4.5、R6.6、R6.7、R7）

新文件 `audit-platform/frontend/src/components/formula/formulaSurfacedRowView.ts`（纯函数，无 Vue 依赖）：

```ts
export function surfacedValueText(row: SurfacedRow, results: FormulaResults): string | null
export function surfacedValueTitle(row: SurfacedRow): string
export function surfacedDrillTarget(row: SurfacedRow): { key?: string; prefixes?: string[] } | null
export function surfacedCheckBadge(row: SurfacedRow): { type: 'success' | 'danger' | 'info'; text: string; at?: string } | null
export function surfacedRealtimeHint(row: SurfacedRow): string | null    // logic_check 且无 check_status
export function surfacedDegradedTag(row: SurfacedRow): string | null     // 「未读到本底稿，显示通用公式」
export function surfacedTemplateTip(row: SurfacedRow): string | null     // 「模板单元格：…」
export function surfacedIndent(row: SurfacedRow): boolean                // 有 instance_key
```

- 现有 `surfacedCurrentValue` / `surfacedCurrentValueTitle` 迁入本模块，对话框改调用；`FormulaManagerDialog.surfacedCurrentValue.spec.ts` 保持通过。
- 对话框只加：徽标 / 标签 `el-tag`（type 用 Element 内置 success / danger / info，不自定义色值）、说明列 tooltip 追加模板引用、行缩进 class、计算值点击事件。

### C8 批 4 小项（R8~R11）

- **GUIDANCE_PIN**（R8）：放 Parity_Guard，`{meta_id: [(相对 components/workpaper 的文件, 常数)]}`；剔除 `//`、`/* */`、`<!-- -->` 后查找；常数与元数据 `formula` 都按 C2 规范化比较。初始候选由任务内 grep `D1Tab*.vue` 的 365 / 0.5 / 0.005 / 5% / 1 等口径常数得出。
- **实例键边界**（R9）：`_kinds_of` 之后加 `_disambiguate(kinds)`：名称计数 ≥2 的种类追加「（第 N 行）」并带 `dup_total`；`_expand_one` 的说明追加「D1-2 有 M 行同为 {名称}」。全中文 rowId：`note_type_facts` 已把「有金额但派生不出实例键」的行计入 `unclassified["D1-2"]`，本项补用例与文档，不改逻辑（若用例证明不成立再改）。
- **savepoint**（R10）：`load_snapshot` 里 `await (sheet_loader or manifest_sheet_codes)(db, wp_id)` 外包 `async with db.begin_nested():`。前置：读 `_get_render_config_impl(manifest_only=True)` 确认无 commit / rollback；若有，改为在 `manifest_sheet_codes` 内部只包查询部分。
- **行尾**（R11）：`.gitattributes` 加 `backend/data/formula_meta/*.json text eol=lf`（决策 D4）。

## Data Models

### Instance_Entry 新增字段（全部可选）

| 字段 | 类型 | 出现条件 |
|---|---|---|
| `current_value` / `value_key` | 不变 | `value_shape == single` 且有记录 |
| `current_values` | `[{label: str, value: number\|str\|null, value_key: str}]` | `parts` 且至少一段有记录 |
| `value_summary` | `{count: int, value_key_prefixes: [str]}` | `rows` 且 count ≥ 1 |
| `check_status` | `{ok: bool\|null, diff: number\|null, at: str\|null}` | 元数据 id 在 `CHECK_BINDINGS` 中且开关开 |
| `degraded` / `template_ref` / `instance_key` | 不变 | 不变 |

### 运行记录 `formula_push_run.detail.checks`

`[{wp_code: "D1", check_id: str, ok: bool, diff: number, message: str}]`。新键，旧记录没有该键；不改表结构、不需迁移。

### 值来源键

`wp:{wp_id}:{item}:{row}:{field}`（现状）。D1-adj-rows 的 row = `{gross|bd}-{slug}`，field = `{prior|current}-{unadj|aje|rje|aud}`。

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

适用范围：值绑定、值组装、写入判定、勾稽映射、种类消歧、前端行视图都是纯函数，输入空间大，适合性质测试；标签迁移、真库覆盖、性能、行尾属一次性对账或环境检查，用示例与集成用例。

### Property 1: PIN 候选覆盖判定

*For any* 元数据条目集合、`FORMULA_PIN` 键集合与豁免表，覆盖判定函数报告的缺口为空，当且仅当每个 PIN_Candidate 都在 `FORMULA_PIN` 或豁免表中、且豁免表中的 id 都是未被钉住的 PIN_Candidate；候选判定只取分类为「计算 / logic_check」且含运算符的条目。

**Validates: Requirements 2.1, 2.3, 2.4**

### Property 2: 值绑定两视图互逆

*For any* 满足「`labels_source` 条目的 `(item, field)` 唯一」的绑定表，每条 `labels_source` 绑定 b 满足 `label_ref(b.item, b.field) == (b.meta_id, b.part)`，且每条绑定 b 都在 `bindings_for(b.meta_id)` 中；不在表中的 `(item, field)` 反查得 None。

**Validates: Requirements 3.1**

### Property 3: 值组装只用已有记录

*For any* 元数据 id、实例键与值来源映射，`attach_values` 的输出满足：输出中每个数值都等于映射中对应键的值；single 形状仅在键有记录时带 `current_value`；parts 形状每段 `value` 为映射值或 null，全部无记录时不带 `current_values`；rows 形状不带 `current_value`，`value_summary.count` 等于映射中匹配前缀且字段属于绑定的不同 row 数，count 为 0 时不带该字段。

**Validates: Requirements 4.1, 4.2, 4.3, 4.4, 12.1**

### Property 4: 展开种类都有值来源记录

*For any* D1 checklist 数据（任意票据种类行组合，含全零金额与动态种类行），实例服务对非「未识别种类」实例键产出的候选值来源键，都出现在 `d1_value_sources.adjudication_records` 的记录键中。

**Validates: Requirements 5.1, 5.3**

### Property 5: 写入集合只增

*For any* D1 checklist 数据，新判定产出的审定表段记录键集合包含旧判定（测试内保留的参考实现：「全零且审定表无该行则跳过」）产出的记录键集合，且两者对同一键给出相同的值。

**Validates: Requirements 5.2**

### Property 6: 告警文字由结构化结果派生且不变

*For any* D1-4 本期核销、D1-16 核销区金额与审定表坏账组合，`disclosure_warnings` 的输出等于 `disclosure_checks` 中 `ok == False` 条目的 `message` 列表，且等于改动前实现（测试内参考副本）的输出。

**Validates: Requirements 6.2**

### Property 7: 勾稽状态映射

*For any* 勾稽结果映射（含空映射）与运行完成时间，`attach_check` 对 `CHECK_BINDINGS` 中的元数据 id 输出 `check_status`，其 `ok` / `diff` 等于映射中对应勾稽标识的结果、映射缺该标识时 `ok` 为 null，`at` 等于运行完成时间；对不在 `CHECK_BINDINGS` 中的 id 不输出 `check_status`。

**Validates: Requirements 6.3, 6.4**

### Property 8: 前端行视图判定

*For any* Instance_Entry 形状（随机组合 `current_value` / `current_values` / `value_summary` / `check_status` / `degraded` / `template_ref` / `instance_key` / 分类）与执行结果映射：执行结果有数值时计算值文本取执行结果；否则按 `current_value` → `current_values` → `value_summary` 的优先级取第一个存在的；`degraded` 为真时且仅此时有降级标签；有 `template_ref` 时且仅此时提示含「模板单元格：」；徽标类型由 `ok` 决定（true → success、false → danger、null → info）；分类为 logic_check 且无 `check_status` 时且仅此时有「页面实时计算」提示。

**Validates: Requirements 4.5, 6.6, 6.7, 7.1, 7.2, 7.3**

### Property 9: 同名种类消歧

*For any* 票据种类名称列表，消歧后的展开名称两两不同；名称只出现一次的种类保持原名；出现 M 次（M ≥ 2）的名称依次得到「（第 1 行）」至「（第 M 行）」。

**Validates: Requirements 9.2**

## Error Handling

| 场景 | 处理 | 依据 |
|---|---|---|
| 值来源读取失败 | 清单照常返回，不带 `current_value(s)` / `value_summary`，记 warning | R12.3 |
| 运行记录读取失败或 `detail` 结构异常 | 不带 `check_status`，记 warning | R12.3 |
| 最近含 D1 的运行无 `checks` 键 / 无运行 | `check_status.ok = null`，前端「未刷新」 | R6.4 |
| 页签清册读取抛数据库错误 | savepoint 回滚后走现有 `degraded_entries`，会话可继续用 | R10 |
| 单条展开失败 | 沿用现状：该条 `degraded` | 上游 design §7 |
| 绑定指向的元数据 id 被改名 | 运行时：标签回退字段名、值不挂（fail-open）；守卫打红 | R3.4 |
| `disclosure_checks` 内部异常 | 推送绑定捕获后只记 warning，不影响写入（与 `entry_warnings` 同级） | R6.1 |
| 开关关 | 不读值来源、不读运行记录，输出与现状字节一致 | R12.2 |

故障注入一律注在被测函数的下一层（替换 `_read_wp_values` 的 SQL 执行或会话 `execute`），并断言现行路径确实调用了生产函数（memory 守卫铁律）。

## Testing Strategy

- **性质测试**：后端 hypothesis，前端 fast-check。按用户偏好 `max_examples=5`（fast-check `numRuns: 5`），偏离工作流默认的 100 次，原因是用户 2026-06 明确要求降速。每个性质一个测试，注释标签 `Feature: d1-formula-center-value-and-binding-closure, Property N: …`。
- **示例 / 边界**：声明文件登记、覆盖率阈值、按 file 定位、F4 快照中性、开关关、清册 savepoint、中文 rowId、GET 不触发刷新、下钻点击。
- **变异检验**（进程内改内存文本，不碰磁盘；开发服务器热重载会读磁盘）：

| 变异 | 期望打红的守卫 |
|---|---|
| 改 `debitTotal` 求和字段 / `isPledgeWarning` 阈值 / `reconDifference` 减数（迁移来的条目） | Parity_Guard（R2.5） |
| 声明文件加一条未登记标签；登记表留一条已迁走的 id | Parity_Guard（R1.3） |
| 豁免表加入已钉 id；删一条 PIN 且不豁免 | Parity_Guard（R2.3、R2.4） |
| `BINDINGS` 某条 meta_id 改错 / 段号越界 / 字段改成不产出的名字 | 绑定守卫（R3.4、R3.5） |
| 恢复旧跳过条件（去掉 `slug not in expanded`） | P4 |
| `disclosure_warnings` 不再由 checks 派生、改一个字 | P6 |
| 页面 365 → 360；元数据 365 → 360 | GUIDANCE_PIN（R8.2、R8.3） |
| `_disambiguate` 只给第 2 行起编号 | P9 |
| 行视图把执行结果优先级放到 `current_value` 之后 | P8 |

- **集成**：SQLite 真 ORM 引擎级用例跑一次推送，断言 `detail.checks`；`load_snapshot` 用 SQLite 会话断言一次前缀查询取全值。
- **真库与浏览器**（任务 9）：写共享库前确认没有变异脚本在跑；【测试】安徽 D1 宿主底稿 449c1fc8 统一刷新 → 对账脚本统计「有记录的绑定条目」= 「有值 / 行数的条目」→ Playwright 在 `http://127.0.0.1:3030` 逐表核对计算值、徽标、下钻，控制台 0 error → `GET /formulas` 5 次取中位 → 内网地址 `http://192.168.20.60:3030` 复测一次。
- **回归口径**：`tests/formula_management`、`tests/formula_hub` 中 D1 / 推送 / 值来源相关文件，与基线 worktree 同批运行做失败集合差集（不按条数比）。已知基线红：`test_wp_formula_atomic_cas_pg`（需真 PG）、D6 coverage 3 例与 push_settings 1 例、`test_note_realign_push_restore_fence` 7 error、`test_consol_push` 3 例、INDEX 一致性 4 例。后端用例设 `DATABASE_URL=postgresql+asyncpg://…/nonexistent_iso_db`。前端 `npx vitest run` 指定文件 + `npx vue-tsc --noEmit`。

## 决策记录

| 编号 | 问题 | 选择 | 理由 |
|---|---|---|---|
| D1 | 声明文件剩余条目放哪 | 留声明文件 + 守卫内 `DECLARATION_REGISTRY` 写理由 | 把共用文件加进 `SCAN_GLOBS` 会扫到其他循环的标签 |
| D2 | 值绑定放前端还是后端 | 后端新模块 | 值来源键是后端概念，前端标签不引入后端键名 |
| D3 | 当前值读取方式 | 按 `wp:{wp_id}:` 前缀一次读 | 单底稿约 100 行；比按候选键分批 `IN` 少一类键拼接错误，parts / rows 不必预先枚举行键 |
| D4 | 生成物行尾（F15） | `.gitattributes` 加 `backend/data/formula_meta/*.json text eol=lf`；生成器不改 | 对比见下 |
| D5 | 勾稽结果来源 | 推送产出处加结构化 `checks`，实例服务只读 | 不解析中文告警文字；不在 GET 里重算 |
| D6 | 同名种类 | 全部同名行加「（第 N 行）」，不合并 | 值来源按 slug 分开记，合并会让值对不上 |

D4 对比：

| 维度 | A：`.gitattributes eol=lf` | B：生成器比较前归一换行 |
|---|---|---|
| 改动量 | 1 行，无代码 | 生成器 `--check` + `test_d1_formula_meta_gen` 字节比较两处 |
| 覆盖面 | 所有按字节读该文件的地方（`--check`、一致性测试、以后的摘要 / 哈希） | 只覆盖改过的两处，新增字节级读取方会再踩 |
| 先例 | `.gitattributes` 已有 8 条同类规则 | authz 清册曾两者都做 |
| 前提 | 索引内为 LF（生成器恒写 LF；实施时 `git ls-files --eol` 核实 `i/lf`） | 无 |
| 风险 | 已检出的工作区需对该文件重新检出一次才变 LF | 掩盖工作区真实是 CRLF 的事实 |

选 A。若核实发现索引里是 CRLF，则先 `git add --renormalize` 该文件，并在验收记录里写明。

## 提交与分支

- **基准判定**（任务 1 开始时执行一次）：`git fetch --prune`；`git merge-base --is-ancestor origin/spec/d1-formula-center-instance-driven origin/dev1.0` 为真（PR #31 已合入）⇒ 基于 `origin/dev1.0`、PR 指向 dev1.0；否则基于 `origin/spec/d1-formula-center-instance-driven`、PR 指向该分支（叠在 PR #31 上）。
- **分支**：`spec/d1-formula-center-value-and-binding-closure`。主工作区不切分支（并发会话在用，开发服务器 9980 跑在主工作区）：实现与浏览器实测在主工作区做，改动前先看 `git status` 与目标文件 diff，只动本 spec 的行。
- **提交**：在仓库根 `tmp_d1_value_binding/verify_wt` 建分离头 worktree（`git worktree add --detach … <基准>` + `git worktree lock`），按文件 / hunk 导出本 spec 改动（`git diff --binary` + `git apply --3way`，不用 `--ignore-whitespace`），worktree 内跑 `gen_d1_formula_meta.py --check`、`gen_formula_push_owned_keys.py --check`、`check_staged_tree_self_consistency.py` 与相关测试；推送 `python <主工作区>/.git-hooks/push_version.py push --branch spec/d1-formula-center-value-and-binding-closure -c "…" -c "…"`，先 `--dry-run`；推前 `git ls-remote` 核远端头与标签。批 2、批 3、收尾各一次提交推送。用完 `worktree unlock` + `remove --force` + `prune`。
- **同批约束**：改了 JSDoc 标签的提交必须带重新生成的 `d1.json`；`d1_value_bindings.py` 与两个消费方、守卫同批。

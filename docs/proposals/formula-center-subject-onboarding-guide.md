# 公式中心新科目接入指南

面向接手 D3~D7 / E1 / F 循环的开发者。按本文把一个科目从「手写静态目录 `CYCLE_SHEET_FORMULAS`」迁到「前端标签 → 元数据生成物 → 底稿实例清单 → 当前值与勾稽」。D1 应收票据是第一个接入方，D2 应收账款是第二个，D3 预收账款是第三个（2026-12-15 接入，见第六节「接入分两档」），下文示例都取自这三个科目的真实代码。

- 出处：spec [`formula-center-generalization-and-coverage`](../../.kiro/specs/_archive/206-formula-center-generalization-and-coverage/design.md)（R12；设计 C1~C12；每一步的真实做法与踩坑在 [tasks.md](../../.kiro/specs/_archive/206-formula-center-generalization-and-coverage/tasks.md) 各任务备注里）；D3 试点对本文的修订见 spec [`d3-formula-center-onboarding-pilot`](../../.kiro/specs/d3-formula-center-onboarding-pilot/design.md)（G1~G17 勘误已在本文落地）。
- D1 机制的来历与历次修复：[D1 公式管理复盘与修复方案](d1-formula-management-fix-plan-2026-12-13.md)。
- 文中数字注明了取数日期。条数、行数都会变，动手前以现扫为准。

## 一、链路总览

| 层 | 作用 | 通用模块 | 科目自己写的部分（D1 / D2） |
|---|---|---|---|
| 标签 | 公式文字、分类、所属表、表内顺序的唯一来源 | — | 前端 composable 声明正上方的 JSDoc；D1 另有声明文件 `d1FormulaDeclarations.ts` |
| 页签标签表 | 合法 `@sheet` 与表顺序 | — | `d1SheetLabels.ts` / `d2SheetLabels.ts` |
| 生成器 | 扫标签 → `backend/data/formula_meta/{code}.json` | `backend/scripts/gen/gen_formula_meta.py` | `CONFIGS["D1"]` / `CONFIGS["D2"]` |
| 科目登记 | 各层实现的登记处（字符串懒加载） | `backend/app/services/formula_hub/formula_subjects.py` | `SUBJECTS["D1"]` / `SUBJECTS["D2"]` |
| 实例服务 | 元数据 + 底稿实例 → 公式中心条目，三级回退 | `backend/app/services/formula_hub/formula_instance.py` | `d1_formula_instance.py`（页签解析 + 两个展开插件）/ `d2_formula_instance.py`（只有页签解析） |
| 值绑定 | 元数据 id ↔ 值来源键 | `formula_value_bindings.py` + `formula_values.py` | `d1_value_bindings.py` / `d2_value_bindings.py` |
| 勾稽 | 统一刷新时产出结构化勾稽，进运行记录 `detail.checks` | `formula_push/bindings/tier_a.py` 按登记调用 | `d1_disclosure_extract.subject_checks` / `d2_note_main.subject_checks` |
| 来源标签 | 值来源面板的中文项目名 | `value_source_field_names.py` | 该表里本科目一节 |
| 守卫 | 「文字 = 代码」「每条都有归宿」 | `backend/tests/formula_management/meta_parity_skeleton.py` | `test_d1_surfaced_catalog_parity.py` / `test_d2_surfaced_catalog_parity.py` |
| 接线 | `GET /api/workpapers/{wp}/formulas` | `wp_formula._build_surfaced_formulas` 按 `META_SUBJECTS` 分派 | 不用改，登记即接入 |
| 前端 | 说明列 / 来源列 / 徽标 / 独立节点 | `components/formula/formulaSurfacedRowView.ts`、`ownSheetNodes.ts` | 不用改 |

接入一个新科目，`wp_formula.py` 一行都不用改：`SUBJECTS` 里有它就走实例服务。

## 二、动手前的现状核对

每项都要现查，结果写进新科目 spec 的 design「现状 grep 确认」表。

| 查什么 | 怎么查 | 用来决定什么 |
|---|---|---|
| 静态目录条数、页签 | `CYCLE_SHEET_FORMULAS["D3"]`（`backend/app/routers/wp_surfaced_formulas.py` 汇总）；🔴 目录可能在伴生模块或主文件（D2 在 `wp_surfaced_d_catalog_d2d4.py`、D3 曾在 `wp_surfaced_d.py` 本文件），先 grep 再读（G17） | 迁标签的工作量，对账基准 |
| 「无计算」与共用页签声明 | `wp_surfaced_d.py` 的 `D3_NO_COMPUTATION_SHEETS` / `D3_SHARED_SHEETS`（D3 已退役：登记迁入 `tests/formula_management/subject_guard_registry.py`） | 守卫配置与 `SubjectSpec.shared_sheets` |
| 前端模块 | `components/workpaper/composables/use{code}*.ts`、`{code}*.ts`、`components/workpaper/{code}/`、宿主 `Gt{code}*.vue` | 生成器 `scan_globs` |
| 前端页签名归一 | 🔴 先从宿主 `currentSheet` 的计算处找归一函数（可能在独立 composable 如 `useD3SheetRouting.resolveD3SheetCode`，不一定在 `{code}Constants.ts`）；记下它的全部非编码返回值（skip / directory / 主入口 / 原名透传）与依赖；宿主 `KNOWN_HTML_SHEETS` | 后端 `resolve_{code}_sheet_code` 的移植对象——归一函数与其非编码返回值要一并移植；有没有页面自带页签（G1） |
| 页签清册 | render-config 顶层 `sheets[].sheet_name`（🔴 无 `data` 信封）；核对清单里的每张表都有条目或豁免，防止像 D2 那样到 14.2 才发现清册缺「截止测试」（G15） | `own_node_sheets` 判定与守卫覆盖面 |
| 值来源库已有键 | 只读 SQL：`formula_value_provenance` 中 `wp:{working_paper.id}:` 前缀，按 `item:row:field` 去重 | 值绑定只登记已有记录的同口径键 |
| 后端同口径函数 | `formula_hub/{code}_adjudication.py`、`{code}_value_sources.py`、`checklist_value_sources.SPECS`、`checklist_aggregates` | 哪些条目能「后端新增记录」而不是登记页面实时 |
| 既有勾稽 / 告警 | `formula_push` 的 `_HUB_NOTE_MAIN` 登记、`{code}_note_main.warnings` / `tb_gap`；🔴 **先比两侧口径**——页面与后端同名核对可能口径不同（D3：页面试算表差异按账龄合计、后端推送告警按性质合计），口径不同就不能复用（G12） | Check_Producer 能复用哪些取数 |
| 既有 parity 守卫 | `backend/tests/formula_management/test_{code}_surfaced_catalog_parity.py` | 判据迁入骨架，`FORMULA_PIN` 数据可直接搬 |

宿主底稿 id 用 `working_paper.id`，不是 `wp_index.id`（`checklist-responses` 端点与值来源键都用前者）。

## 三、接入步骤

### 第 1 步 标签

公式文字只写在执行它的前端声明正上方，不另写目录。生成器只解析 `/** … */` 注释块，不解析函数体；块后紧跟的 `const` / `let` / `function` 就是挂点（`_DECL_RE` 以 `\s*` 开头，composable 函数体里缩进的 `const x = computed(…)` 也能挂）。

| 标签 | 必填 | 写法 |
|---|---|---|
| `@formula` | 是 | 公式文字；一个注释块可写多组，每组以 `@formula` 开头 |
| `@name` | 是 | 项目名；并列多个值时用「 / 」分段，段号对应值绑定的 `part` |
| `@category` | 是 | `取数` / `计算` / `logic_check` |
| `@sheet` | 是 | 页签标签表里的键；可写多个（逗号、顿号分隔或重复 `@sheet`） |
| `@id` | 是 | 小写字母数字，以 `.` 或 `-` 连接，本科目内唯一；约定 `{code}-{表号}.{英文短名}`，附注用 `note.*` |
| `@order` | 否 | 表内序号，按 10 递增留空位；同表重复即报错，跨表可重复 |
| `@source` | 否 | 给审计师看的说明；结尾「（函数名）」会被公式中心说明列拆进悬浮提示。说明正文不得含标识符，函数名只放结尾全角括号组（守卫 `source_identifier_problems`；白名单术语如 TB / AJE / SUM 与模板单元格地址如 I20 放行） |
| `@owner` | 否 | 页面上执行这条公式的模块；缺省 = 标签所在文件名。只写一个模块名（写「A / B」守卫的 owner 判据找不到模块） |
| `@symbol` | 否 | 缺省 = 块后紧跟的声明名；声明文件里必须显式写 |
| `@template` | 否 | 模板单元格公式（单独成 `template_ref` 字段） |
| `@expand` | 否 | 展开维度名，必须在本科目 `GenConfig.expands` 里（D1：`noteType` / `agingSegment`；D2 无） |

D2 示例（`composables/useD2FormulaEngine.ts`）：

```ts
/**
 * 周转天数 = 365 / 周转率
 *
 * @formula 365 ÷ 周转率
 * @name 应收账款周转天数
 * @category 计算
 * @sheet D2-5
 * @id d2-5.turnover-days
 * @order 20
 * @source 周转天数（calculateTurnoverDays）
 * @owner useD2Analysis
 */
export function calculateTurnoverDays(turnoverRate: number): number {
```

D1 按票据种类展开的示例在 `composables/d1AdjudicationModel.ts` 的 `readD1CategoryAmounts` 上方（`@expand noteType`）。

**声明文件**：只在挂不到声明上时用，例如 `d1-4.net-provision` 的执行函数 `calcSourceEclProfitLoss` 在 G 循环共用的 `gCycleSourceEcl.ts`，不在 D1 扫描范围内（不把共用文件加进扫描范围，免得扫到别的循环的标签）。声明文件条目必须写 `@symbol` 与 `@owner`，并在守卫的 `DECLARATION_REGISTRY` 里逐条写理由。文件名用 `{code}FormulaDeclarations.ts`，放在 `composables/` 下让 `{code}*.ts` 扫描覆盖。D2 迁移时 61 条全部找到了挂点，没有声明文件。

🔴 **优先挂本科目调用点，声明文件降为最后选择**（G5）：共用模块（如 D3 的 `natureAgingDiff`、`templateChangeRate`）里的函数不要被引导去声明文件——把标签贴在本科目调用它的位置，`@symbol` / `@owner` 指共用函数与模块。声明文件只留给「扫不到也挂不到」的条目。

**后端实现条目**（G6）：来源是 `formula_hub` 后端模块的条目（如 D3-3「已审批调整带入明细」）没有前端挂点，owner 判据无法按前端方式通过。做法：在本科目声明文件里写条目，`@owner backend:app.services.formula_hub.d3_adjustment_bringin`（`backend:` 前缀）、`@symbol` 写后端属性名；守卫侧在 `BACKEND_OWNED` 登记该 id（骨架按它跳过前端闭包判据，改验后端模块路径可解析、属性存在）。骨架的 `backend_owned_problems` 判据见第五节。

**从静态目录迁**：D2 用一次性脚本读 `CATALOG["D2"]` 列出说明里的函数名与声明位置，再按「表、序号 → 文件、声明、id」逐条贴（`@formula` / `@name` / `@category` / `@source` 逐字取旧目录，`@order` 按旧目录表内顺序）。贴标签只加注释，不改代码，保留文件原行尾。🔴 **先扫漏**（G8）：「表全覆盖」对账只查表有条目，查不出表内漏登（D3-1 的试算表差异两条、D3-7 的异常汇总/覆盖率两条都是扫漏才出来的）——写一次性脚本列「D3 composable 导出 ∩ 被 D3 页面使用 ∩ 未被旧目录说明引用」的 computed / 函数，逐个判定是否公式；判定为公式的候选新增条目先贴标签（用户确认前可回退），对账时单列。🔴 **说明正文先逐字迁、对账确认后再整理**（G14）：旧目录说明句中可能含函数名（骨架的「说明正文不露标识符」判据会打红），迁移时先逐字保留让对账可比，对账通过后单列一批把句中标识符挪到结尾「（函数名）」括号组。两版附注各写一条相同条目的（G7），合并为一条挂两个 `@sheet`（或 `附注上市、附注国企` 逗号分隔），对账时预期「仅旧有 1 条 = 附注国企合并」。

验收：

```powershell
.venv\Scripts\python.exe backend/scripts/gen/gen_formula_meta.py --subject D2 --check
```

标签有错 exit 1 并给出文件与行；漂移 exit 2 并点名新增 / 删除 / 改动的 id。

### 第 2 步 页签标签表与生成器配置

1. 新建 `composables/{code}SheetLabels.ts`，导出 `{CODE}_SHEET_LABEL_MAP`（页签键 → 默认 sheet 名）。键就是合法 `@sheet`，键的先后就是生成物的表顺序。目录、科目主入口不挂公式，不进表。宿主的 `KNOWN_HTML_SHEETS` 改为由它派生——🔴 按宿主现有集合派生并断言前后相等（G3），目录键可能叫 `directory` 不是 `目录`，主入口键要从表里删掉（G2：标签表已存在时复用；主入口 / 目录键删掉并逐个核消费方回退等值；其他导出不动）。
2. 在 `backend/scripts/gen/gen_formula_meta.py` 的 `CONFIGS` 加一项：

```python
"D2": GenConfig(
    subject="D2",
    scan_globs=(
        "components/workpaper/composables/useD2*.ts",
        "components/workpaper/composables/d2*.ts",   # 覆盖标签表与声明文件
        "components/workpaper/d2/**/*.ts",
        "components/workpaper/d2/**/*.vue",
        "components/workpaper/GtD2AccountsReceivable.vue",
    ),
    sheet_labels_file="components/workpaper/composables/d2SheetLabels.ts",
    sheet_map_name="D2_SHEET_LABEL_MAP",
    expands=(),
    output=META_DIR / "d2.json",
),
```

`scan_globs` 必须覆盖标签表文件，否则报「读不到 … D2_SHEET_LABEL_MAP」。标签迁移前可以先 `--write` 出空生成物 `{"version": 1, "entries": []}`，让不带 `--subject` 的 `--check` 保持 0；读取方对空文件等同没有文件。

验收：

```powershell
.venv\Scripts\python.exe backend/scripts/gen/gen_formula_meta.py --subject D2 --write
.venv\Scripts\python.exe backend/scripts/gen/gen_formula_meta.py --check
.venv\Scripts\python.exe backend/scripts/gen/gen_d1_formula_meta.py --check
```

不带 `--subject` 依次处理全部科目，任一出错返回非 0。D1 的旧入口 `gen_d1_formula_meta.py` 是薄包装，D1 输出必须不变。生成物按「表 → `@order` → id」排序、无时间戳、恒写 LF。

### 第 3 步 科目登记

在 `formula_subjects.SUBJECTS` 加一项。各层实现一律写「模块路径:属性名」字符串，用时 `resolve` 懒加载：`formula_push.rules` 与 `checklist_*` 都 import 本模块，import 时不能拉起实例服务。本模块只许依赖标准库与 `formula_meta`。

| 字段 | 含义 | D1 | D2 |
|---|---|---|---|
| `code` | 科目代号 = 底稿编码 = 生成物文件名大写 | `"D1"` | `"D2"` |
| `sheet_resolver` | 页签名 → 子表编码 | `d1_formula_instance:resolve_d1_sheet_code` | `d2_formula_instance:resolve_d2_sheet_code` |
| `shared_sheets` | 与另一张表共用条目的映射 | `app.routers.wp_surfaced_d1:D1_SHARED_SHEETS` | `app.routers.wp_surfaced_d:D2_SHARED_SHEETS` |
| `expand_plugins` | 展开插件对象 | `NOTE_TYPE_PLUGIN`、`AGING_PLUGIN` | `()` |
| `facts_loader` | 读 checklist 算插件事实；None = 不读 | `d1_formula_instance:facts_loader` | `None` |
| `bindings` | `SubjectBindings` | `d1_value_bindings:SUBJECT_BINDINGS` | `d2_value_bindings:SUBJECT_BINDINGS` |
| `check_producer` | `subject_checks(entries, tb_rows)`；None = 无勾稽 | `d1_disclosure_extract:subject_checks` | `d2_note_main:subject_checks` |
| `item_prefixes` | 值来源条目前缀（来源标签按它找科目；守卫查跨科目撞键） | `("D1-",)` | `("D2-",)` |
| `own_node_sheets` | 页面自带、不在页签清册里、要单独成节点的非编码表 | `()` | `("截止测试",)` |

`own_node_sheets` 的效果：这些表不归审定表 `{code}-1` 节点，全册顺序排在编码表之后、附注之前；实例清单不按页签清册过滤它们；`GET /formulas` 响应带 `own_nodes`（`wp_surfaced_presets.own_nodes_block`），前端 `ownSheetNodes.ts` 据此在左树宿主底稿下补节点。

验收：

```powershell
$env:DATABASE_URL='postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/nonexistent_iso_db'; ..\.venv\Scripts\python.exe -m pytest tests/formula_hub/test_formula_subjects_registry.py -q
```

（cwd = `backend`）。守卫逐项 `resolve` 登记路径、用 ast 断言纯模块只 import 标准库、断言跨科目 `(条目, 字段)` 不相交。

### 第 4 步 页签解析与展开插件

**页签解析**：`resolve_{code}_sheet_code` 逐行移植前端的页签名归一函数（D2 移植 `d2Constants.normalizeD2SheetName`；D3 移植 `useD3SheetRouting.resolveD3SheetCode` 连 skip 判定一起），判定顺序必须与前端相同。用例照搬前端契约（D2：`__tests__/d2SheetRouting.spec.ts` 的输入输出表 → `tests/formula_hub/test_d2_sheet_code.py`）。JS 正则与 Python 的差异要对齐：无 `m` 标志的 `$` 只认串尾 ⇒ Python 用 `\Z`；JS `\d` 只认 ASCII ⇒ 加 `re.ASCII`。🔴 必做用例「每个默认名经前端归一回到自己的键」（G4）——标签表默认名（如「（国有企业）」）可能不被路由认出，先修路由（D3 加了「国有」关键字）再生成。页签解析前后端一致性用性质测试钉住：前端 fast-check 生成页签名算期望写夹具 JSON，后端逐条重放断言相等（D3：`generateD3SheetCodeParity.spec.ts` + `test_d3_sheet_code_parity.py`）。

```python
_CODE_RE = re.compile(r"D2(?:-\d+)?[A-Z]?\Z|D2A\Z", re.ASCII)
```

**展开插件**（只在条目要按实例维度展开时写；D2 没有）：实现 `formula_instance.ExpandPlugin`。

```python
@dataclass(frozen=True)
class _AgingPlugin:
    name: str = EXPAND_AGING          # = 元数据 @expand

    def instances(self, meta, sheet, snap) -> list[Instance]:
        segments = snap.facts.get("aging_segments") or ()
        if not segments:
            raise ValueError("项目账龄配置没有生效段")   # 抛错 ⇒ 该条回退 degraded
        return [Instance(key, label) for key, label in segments]
```

契约：
- 输出只依赖 `meta`、`sheet`、`snap.facts`，不读值与勾稽；事实在 `facts_loader` 里读（每步 `begin_nested` 保存点，读失败只回滚保存点）。
- `Instance(key, suffix, description=None, has_value=True)`：`key` 进稳定 id `{code}:{表}:{元数据 id}:{key}`；`has_value=False` 的实例不挂值（D1「未识别种类」）。
- 抛错或 `@expand` 未登记 ⇒ 该条按元数据原样出一条 `degraded: true` + warning，其他条目不受影响。

验收：`tests/formula_hub/test_formula_instance_expand_contract.py`（插件契约性质）、`test_formula_instance_own_node.py`（独立节点）。

### 第 5 步 值绑定

新建 `formula_hub/{code}_value_bindings.py`，只依赖标准库与 `formula_value_bindings`。它是本科目「元数据 id ↔ 值来源键」的**唯一**登记，导出 `BINDINGS`、`CHECK_BINDINGS`、`REALTIME`、`SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS)`。

值来源键 = `wp:{wp_id}:{item}:{row}:{field}`。`Binding.row` 四种写法：

| `row` | 形状 | 公式中心显示 | 例子 |
|---|---|---|---|
| `"_aggregate"`（`AGGREGATE_ROW`） | 单值；一条元数据登记多条即多段 | 当前值 / 多段值 | `Binding("d1-12.pledge-ratio", "D1-pledge-rows", AGGREGATE_ROW, "pledgeRatio", unit="ratio")` |
| 固定行（如 `"total"`） | 同上 | 同上 | `Binding("d2-2.prior-audited", "D2-detail-rows", "total", "priorAudited", labels_source=False)` |
| 含 `{k}` 的模板 | 按实例键取值，配合 `@expand` | 每个实例一个值 | `Binding("d1-1.gross-from-d1-2", "D1-adj-rows", "gross-{k}", "current-unadj", labels_source=False)` |
| `"*"`（`EACH_ROW`） | 逐行，任意 row | 「N 行」，下钻看明细 | D2-9 `shouldProvision` |
| `"{前缀}*"` | 逐行，只认该前缀的 row | 同上 | `Binding("d1-1.net-value", "D1-adj-summary", "net-*", "current-aud", labels_source=False)` |

其余字段：`part`（对应 `@name` 按「 / 」分的段号）、`label`（多段显示名覆盖）、`unit`（`None` 金额 / `"ratio"` 百分比 / `"bool"` 是否 / `"count"` 笔数，按整数显示）、`labels_source`。

**`labels_source`**：为 True 时来源标签取该元数据 `name`（按段）；写入方自己拼标签的条目（如 `D1-adj-rows`、D2 全部）写 False。同一 `(条目, 字段)` 只能有一条 `labels_source=True`。

**登记原则（宁缺勿造）**：

🔴 **绑定前先读写入方的跳过条件**（G10）：写入方对某些列为 0 不写记录（如 D3 明细 AJE / RJE 非 0 才记、账龄缺段按 0 不写），固定段绑定会「时有时无」——只绑总会写的字段，或接受段可缺席并在绑定注明。写入方跳过条件看 `{code}_value_sources` 的记录函数与 `ZERO_OMITTED` 类登记。

| 条目情况 | 处理 |
|---|---|
| 值来源库已有同口径记录 | 登记绑定 |
| 无记录，但后端已有同口径函数 | 写入方新增记录 + 登记绑定，并用前端真函数生成对拍夹具逐值断言 |
| 两侧取数后端都有的逻辑审核 | 新增勾稽（第 6 步）+ `CHECK_BINDINGS` |
| 只有前端实现 | 进 `REALTIME`，写理由；后端不另写一份实现 |
| 有记录但只是分子 / 分母拿不到 | 不绑，写进 `REALTIME` 理由（D2-7 覆盖比例、D2-12 质押比例） |

D1 按此口径：84 条 = 值绑定 45 + 只有勾稽绑定 11 + `REALTIME` 28，三者不相交。D2 本期只做第一行与一条勾稽：61 条 = 值绑定 13 + 勾稽绑定 1 + `REALTIME` 47。

**写入方**：新记录加在原写入方旁（D1：`d1_value_sources.summary_records` / `detail_total_records`、`checklist_d1_totals.py`、附注 `d1_note_value_sources.py`），新条目前缀登记进该写入方的清理前缀（`prune_prefixes` / `PRUNE_EXTRA_ITEMS`），否则旧键删不掉。附注类只写本项目模板那一版（上市或国企）。

**来源标签中文**：字段没有元数据名时，从 `value_source_field_names.FIELD_NAMES[条目][字段]` 取中文名；新字段必须登记，否则标签回落英文字段名，守卫 `test_value_source_labels_chinese.py` 打红。原子名、口径说明里不要带英文字段名。

**对拍夹具**（B 类新增值）：照 `components/workpaper/composables/__tests__/generateFormulaMetaParityFixture.spec.ts` 写本科目生成器，挂载页面真 composable 取值（与打开页面同序），写 `backend/tests/fixtures/formula_meta_value_parity_{code}.json`（条目排序、LF、无时间戳）；后端 `tests/formula_hub/test_{code}_meta_value_parity.py` 逐值断言 `== round(页面值, 位数)`。对拍不等且一时对不齐的值降为 `REALTIME` 并写差异。

```powershell
$env:UPDATE_FORMULA_META_PARITY='1'; npx vitest run src/components/workpaper/composables/__tests__/generateFormulaMetaParityFixture.spec.ts
```

（cwd = `audit-platform/frontend`；不设该变量只比对不写盘。）

验收：`test_d2_value_bindings.py` 的判据照搬——绑定的元数据 id / 段号 / 勾稽 id 都在生成物里、每条绑定在真实底稿已有键里有记录（键清单钉在测试里）、组装出的单值 / 多段 / 行数正确。

### 第 6 步 勾稽

在本科目已有的取数模块里加 `subject_checks(entries, tb_rows) -> list[CheckResult]`，登记到 `SubjectSpec.check_producer`。`tier_a.entry_checks` 按登记调用，传入推送已取的试算表附注行（`note_direct.code_note_rows`，与告警同一取法），每项补 `wp_code` 写进运行记录 `detail.checks`。公式中心 `GET` 只读最近一次含本科目底稿的已完成运行，不触发刷新。

🔴 **签名限制与两种替代**（G9）：勾稽签名 `(entries, tb_rows)` 不带项目事实（账龄段、项目配置），推送路径的附注取数也不传账龄段（D3 `warnings(entries, tb_rows, segments=())`）——需要项目事实的「按账龄」勾稽改走两条路：①值记录（写入方在刷新时算好，值绑定挂显示）；②REALTIME（页面实时算，公式中心只显示徽标语义）。两侧都有的核对再做成勾稽。

`CheckResult = {check_id, ok, diff, message, warn}`：

- `diff` = 元数据公式文字的**左侧 − 右侧**（D2 `d2-1.tb-check`「审定合计 − 试算平衡表数(1122)」⇒ `diff = 原值审定合计 − 试算表 1122`）。判定型勾稽（没有差额）`diff=None`，前端徽标显示「不一致」。
- `warn`：本 spec 起新增的勾稽一律 `warn=False`，只进运行记录与公式中心，不新增告警；运行告警文字是对外契约，由原 `warnings()` 出，改前改后逐字一致。
- 一侧取不到数（`tb_rows` 为 None、无对应科目行、明细没有行）⇒ 不产出，不猜 0。

```python
return [{"check_id": CHECK_TB_GAP, "ok": ok, "diff": diff, "warn": False,
         "message": f"D2-1 原值审定合计（{name}）{mine:,.2f} 与试算表 1122 {tb:,.2f} {verdict}"}]
```

然后 `CHECK_BINDINGS = {"d2-1.tb-check": "d2.tb_gap"}`。勾稽标识的值与产出模块常量（`CHECK_TB_GAP`）一致，守卫断言两边相等。

验收：每个勾稽一组「一致 / 不一致 / 一侧缺数」用例；SQLite 引擎级用例真跑本科目推送，断言 `detail.checks` 含该勾稽、`detail.warnings` 文字不变（D2：`test_d2_value_bindings.py`；D1：`test_d1_subject_checks_c9.py`、`test_d1_push_run_checks.py`）；方向性质照 `test_d1_subject_checks_direction_properties.py`。

#### 勾稽设计性空洞（宁缺勿造，非漏做）

🔴 **现状（2026-12-20 现扫）**：82 科中仅 18 科有 `*_extra_checks.py` 勾稽产出，其余 46 科勾稽为 0。这**不是遗漏，是宁缺勿造的设计空洞**——勾稽要求两侧数据都真实存在（审定数 + 试算表/明细行），很多科目真库没有明细行或审定数据，硬造勾稽=假绿（判据铁律：取不到值就不产出）。

典型空洞科目：K2~K13 中多科（真库无明细行）、G7~G14 部分科、M/N 系部分科。**判断标准**：某科该做勾稽吗？先查真库 `checklist_responses` / `trial_balance` 有没有对应数据——没有就先不做，等真实项目录入审定数后再补（照 D1/D4 先例：先留 REALTIME 或空勾稽，真库有数据后转正）。

**不要做的**：①为了「覆盖率好看」给无数据科目硬造勾稽（假绿）②把 REALTIME 页面现算强行搬成后端勾稽（两侧口径不一致会误报）。**该做的**：真实项目授权刷新后复扫值来源覆盖，有数据支撑的科目再补勾稽。

### 第 7 步 守卫

把本科目 `test_{code}_surfaced_catalog_parity.py` 改成读生成物、判据全部调骨架 `meta_parity_skeleton.py`。🔴 科目专有判据保留，改读元数据（G16）——骨架之外的科目专有判据（如 D3 的 `REMOVED_SYMBOLS` 幽灵符号、O 列起算口径）不删，改为从生成物四字段取数据；本文件其余部分只留数据表与用例外壳：

```python
CFG = sk.SubjectGuardConfig(
    subject="D2",
    workpaper_dir=WP,                       # 前端 components/workpaper
    sheet_tab=SHEET_TAB,                    # 页签 → 页面组件（含独立节点表，如 截止测试 → d2/D2TabCutoff.vue）
    host=HOST,                              # 宿主组件
    shared_modules=frozenset(SHARED),       # 只「定义」不算在用的共用模块
    cross_table_containers=CROSS_TABLE_CONTAINERS,   # 每张表都引用的容器（宿主、crossSheet），不算进「有计算」
    no_computation=D2_NO_COMPUTATION,       # 无计算表 → 理由
    shared_sheets=D2_SHARED_SHEETS,
    declaration_file=None,                  # 有声明文件时写相对仓库根路径
)
```

数据表：`FORMULA_PIN`（元数据 id → [(公式文字片段, 代码片段, 定位)]，定位缺省取条目 `symbol` / `file`）、`PIN_EXEMPT`、`DECLARATION_REGISTRY`、`GUIDANCE_PIN`（页面编制提示里的口径常数）、`PIN_COVERAGE_MIN = 0.9`。全部写字面量（可被 `ast.literal_eval` 读）。旧守卫若按「(文件, 符号, 片段)」登记，片段原样搬到对应 id 下。

骨架判据见第五节守卫清单。绑定完备性一条最容易漏：

```python
def test_every_meta_entry_bound_or_registered_realtime():
    assert sk.binding_completeness_problems("D2", META, REALTIME) == []
```

「无计算」登记从 `wp_surfaced_d.py` 搬进守卫模块；搬之前 grep 全仓 import（D2 的 `D2_NO_COMPUTATION_SHEETS` 还被 `test_d0_surfaced_catalog_exemption.py` import，改成从守卫模块取别名）。

验收：守卫全绿；进程内变异（第六节「变异只改内存」）至少覆盖——PIN 一条算式改常数、「无计算」登记一张有计算的表、`REALTIME` 删一条 / 放进一个已绑定 id、PIN 删到覆盖率低于 0.9，各自打红并点名 id。

### 第 8 步 对账

| 对账 | 做法 | 通过标准 |
|---|---|---|
| 新旧目录 | 旧目录输出（照抄 `wp_formula` 静态目录分支）vs 生成物经 `static_entries` 的输出，比 `(row_code, sheet_codes, row_name, formula, formula_category, formula_description, formula_source)` 与全册顺序 | 差异逐条列进对账报告并写原因，**经用户确认**后才删旧目录。D2：56 / 56 条 0 差异，另补截止测试 5 条单列 |
| 先改的科目不变 | 改动前采集 D1 / D2 生成物字节副本、`GET /formulas`（开关开 / 关）、值来源标签、最近运行 `detail.checks`、`{code}_note_main.warnings` 五场景内存快照，改动后再采集逐字节比 / 逐字重放 | 只有运行 id / 时间这类预期差异。告警快照重放的坑：快照 inputs 是扁平化 kwargs（`entries_D3-det-rows` = 原始 JSON 字符串，写入方内部自行解析），重放时保留字符串原样，提前 parse 成 list 会走空数据假绿（D3 实踩） |
| 真库统一刷新 | 写共享库前备份（第六节），统一刷新后统计「绑定中有记录的 id」与「公式中心带值的 id」；轮询注意 refresh_notes 长阶段可能 >10 分钟，轮询脚本按 ≥15 分钟给足（D3 实测 attempt 2 耐久接管后成功） | 两集合相等；每个勾稽绑定都有 `check_status` 且与 `detail.checks` 的 ok / diff 一致；`detail.warnings` 不出现新勾稽 |
| 性能 | 预热 1 次后 `GET /api/workpapers/{wp}/formulas` 5 次 | 中位 < 300 ms（D1 / D2 实测 100~170 ms） |
| 浏览器 | Playwright 打开 `http://127.0.0.1:3030` 的公式中心，逐表核对单值 / 多段 / 行数、勾稽徽标、说明列悬浮「实现：…」、来源列「{表}页面计算」、下钻；再在内网 `http://192.168.20.60:3030` 复测一次 | 页面与 API 逐行一致，控制台 0 error |

统一刷新：`POST /api/projects/{project_id}/formula-hub/refresh`，轮询 `GET /api/projects/{project_id}/formula-hub/refresh/{job_id}`，状态在 `data.job.status`。

### 第 9 步 开关与旧目录退役

- 开关：`backend/app/core/config.py` 的 `FORMULA_INSTANCE_SUBJECTS`（逗号分隔，大小写不敏感，2026-12-15 默认 `"D1,D2,D3"`）。D1 另受 `D1_INSTANCE_CATALOG_ENABLED` 约束，任一关即关。
- 三级回退（`formula_instance.surfaced`）：

| 情况 | 输出 |
|---|---|
| 开关关 | 元数据原样，不读库 |
| 开关开，但实例读不到或组装出错 | 元数据原样，每条 `degraded: true` + warning |
| 元数据读不出 / 内容损坏 | `[]` + warning |
| 单条 `@expand` 未登记或插件抛错 | 只这一条 `degraded` |

- 退役同一批提交：删静态目录段（D2 删了 `wp_surfaced_d_catalog_d2d4.py` 的 `D2_SECTION` 与 `wp_surfaced_d.py` 的导入；D3 直接删 `wp_surfaced_d.py` 本文件的 `CATALOG["D3"]` 段——🔴 目录可能在伴生模块或主文件，先 grep 实际位置（G17））、开关默认值加入本科目、生成物、守卫改写。「无计算」登记同步迁入 `tests/formula_management/subject_guard_registry.py`，其余守卫改从它取别名。`D{n}_SHARED_SHEETS` 保留，实例服务要读。
- 退役后 grep `CATALOG["{code}"]`、`CYCLE_SHEET_FORMULAS["{code}"]`、`{CODE}_SECTION` 应只剩文档。

## 四、验收清单

后端命令 cwd = `backend`，前缀 `$env:DATABASE_URL='postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/nonexistent_iso_db';`（隔离库名，防止测试写共享库）。

| # | 项 | 命令 / 证据 |
|---|---|---|
| 1 | 生成物与标签一致，全部科目 | `..\.venv\Scripts\python.exe scripts/gen/gen_formula_meta.py --check` exit 0 |
| 2 | D1 旧入口输出不变 | `..\.venv\Scripts\python.exe scripts/gen/gen_d1_formula_meta.py --check` exit 0 |
| 3 | 推送拥有键生成物不漂移 | `..\.venv\Scripts\python.exe scripts/gen/gen_formula_push_owned_keys.py --check` exit 0 |
| 4 | 科目登记可解析、纯模块无第三方 import、跨科目不撞键 | `..\.venv\Scripts\python.exe -m pytest tests/formula_hub/test_formula_subjects_registry.py -q` |
| 5 | 本科目守卫（第五节全部判据） | `..\.venv\Scripts\python.exe -m pytest tests/formula_management/test_d2_surfaced_catalog_parity.py -q` |
| 6 | 值绑定、勾稽、引擎级推送 | `..\.venv\Scripts\python.exe -m pytest tests/formula_hub/test_d2_value_bindings.py -q` |
| 7 | 来源标签全中文 | `..\.venv\Scripts\python.exe -m pytest tests/formula_hub/test_value_source_labels_chinese.py tests/formula_hub/test_value_source_labels_chinese_properties.py -q` |
| 8 | 回归差集为 0 | 基线 worktree 与改动后同批跑 `tests/formula_management`、`tests/formula_hub` 全量 + `tests/test_formula_push*.py` + `tests/test_note_direct_binding.py`，按失败集合做差集，新增红为 0 |
| 9 | 前端 | cwd = `audit-platform/frontend`：`npx vitest run src/components/formula` 与本科目相关 spec；`node --max-old-space-size=40960 node_modules/vue-tsc/bin/vue-tsc.js --noEmit` 按（文件, 错误码）与基线比新增 0 |
| 10 | 行数门 | `git diff --cached --name-only \| ..\.venv\Scripts\python.exe scripts/check/check_file_size.py --staged --files-from -` exit 0 |
| 11 | 暂存树自洽 | `..\.venv\Scripts\python.exe scripts/check/check_staged_tree_self_consistency.py` exit 0 |
| 12 | 真库与浏览器 | 第 8 步对账表全部通过，报告与截图存 `tmp_<任务名>/` |

hypothesis `max_examples=5`、fast-check `numRuns: 5`（用户要求降速）。vue-tsc 不加内存参数会 OOM。

## 五、守卫清单

| 判据 | 骨架函数 | 抓什么 |
|---|---|---|
| 函数在用 | `cited_symbol_problems` | 条目引用的函数 / `symbol` 不在该表页面的 import 闭包里（剔注释、只 import 不调用都算不在用）；幽灵函数 |
| 实现在 owner 模块 | `owner_problems` | `@owner` 模块里找不到 `@symbol` |
| 文字 = 代码 | `pin_fragment_problems` | `FORMULA_PIN` 钉的公式片段与代码片段任一侧变了；PIN 登记的 id 已不在元数据 |
| PIN 覆盖率 | `pin_coverage_problems` | 「计算 / logic_check 且 formula 含运算符」的候选里被钉住的比例 < 0.9；`PIN_EXEMPT` 过期 |
| 页面常数 | `guidance_problems` | 编制提示里的口径常数（365、50%、0.005…）与元数据 formula 只改了一边 |
| 声明文件登记 | `declaration_problems` | 声明文件条目与 `DECLARATION_REGISTRY` 不一致、缺显式 `@owner` / `@symbol` |
| 表全覆盖 | `sheet_coverage_problems` | 页签标签表里的表既没条目也没登记「无计算」 |
| 「无计算」可证伪 | `no_computation_hits` | 登记为无计算的表，页面闭包里引用了本科目引擎函数 |
| 说明不露标识符 | `source_identifier_problems` | `@source` 去掉结尾全角括号组后，说明正文仍含英文标识符（函数名只能放在结尾括号组；白名单术语与单元格地址放行） |
| 绑定完备性 | `binding_completeness_problems` | 元数据 id 既无值绑定、也无勾稽绑定、也不在 `REALTIME`；`REALTIME` 里放了已绑定 id、失效 id 或空理由 |

骨架之外的守卫：

| 守卫 | 抓什么 |
|---|---|
| `test_formula_subjects_registry.py` | 登记路径写错、纯模块 import 第三方、跨科目 `(条目, 字段)` 撞键 |
| `test_formula_meta_gen_config.py` | 生成器 `--check` 漂移、不指定科目遍历全部、`@expand` 白名单按科目 |
| `test_value_source_labels_chinese.py` / `test_value_source_labels_chinese_properties.py` | 来源标签、口径说明、原子名含英文标识符（白名单 TB / AJE / RJE / ECL / CAS / MUS / SQL / PDF / LLM / API / UUID） |
| `test_{code}_meta_value_parity.py` | 后端新增值与前端真函数不同值 |
| `test_formula_instance_switch_fallback.py` | 开关组合、三级回退、GET 不触发刷新、故障后同一会话仍可查询 |
| `test_formula_instance_own_node.py` / `test_own_nodes_block.py` | 独立节点的归属、排序、清册豁免、响应声明 |

## 六、接入分两档

一个科目不必一次全量接入。按投入产出分两档，D1 全档、D2 第一档+一条勾稽、D3 第一档+B1/B2 两条写入方：

| 档 | 内容 | 必做项 | 验收口径 |
|---|---|---|---|
| 第一档（机制接入） | 让公式中心显示本科目的条目、当前值与勾稽徽标 | 页签标签表 + 归一（C1）；生成器配置与页签解析；标签迁移与对账；科目登记；值绑定（已有记录的 id）；守卫改写；旧目录退役与开关；真库与浏览器实测 | 验收清单 1~12；带值 id 集合 = 绑定中有记录 id 集合；中位 < 300ms |
| 第二档（覆盖面加深） | 后端新增写入方与值、展开插件、独立节点 | B 类写入方（新键 + 清理前缀 + 对拍夹具逐值断言）；`@expand` 插件；`own_node_sheets` | Property 性质测试全过 + 变异打红；对拍夹具逐值相等 |

D1 / D2 / D3 档位与数字（2026-12-15 现状）：

| 科目 | 档位 | 元数据条数 | 值绑定 | 勾稽绑定 | REALTIME | 展开插件 | 声明文件条目 |
|---|---|---|---|---|---|---|---|
| D1 | 全档（第一档 + 第二档） | 84 | 45 | 11 | 28 | `noteType` / `agingSegment` 2 个 | 少量（大部分已搬回挂点） |
| D2 | 第一档 + 一条勾稽 | 61 | 13 | 1 | 47 | 无 | 0 |
| D3 | 第一档 + B1/B2 写入方 | 33 | 11（第一档 6 + 第二档 5） | 0（勾稽改走值记录 / REALTIME） | 22 | 无（账龄段随项目配置） | 1（D3-3 后端实现条目） |

新科目起步建议：第一档全做（验收清单可全绿），第二档按值来源现扫的缺口逐项评估 ROI 后再加——每项写明改动文件数 / 收益 / 风险再动手。

## 七、常见坑

| 坑 | 后果 | 做法 |
|---|---|---|
| 生成物行尾 | `--check` 用原始字节比对，CRLF 检出即漂移 | `.gitattributes` 已有 `backend/data/formula_meta/*.json text eol=lf`；新科目生成物自动覆盖。新增其他字节比对的生成物（如对拍夹具）若会被比字节，也要登记 `eol=lf` |
| 另写一份公式目录 | 文字与代码漂移（D2-7、D3-3-1 都出过引用已删函数的幽灵条目） | 标签贴在执行代码正上方；静态目录对账通过即删，不保留回退副本 |
| 声明文件当默认去处 | 条目离代码远，改算式不会有测试红（D1 初版 33 条在声明文件里，后来几乎全部搬回） | 只在挂不到声明时用，逐条登记 `DECLARATION_REGISTRY` 写理由，显式 `@owner` / `@symbol` |
| 值映射写两份 | 两边不一致（D1 曾有「值来源键 → id」与「id → 值来源键」两张表，已对不上） | 只在 `{code}_value_bindings.py` 登记；来源标签反查与公式中心取值都从它派生 |
| 全零不记录 | 页面显示 0.00、公式中心显示「—」，审计师以为没算 | 写入方算出 0 也要写记录；「宁缺勿造」指没有数据来源时不造值，不是 0 不写 |
| 勾稽方向反了 | 差额符号与公式文字相反，审计师按差额去调会调反 | `diff` = 元数据公式左侧 − 右侧；性质测试 + 「取反」变异打红 |
| 新勾稽带出告警 | 运行告警文字变了，对外契约破坏 | 新勾稽 `warn=False`；告警快照改前改后逐字比 |
| 离屏执行器产物过期 | 改了本科目前端计算后统一刷新的 `refresh_notes` 报 `HeadlessRefreshUnavailable`（按源文件 sha256 判定） | cwd = `audit-platform/frontend` 跑 `node node_modules/vite/bin/vite.js build --config tools/headless-disclosure/vite.config.ts`，再刷新 |
| 共享库测试数据不还原 | 污染【测试】项目，后续对账失真 | 写前备份该底稿全部 checklist 键，备份里不存在的键标「原来无」；还原 = 写回备份值 + 删掉「原来无」的键，再跑一次统一刷新。PUT 前先 GET 合并，禁止对未确认存在的键整键覆盖（曾把 D3 654 行种子冲成 2 行）；确认没有变异脚本在跑再写 |
| 热重载不跑迁移、实测读到旧代码 | 新迁移不落库；改完代码立刻实测可能还是旧 worker | 本机制不需要迁移；若新科目要迁移，全量重启 `start-dev.bat`。真库实测前查 `/api/health` 的 `reload` 时间晚于改动文件 mtime |
| 变异写了磁盘 | 并发会话与热重载读到被改的源文件；脚本超时后 `finally` 还原有延迟 | 变异只改内存：读源码、替换、`exec` 成新模块或换模块属性；先断言替换靶点恰好命中一次，跑完比 sha256 证明磁盘未改 |
| 参考副本行尾 | `git show <提交>:<路径>` 拷出的参考副本在 Windows（`core.autocrlf=true`）检出为 CRLF，按 `\n` 切分与 sha256 校验失败 | 读参考副本先 CRLF → LF 再比；文件头写来源提交号与原文 sha256 |
| `check_file_size.py --staged` 不传清单 | 退回全仓扫描，读不到未暂存文件的暂存内容而报错 | 传位置参数或 `--files-from -`（第四节第 10 项） |
| 页面自带 HTML 页签被滤掉 | 宿主自带的页签（D2「截止测试」）不在 render-config 页签清册里，实例清单按清册过滤会把它的条目全滤掉；ACNR 目录也没有它，左树没节点 | 登记 `SubjectSpec.own_node_sheets`：清册不过滤、单独成节点、响应带 `own_nodes` |
| `wp_formula.py` 行数 | 白名单基线 1461、上限 1534（基线 × 1.05），2026-12-14 已是 1534 行，零余量 | 接新科目不改它（`META_SUBJECTS` 自动分派）；必须加逻辑时放伴生模块（如 `formula_management/wp_surfaced_presets.py`）。E1 内嵌目录 `_E1_SHEET_FORMULAS` 迁出后能腾出行数 |
| 守卫只 import 不调用也算在用 | 判据假绿 | 骨架已剔注释与 import 行再判；自写判据同样处理 |
| 用 `wp_index.id` 调 checklist 接口 | 404 | 一律用 `working_paper.id` |

## 八、其他科目接入清单

> **2026-12-17 全量收口**：spec `formula-center-subject-rollout` 批 1~8 已把下表 D4~N5 全部 88 码接入第一档（前端 JSDoc 标签 → 生成物 `formula_meta/{c}.json` → `subject_guard_registry` 守卫）。本表状态列为现扫收口态；「未接 standard_suite」指守卫保持 3 用例态（页签清单 ↔ 宿主分发键 / 默认页签名 resolve 回环 / 无值来源记录不得登记绑定），接线会暴露幽灵条目 / NO_COMPUTATION 伪证 / PIN 定位失败等**预存数据缺陷**，修复留待各批 HANDOFF（G 系见 `tmp_formula_center_rollout/HANDOFF3_G_TAIL_20261217.md` 步骤 B/C，同型问题 H/I/J/K/L/M/N 通用）。接入状态明细（88 码逐科）见 `.kiro/specs/formula-center-subject-rollout/tasks.md` 各批备注。

### 8.1 接入状态总表（2026-12-17）

| 批次 | 科目 | 条数（元数据） | 值绑定 | 实测 | 守卫态 |
|---|---|---|---|---|---|
| 批 1 | D4 / D5 / D6 / D7 | 56 / 22 / 36 / 30 | 10 / 10 / 10 / 9 | ✅ 真库+浏览器（2026-12-16） | parity + standard_suite 接线 |
| 批 2 | E1 / F1 / F2 / F3 / F4 / F5 | 56 / 53 / 47 / 41 / 56 / 49 | 1 / 3 / 0 / 0 / 0 / 0 | ✅ E1/F1 真库（真实项目无记录显示「无值」属预期） | parity（旧守卫已随退役改写） |
| 批 3 | G1~G14 | 合计 280（G7 68 最大） | 全部 ()（共享库 0 键） | 无写入方，显示页面实时计算 | 3 用例态，未接 standard_suite |
| 批 4 | H1~H10 | H1 100 / 合计 468 | H1 3 条（15 键）；H2~H10 ()（0 键） | H1 真库+浏览器（2026-12-17，开关缺陷见 8.3）；H2~H10 无写入方 | 3 用例态，未接 standard_suite |
| 批 5 | I1~I6 / J1~J3 | I1 59 / J1 42 / J3 0 | 全部 ()（0 键） | 无写入方，显示页面实时计算 | 3 用例态，未接 standard_suite |
| 批 6 | K1~K13 | K1 103 / K8 58 | 全部 ()（0 键） | K1 浏览器全 REALTIME 徽标（2026-12-17） | 3 用例态，未接 standard_suite |
| 批 7 | L1~L8 / M1~M10 / N1~N5 | L1 / M / N 各若干 | 全部 ()（0 键） | L1 真库全 REALTIME（2026-12-17） | 3 用例态，未接 standard_suite |
| 批 8 | D2 / D3 第二档 | D2 61 条系；D3 33 条 | D2 勾稽 1→3 / REALTIME 47→45 | D2 守卫 165 passed | 已接（沿用既有 spec 链路） |

值来源写入方现状（共享库 2026-12-17 现扫，design 2026-12-16 同口径）：D4 56 / D5 32 / D6 49 / D7 71 / E1 6 / F1 6934 / H1 15 键；G/I/J/K/L/M/N 全部 0 键（宁缺勿造，绑定表留空、条目全登记 REALTIME 中文理由）。

### 8.2 原静态目录对照（2026-12-14 现扫，历史存档）

静态目录与前端模块数为 2026-12-14 现扫（`CYCLE_SHEET_FORMULAS` 汇总在 `backend/app/routers/wp_surfaced_formulas.py`）；值来源条数是 2026-12-12 在【测试】安徽各宿主底稿实测，接入前以现扫为准。**下表 D4~D7 / E1 / F1~F3 旧静态目录已随各批退役**，仅 D2 / F2~F5 备注保留参考价值。

| 科目 | 静态目录（页签 / 条） | 值来源现状 | 前端模块 | 已有 parity 守卫 | 顺序与注意 |
|---|---|---|---|---|---|
| ~~D3~~ **✅ 已接入（2026-12-15）** | ~~9 / 30~~ 已退役；元数据 33 条（实例前缀 `D3:`） | `d3_value_sources`（62 项）+ B1 合计重算 H/O/T + B2 性质−账龄差额 | `useD3*.ts` 23 个、`d3/`、`GtD3PrepaidAccounts.vue` | 有（已改读元数据） | 已完成，spec `d3-formula-center-onboarding-pilot`；本指南 G1~G17 勘误来源 |
| D7 | 9 / 23 | `d7_value_sources`（68 项）+ `checklist_aggregates` D7-3 / D7-7 | `useD7*.ts` 20 个、`d7/`、`GtD7ContractLiabilities.vue` | 有 | 第 1 批 |
| E1 | 15 / 46（内嵌在 `wp_formula.py` 的 `_E1_SHEET_FORMULAS`，另有 E1-1 动态叶子取数条目） | `checklist_value_sources.SPECS["E1"]`（E1-2 / E1-6）+ `linkage_e1` | `useE1*.ts` 20 个、`e1/`、`GtE1MonetaryFund.vue` | 有 | 第 2 批：迁出内嵌目录腾出 `wp_formula.py` 行数；动态叶子条目保留为非元数据条目 |
| D4 | 29 / 47 | `d4_value_sources`（42 项）+ D4-19 / 14 / 17 / 18 检查表值 | `useD4*.ts` 27 个、`d4/`、`GtD4OperatingRevenue.vue` | 有 | 第 2 批：页签多，`@sheet` 与页签解析工作量大 |
| D6 | 10 / 36 | `d6_linkage_parts` 审定表模型（53 项）+ D6-6 聚合 | `useD6*.ts` 21 个、`d6/`、`GtD6ContractAssets.vue` | 有 | 第 2 批 |
| D5 | 6 / 20 | `d5_linkage_parts` 审定表模型（26 项）+ `SPECS["D5"]`（D5-4） | `useD5*.ts` 17 个、`d5/`、`GtD5ReceivablesFinancing.vue` | 有 | 第 2 批 |
| F1 | 7 / 30 | `checklist_f1_sources`（经 `f_cycle_registry` 登记） | `useF1*.ts` 18 个、`f1/`、`GtF1Prepayment.vue` | 有 | 第 3 批 |
| F3 | 4 / 18 | `checklist_f3_sources` | `useF3*.ts` 18 个、`GtF3NotesPayable.vue`（无 `f3/` 目录） | 无 | 第 3 批：利息 ÷360 是票据惯例，PIN 要钉住，勿「统一」成 365 |
| F2 | 10 / 43（F2-1 灰度时为动态条目） | `checklist_f2_sources` | `useF2*.ts` 114 个、`f2/`、四个宿主 `GtF2Inventory*.vue` / `GtF2StocktakeBundle.vue` | 有 | 最后：先定 F2-1 动态条目是否进元数据；四个引擎有同名函数，`@owner` 要写准 |

F 循环值来源写入方已在 `formula_hub/f_cycle_registry.py` 注册（F1 / F2 / F3）；F4、F5 有静态目录（3 / 15、4 / 19）但无值来源写入方，不在本清单。每个科目接入另立 spec，design 先做第二节现状核对。

### 8.3 收口时发现的开关缺陷（已修，2026-12-17）

`backend/app/core/config.py` 的 `FORMULA_INSTANCE_SUBJECTS` 默认值只含 D1~D7 + K + L + M + N（批 1/6/7 加了），**漏了批 2 的 E1/F1~F5、批 3 的 G1~G14、批 4 的 H1~H10、批 5 的 I1~I6/J1~J3**。后果：这些科目 `instance_on()` 返回 False ⇒ 公式中心出「元数据原样」（开关关分支，不读实例、不过滤页签、不带值、无 value_hint）——真库探针实测 H1 100 条 / E1 56 条 / F1 57 条全部无值无徽标，K1 / L1（在列表里）则 103 / 30 条全带 REALTIME 说明，行为差异与此完全吻合。绑定链路本身已用本地 `build_entries` 复现验证正常（H1 快照喂 15 键即出 `value_summary.count=3`）。

**已修（2026-12-17）**：32 科已按批顺序补进默认串（`E1,F1~F5,G1~G14,H1~H10,I1~I6,J1~J3`，默认串共 82 科），一行配置改动 + 注释。复测（本地链路探针 `tmp_formula_center_rollout/_probe_t9_fix.py`，共享库只读取值键喂 `build_entries`，不依赖 9980 服务旧默认值）：H1 15 键 → 1 条带值（`h1-1.adjudication-from-detail`）+ 99 条 REALTIME hint；E1 3 键 → 3 条带值（e1-2 三条）；F1 3478 键 → 7 条带值（f1-2×4 / f1-5 / f1-6×2），三科 `instance_on()` 均为 True，全部通过。守卫 `formula_management -k "instance_catalog_switch or rollout"` + `test_formula_subjects_registry` + `test_rollout_instance_catalog_switch` + `test_formula_instance_switch_fallback` 共 109 passed，`formula_hub -k switch` 63 passed。H1 浏览器带值显示复测待服务重启后随收尾批做。

## 九、提交与推送

- 走工作分支 + PR 合入 dev1.0，不直推 dev1.0。主工作区有并发会话时，在 `tmp_<任务名>/verify_wt`（分离头、`git worktree lock`）按文件导入本批改动再提交。
- 同批约束：改了 JSDoc 标签的提交必须带重新生成的生成物；绑定数据、写入方、守卫同批；旧目录删除、生成物、守卫改写、开关默认值同批。
- 推送：

```powershell
$env:PYTHONIOENCODING='utf-8'; python D:/GT_plan/.git-hooks/push_version.py push --branch <工作分支> -c "D3 接入公式元数据机制" -c "D3 公式中心显示当前值与勾稽" --dry-run
```

  去掉 `--dry-run` 正式推。推前 `git ls-remote origin refs/heads/<工作分支>` 核远端头；不设 `PYTHONIOENCODING` 时 pre-push 打印 ✅ 在 gbk 控制台报错被判失败。

### 判据表补注（2026-12-19 F-3 批）

- **多宿主科目**：`SubjectGuardConfig.host` 支持传元组（一层闭包并集，F2 四宿主先例）。
- **第四态「待搬标签」**：`pending_tag_migration`（表 → 理由）。页面闭包有共享引擎真实计算、
  但 @formula 标签未搬、元数据无条目的表登记于此。反证伪：这些表**必须**命中引擎函数，命中为空即红；
  搬完标签生成条目后须把键移出（`sheet_coverage_problems` 会点名「待搬表已有条目」）。
  仅三态覆盖不到的过渡期科目用；能直接搬标签就不要登记第四态。

# 公式中心机制通用化与 D1 覆盖面 · 设计

## Overview

本设计只写「怎么做」，需求见 requirements.md（R1~R13）。分三批交付：

- **批 1 通用化（D1 行为不变）**：抽出 Subject_Registry、通用生成器、通用实例服务（展开插件）、通用值绑定 / 值组装 / 勾稽读取、通用开关、通用守卫骨架；D1 原模块保留为薄门面（既有测试与调用方不改 import）。验收口径是 D1 四项对账逐字节相同：`d1.json`、`GET /formulas` 输出、值来源标签、推送运行记录 `detail.checks`。
- **批 2 覆盖面（以 D1 为准）**：按 C9 逐条清单补值绑定、写入方新增同口径记录、新增勾稽；其余登记 Realtime_Registry；全循环值来源标签中文化；说明 / 来源列不露代码标识符。
- **批 3 D2 接入**：D2 静态目录迁为 JSDoc 标签 + `d2.json`，静态目录退役，接通用实例服务、已有值绑定、一条 TB 勾稽，守卫改用骨架；最后写接入指南。

## 现状 grep 确认（2026-12-13，HEAD = origin/dev1.0 = 8379a4d10）

| 事项 | 现状 | 对设计的影响 |
|---|---|---|
| 工作区 | dev1.0，未提交 18 个文件：D1 值来源中文标签（`checklist_aggregates._D1_FIELD_NAMES`、`test_d1_value_source_labels_chinese.py`）、0 显示（`panels/sourceValueFormat.ts`）、`Binding.unit`、`FormulaHubPanel` / `formulaSurfacedRowView` 改动；左栏 sheet 识别由另一会话在改 | 任务 1 先把这批走 PR 合入 dev1.0 作基线 |
| 生成器 | `scripts/gen/gen_d1_formula_meta.py`：`SCAN_GLOBS` 6 条只扫 D1；`SHEET_LABELS_FILE`、`_LABEL_MAP_RE` 写死 `D1_SHEET_LABEL_MAP`；`EXPANDS=("noteType","agingSegment")`；`OUTPUT_PATH` 写死 `d1.json`；被 `test_d1_formula_meta_gen.py`、`test_d1_instance_catalog_guards.py` 以模块属性引用；CI / 钩子未直接调用 | 通用化后保留同名薄包装，模块属性不变 |
| 元数据读取 | `formula_meta.py` 已按 `wp_code` 参数化（`meta_index` / `meta_name` / `meta_formula`） | 不改 |
| 生成物 | `formula_meta/` 只有 `d1.json`，84 条：计算 50 / logic_check 29 / 取数 5；`expand`：noteType 3（`d1-1.gross-from-d1-2`、`d1-1.bad-debt-from-d1-4`、`d1-4.note-type-subtotal`）、agingSegment 1（`note.soe-portfolio-aging`）；`source` 字段 78/84 以「（函数名）」结尾；`.gitattributes` 已有 `formula_meta/*.json eol=lf` | 说明列拆分见 C11 |
| 实例服务 | `d1_formula_instance.py` 497 行。D1 专有：`resolve_d1_sheet_code` / `_SHEET_KEYWORDS`、`_sheet_order`（`^D1-(\d+)$`）、`WP_CODE`、`META_PATH`、`InstanceSnapshot` 的 `note_kinds` / `d14_note_kinds` / `unclassified` / `aging_segments`、`_expand_one` 内联两种展开、`_note_type_upstream`、`_latest_d1_checks`（按 `wp_code=="D1"`）、`surfaced_for_wp`。通用：`_canonical_sheets`、`_placement`、`stable_id`、`_entry`、`_plan`、`static_entries`、`degraded_entries`、`manifest_sheet_codes`（除 resolver）、`_read_wp_values`、`_project_year` | 通用部分搬进 `formula_instance.py`，D1 专有部分成为 D1 Subject 定义 |
| 值绑定 / 组装 | `d1_value_bindings.py` 121 行：25 条 `Binding` 覆盖 18 个元数据 id，`CHECK_BINDINGS` 2 条；`Binding.row` 只支持 `_aggregate` / `{k}` 模板 / `*`；`d1_formula_values.py` 117 行 | 绑定数据留在 D1 模块，`Binding` 类型与组装逻辑通用化；`row` 增加前缀通配（C4） |
| 来源标签 | `checklist_aggregates._field_label(item, field)`：`label_ref` 命中取元数据名，否则查 `_D1_FIELD_NAMES`（11 个 D1 字段），再否则**原样返回英文字段名**；全循环逐行记录（`_row_records` L167 / L191）都走它 | 字段中文名改为全循环登记（C10） |
| 英文标签实例 | D6-6 `f"D6-6 检查比例 · {direction}"`、`f"检查金额 Σ{field}"`；D2-12 原子「风险已转移 riskTransferred」「保留控制 controlRetained」；D7-3「借贷差额 balanceDiff」；F1 原子「期初未审数 priorUnadjusted」等（`checklist_f1_sources.py` 全部原子）；F2 / F3 同型；D2-9 / D2-10 / D4-14 / D4-17/18 / D4-19 / D5-4 / E1-2 / E1-6 逐行字段经 `_field_label` 回落为英文 | 现守卫正则只认驼峰，漏 `debit` / `ratio_end` 这类小写词 ⇒ 守卫判据扩大（C10） |
| 勾稽 | `tier_a.entry_checks` 写死 `if self.wp_code != "D1": return []`；`_HUB_NOTE_MAIN` 已给 D2~D7 等登记 `warnings(entries, tb_rows)`；`d2_note_main.tb_gap` / `gap_reason` 产出 D2 审定表与试算表对不上的文字 | Check_Producer 按 Subject 登记，签名对齐 `(entries, tb_rows)` |
| 公式中心接线 | `wp_formula.py` 1532 行（白名单基线 1461，上限 1534）；D1 分支 3 行（L624~626），D2 走 else 分支的 `CYCLE_SHEET_FORMULAS` | D1 分支换成按登记科目分派，净增 0 行 |
| 开关 | `config.py` `D1_INSTANCE_CATALOG_ENABLED: bool = True` | 兼容保留（C6） |
| D2 静态目录 | `CATALOG["D2"]` 在 `wp_surfaced_d_catalog_d2d4.py`，14 个页签键 56 条（计算 33 / 取数 8 / logic_check 15），`来源` 列全是 composable 名（17 种）；`D2_NO_COMPUTATION_SHEETS={"D2A"}`、`D2_SHARED_SHEETS={"附注国企":"附注上市"}` 在 `wp_surfaced_d.py` | 迁成标签后删 D2 段 |
| D2 前端 | composable `useD2*.ts` 34 个 + `d2*.ts` 10 个；页面 `d2/*.vue` 26 个；宿主 `GtD2AccountsReceivable.vue`；页签名归一 `d2Constants.normalizeD2SheetName`（有 `d2SheetRouting.spec.ts` 契约）；**没有** D2 页签标签表（D1 的 `D1_SHEET_LABEL_MAP` 对应物），宿主内有私有 `D2_SHEET_MAP` / `KNOWN_HTML_SHEETS` | 新建 `d2SheetLabels.ts`（C8） |
| D2 守卫 | `test_d2_surfaced_catalog_parity.py` 278 行：`SHARED`、`SHEET_TAB`（16 个页签）、`CROSS_TABLE_CONTAINERS`、`FORMULA_PIN`（按文件 + 符号）、四条判据 | 判据迁入骨架，读元数据而非静态目录 |
| D2 值来源 | 底稿 992e4d27 的 wp 域 324 条：`D2-adj` 17、`D2-bd` 15、`D2-detail-rows` 21、`D2-ecl-migration-matrix` 4、`D2-ecl-single-rows` 4、`D2-factoring-rows` 3、`D2-pledge-rows` 2、`D2-vc-current-rows` 5、`note-sync` 253 | 批 3 只做已有记录的绑定 |
| D1 值来源 | 底稿 449c1fc8 的 wp 域 92 条：`D1-adj-rows` 24、`D1-memo-rows` 28、`D1-entry-rows` 12、`D1-interest-rows` 6、`D1-pledge-rows` 6、`D1-ecl-*` 6、`D1-cat-rows` 3、`D1-bd-*` 4、`D1-sampling-vouching-rows` 3；无 note 域 | C9 逐条清单的依据 |
| 后端同口径函数 | `d1_disclosure_extract.adjudication_totals`（各种类与 `grossTotal` / `provisionTotal` 的期初期末未审 / 调整 / 审定）、`bad_debt_totals`、`summary_rows`、`build_pledged / endorsed / transfer / reversal / writeoff_rows / movement`、`_class`；`linkage_d1.read_category_amounts`、`bad_debt_row_amounts`（含审定）、`derive_note_type_rows` | B 类条目复用这些函数，不新写口径 |
| 对拍夹具 | `tests/fixtures/checklist_value_parity_d1.json` 由 `generateChecklistParityFixture.spec.ts` 用前端真函数生成（含时间戳，重生成会产生无关 diff） | 新夹具不写时间戳（C9） |
| 前端行视图 | `formulaSurfacedRowView.ts` 只在注释提到 D1，判定对所有只读投影行通用 | 只扩函数，不改判定 |

## Architecture

```mermaid
flowchart LR
  subgraph 前端
    T1[D1 composable JSDoc] --> G
    T2[D2 composable JSDoc] --> G
    L1[d1SheetLabels.ts] --> G
    L2[d2SheetLabels.ts 新] --> G
  end
  G[gen_formula_meta.py\n按 Subject 配置] --> M1[(d1.json)] & M2[(d2.json)]
  REG[formula_subjects.py\nSubject_Registry] --> I[formula_instance.py\n通用实例服务]
  P1[D1 插件 noteType / agingSegment] --> REG
  B[formula_value_bindings.py\nBinding + 组装] --> I
  BD1[d1_value_bindings 数据] --> B
  BD2[d2_value_bindings 数据] --> B
  FN[value_source_field_names.py\n全循环字段中文名] --> W[Value_Source_Writer]
  W --> P[(formula_value_provenance)]
  CP[Check_Producer 按 Subject] --> E[formula_push engine] --> R[(formula_push_run.detail.checks)]
  M1 & M2 --> I
  P --> I
  R --> I
  I --> API[GET /formulas surfaced]
  API --> RV[formulaSurfacedRowView.ts] --> D[FormulaManagerDialog 模板绑定]
  SK[meta_parity_skeleton.py] --> GD1[D1 守卫] & GD2[D2 守卫]
```

## Components and Interfaces

### C1 Subject_Registry（R2.1、R4.1、R5.1）

新模块 `backend/app/services/formula_hub/formula_subjects.py`，只依赖标准库，各层实现用「模块路径:属性名」字符串登记、用时懒加载（`formula_push.rules` 与 `checklist_*` 都会 import 它，不能拉起实例服务）：

```python
@dataclass(frozen=True)
class SubjectSpec:
    code: str                                  # "D1"
    sheet_resolver: str                        # "app.services.formula_hub.d1_formula_instance:resolve_d1_sheet_code"
    shared_sheets: str                         # "app.routers.wp_surfaced_d1:D1_SHARED_SHEETS"
    expand_plugins: tuple[str, ...] = ()       # ("…d1_formula_instance:NOTE_TYPE_PLUGIN", "…:AGING_PLUGIN")
    facts_loader: str | None = None            # 读 checklist 后算插件所需事实；None = 不读 checklist
    bindings: str = ""                         # "…d1_value_bindings:SUBJECT_BINDINGS"
    check_producer: str | None = None          # "…d1_disclosure_extract:subject_checks"
    item_prefixes: tuple[str, ...] = ()        # 本科目值来源条目前缀（("D1-",)；守卫用来查跨科目撞键）

SUBJECTS: dict[str, SubjectSpec] = {"D1": …, "D2": …}   # D2 在批 3 加入
META_SUBJECTS = frozenset(SUBJECTS)                       # 读元数据生成物的科目
def meta_path(code) -> Path                               # = formula_meta.meta_path
def resolve(dotted: str) -> Any                           # importlib + getattr，带 lru_cache
```

生成器侧配置（扫描范围等）只在前端相关的生成器配置里（C2），后端登记不重复写。

### C2 通用元数据生成器（R1）

- `backend/scripts/gen/gen_formula_meta.py`：现 `gen_d1_formula_meta.py` 的解析逻辑原样搬入，模块级常量改为 `GenConfig` 字段：

```python
@dataclass(frozen=True)
class GenConfig:
    subject: str                     # "D1"
    scan_globs: tuple[str, ...]
    sheet_labels_file: str           # 相对 FRONTEND_SRC
    sheet_map_name: str              # "D1_SHEET_LABEL_MAP"
    expands: tuple[str, ...]         # 本科目合法 @expand
    output: Path                     # BACKEND/data/formula_meta/{subject.lower()}.json
CONFIGS: dict[str, GenConfig] = {"D1": …}   # 批 3 加 D2
def scan_sources(sources, config=CONFIGS["D1"]) -> ScanResult
def main(argv) -> int       # --subject D1|D2（缺省 = 全部）、--write / --check
```

- `_LABEL_MAP_RE` 由 `sheet_map_name` 现编；错误文字里的「D1」「D1_SHEET_LABEL_MAP」改为取配置值（D1 配置下文字不变）。
- `gen_d1_formula_meta.py` 变成薄包装：`from gen_formula_meta import *` 后把 `SCAN_GLOBS` / `SHEET_LABELS_FILE` / `OUTPUT_PATH` / `EXPANDS` 绑定为 D1 配置值，`scan_sources` / `collect_sources` / `main` 默认 D1。既有两个测试文件不改 import。
- 等价验证：改动前把 `d1.json` 存为 `tmp_formula_center_generalization/d1_before.json`，新生成器 `--subject D1 --check` 返回 0，且性质 P1 用参考副本对比扫描结果。
- 跨科目 id 不冲突：id 只要求在本 Subject 内唯一（`formula_meta` 按 `wp_code` 取文件，公式中心稳定 id 带 Subject 前缀）。

### C3 通用实例服务与展开插件（R2、R5.2~R5.4）

新模块 `backend/app/services/formula_hub/formula_instance.py`，承接 `d1_formula_instance.py` 的通用部分：

```python
@dataclass(frozen=True)
class Instance:
    key: str                      # 实例键（slug / 段 key / UNCLASSIFIED_KEY）
    suffix: str                   # 项目名后缀
    description: str | None = None
    has_value: bool = True        # False ⇒ 不挂值（未识别种类）

class ExpandPlugin(Protocol):
    name: str                                                   # = 元数据 @expand
    def instances(self, meta, sheet: str, snap: "Snapshot") -> list[Instance]: ...   # 抛错 ⇒ 该条 degraded

@dataclass(frozen=True)
class Snapshot:
    subject: str
    wp_id: str
    sheets: frozenset[str]
    facts: Mapping[str, Any] = {}            # 插件事实（D1：note_kinds / d14_note_kinds / unclassified / aging_segments）
    values: Mapping[str, Any] = {}
    checks: Mapping[str, Any] | None = None
    checks_at: str | None = None

def build_entries(spec, meta, snap, *, sheet_codes_of=None) -> list[dict]
def static_entries(spec, meta, *, sheet_codes_of=None) -> list[dict]
def degraded_entries(spec, meta, *, sheet_codes_of=None) -> list[dict]
async def load_snapshot(db, spec, wp_id, project_id, meta, *, sheet_loader=None) -> Snapshot
async def build_for_wp(db, spec, wp_id, project_id, *, meta=None, sheet_loader=None) -> list[dict]
async def surfaced_for_wp(db, wp, subject: str) -> list[dict]        # wp_formula 接线入口
```

- `_sheet_order` 通用化为 `^{code}-(\d+)$`；`_placement` 用 `{code}-1`；`stable_id` 用 `{code}:`；`manifest_sheet_codes` 接收 `spec.sheet_resolver`；`_latest_checks(db, project_id, year, code)` 由 `_latest_d1_checks` 改参数（筛 `detail.wp[].wp_code == code` 与 `checks[].wp_code == code`）。
- 未注册的 `expand` ⇒ `_plan` 现有的单条回退分支（`degraded: true` + warning），R2.3。
- `load_snapshot` 顺序与 savepoint 同现状：清册 → `facts_loader`（D1 读 checklist + 账龄配置）→ 年度 → 值来源 → 运行记录，每步 `begin_nested`。`facts_loader=None` 的科目（D2）不读 checklist。
- **D1 门面**：`d1_formula_instance.py` 保留 D1 专有代码（`resolve_d1_sheet_code`、`note_type_facts`、`_disambiguate`、`NoteKind`、两插件 `NOTE_TYPE_PLUGIN` / `AGING_PLUGIN`、`facts_loader`），并重导出旧名：`InstanceSnapshot`（工厂函数，接受旧关键字参数 `note_kinds=` 等，转成 `Snapshot(facts=…)`）、`build_entries(meta, snap)`、`static_entries`、`degraded_entries`、`build_for_wp`、`load_snapshot`、`surfaced_for_wp(db, wp, *, instance)`、`stable_id`、`load_meta`、`candidate_value_keys`、`_latest_d1_checks`、`_read_wp_values`、`manifest_sheet_codes`（测试 patch 点保持可用；patch 点若在门面上，门面函数内部调用通用模块时传入可替换的依赖，任务内逐个核对 `tests/` 中 `monkeypatch.setattr(fi, …)` 的目标）。
- noteType 插件：原 `_expand_one` 中 noteType 分支原样搬入（D1-4 用 `d14_note_kinds`、其余用 `note_kinds`、末尾追加未识别种类 `has_value=False`、同名说明追加「D1-2 有 M 行同为…」）；agingSegment 插件：无生效段抛 `ValueError`（现状语义）。

### C4 通用值绑定与值组装（R3）

- `backend/app/services/formula_hub/formula_value_bindings.py`（标准库）：`Binding`（字段同现状，含 `unit`）、`SubjectBindings(bindings: tuple[Binding,…], check_bindings: Mapping[str,str])`、`build_indexes`、`label_ref(subject, item, field)`、`bindings_for(subject, meta_id)`、`value_shape(subject, meta_id)`。`row` 新增前缀通配：`"{前缀}*"`（如 `"net-*"`）属逐行形状，只匹配以该前缀开头的 row；`"*"` 语义不变。
- `d1_value_bindings.py` 保留 `BINDINGS` / `CHECK_BINDINGS` 数据与 `ADJ_ROWS_KEY`，新增 `SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS)`；旧函数 `label_ref(item, field)` / `bindings_for(meta_id)` / `value_shape(meta_id)` 作为 `subject="D1"` 的包装保留。
- `formula_values.py`：`attach_values(entry, subject, meta_id, wp_id, instance_key, values, *, name)`、`attach_check(entry, subject, meta_id, checks, at)`、`single_value_key(subject, …)`；`d1_formula_values.py` 保留旧签名包装。逐行形状的 `value_key_prefixes` 对前缀通配取 `wp:{wp}:{item}:{前缀}`。
- `_field_label(item, field)` 改为：由 `item` 前缀在 `SUBJECTS[*].item_prefixes` 中找 Subject → `label_ref(subject, …)` → 元数据名；否则查 C10 的字段中文名表；都没有时原样返回字段名（运行时 fail-open，守卫打红）。

### C5 通用勾稽（R4、R9）

- Check_Producer 签名：`subject_checks(entries: Mapping, tb_rows: list[dict] | None) -> list[CheckResult]`，`CheckResult = {check_id, ok, diff, message, warn}`。`warn` 缺省 True；本 spec 新增的勾稽一律 `warn=False`。
- D1：`d1_disclosure_extract.subject_checks(entries, tb_rows)` = `disclosure_checks(responses)` + C9 的 C 类新勾稽；`disclosure_warnings` 改为只派生 `warn` 为真的项 ⇒ 告警文字不变（R4.2、R9.3）。
- D2：`d2_note_main.subject_checks(entries, tb_rows)` 产出 `d2.tb_gap`（审定表合计审定 − 试算表审定，先期末后期初，容差 0.005；`tb_rows` 为空或模型无数不产出），`warn=False`，`warnings()` 不改。
- `tier_a.entry_checks` 的 `if self.wp_code != "D1"` 换成：`spec = SUBJECTS.get(self.wp_code)`，有 `check_producer` 就调用，传入 `self._last_tb_data` 换算的 `code_note_rows(...)`（与 `entry_warnings` 同一取法）；结果补 `wp_code`。`engine.py` 已按 `getattr(binding, "entry_checks", …)` 调用，不改。
- `attach_check` 规则不变；`diff=None` 的勾稽（判定型）前端徽标文字为「不一致」（C11）。

### C6 开关与接线（R5）

- `config.py` 新增 `FORMULA_INSTANCE_SUBJECTS: str = "D1,D2"`（逗号分隔，大小写不敏感），保留 `D1_INSTANCE_CATALOG_ENABLED`。判定：`instance_on(code) = code in 解析后的集合 and (code != "D1" or D1_INSTANCE_CATALOG_ENABLED)`。批 1 默认值为 `"D1"`，批 3 D2 对账获批后改为 `"D1,D2"`。
- `wp_formula._build_surfaced_formulas`：D1 分支 3 行换成

```python
    from app.services.formula_hub.formula_instance import META_SUBJECTS, surfaced_for_wp
    if base in META_SUBJECTS:  # 读元数据生成物的科目：开关开 = 底稿实例清单，关 = 元数据原样
        return out + await surfaced_for_wp(db, wp, base)
```

  行数不变（1532）。D0 函证分支仍在前面；D2 进入本分支后 else 分支取 `CYCLE_SHEET_FORMULAS["D2"]` 不再发生。
- 三级回退沿用 `surfaced_for_wp` 现有结构，只把 `load_meta()` 换成按 Subject 读。

### C7 通用守卫骨架（R6）

新文件 `backend/tests/formula_management/meta_parity_skeleton.py`（非测试模块，供各科目守卫 import）。从 `test_d1_surfaced_catalog_parity.py` 抽出纯函数并按 `SubjectGuardConfig` 参数化：

```python
@dataclass(frozen=True)
class SubjectGuardConfig:
    subject: str
    workpaper_dir: Path                     # 前端 components/workpaper
    sheet_tab: Mapping[str, str]            # 页签 → 页面组件
    host: str
    shared_modules: frozenset[Path]         # 只「定义」不算在用
    cross_table_containers: frozenset[str]
    no_computation: Mapping[str, str]
    shared_sheets: Mapping[str, str]
    declaration_file: str | None
def definition_block(cfg, symbol, file) -> str
def pin_candidates(meta) -> set[str];  def pin_coverage_problems(meta, pin, exempt) -> list[str]
def guidance_constant_in(text, const) -> bool;  def guidance_problems(cfg, meta, pin) -> list[str]
def declaration_problems(cfg, meta, registry) -> list[str]
def coverage_problems(cfg, meta) -> list[str]          # 表全覆盖 + 无计算可证伪
def binding_completeness_problems(subject, meta, realtime) -> list[str]   # R6.4
```

D1 守卫把本地实现换成调用骨架，`FORMULA_PIN` / `PIN_EXEMPT` / `DECLARATION_REGISTRY` / `GUIDANCE_PIN` 数据与阈值原样保留；改前后对同一工作树跑 `-k d1` 用例名集合与结果相同。D2 守卫见 C8。

### C8 D2 接入（R7）

1. **页签标签表**：新建 `audit-platform/frontend/src/components/workpaper/composables/d2SheetLabels.ts`，导出 `D2_SHEET_LABEL_MAP`（键 = 宿主 `KNOWN_HTML_SHEETS` 去掉目录 / D2 主入口后的页签：D2A、D2-1~D2-13、附注上市、附注国企、截止测试；值 = 默认 sheet 名）；宿主 `KNOWN_HTML_SHEETS` 改为由它派生（1 行）。生成器 D2 配置：`scan_globs = ("components/workpaper/composables/useD2*.ts", "components/workpaper/composables/d2*.ts", "components/workpaper/d2/**/*.ts", "components/workpaper/d2/**/*.vue", "components/workpaper/GtD2AccountsReceivable.vue")`、`expands = ()`。
2. **标签迁移**：一次性脚本 `tmp_formula_center_generalization/d2_tag_draft.py` 读 `CATALOG["D2"]`，按说明里的函数名与来源 composable 定位声明，输出待贴标签草稿（`@formula` = 公式、`@name`、`@category`、`@sheet`、`@id d2-{表号}.{英文短名}`、`@order` 按原目录顺序 10、20…、`@source` = 原说明、`@owner` 仅当原来源与所在文件名不同时写）；人工逐条贴到声明正上方。没有可依附声明的（页面模板内联、跨表容器）放 `composables/d2FormulaDeclarations.ts` 并登记 `DECLARATION_REGISTRY`。
3. **对账**（R7.3）：脚本 `tmp_formula_center_generalization/d2_reconcile.py` 在开关关（元数据原样）与旧目录两种输出间按 `(row_code, sheet_codes, row_name, formula, formula_category, formula_description, formula_source)` 与顺序逐条比较；差异写 `d2_reconcile.md`，每条给原因（如来源列由组合名改为文件名）请用户确认后才删旧目录。
4. **后端**：`d2_formula_instance.py`（D2 Subject 定义）只含 `resolve_d2_sheet_code`（`normalizeD2SheetName` 的移植，用例照搬 `d2SheetRouting.spec.ts` 的输入输出表）与 `D2_SHARED_SHEETS` 引用；无插件、`facts_loader=None`。
5. **值绑定**：`d2_value_bindings.py`，按底稿 992e4d27 的已有键（只读 SQL 列出 `item:row:field` 去重，存 `tmp_formula_center_generalization/d2_keys.txt`）逐条登记同口径绑定（`D2-adj` 各分类行审定、`D2-bd` 区小计、`D2-detail-rows` 合计、D2-9/10/12/7 聚合与逐行）；`note-sync` 不绑（附注同步值，不对应元数据条目）。`CHECK_BINDINGS` 登记 `d2.tb_gap` → D2-1「与试算平衡表核对」对应的元数据 id（迁移后按 id 填）。
6. **退役**：删除 `wp_surfaced_d_catalog_d2d4.py` 的 D2 段与 `wp_surfaced_d.py` 中只供 D2 静态目录用的声明（`D2_NO_COMPUTATION_SHEETS` 移入 D2 守卫配置，`D2_SHARED_SHEETS` 保留供实例服务读）；`CYCLE_SHEET_FORMULAS` 不再含 D2（R7.2）。
7. **守卫**：`test_d2_surfaced_catalog_parity.py` 改写为读 `d2.json`，用骨架的四条判据 + PIN 覆盖率 + 绑定完备性；D2 的 Realtime_Registry 在本 spec 内只登记「有前端计算但未绑定」的 id 并统一写理由「D2 后续 spec 评估」（D2 不做 B / C 类，见范围外）。

### C9 D1 覆盖面逐条清单（R8、R9）

处理代号：**K** 已绑定不变；**A** 值来源库已有记录，只加绑定；**B** 后端已有同口径函数，写入方新增记录 + 绑定；**C** 两侧后端都有，新增勾稽（`warn=False`）+ Check_Binding；**R** 只有前端实现，登记 Realtime_Registry。

B 类新增记录的键（全部在 `wp:{wp_id}:` 下）：
- `D1-adj-summary:net-{slug}:{prior|current}-{unadj|aje|rje|aud}`、`D1-adj-summary:total-{gross|bd|net}:{同上}`、上述各行 `:change`（期末审定 − 期初审定），写入方 `d1_value_sources.adjudication_records` 旁新函数 `summary_records`，数取 `adjudication_totals`；
- `D1-cat-rows:{rowId}:{prior-aud|current-aud}`、`D1-cat-rows:_aggregate:{period}-{part}`（`read_category_amounts` 各种类求和）；`D1-bd-*-rows:{rowId}:{prior-aud|current-aud}`（`bad_debt_row_amounts`）、`D1-bd-total:_aggregate:{…}`（`bad_debt_totals`）、`D1-bd-total:_aggregate:net-provision`（明细行 Σ本期计提 − |Σ本期转回|）、`D1-bd-notetype:{slug}:{…}`（`derive_note_type_rows`）；
- `D1-interest-rows:_aggregate:{noteAmountTotal|interestTotal|bookInterestTotal|differenceTotal|diffCount|maxAbsDiff}`、`D1-ecl-total:_aggregate:{shouldProvision|actualProvision|difference}`、`D1-writeoff-total:_aggregate:{reversalTotal|priorProvisionTotal|writeoffTotal}`、`D1-sampling-vouching-rows:_aggregate:{checkedCount|checkedAmountTotal}`（`checklist_value_sources` / `checklist_aggregates`）；
- `D1-8` 三个合计取 `build_endorsed` / `build_transfer` 同一中间量：`D1-endorse-total:_aggregate:{discountTotal|discountNotDerecognized|endorseTransferTotal}`；
- 附注：新模块 `d1_note_value_sources.py`，只写本项目附注模板那一版（上市或国企），键 `D1-note-{table}:{rowId}:{field}`，数取 `d1_disclosure_extract` 现有构建函数。

B 类证据规则：每个新值必须有「后端产出 == 前端真函数产出」的夹具断言。夹具 `backend/tests/fixtures/formula_meta_value_parity_d1.json` 由新 vitest 生成器 `generateFormulaMetaParityFixture.spec.ts` 产出（不写时间戳）；某值对拍不等且一时无法对齐 ⇒ 该条降为 R 并在 Realtime_Registry 写明差异。

| id | 现状 | 处理 | 键 / 勾稽 / 理由 |
|---|---|---|---|
| 已绑定 18 个值 id + 2 个勾稽 id | K | — | 见 `d1_value_bindings.BINDINGS` / `CHECK_BINDINGS` |
| d1-1.audited | — | A | `D1-adj-rows` `gross-*` / `bd-*` 的 `prior-aud`、`current-aud`（逐行） |
| d1-1.net-value | — | B | `D1-adj-summary:net-*` 的 `*-aud`（逐行） |
| d1-1.section-subtotal | — | B | `D1-adj-summary:total-*` 全部字段（逐行） |
| d1-1.change-amount | — | B | `D1-adj-summary:*:change` 与 `D1-adj-rows` 派生 `change`（逐行） |
| d1-1.change-rate | — | R | 模板变动率规则（期初 0 时 1 / N/A）只在前端 `calcTemplateChangeRate`，后端无同口径实现 |
| d1-1.gross-vs-d1-2 | — | C | `d1.gross_vs_d1_2`：`grossTotal.currentUnadjusted − Σread_category_amounts.currentUnadjusted`，容差 0.005 |
| d1-1.tb-check-current / -prior | — | C | `d1.tb_check_current` / `d1.tb_check_prior`：净值小计审定 − 试算表数（`tb_rows` 1121 − 1231 备抵，与 `_d1_total_from_tb` 同取法）；`tb_rows` 缺 ⇒ 不产出 |
| d1-2.prior-audited / current-audited | — | B | `D1-cat-rows:{rowId}:{prior|current}-aud`（逐行） |
| d1-2.current-unadjusted | — | A | `D1-cat-rows:*:row`（逐行，现有记录即期末未审） |
| d1-2.total | — | B | `D1-cat-rows:_aggregate:*`（多段：期初未审 / 期末未审 / 期末审定） |
| d1-3.prior-audited / closing-balance / current-unadjusted / current-audited / subtotal / vs-d1-2 | — | R ×6 | 后端没有 D1-3 读取与计算；D1-3 是客户明细录入表，写入需新实现一份逐行口径 |
| d1-4.prior-audited / current-audited | — | B | `D1-bd-*-rows:{rowId}:{prior|current}-aud`（逐行） |
| d1-4.current-unadjusted | — | A | `D1-bd-*-rows:*:row`（逐行） |
| d1-4.subtotal | — | B | `D1-bd-total:_aggregate:*`（多段） |
| d1-4.note-type-subtotal | — | B | `D1-bd-notetype:{k}:*`（按种类展开，`{k}` 模板） |
| d1-4.note-type-check | — | C | `d1.note_type_vs_subtotal`：Σ种类小计 − 本表小计，先期末后期初，容差 0.01 |
| d1-4.ecl-difference | — | C | `d1.ecl_vs_d1_4`：Σ ECL 应计提 − D1-4 小计期末审定；ECL 无行不产出；容差 1（元数据「>1 提示」） |
| d1-4.net-provision | — | B | `D1-bd-total:_aggregate:net-provision`（单值） |
| d1-6.business-mode / report-item | — | R ×2 | 四问判定与列报结论是文字，只在页面 |
| d1-7.status-movements | — | A | `D1-memo-rows` 的 `currentEndorsed` / `currentMatured` / `currentDiscounted`（逐行，`labels_source=False`，标签仍取字段中文名表） |
| d1-7.memo-vs-ledger | — | R | 明细账发生额由页面另取序时账，后端链路未接 |
| d1-7.unexpired-vs-derecognized | — | R | 终止 / 未终止确认合计取页面汇总区，后端未移植 |
| d1-7.derecognition-suggestion / credit-rating-suggestion | — | R ×2 | 文字建议，银行名单在前端常量 |
| d1-8.section-totals / discount-not-derecognized / endorsed-transfer-total | — | B ×3 | `D1-endorse-total:_aggregate:*` |
| d1-9.totals | — | B | `D1-interest-rows:_aggregate:*`（多段） |
| d1-10.count-total / count-difference | — | R ×2 | D1-10 监盘行后端不读 |
| d1-10.book-balance | — | B | `D1-adj-summary:total-gross:current-aud`（单值） |
| d1-11.closing-balance / book-value / total / vs-adjudication | — | R ×4 | 后端没有 D1-11 读取 |
| d1-12.vs-memo | — | R | D1-7「是否质押」汇总后端未移植 |
| d1-13.checked | — | B | `D1-sampling-vouching-rows:_aggregate:{checkedCount, checkedAmountTotal}`（多段；`_aggregate_d1_sampling` 已算核查金额合计） |
| d1-13.exceeds-tolerance | — | C | `d1.sampling_exceeds_tolerance`：任一例外率 > 可容忍误差率 ⇒ `ok=false`，`diff=None` |
| d1-13.inspection-ratios | — | R | 借 / 贷 / 期末三向分母与 4 位小数只在页面 |
| d1-15.total | — | B | `D1-ecl-total:_aggregate:*`（多段） |
| d1-15.ecl-vs-d1-4 | — | C | 同 `d1.ecl_vs_d1_4` |
| d1-15.exceeds-materiality | — | R | 重要性由页面从重要性模块读，后端链路未接 |
| d1-15.pull-from-d1-4 / provision-vs-d1-4 | — | R ×2 | 按名称匹配 D1-4 行只在页面 |
| d1-16.totals | — | B | `D1-writeoff-total:_aggregate:*`（多段） |
| d1-16.reversal-diff | — | C | `d1.reversal_vs_d1_4`：本表转回合计 − D1-4 Σ(本期转回 + 收回)，容差 0.005 |
| d1-16.reversal-exceeds-provision | — | R | `_compute_d1_reversal` 注明逐行判定依赖对方表口径，未移植 |
| d1-16.writeoff-exceeds-provision | — | C | `d1.writeoff_vs_provision`：本表核销合计 − D1-4 本期计提合计；D1-4 无行或计提 ≤ 0 不产出 |
| note.category-summary / class-derived-columns / movement-ending / subtotals | — | B ×4 | `D1-note-{table}:*`，取 `summary_rows` / `_class` / `build_movement` / `build_pledged` 等 |
| note.soe-portfolio-subtotals / soe-portfolio-aging | — | B ×2 | 同上（国企模板）；实施时若后端无该表构建函数则降为 R |
| note.internal-checks | — | R | 多条表内勾稽在 `d1DisclosureConsistency.ts`，后端未移植 |

合计：K 20、A 4、B 25、C 9（8 个勾稽标识，`d1.ecl_vs_d1_4` 绑两条）、R 26。目标覆盖（R8.5 / R9.1 的数值化）：带当前值 / 多段 / 行数或勾稽结果的元数据 id 从 20 增至 58（69%）；逻辑审核 29 条中有后端结果的从 2 增至 11；R 类 26 条全部在 Realtime_Registry 写理由，守卫 R6.4 保证不漏。新勾稽 `diff` 一律「元数据公式左侧 − 右侧」（R9.2）。

### C10 值来源标签全中文（R10）

- 新模块 `backend/app/services/formula_hub/value_source_field_names.py`（标准库）：`FIELD_NAMES: dict[str, dict[str, str]]`（条目 → 字段 → 中文），收 `_D1_FIELD_NAMES` 全部 11 项及 D2~D7、E1、F1~F3 逐行 spec 与聚合器产出的全部字段；`field_name(item, field) -> str | None`。
- 原子名、标签中的英文后缀直接删除（`"期初未审数 priorUnadjusted"` → `"期初未审数"`），方向参数映射中文（`debit/credit/end` → 借方 / 贷方 / 期末）。
- 守卫 `backend/tests/formula_hub/test_value_source_labels_chinese.py`（取代 D1 专用文件，旧文件删除，用例并入）：判据正则 `[A-Za-z_][A-Za-z0-9_]{2,}`，去掉白名单（TB、AJE、RJE、ECL、CAS、MUS、SQL、PDF、LLM、API、UUID）后不得命中；覆盖 `checklist_value_sources.records` 全 Subject、`d1_value_sources`、`d2_value_sources`、`checklist_f*_sources`、D1 新增写入方。输入：既有 D1 夹具 + 按 `SPECS` 随机生成的行（性质 P8）。

### C11 说明列 / 来源列与徽标（R11、C5 的前端部分）

`formulaSurfacedRowView.ts` 新增纯函数（对所有 `isReadonlyProjectionRow` 行生效）：

```ts
export function splitDescription(text: string): { text: string; symbols: string[] }
// 结尾「（A）」「（A、B）」「（A / B）」且每段都是 ASCII 标识符 ⇒ 拆出；否则原样、symbols 为空
export function surfacedDescriptionText(row): string            // 说明列显示
export function surfacedDescriptionTitle(row): string | undefined // 「实现：A、B」+ 既有模板单元格提示，换行拼接
export function surfacedSourceText(row): string                 // 来源全是模块名 ⇒ 「{row_code} 页面计算」，否则原样
export function surfacedSourceTitle(row): string | undefined    // 「模块：useD2Adjudication / useD2CrossSheet」
```

徽标：`check_status.ok === false && diff == null` ⇒ 文字「不一致」（危险色）。对话框只把两列的插值与 `:title` 换成调用；元数据与静态目录文字不改（R11.3）。

### C12 其他科目接入清单（R12.2；本 spec 不接入）

| 科目 | 静态目录（页签 / 条） | 值来源现状 | 前端模块 | 建议 |
|---|---|---|---|---|
| D3 | 9 / 30 | `d3_value_sources` 审定表模型 + 明细（12-12 实测 62 项） | `useD3*` 23 | 第 1 批：值来源最全、目录小 |
| D7 | 9 / 23 | `d7_value_sources` 68 项 + D7-3 / D7-7 聚合 | `useD7*` 20 | 第 1 批 |
| E1 | 15 / 46（另 E1-1 内联 12 条 + 动态叶子取数） | `checklist` E1-2 / E1-6 + `linkage_e1` | `useE1*` 19 | 第 2 批：目录内嵌在 `wp_formula.py`，迁出可腾出约 110 行门禁余量；动态叶子条目需保留为非元数据条目 |
| D4 | 29 / 47 | `d4_value_sources` 42 项 + D4-19 / 14 / 17 / 18 | `useD4*` 25 | 第 2 批：页签多，`@sheet` 校验工作量大 |
| D6 | 10 / 36 | 审定表模型 53 项 + D6-6 聚合 | `useD6*` 20 | 第 2 批 |
| D5 | 6 / 20 | 审定表模型 26 项 + D5-4 | `useD5*` 17 | 第 2 批 |
| F1 / F3 | 7 / 30、4 / 18 | `checklist_f1_sources` / `checklist_f3_sources` | `useF1*` 18、`useF3*` 18 | 第 3 批：先修 C10 中文标签 |
| F2 | 10 / 43（F2-1 灰度时为动态条目） | `checklist_f2_sources` | `useF2*` 107 | 最后：动态 F2-1 与静态并存，需先定 F2-1 是否进元数据 |

## Data Models

| 对象 | 变化 |
|---|---|
| Instance_Entry | 字段不变；`id` 前缀按 Subject；D2 条目新增可选字段同 D1（`current_value(s)` / `value_summary` / `check_status` / `degraded` / `instance_key` / `template_ref`） |
| `formula_push_run.detail.checks[]` | 每项 `{wp_code, check_id, ok, diff, message}`，新增可选 `warn`（缺省视为 True）；`diff` 可为 null（判定型） |
| Value_Record 键 | C9 列出的新键；均在原写入方的 prune 前缀内或新增前缀登记到 `prune_prefixes` |
| `formula_meta/d2.json` | 新生成物，结构同 `d1.json` |
| 配置 | `FORMULA_INSTANCE_SUBJECTS`；`D1_INSTANCE_CATALOG_ENABLED` 保留 |

无表结构变化，不需要迁移（R13.6）。

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

适用范围：生成器扫描、实例组装、值绑定 / 组装、勾稽派生、写入判定、标签判据、说明拆分都是纯函数，输入空间大，适合性质测试。D2 对账、真库覆盖、性能、开关组合、行尾属一次性对账或环境检查，用示例与集成用例。D1 既有性质 P1~P9（`d1-formula-center-value-and-binding-closure`）随门面保留并继续运行。

### Property 1: 生成器配置化等价

*For any* 由合法与非法标签块随机拼成的 D1 源文件集合，通用生成器以 D1 配置扫描的条目与错误列表，等于测试内保留的改动前扫描器参考副本的输出。

**Validates: Requirements 1.2**

### Property 2: 元数据渲染往返

*For any* 合法元数据条目列表，`render` 后再按 JSON 解析得到的条目列表与原列表相等，且再次 `render` 得到相同字节。

**Validates: Requirements 1.6**

### Property 3: D1 实例清单等价

*For any* D1 元数据子集与实例快照（随机票据种类、同名种类、未识别行、账龄段、值映射、勾稽映射），通用实例服务以 D1 配置产出的清单等于改动前 `d1_formula_instance.build_entries` 参考副本的输出。

**Validates: Requirements 2.2**

### Property 4: 展开插件契约

*For any* Subject 配置、插件集合与元数据（含 `expand` 未注册或插件抛错的条目），产出清单中：每条 id 符合 `{Subject}:{sheet}:{元数据 id}[:{实例键}]` 且两两不同；`expand` 未注册或插件抛错的条目恰为一条带 `degraded: true` 的原样条目；其他条目不受影响。

**Validates: Requirements 2.3, 2.4**

### Property 5: 多科目值绑定视图

*For any* 多个 Subject 的绑定表（各自 `labels_source` 条目的 `(条目, 字段)` 唯一），`label_ref(subject, item, field)` 对每条 `labels_source` 绑定返回其 `(元数据 id, 段号)`，`bindings_for(subject, meta_id)` 含该绑定；不同 Subject 的 `(条目, 字段)` 集合有交集时，撞键检查函数报出全部交集项。

**Validates: Requirements 3.1, 3.4**

### Property 6: 值组装只用已有记录（含前缀通配）

*For any* Subject、元数据 id、实例键与值来源映射，`attach_values` 输出中的每个数值都等于映射中对应键的值；single 仅在键有记录时出现；parts 无记录的段为 null、全部无记录时不出现；rows（含 `"{前缀}*"`）的 `count` 等于映射中前缀与字段都匹配的不同 row 数，为 0 时不出现。

**Validates: Requirements 3.5**

### Property 7: 告警文字由勾稽派生且不变

*For any* 勾稽结果列表（`ok`、`diff`、`warn` 任意组合，含本 spec 新增的 `warn=False` 项），告警文字等于 `warn` 为真且 `ok` 为假的项的说明列表，且对改动前已存在的勾稽输入等于改动前实现参考副本的输出。

**Validates: Requirements 4.2, 9.3**

### Property 8: 勾稽方向与状态映射

*For any* 两侧金额与容差，新增勾稽的 `diff` 等于左侧减右侧、`ok` 等于 `|diff| ≤ 容差`；*for any* 勾稽结果映射与运行时间，`attach_check` 对该 Subject `CHECK_BINDINGS` 中的 id 输出 `check_status`（映射缺该标识时 `ok` 为 null），对不在其中的 id 不输出。

**Validates: Requirements 4.3, 9.2**

### Property 9: 写入集合只增

*For any* D1 checklist 数据，改动后值来源写入方产出的记录键集合包含改动前（测试内参考副本）产出的键集合，且同一键的值相等。

**Validates: Requirements 8.2**

### Property 10: 绑定完备性判定

*For any* 元数据 id 集合、值绑定 id 集合、勾稽绑定 id 集合与 Realtime_Registry，完备性判定报告的缺口为空，当且仅当每个元数据 id 至少在值绑定或勾稽绑定中、或在 Realtime_Registry 中，且 Realtime_Registry 中的 id 都未被绑定、理由非空。

**Validates: Requirements 6.4**

### Property 11: 值来源标签全中文

*For any* 按各 Subject `SPECS` 字段随机生成的检查表行（数值、空值、非法字符串混合），所有值来源写入方产出记录的标签、口径说明与输入原子名，去掉技术术语白名单后不含 ASCII 标识符。

**Validates: Requirements 10.1, 10.3**

### Property 12: 说明与来源拆分

*For any* 字符串 `t` 与 ASCII 标识符列表 `S`：`splitDescription(t + "（" + S 以「、」连接 + "）")` 的 `text` 等于 `t`、`symbols` 等于 `S`；结尾不是「（标识符…）」的字符串原样返回、`symbols` 为空；来源文字仅当按「 / 」拆分后每段都是 ASCII 标识符时才替换为「{row_code} 页面计算」。

**Validates: Requirements 11.1, 11.2**

## Error Handling

| 场景 | 处理 | 依据 |
|---|---|---|
| Subject 未登记但 `base` 进入接线分支 | 不会发生：分支条件即 `base in META_SUBJECTS` | C6 |
| 元数据文件缺失 / 损坏 | 该科目返回 `[]` + warning（D1 现状） | R5.4 |
| 页签清册、checklist、值来源、运行记录任一读取失败 | 清册 / checklist 失败 ⇒ 整份 `degraded`；值来源失败 ⇒ 不带值字段；运行记录失败 ⇒ 不带 `check_status`；均记 warning | R2.5、R5.4 |
| `expand` 未注册 / 插件抛错 | 该条 `degraded` | R2.3 |
| Check_Producer 抛错 | 推送只记日志，不影响写入（`results.record_entry_checks` 现状） | R4.1 |
| 懒加载的登记路径写错 | 守卫 `test_formula_subjects_registry` 逐项 `resolve` 打红；运行时按读取失败处理 | C1 |
| B 类新值与前端对拍不等 | 该条不登记绑定，改登记 Realtime_Registry 并写差异 | C9 |
| D2 对账有差异未获用户确认 | 不删旧目录、不改 `FORMULA_INSTANCE_SUBJECTS` 默认值，D2 保持静态目录 | R7.3 |
| 新增值来源键与他科目撞键 | 守卫打红（P5） | R3.4 |

故障注入注在被测函数的下一层（会话 `execute`、`resolve` 返回值），并断言现行路径调用的是生产函数。

## Testing Strategy

- **性质测试**：后端 hypothesis、前端 fast-check。按用户偏好 `max_examples=5`（fast-check `numRuns: 5`），偏离工作流默认的 100 次，原因是用户 2026-06 明确要求降速。每个性质一个测试，注释标签 `Feature: formula-center-generalization-and-coverage, Property N: …`。参考副本（P1 / P3 / P7 / P9）放在测试文件内，从改动前提交原样拷出，注明来源提交号。
- **D1 四项对账**（批 1 验收，R1.2、R2.2、R5.3、R4.2）：改动前在共享库【测试】安徽 D1 底稿 449c1fc8 采集 `GET /formulas` 响应（开关开、开关关各一份）、该底稿值来源全部标签、最近一次运行记录 `detail.checks`，存 `tmp_formula_center_generalization/d1_before_*.json`；改动后同样采集逐字节比较（运行记录比「对同一 checklist 重跑一次推送」的 checks）。
- **示例 / 边界**：`--check` 漂移、全科目运行、开关组合、GET 不触发刷新、savepoint 后会话可用、D2 页签归一表、判定型勾稽「不一致」徽标、说明列悬浮。
- **变异检验**（进程内改内存文本）：

| 变异 | 期望打红 |
|---|---|
| 生成器 D1 配置少一条 `SCAN_GLOBS` | `d1.json --check` 与 P1 |
| 通用 `_sheet_order` 改回只认 `D1-` | P3 / D2 清单顺序用例 |
| noteType 插件不追加未识别种类 | P3 |
| `entry_checks` 恢复 `wp_code != "D1"` 早退 | D2 运行记录用例 |
| 新勾稽 `warn` 改为 True | P7 |
| 新勾稽 `diff` 取反 | P8 |
| 删一条 Realtime_Registry 登记 | R6.4 守卫 |
| 字段中文名表删一项 | P11 |
| `splitDescription` 允许中文标识符 | P12 |
| D2 守卫 `FORMULA_PIN` 一条算式改常数 | D2 守卫 |

- **集成**：SQLite 真 ORM 跑一次 D1 与 D2 推送断言 `detail.checks`；B 类写入方 `save` + `prune` 落库用例；`load_snapshot` 用 SQLite 会话断言一次前缀查询。
- **真库与浏览器**（批 2、批 3 各一次）：写共享库前备份涉及的 checklist 键到 `tmp_formula_center_generalization/`，确认无变异脚本在跑；统一刷新 → 对账脚本统计「有记录的绑定 id」=「公式中心带值的 id」→ Playwright 在 `http://127.0.0.1:3030` 逐表核对计算值、徽标、说明列悬浮、下钻，控制台 0 error → `GET /formulas` 5 次中位 → 内网 `http://192.168.20.60:3030` 复测一次。D1 前端改动后先重建离屏执行器产物 `tools/headless-disclosure/dist` 再刷新。
- **回归口径**：`tests/formula_management` + `tests/formula_hub` 全量 + `tests/test_formula_push*.py` + `test_note_direct_binding.py`，在基线 worktree 与改动后同批运行，按失败集合做差集（新增红为 0），设 `DATABASE_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/nonexistent_iso_db`；前端 `npx vitest run` 指定 `components/formula`、D1 / D2 相关 spec 与 `vue-tsc --noEmit`（按（文件, 错误码）比新增）。

## 待决问题（均给推荐值，未答复按推荐执行）

| 编号 | 问题 | 推荐 | 理由 |
|---|---|---|---|
| Q1 | 开关形态：新增 `FORMULA_INSTANCE_SUBJECTS` 列表并保留 `D1_INSTANCE_CATALOG_ENABLED`，还是只用列表 | 两者都要，任一关闭 D1 即关 | 现有部署与文档用旧开关，一键回退不能失效 |
| Q2 | D2 关开关时的输出：元数据原样，还是保留旧静态目录作回退 | 元数据原样；旧目录对账获批后删除 | 两份文字并存会再次漂移；D1 已按此先例退役 |
| Q3 | D1-1 审定数 / 净值 / 小计不展开为按种类条目，而用「N 行」显示 | 不展开，用逐行形状显示行数，下钻看明细 | 加 `@expand` 会改变 D1 条目数与顺序，属另一类对账；行数 + 下钻已能看到每个种类的值 |
| Q4 | 派生汇总值放新条目 `D1-adj-summary` 还是混入 `D1-adj-rows` | 新条目 | `D1-adj-rows` 的 row 是审定表持久 rowId，写入方用它判断「行存在」；混入派生行会干扰该判定 |
| Q5 | 附注 6 条（note.*）本 spec 内接入值来源 | 接入，只写本项目模板那一版 | 后端构建函数已有、推送在用；按用户「后端已有同口径计算即接入」口径 |
| Q6 | 新增勾稽是否同时产生运行告警 | 不产生（`warn=False`） | 告警文字是对外契约（R4.2）；新勾稽只给公式中心看 |
| Q7 | 「说明」列函数名处理 | 说明列去掉结尾「（函数名）」，函数名放悬浮「实现：…」；来源列模块名换成「{表}页面计算」，模块名放悬浮 | 审计员看业务文字；开发者悬浮仍能定位代码；元数据不改，守卫照旧 |
| Q8 | D2 本 spec 是否做 B / C 类覆盖 | 只做已有记录绑定 + `d2.tb_gap` 一条勾稽 | 控制范围；D2 的逐条清单按接入指南在 D2 后续 spec 做 |
| Q9 | 判定型勾稽（无差额）的徽标 | `diff=null` 时显示「不一致」 | 金额差额对判定型勾稽无意义 |
| Q10 | 旧 D1 值来源中文守卫文件 | 并入全循环守卫后删除，用例名保留 | 一份判据，避免两处漂移 |

## 决策记录

| 编号 | 问题 | 选择 | 理由 |
|---|---|---|---|
| G1 | 登记方式 | 后端 Subject_Registry 用「模块:属性」字符串懒加载 | `formula_push.rules`、`checklist_*` 都要读登记，直接 import 实例服务会成环 |
| G2 | D1 旧模块去留 | 保留为门面，重导出旧名 | 既有 31 个 D1 测试文件（其中 12 处 `monkeypatch.setattr(fi, …)`）与 `wp_surfaced_d1`、`tier_a` 等调用方不改 import，D1 回归可直接复用 |
| G3 | 生成器 | 一个通用脚本 + `gen_d1_formula_meta.py` 薄包装 | 既有测试按模块属性读配置 |
| G4 | 展开维度 | 插件对象注册到 Subject | D2 无展开也能接入，证明展开不是通用层的前提 |
| G5 | 勾稽产出签名 | `(entries, tb_rows)` | 与 `_HUB_NOTE_MAIN` 的 `warnings` 同签名，TB 类勾稽可直接复用推送已取的试算表行 |
| G6 | 前端 | 只扩 `formulaSurfacedRowView.ts` | 行视图已通用，对话框超大文件只加绑定 |

## 提交与分支

- **基线**（任务 1）：主工作区现有未提交的 D1 修复（18 个文件）由其所属会话确认后，在仓库根 `tmp_formula_center_generalization/verify_wt`（分离头、基于 `origin/dev1.0`、`git worktree lock`）用临时索引导出补丁 `git apply --3way`，推工作分支 `work/2026-12-13-d1-label-zero-unit`，开 PR 合入 dev1.0；合入后 `git fetch --prune`，本 spec 以合入后的 `origin/dev1.0` 为基准。
- **本 spec 分支**：`spec/formula-center-generalization-and-coverage`；主工作区不切分支（开发服务器与并发会话在用），实现与浏览器实测在主工作区做，改动前看 `git status` 与目标文件 diff，只动本 spec 的行。
- **每批提交**：在 verify_wt 中按文件 / hunk 导入本批改动，跑 `gen_formula_meta.py --check`、`gen_formula_push_owned_keys.py --check`、`check_staged_tree_self_consistency.py`、`check_file_size.py --staged` 与回归；推送 `python <主工作区>/.git-hooks/push_version.py push --branch spec/formula-center-generalization-and-coverage -c "…" -c "…"`（先 `--dry-run`，推前 `git ls-remote` 核远端头与标签，`$env:PYTHONIOENCODING='utf-8'`）；批 1、批 2、批 3 各一次；最后开 PR 合入 dev1.0（不直推 dev1.0）。
- **同批约束**：改 JSDoc 标签的提交必须带重新生成的元数据；绑定数据、写入方、守卫同批；D2 旧目录删除与 `d2.json`、守卫改写、开关默认值同批。
- 用完 `worktree unlock` + `remove --force` + `prune`，`tmp_formula_center_generalization/` 一次性文件在最终任务清理。

# 设计：跨底稿引用边 addr_id 化（cross_wp_references 统一身份）

> 对应 requirements R1~R4。本文件所有数字与代码位置均为 2026-12-17 现扫（探针 `tmp_addr_probe/`），非记忆。

## 一、现状实测（设计的事实基础）

### 1.1 数据形态
`backend/data/cross_wp_references.json` v2025-R1：425 条规则 / 431 条边。

规则级字段（平铺，**无 `source` 子对象**）：`ref_id` / `description` / `source_wp` / `source_sheet` / `source_cell`（三者 425 条全非空）/ `targets[]` / `category` / `severity`；可选 `source_cell_label`(207) / `source_address`(171) / `source_file`(97) / `note`(12) / `direction`(11) / `trigger`(7) / `cycle_membership`(4) / `relation`(2)。

target 字段：`wp_code`/`sheet`/`cell`/`formula` 各 394，`cell_label`/`address` 各 173，另有 `target_type`(95) / `target_label`(95) / `target_route`(92) / `report_row_code`(49) / `note_section_code`(43) / `target_module`(37) / `target_field`(37) / `link_type`(37)。

⇒ 有 37 条 target 无 `wp_code`（跨模块目标：NOTE 57 / REPORT 56 / 无码 37 / disclosure 4 / BS 3 / PL 2 中的一部分），它们**天然不属于 wp 身份域**。

### 1.2 现有 address 字段的自洽性与死数据判定
- `source_address` 171 条，与 `{source_wp}:{source_sheet}:{source_cell}` **逐条一致（171/171，0 不一致）**——纯冗余派生。
- target `address` 173 条，**4 条不一致**：`CW-401`（cell 为 `None`，address 写成 `*`）、`CW-D424-E131`/`CW-D424-D27`（cell 为 `None`，address 只有两段）、`CW-413`（sheet 少一个尾空格 `审定表J1-1 ` vs `审定表J1-1`）。
- **9 个读取方无一消费 `address`**（逐个读源码确认，见 §2）⇒ 该字段当前是死数据，且已出现 4 条自相矛盾。

⇒ 结论：addr_id 化不是「补一个没人用的字段」，而是要**取代 address**并让判定方真正消费它。

### 1.3 换算入口实测对比（两条通道，结论：选 ccr_sources）

| 通道 | 调用 | 683 个唯一三元组解析结果 | 备注 |
|---|---|---|---|
| `catalog._formula_ref_to_addr_id` | 造 `WP('x','y','z')` 串再解析 | 598 ok / 85 不可解析 | 语义 cell（「净利润」「5.7 应收账款合计」）608 条命中；不可解析集中在**表名不在目录**（E1A/E26A、B60、A13-1、C 系控制测试） |
| `acnr.ccr_sources.source_end/target_ends` | 直接吃 CCR dict | source 376 ok / 47 not_found / 2 wp_not_in_catalog；target 203 ok / 145 wp_not_in_catalog / 46 not_found | **已在生产**：CI 检查器 `scripts/acnr/check_ccr_resolve.py` 与目录生成器 `catalog_build._ccr_unresolved` 共用，台账 `ccr-critical` 条目 status=migrated |

选 **`ccr_sources`**，理由（ponytail 第 2 级「代码库里已有吗」）：
1. 它已经是「CCR 端点 → 规范身份」的**唯一权威实现**，本 spec 的 R1 与它是同一件事的两个面；再造一个生成脚本走 `_formula_ref_to_addr_id` 会形成第二套口径（`check_ccr_resolve.py` 的私有匹配已被 T22 明令删除，见其 `test_checker_has_no_private_matching` 守卫）。
2. 它已处理本 spec 需要的全部边界：A1 格 vs 语义标签（非 A1 取表级 addr_id）、多义、禁止别名、停用条目标记（`is_deprecated`）、缺字段原因（`NO_SOURCE_REASON`）——全部带中文 `reason`，符合 R1「禁止静默猜测」。
3. 豁免机制已存在：`backend/data/acnr/sources/acknowledgements.json` 的 `entries[]`（53 条，`kind=ccr_unresolved` 49 + `head_resolvable_errmatch` 4），且 `test_ccr_resolve.py` 已钉「不可解析源 == 豁免清单 == 生成器 open_problems」三方一致。**不新建豁免清单文件**（requirements R1 原文说要新建，本设计改为复用，见 §五回改说明）。

### 1.4 「源可解析但目标不可解析」= 本 spec 的真增量
`ccr_sources` 口径下：**181 条边**的 source 可解析、target 不可解析。目标不可解析的主因不是数据烂，而是**目标本来就不在 wp 身份域**：
- `NOTE`（57）/ `REPORT`（56）是虚拟码，目录里没有这两个「底稿」；
- 37 条 target 无 `wp_code`（`target_type` 为 `report_row`/`note_section`/`disclosure_notes`/`audit_plan`/`trial_balance` 等）。

⇒ 设计要点：target 身份化必须**分三类**处理，不能一刀切要求「都解析出 addr_id」：
- **A 类 wp 目标**（有 `wp_code` 且能在目录解析）→ 写 `addr_id`；
- **B 类跨模块目标**（`target_type` ∈ {report_row, note_section, disclosure_notes, trial_balance, financial_report, adjustments, misstatements, consolidation, …} 或无 `wp_code`）→ 写 `addr_id: null` + `identity_kind: "cross_module"` + 现有 `note_section_code`/`report_row_code` 作为其**域内身份**（不伪造 wp 身份）；
- **C 类应为 wp 却解析不出**（表名不在目录 / 多义）→ `addr_id: null` + `identity_kind: "unresolved"` + 登记进豁免清单 `kind=ccr_target_unresolved`。

🔴 **判定顺序（实施必须遵守，否则 B/C 混淆）**：先判 B（`target_type` 命中域外清单 **或** 无 `wp_code`）→ 再判 A（`ccr_sources.target_ends` ok）→ 落空的才是 C。理由：现扫有 target 同时「有 wp_code + 带 note_section_code/report_row_code」（如 target_type=note_section 但填了 wp_code），若先跑 ccr_sources 会把它们误判进 C 类进豁免，虚增棘轮基数。B 类域外清单以 `target_type` 现扫分布为准（report_row 49 / note_section 43 / disclosure_notes 10 / audit_plan 6 / audit_report 3 / ipe_reference 3 / trial_balance 2 / financial_report 2 / adjustments / misstatements / consolidation / cycle_procedures 各 1），生成器里写成显式常量集合并注释「新增 target_type 须同批更新此处」，不做「非 A 即 B」的兜底。

## 二、9 个读取方的实际消费方式（逐个读源码）

台账 `ccr-business-rules` 列出的 9 方，按「是否做身份判定」分三档：

| 读取方 | 函数 | 消费字段 | 档位 |
|---|---|---|---|
| `cross_cycle_breakage_service.py` | `load_cwr_references` + 断裂判定（L163~192） | **只读 `source_wp` / `severity` / `targets[].wp_code`**；判 target 是否存在于项目 + `prefill_stale` | **判定档**（本批接线） |
| `linkage_graph_builder.py` | `_from_cross_wp_references`（L278~309） | 用 `_normalize_wp_uri_to_addr_id(f"WP:{wp}:{sheet}:{cell_label}")` **正则猜 sheet_code** 拼键（BP-2 在案） | **判定档**（本批接线，消 BP-2 一处） |
| `formula_reverse_index.py` | `_build_from_cross_wp_references`（L356+） | 边端点已走 `catalog._formula_ref_to_addr_id` | 已接线（仅需改用统一产物） |
| `wp_trace_service.py` | `_load_static_references`（L87）、L259 | `wp_code` + 展示字段，按 wp_id 过滤 | 展示档 |
| `formula_check_catalog.py` | `_cross_wp_references`（L373） | 返回 target 的 `wp_code/sheet/cell/formula` | 展示档 |
| `linkage_panorama.py` | `_load_cwr_references`（L593） | `wp_code` + 展示 | 展示档 |
| `template_library_mgmt.py` | `_load_cross_wp_references`（L676） | 同上 | 展示档 |
| `wp_relation_router.py` | `get_wp_relation_graph`（L685） | 同上 | 展示档 |
| `wp_step_mapping.py` | `get_dependency_graph`（L567） | 同上 | 展示档 |
| `cross_ref_service.py` | `CrossRefService`（L371） | 同上 | 展示档 |

🔴 **对 requirements 的两处纠正**（须回改 R2，见 §五）：
1. 第一批接线方**不是** `wp_trace_service` + `formula_check_catalog`（那两处只展示、改了不产生能力），而是 `cross_cycle_breakage_service` + `linkage_graph_builder`——只有这两个在拿字符串当身份用。
2. 「无一方消费 address 字段」这句在 requirements 里是对的，但推论要改：不是「address 无用所以随便」，而是「address 是死数据 + 有 4 条自相矛盾，addr_id 化后由判定档两方真正消费」。

## 三、R1 数据层设计

### 3.1 新增字段（加列，不替换）
每条规则的每个端点增加：

```jsonc
{
  "source_wp": "H1", "source_sheet": "折旧分配分析表H1-13", "source_cell": "D1",
  "source_addr_id": "H1/H1-13/D1",          // 解析成功才有；失败为 null
  "source_identity": "wp",                    // wp | cross_module | unresolved
  "source_identity_reason": null,             // 失败时为 exact_identity 的中文原因
  "targets": [
    {
      "wp_code": "K8", "sheet": "审定表K8-1", "cell": "D1",
      "formula": "=WP('H1',...)",             // 原样保留，不动
      "addr_id": "K8/K8-1/D1",                // A 类
      "identity_kind": "wp",
      "identity_reason": null
    },
    {
      "note_section_code": "5.7", "target_type": "note_section",
      "addr_id": null, "identity_kind": "cross_module", "identity_reason": "非底稿域目标（附注章节）"
    },
    {
      "wp_code": "E1", "sheet": "货币资金实质性程序表E1A", "cell": "R38",
      "addr_id": null, "identity_kind": "unresolved",
      "identity_reason": "在「E1」下找不到名称或编码为「货币资金实质性程序表E1A」的表"
    }
  ]
}
```

命名取 `addr_id`（target）/ `source_addr_id`（source 侧与既有 `source_cell_label` 平铺风格一致）。**`address` 字段本批保留但标废弃**（读取方迁完后在后续批次删；本 spec 不删，避免一次动 9 方）。

### 3.2 生成方式
- 脚本：`backend/scripts/gen/gen_ccr_addr_ids.py`（无前缀=正式工具，按 scripts 规约）。
- **就地增补**：读现有 JSON → 只加 `addr_id`/`identity_kind`/`identity_reason` 三类键 → 写回。**不重排既有键序、不改任何现有值**（425 规则里 `note`/`direction` 等人工注释字段必须逐字节保留）。
- `--check` 模式：重算后与磁盘比对，漂移 exit 2（照 `gen_d1_formula_meta.py --check` 先例）；`--write` 才落盘。
- 换算全部经 `ccr_sources`（source 用 `source_end`，target 用 `target_ends`），B 类判定读 `target_type`/`wp_code` 缺失，不自己写表名匹配。
- 目录来源：`backend/data/acnr/global_catalog.json`（经 `CatalogIndex`），与 `check_ccr_resolve.py` 同一读法。

### 3.3 豁免清单（复用，不新建）
- source 侧不可解析：**沿用** `acknowledgements.json` 的 `kind=ccr_unresolved`（现 49 条）——`check_ccr_resolve.py` 已守三方一致，本 spec 不动它。
- target 侧不可解析（C 类，46 not_found + 部分 wp_not_in_catalog）：**新增** `kind=ccr_target_unresolved` 条目，结构照 `ccr_unresolved`（`covers.ccr_ids` + `evidence`）。
- B 类跨模块目标**不进豁免**（它们是设计内的域外身份，不是待修问题），只靠 `identity_kind=cross_module` 自解释。

## 四、R2 读取方接线设计

### 4.1 第一批（判定档两方）
**(a) `cross_cycle_breakage_service`**：现在只判「target 的 `wp_code` 在项目里存在吗」。改后：
- 优先用 `target.addr_id` 判存在性（addr_id 前两段 = wp_code/sheet_code，能区分「底稿在但表没了」这一新断裂类型 `target_sheet_missing`）；
- `addr_id` 为 null 时**回退现有 wp_code 判定**（不能因身份缺失漏报断裂）；
- 新增断裂原因须进 `Literal` 类型并同步前端展示文案（中文）；
- 该服务已有 PBT 测试 `tests/test_cross_cycle_breakage_pbt.py`，新分支须补用例。

**(b) `linkage_graph_builder._from_cross_wp_references`**：现在 `_normalize_wp_uri_to_addr_id` 用正则从显示名**猜** sheet_code（docstring 自陈「结果不是可信身份」「stale 引擎对这类 addr_id 形态的图键只按字面命中」= BP-2）。改后：
- 有 `addr_id` 直接用；无则**回退现有正则**（保持向后兼容，不制造图空洞）；
- 这是消 BP-2 的**一处**（`bypass_baseline.json` 里 BP-2 是文件级计数，本函数是其中一条路径；实际销账口径见 §4.3）。

### 4.2 展示档 7 方
本批**不改**。理由：它们只取 `wp_code` 与展示文本，addr_id 对它们无消费价值；强行改会扩大 diff 与回归面。台账 `ccr-business-rules` 的 notes 里逐方登记「展示档，无需接线」，status 保持 `not_wired` 但 notes 说清剩余原因。

### 4.3 台账与基线更新
- `consumer_ledger.json` 的 `ccr-business-rules`：notes 补「2026-12-17 起端点带 addr_id（生成器 `gen_ccr_addr_ids.py`）；判定档两方已接线，展示档 7 方无需接线」。
- `v2-graph-stale`：notes 说明 BP-2 在 `_from_cross_wp_references` 路径已改经 addr_id（回退分支仍在）。
- `bypass_baseline.json`：**先跑 `acnr_bypass_scan.py` 现算**，只有 BP-2 计数真降了才删条目（守卫「基线条目现算找不到=违规」，不能凭猜测删）。
- `acnr_bypass_scan.py --strict` 与 `check_acnr_consumer_coverage.py --strict` 须绿。

## 五、对 requirements 的回改（本设计推翻两处，实施前须同步改 requirements）

| 条目 | 原文 | 改为 | 依据 |
|---|---|---|---|
| R1 豁免 | 「无法换算的边登记进**豁免清单文件**」（暗示新建） | 复用 `acknowledgements.json`，source 侧沿用 `ccr_unresolved`，target 侧新增 `ccr_target_unresolved` kind | §1.3 理由 3 |
| R2 第一批 | 「`wp_trace_service._load_static_references` 与 `formula_check_catalog._cross_wp_references` 改读 addr_id」 | 改为 `cross_cycle_breakage_service` + `linkage_graph_builder`；那两方降级为「展示档，不接线」 | §二 |
| R1 字段 | 只说「增加规范化 addr_id」 | 补 `identity_kind` / `identity_reason` 两字段，且 target 分 A/B/C 三类 | §1.4、§3.1 |

## 六、R3 守卫设计

三件，全部放 `backend/tests/acnr/test_ccr_addr_ids.py`（与 `test_ccr_resolve.py` 同目录同风格，真实数据不 mock）：

1. **命中性**：JSON 里每个非 null `addr_id` 必须能被 `exact_identity` 命中（`sheet_of`/`cell_of` 反查）或进豁免清单。变异：把一条 addr_id 改成不存在的表 → 必须红。
2. **自洽性**：`addr_id` 前两段与 `wp_code`/`sheet` 可逆推（`sheet_of(wp_code, sheet)` 的 `entry.addr_id` == addr_id 前两段）；`identity_kind=unresolved` 的条目必须有非空 `identity_reason`，`cross_module` 的必须有 `target_type` 或 `note_section_code`/`report_row_code` 之一。变异：把 `identity_kind` 改 `wp` 但 addr_id 留 null → 必须红。
3. **棘轮**：`ccr_target_unresolved` 豁免条目数只降不升（照 `test_acnr_bypass_ratchet.py` 的现算冻结值写法）。变异：加一条无豁免的 unresolved → 必须红。🔴 冻结值**不写死在测试里**：波次 1.4 首次生成豁免清单后，由生成器把条目数输出到 stdout，实施者把它抄进测试常量并注释「冻结于 <日期>，现扫 N 条」——若跳过这步直接写 0，棘轮恒红；若随手写大，棘轮失效。这与 `test_acnr_bypass_ratchet.py` 的「现算冻结值」写法同型（该文件注释明言数字冻结但每次 CI 现算比对）。

外加**既有守卫不破坏**：`test_ccr_resolve.py`（源侧口径）、`test_acnr_bypass_ratchet.py`、`test_acnr_status_doc_statements.py`（`_exact_identity_only_release_imports` 钉死导入方清单——本 spec 不新增 `exact_identity` 导入方，只经 `ccr_sources`，故应仍绿；若红了说明设计走偏）。

## 七、风险与降级

| 风险 | 处置 |
|---|---|
| 就地改 JSON 破坏人工注释字段（`note`/`direction`/`trigger` 共 34 处） | 生成器只加键不重排；`--check` 幂等；提交前 `git diff` 人工过一遍确认无值变更 |
| target addr_id 化后 `cross_cycle_breakage` 新增断裂类型导致前端文案缺失 | 新 reason 必须有中文展示文案，同批补前端映射 |
| 图构建回退分支长期不收敛（BP-2 只销一半） | 台账 notes 如实写「回退分支仍在」，不谎报 migrated |
| 并发会话正在改 `consumer_ledger.json`（2026-12-17 有会话在改台账口径） | 实施前 `git status` 核实该文件是否脏；脏则等其提交后再动，提交按 hunk 挑 |
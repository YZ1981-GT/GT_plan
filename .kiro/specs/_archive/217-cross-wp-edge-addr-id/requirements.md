# 需求：跨底稿引用边 addr_id 化（cross_wp_references 统一身份）

> 立项 2026-12-17，源于地址坐标体系复盘建议 #2（用户裁定「逐一修复」）。
> 现状全部现扫于 2026-12-17（非记忆）：`backend/data/cross_wp_references.json` v2025-R1、
> 425 条规则 / 431 条边；消费方台账 `backend/data/acnr/consumer_ledger.json` 条目 `ccr-business-rules`（not_wired，9 个读取方）与 `v2-graph-stale`（legacy_fallback）。

## 背景：现状与缺口

### 数据形态（现扫）
- `references[]` 每条 = `ref_id` + `source_wp/source_sheet/source_cell`（+ 部分有 `source_address`）+ `targets[]`（每个 target 有 `wp_code/sheet/cell` + `formula` 或部分有 `address`）。
- **边端点地址覆盖不全**：431 条边中只有 173 条带 `address`（40%）；287 条只有 `formula`（`WP('H1','表','行标签')` 语义标签形态，不是可寻址坐标）；254 条规则缺 `source_address`。
- 地址形态是**自造的 `{wp_code}:{sheet_name}:{cell}` 冒号串**（`naming_rule` 明文），与 ACNR 的 `addr_id`（`{wp_code}/{sheet_code}/{cell}` 斜杠三段 + semantic_label）不同构——sheet 用**文件名级 sheet_name**（如 `折旧分配分析表H1-13`）而非 ACNR 的 sheet_code。

### 消费方缺口（台账现扫）
- `ccr-business-rules`（not_wired）：9 个读取方直接读 JSON 做跨底稿业务规则/展示——`linkage_panorama` / `template_library_mgmt` / `wp_relation_router` / `wp_step_mapping` / `cross_cycle_breakage_service` / `cross_ref_service` / `formula_check_catalog` / `formula_reverse_index` / `wp_trace_service`。它们拿到的边端点是字符串，**改名/删格/删底稿时无法感知断裂**（stale 传播覆盖不到这些边）。
- `v2-graph-stale`（legacy_fallback）：`linkage_graph_builder._from_cross_wp_references` 按 sheet 字符串拼图身份键（BP-2 在案），`useStaleImpact` 走 V1 路径常量（BP-3 在案）。
- 已接线的对照：`formula_reverse_index` 的边端点经 `acnr.catalog._formula_ref_to_addr_id`（台账 notes 在案），说明 ACNR 侧已有可复用的换算入口。

### 后果
1. V2 依赖图的 stale 影响分析只覆盖 formula 里的引用，425 条静态规则边是**身份盲区**——H1 删一张 sheet，K8/K9/F5 的分摊引用不会报断裂。
2. 「谁引用了谁」在平台里有两套答案（ACNR 动态 formula 扫描 vs cross_wp_references 静态规则），无一致性对账。
3. 台账 `ccr-business-rules` 的 target 已写明方向：「需要 sheet 身份时改经 ccr_sources（exact_identity）」。

## 需求

### R1 边端点身份化（数据层）
- `cross_wp_references.json` 每条规则的 `source` 与每个 `target` 增加规范化 `addr_id`（ACNR `{wp_code}/{sheet_code}/{cell}` 形态；sheet_name→sheet_code 经 ACNR 目录换算，换不出的显式标 `addr_id: null` + 原因，**禁止静默猜测**）。
- 🔴 **2026-12-17 设计修正（design §1.4/§3.1/§3.3，实施以 design 为准）**：
  - 换算入口定为 **`acnr.ccr_sources`**（`source_end` / `target_ends`，经 `exact_identity`）——它已是 CCR 端点身份的权威实现（CI 检查器与目录生成器共用），不另走 `catalog._formula_ref_to_addr_id` 造第二套口径。
  - 端点除 `addr_id` 外增加 `identity_kind`（`wp` / `cross_module` / `unresolved`）与 `identity_reason`；target 分三类：A 类 wp 目标写 addr_id，B 类跨模块目标（report_row / note_section / 无 wp_code 等，现约 93 条边）标 `cross_module` 用域内身份不伪造 wp 身份，C 类应解析未解析标 `unresolved` + 中文原因。
  - 豁免**不新建清单文件**：source 侧沿用 `sources/acknowledgements.json` 既有 `ccr_unresolved`（49 条），target 侧新增 `ccr_target_unresolved` kind；B 类不进豁免。
- 生成方式：脚本现算（`backend/scripts/gen/gen_ccr_addr_ids.py`，带 `--check` 幂等），就地只加键不重排不改值；换算依据 = `ccr_sources`（design §3.2）。
- 无法换算的边登记进豁免清单（acknowledgements），台账可见，不阻断生成。

### R2 读取方接线（消费层，分批）
- 🔴 **2026-12-17 设计修正（design §二逐个读源码核实）**：第一批接线方**不是** wp_trace / formula_check_catalog（那两方只取 wp_code 做展示，改了不产生能力），而是真正拿字符串当身份判定的两方：
  - `cross_cycle_breakage_service`（现在只按 `target.wp_code` 判「在项目里存在吗」；改后优先用 `addr_id`，可区分「底稿在但表没了」新断裂类型，无 addr_id 时回退现逻辑不漏报）；
  - `linkage_graph_builder._from_cross_wp_references`（现在 `_normalize_wp_uri_to_addr_id` 用正则从显示名**猜** sheet_code = BP-2；改后有 addr_id 直接用、无则回退，消 BP-2 一处）。
- 其余 7 方（wp_trace_service / formula_check_catalog / linkage_panorama / template_library_mgmt / wp_relation_router / wp_step_mapping / cross_ref_service / formula_reverse_index）本批**不改**：只取 wp_code 与展示文本，台账 notes 逐方登记「展示档，无需接线」；formula_reverse_index 已接 ACNR，仅需后续统一改读生成产物。
- 每迁一个读取方，台账 `ccr-business-rules` 的 notes 同步更新；全部迁完或明确放弃时把 status 改为 `migrated` / 保留 `not_wired` 并注明剩余方。
- `v2-graph-stale` 的 notes 说明 BP-2 该路径已改经 addr_id（回退分支仍在，不谎报）；`bypass_baseline.json` 只有 `acnr_bypass_scan` 现算真降后才删条目（基线条目现算找不到=违规）。

### R3 一致性守卫
- 新守卫：JSON 里每个非 null `addr_id` 必须能被 ACNR `exact_identity` 反查命中（或进豁免清单）；`addr_id` 与 `wp_code/sheet/cell` 三元组自洽（换算可逆）。🔴 2026-12-17 设计修正：入口统一 `exact_identity`（经 `ccr_sources` 产物），不再提 `full_resolve`（design §六）。
- 棘轮：豁免清单条目数只降不升（照 `test_acnr_bypass_ratchet.py` 现算冻结值写法，2026-12-17 先例；非 legacy_fallback 台账棘轮，design §六.3）。
- 台账一致性：`ccr-business-rules` 的 files/symbols 与现扫一致（已有 `acnr_bypass_scan` 台账核对覆盖，确认新字段不破坏）。

### R4 不做（明确排除）
- 不改 9 个读取方的业务语义（展示/规则判定逻辑不动，只换身份来源）。
- 不把 cross_wp_references 迁进数据库（保持 JSON 热加载现状）。
- 不动 `formula` 字段本身（WP() 公式语义标签仍保留，addr_id 是加列不是替换）。
- 不处理 `query-result-refs`（高级查询结果引用，台账 target 已写「另立 spec」）。
- 报表/附注域取值层接管（Q7，consumer_ledger `identity_wired` 两条的另一半）不在本 spec。

## 验收（🔴 2026-12-17 按 design 修正口径）
1. `cross_wp_references.json` 再生成后：带 addr_id 的 target 边 ≥ 现 203 条（ccr_sources ok 数，非旧 address 的 173），其余每条都有 `identity_kind`，C 类在豁免清单附原因；`--check` 幂等 exit 0。
2. R2 第一批 2 个读取方（`cross_cycle_breakage_service` / `linkage_graph_builder`）接线后既有测试全绿，且新增「删表后 breakage 能报断裂」用例至少 1 条（原文「trace/check」系展示档误引，已按 design §二改）。
3. R3 守卫三件（命中性/自洽性/棘轮）落地且变异验证非恒绿。
4. 台账 `ccr-business-rules` / `v2-graph-stale` 状态与 notes 更新，`acnr_bypass_scan --strict` 绿。
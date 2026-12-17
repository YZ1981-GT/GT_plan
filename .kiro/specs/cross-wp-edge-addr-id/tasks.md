# 任务：跨底稿引用边 addr_id 化（cross_wp_references 统一身份）

> 对应 requirements R1~R4 与 design §三/§四/§六。波次 1~4，每波独立可验收。
> 🔴 实施前先看 design §七并发风险：`consumer_ledger.json` / `cross_wp_references.json` 若有他会话脏改动，先 `git status` 核实再动。

## 波次 1：数据层生成（R1）

- [x] 1.1 建生成器 `backend/scripts/gen/gen_ccr_addr_ids.py`：读 `cross_wp_references.json` + `global_catalog.json`（`CatalogIndex`），端点身份全部经 `app.services.acnr.ccr_sources`（source 用 `source_end`，target 用 `target_ends`），**不自己写表名匹配**（design §3.2）。支持 `--check`（漂移 exit 2，照 `gen_d1_formula_meta.py --check` 先例）与 `--write`。
- [x] 1.2 落字段：规则级 `source_addr_id` / `source_identity` / `source_identity_reason`；target 级 `addr_id` / `identity_kind`（`wp`|`cross_module`|`unresolved`）/ `identity_reason`。B 类判定读 `target_type`（report_row / note_section / disclosure_notes / trial_balance / financial_report / adjustments / misstatements / consolidation 等）与 `wp_code` 缺失；C 类用 `ccr_sources` 返回的中文 `reason`。**禁止静默猜测**（design §3.1）。
- [x] 1.3 就地增补校验：只加键、不重排、不改任何现有值——`--write` 后 `git diff` 人工过一遍，确认 `note`(12)/`direction`(11)/`trigger`(7)/`cycle_membership`(4)/`relation`(2) 等人工字段逐字节未变；`--check` 二次跑须 exit 0（幂等）。
- [x] 1.4 target 侧豁免登记：C 类（现 46 not_found + 部分 wp_not_in_catalog）写进 `sources/acknowledgements.json` 新 kind `ccr_target_unresolved`，结构照 `ccr_unresolved`（`covers.ccr_ids` + `evidence`）。**B 类跨模块目标不进豁免**（design §3.3）。
- [x] 1.5 顺修 4 条自相矛盾的既有 `address`（design §1.2：`CW-401` 的 `*`、两条两段串、`CW-413` 尾空格）——本批只登记不删 `address` 字段（删字段留后续批，避免一次动 9 方）。

**验收 1**：`gen_ccr_addr_ids.py --check` exit 0；`git diff backend/data/cross_wp_references.json` 只有新增键；带 addr_id 的 target 边数 ≥ 现 203（ccr_sources ok 数），其余全部有 `identity_kind` 且 C 类在豁免清单里。

## 波次 2：判定档两方接线（R2 第一批）

- [x] 2.1 `cross_cycle_breakage_service`：优先用 `target.addr_id` 判存在性（addr_id 前两段可区分「底稿在但表没了」），无 addr_id 时**回退现 wp_code 判定不漏报**；新断裂类型 `target_sheet_missing` 进 `Literal` 与统计（design §4.1a）。
- [x] 2.2 前端展示：新 reason 补中文文案映射（UI 全中文化铁律），不接 i18n 硬编码。
- [x] 2.3 `linkage_graph_builder._from_cross_wp_references`：有 `addr_id` 直接用，无则回退现有 `_normalize_wp_uri_to_addr_id` 正则（不制造图空洞）；同步更新该函数 docstring（现在自陈「不是可信身份」，改后要说清哪部分可信）。
- [x] 2.4 测试：`tests/test_cross_cycle_breakage.py` + `test_cross_cycle_breakage_pbt.py` 补新分支用例（至少 1 条「删表后能报断裂」）；`linkage_graph_builder` 相关测试补 addr_id 优先 + 回退两路。
- [x] 2.5 台账：`consumer_ledger.json` 的 `ccr-business-rules` notes 补生成器与两方接线状态、7 方「展示档无需接线」；`v2-graph-stale` notes 说明 BP-2 该路径已改（回退分支仍在）。
- [x] 2.6 基线：跑 `acnr_bypass_scan.py` 现算，**BP-2 计数真降了**才改 `bypass_baseline.json`（不许凭猜测删条目）；`--strict` 与 `check_acnr_consumer_coverage.py --strict` 须绿。

**验收 2**：新增「删 sheet 后 breakage 报断裂」用例 ≥1 条且绿；两方既有测试全绿；bypass/coverage 两守卫 `--strict` 绿。

## 波次 3：一致性守卫（R3）

- [x] 3.1 建 `backend/tests/acnr/test_ccr_addr_ids.py`（真实数据不 mock，照 `test_ccr_resolve.py` 风格）三件：命中性（非 null addr_id 能被 `exact_identity` 反查命中或进豁免）/ 自洽性（addr_id 前两段与 wp_code+sheet 可逆推；`unresolved` 必有 reason；`cross_module` 必有 target_type 或 note_section_code/report_row_code）/ 棘轮（`ccr_target_unresolved` 条目数只降不升，照 `test_acnr_bypass_ratchet.py` 现算冻结值写法）。
- [x] 3.2 变异验证三件非恒绿（design §六逐条给了变异点）：改坏一条 addr_id / 把 identity_kind 改成 wp 但 addr_id 留 null / 加一条无豁免的 unresolved，各自必须打红。
- [x] 3.3 既有守卫不破坏确认：`test_ccr_resolve.py`（源侧口径）、`test_acnr_bypass_ratchet.py`、`test_acnr_status_doc_statements.py`（尤其 `_exact_identity_only_release_imports` 钉死导入方清单——本 spec 只经 `ccr_sources` 不新增 `exact_identity` 导入方，若红=设计走偏）。

**验收 3**：新守卫 3 例绿 + 3 组变异全红；既有三守卫绿。

## 波次 4：收口

- [x] 4.1 回归差集：`backend/tests/acnr` 全量 + 触碰到的服务测试（cross_cycle_breakage / linkage_graph_builder / formula_reverse_index）对 HEAD 基线做失败集合差集，新增红为 0（预存红按规约记基线不修）。
- [-] 4.2 INDEX.md / CATALOG.md：本 spec 状态更新；归档时补 `build_spec_catalog.py` 的 OVERRIDES（否则落「未归类」，memory 已记该坑）。
- [-] 4.3 提交推送：只挑本 spec 文件（工作区混并发会话脏文件）；`push_version.py push -c ...` 打版本号。

**验收 4**：回归差集 0 新增红；INDEX/CATALOG 守卫绿；带版本号推送成功。

## 明确不做（R4）

- 不改 9 方业务语义（只换身份来源）；不把 JSON 迁进数据库；不动 `formula` 字段（`WP()` 语义标签保留，addr_id 是加列）；不处理 `query-result-refs`（另立 spec）；不接管报表/附注取值层（Q7）。
- 展示档 7 方接线（本批不做，台账登记）。
- 删 `address` 旧字段（留后续批，须等 9 方全部迁完或明确弃用）。
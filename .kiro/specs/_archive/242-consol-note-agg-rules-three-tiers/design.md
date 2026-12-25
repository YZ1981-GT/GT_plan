# 合并附注汇总三档规则 — 设计

## 0. 现状事实（2026-12-15 读码核实，设计的地基）

- **求和唯一落点** = `backend/app/services/consol_note_detail_apply_service.py::apply_detail_refresh`：
  - 逐映射 `map/map_merge` → `_extract_amounts` → `target_amounts[target_idx][col] += val`（L355-358），`consumed` 防重复累加；
  - `build_note_rows(template_rows, target_amounts, …)` 以**模板行为骨架**生成合并表行（合计/小计重算、手工/锁定/保护格重定位、占位行不写）；
  - 行定位：`source_label` + `source_group/source_group_occurrence`（或 `source_occurrence`），见 `_validate_group`。
- **范围机制已存在**：`_scope_data_leaves(db, project_id, node_key)` → `consol_calc_basis.data_leaves(root)` = 以 node_key 为根的**全部数据叶子**（先序）。`node_key=None` = 不限定（全范围）。直接下属 = 直接子节点各自 `data_leaves`；勾选子集 = 多节点并集。
- **行分组现状**：`consol_note_row_groups.row_groups` 只做表内同名行结构分组（「一、」「（一）」头 + 锚点行），无业务维度；`consol_note_detail_suggest._label_key` 是行名归一化键。
- **模板行 JSON**：`ConsolNoteDetailTemplateVersion.rows` = `[{target_row_id, canonical_name, aliases, sort_order, row_type}]`（JSONB，无 schema 迁移成本）；映射规则 `ConsolNoteMappingRule.mappings` 同为 JSONB。
- **任务 13 已产出的判定素材**：`consol_note_workbench_generate._collect` 已算 `mode: skeleton|by_source`（骨架有无该表）、`group_entities_by_structure` 结构组、来源行 vs 骨架行差集可推出逐行固定/浮动。
- **工作台载荷**：`WbDraftPayload = {table_mappings, row_mappings}`；`load_workbench_source` 的 target 带 `headers`（模板表头，归并键候选列的来源）。

## 1. 总体结构：三个新概念模块 + 两处既有改造

```
consol_note_agg_rules.py        # 新：档位判定 + 归并键启发式 + 范围解析（纯函数，可单测）
consol_note_agg_apply.py        # 新：平汇铺开 + 分组归并的行构造（纯函数，产出 build_note_rows 可吃的形状）
apply_detail_refresh            # 改：读 agg_options → 分流固定/浮动 → 调 agg_apply
build_note_rows                 # 不改：仍以模板行为骨架；浮动行区由 agg_apply 追加到 rows 尾部（合计前）
```

设计原则（ponytail 阶梯）：范围/档位/归并全部**纯函数 + 数据驱动**，金额累加与行构造尽量复用 `apply_detail_refresh` / `build_note_rows` 现有代码路径，不新造求和内核。

## 2. 数据形状：`agg_options`（表粒度）

```jsonc
// 挂在 WbDraftPayload.agg_options（草稿）→ 确认后落 ConsolNoteMappingRule.agg_options
// （实施中修正：mappings 是 list 列放不下同级键 ⇒ 独立可空 JSONB 列 + 迁移 V288，见 D8）
{
  "五-1-1": {                          // consol_section_id
    "scope": {"kind": "direct|all|picked", "node_keys": ["..."]},   // picked 时非空
    "floating_mode": "flatten|by_column",  // 平汇（默认）或按列归并（求和态）
    "merge_column": null | {"header": "单位名称", "index": 1},       // floating_mode=by_column 时
    "merge_column_auto": true           // true=启发式选中，用户改选后 false
  }
}
```

- **缺省语义 = 现状**：无条目 ⇒ `scope=all`、`floating_mode=flatten`、浮动行只在 `by_source` 生成的表出现（档①骨架表来源多出的行仍按现有映射语义累加，不动）。
- 归并键 = **列**而不是行名：`merge_column` 指向平汇后表的某一列（单位列/类型列），分组值取该列单元格文本（归一化比较，复用 `_label_key` 的去空格/全半角口径）。

## 3. 档位判定（R1，纯函数）

`classify_table_kind(template_rows, source_rows_union) -> {"fixed": [...], "floating": [...], "kind": fixed|floating|mixed}`

- 固定行 = 模板 `target_row_id` 身份行；
- 浮动行 = 来源行名（`_label_key` 归一）不在骨架行名集合里的来源行；
- 骨架有但没有任何来源命中的行仍是固定行（值空，现状占位语义）。
- 判定结果放进 `load_workbench` 载荷 `targets[].agg_kind` 与确认回报，前端徽标用。

## 4. 平汇与归并（R3/R5，`consol_note_agg_apply.py`）

**输入**：范围内各企业的来源行（已按现有映射规则处理掉 ignore）、`agg_options`、模板 headers。

**平汇态（flatten）**：每企业浮动行按企业树先序依次铺开：
```
[来源企业A] 行1（金额照抄）
[来源企业A] 行2
[来源企业B] 行1
...
```
行数据带 `_agg_entity`（node_key）+ `_agg_source_label` 溯源键；金额列**原样复制不求和**；文本列（行名等）照抄。

**归并态（by_column）**：平汇结果按 `merge_column` 值分组（组序 = 首次出现序，稳定），每组输出：
```
[组值（首列位置=归并列）, 金额列=组内 Decimal 求和, 其余列=None]
```
- 合计**重算**（组内求和），不采信来源合计行；
- 组内只有一行也输出一行（R8.1），明细行一律不保留；
- 非金额列（除归并列外）留空——设计取舍：明细文本多样，合并语义只保金额与组值。

**幂等（R3.5）**：汇总永远从「来源 + 规则」重算，平汇/归并都是本次重算的中间产物，不在上次输出上叠加。与现有 `apply_detail_refresh` 全量重算模型一致。

**与 `build_note_rows` 的关系（R5.1 混合表）**：
- 固定行区：走现有 `target_amounts` → `build_note_rows` 路径，零改动；
- 浮动行区：`build_note_rows` 产出 `rows` 后，把浮动行区（平汇行或归并行）**插到最后一个合计/小计行之前**（沿用现有「合计放最后」布局口径），占位/保护格重定位逻辑（`remap_protected` 按行名对行号）对浮动行区不适用——浮动行区行无模板身份，保护格只认固定行区行名，天然不冲突；
- 浮动行区行**不写** `_detail_provenance` 的固定行结构（溯源改放 `_agg_provenance`：每行 {entity, source_label, merged_from[]}），避免污染现有 provenance 消费方。

## 5. 范围（R4，复用现成）

`resolve_scope(tree, scope_option) -> list[node_key]`（`consol_note_agg_rules.py`）：
- `all` → [根 node_key]（即现状默认路径）；
- `direct` → 根的直接子节点（仅 `kind=data` 且非差额节点的实体子节点）各自 data_leaves 的并集；差额节点（elim/aggregate）不进企业来源清单；
- `picked` → 勾选 node_keys 各自子树 data_leaves 并集（去重）。

`apply_detail_refresh` 增加可选参 `agg_options: dict | None`；企业过滤发生在**绑定遍历**处：`bindings` 按 resolve 出的 node_key 集合过滤（范围外企业的绑定不标 stale、只是本次不取数——与现有 `out_of_scope` 语义合并）。

## 6. 前端（R7）

- `WorkbenchPane` 目标表节点徽标：`固定` / `浮动` / `混合`（来自载荷 `agg_kind`）；
- 每表「汇总设置」弹层（新组件 `WorkbenchAggSettings.vue`）：
  - 范围单选：直接下属 / 全级次 / 选择节点（选择节点展开企业勾选树，数据 = 现有企业树接口）；
  - 浮动行归并：不平汇（默认）/ 按单位 / 按类型 / 自定义列（下拉 = 该表 headers，候选由后端启发式预选并标注「自动识别」）；
- 「确认并汇总」回报每张表一条中文口径摘要（实施中落点修正：`agg_report` 落在 confirm 返回的
  `applied[]` 逐表条目上——每表一条 `{section_id, title, status, agg_report, applied_entity_count}`，
  失败条目带中文 `code` + `message`；不再是 confirm 返回顶层单一 `agg_report`）；
- `WbDraftPayload` 加 `agg_options`，草稿保存/CAS/导入导出口径不变（导入导出暂不带 agg_options——模板模板化的载体是任务 6 的规则模板，本期只在草稿与规则里存，导出列不扩，避免动 Excel 契约）。

## 7. 错误与防御

- `merge_column` 指向的列在模板 headers 中不存在 ⇒ 422 `MERGE_COLUMN_NOT_FOUND`（中文）；
- 范围内 0 家企业有来源 ⇒ 跳过该表并回报原因（复用 skipped 口径），不写空表覆盖；
- `picked` 勾选的 node_key 不在当前树 ⇒ 400 `NODE_NOT_IN_TREE`；
- 归并列为空文本的行 ⇒ 归入「（未填单位/类型）」组（不丢弃，宁缺勿造反向操作）；
- 全部新纯函数（判定/范围/归并）配单测 + 变异；`apply_detail_refresh` 集成用例走真 SQLite ORM（仿 `test_consol_note_workbench_generate.py` 的世界夹具）。

## 8. 决策记录（用户拍板 + 设计默认）

| # | 决策 | 来源 |
|---|------|------|
| D1 | 平汇与求和两态分离，默认平汇 | 用户 12-15 |
| D2 | 按企业/按类型归并 = 按平汇后表内「单位列/类型列」分组求和，每组一行合计、明细删除 | 用户 12-15 |
| D3 | 范围三选（直接下属/全级次/勾选），每表独立 | 用户 12-15 |
| D4 | 档位全自动判定（骨架=固定、来源多出=浮动），不要求选档 | 用户 12-15 |
| D5 | 另立 spec，不改 generate-target | 用户 12-15 |
| D6 | 合计行重算不采信来源合计 | 设计默认（可改） |
| D7 | 归并结果行除组值与金额列外其余列留空 | 设计默认（可改） |
| D8 | ~~agg_options 存草稿 payload + 规则 JSONB 键，不加列不加表~~ **实施中修正：mappings 是 list 列放不下同级键 ⇒ `ConsolNoteMappingRule` 独立可空 JSONB 列 `agg_options` + 迁移 V288（草稿侧仍是 payload 键，不变）** | 设计默认 → 实施修正 |
| D9 | 导出/导入不带 agg_options（不动 Excel 契约） | 设计默认（可改） |

## 9. 复盘补齐实施增量（2026-12-15，任务 7~10 已实施，本节为设计增量、非改历史）

- **归并列建议单一来源（复盘①）**：`load_workbench` 每表 target 带 `suggested_merge_columns = {unit, type}`（`suggest_merge_columns` 两档独立启发式，同类取最靠左）；前端 `WorkbenchAggSettings.vue` 删除 TS 重实现、只消费载荷值（含「后端改规则前端自动跟随」接线断言），无值降级为「只能平汇」。
- **溯源消费（复盘②）**：`agg_summary` 增 `groups`（by_column 每组 `{label, rows, entity_count, entities[]}`）/ `entity_row_counts`（flatten 每企业行数），`agg_report_line` 明细段按 8 条截断「…等 N 条」；`_agg_provenance` 不再只写不读。**已知局限：行级下钻 UI（点组看由哪几行的哪些列加出）未做**，明细只到确认回报文本。
- **merge_column 校验口径反转（复盘③）**：`resolve_merge_column` 成唯一判据——header 文本为主权威（归一化比对、重名取首个、匹中返回**文本所在列下标**），index 仅辅助（header 缺失/空文本时回退 `0<=index<len(headers)`；空 headers 无法核对按 index 兜底）。文本对不上 ⇒ 422 `MERGE_COLUMN_NOT_FOUND`，不再「列宽够就行」。
- **档位降级告警（复盘④）**：`_agg_kinds` 判据——全局来源行并集非空但本章节键匹配 0 行、或判定抛异常 ⇒ target 带 `agg_kind_degraded: true`（档位仍保守缺省 fixed，页面照常用）；全局并集为空 = 本来就没来源数据，不算降级。外壳徽标显示「固定（来源未对上）」。
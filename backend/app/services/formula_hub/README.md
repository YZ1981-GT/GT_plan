# formula_hub 模块索引

公式管理（D~N 循环）后端服务目录。**只做索引，不改文件命名**（历史命名混用 `linkage_*` /
`checklist_*` / `*_details` / `*_sources` 是既有约定，改名会牵动大量引用，收益不抵风险）。

## 七层链路（从源头到展示）

| 层 | 归属 | 入口 |
|---|---|---|
| 1. 元数据 | `backend/data/formula_meta/*.json` | `backend/scripts/gen/gen_formula_meta.py`（前端 JSDoc 标签 → JSON） |
| 2. 科目登记 | `formula_subjects.py`（`SUBJECTS`） | 每科的 `check_producer` / 数据源 |
| 3. 值绑定三件套 | `{sub}_value_bindings.py`（`BINDINGS` / `REALTIME` / `CHECK_BINDINGS`） | 每科一个文件 |
| 4. 值来源写入 | `checklist_value_sources.py`（+ `checklist_cycle_dispatch.py` 分派九循环注册表） | 统一刷新 `link_workpapers` 步调用 |
| 5. 循环注册表 | `d*_value_sources.py` / `checklist_{d1..n}_details.py` / `linkage_*.py` | 各循环专属记录键 |
| 6. 勾稽 | `{sub}_extra_checks.py`（18 个文件） | 三态产出（ok / failed / not_executed），`formula_subjects` 登记 `check_producer` |
| 7. 门禁 | `backend/app/services/consistency_gate/_*_checks.py` | `ConsistencyGate` 统一跑，blocking 白名单逐循环 |

## 关键文件

- `formula_instance.py`：实例清单（`surfaced_for_wp` 把元数据展开成底稿实例行；D1 的 `@expand` 等）。
- `refresh.py`：统一刷新编排（五步：recalc_tb → generate_reports → link_workpapers → push_formulas → refresh_notes）。
- `table_linkage.py`：明细表→审定表关联注册（`run_linkage`）。
- `detail_seed.py`：明细表跟随四表通用件（D5/D6/D7 共用；D2/D3 各自 `dX_detail_seed.py`）。
- `d_aux_import.py`（在 `d_cycle_extraction/`）：四表辅助余额归集（`no_aux_type` 等 reason 码）。

## 约定

- **勾稽伴生模块一律三态宁缺勿造**：`warn=False` 留痕级；blocking 白名单须真库演练校准（恒 0 = 没门禁）。
- **值绑定 REALTIME 理由写平实中文**（显示给审计员，禁写开发备注 / 模块名 / spec 编号）。
- **分类口径**：`formula_meta` 的 `category` 三值是 `取数 / 计算 / logic_check`；前端 `FormulaManagerDialog`
  的 tab 口径是 `auto_calc / logic_check / reasonability`，两者由前端 `formulaCategory.ts` 归一（2026-12-21 补）。
- **行数门**：主文件 ≤ 800 行（前端 ≤ 1500）；超限抽伴生模块，不许抬白名单上限。

## 已知空洞（设计性，不是缺陷）

- 46 科勾稽为 0 条（K2~K13 等 12 科最大）：宁缺勿造，等有数据口径再补。
- G~N 里大量公式是页面计算（REALTIME）：后端没有同口径写入方，公式中心显示「页面计算」，不是「项目没刷新所以值接近 0」。显式写出的 0（含 M/N 审定锚点）记成 0.00；空白不记，也不写成 0。无记录只表示这条绑定还没有数。

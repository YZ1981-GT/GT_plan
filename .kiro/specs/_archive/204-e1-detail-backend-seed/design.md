# 设计：E1 明细后端自动归集

## 选型
Python 单侧移植，不走 Node 离屏执行器：后端已有 `_build_four_table_extraction`（四表 + 账户级载荷），构造函数是无依赖纯函数；走 Node 需新增 checklist PUT 写白名单、重建产物与 variant 解析，且 PUT 会按 owned 键剥离。落库用直接 upsert（`ON CONFLICT (wp_id, item_id) DO NOTHING`），只 flush 不走 HTTP PUT。

## 模块
- `backend/app/services/e1_detail_seed.py`
  - `build_cash_rows` / `build_bank_rows_from_accounts` / `build_bank_rows_from_leaves` / `build_account_list_rows_from_accounts` / `build_account_list_rows_from_leaves` / `build_digital_rows`：逐函数对应 `e1FourTablePrefill.ts`、`e1BankAccountPrefill.ts`，字段顺序一致，数值用 `js_json_number`。
  - `seed_e1_details(db, project_id, year)`：找 E1 主底稿 → 读四键现状 → 取 extraction → 只补缺键 → 返回逐键结果。
- `workpaper_detail_auto_seed.seed_empty_details` 增加可选 `year`，E1 在码集合内且给了年度时调用上面函数。调用方 `chain_orchestrator._step_push_formulas` 与 `note_workpaper_pull_service` 传 year。

## 口径
- variant：已存 `E1-bank-variant`，否则 `multi`（与后端 `bank_variant` 一致）。
- 键判空：键不存在才写；存在但为空串 / `[]` 也视为已存在，不覆盖（与前端 `allResponses.has` 同口径）。
- 不写聚合键（见需求 4）。
- 写 `created_at/updated_at`、`updated_by` 为空，`content_version` 取默认 1。

## 风险
- 前端对拍夹具漂移：夹具由 vitest 生成，pytest 读取，任一侧改字段即红。
- 外币账户 `fxRate=0` 与 note 提示照搬前端，不臆造汇率。

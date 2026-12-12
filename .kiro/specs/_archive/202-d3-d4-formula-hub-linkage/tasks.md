# D3 / D4 接入公式管理 —— 任务

- [x] 1. 共用件抽出（D2 行为不变）
  - `detail_seed.py`（SeedSpec）、`detail_bringin.py`（BringinSpec）；`d2_detail_seed` / `d2_adjustment_bringin` 改薄壳
  - `d2_value_sources.save` 加 `wp_code`；`linkage_d1.read_field_with_fallback` 加 `prefix`
  - 验收：D2 / D1 既有测试零改动全绿
  - _需求 R1.2, R3.3_

- [x] 2. D3 审定表单一模型
  - 前端 `d3AdjudicationModel.ts`（按性质 SUMIF E/F/G/Q/R/S、账龄审定派生、四态只在期末未审、gap）
  - 后端 `d3_adjudication.py` 移植 + 夹具 `d3_adjudication_parity.json` 双侧对拍
  - `useD3Adjudication` / `useD3CrossSheet` 改读模型；删会话累加与 `adjustment:created` 监听、删 `adjustmentTotals`
  - `useD3Detail.verificationRow` 只核对期末审定
  - _需求 R2.1, R2.2, R2.3_

- [x] 3. D3 后端关联
  - `d3_detail_seed`、`d3_adjustment_bringin`、`d3_value_sources`、`linkage_d3.link_d3`
  - 注册：`wp_table_linkage.json` D3 条目、`HANDLERS`、`ADJUSTMENT_LINKED["D3"] = ("2203",)`
  - `d3_import_aux_balance` 补写借 / 贷发生
  - _需求 R1.1, R1.2, R3.1, R4.1_

- [x] 4. D3 附注主表与页面
  - `d3_note_main` + `tier_a` D3 分支（note_rows / entry_warnings）
  - `useD3FormData` 改 `useChecklistPersistence`；宿主接 `useLinkagePushNotice`
  - _需求 R4.2, R5.1, R6.1, R6.2_

- [x] 5. D4 审定表单一模型
  - 前端 `d4AdjudicationModel.ts`（派生行 N/O/Q/R、四态、手工行、gap）；`useD4Adjudication` 派生行改读模型、`crossValidation` 同口径
  - 后端 `d4_adjudication.py` + 夹具 `d4_adjudication_parity.json`
  - `useD4Disclosure.refreshFromTb` 字段名修正
  - _需求 R2.1, R2.2_

- [x] 6. D4 后端关联与附注
  - `d4_detail_seed`（序时账产品 × 月）、`d4_adjustment_bringin`（6001 → D4-2、6051 → D4-3，只带 AJE）、`d4_value_sources`、`linkage_d4.link_d4`
  - 注册表 D4 条目、`HANDLERS`、`ADJUSTMENT_LINKED["D4"] = ("6001", "6051")`；`adjustment_detail_dims.json` 收入类别补来源
  - `note_writer.legacy_value_keys` 按 `columns` 键兜底认列；`D4.note.main` 四字段；`d4_note_main`（收入模型 / 试算表、成本试算表 6401 / 6402）
  - 宿主接 `useLinkagePushNotice`
  - _需求 R1, R3.2, R4, R5.2, R6.1_

- [x] 7. 回归与变异
  - 前后端相关测试；HEAD 基线 worktree 比失败集合（新增 0）
  - 每处生产修复磁盘变异 RED
  - 离屏执行器重建（前端 builder 改动后）

- [x] 8. 真库与浏览器验证（重药安徽）
  - 备份 → 统一刷新 → 核对 D3-2 / D4-2 / 附注 八、38 / 八、64 / 来源 → 逐值复原
  - 浏览器 D3 / D4 页面与后台更新提示
  - 实际做法：单事务跑关联 + 推送 + 调整分录审批 / 撤回，结束回滚（不需要备份复原）；结果见 design §7.2

- [x] 9. 收尾
  - design 补「实施记录」；memory 精简登记；提交并用 `push_version.py` 推送

- [x] 10. 续修：分析表 / 结构表 / 导入入口（design §7.4）
  - D3-4 借贷合计、D4-6 指标、D4-7 月度、D4-9 客户结构接入刷新（逐格跟随，人工格保留）
  - D4-2 / D4-10 / D4-14 导入入口与 D4-13 AI 上下文修正；D4-28 合同负债科目
  - 回归（与 HEAD 比新增 0）、单区域 vue-tsc、变异、真库回滚验证；提交推送

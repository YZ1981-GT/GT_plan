# 三档汇总规则——实测与复盘关键结论（自 tmp_* 沉淀，2026-12-17）

## 实施与验证基线
- 主体实施：`consol_note_agg_rules.py`（classify_table_kind / resolve_scope / suggest_merge_columns / merge_group_key）/ `consol_note_agg_apply.py`（flatten / merge / resolve_merge_column / merge_column_found / agg_insert_index）/ `consol_note_workbench_service.py`（agg_kind_degraded 判定）+ V288 迁移 + WorkbenchAggSettings.vue（提交 bcb66fc90 / v1.0.547）。
- 复盘①~④（任务 7~10，2026-12-15）：归并列建议单一来源（后端现算，前端删 TS 重实现）；溯源消费（agg_summary.groups / entity_row_counts，agg_report_line 按 8 条截断；行级下钻 UI 未做=已知局限）；merge_column 校验口径反转（header 文本主权威，文本不符 422 MERGE_COLUMN_NOT_FOUND）；agg_kind 降级告警（来源行并集非空但章节键匹配 0 行 ⇒ agg_kind_degraded=true，外壳徽标「固定（来源未对上）」）。

## 验收证据（聚合摘要）
- 后端：consol_note 全家族 pytest 绿（agg_rules / agg_apply / confirm_report / payload_persistence / source_trace 核心选集）；前端 workbench vitest 绿；vue-tsc scoped 新增 0；浏览器 127.0.0.1 混合表全链路回报明细 + 徽标/告警条 + 控制台 0 error。

## 变异记录（2026-12-17，五组全打红，sha256 磁盘未改）
| 变异 | 靶点 | 打红测试 |
|---|---|---|
| 金额求和错(+1) | merge_floating_rows 组内累加 | test_consol_note_agg_apply.py |
| 组序不稳(reversed) | 组遍历序 | test_merge_group_order_is_first_appearance |
| 合计重算跳过(首项不累加) | 金额列聚合 | test_merge_sums_all_group_members |
| 校验反转(恒 True) | merge_column_found | confirm_report 选集 |
| 降级告警失效(恒 False) | agg_kind_degraded | test_consol_note_agg_payload_persistence.py |

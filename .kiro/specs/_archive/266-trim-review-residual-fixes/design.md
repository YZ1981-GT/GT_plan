# 设计：C 类裁剪复盘遗留缺陷修复

## 1 决策

| 编号 | 决策 | 不选的方案与原因 |
|---|---|---|
| D1 | 读取方改读当前视图：新增纯函数 `note_content_utils.current_table_view(td)`，在 `effective_table_data` 之上把顶层 `name/headers/rows` 换成与旧镜像同名的投影表（没有同名表取第一张），只在内存、不写库 | 写入方每次刷新顶层镜像：投影器设计就是不持久化 `_tables`，前端保存会带回旧顶层；物化会改变内容摘要（跨会话 CAS 409 增多）、丢掉 `_cell_meta`、影响 `has_obscured_data` 的骨架判定，且写入点多、漏一个就复发 |
| D2 | K1 坏账兜底只在「K1-2 有效行坏账全为 0 且 1231-03 未审数非 0」时生效，总额进账龄组合 r1 | 一律按试算表：K1-2 填了逐户坏账后应以明细为准；按审定数：K1-1 审定 = 未审 + 调整，会把调整计两次 |
| D3 | 批量导入导出在 `acnr/manifest.list_import_export` 一处把页签目标换成主底稿（`host_workpaper_id`），条目另带 `resolved_wp_id`（原子底稿 id）供旧包核对 | 在 `ChecklistResponseWriter` 入口统一改：B60 整册组件有意直接写 B60-1；子底稿分叉或 `?sub=1` 时页面读写的就是子底稿，统一转写会让这些页面保存后数据「消失」 |
| D4 | 单张失败仍按整张底稿快照回滚（现行行为），同底稿此前已成功的页签在报告里改为失败并写明已随整张底稿回滚 | 逐张保存点：多个导入路由在路由函数里 commit，批量路径虽只 flush，但改事务边界的影响面大，收益只是少回滚几张同底稿页签 |

## 2 R1

```python
def current_table_view(table_data):
    etd = effective_table_data(table_data)        # 非底稿来源 / 投影为空 ⇒ 原对象
    if etd is table_data: return table_data
    tables = [t for t in etd.get("_tables") or [] if isinstance(t, dict)]
    name = str(table_data.get("name") or "")
    main = next((t for t in tables if name and str(t.get("name") or "") == name), None) or (tables[0] if tables else None)
    return etd if main is None else {**etd, "name": main.get("name"), "headers": main.get("headers") or [], "rows": main.get("rows") or []}
```

接入：`note_validation_engine` 本年 `context.note_data` 与 `_load_prior_notes`；`custom_query/fetchers/disclosure.note_tables` 先取 `effective_table_data`（它按 `_tables` 逐表输出）；`wp_note_linkage_service` 两处 `_extract_note_current_total(current_table_view(...))`。

不改的读取方（原因）：`pdf_export_engine`（入口传空列表，死路径）；`note_source_resolvers` 的坐标取值（按模板表序与坐标绑定，换成投影表序会错位，底稿来源章节的附注公式已走 `note_formula_tables.formula_view`）；`note_is_empty_calc` / `note_semantic_offline_export`（判空与完成度，不比金额）；写入路径（已被 WriteGate 挡住）。

已知局限：`wp_note_linkage` 按 `account_name` 比 TB 审定数，K1 这类有备抵的科目会比出净额与原值之差，这是该检查本身的口径（没有前端调用方），本 spec 不改。

## 3 R2

- `K1Sources` 增加 `provision_unadjusted: float | None`（试算表 1231-03 叶子 `unadjusted_amount` 合计，与 `load_tb_audited` 同一叶子口径；取不到为 None）。
- `_K1DetailAggregation` 增加 `has_provision`（任一有效行坏账准备非 0）。
- `k1_detail_combo_baddebt`（`_detail_target` 与 `_derive` 共用 `_baddebt_values`）：`not has_provision and provision_unadjusted` ⇒ `(0, 未审数, 0, 0)` 并加告警「K1-2 没填坏账准备，K1-1 坏账准备未审数按试算表 1231-03 列示于账龄组合 …」；否则沿用明细汇总。
- 前端 `useK1Adjudication.syncUnadjFromK12`：K1-2 各行坏账准备全为 0 时不写坏账准备、账龄坏账、性质坏账三组未审数，返回消息说明。

## 4 R3

- `manifest.list_import_export`：`resolve_instance` 得到 `wp_id` 后 `host = await host_workpaper_id(db, wp_id)`；条目 `wp_id = host or wp_id`，`resolved_wp_id = 原 wp_id`。`jump_route` 不变（打开子底稿由路由守卫转主底稿）。
- `import_plan.align`：manifest 声明的 `wp_id` 属于 {拓扑 `wp_id`, 拓扑 `resolved_wp_id`} 都算一致。
- `bulk_import_service._execute`：记 `{wp_id: [已成功页签]}`；`rollback_single` 某底稿后，把同底稿此前成功的页签报告改为 `failed`，`errors` 追加「同一底稿的 {页签} 导入失败，已随整张底稿回滚到导入前」。

## 5 验证

各项单元测试 + 变异；回归对 HEAD 干净 worktree 求差；R2/R4 真库：7 个项目统一刷新前后对比 K1-1 坏账、K1 附注主表与告警；浏览器看华氏 K1-1 与附注。

# 设计：C 类裁剪、统一刷新与一键抽凭缺陷收口

## 1. 现状（2026-12-30 现扫）

- 表级裁剪键来自模板页签名（`sheet_trim_key`），底稿索引编码来自 `wp_account_mapping`。两套编号同号不同义：页签 D2-6 是「关联方及交易检查表」，底稿 D2-6 是「D2-6至D2-13」整册（分类表给它 12 张页签）。`wp_progress_service._trimmed_predicate` 与 `sheet_trim_state.annotate_wp_code_rows` 直接拿表级键比底稿编码。7 个单体项目共 539 张底稿被判为已裁剪。
- 新判定在真库现算（探针 `tmp_c_trim_eval/probe_new_rule.py`）：华氏 125 → 115，各项目误判的 7~11 张恢复显示（D2-6、D4-13、D4-33、E1-11、E1-18~20、F2-35、F2-58、I1-10、D2-5），没有新增误判。
- 子编码底稿有 12 张存过数据（4 个项目共 36 条）：与主底稿内容不同 12 条、主底稿没有 21 条、相同 4 条。打开子底稿时整册组件用子底稿 id 读写，后端写入方（刷新 / 一键抽凭 / 台账）只写主底稿。
- 一键抽凭目录 98 张表中 12 张落在默认裁剪页签（含 E1 银行日记账 = E1-31 IPO 专项表）。
- 并发会话正在改 `wp_progress_service.get_overdue`、`manager_dashboard_service`（逾期与经理看板接入 `_trimmed_predicate`）、`WorkpaperEditor.vue`、`useWpRenderer.ts`、`ProjectDashboard.vue`、`WorkpaperList.vue`、`WorkpaperWorkbenchView.vue`。本批只改 `_trimmed_predicate` 函数体，不碰它们的块；前端避开这几个文件，提交按块暂存。

## 2. 决策

**D1 整张底稿判定（R1）**：`sheet_trim_state` 新增 `WorkpaperTrimJudge`，持有 `SheetTrimState` 与「编码 → 页签键集合」。页签键集合读 `workpaper_sheet_classification`，按 `WpClassificationService._build_wp_code_candidates` 的候选顺序取第一个有记录的编码，去掉 `底稿目录`、`GT_Custom` 与取不出键的页签；进程内缓存，按行数与最大 `updated_at` 判断是否失效。
- 判定：粗裁 `scope.decided_by(编码)` 已裁 ⇒ 已裁；否则页签键非空且每个键 `state.reason(键)` 都有值 ⇒ 已裁。附注、审定表等锁定页签永远不裁，所以含这些页签的整册不会被判为已裁。
- `_trimmed_predicate`、`annotate_wp_code_rows` 改调它。前者保留 `(判定函数, 读取失败)` 返回形态，并发会话的两处调用不用改。
- 委派 `delegation_guard` 用严格版（读取失败抛 `TrimScopeUnavailable`）。

**D2 一键抽凭接入（R2.1）**：`BatchTarget` 加 `trim_key`，按 item_id 推 `{科目}-{n}`（`L2-L2-4` 这类重复前缀吃掉），推不出的显式登记：D1 → D1-13、D2-vc-* → D2-7、D3-vc-* → D3-7、E1-largecheck-pack → E1-23、E1-bank-flow-pack → E1-31、F1-vc-* → F1-7、G8 → G8-6、G9 → G9-6、G10 → G10-7、G11 → G11-5、G12 → G12-6、H10 → H10-4。守卫：每个 `trim_key` 都在裁剪清单里，且属于同一科目。`list_batch_targets` 标 `trimmed` / `trim_reason`，`ready=False`。`_process_target` 遇到已裁剪的表返回 409，防止绕过列表直接提交。

**D3 推送回执（R2.2）**：`RunResult.trimmed_writes`。推送引擎在写底稿条目且动作为写入时，按 `rule.target.sheet_code` 查 `SheetTrimState`，记 `{rule_id, wp_code, sheet_code, item_id, trim_reason}`，进 `summary` / `detail`；统一刷新的推送步骤摘要带上条数与前几条。写入行为不变。

**D4 子底稿转主底稿（R3）**：新端点 `GET /api/workpapers/{wp_id}/host`（readonly）。子底稿与主底稿编码的 `wp_code_overrides` 值相同、且值在整册专属组件集合里、主底稿存在时，返回 `host_wp_id` 与 `sheet`。`sheet` 取子底稿页签里第一张未裁剪、且不是底稿目录的页签名。子底稿 `checklist_responses` 有与主底稿不同、或主底稿没有的条目时，返回 `blocked=true` 加逐条清单，不转。前端在 `WorkpaperEditor` 路由的 `beforeEnter` 守卫里调用它，可转时 `replace` 到主底稿并带 `sheet`；被挡时照常打开，由 `GtWpRenderer` 显示提示条（数据来自同一端点）。只读工具 `backend/scripts/check/check_sub_workpaper_divergence.py` 列出全部条目；`--copy-missing --apply` 只把主底稿没有的条目复制过去（经 `ChecklistResponseWriter`），不删子底稿数据，不碰内容不同的条目。

**D5 裁剪建议（R4）**：伴生 `c_class_trim_hints.py` 放规则表（页签键 → 试算表科目前缀 / 比较口径 / 说明）。试算表审定数按 `standard_account_code LIKE 前缀%` 求和（同 `_trial_balance_has_balance` 写法），整体重要性读 `Materiality.overall_materiality`。`plan_view` 给命中的表加 `keep_hint`，并把 `default_trim` 置 False；科目级加 `all_zero`。前端 `cClassTrimSelection` 新增 `hintRestoreKeys`；弹窗顶部列出「建议保留但当前已裁剪」并提供「按建议恢复」。

**D6 分类必填（R5）**：`_Context.eligible` 要求 `not defaulted`；撤销（remove）不受资格限制，维持现状。上级项目经 `projects.parent_project_id` 读分类，为 A 组或资本市场时 `plan_view.classification.parent_warning` 给出提醒。

**D7 导出前提醒（R6）**：伴生 `note_export_freshness.py`，查三件事：`platform_jobs` 中 operation ∈ {formula_hub_refresh, headless_note_refresh}、状态 ∈ {queued, running, retry_wait}、本项目、`payload_ref->>'year'` 等于本年度的任务；`disclosure_notes.is_stale` 计数；带裁剪联动面包屑、`is_empty`、但 `note_has_manual_content` 为真的章节。结果追加到 `meta.delivery_warnings`。附注编辑页、项目附注导出、交付中心三处入口都接入。

**D8 重要性前置（R7）**：`batch-targets` 返回 `materiality: {performance: 值|null}`，弹窗顶部在没有重要性时直接提示。风险整批设置：弹窗加「全部表风险」下拉，写到每张表的 `plan.risk`。

**D9 其余消费方（R8）**：QC 汇总、归档未签字、导出包都改用 D1 的判定过滤；一致性门禁 `_probe_wp` 已裁剪时返回 `trimmed`（下游按既有惯例给 not_applicable）；前端三处列表带 `trim_state` 并过滤 `trimmed`。

**D10 预检提速（R9.1）**：①`voucher_extract` 在 `skip_sampling_snapshot` 为真（run_plan 第 2 次起）时不算 `closing_excluded`；②`probe_population` 的多个 k 用一次 `LIMIT max(k)` 查询；③无重要性时 `key_count` 用第一次统计的前 N 笔现算，不再做第二次统计。结果不变的守卫：同一种子在改前、改后抽出的样本相同。

**D11 截止表补齐（R9.2）**：`criteria_format` 新增 `panel`（与 window 相同，但金额下限读 `amountThreshold`）。登记 `D2-cutoff-samples`（参数键 `D2-cutoff-params`）、`E1-cutoff-bank-rows`、`E1-cutoff-other-rows`（参数键 `E1-cutoff-params-bank|other`），默认取侧都是 both。行样式按页面字段生成，同时写 `_gt`，台账读行的号码键与日期键补上 `invoiceNo`、`revenueDate`。

## 3. 验证

- 后端：新判定的表驱动用例（D2-6 / D4-13 / E1-11 不算已裁；F1-6 / E1-26 / K8-5 算；S 循环粗裁；区间码；读取失败）、一键抽凭目录键守卫、推送回执、host 端点三态、裁剪建议、资格、导出提醒、预检样本不变。每组做变异验证。
- 真库只读对照：7 个项目看板「已裁剪」数与探针一致。
- 前端：vitest + 区域类型检查；浏览器在陕西华氏验证：看板与工作台、D2-6 跳转、一键抽凭列表、C 类弹窗建议。
- R10 端到端：陕西华氏，先存指纹，测完经平台撤销 / 删除并刷新后比对。

## 4. 实施后更新（2026-12-30）

上文是立项时的设计，下面记实施时与它不同的地方，原文不改。

- **D4**：端点实际是 `GET /api/workpapers/{wp_id}/account-host`（`routers/wp_account_host.py` + `services/wp_account_host.py`），子底稿要有读权限，主底稿没有读权限就不转。前端守卫并入主路由 `beforeEach`（`router/workpaperAccountHost.ts`），不是路由级 `beforeEnter`；被挡时用通知提示（不自动关闭）并列出前 5 个条目，没有在 `GtWpRenderer` 加提示条。`edit_level_impact_inventory.json` 已重生成。
- **D5**：建议规则没有按科目前缀求和。借款类沿用 `trim_subject_scope.evaluate_subjects`（含发生额），存货、减值准备按科目名称取（存货不含跌价准备 / 进销差价 / 材料成本差异，上下级只算外层），没录重要性时只给说明、不给建议。
- **D7**：没改 `note_word_exporter.py`（HEAD 已超行数白名单）。提醒放在 `delivery_warnings` 最前面（响应头超长时从末尾截断）；交付中心传 `include_stale=False`，过期章节在它的确认框里已经列出。
- **D9**：一致性门禁 `_probe_wp` 没有调用方，真库主底稿也从不整张被裁，没改。导出包在提交端点按判定排除整张已裁剪的底稿并返回 `skipped_trimmed`（全部已裁返回 409），不在执行器里悄悄过滤。归档完整性的「缺失 / 未签字 / 过期」排除已裁底稿，「未解决复核意见」不排除；读不到判定时不排除。委派读不到判定时拒绝（503）。
- **D10 补充**：`voucher_sampling_plan.reconcile_once`。两段抽取内，同一会话按（项目，年度，科目集合，账套版本）缓存总体完整性核对；直接调用不缓存。它和设计里的三处一样属于重复统计，且是剩余重复里耗时最多的一处。有重要性时不算 `kth_hits`（多扫一次没有用处）。
- **D11**：只登记 E1-21 / E1-22（`E1-cutoff-bank-rows` 只抽 1002、`E1-cutoff-other-rows` 只抽 1012，参数键 `E1-cutoff-params-bank|other`，格式 `panel`）。D2 截止测试页不登记：D2 模板（三本工作簿共 27 张表）和华氏 render-config 的 24 个页签都没有截止测试，页面打不开，写进去没人看得到；台账读行的号码键与日期键因此也不用补。新行样式 `e1_cutoff`（凭证号、日期、金额、对方账户，备注留空，「是否跨期」由页面现算）；合并时去掉页面自带的空行；前端读入与保存都保留 `_gt`，页面截止取数面板带上本表 `item-id`，与一键抽凭按表互相排除已抽。E1 截止表的备注页面不显示，证据说明按「没有说明栏」报告、不写。
- **R10 发现（待拍板，未改代码）**：
  - 其他应收款附注（八、9）不跟随调整分录：`K1.note.main` 先取 K1-1 审定表条目现算净值，K1-1 一个条目都没有时才退回试算表；K1-1 的调整列要在页面 K1-4 同步调整分录后才有值。7 个真实项目里 6 个 K1 底稿净值与试算表净值不一致（差 3,834.60 ~ 6,175,325.43 元）。D2 / D3 / D7 的附注主表有「与试算表对不上就改取试算表并告警」的保护（`tier_a._HUB_NOTE_MAIN`），K1 没有。
  - 回收站永久删除调整分录组只删 `adjustments` / `adjustment_entries`，留下指向已删分录组的复核任务（状态 approved）和处理事件。

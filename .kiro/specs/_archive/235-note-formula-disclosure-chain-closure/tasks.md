# 附注公式管理与披露表取数链路收口 — 任务

> 依据 requirements.md R1~R5 与 design.md 波次划分。铁律：任务完成须有实际代码+测试证据，外部依赖如实标 `[ ]*`。

## 波次 1：R2 失败统计口径分层

- [x] 1.1 现扫钉死设计性跳过 reason 枚举（note_formula_generator.py L600-700 区间 reason 字面量全清单），落 design 附录或本任务备注
      → 枚举落 `note_formula_provenance._DESIGN_SKIPPED_REASONS`（精确 8 条 + 前缀 4 条）；skipped 分支 reason 全集现扫确认：章节没有第N张表/循环引用/找不到存储位置/目标行超出表格/本行金额为空/审核类不回填 + evaluate 的公式为空/取不到/除数为0/算式写法无法识别/引用的单元格都没有数
- [x] 1.2 迁移 V293/R293：note_formula_run 加 skipped_count 列（NOT NULL DEFAULT 0，IF NOT EXISTS，R 配对）
- [x] 1.3 ORM NoteFormulaRun 加 skipped_count（models/note_formula_models.py）
- [x] 1.4 execute_with_run 改口径：failed_count 只计 failed/error；设计性 skipped 计 skipped_count；非设计性 skipped 仍计 failed；result 返回 skipped 计数
- [x] 1.5 守卫：新测试断言口径分层 + 枚举与执行器 skipped 分支 reason 字面量一致（判据收窄到 status=skipped 的 dict + evaluate 的 return None 形态，避免误扫生成阶段 notes）+ 反向自检（前缀不误吞正常语义）；变异验证：执行器加全新未登记 reason ⇒ 打红 exit 1，还原 ⇒ 绿 exit 0
- [x] 1.6 既有 note_formula_run 相关测试不回归：test_note_formula_run_skip_taxonomy 6p + test_formula_provenance_report_schema 9p（含 AST 断言 execute_with_run 仍调 _note_run_lock/_advisory_lock）合跑 15 passed

## 波次 2：R3 死锁治理

- [x] 2.1 execute_note_formulas 章节锁改用 note_section_write_kernel 同一 advisory（同 ns 同 key）
      → `_advisory_lock` 已改 `_ADVISORY_NAMESPACE=0x6E6F7465` + key `note_section:{pid}:{year}:{section}`（波次 1 顺手做）
- [x] 2.2 执行器读章节 SELECT 行锁策略 → 🔴 **真库演练推翻原设计**：原计划补 FOR UPDATE，但重药安徽真库
      复验（job 12fc1a9f）证明离屏链多章节并发刷新时多事务各自 FOR UPDATE 不同章节因连接池交错成环、
      **加剧**死锁（治理后单轮 9 次 vs 治理前更低）⇒ 已**回退 FOR UPDATE**，同章节串行靠 advisory 锁保证，
      跨章节不加行锁（generator 读章节 select 无 with_for_update，注释钉死裁决）
- [x] 2.3 锁序铁律注释写进代码（执行器 _advisory_lock + generator 读章节处；write_kernel/wp_disclosure_sync 原有注释保留）
- [x] 2.4 锁序守卫：test_note_formula_lock_order.py 3 例（advisory 同命名空间 / SELECT **不**带 for_update / write_kernel 锁序不反）；
      变异验证：去 advisory 统一 ⇒ 打红、还原 ⇒ 绿
- [x] 2.5 真库死锁复验（多轮）：🔴 **改善显著但未根除，如实标注**（➜ 后续已由独立 spec 根除，见本节末尾 2026-12-21 收口标注）——
      · 治理前（FOR UPDATE 引入前）历史死锁：12-20 全天 25 次（多分布在 8 点档刷新）
      · FOR UPDATE 引入后单轮（job 12fc1a9f，09:46）：9 次死锁（加剧，已回退）
      · 回退 FOR UPDATE 后单轮（job 467d99ca，09:50）：**3 次死锁**（八、6/八、16，ShareLock 交叉等待）
      · 结论：advisory 锁统一 + 回退行锁把死锁从单轮 9 次降到 3 次，但**未根除**。
      剩余 3 次死锁根因 = 离屏渲染器多章节并发刷新的 ShareLock 交叉（空章节八、6/八、16 也触发），
      属离屏链并发模型的深层问题，超出本 spec R3「锁命名空间统一」范围 ⇒ 另立并发模型治理项，
      不在本 spec 假绿标完成。正向只读演练（_deadlock_drill.py 15 轮死锁 0）证明统一锁序本身不成环。
      脚本 tmp_refresh_verify/_deadlock_drill.py + _deadlock_baseline.py
      ✅ **2026-12-21 已由 spec `note-stale-concurrency-deadlock-closure` 根除**（本条状态由 `[ ]*` 改 `[x]`，上方原文按 append-only 保留不回改）：该 spec 波次 2 把底稿同步三条写路径（sync_from_workpaper / sync_from_html / 批量编排）纳入与 stale 写同一 advisory 锁序、波次 3 补端点死锁有限退避重试；波次 4.2 真库演练重药安徽 + 和平物流各 3 轮一键刷新全部 succeeded、`pg_stat_database.deadlocks` 每轮增量 0（基线单轮 2~3 次）⇒ 上面记的「剩余 3 次」已归零。
      收口证据见该 spec tasks.md 波次 2~4 与 `tmp_note_stale_deadlock/`。

## 波次 3：R4 通道竞争可发现性

- [x] 3.1 formula_push 写附注章节时检测「覆盖更新的 workpaper 数据」⇒ formula_push_run detail 记 warning
      → engine.py `_push_note` 覆写 last_sync_source 前判「原来源 workpaper/workpaper_html 且本次 wrote」⇒ `ctx.result.add_warning`（进 detail.warnings + summary.warnings，一键刷新 push_formulas 步 warnings[:5] 可见）；纯 unchanged 不告警
- [x] 3.2 workpaper 同步覆盖 formula_push 写过且底稿无对应披露数据的章节 ⇒ sync 结果回报 overridden_formula_sections
      → wp_disclosure_sync_service `sync_from_workpaper` 覆写前判原来源 formula_push ⇒ 收集 section_id 进单章返回值 + manual_override 拦截分支补空键保持集合一致 + batch 聚合顶层汇总（sorted 去重）+ router SyncFromWorkpaperResponse 模型声明字段（防 response_model 过滤）
- [x] 3.3 前端附注页提示条补公式覆盖提示（✅ 2026-12-21 落地，4d6ecec6c）：后端回报的 `overridden_formula_sections` 经 `postHeadlessSyncPayload` 读入 `HeadlessSectionResult.overrodeFormulaPush`（仅有接管时挂键、常态不带多余键保键集合一致断言），`runHeadlessDisclosure` 透传到 `HeadlessSyncOutcome`，`describeWorkpaperPull` 汇总为中文提示行「以下章节原由公式推送维护、本次已改由底稿披露表接管」并入刷新提示。测试 4 文件 47 例全绿（noteWorkpaperPull / headlessFramework / useNoteRefresh / noteHeadlessDisclosure），vue-tsc 本批 0 错。
- [x] 3.4 构造场景验证 → test_note_channel_race_disclosure.py 7 例（陈旧 warning 触发条件/wrote 保护/overridden 收集/拦截分支键一致/batch 汇总/router 声明/反向自检）全绿；变异验证：去 formula_push 检测 ⇒ 打红、去 sync 收集 ⇒ 打红、还原 ⇒ 绿
- 回归：test_disclosure_sync_characterization（golden 键集合 +2 已登记）+ test_formula_push_batch_c_note + test_wp_disclosure_sync（返回键 +1 已登记）合跑 47 passed

## 波次 4：回归与收口

- [x] 4.1 附注公式域测试全集回归：锁序守卫 3p + 执行器 19p + 通道竞争守卫 7p + 口径分层守卫 6p
      合跑 35p；pull/characterization/push_batch/wp_sync/headless 合跑 83p；全绿无回归
- [x] 4.2 重药安徽真库一键刷新复验（多轮）：
      · V293 迁移手动落库 + schema_version 登记（checksum 全文对齐，热重载不跑迁移铁律处置）
      · R2 口径分层真库生效：succeeded 章节 failed=0 / skipped=6793（治理前 188 全混 failed）
      · R3 死锁：发现 FOR UPDATE 加剧死锁（单轮 9 次）⇒ 回退 ⇒ 降至单轮 3 次（未根除，见 2.5）
      · 附注数据不回归（刷新 succeeded，八、1 等带值章节正常）
- [x] 4.3 提交推送（✅ 2026-12-21 现扫核实：实施主体已随 3d52da076 入库 dev1.0，17 文件含三件套/迁移 V293+R293/守卫 3 件/路由与服务改动；工作树干净无残留）

## 进度记录

（实施时追加）

- 2026-12-21 收口现扫（归档评估会话）：
  · 任务 4.3 已随 3d52da076 入库（git log 核实 17 文件清单与任务描述一致），勾选补齐。
  · 🔴 上一会话登记的「附注 Word 导出 template 模式导出空骨架 bug」经复现核查**定性推翻——非 bug**：
    模板模式导出把每节内容包进 w:sdt 内容控件（DELIVERABLE_LINEAGE_CONTENT_CONTROL_ENABLED 默认开，
    deliverable-lineage-content-control 设计特性），python-docx 的 doc.paragraphs/doc.tables 不下钻 sdt
    ⇒ 探针读到「21 段 0 表」是口径假象。实证（tmp_word_diag/，华氏 a7fc75e5 真库）：
    Word COM 打开 template 导出件 = 2164 段 / 47 表 / 18643 词（完整）；递归 XML 计数 all_p=1864/all_tbl=47；
    关控件开关后 doc.paragraphs=481/tables=47（内容逐字节同，仅结构包裹不同）。
    教训：**docx 计数判据必须区分「body 直接子级」与「递归全部」——sdt 包裹后 doc.paragraphs 恒小，
    平台自己的测试早记载过这一行为（test_note_template_mode.py L87-91 / word_doc_utils.iter_all_paragraphs）**。
  · 剩余 1 个 `[ ]*`（3.3 前端接线）与 1 个 pending 属后续批；2.5 死锁已于 2026-12-21 由独立 spec `note-stale-concurrency-deadlock-closure` 根除（真库 6 轮演练死锁 0），
    spec 保持活跃不归档（R3 死锁治理需另立并发模型 spec；R4 前端提示条属 UI 消费层接线）。

# 公式管理 P0 复盘后续收口 — 设计

## 现状（2027-01-01 现扫）

- `_guarded`（`consistency_gate/_helpers.py`）用 `async with db.begin_nested()` 包方法体。`_impl.py` 的检查多数在方法内 `try/except` 吞掉异常后正常返回 ⇒ 保存点走 RELEASE，PG 事务已中止，RELEASE 报 `InFailedSQLTransactionError`，保存点没有回滚，外层事务保持中止（探针 `tmp_fm_p0_followup/probe_savepoint.py` 实测：随后 `SELECT 42` 失败）。既有级联用例只测了异常向外抛的形态。
- 试算表右值：F1/F3/F5/G1/G4/G5 取「页面保存值 → 推送快照 → 实时试算表」。I/K 系直接用实时试算表。真库 5 个推送键与当前试算表审定数全部一致，属潜在风险。
- 装配：F/G/I/N 用 `load_subject_entries`（`code` + `code-%` 全合并），D/D1/D4/E1/H/JK/L/M 九处各自只读主底稿，约 30 行重复。写入方早已用 `wp_account_host.host_workpaper_id` 统一落主底稿；真库子底稿数据只有 F2-22~25 各 1 行。

## 设计

### D1 保存点（R1）

`_guarded` 改为显式持有保存点：

1. `nested = await db.begin_nested()`；
2. 方法体抛异常 ⇒ `nested.rollback()`，产出 `{id}.exception`（现行为）；
3. 方法体正常返回 ⇒ 尝试 `nested.commit()`；失败说明方法体里有查询失败被吞 ⇒ `nested.rollback()`；返回值已是 error 则原样保留（内层原因更具体），否则改为 `{id}.exception`，原因「检查过程中数据库查询失败，结果不可信」。

rollback 也失败时不再兜底，异常上抛（说明连接已不可用，不能假装后续检查还能跑）。

### D2 试算表右值（R2）

F/G 系各加一个取值函数 `tb_side(entries, items, live)`：`live` 不为 None 时返回实时值，保存值存在且差额超过 0.005 时在说明里追加「页面保存的试算表数 x 与当前试算表 y 不一致，已按当前试算表核对，请重新推送」；`live` 为 None 时按原顺序取保存值。推送时（`entry_checks` 传 `tb_rows=None`）行为不变。

改判据理由：原设计「页面手工键优先」是为保留人工录入，但门禁要回答的是「审定合计是否等于当前试算表」，试算表数不是审计师该改的值。页面与门禁的差异在说明里显示，不静默。

### D3 统一装配（R3）

`load_subject_entries` 改为：

- 主底稿：同项目、`wp_code = code`、未删除、最近更新的一张（与 `wp_account_host._host_id` 同口径）；
- 子底稿：`wp_code LIKE code-%`，且 `account_of_table(sub) == code`、`same_account_component(sub, code, overrides)`、不是 `is_per_sheet_bundle`、不在 `trimmed_workpaper_ids`；
- 先子后主合并，主底稿同键覆盖；
- 原因文案沿用三种（没有底稿 / 已裁剪或删除 / 未编制）。

九处旧 loader 改为调用它。D1/D4 专用 loader 同样替换。

> **实施后更新（2027-01-01）**
> - D1：「commit 失败再 rollback」实测无效（SQLAlchemy 在 RELEASE 失败后把保存点置为失效，不再发 ROLLBACK TO SAVEPOINT）。改为仍用 `async with db.begin_nested() as nested`，方法正常返回后、退出前先在底层连接上执行 `SELECT 1` 探测事务是否中止（`_helpers._transaction_aborted`，只探真实 PG 会话；替身 / SQLite 没有中止语义不探），中止则 `nested.rollback()`。第一版改成 `nested = await db.begin_nested()` 会让全部测试替身（返回 async 上下文管理器、不可 await）报 TypeError，且 `patch(db.execute)` 注入的异常会被探测误判成事务中止，都已避开。
> - D2：F、G 共用一个 `formula_hub/tb_side.resolve_tb_side`，不各写一份。说明分两种：推送快照键不一致提示「请统一刷新」，页面保存键不一致提示「请在页面更新」（统一刷新不改页面键，一律写「重新推送」会误导）。
> - D3：补两条口径。①主底稿整张裁剪（`trimmed_workpaper_ids`）⇒「已裁剪或删除」，与 QC / 归档一致。②没有主底稿时，同组件子底稿照样算本科目的（写入方 `host_workpaper_id` 找不到主底稿就原样写子底稿、页面也不转）；全部裁剪 ⇒「已裁剪或删除」；只有不同组件子底稿 ⇒「本项目没有」。`uq_wp_index_project_code` / `uq_working_paper_project_index` 保证同一编码只有一张底稿，「最近更新的一张」实际不会多选。

### D4 验证（R5）

- 保存点：在 `test_consistency_gate_status.py` 既有真 PG 级联类扩一例「内层吞异常」。
- 右值：F/G 既有测试文件扩用例（快照与实时不一致、只有快照、只有实时）。
- 装配：真 PG 用例（`pg_tx` 回滚事务）造主底稿 + 同组件子底稿 + 不同组件子底稿 + 已裁剪子底稿。
- 真库对比：改动前后对 8 个真实项目只读跑门禁，按 `(项目, 检查名)` 比较状态。

## P1（P0 验收后细化，2027-01-01 现扫）

### 现状

- 项目看板打开时只跑 1 次门禁（`POST /api/projects/{pid}/consistency-check/run`，`ProjectDashboard.refresh`）。公式健康度（`GET /api/formula-health/{pid}/{year}`，`formula_health_service._consistency_gate_stats`）不在看板上，而是挂在「公式看板」弹窗的折叠区里；折叠着也会在弹窗打开时请求并完整跑一遍门禁。两者同时出现 = 在看板页叠开公式看板，或在试算表 / 报表 / 附注页打开公式看板。
- 两处口径不同：看板卡片的计数含「调整额快照→实时」一项，公式健康度不含。
- 门禁没有任何结果缓存；唯一的缓存是会话级裁剪判定（`db.info`）。

### D5 健康度按需加载、与看板卡片同一口径（R6）

- 前端：`FormulaDashboardDialog` 里的 `FormulaHealthPanel` 改为折叠区第一次展开时才挂载（`<details @toggle>`），之后保持挂载。打开公式看板弹窗不再在后台跑门禁；用户展开才请求，每次都现跑，不展示旧结论。
- 后端：`formula_health_service._consistency_gate_stats` 改取 `ConsistencyCheckService.check_full_chain(...)["execution_summary"]`（看板「数据一致性」卡片同一服务），两处计数口径一致（都含「调整额快照→实时」一项）。失败仍返回 `available=false`。
- 综合分逻辑不变（门禁无已执行项或不可用时显示「—」）。

第一版设想是后端去掉门禁、面板内「展开区块才请求」，但综合分以门禁已有结论为前提，弹窗打开时综合分会恒为「—」，改为按需挂载整个面板。

没选的方案：

- 后端按「项目 + 数据指纹」缓存：指纹要覆盖门禁读的全部表（试算表、报表、附注、底稿、响应、重要性、裁剪、覆盖文件……），漏一个就会展示旧结论，且 `checklist_responses` 是否有 `updated_at` 等未核实，风险大于收益（一次门禁 0.2~0.6 秒）。
- 进程内合并在飞请求：不同请求各有会话，只能合并同时在飞的调用，先后打开照样各跑一次。

### D6 活性巡检固定入口（R7）

- 入口：`python scripts/run.py check-gate-liveness [--check --blocking-only]`（统一入口没有分组，按现有扁平命令名登记）。只读，库连不上 exit 3 不变。
- 离线守卫：分类逻辑抽成纯函数 `classify`（输出与改动前逐行一致）；`tests/test_gate_check_liveness_classify.py` 不连库，覆盖六类结论、P0 勾稽按权威输入判恒死、非 blocking 不拦、白名单来源常量与门禁入口都在、每个有 check_producer 的科目都有门禁入口、blocking 白名单的 id 都由产出方声明。真库运行仍由人在发布前执行。
- 写守卫时查出 `_declared_ids` 只认 `EXTRA_CHECK_IDS`，D1 / D3 的产出模块没有这个常量 ⇒ 它们的勾稽要产出过才出现在报告里，恒不产出时直接消失。已补按 `CHECK_*` 常量回退；真库 D1 因此多露出 5 条从不产出的 warning 级勾稽（不在 blocking 白名单，`--check` 不拦）。

## P2（P1 验收后整理，等用户拍板；2027-01-01 真库现扫 8 个真实项目）

### R8「未执行」是否阻断签字

现状：`CONSISTENCY_GATE_ENFORCEMENT` 默认 `observe`，一致性门禁对签字 / 导出只给 warning。`enforce` 下拦「severity=blocking 且状态为失败 / 未执行 / 异常」的项（`CheckItem.would_block_when_enforced`），合伙人可在签字门禁里逐项确认放行（V217 `consistency_gate_acknowledgements`，按指纹匹配，数据变了确认失效）。各循环公式中心勾稽的「未执行」(`.nodata`) 一律是 warning 级，`enforce` 也不拦；会被拦的「未执行」来自旧体系三角勾稽（VR-*）与基础检查（试算平衡等）。

真库：8 个项目在 `enforce` 下每个会被拦 16~17 项。其中 16 项在 8 个项目里都一样，是 16 条旧三角勾稽「未执行」（F5 营业成本、G1/G7/G11/G14、H8、I1/I3、J1×2、K8/K9、L1/L8、M6、N2）；集团项目另有「试算平衡」未执行（没有单体试算表）。真失败只有两个项目各 1 项（K1 其他应收款坏账勾稽、D4 营业收入 6001）（`tmp_fm_p0_followup/p2_stats.json`）。

| 选项 | 做法 | 效果 / 风险 |
|---|---|---|
| A 维持 observe | 不改 | 现状：签字不受门禁影响，只看提示 |
| B 切 enforce，不改分级 | 改配置 | 8 个项目都会被 16~17 项拦住，其中「未执行」16 项，合伙人要逐项确认；主要是未编制底稿，噪音大 |
| C 切 enforce，blocking 只拦「失败 / 异常」，「未执行」降为提示 | 改 `would_block_when_enforced` 的状态集合 + 签字页文案 | 真失败必须处理或确认；未执行只提示。风险：底稿根本没编制的科目不拦 |
| D 切 enforce，「未执行」要求逐项确认但不拦（签字前必须勾选「已知悉」） | 新增确认类型 + 前端 | 最严的可操作版本，改动最大（后端判定 + 签字页 + 审计留痕） |

建议：C。理由：「未执行」大多是没编制的底稿，拦住签字会让合伙人批量确认、确认失去意义；真正的数字不一致（失败）必须处理。

### R9 页面与门禁口径对齐

| 项 | 页面现状 | 门禁 / 推送 | 真库 | 选项 |
|---|---|---|---|---|
| G4 债权投资试算表科目 | 试算表数读 `G4-1-adj-tb-1501`（真库 0 行 ⇒ 页面试算表数恒 0、差异恒等于净值）；「带入调整」按 1501 / 1502 取分录；审定事件发 1501 | 平台科目映射与推送都是 1504（新准则债权投资；1501 在标准科目表是旧准则持有至到期投资） | 6 个项目有推送快照 `G4-1-tb-amount` | A 页面改为 1504：试算表数读推送快照 / 实时 1504（键名 `G4-1-adj-tb-1501` 按既有裁决不改名，只改取值来源），带入调整取 1504/1505；B 不改 |
| I1 / I3 / I4 / I6 差异列 | 「审定合计 − 试算表**未审数**」 | 「审定合计 − 试算表**审定数**」 | 有 AJE 时两处差额不同 | A 页面改比审定数（与门禁、F/G 页面一致）；B 门禁改比未审数（即核对「未审数是否取对」，另一种审计口径）；C 两者都显示 |
| F5 试算平衡表数 | 只读手工键 `F5-1-adj-tb-6401`（真库 0 行 ⇒ 页面恒 0）；键名只写 6401，审定合计含主营和其他业务成本 | 6401+6402（推送快照 `F5-1-tb-amount` 7 个项目都有） | — | A 页面没手工值时带入推送快照（与 F1 / F3 一致）；B 不改 |

建议：G4 选 A、I 系选 A、F5 选 A。都是页面向平台口径靠拢，不改门禁。

## P0 / P1 实施后对 P2 的影响

P0 已让门禁在有实时试算表时按实时值核对并在说明里写出页面保存值的差异，所以上表的页面偏差在门禁说明里可见，但页面本身仍显示旧口径。

# 公式可解释性与可运维性收口 — 任务

> 任务按交付单元合并。每批做完就验证 + 变异，不攒到最后。
> 全部改动在隔离 worktree `tmp_formula_explain/wt`（基线 `b0af60dfd`）内完成。

## 批 1：后端 fail-closed 与失败留痕（R3 + R4）

- [x] 1. 现状复核：逐处现读五个底稿求值调用方对 `errors` 的处理，确认 design §1 的事实仍成立
  - 五处逐个现读通过，design §1 事实全部成立（见勘误 E1 对"该迁移哪几处"的更正）
  - _Requirements: R3.1_

- [x] 2. 新增 `evaluate_wp_formula_value()` 安全入口，并把调用方改为经它取值
  - 实际只迁移 `prev_wp_field.py` 一处；`wp_formula.py` 两处按勘误 E1 回退，`tier_a_seed.py`
    与 `coordinator.py` 按勘误 E2 不迁移
  - 行为逐值等价：原文案、原日志、原跳过语义不变（候选回归新增失败 0）
  - _Requirements: R3.2, R3.3_

- [x] 3. 建 errors 消费守卫 + 棘轮，配双向变异
  - `backend/tests/formula_hub/test_wp_formula_eval_error_consumption.py`（6 例）
  - 现算：5 个调用方全部已消费，`_UNCONSUMED_BASELINE` = 空集
  - 变异 M1~M4 全 RED + 阴性对照 GREEN（`probes/mutate_r3.py`，逐字节恢复已校验）
  - _Requirements: R3.4, R3.5_

- [x] 4. 附注失败 run 独立留痕：新增 `record_run_failure()` 并改 `execute_with_run` except 分支
  - 独立会话 commit；留痕失败不掩盖原异常；原事务那条保持 `running` 不改 failed
  - _Requirements: R4.1, R4.2, R4.3_

- [x] 5. R4 判据：四个真实事务用例（回滚 / 提交 / 留痕自身失败 / 直调留痕）+ 变异
  - `backend/tests/formula_hub/test_note_formula_run_failure_durability.py`
  - 一次性 PG 库跑（`probes/run_r4.py` 建库 → 跑 → drop，零污染共享库）：基线 4 passed
  - 变异「删掉 `record_run_failure` 调用」→ RED ✓
  - _Requirements: R4.4, R4.5_

## 批 2：可解释性（R1 + R2）

- [x] 6. `report_freshness` 新增 `stale_reason()` 并把 `is_effectively_stale` 改为其薄包装
  - `STALE_REASONS` 四类码与中文；`row_status()` 追加两键，既有键逐字不变
  - `status_note()` 的「已过期」扩写为带类别，拿不到类别时退回「已过期」
  - _Requirements: R2.1, R2.2, R2.3, R2.4, R2.6_

- [x] 7. 报表来源端点与**视图端点**透出过期原因；跑全部 `row_status` 读者回归
  - `ReportProvenanceResponse` 与 `ReportRow` 各加两字段（见勘误 E7：只改来源端点不够）
  - 读者清单守卫 `test_report_freshness_readers.py` 全绿
  - _Requirements: R2.5_

- [x] 8. R2 判据：四类各一例 + 等价性断言 + 变异
  - 穷举 216 组断言 `is_effectively_stale` ≡ `stale_reason(...) is not None`
  - 变异 M5~M7 全 RED（M7 把布尔判定换成第二份独立实现 → 22 failed，证明等价性断言有效）
  - 既有夹具 `Shape` 加 `row_stale_reason`，视图与导出两处断言分类（加强判据，见勘误 E8）
  - _Requirements: R2.1, R2.2_

- [x] 9. 报表来源 tooltip 展开：失败原因、运行错误、逐项输入、截断与脱敏双提示
  - 接口补 `error_code` / `inputs` / `run`；输入上限 12 项 + 「另有 N 项」
  - 过期提示改显示具体类别
  - _Requirements: R1.1, R1.2, R1.3, R1.4, R1.5, R2.5_

- [x] 10. 附注单元格溯源弹窗同口径展开（`CellTraceDialog`）
  - 展示格式化抽到 `utils/provenanceDisplay.ts`，报表与附注共用一份（不写第二份）
  - 顺带补 `CellSourcesResult` 缺失的 `formula_run` / `inputs_redacted` 类型（后端早已返回）
  - _Requirements: R1.1, R1.2, R1.3_

- [x] 11. R1 前端判据：组件测试覆盖失败态 / 截断 / 脱敏 / 过期类别 + 变异
  - `ReportProvenanceTooltip` 9 例（新增 6）、`CellTraceDialog` 11 例（新增 4）
  - 变异 M8~M10 全 RED（不渲染错误码 / 过期丢类别 / 明细不逐项）+ 阴性对照 GREEN
  - _Requirements: R1.1~R1.4_

## 批 3：可运维性与体验（R5 + R6 + R7）

- [x] 12. 新增 `propagation_retry.py`：`retry_failed()` + `requeue_dead_letters()`
  - 复用 `publish_one` 与 `enqueue`；不自写投递；不动 `attempt_count`
  - 跨项目 `outbox_id` 显式拒绝（不静默跳过）
  - 两个动作都写审计
  - 交付：`retry_failed` / `requeue_dead_letters` / `_own_failed_rows` / `_audit`，`MAX_RETRY_BATCH=50`
  - _Requirements: R5.1, R5.2, R5.3, R5.4, R5.7_

- [x] 13. 两个项目级端点 + 端点级用例（真发请求）
  - `require_project_access("edit")`；非成员 / 只读 / 跨项目 id 各一例
  - 交付：12 例端点级用例全绿；变异 M11~M16 全 RED
  - _Requirements: R5.1, R5.3, R5.4_

- [x] 14. 前端传播状态：续轮询判据修正 + 重试/重新入队按钮 + `canEdit` 门控
  - 判据改 `state === 'running' || retrying > 0`
  - 交付：`FormulaPropagationStatus` 18 例全绿；变异 M17~M20 全 RED
  - _Requirements: R5.5, R5.6_

- [x] 15. 只读态按钮禁用 + 菜单角色对齐 + 守卫
  - `FormulaManagerDialog` 写操作绑 `:disabled`；`ThreeColumnLayout` 角色补 `eqcr`
  - 守卫配变异（去掉禁用绑定必红）
  - 交付：`formulaReadOnlyAndRoleGuard.spec.ts` 6 例；变异 M21~M24 全 RED
  - _Requirements: R6.1, R6.2, R6.3, R6.4_

- [x] 16. 发布记录与公式变更历史分页（后端 + 前端同批）
  - 发布记录走**游标**（非 admin 可见性在 Python 过滤，OFFSET 会错位）；历史走 `limit`+`offset`
  - `limit` 加上下界（历史端点原先无上界）；两处返回体都不做破坏性变更
  - 交付：后端 13 例 + 前端 9 例全绿；变异 M25~M32 全 RED
  - _Requirements: R7.1, R7.2, R7.3, R7.4_

## 批 4：真库清理与收口

- [x] 17. 清理脚本 `clear_stale_report_calc_errors.py`（默认 dry-run）
  - 现算校验 + 项目白名单 + `row_to_json` 备份 + 回退 SQL + `--check`
  - 交付：`backend/scripts/fix/clear_stale_report_calc_errors.py` + 14 例判据
    （`tests/formula_hub/test_clear_stale_report_calc_errors.py`，含双向对照与「同串混用」）
  - 勘误 E21（白名单 2 → 7 个项目，按 UUID）/ E22（前提判据掩盖漏判已修正）
  - _Requirements: R8.1, R8.2, R8.3, R8.4, R8.5_

- [~] 18. 真库 dry-run 并把结果交用户放行；放行后 `--apply` + `--check`
  - 未放行不写库
  - **已完成**：真库 dry-run + `--check` + 「`--apply` 缺 `--confirm` 被拒」三种模式实测，
    跑完库里仍是 56 行（逐条复查未写）。前提核验 0 处违规、白名单外 0 个项目。
  - **待用户放行**：`--apply --confirm`（会清 7 个测试项目共 56 行的 `calc_error` 字段，
    不动金额 / `is_stale` / 不删行；备份 + 回退 SQL 落 `backend/backups/`）
  - _Requirements: R8.2, R8.3_

- [x] 19. 全量回归与类型检查差集
  - 后端：102 个选集文件（按「源码真实出现被改模块名」生成）与干净基线 worktree 差集：
    候选 375 失败 = 基线 375 失败，**新增 0**（2137 个节点逐个对比）
  - 前端：71 个选集 spec，候选 **795 收集 / 0 失败**（绝对结果；基线那 5 条是借联接跑的环境产物，见 E19）
  - 全量 `vue-tsc`（40GB 堆）：基线 1086 / 候选 1086，**added 0 / resolved 0**，两侧均无 OOM
  - 区域 `vue-tsc` 判据配变异证明（注入 `number → string` 报 TS2322）
  - Ruff：改动文件全绿（3 条 F401/E402 经基线同口径核对为预存，未动）
  - 行数门：用生产门禁本体按清单核对 44 个文件全部合规，并配正向对照（造 900 行文件必被点名）
  - 变异汇总表：36 个语义靶点全 RED + 3 个阴性对照全 GREEN（见上方汇总表）
  - _Requirements: 全部_

- [x] 20. 浏览器实测关键路径
  - 报表金额 tooltip 看到失败原因与输入明细；过期行显示具体类别
  - 公式管理只读账号看到禁用按钮；传播失败面板出现重试按钮
  - 写入型操作只在【测试】项目做并清理对账
  - 交付：见上方「浏览器实测记录」——R7 分页 / R1 溯源 / R2 过期类别 / R5 零失败态 / R6 可编辑态
    均在候选树真实环境通过；**3 项真库无数据或需建账号的路径如实登记为未覆盖**，
    由组件测试 + 端点级用例 + 变异承担
  - _Requirements: R1, R2, R5.6, R6.1_

- [ ] 21. 推送
  - 分离头 worktree 跑暂存树自洽检查；`push_version.py push HEAD:dev1.0` 带版本号与主要变动
  - 推送前 `git ls-remote` 核对远端头；前移了就在新头上三方合并后重跑回归
  - _Requirements: 全部_

## 验收勘误登记

> 实施中与 design 不符的现状、被推翻的前提、范围外发现，一律登记在此，不回填改 design 正文。

### E1 `wp_formula.py` 两处迁移已回退（design §3.3 的表格据此作废）

design §3.3 计划把 `wp_formula.py` 的 `_evaluate_tier_a_value` 与 `save_formula` 改调安全入口。
实际改完跑回归：**新增失败 29 个**，全部同一根因 —— 既有测试用
`monkeypatch.setattr("app.routers.wp_formula.evaluate_wp_formula_expression", ...)` 打桩，
换 import 后模块上没有这个属性；另有 `test_contract_guards::test_g8a_...` 直接断言源码里出现
该函数名。分布：`test_tier_a_writeback_save` 10 / `test_tier_a_detail_seed_properties_pbt` 7 /
`test_tier_a_writeback_characterization` 5 / `test_formulas_endpoint_extraction` 4 /
`test_wp_formula_save_gate` 2 / `test_contract_guards` 1。

裁定：**回退 `wp_formula.py`**。理由 —— 这两处本来就正确判了 errors（守卫把它们扫成「已消费」），
迁移的唯一收益是少一处自觉，而代价是改 29 个 D-cycle 契约用例的打桩目标 + 1 个源码字符串判据，
超出本 spec 范围且触动的正是"errors 非空不写值"这一行为的既有判据。

🔴 **明确否决「同时 import 两个名字」的假兼容**：那样 29 个用例 patch 旧名字、生产代码走新名字，
打桩不生效而测试照绿 —— 守卫假绿比不改更糟。

### E2 `tier_a_seed.py` 与 `coordinator.py` 不迁移

- `tier_a_seed.py` 的求值器是**依赖注入**（8 个 render 策略模块传入，测试按调用方模块 monkeypatch）。
  迁移要动 8 个注入点与对应测试，与 E1 同类的收益/代价失衡。
- `coordinator.py::_eval` 把 errors 原文并入 `scope_failures.detail` 给用户看，换安全入口会丢原因。

两者都已正确消费 errors，由守卫覆盖。最终**只迁移 `prev_wp_field.py` 一处**（零新增失败）。

### E3 R4 用例必须另开事件循环前释放全局连接池

首版用例 A 通过、B 与 C 全挂在 `_advisory_lock` 取连接阶段，报 `Event loop is closed` /
`'NoneType' object has no attribute 'send'`。根因：pytest-asyncio 每例一个新事件循环，而
`async_session()` 用模块级全局 engine，池里缓存着上一例循环的连接。已加 autouse fixture
每例后 `await engine.dispose()`。

### E4 变异脚本必须校验变异后语法

N1 阴性对照首版把靶点缩进写成 4 空格（真实是 12 空格），被当子串命中后把下一行拼成 20 空格缩进
→ IndentationError → 守卫因 collect 失败而红，**看起来像"判据有效"其实是靶点写错**。
已在 `mutate_r3.py` 加 `compile()` 校验：变异后语法错一律报「靶点写错」而不计入 RED。

### E5 选集不能按文件名模糊匹配

首版回归选集用正则 `coordinator` 匹配文件名，把 `test_task25_materialize_coordinator_pg.py`、
`test_task5_run_coordinator.py` 等无关的 PG 测试带进来（109 failed）。改按"源码里真实出现被改模块名"
生成选集后为 50 个文件、基线 18 失败。

### E6 共享终端会被其他会话 Ctrl+C 打断

本批两次长跑被打断（`^C`）。后续全部长跑改 `Start-Process -WindowStyle Hidden` + 日志轮询。
另：加管道后 Python 按 locale(gbk) 编码 stdout，非 ASCII 标记会 `UnicodeEncodeError` ⇒
脚本输出只用 ASCII 标记。

### E7 只改来源端点不够：视图端点的 schema 会静默丢弃新字段

design §3.2 只写了"报表来源端点透出过期原因"。实测报表**视图**端点
（`GET /reports/{pid}/{year}/{type}`）已经把整个 `row_status` 展开进行 dict
（`{**_row_fields(r), **statuses[r.row_code]}`），但 `ReportRow` schema 没声明新字段，
**pydantic 直接丢弃** —— 结果是「视图只说已过期、tooltip 却能说出原因」的不一致。

是我自己给视图加的断言抓到的（`_assert_view` 里 `got[code].get("stale_reason") is None`）。
已给 `ReportRow` 补两个字段。**教训**：路由把 dict 整体展开时，新增键能否出到前端取决于响应
schema 是否声明，改了 `row_status` 这类被多处展开的返回值，必须逐个响应模型核对。

### E8 既有测试用"整 dict 相等"断言返回值，加键必红

`test_row_status_and_note` 原本写 `assert status == {三个键}`。R2 追加两键后必红。

处置是**加强而非降级**：改成分开断言「既有三键原样」+「新键符合预期」。整 dict 相等看着严格，
实际是两头不讨好 —— 以后每次加键都红，却挡不住既有键被偷偷改值。

同时给 `_freshness_world.Shape` 加 `row_stale_reason`，让视图与导出两处断言**原因分类**而不只是
布尔；导出的期望值也改成按完整 `row_status` 口径算（只传 3 键会算出不带类别的「已过期」，与导出
实际内容不符）。

### E9 worktree 跑前端测试要先 `npm ci`，且 jsdom 不在 lockfile 里

worktree 内无 `node_modules`。按铁律不能用联接（vitest 双实例 + 别的会话删 worktree 会顺着联接
删真目录），必须 `npm ci`（实测 1236 包 / 34 秒）。但 `jsdom` 虽写在 package.json 里却没被 npm ci
装上（主树 651 个包 vs worktree 650），需单独 `npm install --no-save jsdom@25.0.1`，否则 vitest
报 `MISSING DEPENDENCY Cannot find dependency 'jsdom'` 并显示「no tests」而不是报错退出。
### E10 共享终端的 `PYTHONPATH` 被别的会话指向了它自己的 worktree

批 3 开工时裸跑 `python 探针.py` 查接口签名，发现 `app` 包解析到
`D:\GT_plan\tmp_note_table_formula_refresh\verify_wt\backend\app` —— 共享终端里
`$env:PYTHONPATH` 被另一个会话设成了它的 worktree（`sys.path[1]`）。

**影响评估（已实证，不是推断）**：复现「污染的 PYTHONPATH + pytest」实测
`app.__file__` 仍落在候选树 —— pytest 的 prepend 导入模式把 `backend/` 插在
`sys.path[0]`，压过 PYTHONPATH 里的条目 ⇒ **批 1 / 批 2 的 pytest 结果与回归差集依然有效**，
只有裸 `python script.py` 的探针受影响（它的 `sys.path[0]` 是脚本所在目录）。

处置：**不改共享终端的变量**（会破坏别的会话），改用 `probes/run_py.ps1` —— 用
`ProcessStartInfo` 给子进程单独的 `PYTHONPATH` / `DATABASE_URL` / 编码。顺带两个坑：
PS 5.1 把无 BOM 的 `.ps1` 按 ANSI 读 ⇒ 脚本里**只能用 ASCII**（中文注释直接破坏语法）；
PS 5.1 的 `ProcessStartInfo` 没有 `ArgumentList`，参数要拼成 `Arguments` 字符串。

### E11 R5 的实现细节与 design §3.5 两处不符（以代码为准）

1. design 写「归还消费权后再调 `publish_one`」。现读 `publish_one`：它自己做状态转换
   （成功 → `published` + `published_at` + `last_error=None`；失败 → `failed` +
   `attempt_count += 1` + `last_error`），且接受任何非 published 的行 ⇒ **重试不需要预先改
   status**，手工改反而绕过它的状态机、还让人工反复重试绕开 `max_attempts` 保护。
2. `publish_one` → `_deliver` → `_release_locks_before_deliver` 内部会 `db.commit()`
   （为避开 handler 独立会话与本事务的环形等待）⇒ 批量重试是**逐条落库**，一条失败不会把前面
   成功的条目一起回滚。首版 docstring 写的「只 flush 不 commit（路由负责提交）」是错的，已改。
3. `_deliver` 判已消费时返回 `False` 但**不抛**，`publish_one` 仍把该行标 `published`
   —— 终态是对的（不重复刷下游 + 状态收敛），首版 docstring 说「整条跳过」不准确，已改。

### E12 `signing_partner` 不是系统角色，不能写进菜单角色清单

design §3.6 写「菜单角色补 `eqcr` / `signing_partner`」。现读 `UserRole` 枚举只有
`admin / partner / manager / auditor / qc / eqcr / readonly / site_lead` 八个；
`signing_partner` 只是 `assignment_service.ROLE_MAP` 里的**项目分派角色键**（映射到
`ProjectUserRole.partner`）。菜单过滤是 `item.roles.includes(role)`（按**系统**角色匹配）
⇒ 写进去是永远匹配不到的死条目。**只补 `eqcr`**，并在守卫里加「清单不得出现非系统角色」。

`readonly` / `site_lead` 不加：该文件里没有任何菜单项给这两个角色，惯例是它们只看
`roles: null` 的条目，单独为公式页破例会造出新的不一致。

### E13 只读未绑禁用的写操作按钮是 **8 个**，不是 design 说的 5 个

不手写清单，按代码自身的判据扫（handler 里调了
`guardFormulaMutation` / `evaluateFormulaMutation` 的就是写动作）：13 个写动作 handler 里
8 个有模板按钮，**7 个完全没绑 `:disabled`**（`onAddFormulaRow` / `onSaveAllFormulas` /
`onApplyFormulas` / `onRestoreGlobal` / `startEdit` / `onRestorePresetFormula` /
`onDeleteUserFormula`），另 1 个（`openNoteFormulaEditor`）有 `:disabled` 但只判
「选没选中章节」、不含只读。全部 8 个已绑，守卫把这条判据固化成「从源码派生」而非手写清单。

运行时 `guardFormulaMutation` **保留**（纵深防御）：改造解决的是「按钮可点、点了只弹提示」。

探针写错一次：`re.findall(r"<(el-button|...)\b[^>]*?>")` 带捕获组只返回**组内容**（标签名），
模板匹配全空 ⇒ 看起来「一个按钮都没有」。必须 `finditer` + `group(0)`。

### E14 R7 两处分页方式不同，依据是过滤发生在哪一层

- **发布记录 = 游标**。非 admin 的可见性规则④（模板）在 Python 里逐条判定，SQL 的 OFFSET 作用
  在过滤**前**的行上 ⇒ 第二页会跳过或重复不定数量的可见记录。游标 `(published_at, id)` 加在
  `base` 上，admin 直取与非 admin 扫描两条路径都受同一条件约束。判据：
  `test_cursor_paging_does_not_skip_or_duplicate_for_non_admin`（10 条里 5 条可见，逐页必须
  恰好得到这 5 条且与一次取全完全一致）。
- **公式历史 = limit + offset**。过滤全在 SQL 里，OFFSET 口径正确。

**design 里「追加 `offset` / `total`」与「历史返回体改分页信封（待拍板项 1）」两条都不执行**：
两处返回体都保持原形状（发布记录信封加 `next_cursor` 是**追加**键，历史保持裸数组）
⇒ 破坏性变更归零，待拍板项 1 **不再需要拍板**，直接销案。

顺带修两个真缺陷：
1. 历史端点 `limit: int = 100` **没有上界**，而每条还要算 `current_version`（逐条查库）
   ⇒ 一个 `limit=100000` 的请求就能把连接池和 CPU 打满。已钉 ≤200。
2. 翻页改动暴露了一类我差点引入的 bug：`@change="load"` / `@click="loadHistory"` 直接绑函数名，
   el-select 的 change 会把**新值**、@click 会把 **PointerEvent** 当第一个实参传进去 ⇒
   `append` 收到真值、换筛选/刷新变成「追加 + 用旧游标」。全部改成显式 `load()` / `loadHistory()`，
   并各配一条行为级用例（M31 / M32 变异钉死）。

### E15 「加载更多」后结果提示会被自己的收起逻辑吃掉

`FormulaPropagationStatus` 的弹层只在「有失败明细」时可展开。重试成功后失败数归零 ⇒ 弹层当场
收起，**用户看不到「已重投 N 条」**。是用例红了才发现（不是设计时想到的）。
已把「刚做过人工动作」与「有未处理死信」一并纳入可展开判据（死信行已搬出 outbox，窗口里可能
一条失败都没有，原判据下死信入口根本点不到）。

### E16 变异 M19 两次存活，暴露「同一保护写了两处」与「只测了一个方向」

- 首版靶点打在 `runAction` 的 `acting.value` 复查上 ⇒ **GREEN**。真因：按钮本身已绑
  `:disabled="!!acting || …"`，禁用的 el-button 不触发 `@click`，那条复查**没有可达路径**。
  按既有教训（「两套机制互相兜底 ⇒ 变异只改一份，守卫照绿」）删掉冗余分支。
  分界线：**权限类检查保留纵深防御，并发 / UI 状态类检查只留一处**。
- 改打在 `:disabled` 绑定上，**仍 GREEN**。真因：自我重入其实是 `:loading` 挡住的
  （Element Plus 的 loading 按钮不可点），`:disabled` 里的 `!!acting` 真正负责的是**跨动作互斥**，
  而我只测了「重试中点重试」一个方向。补「死信重投中点重试」用例后转 RED。

教训：变异存活先问「这段代码到底有没有可达路径」与「我的用例测的是哪个方向」，
别急着给它补一条顺着现有用例形状的断言。
### E17 `limit: int = Query(...)` 会打断「直接当普通函数调用路由」的既有测试

给公式历史端点的 `limit` 加上下界时写成 `limit: int = Query(100, ge=1, le=200)`，回归差集当场
**新增 13 个失败**，全是 `sqlite3.ProgrammingError: Error binding parameter 4: type 'Query' is not supported`
（`test_formula_audit_log_get` 6 / `test_formula_history_production_wiring` 3 /
`test_formula_audit_log_year` 2 / `test_workpaper_formula_scope` 2）。

根因：这些用例**直接 `await get_audit_log(pid, year, ...)`**（不经 HTTP）。FastAPI 的
`Query()` 默认值只在 HTTP 依赖解析时被替换，直调拿到的就是 `Query` 对象本身，被当 SQL 参数绑定。

正解是 `Annotated[int, Query(ge=1, le=200)] = 100` —— 默认值仍是普通 `int`，直调正常，
HTTP 层照样 422。**不改那 13 个既有用例**（它们的调用方式是合法的，改动面也在别的 spec 域里）。

### E18 新增路由必须在鉴权配方守卫里登记

`test_formula_hub_endpoint_authz::test_routes_reconcile_with_recipes_and_unchanged` 要求配方涉及
模块里的每条生产路由，要么在配方表、要么在 `_UNCHANGED_ROUTES`（带理由）。两个新端点未登记 ⇒ 红。

该配方套件是**连真库**的（`text()` 裸 SQL + world 夹具），我不在无 PG 环境里写无法验证的配方。
按守卫自身契约登记豁免，理由里**点名覆盖它的测试文件**（可伪证，不是空话）——
与同文件里 `GET …/propagation` 的登记写法一致（它也指向 `test_propagation_status.py`）。

### E19 基线树借联接跑前端测试不是可信基线；候选的绝对 0 才是证据

批 3 前端差集：候选 **795 收集 / 0 失败**；基线 773 收集 / 5 失败。那 5 条经逐条读失败原文确认
是**借用联接 `node_modules` 跑基线**的环境产物，不是真实回归：

- 2 条 `Hook timed out in 15000ms`（`src/test/setup.ts:87`）—— 走联接的 I/O 慢导致超时；
- 3 条 `ThreeColumnLayout` 的「FormulaManagerDialog 首次打开后没有挂载」/「empty VueWrapper」
  —— 栈里出现 `../../../wt/.../node_modules/@vue/test-utils`，基线树源码 + 候选树依赖的组合让
  `defineAsyncComponent` 的动态导入没按预期解析。

裁定：差集方向仍然安全（新增 0），而且**候选侧 795 个用例一条不红**是比差集更强的绝对结论。
基线树的 node_modules 联接跑完即 `cmd /c rmdir` 拆除（已核验候选树依赖完好）。

### E20 两条既有前端断言随本次契约变化同步（加强，不降级）

- `FormulaHistoryTab.rollbackVersion.spec.ts` 断言首屏 GET 的 `params` 整体相等，R7 多带一个
  `offset: 0` ⇒ 必红。改成 `{ limit: 200, offset: 0 }`（继续整体相等，不放宽成 `objectContaining`）。
- `noteListFormulasWiring.spec.ts` 用正则钉 `:disabled="!noteEditTarget"`，R6 改成
  `"formulaReadOnly || !noteEditTarget"` ⇒ 必红。改成**两条**断言：既要有 `!noteEditTarget`
  也要有 `formulaReadOnly`（比原来的单一字面量更难被偷偷改掉一半）。
### E21 R8.3 的项目白名单是按过期快照写的：实际是 7 个项目、不是 2 个

requirements R8.3 写「只触及 `甲测试有限公司_2098` 与 `【测试】安徽链路复刻有限公司_2025`
两个测试项目」。2026-12-01 现算（逐项核实，不按名字分组）：

| 项目 | 软删 | 年度 | 行数 |
| --- | --- | --- | --- |
| 某测试集团有限公司北京分公司_2098 | 否 | 2026 | 8 |
| 甲测试有限公司上海分公司_2098 | 否 | 2026 | 8 |
| 乙测试有限公司_2098 | 否 | 2026 | 8 |
| 甲测试有限公司_2098 | 否 | 2026 | 8 |
| 【测试】安徽链路复刻有限公司_2025 ×3（同名三份） | 是 | 2025 | 24 |

合计 **7 个 project_id × 8 行 = 56 行**，全在 `cash_flow_supplement`、同一组 8 个行次
（CFSS-003/004/005/007/009/011/012/013）、`generated_at` 全为空、全部 `is_stale`。

🔴 口径陷阱：首查按 `p.name` 分组只得 **5 组**，而 `count(DISTINCT project_id)` 是 **7**
—— 因为【测试】安徽链路复刻有限公司_2025 在库里有**三个同名 project_id**（其中 3 个已软删）。
「按名字分组」会把它们并成一行，看起来只有 5 个项目。凡要点名项目的判据，一律按 **UUID** 现算。

处置：白名单在脚本里按 **UUID 精确匹配**（不用 `name LIKE '%测试%'` 启发式 —— 真实项目也可能
取名带「测试」），7 个条目全部登记，命中白名单外的项目即中止并逐个列出。
另加「白名单自检」用例（每个条目都是合法 UUID、名字含「测试」）—— 那是对名单自身的反向断言，
不是用名字做清理判定。

### E22 R8 的「前提核验」首版判据有掩盖漏判，被自己的用例抓出来

脚本第一步是「现行有效定义里不存在裸 `'发生额'` 写法 ⇒ 才允许清残留」。首版写成
``formula ~ '发生额' AND formula !~ '(本期|上期|本年|年初)发生额'``（命中裸写法、排除合法写法）。

我给它配双向对照时加了一例「同一条公式里既有裸写法又有合法写法」，当场红：
那个判据是**按整串**算的 ⇒ 合法写法会把裸写法**掩盖**掉，漏判。

重新想了一遍才发现排除项根本不需要：合法写法 `'本期发生额'` **不含**子串 `'发生额'`
（撇号紧邻的是「本」而不是「发」）。改成纯子串包含 `LIKE '%''发生额''%'` 后：
真库 `report_config` 命中 **0**、`formula_setting` 命中 **0**（与带排除项时同值），
而正反对照全部成立（裸写法命中 / 四种带期间前缀都不命中 / 同式混用也命中）。
**既更准，也不再有掩盖问题** —— 更简单的判据反而是更强的判据。

教训：给「结构性零」配对照时要故意构造**判据可能自相矛盾**的样本（这里是「同串混用」），
而不只是各写一个正例和一个反例；后者那两例在首版判据下都是通过的。

## 变异汇总表（任务 19，2026-12-01 一次性复跑）

每个靶点都是**磁盘变异**（不是进程内替换）+ 变异后语法校验 + 逐字节恢复（sha256 核对）。
阴性对照（只改注释）必须保持 GREEN —— 没有它就证明不了判据不是对任何改动都红。

| 靶点 | 改动 | 期望 | 实得 |
| --- | --- | --- | --- |
| M1 | `tier_a_seed` 漏判 errors | RED | RED |
| M2 | `coordinator` 吞掉 errors | RED | RED |
| M3 | 安全入口不把失败转成 `None` | RED | RED |
| M4 | 安全入口关键字参数漏同步 | RED | RED |
| N1a | 阴性对照：只删一行注释（R3 套件） | GREEN | GREEN |
| R4-1 | 删掉 `record_run_failure` 调用（真 PG 一次性库） | RED | RED |
| M5 | `stale_reason` 丢掉 `calc_version` 分支 | RED | RED |
| M6 | `stale_reason` 不再比定义哈希 | RED | RED |
| M7 | `is_effectively_stale` 改成第二份独立实现 | RED | RED（22 failed） |
| M8 | 前端不渲染失败错误码 | RED | RED |
| M9 | 过期提示丢掉类别 | RED | RED |
| M10 | 取数明细不再逐项展示 | RED | RED |
| N2 | 阴性对照：只删一行注释（R1/R2 套件） | GREEN | GREEN |
| M11 | 重试去掉 `status == failed` 过滤 | RED | RED |
| M12 | 跨项目 `outbox_id` 改成静默跳过 | RED | RED |
| M13 | 只按 `project_id` 过滤（丢 event_type / origin） | RED | RED |
| M14 | 死信不标 `resolved_at` | RED | RED |
| M15 | 重投丢掉原 payload | RED | RED |
| M16 | 重试端点降到 `readonly` | RED | RED |
| M17 | 续轮询判据退回只看 `state` | RED | RED |
| M18 | 可展开判据去掉 `actionNote` | RED | RED |
| M19 | 去掉跨动作互斥（`:disabled` 里的 `!!acting`） | RED | RED（见勘误 E16） |
| M20 | `canEdit` 缺省改 `true` | RED | RED |
| M21 | 摘掉一个写动作按钮的只读禁用 | RED | RED |
| M22 | 菜单去掉 `eqcr` | RED | RED |
| M23 | 菜单混入非系统角色 `signing_partner` | RED | RED |
| M24 | 去掉只读说明条 | RED | RED |
| M25 | 发布记录忽略游标 | RED | RED |
| M26 | 恒不给 `next_cursor` | RED | RED |
| M27 | 坏游标静默当第一页 | RED | RED |
| M28 | 历史去掉 `OFFSET` | RED | RED |
| M29 | 历史 `limit` 去掉上下界 | RED | RED |
| M30 | 「加载更多」变成覆盖 | RED | RED |
| M31 | `@change="load"` 直接绑函数名 | RED | RED |
| M32 | `@click="loadHistory"` 直接绑函数名 | RED | RED |
| N1b | 阴性对照：只改注释（R5/R6/R7 套件） | GREEN | GREEN |
| TSC-1 | 区域 `vue-tsc` 注入 `number → string` | 报 TS2322 | 报 TS2322 |

**36 个语义靶点全 RED + 3 个阴性对照全 GREEN + 类型检查判据非空转。**
M19 两次存活后才定位到真因（见勘误 E16），不是一次就对的。

## 浏览器实测记录（任务 20，2026-12-01）

环境：候选树起独立后端 `127.0.0.1:9991`（`GT_BOOTSTRAP_DONE=1` **跳过迁移**，不改共享库 schema；
实测前后 `schema_version` 最高仍为 282）+ 独立 Vite `127.0.0.1:3091`（代理指向 9991，独立 cacheDir）。
全程只读：未执行任何写入型业务操作。

### 通过

**R7 公式历史分页**（项目 `3a3930db…`【测试】公式同步集团有限公司 / 2025，真库 1647 条留痕）
- 首屏：`GET /api/formula-audit-log/{pid}/2025?limit=200&offset=0` → 200 条，
  页面显示「共 200 条记录（还有更早的未加载）」+ 按钮「加载更早的变更」+ 提示「上方筛选只作用于已加载的记录」。
- 点「加载更早的变更」：`GET …?limit=200&offset=200` → 时间线 200 → **400** 条，
  计数变「共 400 条记录（还有更早的未加载）」。**追加而非覆盖，offset 正确。**
- 改造前此处固定 `limit=200` 无 offset ⇒ 第 201 条起在界面上不存在。

**R1 溯源展开 + R2 过期原因**（项目 `b55fc976…` 甲测试有限公司_2098 / 2026 / 现金流附表 CFSS-004）
hover 金额格后 tooltip 实际内容（程序化读取，比截图更可核）：
```
最终状态 | 计算失败，保留旧值
当前值   | 空
定义     | report_config · 38da62c6-… · v1 · global
最近计算 | 失败 · 2026/11/12 17:03:19
失败原因 | REPORT_ERROR                      ← R1.1（改造前一条都不显示）
运行错误 | 公式来源加载失败：TB：列名「发生额」未注册；…（本次 9 行失败）  ← R1.2（与单格失败原因分行）
输入摘要 | 0 项 · 摘要 4f53cda18c2b
结果已过期：已标记待重算                        ← R2（带类别，不只说「已过期」）
```
三个 testid 全部出现：`provenance-error-code` / `provenance-run-error` / `provenance-stale`。
🔴 顺带印证 R8 的必要性：用户眼前这段「运行错误」重复 8 次同一条**按现行定义已不可能复现**的文本。

**R5 零失败态**（同一公式管理弹窗顶栏）
- 标签「联动已完成」，title「最近一次完成：11-30 20:40」。
- 弹层内容在 DOM 中但祖先 `display:none`（`expandable=false` 生效，0×0 不可见）。
- 「重试失败项」「重新入队死信」两个按钮**存在但 disabled**（admin ⇒ `canEdit=true`，
  而真库该项目 failed=0、未处理死信=0），无只读提示条 —— 与设计一致。

**R6 可编辑态**：admin 下 `+ 新增公式` / `💾 保存` / `⚡ 应用自动运算` 全部 `disabled=false`，
且 `fm-readonly-hint` 不存在（只读提示只在只读态出现）。

### 未能在浏览器覆盖（如实登记，不含糊）

1. **R5 有失败 / 有死信的正向路径**：真库 `import_event_outbox` 的公式域事件 **0 条**、
   未处理死信 **0 条** ⇒ 重试与重投按钮无法在真实数据下点亮。要造数据就得往共享库写
   outbox 行，未经放行不做。覆盖由 18 例组件测试 + 12 例端点级用例 + 变异 M11~M20 承担。
2. **R6 只读态按钮禁用**：需要一个只读账号；建账号是对共享库的写操作，未经放行不做。
   覆盖由 `formulaReadOnlyAndRoleGuard.spec.ts`（判据从源码派生）+ 组件测试 + 变异 M21~M24 承担。
3. **R7 发布记录翻页**：真库 `formula_publish` 仅 **17** 条 < 一页 100 ⇒ 「加载更早的记录」
   按钮按设计不出现（没有更多时不给点了没反应的入口）。游标路径由 7 例端点级用例
   （含「非 admin 逐页不重不漏、与一次取全完全一致」）+ 变异 M25~M27 承担。

### 实测对共享库的影响（逐表对账）

| 表 | 实测前 | 实测后 |
| --- | --- | --- |
| financial_report | 7175 | 7175 |
| projects | 156 | 156 |
| report_config | 1414 | 1414 |
| report_generation_run | 284 | 284 |
| formula_publish | 17 | 17 |
| `calc_error` 残留 | 56 | 56 |
| audit_log_entries | 9885 | **9886** |
| schema_version 最高 | 282 | 282 |

唯一变化是 `audit_log_entries` +1 = 一条 `formula_cross_check_executed`
（打开报表页本身会执行跨表核对并留痕，属平台正常读路径行为，非本 spec 代码所致）。
**不删**：该表是哈希链，删一条就断链。

### 两个环境坑（下一轮直接用）

1. **探针 Vite 配置必须合并真实配置**，不能另写极简版：真实配置里有
   `'opentype.js/dist/opentype.module.js' → 'opentype.js/dist/opentype.mjs'` 的 alias
   （`@univerjs/engine-render` 引的那个文件在 npm 包里根本不存在，两棵树都没有）。
   丢掉它 Vite 直接 `Could not resolve` 构建失败。已改为 `mergeConfig(真实配置, {端口/cacheDir/代理})`。
2. **共享终端会把别的会话的输出交错进来**：本轮一次 `Select-String` 命令的回显里出现了
   另一个会话的 `git diff` 全文。查源码一律用工具自带检索（grep / read），不走终端。

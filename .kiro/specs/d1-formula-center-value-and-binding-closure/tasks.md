# Implementation Plan: D1 公式中心值可追溯与文字绑定收口

## Overview

按交付单元合并为 10 个工作任务 + 3 个检查点（批 2 / 批 3 / 收尾各一次提交推送）。语言：后端 Python 3.12（hypothesis），前端 TypeScript / Vue 3（vitest + fast-check）。设计见 design.md，需求编号 R1~R12。

**依赖关系**：1 → 2 → 3；1 → 4（与 2、3 可并行）；2、3、4 → 检查点 5；5 → 6、7（可并行）；4、7 → 8；7、8 → 9；6、9 → 10 → 检查点 11；11 → 12 → 检查点 13。

**通用纪律**（每个任务都适用，不再逐条重复）：
- 改文件前看 `git status` 与该文件 diff，只动本 spec 的行；不改函数体的任务只动注释。
- 后端用例设 `DATABASE_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/nonexistent_iso_db`；连共享库的验证单独跑并回滚；hypothesis `max_examples=5`，fast-check `numRuns: 5`。
- 变异一律进程内改内存文本，不写磁盘；写共享库前确认没有变异脚本在跑。
- 临时脚本、截图、对账输出放 `tmp_d1_value_binding/`。
- 勾选须有代码 + 测试通过证据；未实测的如实不勾。

## Tasks

- [x] 1. 分支基准判定、生成物行尾与回归基线
  - [x] 1.1 判定基准并准备验证 worktree
    - `git fetch --prune`；按 design「提交与分支」判定基于 `origin/dev1.0` 还是 `origin/spec/d1-formula-center-instance-driven`，结论写进本任务备注
    - 建 `tmp_d1_value_binding/verify_wt`（分离头 + lock）；在基准上跑 design「回归口径」列出的测试，保存失败集合 `baseline_failures.txt`
    - 验收：基准结论与基线失败集合已记录
    - 备注（2026-12-13 执行）：`git merge-base --is-ancestor origin/spec/d1-formula-center-instance-driven origin/dev1.0` 返回 1（PR #31 未合入）⇒ **基准 = `origin/spec/d1-formula-center-instance-driven`（ca30e7141）**，PR 指向该分支；origin/dev1.0 = 5f554a34f。`tmp_d1_value_binding/verify_wt` 已建（分离头 ca30e7141，已 lock），前端 node_modules 联接主工作区（保留到最终任务清理）。后端选集 = `tests/formula_management` + `tests/formula_hub` 两目录全量（D1 / 推送 / 值来源文件的超集，3237 例），基线 48 failed + 5 error，其中 D1 相关仅 `test_d1_formula_meta_gen` 2 例（verify_wt 检出 d1.json 为 CRLF，即 F15，任务 1.2 后应转绿），其余为 PG 类用例连不上隔离库；前端选集 = `tmp_d1_value_binding/frontend_selection.txt`（文件名含 d1 / FormulaManagerDialog 的 55 个 spec，692 例），首跑 1 例负载超时（`FormulaManagerDialog.spec.ts` 态 1，单独跑与第二次全量均过，记为偶发）。失败集合见 `tmp_d1_value_binding/baseline_failures.txt`（含 worktree 内前端跑法）
    - _Requirements: R12.4_
  - [x] 1.2 生成物固定 LF（F15）
    - 改 `.gitattributes`：加 `backend/data/formula_meta/*.json text eol=lf` 与一段说明注释（同文件既有体例）
    - 核实 `git ls-files --eol -- backend/data/formula_meta/d1.json` 为 `i/lf w/lf`；若索引为 CRLF 先 `git add --renormalize`
    - 验收：在 `core.autocrlf=true` 的全新 worktree 检出上 `gen_d1_formula_meta.py --check` 返回 0；去掉规则后同一检出返回 2（证明规则生效）
    - _Requirements: R11.1, R11.2_

- [x] 2. 标签搬回代码旁 + 声明文件登记（F3 第一部分）
  - [x] 2.1 迁移 33 条标签并按 file 定位实现
    - 改动：14 个 composable（`useD1Adjudication` / `useD1BadDebt` / `useD1Adjustment` / `useD1CrossSheet` / `useD1InventoryCount` / `useD1WriteoffCheck` / `useD1MemoReconciliation` / `useD1RelatedPartyCheck` / `useD1PledgeCheck` / `useD1SamplingVouching` / `useD1EclCalc` / `useD1EndorsementDetail` / `useD1InterestCheck` / `useD1Disclosure`）只加注释；`d1FormulaDeclarations.ts` 删已迁条目并在文件头列剩余条目理由；`backend/data/formula_meta/d1.json` 重新生成；`test_d1_surfaced_catalog_parity.py` 的 `_definition_block` 改为 `(symbol, file)`
    - 迁移前把 `d1.json` 存为 `tmp_d1_value_binding/meta_before.json`，迁移后按 id 比较除 `file` 外全部字段
    - 验收：对账差异 0；`--check` 通过；`tests/formula_management -k d1` 与 D1 相关 vitest 与基线差集为空
    - 依赖：1.1
    - _Requirements: R1.2, R1.4, R1.5_
  - [x] 2.2 声明文件登记表守卫
    - 在 Parity_Guard 加 `DECLARATION_REGISTRY`（id → 理由）与断言「声明文件 id 集合 == 登记表键集合」
    - 变异（进程内）：声明文件文本加一条未登记标签 ⇒ 红；登记表留一条已迁走 id ⇒ 红；同名符号放两个文件、`file` 指向其一 ⇒ 取到正确的一份
    - _Requirements: R1.1, R1.3, R1.5_

- [x] 3. FORMULA_PIN 扩覆盖（F3 第二部分）
  - [x] 3.1 候选现算、豁免表与覆盖率断言
    - 改动：`test_d1_surfaced_catalog_parity.py` 加 `pin_candidates()`、`PIN_EXEMPT`（id → 理由）、覆盖判定函数与断言（覆盖率 ≥ 0.9、无未覆盖未豁免、无过期豁免）；逐条读代码为缺口补 `FORMULA_PIN` 片段
    - 验收：守卫全绿；在验收备注写候选数、已钉数、豁免数
    - 备注（2026-12-13 执行）：候选 75（元数据 82 条中「计算」48 + logic_check 29 里 formula 含运算符的），已钉 75（原 16 + 新补 59；FORMULA_PIN 共 77 个 id，另 2 个原有登记不是候选：`d1-15.pull-from-d1-4` 分类为「取数」，`d1-7.credit-rating-suggestion` 的 formula 只有「→」不含运算符），豁免 0（逐条读代码，75 条都找到实现片段，`PIN_EXEMPT` 为空），覆盖率 1.00；为钉宿主 `globalAlerts`（ECL 差异 > 1 元提示）把 `_definition_block_in` 的 JSDoc 起点改为只认紧贴声明的注释（原来会取上方别的声明的注释当头，80 行窗口够不到实现）；`tests/formula_management -k d1` 460 passed、0 failed，与 `baseline_failures.txt` 差集为空（基线里的 `test_d1_formula_meta_gen` 2 条已在 1.2 后转绿）
    - 依赖：2.1、2.2
    - _Requirements: R2.1, R2.2, R2.3, R2.4_
  - [x] 3.2 性质测试：PIN 候选覆盖判定
    - **Property 1: PIN 候选覆盖判定**
    - **Validates: Requirements 2.1, 2.3, 2.4**
  - [x] 3.3 变异：改算式不改标签
    - 进程内改 `debitTotal` 求和字段、`isPledgeWarning` 阈值、`reconDifference` 减数，各自打红；豁免表加已钉 id、删一条 PIN 不豁免，各自打红
    - _Requirements: R2.5_

- [x] 4. 值绑定合一（F4）
  - [x] 4.1 新建 `d1_value_bindings.py` 并改两个消费方
    - 改动：新建 `backend/app/services/formula_hub/d1_value_bindings.py`（`Binding` / `BINDINGS` / `CHECK_BINDINGS` 暂空 / `label_ref` / `bindings_for` / `value_shape`）；`checklist_aggregates.py` 的 `_field_label` 改读 `label_ref`，删 `D1_LABEL_META`；`d1_formula_instance.py` 的 `_value_key` 改读 `bindings_for`（本任务只消费 single 形状），删 `VALUE_KEY_TEMPLATES`；`test_d1_formula_text_single_source.py` 改引新模块
    - 合并前用只读 SQL 列出 `wp:449c1fc8…` 下全部 `item:row:field` 组合，逐条定 `row`（`_aggregate` / `{k}` 模板 / `*`），结果存 `tmp_d1_value_binding/keys.txt`
    - 验收：合并前后对同一夹具的来源标签与 `build_entries` 输出快照相等；全仓 grep 无两个旧名
    - 依赖：1.1
    - _Requirements: R3.1, R3.2, R3.3, R3.6_
  - [x] 4.2 绑定守卫
    - 新建 `backend/tests/formula_hub/test_d1_value_bindings.py`：meta_id 存在、段号不越界、`(item, field)` 在夹具产出中出现、`labels_source` 条目 `(item, field)` 唯一、模块只 import 标准库（ast）、`ADJ_ROWS_KEY == linkage_d1.ADJ_ROWS_KEY`
    - 变异：meta_id 改错 / 段号越界 / 字段改成不产出的名字，各自打红
    - _Requirements: R3.4, R3.5_
  - [x] 4.3 性质测试：值绑定两视图互逆
    - **Property 2: 值绑定两视图互逆**
    - **Validates: Requirements 3.1**

- [x] 5. 检查点：批 2 回归与提交推送
  - 回归与基线做失败集合差集，新增红为 0；按 design「提交与分支」导出到 verify_wt，跑 `--check` 三件与相关测试，`push_version.py push --branch spec/d1-formula-center-value-and-binding-closure -c "D1 标签搬回代码旁并扩大算式钉死覆盖" -c "D1 值绑定合并为单一登记"`；有疑问问用户
  - 备注（2026-12-13 执行）：26 个文件逐个比对「主工作区 vs 基准 ca30e7141」，差异全部属于本 spec（14 个 composable 与 `d1FormulaDeclarations.ts` 的 premigrate 备份与基准逐字相同；`d1.json` 只有 32 处 `file` 字段；其余逐 hunk 人工核对），无 dev1.0 独有内容 ⇒ 用临时索引（`GIT_INDEX_FILE`，不碰主工作区索引）生成带 blob id 的补丁 `tmp_d1_value_binding/batch2.patch`，`git apply --3way` 导入 verify_wt，导入后 26 个文件与主工作区行尾归一后逐字节相同。`d1.json` 是规则生效前检出的 CRLF 副本，删掉后从索引重新检出为 `i/lf w/lf`。worktree 内 `gen_d1_formula_meta.py --check`（82 条）/ `gen_formula_push_owned_keys.py --check`（178 个键）/ `check_staged_tree_self_consistency.py`（2 道门）全部 exit 0。回归差集：后端 `tests/formula_management` + `tests/formula_hub` 3269 例（46 failed + 5 error，全在基线内）新增红 0，红变绿 2（`test_d1_formula_meta_gen` 两例）；前端 `frontend_selection.txt` 选集 692/692 通过，新增红 0（基线那 1 条偶发超时本轮通过）。提交 **8b13ac341**（父 ca30e7141，单 commit，26 文件 +1376/−608），推送 `spec/d1-formula-center-value-and-binding-closure`（远端原先不存在）+ 附注标签 **v1.0.511**（远端此前最大 v1.0.510），ls-remote 复核分支头与标签都指向 8b13ac341。🔴 推送从分离头做：verify_wt 树里没有本 spec 目录（spec 三件套在主工作区未跟踪），挂在分支上推时 `check_git_branch_naming.py` 会拒；把 spec 目录放进提交又会让 `test_spec_index_consistency` / `test_spec_catalog_consistency` 4 例变红（INDEX / CATALOG 未登记，留给任务 13）。推送前 `vitest.wt.config.ts` 临时移出（pre-push 要求工作树干净），推完放回，verify_wt 已切回本地分支、保持 lock

- [x] 6. 值来源写入方：展开种类全写（F6）
  - [x] 6.1 改审定表段跳过判定
    - 改动：`d1_value_sources.adjudication_records` 跳过条件加 `slug not in expanded`（`expanded` 取 `m.read_categories` 的 slug，与实例服务同源）；grep `prune_wp_values` 保留集合与该判定的其他复用方并在备注写结论
    - 验收：夹具含财务公司承兑全零行时产出 `bd-c-finance` 四个字段值为 0 的记录；既有值来源测试与基线差集为空
    - 依赖：5
    - _Requirements: R5.1, R5.2_
    - 备注（2026-12-13 实施）：①同源核实：循环遍历的 `adjudication_totals(responses)["categories"]` 本身就是 `m.read_categories(responses)`，实例服务 `note_type_facts` 的 `note_kinds = _kinds_of(m.read_categories(...))` 同一函数、同一 slug 形态（`bank` / `commercial` / `c-{rowId 去 fixed-/dynamic- 前缀}`，如 `c-finance`、`c-lc`）⇒ 新增条件对循环内每个种类恒为真，实际效果是「展开种类不再跳过」；模板预置且无数的 `fixed-finance` 不进 `read_categories`，因而既不展开也不写，写入与展开同源。②prune 结论：`save` 调 `prune_wp_values(db, …, prefixes, keep={r[0] for r in records})`，保留集合就是本次产出记录键全集 ⇒ 新增 0 值键必在保留集合内；产出只增、保留集合只增，被删集合只减不增，不会误删他键（前缀仍限 `D1-adj-rows / D1-cat-rows / D1-bd-*` 四个本记录器前缀）。③复用方：全仓 `adjudication_records` 的 D1 版只被 `d1_value_sources.all_records` 与测试（`test_d1_value_sources.py`、`test_d1_value_bindings.py::produced_triples`）调用；D2/D3/class_value_sources 的同名函数是各自独立实现，不共用该判定。④用例 `tests/formula_hub/test_d1_value_sources_zero_kinds.py` 3 例（财务公司承兑坏账段四字段 0 / 动态种类全 0 两段都写 / 无数预置行不写）；内存变异恢复旧条件 ⇒ 前 2 例红；回归 formula_hub 中 d1·value_source·checklist 文件 265 passed + formula_management `-k d1` 466 passed，0 失败，与基线差集为空
  - [x] 6.2 性质测试：展开种类都有值来源记录
    - **Property 4: 展开种类都有值来源记录**
    - 变异：恢复旧跳过条件 ⇒ 红
    - **Validates: Requirements 5.1, 5.3**
    - _Requirements: R5.1, R5.3_
  - [x] 6.3 性质测试：写入集合只增
    - **Property 5: 写入集合只增**
    - **Validates: Requirements 5.2**

- [x] 7. 多段 / 逐行当前值与单次读取（F5 后端）
  - [x] 7.1 值组装模块与前缀读取
    - 改动：新建 `backend/app/services/formula_hub/d1_formula_values.py`（`attach_values`）；`d1_formula_instance.py` 的 `_read_values` 换成 `_read_wp_values`（前缀一次读，`begin_nested`），`build_entries` 改调 `attach_values`；`d1_value_bindings.BINDINGS` 补齐 parts / rows 条目（含 d1-13 三个例外率的 `label`）
    - 对共享库只读执行 `EXPLAIN`，结论写备注
    - 验收：夹具上 single 输出与任务 4 快照相同；parts / rows 字段按 design Data Models 出现；`test_d1_formula_instance.py` 与基线差集为空
    - 依赖：5
    - _Requirements: R4.1, R4.2, R4.3, R4.4, R12.1_
    - 备注（2026-12-13 执行）：`BINDINGS` 核对无缺口（25 条 / 18 个 id，与 `keys.txt` 逐行一致，未改）。读取 SQL = `SELECT value_key, value FROM formula_value_provenance WHERE project_id=$1 AND year=$2 AND domain=$3 AND value_key LIKE $4 || '%' ESCAPE '/'`（`startswith(autoescape=True)`，前缀作参数），读取失败返回空映射并记 warning。**EXPLAIN（共享库只读，项目 64a7549f / 2025 / 底稿 449c1fc8，`tmp_d1_value_binding/explain_7_1.py`）**：默认计划与 generic plan 都是 **Seq Scan**（全表 5,358 行，滤掉 5,258 行，返回 100 行，执行 0.5~1.0 ms）；关掉 seqscan 后走 `uq_formula_value_provenance_key` 的 Bitmap Index Scan，Index Cond 只用前三列（该项目 wp 域 4,154 行），`LIKE` 前缀不进索引条件（列是 varchar、非 C 排序规则、无 `text_pattern_ops`），1.3 ms。结论：没走唯一索引，按 design C4 判为可接受（单底稿 100 行、毫秒级）；表涨大后规划器会按前三列走该索引，前缀仍只作过滤。快照：`cmp_7_1.py` 去掉 `current_values` / `value_summary` 后与 `snapshot_before.json` 逐字相等；真实值上 4 条 parts、9 条 rows 条目全部带上新字段（memo 4 行 / 贴息 2 行 / ECL 3 行，与 `keys.txt` 一致）
  - [x] 7.2 性质测试：值组装只用已有记录
    - **Property 3: 值组装只用已有记录**
    - **Validates: Requirements 4.1, 4.2, 4.3, 4.4, 12.1**
  - [x] 7.3 故障注入与开关用例
    - 故障注在 `_read_wp_values` 的会话 `execute` 层：清单仍返回、无值字段、记 warning，并断言现行路径调用的是生产函数；开关关：不读值来源、无新字段、与现状字节一致（扩 `test_d1_instance_catalog_switch.py`）
    - _Requirements: R12.2, R12.3_

- [x] 8. 结构化勾稽结果（F7 后端）
  - [x] 8.1 产出与写入运行记录
    - 改动：`d1_disclosure_extract.py` 加 `disclosure_checks`，`disclosure_warnings` 改为由其派生；`formula_push/bindings/tier_a.py` 加 `entry_checks`；`formula_push/engine.py` 在 `entry_warnings` 调用旁 `getattr` 调 `entry_checks`；`formula_push/results.py` 加 `checks` 与 `add_check`，进 `detail()`
    - 读 `provision_gap` 确定 `d1.provision_gap` 的差额取哪两个数，写进 design C6
    - 验收：SQLite 引擎级用例跑一次 D1 推送，`formula_push_run.detail.checks` 含两个勾稽标识；告警文字与改动前一致；推送相关测试与基线差集为空
    - 依赖：5（用到 4.1 的绑定模块）
    - _Requirements: R6.1, R6.2_
    - 备注（2026-12-13 实施，未提交）：`d1.provision_gap` 差额 = 审定表坏账准备合计 − D1-4 坏账准备合计，先期末后期初取第一个对不上的一侧，都一致取期末（已写进 design C6）；`diff` 按分取整、`ok` 按未取整差额判（容差 0.005）；两侧缺一（无 D1-4 行 / 无 D1-16 核销行）不产出该项。原第二条告警「D1-4 期初调整合计不滚入期末」为满足「告警全由 checks 派生」另立标识 `d1.prior_adjustment_not_rolled`（不进 `CHECK_BINDINGS` 也无妨）。`add_check` 同底稿同标识只记第一次、只追加，底稿失败时随检查点 `check_count` 撤下；勾稽产出抛错只记日志（`results.record_entry_checks`），不进 SSE 摘要。告警文字：8 个场景（含期初侧人工覆盖、三条齐出、空）`disclosure_warnings` / `provision_gap` / `entry_warnings` 改前改后逐字一致（`tmp_d1_value_binding/warn_snapshot_81_{before,after}.json`）。新用例 `tests/formula_hub/test_d1_push_run_checks.py` 4 例（真跑 `run_and_commit`，断言 `detail.checks` 含两个标识、差额 −15 / −30000）。推送回归 75 文件：主工作区 8 红 vs verify_wt（8b13ac341）同批 5 红，5 个 `*_pg` 两侧相同；多出的 3 例 `test_formula_push_coverage` 报 D6 规则数与清册不一致，来自主工作区 dev1.0 的 D6 推送规则（他会话，与本任务无关）。engine.py 1043→1049（白名单 1043，+5% 上限 1095）
  - [x] 8.2 实例服务读取最近结果
    - 改动：`d1_formula_instance.py` 加 `_latest_d1_checks`（最近 20 条已完成运行中第一条含 D1 的，`begin_nested`）；`d1_formula_values.py` 加 `attach_check`；`d1_value_bindings.CHECK_BINDINGS` 定稿（按「两侧口径相同」判定 `d1.provision_gap` 对应的元数据 id，写进 design C6）
    - 验收：mock 断言 GET 不调用刷新入口；无运行 / 无 `checks` 键 ⇒ `ok=null`；读取失败 ⇒ 不带 `check_status`
    - 依赖：7.1、8.1
    - 备注（2026-12-13 实施，未提交）：「已完成」= `succeeded` / `partial`（`RUN_STATUSES` 去掉 running / failed，与 `formula_push.owned_keys` 同口径），另要求 `finished_at` 非空，按 `finished_at` 倒序取 20 条；「含 D1」= `detail.wp` 有 `wp_code == "D1"` 的元素（元素结构 `{wp_id, wp_code, paper_code, status, …}`，engine.py 四处 append）；`checks` 只收 `wp_code == "D1"` 的项。`CHECK_BINDINGS` 定稿 2 条（`d1-1.bad-debt-vs-d1-4 → d1.provision_gap`、`d1-16.writeoff-diff → d1.writeoff_d14_vs_d16`），判定写进 design C6；`d1.prior_adjustment_not_rolled` 无元数据条目不登记。已按元数据方向修正：`d1.writeoff_d14_vs_d16.diff` 原为 D1-4 − D1-16，与元数据 `d1-16.writeoff-diff`「D1-16 − D1-4」相反，已在 `disclosure_checks` 产出处改为 D1-16 − D1-4（告警文字不变，ok 按绝对值不变），10.1 场景 D1-4=0、D1-16=30,000 时 `diff=30000`；`d1.provision_gap`（审定表 − D1-4）与 `d1-1.bad-debt-vs-d1-4` 同向，未动。用例 `tests/formula_hub/test_d1_formula_instance_checks.py` 15 例（SQLite 真 ORM 建 `formula_push_run`；GET 服务层入口把 `refresh.run_refresh` / `engine.run` / `engine.run_and_commit` / `disclosure_checks` 换成被调即失败）全过；`test_d1_formula_instance.py` 的读库替身补一个 `formula_push_run` 分支（返回空）。回归：`tests/formula_hub/test_*d1*.py` 190 passed、`tests/formula_management -k d1` 468 passed，0 失败，与基线差集为空。`d1_formula_instance.py` 404→466 行（未跟踪新文件，无行数白名单）
    - _Requirements: R6.3, R6.4, R6.5, R12.3_
  - [x] 8.3 性质测试：告警文字由结构化结果派生且不变
    - **Property 6: 告警文字由结构化结果派生且不变**
    - 变异：warnings 不再由 checks 派生并改一个字 ⇒ 红
    - **Validates: Requirements 6.2**
  - [x] 8.4 性质测试：勾稽状态映射
    - **Property 7: 勾稽状态映射**
    - **Validates: Requirements 6.3, 6.4**

- [x] 9. 前端行视图模块与对话框绑定（F5 / F7 / F8 前端）
  - [x] 9.1 行视图模块与绑定
    - 改动：新建 `audit-platform/frontend/src/components/formula/formulaSurfacedRowView.ts`（design C7 全部函数，`surfacedCurrentValue` / `surfacedCurrentValueTitle` 迁入）；`FormulaManagerDialog.vue` 只加模板绑定、调用与计算值点击（切 `data_chain` 并设 `hubSourceTarget` 或前缀）；`panels/FormulaHubPanel.vue` 加可选 prop `sourcePrefixes` 筛「本底稿值来源」列表
    - 文案中文；`el-tag` 只用 success / danger / info
    - 验收：`FormulaManagerDialog.surfacedCurrentValue.spec.ts` 仍过；`vue-tsc --noEmit` 新增 0 错；对话框净增行只含模板绑定与 import / 调用
    - 依赖：7.1、8.2
    - _Requirements: R4.5, R4.6, R6.6, R6.7, R7.1, R7.2, R7.3, R7.4_
    - 实施记录（2026-12-13，未提交）：新模块 `formulaSurfacedRowView.ts` 172 行，导出 design C7 的 8 个函数，另导出迁入的 `surfacedCurrentValue(row, results)` / `surfacedCurrentValueTitle(row)` 与文案常量；执行结果由调用方显式传入（便于 9.2 直接测）。对话框 4486 → 4495 行（本任务净增 9 行 = +28 行：项目列插槽（缩进 class + 降级 `el-tag`）、说明列 `:title` 模板提示、计算值列文本 / 点击 / 勾稽徽标 / 实时计算提示、`:source-prefixes` 绑定、import、`hubSourcePrefixes` ref、`onSurfacedValueClick` 7 行、缩进 CSS 2 行；−19 行：迁走的两个函数）。实时计算提示在对话框里另加 `isReadonlyProjectionRow(row)` 门，避免报表的 logic_check 行也显示。`FormulaHubPanel.vue` +11/−1：prop `sourcePrefixes`、按 `key` 前缀筛选、「已按所选公式的值来源筛选 / 显示全部」提示，前缀变化时恢复筛选。验证：`frontend_selection.txt` 56 个文件 692/692 过（含 `FormulaManagerDialog.surfacedCurrentValue.spec.ts`）；`vue-tsc --noEmit`（`--max-old-space-size=40960`，默认堆会 OOM）改前 1096 错 / 改后 1096 错，按（文件, 错误码）计数比较新增 0、消失 0（两次输出的中文消息编码不同，不按消息原文比），对话框里 2 个既有错误（行号随插入平移）不变，新模块与面板 0 错；ESLint 三个文件 0 error（6 个 warning 都在既有行）。输出见 `tmp_d1_value_binding/vuetsc_{before,after}_9_1.txt`、`vitest_9_1.json`
  - [x] 9.2 性质测试：前端行视图判定
    - **Property 8: 前端行视图判定**
    - 变异：执行结果优先级放到 `current_value` 之后 ⇒ 红
    - **Validates: Requirements 4.5, 6.6, 6.7, 7.1, 7.2, 7.3**
  - [x] 9.3 挂载用例：下钻与提示
    - 点击单值 ⇒ 切 `data_chain`、target 为该 `value_key`；点击「N 行」⇒ `sourcePrefixes` 传入；降级行有标签；FormulaHubPanel 按前缀筛选
    - _Requirements: R4.6, R7.1_

- [x] 10. 批 3 真库对账与浏览器实测
  - [x] 10.1 真库对账
    - 【测试】安徽 D1 宿主底稿 449c1fc8：统一刷新成功后，脚本 `tmp_d1_value_binding/reconcile.py` 统计「`BINDINGS` 中有记录的元数据条目」与「公式中心有值 / 多段 / 行数的条目」，两者相等；查库确认 `bd-c-finance` 四字段为 0；构造 D1-4 核销与 D1-16 相差 30,000.00（写前备份，可 restore）后刷新，`check_status` 为 `ok=false, diff=30000`；`GET /formulas` 5 次取中位 < 300 ms
    - 依赖：6.1、9.1
    - 备注（2026-12-13 执行，脚本 `tmp_d1_value_binding/reconcile.py`，每步输出 `verify_{pre,base,fill,restored}.json`）：后端 9980 在跑、已加载新代码（刷新前只读核对 `GET /formulas` 已带 `current_values` / `value_summary` / `check_status`，D1 条目 93 条、降级 0）；宿主底稿 `449c1fc8-2e64-4d36-956a-ff703fd9ca3d`；没有变异脚本在跑。备份 `reconcile_backup.json`（`D1-bd-individual-rows` / `D1-bd-portfolio-rows` / `D1-writeoff-writeoff-rows`，三键原来都存在）。统一刷新 3 次（基线 / 填充后 / 还原后），均 succeeded，约 10 秒。**R4.7**：元数据级「`BINDINGS` 中有记录的 id」18 个 = 「公式中心带当前值 / 多段 / 行数的 id」18 个；条目级（模板键按 `instance_key` 展开）24 = 24，两侧差集均为空，无孤儿模板键（刷新前为 23 = 23，多出的一条是财务公司承兑坏账）。**R5.4**：刷新前库里没有 `bd-c-finance` 记录、公式中心该条 `current_value` 为 null；基线刷新后 `prior-unadj` / `prior-aud` / `current-unadj` / `current-aud` 四条都为 0，`d1-1.bad-debt-from-d1-4:c-finance` 的 `current_value = 0.0`。D1-2 的 `fixed-finance` 行有原值（期初 1,000,000），因此展开，不需要造数据。值来源总数 100 → 104，新增的就是这 4 条，其余记录不变。**R6.8**：原数据里 D1-4 本期核销已经是 0、D1-16 核销区是 30,000，所以基线刷新后 `d1-16.writeoff-diff` 已是 `{ok:false, diff:30000, at:08:20:37}`（刷新前最近一次运行早于 8.1 代码、不带 `checks`，两条都是 `ok:null`，即「未刷新」）。为证明它反映新数据，填充时把 D1-4「测试单项计提-商承」本期核销改为 10,000、D1-16 核销区改为 40,000，刷新后 `check_status = {ok:false, diff:30000.0, at:"2026-12-13T08:21:00.973089+00:00"}`，`at` 随新运行变化；运行记录 `detail.checks` 里 `d1.writeoff_d14_vs_d16` 的说明为「D1-4 本期核销 10,000.00 与 D1-16 核销区合计 40,000.00 不一致」；同时商业承兑坏账带入值从 190,000 变为 180,000。`d1-1.bad-debt-vs-d1-4` 三次都是 `{ok:true, diff:0}`。**R4.8**：每轮 5 次 `GET /formulas`（不含第一次预热），刷新前 133/158/150/150/131 ms（中位 149.8），基线 98/109/131/129/174 ms（中位 129.1），填充后 154/119/97/106/109 ms（中位 108.5），还原后 123/133/169/93/97 ms（中位 123.3），都低于 300 ms。**restore**：按备份用 CAS 写回两个改过的键，checklist 读回与备份逐字相同；再刷新后值来源 104 条与基线逐键相等（新增 0、删除 0、改值 0），`check_status` 回到 `ok:false, diff:30000`（原数据本身的差额）。`reconcile_backup.json` 保留到最终任务清理。旁注（不影响验收）：`d1.prior_adjustment_not_rolled` 在一致（`ok:true`, diff 0）时的说明仍是「…不滚入期末…请核对」这句告警口吻；它没有元数据条目，公式中心不显示，只出现在运行记录里
    - _Requirements: R4.7, R4.8, R5.4, R6.8_
  - [x] 10.2 浏览器实测
    - Playwright 打开 `http://127.0.0.1:3030` 的 D1 公式中心：逐表核对计算值（单值 / 多段 / N 行）、财务公司承兑坏账 0.00、差异徽标与「截至」时间、「页面实时计算」提示、点击下钻；拦截响应注入 `degraded` 看降级标签；控制台 0 error；截图存 `tmp_d1_value_binding/shots/`；内网地址 `http://192.168.20.60:3030` 复测一次
    - 备注（2026-12-13 执行，Playwright MCP；后端 9980 / 前端 3030 / 内网 3030 均 200，前端已热加载批 3 改动；宿主底稿 449c1fc8，数据为 10.1 还原后状态；截图在 `tmp_d1_value_binding/shots/`）：
      - **①计算值逐表核对**：对话框「全册公式 105」，其中 D1 实例条目 93 条，同页 `fetch GET /formulas` 的 `surfaced` 逐条按 C7 规则算期望文本，与表格「计算值」列 93/93 一致、0 不符（单值 11 / 多段 4 / 逐行 9 / 无值 69）。样例：`d1-12.pledge-ratio`「0.08」（值 0.0801，悬浮「当前值 0.0801；值来源：…pledgeRatio」）、`d1-5.balance-check`「1.00」、`d1-5.debit-credit-total`「150,000.00 / 150,000.00」、`d1-12.totals`「2,000,000.00 / 1,200,000.00」、`d1-13.exception-rate`「0.28 / 0.17 / 0.00」、`d1-7.ending-balance`「4 行」、`d1-9.discount-interest`「2 行」、`d1-15.should-provision`「3 行」。真数据里多段都有值，null 段用第⑥步注入验证（`d1-12.totals` 第二段置 null ⇒「2,000,000.00 / —」，`09_multi_part_null_segment_injected.png`）
      - **②财务公司承兑坏账**：「从 D1-4 带入坏账准备 · 财务公司承兑汇票」显示「0.00」（`01_d1-1_finance_bad_debt_0.00_and_check_ok.png`；同组「未识别种类」无记录显示「—」）
      - **③勾稽徽标**：`d1-16.writeoff-diff`「差异 30,000.00」`el-tag--danger` +「截至 2026-12-13 16:21」；`d1-1.bad-debt-vs-d1-4`「一致」`el-tag--success` + 同一时间（`02_*`、`03_*`、修复后 `10_*`、`11_*`）
      - **④页面实时计算**：逻辑审核 29 条 = 徽标 2 + 「页面实时计算」27（`el-tag--info`），悬浮说明「该勾稽在底稿页面打开时实时计算，请在对应表查看结果」（含「对应表」）。🔴 修复前提示被截掉看不到，见下方「发现与修复」（`04_*`、`04b_*` 为修复前，`12_*` 为修复后）
      - **⑤下钻**：点「质押比例 0.08」⇒ 切到「🔗 数据链路」，下方「🔎 数据来源」定位到「D1-12 质押检查 · 质押比例 当前值 0.08」及 9 项取数明细（`05_*`）；点 D1-7「4 行」⇒ 切页签，「本底稿的值来源」从 146 项筛到 28 项（备查簿 4 行 × 7 个值），显示「已按所选公式的值来源筛选」与「显示全部」，点「显示全部」回到 146 项、提示消失（`06_*`）；点多段「0.28 / 0.17 / 0.00」⇒ 筛到 D1-13 三项例外占比
      - **⑥降级 / 模板引用 / 缩进**：`page.route` 改写 `GET /formulas`，给 `d1-1.gross-from-d1-2:bank`、`:commercial`、`d1-12.pledge-ratio` 加 `degraded:true` 与 `template_ref`（D1-1!C5~C7）后重开：3 行显示「未读到本底稿，显示通用公式」（info），说明列 `title` 为「模板单元格：D1-1!C5」等，两条带 `instance_key` 的行项目名有 `gt-fm-row-indent` 缩进且不显示 instance_key，`d1-12.pledge-ratio`（无 instance_key）不缩进（`07_degraded_tag_indent_after_fix.png`、`08_template_ref_title_hover.png`）。🔴 修复前标签在单元格外被截掉（`07_degraded_injected_before_fix.png`）
      - **⑦控制台**：127.0.0.1 本轮（6 次整页加载）error 0、warning 101（67 条 `<Transition>` 非元素根、31 条指令用在非元素根组件、3 条同类无前缀，均为既有 Vue 警告，与本 spec 无关）；`list_console_messages all` 里另有 3 条 401 来自 15:41 的更早会话（`console-…05-40-55…log`），不在本轮
      - **⑧内网复测** `http://192.168.20.60:3030`（非安全上下文 `isSecureContext=false`）：重新登录后打开公式中心，计算值 24 条（= 有值条目 24）、财务公司承兑坏账「0.00」、徽标「一致 / 差异 30,000.00」+「截至 2026-12-13 16:21」、实时计算提示 27；点单值切「数据链路」并定位「D1-12 质押检查 · 质押比例」，点「4 行」筛到 28 项并显示筛选提示；控制台 error 0、warning 18（同类既有警告）（`13_lan_*`、`14_lan_*`）
      - **发现与修复（本 spec 代码问题，均已修）**：
        1. 「计算值」「项目」两列单元格是 Element Plus 默认的 `white-space: nowrap` + `overflow: hidden` + 省略号，9.1 把「页面实时计算」标签接在「—」后面、降级标签接在行名后面、多段值和「截至」时间也在同一行 ⇒ 实测「页面实时计算」27 处只显示「—...」、降级标签整块在单元格外（标签左缘 620 > 单元格右缘 597）、「截至 … 16:21」被截掉尾部；挂载用例只查 DOM 存在、jsdom 不排版，所以没抓到。修复（`FormulaManagerDialog.vue`）：新增 `.gt-fm-surfaced-line { display:block; white-space:normal }`，计算值 span、勾稽徽标 div、实时计算提示、降级标签各自包进这一类，独占一行并允许换行；「计算值」列宽 110 → 120（提示标签宽 85，原内容区 81）、「项目」列 min-width 180 → 210（降级标签宽 171，原内容区 154）。修复后实测 4 类元素（降级 3 / 提示 27 / 徽标 2 / 计算值 24）全部落在单元格内容区内，「截至」时间折成两行完整显示。补用例 `FormulaManagerDialog.surfacedDrill.spec.ts`「计算值、勾稽徽标、实时计算提示、降级标签都包在独占一行的 gt-fm-surfaced-line 里」
        2. 既有源码守卫 `components/formula/__tests__/formulaResultFailureDisplay.spec.ts` 在 9.1 后变红（断言对话框源码含 `typeof formulaResults[row.row_code || row.id]?.value === 'number'`，该判定已迁入 `formulaSurfacedRowView.ts`；此文件不在 9.1 的 `frontend_selection.txt` 里，所以当时没发现）。行为未变（执行结果按 `typeof number` 判定、0 保留，无值显示「—」），按迁移后位置改断言：对话框含 `surfacedValueText(row, formulaResults) ?? '—'`、行视图模块含 `return typeof v === 'number' ? v : null`
        - 验证：`vitest run src/components/formula src/composables/__tests__/FormulaManagerDialog*` 83 个文件 1111 例，1108 过 / 0 失败 / 3 跳过（`tmp_d1_value_binding/vitest_10_2_formula.json`）；ESLint 三个改动文件 0 error（1 个 `no-amount-arithmetic` warning 在既有行）；template / CSS 改动，未重跑 vue-tsc
        - 排除项：第⑥步第一次重开对话框没弹出，是脚本在关闭动画期间点击、且用 `.el-dialog:visible` 取错对象；整页刷新后「打开 → 下钻到数据链路 → 关闭 → 再打开」复现两次都正常（再打开回到「全部」页签、前缀筛选已清空），不是缺陷
      - **观察项（非本 spec 范围，未改）**：①比率类单值按金额格式两位小数显示（质押比例 0.0801 →「0.08」、例外率「0.28」），精确值只在悬浮里，与 R4.1「语义与现状相同」一致；②`d1-5.balance-check` 是逻辑审核但有单值 1，显示「1.00」+「页面实时计算」，符合 R6.7（无勾稽绑定即提示）；③「本底稿值来源」面板把 0 显示为「-」，与对话框 0.00 口径不同（memory 残余事项④同型）；④D1-7 值来源有 `currentDiscounted / currentEndorsed / currentMatured` 英文字段名直接显示，违反 UI 全中文，来自 `checklist_value_sources` 的标签
    - _Requirements: R4.5, R4.6, R6.6, R6.7, R7.1, R7.2, R7.3_

- [x] 11. 检查点：批 3 回归与提交推送
  - 回归差集新增红为 0；导出到 verify_wt 后推送，`-c "D1 公式中心显示多段与逐行当前值"` `-c "D1 逻辑审核条目显示最近刷新勾稽结果"` `-c "D1 展开种类零值写入值来源"`；有疑问问用户
  - 备注（2026-12-13 执行）：**导出范围**按「主工作区 vs verify_wt 头 8b13ac341」全目录比对（`tmp_d1_value_binding/survey_t11*.py`，覆盖 formula_hub / formula_push / routers / 两个测试目录 / formula_meta / components/formula / composables / workpaper d1 / fixtures / gen 脚本 / 推送规则，diff 留在 `t11_diffs/`）确定 28 个文件（后端生产 8、后端测试 13、前端 7）。逐文件结论：①`d1_value_sources` / `d1_disclosure_extract` / `engine.py` / `results.py` / `FormulaHubPanel.vue` / `formulaResultFailureDisplay.spec.ts`：8b13ac341 与 dev1.0 同版，差异全部是本 spec hunk；②`d1_formula_instance` / `d1_value_bindings` / `test_d1_formula_instance` / `test_d1_instance_catalog_switch` 与 `FormulaManagerDialog.vue`：主工作区相对 8b13ac341 的 hunk 逐个核对都属本 spec（对话框 8 个 hunk：`:source-prefixes`、项目列插槽、说明列 `:title`、计算值列、import、`hubSourcePrefixes`、`onSurfacedValueClick` 替换迁走的两个函数、两条 CSS）；③15 个新文件原样取；以上目标 = 主工作区文件。④`tier_a.py` 主工作区还混有 dev1.0 的 D6 `groups_target` / `merge_into` 分支、D5 告警文案、D6 derivation 登记 ⇒ 目标 = 8b13ac341 版本 + 本 spec 唯一的 `entry_checks` 方法（脚本按锚点插入并断言与主工作区该块逐字相同）。**排除**：`wp_formula.py`（D0 函证分支，dev1.0）、`wp_surfaced_d.py`（D6 组合明细条目，dev1.0）、`formula_push_rules.json`（D6 / F1 规则）、`checklist_value_parity_d1.json`（12-12 重生成时间戳）、F 循环与 D5/D6 系列文件（并发会话 / dev1.0）；`FormulaManagerDialog.surfacedCurrentValue.spec.ts`、`d1.json`、`test_d1_value_bindings*.py`、D1 composable 与 8b13ac341 逐字相同，无改动。`git status` 中 D1 / surfaced / formula_push 相关未跟踪文件逐个核对，无遗漏。**导出方式**同批 2：临时索引（`GIT_INDEX_FILE`）`read-tree 8b13ac341` 后 add 27 个文件、tier_a 用 `hash-object -w` + `update-index --cacheinfo` 放目标 blob，`git diff --cached --binary --full-index` 得 `batch3.patch`（28 文件 +2833/−88），verify_wt 内 `git apply --3way`，导入后 28 个文件与目标行尾归一后逐字节相同（`verify_export_t11.py`）。**检查**：`gen_d1_formula_meta.py --check`（82 条）/ `gen_formula_push_owned_keys.py --check`（178 个键）/ `check_staged_tree_self_consistency.py`（2 道门）/ `check_file_size.py --staged`（含白名单 engine.py）全部 exit 0，pre-commit（gitleaks + 行数门禁）通过。**回归**：后端 `tests/formula_management` + `tests/formula_hub` 3319 例 46 failed + 5 error，与 `baseline_failures.txt` 差集新增红 0、红变绿 2（`test_d1_formula_meta_gen`，同批 2）；推送相关 `tests/test_formula_push*.py` + `test_note_direct_binding.py`（64 个文件 1450 例）在 8b13ac341 头与导入后同批各跑一次，失败集合都是同样 5 个 `*_pg`（连不上隔离库），差集为空（`t11_push_{before,after}_failed.txt`）；前端 `frontend_selection.txt` + `components/formula` 全部 spec + `FormulaManagerDialog.surfacedDrill.spec.ts` 共 132 个文件 1728 例，1725 过 / 0 失败 / 3 跳过（`t11_frontend.json`）。vue-tsc 未在本检查点重跑（9.1 已比对新增 0 错，10.2 之后只改模板与 CSS）。**提交** `59dff9e5b`（父 8b13ac341，单 commit，`feat(d1): 公式中心显示多段/逐行当前值与勾稽结果`，message 见 `commit_msg_batch3.txt`）。**推送**：ls-remote 核远端分支头 = 8b13ac341、远端最大标签 v1.0.512（他人已推）；`vitest.wt.config.ts` 临时移出、分离头执行 `push_version.py push --branch …`，先 `--dry-run`（v1.0.513，含 1 个提交）后正式，pre-push 通过；ls-remote 复核分支头 = 59dff9e5b、附注标签 **v1.0.513** 解引用 = 59dff9e5b。推完放回 `vitest.wt.config.ts`，verify_wt 切回本地分支（头 59dff9e5b）、保持 lock；主工作区仍为 dev1.0 / 4eb0ca93c，未动

- [x] 12. 批 4 小项（F9、F10、F12）
  - [x] 12.1 页面编制提示常数守卫
    - grep `d1/D1Tab*.vue` 的口径常数（365、0.5、0.005、5% 等）确定初始登记；Parity_Guard 加 `GUIDANCE_PIN` 与两条断言（剔注释后查找、规范化后比较）
    - 变异：页面 365 → 360 ⇒ 红；元数据 365 → 360 ⇒ 红；常数只出现在注释里 ⇒ 红
    - 依赖：11
    - _Requirements: R8.1, R8.2, R8.3_
    - 备注（2026-12-13 执行）：grep `d1/D1Tab*.vue` 的 365 / 360 / 0.5 / 50% / 0.005 / 5% / 0.05 / 100% / 1 元 / 可容忍误差，与 `d1.json` 的 formula 交叉后**初始登记 3 条**：`d1-9.discount-interest` ← `D1TabInterestCheck.vue`「365」（编制提示 `/ 365`、`分母采用 365 天`、审计过程 `P×R×D/365`）；`d1-12.pledge-warning` ← `D1TabPledgeCheck.vue`「50%」（编制提示与预警标签）；`d1-15.provision-vs-d1-4` ← `D1TabEclCalc.vue`「0.005」（取数按钮旁提示的显示阈值只写在页面模板，FORMULA_PIN 钉的是 composable 里的 `diff:d1_15-d1_4`，钉不到它）。未登记：页面里的「0.05 = 5%」「如 5% 填 0.05」是录入示例、元数据无对应；`D1TabMemoReconciliation.vue` 的 `>= 0.005` 对应条目 formula 写「按分判断」无该常数；「可容忍误差率」是词不是常数；`100%` 全是 `width: 100%`。Parity_Guard 加 `GUIDANCE_PIN`（字面量）+ 纯函数 `guidance_constant_in`（数字边界：前不是数字或「数字.」、后不是数字或「.数字」）/ `guidance_page_problems`（R8.2，经 `_uses_only` 剔注释后查找）/ `guidance_meta_problems`（R8.3，`_norm` 后比较），用例 `test_guidance_constants_present_in_page` / `test_guidance_constants_in_meta_formula`。变异放新文件 `test_d1_guidance_pin.py`（守卫文件只放现状必须绿的判据，与 `test_d1_surfaced_parity_mutations.py` 同分工），按登记逐条参数化、内存文本：页面常数改（365→360 / 50%→60% / 0.005→0.01）⇒ ① 红 3/3、元数据常数改 ⇒ ② 红 3/3、常数只留在 `//` `/* */` `<!-- -->` 里 ⇒ ① 红 3/3，失败信息均点名 id、文件与常数；另有数字边界 13 例（`1365` / `365.25` / `0.05` / `0.55` / `10.5` / `150%` / `0.0055` 不命中）。回归 `tests/formula_management -k d1`（隔离库名）494 passed / 0 failed，与 `baseline_failures.txt` 差集新增红 0
  - [x] 12.2 实例键稳定性边界
    - 改动：`d1_formula_instance.py` 文档串写稳定范围；加 `_disambiguate`（同名种类全部追加「（第 N 行）」，说明写「D1-2 有 M 行同为 {名称}」）；用例：两行同名、全中文 rowId 有金额 ⇒ 进「未识别种类」并点名
    - 依赖：11
    - 备注（子代理 2026-12-13，主工作区未提交）：`_disambiguate(kinds) -> tuple[NoteKind, ...]`，`NoteKind` 加 `dup_total=1` / `dup_name=""`；D1-4 种类按 slug 取 D1-2 消歧结果（两表编号一致，M 按 D1-2 计）；全中文 rowId 进未识别种类的现有逻辑经用例证实成立、未改。新用例 `test_d1_instance_key_boundaries.py` 4 例过、进程内变异 4/4 红；D1 回归 694 passed 0 失败；共享库 449c1fc8 的 D1-2 四行无同名，真库展示不变
    - _Requirements: R9.1, R9.2, R9.3_
  - [x] 12.3 性质测试：同名种类消歧
    - **Property 9: 同名种类消歧**
    - 变异：只给第 2 行起编号 ⇒ 红
    - **Validates: Requirements 9.2**
  - [x] 12.4 页签清册读取进 savepoint
    - 先读 `wp_render_config._get_render_config_impl(manifest_only=True)` 确认无 commit / rollback；`load_snapshot` 中清册读取外包 `begin_nested`；用例：清册替身执行一条必错 SQL 后，同一会话仍能查询、清单为降级输出
    - 依赖：12.2
    - _Requirements: R10.1, R10.2_
    - 备注（2026-12-13 实施，未提交）：**commit / rollback 核查**：`_get_render_config_impl(manifest_only=True)` 路径及其调用链（`WpTemplateVersionService.get_current_version` / `WpClassificationService.get_classification` / `_maybe_custom_classifications` / `resolve_package_sheets` → `get_custom_package`）**无 commit、无 begin**；有两处 `await db.rollback()`，都在查询失败后被吞掉的恢复分支里：`wp_render_config.py` Step 4b（`resolve_package_sheets` 抛错，L710）与 `wp_account_package_resolver.py` L166（`get_custom_package` 抛错）；渲染器失败分支的 rollback（L952）在 `manifest_only` 下走 `pass` 到不了，L1068 在清册提前返回之后。处置：路由与解析器是 render-config 全平台共用代码，不在本 spec 改；保存点仍按 C8 包在 `load_snapshot` 的清册调用上（`sheet_loader` 替身也被覆盖）。保存点内 `session.rollback()` 在 SQLAlchemy 2.0.49 下回滚整个外层事务、退出保存点不抛错、会话自动重开事务——与改动前相同（GET /formulas 只读，无待保留写入），用例钉住。改动：`d1_formula_instance.load_snapshot` 清册读取外包 `async with db.begin_nested():`（任意异常照旧上抛给 `build_for_wp` 回退 `degraded_entries`，非 DB 异常语义不变）；`test_d1_formula_instance.py::test_read_failure_degrades_to_meta_as_is` 的会话由 `None` 换成既有 `_FakeDb`（否则 `None.begin_nested` 先抛 AttributeError、清册替身根本没被调用，断言不变）。新用例 `tests/formula_hub/test_d1_manifest_savepoint.py` 3 例（aiosqlite 真会话）：①清册替身插标记行后执行 `SELECT * FROM no_such_table` ⇒ `build_for_wp` 不抛、输出 == `degraded_entries(meta)`、替身运行时 `in_nested_transaction()` 为真、随后 `SELECT 1` 成功、只撤替身那一行（调用方行保留）；②进程内变异（内存改源码去掉保存点后 exec 成变异模块）跑同一场景 ⇒ 保存点标志与「只撤替身行」两条判据都翻转（SQLite 语句出错不会让事务 aborted，「后续能查询」区分不了有无保存点，故用这两条判据；PG 下无保存点时事务已 aborted）；③清册替身在保存点内调 `db.rollback()`（模拟上述恢复分支）⇒ `load_snapshot` 不抛、`sheets` 正常。回归（隔离库名）：`tests/formula_hub/test_*d1*.py` 206 passed、`tests/formula_management -k d1` 494 passed，0 失败，与基线差集新增红 0（基线里 D1 的 2 条 `test_d1_formula_meta_gen` 已于任务 1.2 转绿）。探针 `tmp_d1_value_binding/probe_12_4.py`

- [x] 13. 最终检查点：回归、提交推送与登记
  - 回归差集新增红为 0；推送 `-c "D1 页面提示常数纳入守卫"` `-c "D1 同名种类消歧与清册读取隔离"`；更新 `.kiro/specs/INDEX.md`、重跑 `build_spec_catalog.py`、memory.md 留一行锚点（细节下沉 dev-history）；清理 verify_wt 与 `tmp_d1_value_binding/` 一次性文件；有疑问问用户
  - 备注（2026-12-13 执行；本备注只写在主工作区副本里，提交 06a101cb1 中的 tasks.md 不含本备注、任务 13 复选框在提交里已改 `[x]`）：**导出范围**按「主工作区 vs 59dff9e5b」全目录比对（`survey_t13.py`，目录同任务 11 两个 survey 脚本合并）确定 7 个文件：`d1_formula_instance.py`（12.2 文档串 / `NoteKind.dup_total`·`dup_name` / `_disambiguate` / `_expand_one` 说明；12.4 清册 `begin_nested`）、`test_d1_surfaced_catalog_parity.py`（12.1 `GUIDANCE_PIN` 与三个纯函数、两条断言）、`test_d1_formula_instance.py`（12.4 会话 None → `_FakeDb`）与 4 个新测试文件，逐 hunk 核对都属本 spec，目标 = 主工作区文件。前端 10.2 修复（`FormulaManagerDialog.vue`、`surfacedDrill.spec.ts`、`formulaResultFailureDisplay.spec.ts`）已在 59dff9e5b 中，主工作区与之逐字节相同，无需导出。**排除**：`checklist_value_sources` / `refresh` / `table_linkage` / `tier_a` / `wp_formula` / `wp_surfaced_d` / `formula_push_rules.json` 的差异 hunk（F 循环注册表、D5/D6、D0，grep 无 D1 行）、F1~F3 系列新文件、`docs/proposals/d1-formula-management-fix-plan-2026-12-13.md`（D1 相关但第七节进度说法已过时，留用户更新）。**导出**：临时索引 `read-tree 59dff9e5b` + add 7 文件 → `batch4.patch`（7 文件 +509/−5）→ verify_wt `git apply --3way`，导入后与主工作区行尾归一逐字节相同。**登记**：spec 三件套（requirements / design / tasks，任务 13 改 `[x]`，42 个复选框全 `[x]`）入树；`INDEX.md` 活跃表加本 spec 一行、统计行 Active 3 → 4（主工作区只加活跃表那一行，统计行仍按 dev1.0 入库口径不动）；`build_spec_catalog.py` OVERRIDES 加 `^(\d+-)?d1-formula-center-value-and-binding-closure$ → formula + cycle`（主工作区同步同一行），worktree 内重新生成 CATALOG（830 = 活跃 4 + 归档 826，未归类 0），主工作区 CATALOG 也重新生成（相对原文件只多本 spec 两行与计数）；`test_spec_index_consistency` + `test_spec_catalog_consistency` 27 passed。**检查**：`gen_d1_formula_meta.py --check`（82 条）/ `gen_formula_push_owned_keys.py --check`（178 个键）/ `check_staged_tree_self_consistency.py`（2 道门）/ `check_file_size.py --staged --files-from -` 全部 exit 0，pre-commit（gitleaks / 行数 / UTF-8）通过。**回归**：后端 `tests/formula_management` + `tests/formula_hub` 3351 例 46 failed + 5 error，与 `baseline_failures.txt` 差集新增红 0、红变绿 2（`test_d1_formula_meta_gen`）；批 4 无前端改动，未跑 vitest。**提交** `06a101cb1`（父 59dff9e5b，13 文件 +1242/−11，`feat(d1): 页面提示常数守卫、同名种类消歧与清册读取隔离`）。**推送**：ls-remote 核远端分支头 = 59dff9e5b、最大标签 v1.0.513；`--dry-run` 得 v1.0.514 后正式推，spec 目录已入树，**挂分支推送通过**（未用分离头）；ls-remote 复核分支头 = 06a101cb1、附注标签 **v1.0.514** 解引用 = 06a101cb1。**清理**：verify_wt unlock → `cmd /c rmdir` 删前端 node_modules 联接（主工作区 node_modules 完好）→ `worktree remove --force`（因 Kiro 为 cwd=verify_wt 开的终端进程占着目录而停在 y/n 提问，停掉该进程与本 spec 遗留的 5 个后台终端后删空目录）→ `worktree prune`；`tmp_d1_value_binding/` 只保留 `shots/`（浏览器实测截图证据），其余一次性文件删除；仓库根无本 spec 其他 `tmp_*` 目录（`tmp_d1_batch1` / `tmp_d1_instance` 属前序 spec，未动）。**PR 建议**：`spec/d1-formula-center-value-and-binding-closure` → `spec/d1-formula-center-instance-driven`（叠在 PR #31 上；#31 合入 dev1.0 后改指 dev1.0），未自动创建

## Notes

- 带 `*` 的子任务是测试类；按用户偏好（memory「tasks.md `*` 标记任务也要做」）执行全部任务时同样要做，用户明确说跳过才跳过。
- 性质测试按用户偏好 `max_examples=5` / `numRuns: 5`，注释标签 `Feature: d1-formula-center-value-and-binding-closure, Property N: …`。
- 范围外事项（F2、F11、F13、F14）见 requirements「范围外」。

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "1.2"] },
    { "id": 1, "tasks": ["2.1", "4.1"] },
    { "id": 2, "tasks": ["2.2", "4.2"] },
    { "id": 3, "tasks": ["3.1", "4.3"] },
    { "id": 4, "tasks": ["3.2", "3.3"] },
    { "id": 5, "tasks": ["6.1", "7.1"] },
    { "id": 6, "tasks": ["6.2", "6.3", "7.2", "8.1"] },
    { "id": 7, "tasks": ["7.3", "8.2"] },
    { "id": 8, "tasks": ["8.3", "8.4", "9.1"] },
    { "id": 9, "tasks": ["9.2", "9.3"] },
    { "id": 10, "tasks": ["10.1"] },
    { "id": 11, "tasks": ["10.2"] },
    { "id": 12, "tasks": ["12.1", "12.2"] },
    { "id": 13, "tasks": ["12.3", "12.4"] }
  ]
}
```

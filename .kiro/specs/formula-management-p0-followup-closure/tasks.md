# 公式管理 P0 复盘后续收口 — 任务

## P0

- [x] 1. 改动前真库门禁基线：8 个真实项目只读跑门禁，落 `(项目, 检查名) → 状态 / 原因`
  - 验收：未删除项目 9 个（8 个真实 + 合成项目「TB回写-合成端到端测试项目_请勿动_2098」）共 705 项 = passed 144 / failed 27 / not_executed 425 / not_applicable 109 / error 0；连跑两次 diff=0（`tmp_fm_p0_followup/gate_before.json` / `gate_before2.json`，事务结束回滚）
- [x] 2. 保存点：`_guarded` 显式保存点，内层吞异常时回滚；扩真 PG 级联用例；变异
  - _需求：R1_
  - 验收：`_helpers._guarded` 保留 `async with begin_nested() as nested`，退出前 `_transaction_aborted` 在底层连接上 `SELECT 1`（只探 PG 会话），中止即 `nested.rollback()`；全 error 的结果原样返回，否则改 `{id}.exception`「检查过程中数据库查询失败，结果不可信」。探针 `probe_savepoint.py` 修复后 `outer_txn_usable_after=True`；`test_consistency_gate_status.py` 真 PG 5 passed（新增「内层吞异常」一例，两种返回形态）；变异 3/3 KILLED（旧实现 / 保留原结果 / 不探测，`mut_t2.txt`）
- [x] 3. 试算表右值：F1/F3/F5/G1/G4/G5 有实时值时以实时为准、差异写进说明；改过时说明；扩既有测试；变异
  - _需求：R2、R4_
  - 验收：共用 `formula_hub/tb_side.resolve_tb_side`；推送快照不一致提示「请统一刷新」，页面保存键不一致提示「请在页面更新」；实时值缺（推送 F 系 `tb_rows=None`、试算表缺科目 / 未解析）按原顺序。F/G 勾稽模块与门禁 `_f_cycle_checks` / `_g_checks` 的过时说明已改。F/G 测试 73 passed（新增 4 例：快照≠实时、页面键≠实时、≤0.005 不提示、实时缺回退）；变异 4/4 KILLED（`mut_t3.txt`）。真库 7 个项目 F1 改按实时 TB 1123 核对，数值与结论不变、差异提示 0 条（`tb_details_{base,work}.json`）；F3/F5/G1/G4/G5 真库都不产出（页面未编制）
- [x] 4. 统一装配：`load_subject_entries` 按写入方口径过滤子底稿；九处旧 loader 改调用；真 PG 用例；变异
  - _需求：R3_
  - 验收：D 循环 / D1 / D4 / E1 / H / JK / L / M 八个伴生模块的旧 loader（每个约 30 行）改调统一装配，F/G/I/N 原已调用。口径：主底稿整张裁剪 ⇒ 已裁剪；同组件、非整册、未裁剪子底稿补主底稿没有的键；没有主底稿时同组件子底稿照样算（写入方同口径）。新 `test_gate_subject_entries_pg.py` 真 PG 4 passed（12 科逐个验证委派）；变异 6/6 KILLED（全合并 / 保留已裁 / 主底稿裁剪照读 / 子覆盖主 / 全空不算未编制 / 必须有主底稿，`mut_t4.txt`）。6 个测试文件的旧 loader 替身改为新查询顺序，断言不变
- [x] 5. P0 验收：回归差集、门禁巡检、真库前后对比逐条解释、类型 / 诊断；P0 复盘
  - _需求：R5_
  - 回归差集：54 个门禁相关测试文件对 HEAD worktree（8ba69c96a）新增红 0、修复 0，15 个同红（endpoints_pg 10 / enforcement 1 / deliverable 1 / J·K·L integration 3，HEAD 即红）；推送侧 42 个 `entry_checks` / `check_producer` 测试文件新增红 0（968→978 passed）；共享库 pg_tx 用例两树 37 / 42 passed、新增红 0，9 张表行数前后一致
  - 门禁巡检 `check_gate_check_liveness.py --check --blocking-only` exit 0：不存在「权威输入已齐但恒不产出」的 blocking 勾稽
  - 真库对比（`gate_before` vs `gate_after_p0`）：8 个真实项目 0 处变化；合成项目「TB回写-合成端到端测试项目_请勿动_2098」4 处 not_applicable → not_executed（D2/E1/J1/K1 只有 `-1` 子底稿、没有主底稿，0 行响应；原 loader 只认主底稿判「没有底稿」，现与写入方一致判「未编制」，F/G/I/N 原本就这样判）
  - 诊断：改动的 14 个文件 0 条；ruff 清掉替换后留下的 9 个未使用 import
  - P0 复盘：
    1. 上一个 spec（`formula-management-p0-trust-closure`）标 7/7 时留了 33 个红：规则级 `*.exception` 改归 error 后，`test_consistency_gate_all_branches_trigger` 期望没跟着改（32 例）；`check_status` 对无 status 的对象改判 error 后，看板测试替身没带 status（1 例）。当时回归没包含这两个文件。本批已按现行语义改测试。教训：改五态判定要把引用 `check_status` / `_not_executed` 的全部测试文件纳入回归
    2. 保存点第一版有两个问题：`await db.begin_nested()` 让全部测试替身报 TypeError（回归 134 errors）；用 `session.execute("SELECT 1")` 探测，测试用 `patch(db.execute)` 注入的异常会被误判成事务中止。真 PG 单测覆盖不到替身形态，是回归跑出来的。已改为仍用 `async with`，只在真实 PG 会话的底层连接上探测
    3. 统一装配第一版把「没有主底稿、只有子底稿」判成「没有底稿」，与写入方不一致，是真库前后对比（合成项目 F5）发现的
    4. 真库数据让 F3/F5/G1/G4/G5 的右值改动没有真实样本，只有单测覆盖；F1 七个项目实测一致
    5. 发现但不在本批范围：F4 在 `wp_code_overrides.json` 没有主底稿组件（F4-1~F4-9 是 `f4-accounts-payable`，F4 本身缺），写入方与门禁都不会合并 F4 子底稿；真库 F4 数据都在主底稿，暂无影响。F5 页面「试算平衡表」只录 `F5-1-adj-tb-6401` 一个数，审定合计含主营和其他业务成本，门禁按 6401+6402 核对，页面与门禁可能显示不同差异 —— 归入 P2 口径对齐

## P1

- [x] 6. 健康度与看板不重复跑门禁，结果不过期
  - _需求：R6_
  - 验收：现扫纠正前提——项目看板打开本来只跑 1 次门禁；重复来自「公式看板」弹窗里的健康度面板（折叠着也请求并完整跑门禁）。改为折叠区第一次展开才挂载（关弹窗复位），每次展开现跑不缓存；健康度的门禁统计改取看板卡片同一服务 `check_full_chain` 的 `execution_summary`（两处口径一致，都含调整额一项）。前端新 `FormulaDashboardDialog.lazyHealth.spec.ts` 2 例 + formula 目录 101 个测试文件 1223 passed（唯一 1 红 `consolFormulaWiring` 断言合并工作底稿组件的 `defineExpose` 原文，该组件 12-29 提交已多一个 `requestSheetChange`，与本批无关）；前端变异 2/2 KILLED（总挂载 / 不复位，`mut_p1_fe.txt`）；后端 `test_formula_health_service.py` 12 passed（新增同源 + 失败不可用两例）；真库 8 个真实项目健康度门禁统计 == 看板卡片 `execution_summary` 8/8；无头浏览器（陕西华氏试算表 → 公式管理 → 公式看板）：打开弹窗 0 次 `/api/formula-health` 请求，展开后 1 次（200），显示已执行 25 / 未执行 57 / 通过率 92%、综合分 79%，再折叠展开不重复请求，0 个页面错误（`p1_browser.txt`、`p1_health.png`）；区域类型检查 0 错误
- [x] 7. 门禁活性巡检固定入口与离线守卫
  - _需求：R7_
  - 验收：`python scripts/run.py check-gate-liveness --check --blocking-only` 已登记并实跑 exit 0；分类逻辑抽成纯函数 `classify`，真库输出与改动前逐行一致（`liveness_cmp.txt` diff 0）；离线守卫 `tests/test_gate_check_liveness_classify.py` 8 例不连库；变异 4/4 KILLED（`mut_t7.txt`）。写守卫时查出 `_declared_ids` 漏掉 D1 / D3（产出模块没有 `EXTRA_CHECK_IDS`），已按 `CHECK_*` 常量回退，真库 D1 多露出 5 条从不产出的 warning 级勾稽（不在 blocking 白名单）
- [x] 8. P1 验收与复盘
  - 回归：P1 改动只涉及公式健康度服务、公式看板弹窗、巡检脚本与 `scripts/run.py`，对应测试见任务 6、7；门禁本身未改，P0 回归结论不变
  - P1 复盘：
    1. 需求 R6 的前提（看板打开时两处各跑一次）现扫不成立，实际重复发生在公式看板弹窗；先调查再改，避免了给看板加缓存的无效改动
    2. design 初稿写了「后端去掉门禁、面板内按需加载」，落地前发现综合分依赖门禁结论，会让综合分恒为「—」，改成按需挂载整个面板
    3. 守卫测试第一轮就红，查出的是巡检脚本的真缺陷（D1/D3 勾稽不出现），不是测试写错；离线守卫的价值在这里
    4. 没做：D1 那 5 条 warning 级勾稽为什么从不产出（不在 blocking 白名单，不影响签字）；门禁结果缓存（按设计不做）

## P2

- [x] 9. 整理「未执行是否阻断签字」与页面 / 门禁口径的选项，等用户拍板
  - _需求：R8、R9_
  - 产出：design.md §P2（R8 四个选项 + 真库 `enforce` 模拟结果；R9 G4 / I 系 / F5 三项现状、真库行数与选项）。核实时纠正一条旧记录：G1 页面差异已是「审定 − 试算表」，不再有口径差
- [x] 10. 按拍板结果实施并验收（用户 2027-01-01 拍板）
  - [x] 10.1 R8：「未执行」不阻断签字（enforce 下只拦失败 / 异常；默认 observe 不切换）
    - 验收：`CheckItem.would_block_when_enforced` 只认 `failed/error`；规则链与跨科目规则同步不再把 `not_executed` 升为 blocking，提示文字不再要求补齐未执行数据。后端选集 165 passed、真 PG 端点 10 passed，前端就绪提示 4 passed；变异把 `not_executed` 加回阻断集合后用例 KILLED。真实 8 项目只读模拟中 128 条原 blocking/not_executed 均不阻断，只剩和平物流 K1、和平药房 D4 两条真实 blocking/failed（事务回滚，`p2_stats.json`）
  - [x] 10.2 R9-G4：试算表数按科目转换后的报表项目 → 模板科目 → 企业明细科目追溯取数，不写死 1501 / 1504（页面、推送、门禁同一来源）
    - 验收：继续按用户未改口的净额口径。`g4_tb_net.py` 用 `resolve_semantic_accounts(G4_SPEC)` 得到原值 / 减值标准码，推送 `G4-1-tb-amount`、门禁 `G4-tb-net` 与页面取数都按「原值审定 − 减值审定 − 底稿一年内到期」。页面手工键 `G4-1-adj-tb-1501` 仍优先，打开取数不写库。附注主表仍按规格原值码，避免把减值准备并进附注。后端 41 passed、前端 G4 10 passed；去掉减值或一年内到期的两处变异均 KILLED。G1 页面 1501 / 推送 1101 的同类偏差只记录，不在本任务改
  - [x] 10.3 R9-I 系：I1 / I3 / I4 / I6 页面差异改比试算表审定数
    - 验收：I1 三段、I3 商誉、I4 长期待摊费用、I6 研发费用差异均改比 TB 审定数；未审数仍保留供页面带入。新增 `iAdjudicationTbDiffAudited.spec.ts` 4 例（未审数≠审定数）全过；6 个回退未审数变异全部 KILLED、对照 PASS；区域类型检查 0 错误
  - [x] 10.4 R9-F5：页面没有手工录入时带入推送的试算表数；手工数与推送数两种情况都实测
    - 验收：`trialBalanceAmount` 按「非空手工键 `F5-1-adj-tb-6401` 优先，否则推送键 `F5-1-tb-amount`」取值，手工 0 仍视为有效值。既有 F5 测试扩至 12 passed；推送回退 / 手工优先 / 手工零值三种变异 3/3 KILLED、对照 PASS；区域类型检查 0 错误。独立 Chromium 直接加载生产 composable 实测推送 1234.56、手工 900、手工 0 三种结果正确，console/page error 0，未调用接口、未写数据库
  - [x] 10.5 验收：回归差集、变异、真库与浏览器实测；复盘
    - 回归：54 个门禁测试对 HEAD 基线新增红 0、修复 1（`test_run_all_checks_callers_equal_registered`，R8 补了消费方登记）；推送侧清单 979 passed、新增红 0（基线 968 passed）
    - 真库：9 个未删除项目 705 项与 P0 收口快照 `gate_after_p0b` diff=0，事务回滚。G4 真实项目仍无金额，净额口径由单测和变异覆盖
    - 浏览器：独立 Chromium 加载生产 F5 / G4 composable。F5 推送 1234.56、手工 900、手工 0 正确；G4 无手工数显示推送 999、手工 0 不被推送值覆盖。console/page error 0，未发写请求
    - 复盘：①「继续」没有直接选择净额或原值，本轮按此前建议的净额实施；若要改成只比原值，需同时改页面左值。②一年内到期是底稿单元格，推送和门禁在原值减减值后再扣；页面手工数是完整右值，不再二次扣减。③G1 页面仍用 1501、推送用 1101，未纳入本任务。④附注主表仍按规格原值码，没有把减值准备并进去

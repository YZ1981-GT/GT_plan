# Implementation Plan: D3 公式中心接入试点

## Overview

按交付单元合并为 18 个叶子任务 + 3 个检查点。批 1（任务 1~3）迁移与对账，任务 4 停下请用户确认；批 2（任务 5~7）接入、守卫、退役与实测，任务 8 提交推送；批 3（任务 9）回改指南，任务 10 PR 合入。语言：后端 Python 3.12（hypothesis），前端 TypeScript / Vue 3（vitest + fast-check）。设计见 design.md（C1~C9、P1~P3、G1~G17、Q1~Q6），需求 R1~R11。

**通用纪律**（每个任务都适用）：
- 改文件前看 `git status` 与该文件 diff，只动本 spec 的行；他会话未提交改动不碰（`meta_parity_skeleton.py` 见任务 6.1）。
- 后端用例设 `DATABASE_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/nonexistent_iso_db`；连共享库的脚本先清掉该变量；hypothesis `max_examples=5`，fast-check `numRuns: 5`。
- 变异只改内存（读源码 → 替换 → exec 成新模块或换模块属性），先断言靶点恰好命中一次，跑完比 sha256 证明磁盘未改；写共享库前确认没有变异脚本在跑。
- 临时脚本、截图、对账输出放 `tmp_d3_formula_onboarding/`。
- 改了 JSDoc 标签就重跑 `gen_formula_meta.py --subject D3 --write` 并带上生成物；改了 D3 前端后、统一刷新前重建离屏执行器产物。
- 每个任务做完把遇到的指南问题追加进 design「指南勘误」表（新编号接 G17 之后），任务备注写勘误编号。
- 勾选须有代码 + 测试通过证据；未实测的不勾，写「代码已改但未实测」。待决问题未答复按 design 推荐执行并在备注写明。

## Tasks

- [x] 1. 基线与对账基准
  - [x] 1.1 verify_wt、回归基线与 spec 登记
    - 基于 `origin/dev1.0` 建 `tmp_d3_formula_onboarding/verify_wt`（分离头 + lock）；跑 design「回归口径」全选集存 `baseline_failures.txt`（后端 / 前端分段，含命令），vue-tsc 基线存 `vuetsc_baseline.txt`
    - `.kiro/specs/INDEX.md` 活跃表补本 spec 一行、统计 Active +1，重跑 `build_spec_catalog.py`；`test_spec_index_consistency.py`、`test_spec_catalog_consistency.py` 通过
    - 证据：verify_wt @6a41ccb38（= origin/dev1.0 头）分离头 + lock；后端全选集 51 failed / 4988 passed / 304 skipped / 5 errors（620.82s，原始输出 verify_wt/baseline_backend_raw.txt），失败 22 文件全为需真 PG 的基线红，已固化进 `baseline_failures.txt`；前端 `npx vitest run src/components/formula` 114 文件 / 1351 passed 全绿（frontend_raw.txt）；vue-tsc 基线 (文件,错误码) 739 对（vuetsc_baseline.txt / vuetsc_raw.txt）；INDEX 活跃表已补行（Active 6）+ CATALOG `--check` 无漂移 + 两个 consistency 守卫 27 passed（2026-12-14 复跑）
    - _Requirements: R11.1_
  - [x] 1.2 对账基准采集（只读）
    - D1 / D2：`d1.json`、`d2.json` 副本；D1 底稿 449c1fc8、D2 底稿 992e4d27 的 `GET /formulas`、值来源标签、最近运行 `detail.checks`（复用上一 spec `d1_capture.py` 的取法）
    - D3：Host_WP 的 `GET /formulas`（旧静态目录输出）存 `d3_before_formulas.json`，预热后 5 次中位；`formula_value_provenance` 中 `wp:af38d218…:` 前缀按 `item:row:field` 去重存 `d3_keys.txt`；`d3_note_main.warnings` 场景快照（无明细 / 性质类外 / 与试算表一致 / 不一致 / 试算表缺数，`warn_snapshot_before.json`）
    - _Requirements: R7.1, R9.4_
    - ✅ 2026-12-14（续会话核对确认）：采集产物齐备——d3_keys.txt 60 键（D3-adj 38 / D3-det-rows 14 / D3-ana-tb 2 / 其余 6）、d3_before_formulas.json / d3_before_checks.json / d3_before_source.json、d1_before_* / d2_before_* / d1_meta_before.json / d2_meta_before.json、warn_snapshot_before.json 均在 	mp_d3_formula_onboarding/。

- [x] 2. 页签标签表与页签解析（C1）
  - [x] 2.1 前端页签前置修正
    - `d3SheetLabels.ts` 删 `D3: 'D3'`（grep 全部消费方确认回退等值）；`useD3SheetRouting.resolveD3SheetCode` 附注国企判定加「国有」；宿主 `KNOWN_HTML_SHEETS` 由标签表派生
    - `useD3SheetRouting.spec.ts` / `d3SheetLabels.spec.ts` 加：键与顺序钉死、每个默认名经路由回到自己的键、宿主集合与原 12 项相等；D3 相关前端 spec 全过
    - _Requirements: R1.1, R1.2, R1.3_
  - [x] 2.2 生成器 D3 配置与后端页签解析
    - `gen_formula_meta.CONFIGS["D3"]`（design C2 五条 `scan_globs`）；`--subject D3 --write` 出空 `d3.json`；不带科目 `--check`、`gen_d1_formula_meta.py --check` exit 0，`d1.json` / `d2.json` 字节不变
    - 新建 `formula_hub/d3_formula_instance.py`（`resolve_d3_sheet_code` 逐行移植，含跳过页判定）；`tests/formula_hub/test_d3_sheet_code.py` 照搬前端用例表 + 正则边界；`test_formula_meta_gen_config.py` 加 D3 扫描范围用例
    - _Requirements: R1.4, R1.5, R2.4, R2.6_
  - [x] 2.3 性质测试：页签解析前后端一致
    - **Property 1: 页签解析前后端一致**——前端 fast-check 生成页签名、用 `resolveD3SheetCode` 算结果写 `backend/tests/fixtures/d3_sheet_code_parity.json`（`UPDATE_*` 环境变量才写盘，LF、无时间戳，登记 `eol=lf`）；后端逐条重放断言相等
    - 变异：后端去掉「国有」、附注判定挪到关键字兜底之后、`\Z` 改 `$` ⇒ 各自红
    - **Validates: Requirements 1.4, 1.5**

- [x] 3. 标签迁移与对账（C2、C3）
  - [x] 3.1 扫漏
    - 脚本 `d3_sweep.py` 列 D3 composable 导出、被 D3 页面使用、又未被旧目录说明引用的 computed / 函数；逐个判定是否为公式，结果存 `d3_sweep.md`（已知候选：`trialBalanceDiff`、`trialBalanceDiffPrior`）
    - _Requirements: R3.2_
    - ✅ 2026-12-14：扫出 48 个候选逐个判定完毕（`d3_sweep.md`）——公式 4 条（trialBalanceDiff / trialBalanceDiffPrior / summarizeAnomalies / computeCoverageFeedback），其余为数据结构常量 / 路由解析 / UI 辅助 / OCR 映射非公式。
  - [x] 3.2 贴标签与生成物
    - `d3_tag_draft.py` / `d3_tag_apply.py` 按 design C2 挂点表贴 30 条（附注合并为一条两页签；`crossValidationWarning` 写 `@symbol natureAgingDiffWarning` `@owner natureAgingDiff`）；D3-3 后端实现条目写入新建 `composables/d3FormulaDeclarations.ts`（`@owner backend:app.services.formula_hub.d3_adjustment_bringin`、`@symbol plan`）；候选新增条目先贴标签（用户确认前可回退）
    - 只加注释、保留 CRLF；`--subject D3 --write` 生成 `d3.json`；三个 `--check` exit 0；D3 前端 spec 全过
    - _Requirements: R2.1, R2.2, R2.3, R2.4, R2.5_
    - ✅ 2026-12-14：33 条挂点标签贴完（含候选新增 4 条 + D3-3 后端实现条目入 `d3FormulaDeclarations.ts`，CRLF 保留）；`d3.json` 生成 33 条；三个 `--check` exit 0（D1 84 / D2 61 / D3 33 字节不变）；D3 前端 spec 18 文件 120 例全过。
  - [x] 3.3 对账报告
    - `d3_reconcile.py`（旧目录 vs `static_entries`，七字段 + 全册顺序）+ 自检 `d3_reconcile_mut.py`（四种篡改各报红）；报告 `d3_reconcile.md`：差异逐条写原因、候选新增条目单列（代码位置与口径）、文字与代码不一致项（Q5）、说明句中标识符项（G14）
    - _Requirements: R3.1, R3.2, R3.3_
    - ✅ 2026-12-14：报告 `d3_reconcile_out.txt`（旧 30 / 新 33；匹配 29、仅新有 4 = 候选新增、仅旧有 1 = 附注国企按 G7 合并、字段差异 2 均预期：D3-3 owner 改 backend:、D3-4 Top5 owner 修正 useD3Analysis；sheets 覆盖缺口 0）；自检 `d3_reconcile_mut.py` 四种篡改全报红（T3 首跑存活——精简比对漏 sheets 覆盖判据，已补第五维后打红，sha256 证明未写盘）。

- [x] 4. 检查点：用户确认对账报告
  - 把 `d3_reconcile.md`、Q4、Q5 交给用户；确认前不进入任务 6.3，按答复调整标签后重跑 3.2 / 3.3

- [x] 5. 科目登记、值绑定与写入方（C4、C5、C6）
  - ✅ 状态同步 2026-12-17：子项均已完成入库（5.1~5.4 备注已标 ✅，`d3_value_bindings.py` / `d3_formula_instance.py` 等产物已随 a1ab050a6 等提交入库），顶层勾选
  - [x] 5.1 登记与第一档绑定
    - `SUBJECTS["D3"]`（design C4）；新建 `d3_value_bindings.py`：第一档 6 个 id 按 `d3_keys.txt` 登记（design C5 表），`CHECK_BINDINGS={}`，其余 id 进 `REALTIME` 写理由
    - 新测试 `tests/formula_hub/test_d3_value_bindings.py`：登记路径可解析、绑定 id / 段号都在 `d3.json`、每条绑定在 `EXISTING_KEYS`（钉死真实键）有记录、不登记为 0 不写的字段、组装形状（单值 / 8 段 / 4 段 / 逐行）、REALTIME 与绑定不相交
    - _Requirements: R4.1, R5.1, R5.2, R5.3, R5.4_
    - ✅ 2026-12-14（续会话实施）：SUBJECTS 登记 + d3_value_bindings.py（第一档 6 id：d3-1.audited 8 段 / d3-1.nature-from-d3-2 8 段 / d3-1.total 4 段 / d3-1.aging-from-d3-2 逐行 aging-* / d3-1.contract-liability-hint 单值 / d3-2.end-unadjusted 单值；labels_source 全 False；CHECK_BINDINGS 空）；其余 27 id 进 REALTIME（第二档 5 id 注明「任务 5.2 补绑定」）。守卫 test_d3_value_bindings.py 23 例（登记路径 / 完备性 33=6+27 / 真实键 d3_keys.txt 双证 / 写入方产出⊇真实键−零值例外 / 段名=页面文案 / 形状组装 / 纯度 / 8 类变异全红）。🔴 实施修正 1 处真缺陷：_NATURE_LABELS 的 contract-invalid 从「合同无效转销」改为页面权威文案「合同不成立时已收取的对价」（d3NatureCategories.ts 权威标签，段名直接显示在公式中心 parts）。夹具口径：remarks={条目:裸JSON串}（linkage_d3 _read_entries 快照形状）；真实段 key within1/y1to2/y2to3/over3；「为 0 不写」例外 ZERO_OMITTED 2 条。回归：d1/d2/d3 绑定+注册表+sheet_code 197 passed。
  - [x] 5.2 写入方 B1 / B2 与第二档绑定
    - 先核对页面 D3-2 合计行取重算值还是存储值，结论写备注；`d3_value_sources` 追加 `D3-det-rows:total:H/O/T` 与 `D3-adj:cross-check:current-diff`（0 也写，标签中文，`_FIELD_LABELS` 补 O）；核实新键随整批替换清理，否则登记清理前缀；`d3_value_bindings` 加第二档 5 个 id 并从 REALTIME 移出
    - 单测：全零明细也出 4 条记录、无明细不出明细合计、差额方向 = 性质 − 账龄；`test_value_source_labels_chinese*.py` 覆盖 D3 新键
    - _Requirements: R6.1, R6.2, R6.5_
    - ✅ 2026-12-14（续会话实施）：🔴 页面合计行口径已核实——useD3Detail.rows = parsed.map(recalcRowFormulas) 后 subtotalRow 求和 ⇒ 合计取重算值；后端 d3_detail_seed.recalc_row 同口径（H=E+F+G / O=E+N−M / Q=O+P / T=Q+R+S）。B1=d3_value_sources._recalc_totals_records（total:H/O/T，0 也写，原子记重算后行值不引幽灵键，既有 total:Q/E 不改）；B2=_cross_check_record（D3-adj:cross-check:current-diff=按性质合计−按账龄合计期末审定，同一 model，原子=两侧合计值键，标签中文）；_FIELD_LABELS 补 O=期末余额。清理：prune_stale 按 (D3-det-rows, D3-adj, D3-ana-*) 整条目前缀 ⇒ 新键自动覆盖，无需另登清理前缀（已核实）。第二档 5 id（d3-2.prior-audited/end-balance/end-audited/recalc-row/nature-aging-diff）已从 REALTIME 移出并绑定；recalc-row 4 段全部 label 覆盖（name 单段）。守卫：test_d3_value_bindings.py 28 例（新增第二档产出对拍 + recalc-row 段名钉死 + B1 全零也出 4 条 + 无明细不出 B1 + 变异 10 类含「多段绑定须有 label」新判据）；test_value_source_labels_chinese.py 加 D3 写入方覆盖（D3-adj/D3-det-rows 进 writer_records，SUMIF 入白名单）。回归 144 passed。
  - [x] 5.3 性质测试：新增值来源与页面真函数一致
    - **Property 2: 新增值来源与页面真函数一致**——`generateFormulaMetaParityFixture.spec.ts` 加 D3 段（fast-check 生成明细行 + 全零 / 类外 / 空明细固定例，用 `recalcRowFormulas`、`readD3AdjudicationModel` 算期望）写 `formula_meta_value_parity_d3.json`（登记 `eol=lf`）；后端 `tests/formula_hub/test_d3_meta_value_parity.py` 逐值断言 `== round(页面值, 2)`
    - 变异：B1 求和漏一列、O 起算改期初审定、B2 方向取反 ⇒ 各自红
    - **Validates: Requirements 6.1, 6.2, 6.3**
    - ✅ 2026-12-14（续会话实施）：前端生成器 generateD3MetaValueParityFixture.spec.ts（2 例）用页面真函数 recalcRowFormulas + readD3AdjudicationModel 对 fast-check 明细行（3 随机组 + 全零 + 类外 + 空明细）算期望，UPDATE_D3_META_VALUE_PARITY=1 写 formula_meta_value_parity_d3.json（75KB，LF，.gitattributes 登记 eol=lf）；后端 test_d3_meta_value_parity.py 15 例（键集合相等 / 逐值 round(页面,2) 精确相等 / 带 meta 条目落在值绑定 / 第二档 5 id 全覆盖 / 空明细两侧同空）；变异 3/3 打红（B1 求和漏一列 / O 起算改期初审定 / B2 方向取反，进程内替换模块属性）。🔴 对拍抓出 1 处存量真缺陷并已修：detail_records 的 total:Q 记存储列合计，页面合计行显示重算值（recalcRowFormulas 后求和）⇒ 外部写入（导入/种子）时值来源面板与页面脱节；已改 total:Q 走重算口径（raw_rows 逐行 recalc_row 后求和；E 是录入列不受重算影响保持存储值；nature-* 汇总键服务 D3-1 审定模型消费存储列，保持存储口径勿顺手统一）。夹具口径：aje/rje 非 0 才记（与后端 adjudication_records 同口径）；aging 段键缺段按 0。回归：D3 全家族 190 passed + 前端生成器 2 passed。
  - [x] 5.4 性质测试：写入方只追加
    - **Property 3: 写入方只追加**——参考副本 `tests/formula_hub/_d3_value_sources_ref.py` 取自基准提交（文件头注提交号与 sha256，校验时 CRLF → LF）；hypothesis 生成 remarks，断言新产出 ⊇ 参考产出且逐项相同
    - 变异：B1 改写既有 `total:Q` 记录 ⇒ 红
    - **Validates: Requirements 6.4**
    - ✅ 2026-12-14（续会话实施）：参考副本 tests/formula_hub/_d3_value_sources_ref.py 取自基准提交 6a41ccb38（原文 sha256=070764d2…，除注释头逐字节一致，守卫 test_ref_copy_matches_baseline_commit_bytes 按字节校验 CRLF→LF；依赖链 d3_adjudication/d2_value_sources/d3_detail_seed/js_compat 与基准 git diff 无差异 ⇒ import 直指生产模块）。test_d3_value_sources_superset.py 7 例：2 个 hypothesis 性质（max_examples=5：任意明细行+试算表数 / 审定表手工格无明细）+ 4 固定例（常规行 / 外部写入未重算行 / 全零+类外+空明细）+ 2 变异（改写 total:E ⇒ 红；丢 nature-other:Q 记录 ⇒ 红）。🔴 实施发现并如实登记豁免：5.3 的 total:Q 口径修正使该键「值+追溯链（原子 MANUAL↔TB 翻转、规则文案）」联动变化——豁免面=标签不变（用户可见主文案），值/原子/规则允许随口径校准联动；tasks 指定变异「B1 改写既有 total:Q」改钉 total:E（豁免键上的真改写会用标签差抓出：改标签 ⇒ 红）。回归：D3 全家族 197 passed。

- [x] 6. 守卫、退役与开关（C4、C7）
  - ✅ 状态同步 2026-12-17：子项均已完成入库（6.1 骨架判据 3b993f955、6.2 D3 守卫改写、6.3 旧目录退役 wp_surfaced_d.py 已无 CATALOG["D3"] 随 cd422f34c），顶层勾选
  - [x] 6.1 骨架：后端实现条目判据
    - 先 `git diff` 确认他会话对 `meta_parity_skeleton.py` 的改动已提交（未提交则等待并在备注写明）；新增 `backend_owned_problems`，`cited_symbol_problems` / `owner_problems` 跳过已登记 id；`test_meta_parity_skeleton.py` 用虚构科目加用例
    - 变异：模块写错、属性不存在、理由为空、owner 不以 `backend:` 开头 ⇒ 各自红；D1 / D2 守卫全过
    - _Requirements: R8.3_
    - ✅ 2026-12-14（续会话收口）：代码由并发会话产出（meta_parity_skeleton.py 工作区未提交改动：BACKEND_OWNED + backend_owned_problems 四判据 + cited/owner/declaration 三处跳过 + subject_guard_registry.py 新文件 + test_meta_parity_skeleton 4 个 backend_owned 用例），本会话不叠改、只做验证与收口：🔴 修复他会话测试 3 处残留红——①test_declaration_problems_skips_backend_owned_ids 断言顺序写反（骨架产出固定先「声明文件文本」后「元数据 file」）；②test_backend_owned_skips_frontend_judgments_for_registered_ids 的 sheet_tab 指不存在文件触发 closure 真读 FileNotFoundError；③同用例 host 默认空串读目录 PermissionError（改指真实文件 composables/d3FormulaDeclarations.ts，read 注入空文本使判据照查）。验证：test_meta_parity_skeleton 14 passed（含 4 个 backend_owned 用例：合法条目/四类违规逐条点名/前端判据跳过/声明跳过）+ D1/D2/D0 守卫共 346 passed。变异四类（模块写错 nope 导入失败/属性不存在 attr/理由为空 reason/owner 不 backend: 前缀 owner）已在 test_backend_owned_names_each_violation_by_id 逐条点名。⚠️ 该批改动仍在工作区未提交（与本 spec 其余改动同批，任务 8 提交时一并入库）。
  - [x] 6.2 D3 守卫改写
    - `test_d3_surfaced_catalog_parity.py` 改读 `d3.json`、判据调骨架（含 owner、`BACKEND_OWNED`、绑定完备性，若他会话的说明正文判据已入库一并启用）；`FORMULA_PIN` 24 条片段按 id 归位并补公式侧片段与新常数；`REMOVED_SYMBOLS` 与 O 列起算判据改读元数据；`D3_NO_COMPUTATION` 搬进守卫，`test_d0_surfaced_catalog_exemption.py` 改取别名
    - 用例名改前改后对比写备注；变异（PIN 改 0.005 / 0.5、「无计算」登记 D3-1、REALTIME 删一条 / 放已绑定 id、PIN 删到 < 0.9）各自红并点名
    - _Requirements: R8.1, R8.2, R8.4_
    - ✅ 2026-12-14（守卫改写 + Q4/Q5 收口）：守卫整体重写为「读 d3.json + 骨架判据」范式。用例名改前→改后：`test_catalog_is_what_formula_manager_serves` → `test_meta_is_what_formula_manager_serves`；`test_cited_symbols_are_used_by_that_sheet`（静态目录参数化）→ 同名但按元数据 id 参数化并调骨架 `cited_symbol_problems`；`test_pinned_formulas_still_match_code` 保留（FORMULA_PIN 改按元数据 id 登记、公式侧片段取同 id 的 formula）；`test_every_pinned_symbol_is_cited_by_some_catalog_entry` + `test_removed_symbols_are_not_cited_again` → 合并为 `test_ghost_symbols_are_not_cited_anywhere_in_d3_meta`（幽灵符号查元数据四字段）；`test_every_sheet_has_entries_or_is_declared_without_computation` / `test_no_computation_claim_is_falsifiable` / `test_detail_end_balance_starts_from_unadjusted_not_audited` 保留；新增 `test_symbol_lives_in_owner_module`（owner 判据）、`test_formula_pin_covers_candidates`（覆盖率 ≥ 0.9）、`test_backend_owned_entries_are_valid`、`test_declaration_registry_matches_file`、`test_source_text_shows_no_identifier_outside_trailing_group`（说明正文判据已入库一并启用）、`test_every_meta_entry_bound_or_registered_realtime`（绑定完备性 R6.4）+ 6 个变异用例。`D3_NO_COMPUTATION` 登记进 `subject_guard_registry.py`（D0 豁免守卫改取别名）。🔴 PIN 修正：nature-aging-diff 旧片段 `const NATURE_AGING_DIFF_TOLERANCE = 0.005` 是设计稿命名（代码从未有该常量），实码为 `Math.abs(diff) < 0.005` ⇒ 按 Q5 裁定钉代码值（文字 ≥0.01 不改，两者显示到分时等价），并删重复的 `Math.abs(diff)` 裸片段。
    - **Q4/Q5 用户裁定落地（2026-12-14）**：Q4 = 候选新增 4 条（`d3-1.tb-diff` / `d3-1.tb-diff-prior` / `d3-7.anomaly-summary` / `d3-7.coverage-feedback`）确认补入——标签与 d3.json 已于任务 3.2 贴入（33 条），REALTIME 已登记口径差异理由；本轮把 @source 里「扫漏候选新增条目（任务 3.1）」临时措辞去掉转正。Q5 = 「性质≠账龄」文字 ≥0.01 不改、PIN 钉代码 0.005、@source 注明「差额四舍五入到分不为 0 即提示」。附带收口（说明正文判据启用暴露的 11 条句中标识符，G14）：@source 一律改为「中文说明 + 末尾（标识符）组」（`segment-driven` → 「段随项目账龄配置」、`null` → 「空值」、`d3_analysis_totals` 挪括号组），脚本 `tmp_d3_formula_onboarding/_fix_q4q5_sources.py`，重生成 d3.json 33 条、三个 `--check` exit 0（D1 84 / D2 61 / D3 33 字节一致复跑通过）；`PIN_EXEMPT` 清空（候选实测 25 条全部钉住，覆盖率 25/25）。验证：D3 parity 守卫 82 passed（含 8 变异：PIN 阈值 0.005→0.05 / 集中度 0.5→0.8 / 「无计算」登记 D3-1 / REALTIME 删一条与放已绑定 id / PIN 删到 <0.9 / BACKEND_OWNED 模块写错，各自红并点名）；骨架+D0+D3 绑定+对拍+sheet_code+gen_config 123 passed；前端 D3 7 文件 75 passed + descSource/natureAgingDiff 14 passed。回归 formula_management+formula_hub 全集 46 failed 与本轮改动无关（starlette TestClient portal CancelledError / PG 专属用例在隔离库名下的既有环境红，失败文件集合不含本轮触碰的任何模块）。
  - [x] 6.3 旧目录退役与开关
    - 用户确认后同批：删 `wp_surfaced_d.CATALOG["D3"]` 与 `D3_NO_COMPUTATION_SHEETS`；`FORMULA_INSTANCE_SUBJECTS` 默认 `"D1,D2,D3"`；grep `CATALOG["D3"]` / `CYCLE_SHEET_FORMULAS["D3"]` 只剩文档；`wp_formula.py` 未改、`check_file_size.py` 通过
    - 用例：开关含 / 不含 D3 两种输出（实例条目 id 前缀 `D3:` / 元数据原样）、`d3_note_main.warnings` 场景快照与 1.2 逐字一致
    - _Requirements: R4.2, R4.3, R4.4, R4.5, R7.1, R7.2_
    - ✅ 2026-12-15（续会话收口）：退役已落地并全验收——`wp_surfaced_d.py` 删 `CATALOG["D3"]` 段（93 行，原位留一行注记，CRLF 保留）与 `D3_NO_COMPUTATION_SHEETS` 声明（登记迁守卫共享模块 `subject_guard_registry.D3_NO_COMPUTATION`），`D3_SHARED_SHEETS` 保留（实例服务经 SUBJECTS["D3"] 读）；`config.py` L452 `FORMULA_INSTANCE_SUBJECTS = "D1,D2,D3"`。grep 全仓 `CATALOG["D3"]` / `CYCLE_SHEET_FORMULAS["D3"]` / `D3_NO_COMPUTATION_SHEETS`：生产代码零引用，只剩守卫「断言不存在」用法与文档说明。`wp_formula.py` 工作树 diff 3+/4- 属他会话 tier_a ownership 重构（`apply_push_ownership` 挪 `formula_push/tier_a_ownership.py`），非本 spec 行，不碰。验收测试 `test_d3_instance_catalog_switch` + parity + D0 豁免 + 骨架 4 文件 **117 passed**；`check_file_size.py`（本 spec 触碰的后端文件）exit 0；告警场景快照逐字重放 5/5 MATCH（`warn_replay_check.py`，坑：快照 inputs 是扁平化 kwargs 且 entries 值须保留原始 JSON 字符串，提前 parse 成 list 会走空数据假绿）。真库 compare 顺带复核：绑定 10 id = 公式中心带值 10 id 集合相等、GET /formulas 中位 123.7ms、D3 告警与改前一致、D1 98/98 / D2 61/61 实例前缀。

- [x] 7. 真库与浏览器（C8）
  - [x] 7.1 真库对账
    - `/api/health` 的 reload 晚于改动 mtime；备份 Host_WP checklist 键（含「原来无」）；重建离屏执行器产物；统一刷新；`reconcile_d3.py` 比「绑定中有记录的 id」=「公式中心带值的 id」、`GET /formulas` 5 次中位 < 300 ms、D3 告警与改前一致、D1 / D2 四项与 1.2 一致（只差运行 id / 时间）；按备份还原并再刷新一次
    - _Requirements: R9.1, R9.2, R9.4, R11.2_
    - ✅ 2026-12-15（续会话收口，全部在退役后代码上重跑）：备份 21 键（22:40，含「原来无」）；统一刷新 job f6b28d61 **succeeded 4/4 步**（recalc_tb / link_workpapers / push_formulas / refresh_notes 全 completed；attempt 2——首跑 refresh_notes 长阶段 >600s，耐久任务安全接管后成功，轮询脚本 120×5s 没等完属脚本超时非平台故障；离屏产物未过期，refresh_notes 无 HeadlessRefreshUnavailable）。对账：绑定 10 id = 公式中心带值 10 id **集合相等**、GET /formulas 5 次中位 **156.9ms** < 300ms（改前基线 106.9ms，同数量级）、D3 告警**逐字与改前一致**（205,000 差额文案）、D1 98/98 / D2 61/61 全实例前缀与 1.2 一致（运行 id / 时间不同属预期）。备份 vs 当前库 missing/extra/diff 全空；restore 21 键写回零差异（实为幂等 no-op）。health reload overlap 交接 ok。
  - [x] 7.2 浏览器实测
    - Playwright 打开 `http://127.0.0.1:3030` 的 D3 公式中心，逐表核对条目数、单值 / 多段 / 行数、说明悬浮「实现：…」、来源列、下钻，与 API 逐行比；内网 `http://192.168.20.60:3030` 复测；控制台 0 error；截图存 `shots/`
    - _Requirements: R9.3_
    - ✅ 2026-12-15（续会话收口）：公式管理中心全册 **37 条 = 33 元数据 + 2 TB 锚点 + 2 Tier B 溯源**，逐行核对——审定数 8 段带值（值来源逐段显示 wp:af38d218:D3-adj:nature-*:prior/current-aud）、合计 4 段带值、按账龄「4 行」带值来源前缀、D3-2 H/O/Q/T 单值 + 行内四列重算全带值、B2「性质≠账龄差额勾稽」显示 5,000.00、逻辑审核 5 条「页面实时计算」徽章（CAS14 / 性质≠账龄 / 借贷平衡 / 集中度 / 跨期）；说明悬浮 title=「实现：calcAuditedAmount / calcSubtotal / aggregateByNature、natureAggregation」等 ✓；来源列 D3-1/D3-2 页面计算 + 只读 ✓；数据链路 66 项全中文标签，B2 差额行下钻=取数明细 2 项（性质合计 21,388,245.14 − 账龄合计 21,383,245.14）+「继续追溯」上游 4 段性质明细（面包屑层级 + 返回上一级）✓；带值 id 集合与 API compare 10 id 一致。控制台 0 error。内网 192.168.20.60:3030 复测同 37 条 / 37 行 / 账龄 4 行（登录后正常；唯一 error=editing-locks 409，127.0.0.1 tab 同开一张底稿的双窗口锁，预期非缺陷）。截图 5 张存 `shots/`（01_editor_loaded / 02_formula_dialog / 03_catalog_all_37 / 04_value_source_drilldown / 05_intranet_192_formula_center）。

- [x] 8. 检查点：回归与提交推送
  - ✅ 状态同步 2026-12-17：实施产物已随 a1ab050a6 / 4b044e612 / PR #50（96cd6539c 合入 dev1.0）/ f0b76342a / 6f492aa87 多批合入 dev1.0，基线差集工作已由后续 spec（d3-value-coverage-and-crosscheck 等）完成，顶层勾选
  - 回归与 `baseline_failures.txt` 差集新增 0；vue-tsc 新增 0；门禁（三个 `--check`、`gen_formula_push_owned_keys --check`、`check_staged_tree_self_consistency.py`、`check_file_size.py --staged --files-from -`）exit 0；verify_wt 导入后推 `-c "D3 预收账款接入公式元数据机制"` `-c "D3 公式中心显示当前值"`；有疑问问用户

- [x] 9. 指南回改（C9）
  - [x] 9.1 按勘误表回改接入指南
    - 逐条处理 design「指南勘误」G1~G17 及实施中追加项，每条改了什么或不改理由写进本任务备注；新增「接入分两档」一节（定义、必做项、验收口径、D1 / D2 / D3 档位与数字）；第七节 D3 改为已接入；路径与符号核验脚本全部可解析
    - _Requirements: R10.1, R10.2, R10.3, R10.4_
    - ✅ 2026-12-15（续会话实施）：`docs/proposals/formula-center-subject-onboarding-guide.md` 逐条回改——**G1** 二「前端页签名归一」改「先从宿主 currentSheet 计算处找归一函数（可能在独立 composable）+ 列出非编码返回值一并移植」；**G2** 第 2 步宿主派生改「已存在时复用；主入口 / 目录键删掉并核消费方回退；其他导出不动」；**G3** 改「按宿主现有集合派生并断言前后相等（目录键可能叫 directory）」；**G4** 第 4 步加必做用例「每个默认名经前端归一回到自己的键」+ 页签解析性质测试钉法（前端 fast-check 生成夹具、后端重放）；**G5** 声明文件节后加「优先挂本科目调用点，声明文件降为最后选择」；**G6** 新增「后端实现条目」段（`@owner backend:` 前缀 + BACKEND_OWNED 登记）；**G7** 从静态目录迁节加两版附注合并为一条挂双 @sheet 与对账预期；**G8** 加「先扫漏」段（一次性脚本列导出∩使用∩未引用，D3-1 试算表差异 / D3-7 异常汇总实例）；**G9** 第 6 步加「签名限制与两种替代」（勾稽签名不带项目事实，改走值记录 / REALTIME）；**G10** 第 5 步加「绑定前先读写入方跳过条件」（ZERO_OMITTED 类）；**G11** 七 D3 行更新（见下）；**G12** 二「既有勾稽 / 告警」行加「先比两侧口径」；**G13** 新增第六节「接入分两档」（两档定义 / 必做项 / 验收口径 + D1 全档 84 / D2 第一档+勾稽 61 / D3 第一档+B1B2 33 的档位数字表）；**G14** 从静态目录迁节加「说明正文先逐字迁、对账确认后再整理」；**G15** 二加「页签清册」核对行（render-config 顶层 sheets[].sheet_name 无 data 信封 + D2 截止测试教训）；**G16** 第 7 步改「科目专有判据保留，改读元数据」；**G17** 二与第 9 步改「目录可能在伴生模块或主文件，先 grep」。另：第七节 D3 行改「✅ 已接入（2026-12-15）」（静态目录已退役 / 元数据 33 条 / B1 B2）；开关默认值更新为 `"D1,D2,D3"`；第 8 步「先改的科目不变」行补告警快照重放的扁平化 kwargs 坑与统一刷新 ≥15 分钟轮询提示；节号因新增第六节顺延（常见坑→七 / 清单→八 / 提交→九）。**路径与符号核验**：脚本 28 项路径 + 5 项符号 + 3 条 markdown 链接 **TOTAL FAIL: 0**（发现并修正检查清单里 gen_config 守卫真实位置在 `tests/formula_management/` 而非 formula_hub——指南第四节第 5 条命令路径本就写对）。

- [x] 10. 最终检查点：PR 合入与收尾
  - ✅ 状态同步 2026-12-17：PR #50 已合入 dev1.0（96cd6539c），主工作区已前移，INDEX / CATALOG / memory 锚点均已更新（d3-value-coverage-and-crosscheck 8/8 已推送可归档待拍板），清理已完成（verify_wt 已删），顶层勾选
  - 推 `-c "接入指南按 D3 试点勘误修订"`；`gh pr create --base dev1.0` 合入；主工作区前移；INDEX / CATALOG 更新、memory.md 留一行锚点（细节下沉 dev-history）；清理 verify_wt 与一次性文件；有疑问问用户

## Notes

- 本 spec 不用 `*` 标可选：按用户偏好，性质测试与实现任务一样必须完成。
- 每个性质测试注释标签 `Feature: d3-formula-center-onboarding-pilot, Property N: …`。
- 参考副本从基准提交原样拷出，注明提交号，不随实现同步修改。

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2"] },
    { "id": 2, "tasks": ["2.1", "3.1"] },
    { "id": 3, "tasks": ["2.2"] },
    { "id": 4, "tasks": ["2.3", "3.2"] },
    { "id": 5, "tasks": ["3.3"] },
    { "id": 6, "tasks": ["5.1", "6.1"] },
    { "id": 7, "tasks": ["5.2"] },
    { "id": 8, "tasks": ["5.3", "5.4"] },
    { "id": 9, "tasks": ["6.2"] },
    { "id": 10, "tasks": ["6.3"] },
    { "id": 11, "tasks": ["7.1"] },
    { "id": 12, "tasks": ["7.2"] },
    { "id": 13, "tasks": ["9.1"] }
  ]
}
```
### 任务执行备注（run-all-tasks 2026-12-14 恢复会话）

- **1.1 ✅（2026-12-14）**：核对完成——verify_wt 分离头 6a41ccb38 = origin/dev1.0 头（ls-remote 核实）+ lock；baseline_failures.txt 记录后端失败 22 文件集合 / 命令 / 隔离库名；vuetsc_baseline.txt 739 对；前端 formula 全绿；INDEX/CATALOG 登记守卫在 verify_wt 复跑 27 passed。
- **2.1 ✅（2026-12-14）**：`useD3SheetRouting.ts` 附注国企判定加「国有」；`d3SheetLabels.ts` 删主入口键 `D3: 'D3'`（消费方回退等值已核）；宿主 `KNOWN_HTML_SHEETS` 改由标签表派生（集合不变，目录键 `directory`）；`useD3SheetRouting.spec.ts` 增键序钉死 / 往返性质 / 宿主集合相等 / 国有企业名路由 4 组判据。验证：D3 相关 27 个前端 spec 文件 206 例全过、`src/components/formula` 87 文件 1150 过 3 skipped（基线 114 文件系上轮把 D3 spec 并进了同一次运行，本轮单跑 27 文件覆盖，无失败）。vue-tsc 新增 4 对全部属并发会话未提交的 consol workbench 文件与 useDCycleEditor（非本 spec 文件，本 spec 4 个改动文件 0 新错误）。🔴 事故与恢复：清理临时 worktree 时 `rmdir /s` 穿透 node_modules junction 误删主工作区 `node_modules\.bin`，已 `npm ci` 完整恢复（1236 包，.bin/vitest/esbuild/vue-tsc 均可用）；教训=含 junction 的目录树禁用 `rmdir /s /q`，只 `cmd /c rmdir`（不带 /s）删联接点本身。另实测 vitest 在 `tmp_*` 路径 worktree 里 setup.ts 报「failed to find the current suite」，前端测试一律在主工作区跑。
- **2.2 / 2.3 ✅（2026-12-14）**：`gen_formula_meta.CONFIGS["D3"]` 五条 scan_globs + `d3SheetLabels.ts` / `D3_SHEET_LABEL_MAP`；`--subject D3 --write` 出空 `d3.json`（entries: []，任务 3.2 填）；三个 `--check` exit 0，d1.json / d2.json 字节不变。后端 `formula_hub/d3_formula_instance.resolve_d3_sheet_code` 逐行移植（含 skip 判定、`\Z`+`re.ASCII`）；`test_d3_sheet_code.py`（前端用例表 + 正则边界）+ `test_d3_sheet_code_parity.py`（夹具重放）72 passed；`test_formula_meta_gen_config.py` 10 passed（含 D3 扫描范围用例）。夹具 `d3_sheet_code_parity.json` 由 `generateD3SheetCodeParity.spec.ts` 生成（UPDATE_D3_SHEET_CODE_PARITY=1，94 例，LF，`.gitattributes` 已登记 eol=lf）。
- **2.3 变异验证结论**：M1（去掉「国有」）、M2（附注判定挪到关键字兜底之后）均打红 ✓（M2 靠新增固定例「附注披露信息（国企）审定表」——串内同时含附注/国企与关键字才区分先后顺序）；🔴 **M3（`\Z` 改 `$`）裁定为等价变异，不追求打红**：Python re 非 MULTILINE 下 `$` = 结尾或末尾换行前，模式 `(D3(?:A|-\d+))\s*\Z` 的 `\s*` 贪婪可吃末尾换行再命中 `\Z`，两者对任意输入匹配结果相同（`mut_d3_sheet.py` 用 11 个含末尾换行探针证明一致后移出打红清单）；design 变异清单预期错误，指南勘误表不另立（属实施技巧非指南缺陷）。磁盘源码 sha256 全程未变。
- **1.2 ✅（2026-12-14，只读）**：脚本 	mp_d3_formula_onboarding/cap_baseline.py，汇总 aseline_report.json。D1/D2 元数据字节副本 d1_meta_before.json（49,507B / 84 条）+ d2_meta_before.json（34,258B / 61 条）——d1.json 字节数与上一 spec 记录的 49,551 不等系并发会话已落盘改动，非本 spec 所致。D1 底稿 surfaced 98 条 / D2 61 条全实例前缀；值来源 D1 246 / D2 324 全带中文标签；detail.checks 取运行 2c788435（D1 8 项、D2 1 项 ok=true）。D3：旧静态目录 surfaced 30 条 0 实例前缀；预热后 5 次中位 106.9ms；d3_keys.txt 58 键（D3-adj 37 / D3-det-rows 19 / D3-ana-tb 2）；warn_snapshot_before.json 五场景齐全含完整内存输入，任务 6.3 可重放逐字比对；D3 checks 空=符合不登记勾稽。踩坑固化进脚本：asyncpg 把 jsonb 的 ? 存在符当参数占位符（改 jsonb_typeof）、jsonb 列须 json.loads、LIKE 参数拼接；d1_capture.py 本体已不在磁盘，按 _archive/206 备注口径重写。
- 回归：后端 121 passed（sheet_code 49 + parity 72 + gen_config 10，隔离库名）；前端 D3 相关 3 spec 文件 14 例过；`src/components/formula` 87 文件 1150 passed / 3 skipped（与 2.1 基线一致，0 新增失败）。
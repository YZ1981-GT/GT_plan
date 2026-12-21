# I 循环公式管理第二档收口 — 设计

> 前置阅读：`requirements.md`、体检 `tmp_i_formula_review/FINDINGS.md`、波次 1 输入 `tmp_i_formula_review/KEYS_BASE.md`。
> 样板谱系：勾稽 = `d5_extra_checks` / `d6_extra_checks` / `d7_extra_checks` / `e1_extra_checks`（单伴生多条目）；门禁 = `_d1_checks` / `_d4_checks` / `_e1_checks` + mixin（E1 是最新薄方法先例）；守卫 = `subject_guard_suite` / `meta_parity_skeleton`。

## §1 总体结构

```
backend/app/services/formula_hub/
  i{c}_value_bindings.py      # 已存在 ×6：BINDINGS/CHECK_BINDINGS/REALTIME 三表（本 spec 增删条目）
  i{c}_formula_instance.py    # 已存在 ×6：页签解析（不动）
  i_extra_checks.py           # 新建：单模块管六科勾稽（check_i1~i6，导出 EXTRA_CHECKS_BY_SUBJECT 映射）
backend/app/services/consistency_gate/
  _i_checks.py                # 新建：load_i_gate_inputs + build_i_check（照 _d4_checks / _e1_checks）
  _i_gate_mixin.py            # 新建：从 _impl 借方法（照 _d1_gate_mixin / E1 的 mixin 形态）
  _impl.py                    # 只加 @_guarded 薄方法 + run_all_checks 一行 + 旧 VR-I 裁决（波次最后）
  _branches.py                # 加 i_cycle_reconciliation.{1.missing,2.exception} 型分支
backend/app/services/formula_hub/formula_subjects.py   # SUBJECTS["I{c}"] 加 check_producer（混合 hunk 挑）
backend/scripts/gen/gen_formula_meta.py                # CONFIGS 补 I1~I6（与 H 撞车文件，错峰/hunk）
backend/tests/formula_management/
  test_i{1..6}_surfaced_catalog_parity.py   # 六守卫接 standard_suite
  subject_guard_registry.py                 # 补 I*_NO_COMPUTATION（与 G/H 撞车文件，hunk 挑）
backend/tests/formula_hub/
  test_i_extra_checks.py      # 新建：勾稽逐条测试 + 三态 + 变异反证
backend/tests/fixtures/value_source_keys/i{c}.txt      # 现扫刷新（或维持空 + 备注）
```

## §2 R1 值来源设计（收窄版）

### 2.1 为什么不做行清单记录器（已裁决，防实施会话重新论证）

| 证据 | 结论 |
|------|------|
| `I2-1-rows` / `I3-adj-rows` / `I4-adj-rows` / `I5-adj-rows` / `I6-1-rows` 真库 **0 行**（ALL_I_ROWS.txt 全库正则扫描） | 行清单写入路径从未被任何项目触发 ⇒ 记录器恒空跑 |
| `I1-adj-cost/amort/impair-rows` 仅 1 项目（64a7549f），11 行仅 1 行非零 | I1 三区块基本空，且 I1 已有 `wp_table_linkage` 登记路径 |
| `I1-2-rows`（I1 linkage 的明细源）全库 0 行 | I1 路径 A 缺源数据不缺登记，本 spec 不动 |
| H7 先例：extract `Unavailable` 整科不做；H 波次 2.2 路径 B 记录器真库产出 0 键「属预期」 | 前端不落库 ⇒ 后端记录器是假工程 |

### 2.2 锚点标量绑定（R1 主体）

- 候选键与形态（真库实测）：
  - `I1-1-tb-cost` / `I1-1-tb-amort` / `I1-1-tb-impair`：remark 形如 `"4900426.62"`（**纯数值字符串**）✓ 8 项目
  - `I1-1-audited-net` / `I1-1-audited-receivable`：同型 ✓ 4 项目
  - `I2-1-tb-amount` / `I3-1-tb-amount` / `I4-1-tb-amount` / `I5-1-tb-amount` / `I6-1-tb-amount`：同型 ✓ 3~8 项目
  - `I6-adj-audited-total` / `I6-adj-capitalized-i2` / `I6-adj-expected-total`：1 项目，形态波次 2.1 现核
- 绑定登记形态（照 H1 现有三条）：`Binding(meta_id, item, key, field, label=…, labels_source=False)`；标量键用**精确键**（非前缀通配）。
- meta_id ↔ 键映射（波次 2.1 逐条核对后定稿）：`i1-1.tb-check-1701→I1-1-tb-cost`、`i1-1.tb-check-1702→I1-1-tb-amort`、`i1-1.tb-check-1703→I1-1-tb-impair`（取数类条目）；`i2-1.tb-check→I2-1-tb-amount`、`i3-1.tb-check→I3-1-tb-amount`、`i4-1.tb-check→I4-1-tb-amount`、`i5-1` 无 tb-check 条目（16 条里无，波次 1.2 核对）、`i6-1.tb-check→I6-1-tb-amount`。审定合计类（`i1-1.audited-amount` 等）是**计算**类条目、前端公式现算，锚点键是推送写的派生值——**binding 登记的是「值来源键」**，若元数据条目语义 =「页面现算」则绑它会让公式中心显示推送值而非页面算式，口径要逐条核对（宁缺勿造：拿不准就留 REALTIME）。
- REALTIME 删除与守卫联动：每登记一条 BINDINGS，同批从 REALTIME 删该 id（`binding_completeness_problems` 会报重叠）；I 系守卫未接 suite 前手动跑 `test_i{c}_surfaced_catalog_parity` 三用例确认。

### 2.3 I5 无标准科目（`has_account=False`）

`balance_adj.SPECS["I5"]` 声明 `no_account_reason="其他非流动资产没有标准科目…"` ⇒ I5 的「审定↔TB」勾稽与 TB 类绑定缺 TB 侧，**默认不建**；若波次 1.2 用 `codes_for_cycle_slot("I5", …)` 核出报表行码可用再翻案（翻案须写进 CHECKS_FINAL.md 附理由）。

## §3 R2 勾稽伴生设计（i_extra_checks.py 单模块）

### 3.1 候选清单（波次 1.2 逐条读前端钉死后定稿进 CHECKS_FINAL.md）

| # | 科目 | 勾稽 | 左侧 | 右侧 | 现状行为 | 初判 |
|---|------|------|------|------|---------|------|
| 1 | I1 | 审定原值↔TB1701 | `I1-adj-cost-rows` 行 audited 合计（推送 I1.audited_total.receivable 同款 `_blocks` 合计） | code_note_rows 1701 期末 | 左侧 0 行 ⇒ 三态不产出 | 建（语义成立） |
| 2 | I1 | 审定摊销↔TB1702 | `I1-adj-amort-rows` | 同型 | 同上 | 建 |
| 3 | I1 | 审定减值↔TB1703 | `I1-adj-impair-rows` | 同型 | 同上 | 建 |
| 4 | I1 | 试算表核对（比对条目 `i1-1.difference-rows`） | TB 值读侧二选一：responses 锚点 `I1-1-tb-cost/amort/impair`（推送已落 8 项目）或 code_note_rows 1701/1702/1703 | 审定行合计 / `I1-1-audited-*` derived | 两侧都有（8 项目） | 建（真库立即有产出） |
| 5 | I2 | 审定↔TB1704 | `I2-1-rows` endAudited 合计 / `I2-1-tb-amount` | 1704 | 锚点侧有数据 | 建 |
| 6 | I3 | 审定↔TB1711 | `I3-adj-rows`（含 legacy 候选键）/ `I3-1-tb-amount` | 1711 | 锚点侧有 | 建 |
| 7 | I4 | 审定↔TB1801 | `I4-adj-rows` / `I4-1-tb-amount` | 1801 | 锚点侧有 | 建 |
| 8 | I5 | 审定↔TB | 无标准科目 | — | — | 默认不建（§2.3） |
| 9 | I6 | 审定↔TB6604（比对条目 `i6-1.tb-difference`） | `I6-adj-audited-total` / `I6-1-tb-amount` / code_note_rows 6604 本期发生额 | 6604 occurrence 口径 | 两侧都有（锚点 8 项目） | 建 |
| 10 | I6 | 费用化+资本化恒等式（VR-I6-01 公式中心承接，比对条目 `i6-1.validate-vri601`） | `I6-adj-audited-total` vs `I6-adj-capitalized-i2` + 费用化 | — | 1 项目 | 建（VR-I6-01 公式中心承接） |
| 11 | 六科 | 借贷平衡 | `I{c}-3-rows` / `I{c}-3-rows` 型 AJE/RJE | — | 0 行 ⇒ 恒不产出 | 波次 1.2 逐科裁决（倾向建，测试钉三态） |

- 产出形态与 D5/D6 同构：`{id, left, right, diff, passed, warn=False, text}`；三态：任一侧缺数 ⇒ 该条不产出（不是 passed=True 假绿）。
- 容差：逐条读前端同位判据钉死（I1 三角勾稽页面容差 0.01、TB 核对类多 0.005——以 CHECKS_FINAL.md 为准，不预设）。
- 🔴 **波次 1.2 重大口径发现（定稿）**：I1/I3/I4/I5 前端 TB 核对比的是「审定合计 vs TB **未审数**列」（差额≈账项调整净额，非恒 0）；I2 比审定数（audited1717 优先，|x|≤0.005 回退 unadjusted+aje+rje）；I6 比本期发生额。后端勾稽照抄前端口径（code_note_rows 取对应列），**不得改成「审定 vs 审定」**。最终 10 条：I1×2（tb_diff 三段 + triangle）/ I2×2（tb_diff + balance）/ I3×1 / I4×2 / I6×3（tb_diff + vri601 + balance）；I5 不建；VR-I6-01 退役、VR-I1-01/I3-01 保留注明（三角恒等式不同型）。
- **六科「试算平衡表数核对」比对条目 id 定位（2026-12-17 复盘实钉，CHECKS_FINAL 直接引用）**：I1=`i1-1.difference-rows` / I2=`i2-1.tb-diff` / I3=`i3-1.tb-diff` / I4=`i4-1.tb-difference` / I5=`i5-1.tb-difference` / I6=`i6-1.tb-difference`（各科取数类 `tb-check` 条目是 TB 值带入，不是核对产出）。

### 3.2 科目码

复用 `formula_push.bindings.balance_adj.SPECS[code].account_codes`（与推送同源，防口径分裂）；I5 例外见 §2.3；I6 是损益类用「本期发生额」列（同 `I6.1_tb_amount` 规则的 `trial_balance_audited_occurrence` context）。模块顶部注释写明出处。

## §4 R3 门禁设计

- `_i_checks.py`：`load_i_gate_inputs(db, project_id, year)` 逐科定位底稿（未删 I{c}）→ 无底稿/裁剪 not_applicable；读 responses 组装 entries + `code_note_rows` tb_rows → `build_i_check` 调 `i_extra_checks` 对应 check 函数。`I_BLOCKING_CHECK_IDS` 初版只放「两侧真库有数据」的条目（如 #4/#9 锚点核对类），其余 warning——真库演练校准后再调（D1 教训）。
- `_impl.py` 薄方法（照 E1 `@_guarded("i_cycle_reconciliation")` 形态 ~25 行）+ `run_all_checks` 挂一行；`_branches.py` 分支 `{check}.{n}.missing` / `{check}.{n}.exception` 命名照 E1 段。
- 旧 VR-I 裁决（R3.3）：三条 VR 读 parsed_data 键（11 键清单见 requirements）与公式中心勾稽重叠度波次 4 核：
  - VR-I6-01（研发总额=费用化+资本化）与候选 #10 同型 ⇒ 若 #10 建则 VR-I6-01 退役（净删 ~28 行）。
  - VR-I1-01（无形资产期末=期初+增加−减少−摊销）是**时点三角恒等式**，候选 #1~#3 是审定↔TB **余额核对**——口径不同型 ⇒ VR-I1-01 保留注明（公式中心勾稽建三角恒等式列第二批，需行清单数据链成熟）。
  - VR-I3-01（商誉期末=期初−减值）同 VR-I1-01 型 ⇒ 保留注明。
- 🔴 行数纪律：`_impl.py` HEAD 2048 行。退役 VR-I6-01（~28 行）− 薄方法（~25 行）≈ 净 0；若为正 ⇒ 抽 `_i_checks` 更多逻辑或报用户，不擅自抬白名单。design 记一行实施后行数实测值。
  - **实施后实测（2026-12-18 波次 4.6）**：HEAD f505b68af 时 `_impl.py` 2093 行（H 收口入库后基线；design 撰写时的 2048 是 H 批入库前，H 批已在同一文件加过 H 段方法壳）→ 本 spec 改后 2131 行（**+38，全为 I 段净增**：run_all_checks 一行 + I hub 主方法 ~35 行 + `_i_cycle_subject_items` 五科分支出口 helper ~73 行 − 旧方法内 VR-I6-01 残余清理数行）。白名单 2219 **不抬**，余量 88 行。净增为正已按 design 要求记录：分支出口以 helper 形态留在 _impl 是 AST 双射守卫的约束（branch_id 字面量只许在 _impl），进一步抽伴生留后续批次。

## §5 R4 守卫与生成器设计

- **六守卫接 suite**：照 D4~D7/F3~F5 `SuiteData` 装配（`roster`=`roster_keys(i{c}FormulaSheets.ts)`、`bindings`、`formula_pin` 现扫、`no_computation` 读 registry、`host_sheet_keys`=`_host_dispatch_keys()` 现值）。I2~I6 先（0 绑定态）、I1 后。I1 接入时若骨架反向断言仍缺（波次 1.3 重查）⇒ 本 spec 补共用判据（全科目同步受益，D4~D7 不受影响——它们键非空但断言是加法不是改法）。
- **registry**：`I{c}_NO_COMPUTATION` 从各守卫 `SHEET_TAB` 减元数据覆盖 sheets 现算（I1 的程序表 `I1A` 在宿主分发键清单里但无元数据 ⇒ 主项；逐科现算不拍脑袋）。🔴 G/H 会话同文件并发，提交 hunk 挑。
- **CONFIGS**：六条 GenConfig，`scan_globs` 照 I 系文件布局（`composables/useI{c}[A-Za-z]*.ts` + `composables/i{c}[A-Za-z]*.ts` + `components/workpaper/i{c}/**/*.ts/.vue` + `GtI{c}*.vue`）；`sheet_labels_file=i{c}FormulaSheets.ts`、`sheet_map_name=I{c}_FORMULA_SHEET_MAP`（I 系已用 FormulaSheets 命名，同 D4 起）。基线先跑 `gen --check --subject I1..I6` 确认生成物与前端一致（生成物是 rollout 批 5 产物，预期绿；若红 = 生成器参数错，修参数不重写生成物）。⚠️ `I1` glob 注意 `[A-Za-z]` 防将来 I10（同 E1/F1 注释惯例）；多宿主科目无（I 系各单宿主）。
- **棘轮（I 系子集）**：断言三方一致——`{i1..i6}.json` 六文件存在且 id 非空 / `SUBJECTS` 含 I1~I6 且 resolver 可导入 / `FORMULA_INSTANCE_SUBJECTS` 串含 I1~I6；变异：删 SUBJECTS["I3"] 或从串里抠掉 I4 ⇒ 守卫红。

## §6 验证设计

1. 单元：`test_i_extra_checks.py` 逐条（产出/三态/容差边界/锚点键形态）+ 变异（改容差/方向/锚点键名 ⇒ 红；`-p no:cacheprovider`）。
2. 守卫：I 系 parity 6 科 + registry + labels_chinese + gen --check（六科）+ 棘轮。
3. 回归差集：formula_hub + formula_management 全量 vs HEAD 基线（分离头 worktree）；环境红（隔离库 pg_only ~50 条）与并发产物红不计。
4. 真库：【测试】安徽刷新后现扫 I 系值键（预期：锚点绑定类从 0 涨，行清单类仍 0 属预期）+ `detail.checks` 勾稽产出。
5. 浏览器：无头脚本只读【测试】安徽 I1 公式中心（`http://127.0.0.1:3030`，`localhost` 慢铁律）；证据 `EVIDENCE.md`。
6. 真实项目只读核查：重药安徽 0ec33ac9 I 系现扫 → `REAL_PROJECT_READCHECK.md`（只读）。

## §7 提交与撞车纪律

- 🔴 **并发撞车文件清单**（2026-12-17 23:44 实测，G/H 会话仍在写）：
  - `gen_formula_meta.py`：H 波次 5.4 补 H1~H10、本 spec 补 I1~I6 ⇒ hunk 挑或错峰（先查对方是否已提交）。
  - `subject_guard_registry.py`：G 补 `G*_NO_COMPUTATION`（23:35 在写）、H 波次 5.3 补 H*、本 spec 补 I* ⇒ hunk 挑。
  - `meta_parity_skeleton.py`：若本 spec 补反向断言 ⇒ hunk 挑。
  - `formula_subjects.py`：D/F/G/H 系 check_producer 并发 hunk 都可能在 ⇒ hunk 挑。
  - `_impl.py` / `_branches.py`：等 D/F/H 门禁波次收口（波次 4 排最后的全部理由）。
- `git add` 大清单后核对 `git diff --cached --numstat | Measure` 计数（PowerShell 循环 add 静默漏文件教训）。
- 推送：分离头 worktree + `push_version.py`（主树脏时 pre-push 拒推）；INDEX 统计行 Active +1 单独 chore 提交；新 spec 首推 INDEX 行由钩子 +1 属预期（三坑教训①）。
- 本 spec 不改前端逻辑 ⇒ 预计无需重建离屏产物（`tools/headless-disclosure`）；若 gen 基线要改前端 `@source` 则列入任务并重建。

## §8 已定死项（防实施会话重复论证）

| 项 | 裁定 | 依据 |
|----|------|------|
| 行清单值来源记录器 | **不做** | 真库 0 行（ALL_I_ROWS.txt），H7/H 波次 2.5 先例；推翻条件=真实项目落库 |
| I1 路径 A（wp_table_linkage） | 不动（登记已就绪，缺源数据） | I1-2-rows 全库 0 行 |
| 勾稽伴生形态 | `i_extra_checks.py` 单模块六科 | 体量小（六科合计 ≤12 条），照 d6/d7 先例 |
| 科目码 | 复用 `balance_adj.SPECS`（实码 I1=1701/1702/1703、I2=1704、I3=1711、I4=1801、I5=空、I6=6604 occurrence），不从 wp_account_mapping 另抄 | `four_table/i_cycle_accounts.py I_CYCLE_SEGMENTS` 现核；I5 `has_account=False` 例外默认不建；I3 减值准备空兜底宁缺勿造 |
| 旧 VR-I1-01/I3-01 | **保留注明**（三角恒等式 ≠ 审定↔TB 余额核对，不同型） | §4 口径核对；公式中心三角勾稽列第二批 |
| 旧 VR-I6-01 | 与候选 #10 同型 ⇒ #10 建则退役 | §4；行数纪律净增 ≤0 |
| source 残留清理 | 无任务（骨架判据 0 problems） | SOURCE_REAL.txt 实跑 |
| 仪表盘 | 不改码，只加单测 | `_infer_cycle_from_check` 已有 i_cycle 分支（现核） |
| 棘轮 | I 系子集（三元断言），全局版归 rollout 复盘 P0-① | H 波次 1.3 结论：均未落地 |
| blocking 白名单初版 | 只放真库有数据的锚点核对条 | D1 真库演练教训 |
| 门禁波次 | 最后做，等 D/F/H 收口 | `_impl.py` 撞车 |

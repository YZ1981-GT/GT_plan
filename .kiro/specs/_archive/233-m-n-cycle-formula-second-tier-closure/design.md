# M/N 循环公式管理第二档收口 — 设计

> 前置阅读：`requirements.md`、体检 `tmp_mn_formula_review/FINDINGS.md`。
> 样板谱系：勾稽 = `i_extra_checks` / `h1_extra_checks` / `d6_extra_checks`；值来源三件套 = `checklist_i_sources` + `i_cycle_registry` + `linkage_i`；门禁 = `_i_checks` / `_h_checks` + mixin（E1 是最新薄方法先例）；守卫 = `subject_guard_suite` / `meta_parity_skeleton`；生成器 = `gen_formula_meta.CONFIGS`（G 系先例）。

## §1 总体结构

```
前端（只读，零改动）
  useM{1..10}FormulaEngine.ts / useN{1..5}FormulaEngine.ts + useN2CrossSheet / useN5DeferredReconcile
        │ JSDoc 标签 @id/@formula/@source
        ▼
backend/data/formula_meta/{m,n}*.json  ←── 新增：gen_formula_meta.CONFIGS 十五科（R4.1）
        │
        ├── formula_subjects.SUBJECTS（已登记）+ 新增 check_producer 十五科指向 ↓
        │
        ├─ 勾稽伴生 m_extra_checks.py / n_extra_checks.py（新，R2）
        │        └─ note_direct.entry_checks（已存在）→ 运行记录 detail.checks
        │
        ├─ 值来源三件套（新，R1）
        │    checklist_mn_sources.py（记录器）+ mn_cycle_registry.py + linkage_mn.py
        │    挂钩 refresh._link_step / table_linkage.on_workpaper_saved
        │    → checklist_value_sources.records / prune_prefixes 只加一行 M/N 转发
        │    → formula_value_provenance（wp:{wp_id}:… 键）
        │
        ├─ 值绑定 m{n}_value_bindings.py（已存在，填 BINDINGS / CHECK_BINDINGS，删 REALTIME）
        │
        └─ 门禁 _m_checks.py / _n_checks.py + mixin（新，R3）
                 _impl.py 只加 @_guarded 薄方法 + run_all_checks 两行
                 _branches.py 加 m_cycle_reconciliation.* / n_cycle_reconciliation.*
```

## §2 R1 值来源设计

### 2.1 三件套形态（照 I 系，逐文件对照）

| 文件 | 行数参考 | 职责 |
|---|---|---|
| `checklist_mn_sources.py` | ~120（`checklist_i_sources` 同量级） | `read_number` 判定空白/脏值不记；逐科把 responses 锚点键转成 `Record`（键 = `wp:{wp_id}:{item}:{field}`） |
| `mn_cycle_registry.py` | ~45（`i_cycle_registry` 43 行） | M/N 十五科 → 条目清单注册表 + `prune_items_for(wp_code)` |
| `linkage_mn.py` | ~110（`linkage_i` 107 行） | `read` / `find_mn_wp_ids` / `save` / `run` / `on_workpaper_saved` 五函数 |

🔴 **不进 `checklist_value_sources.py`**：现 839 行 / 上限 800（h-cycle 并发块所致）。主文件只加两行分支：

```python
elif wp_code[:1] in ("M", "N") and wp_code[1:].isdigit():
    from app.services.formula_hub.mn_cycle_registry import prune_items_for
    items.extend(prune_items_for(wp_code))
```

（`records` 侧同款；实施时按主文件现有分支风格写。🔴 2026-12-18 复盘提醒：主文件现 839 行已超限，两分支各一行是极限——若实测超一行触发行数门，报用户裁决，不擅自抬白名单。）

### 2.2 记录键范围（首版清单，波次 1 逐键现扫真库形态后定稿）

| wp_code | 键 | 真库形态（2026-12-18 现扫） | 处置 |
|---|---|---|---|
| M2/M4/M9/N1/N2/N4/N5 | `*-1-tb-amount` | 有真值 | 记 |
| M5 | `M5-1-tb-amount` / `-total-audited` / `-statutory-subtotal` / `-discretionary-subtotal` | 有真值 | 记 |
| M6 | `M6-1-total-audited` / `M6-1-total-endBalance` / `M6-1-m6-adj-tb-4104-audited` / `-endBalance` / `M6-1-m6-adj-tb-pl-audited` / `M6-M6-2-retained-end` | 有真值 | 记 |
| N3 | `N3-1-end-balance-total`（conclusion 列） | 4 项目有值 | 记（注意读 conclusion 而非 remark） |
| M1/M3/M7/M8/M10 | `*-1-tb-amount` | 全 `'0'` | **0 值裁决见 §2.3** |
| 全部 | `N*-entries` / `M6-2-row-*-data` | `'[]'` / 推送写入 | **不记**（R1.2） |
| N1 | `N1-disclosure-*`（含 1KB JSON） | 有值但是 JSON 结构 | 不记（属附注披露快照，非审定标量；消费方不明 ⇒ 宁缺勿造） |

### 2.3 零值裁决（实施时定稿，写进 design 修正记录）

倾向：**不记 0**。理由——①`0` 与「未录入」在页面上语义相同（都显示 0 / 空）；②记 0 会让绑定产出「值为 0 的条目」，与 D1 `current_value=0` 显示 0.00 那类口径分歧同源；③H/I 先例中 `read_number` 对空串/脏值不记，0 是合法数值但此处无信息量。
翻案条件：若某科页面明确区分「审定 0」与「未审」（如 M6 利润分配各项目），则该键改记 0 并写明。

### 2.4 绑定登记形态

照 I 系标量先例：`Binding(meta_id, item, AGGREGATE_ROW, "value", labels_source=False)`，`field="value"`；`item` = 值来源条目 id，`field` = `"value"`。每登记一条即从 `REALTIME` 删同 id（骨架 `binding_completeness_problems` 会报重叠）。

## §3 R2 勾稽伴生设计

### 3.1 候选清单（波次 1 逐条读前端钉死后进 `CHECKS_FINAL.md`，此处为初判）

| # | 科目 | 勾稽 id | 左侧 | 右侧 | 容差 | 数据侧（真库） | 初判 |
|---|---|---|---|---|---|---|---|
| 1 | M6 | `m6.tb_diff` | `M6-1-total-endBalance`（期末审定） | TB 4104 审定 | 0.005 | ✅ 有值 | 建（blocking 候选）🔴 右值新鲜度须核：responses 侧 TB 键是 `M6-1-m6-adj-tb-4104-audited`（推送落库副本），波次 1 须确认其写入方与新鲜度——若是历史推送快照而非随保存更新，则右值是死数据，blocking 判据不成立（D1 教训：blocking 必须建立在活数据上），要么改不建要么降级 warning |
| 2 | M6 | `m6.adjudication_vs_detail` | `M6-1-total-endBalance` | `M6-M6-2-retained-end`（M6-2 结转后） | 0.005 | ✅ 有值 | 建 |
| 3 | M6 | `m6.check_balance` | Σ借 | Σ贷（`M6-3` 分录，responses 侧） | 0.01 | ⚠️ 待核（`M6-2-row-*-data` 有 ajeAmount 但属推送） | 波次 1 核实，无则不建 |
| 4 | M2 | `m2.rollforward` | 期初 + 增资 − 减资 | 期末 | 1.0（同旧 VR-M2-01） | ⚠️ 只有 `tb-amount` | 波次 1 核实 responses 是否有期初/增资/减资；无则**不建**（旧 VR 已覆盖） |
| 5 | N2 | `n2.row_validation` | 行级 期末 − 审定 | — | 0.01（前端 `rowValidations`） | ⚠️ 待核行级数据 | 建（`n2-1.diff` 口径） |
| 6 | N2 | `n2.book_vs_declared` | 账面金额 | 申报表金额（`N2-2`） | 0.01（前端 `calcDiff`） | ⚠️ 待核 | 建 |
| 7 | N5 | `n5.n1_diff` | 本表资产变动合计 | N1 传入递延税资产变动 | 0.01（`n1Diff`） | ⚠️ 待核（N1 有 `disclosure-soe-unoffset` 1KB JSON） | 建（数据侧核实后） |
| 8 | N5 | `n5.n3_diff` | 本表负债变动合计 | N3 传入递延税负债变动 | 0.01（`n3Diff`） | ⚠️ 同上 | 建 |
| 9 | N1 | `n1.adjudication_vs_detail` | `N1-1` 审定期末合计 | N1-2 明细期末合计 | 0.005 | ⚠️ 明细侧待核 | 波次 1 裁决 |
| 10 | N4 | `n4.detail_cross_validation` | `N4-1-rows`（1497 字符 JSON） | 行内交叉 | — | ✅ 有值 | 波次 1 核实口径；跨科 `n4-vs-n2-accrual` 若两侧同源可算则建 |
| — | M6 | `m6.surplus_vs_m5` / `dividend_vs_m1` | 跨科（M5 计提 / M1 宣告） | — | — | ❌ M5 小计有值、M1 全 0 | 跨科 ⇒ 默认留 REALTIME，除非波次 1 证实两侧同源 |
| — | N3 | `n3.cross_validation` / `n3_to_n1` | — | — | — | ⚠️ 只有 `end-balance-total` | 默认不建 |

🔴 **纪律**：上表「初判」不是承诺；波次 1 逐条读前端 + 现扫 responses 后，**只建两侧数据都在后端可算的**，其余如实留 REALTIME 并在文件头注释写明「哪一侧缺、缺在谁」。

### 3.2 三态与容差纪律

- 缺任一侧 ⇒ 返回 `None`（不产 0、不产 ok=True）；`_json_rows` 空/坏 JSON 一律 `None`（照 `i_extra_checks`）。
- 容差**逐条对齐前端已钉值**（N 系 0.01 为主、M6 审定类 0.005、M2 沿用旧 VR 的 1.0）；模块顶部注释写明每条容差的前端出处（文件:行 或 JSDoc @source）。
- 全部 `warn=False`（留痕级，不动告警），与 D5/D6/D7/H/I 一致。

### 3.3 勾稽出口接线（M/N 特有）

- M/N 走 `note_direct` 族 ⇒ `NoteDirectBinding.entry_checks` 已实现（F 系先例）：读 `SUBJECTS[wp_code].check_producer`、传 `tb_rows=None`（M/N 勾稽一律读 responses 标量，不取试算表）。
- 若某科勾稽条目挂在**拆分子底稿**（如 M6-2 / N2-2 有独立 wp_code）⇒ 需在 `_CHECK_ENTRY_PREFIXES` 登记该前缀（同 F3/F4 机制）；波次 1 核 M/N 是否存在子底稿条目（现扫 `checklist_responses` 显示 M6-2 / N2-2 条目挂在主底稿 wp_code 下 ⇒ 初判不需要）。
- N3 走 `bindings/n3.py`：实施时读该文件确认是否继承 `entry_checks`；没有 ⇒ 补同语义薄壳（≤10 行）或 N3 勾稽留 REALTIME 写明原因。

### 3.4 科目码来源

复用 `formula_push.bindings.note_direct` 的 `_single_source_codes` / `wp_account_mapping`（M 循环 J/L/M 已声明单一来源口径）。🔴 M8 一般风险准备**无标准科目**（`note_direct.py` 注释明写）⇒ 涉及 TB 侧的条目默认不建。M3~M10 曾有映射错位史（取数侧已修），勾稽侧照抄同一来源不另抄表。

## §4 R3 门禁设计

### 4.1 文件切分裁决

**两个文件**（`_m_checks.py` + `_n_checks.py`），不合并：①M 十科 / N 五科体量不对称；②与 D 循环「五科目一个伴生模块」的粒度惯例不同，M/N 各自独立更利于并发（M 与 N 可能分批实施）；③`_h_checks.py` / `_f_cycle_checks.py` 都是单循环单文件先例。

### 4.2 装载与判定

- `load_m_gate_inputs(db, project_id, year)` / `load_n_gate_inputs(...)`：逐科定位底稿（未删）→ 无底稿/裁剪 `not_applicable`；读 responses 组装 entries → 调 `m_extra_checks` / `n_extra_checks` 对应函数。
- 检查项名称：`M6 未分配利润勾稽` / `N2 应交税费勾稽`（前缀归循环，仪表盘 `x_cycle` 分支自动认）。
- `M_BLOCKING_CHECK_IDS` / `N_BLOCKING_CHECK_IDS`：初版只放「两侧真库有数据 + 金额型」（候选 `m6.tb_diff` / `n2.row_validation`），真库演练校准后再调（D1 教训）。

### 4.3 旧检查处置

VR-M6-01 / VR-M2-01 / VR-N2-01 / VR-N5-01 **并存不退役**。逐条比对表写进 design 修正记录：

| 旧 VR | 口径 | 新条目 | 关系 |
|---|---|---|---|
| VR-M6-01（blocking, 1.0） | M6 期末 = 期初 + 净利润 − 盈余公积 − 股利（读 parsed_data） | `m6.*` 走 responses 审定链 | 口径不同（跨科汇总 vs 本科审定），并存 |
| VR-M2-01（warning, 1.0） | M2 期末 = 期初 + 增资 − 减资 | 候选 #4 | **若建则重叠**，须裁决（保留旧 + 新条目备注「同口径」，或新条目不建） |
| VR-N2-01（blocking） | N2 期末 = 期初 + 计提 − 缴纳 | `n2.*` 走行级/账面申报 | 口径不同，并存 |
| VR-N5-01 | 所得税费用勾稽 | `n5.*` 走 N1/N3 变动核对 | 口径不同，并存 |

### 4.4 行数纪律

`_impl.py` 现 **2099 行**（超 2000 软限，HEAD 即超）。目标：薄方法两行 ×2 + `run_all_checks` 挂两行 ≈ **+20 行**，全部逻辑在伴生文件。若实测净增 > 25 ⇒ 报用户裁决（不擅自抬白名单）。design 记实施后行数实测值。

> **实施实测（2026-12-18 mn 波次 4）**：mn 接线后 `_impl.py` 现 **2325 行**。参照点：HEAD（c6483c1f7 I 循环入库后）2093 行、mn 动工前工作区（含 jk 会话未提交块）2247 行。mn 净增 = 2325 − 2247 = **78 行**（两方法 + 两 subject_items helper + 两后缀常量 + 两挂行 + docstring）。超 +25 预算 ⚠️ **报用户裁决**：净增与 I/JK 会话同型（各 ~150~190 行），根因是「分支 ID 字面量留 _impl」的 AST 双射铁律要求每科目 3 段字面量分支不可压缩；本批不动 whitelist（各会话提交时按全文件行数滚动登记）。

### 4.5 前置并发检查（硬门槛）

`_impl.py` / `_branches.py` 是 D/F/H/I 四批门禁的共用文件。实施前必须：
1. `git log --oneline -3 -- backend/app/services/consistency_gate/_impl.py`
2. 看 mtime；15 分钟内有非本会话改动 ⇒ 挂起并报告用户（i-cycle 波次 4 同款）。

## §5 R4 守卫与生成器设计

### 5.1 CONFIGS 补十五科

照 G 系先例（代号后接 `[A-Za-z]` 防 M1 吃到 M10）；页签标签表文件与变量名逐科现核（M/N 系可能是 `mSheetLabels.ts` / `nSheetLabels.ts` 或分科文件，现扫确认）。补进 `test_formula_meta_gen_config.py` 期望清单；`--check` 跑通（🔴 若 G5 等并发科仍红，记录归属不计）。

### 5.2 守卫接 suite

15 科分两批：先 0 绑定态（M1~M4/M7~M10、N1~N5 共 13 科），R1 落地后接 M5/M6。`SuiteData` 装配照 D4~D7/F3~F5（`roster` / `bindings` / `formula_pin` 现扫 / `no_computation` 读 registry / `host_sheet_keys`）。`pin_min` 按各科现有 PIN 数现扫取值并备注，不硬凑。

### 5.3 棘轮（M/N 子集）

三方双向断言：`{m1..m10,n1..n5}.json` 十五文件存在且 id 非空 / `SUBJECTS` 含十五科且 resolver 可导入 / `FORMULA_INSTANCE_SUBJECTS` 串含十五科。变异：删 `SUBJECTS["M6"]` 或从串抠 `N3` ⇒ 红。
动手前重查 H/I/G 会话是否已落共用判据（三元棘轮 / 「键非空 ⇒ BINDINGS∪CHECK∪REALTIME=全部 id 且互斥」反向断言）——已落则复用，未落则本 spec 补（全科目受益）。

### 5.4 source 清理

`source_identifier_problems` 现跑十五科；有开发措辞残留（模块名 / spec 编号 / 函数名）则清理 + 改前端 `@source` → `gen --write` 重生成 → 重建离屏产物（`node node_modules/vite/bin/vite.js build --config tools/headless-disclosure/vite.config.ts`）。**2026-12-18 复盘修订**：磁盘 json 现扫有 4 条 source 带前端函数名（`n1-5.total` / `n4-2.period-amount` / `n4-2.diff` / `n5-6.total`，按 g 系宽判据属残留）⇒ 改前端 + 重建离屏产物是**确定动作**，「前端零改动空转」分支预计不成立。🔴 两个判据打架时以守卫 `source_identifier_problems` 现跑结果为准，人工清单仅作对账。

## §6 验证设计

1. **单元**：`test_m_extra_checks.py` / `test_n_extra_checks.py` 逐条（产出 / 三态 / 容差边界 / 锚点键形态）+ 值来源记录器三态（空 / 脏 / 0 裁决）。
2. **变异**：改容差 / 方向 / 锚点键名 / 三态判据必须打红对应守卫；`-p no:cacheprovider`。
3. **守卫**：十五科 parity（接 suite 后）+ 棘轮 + gen `--check`。
4. **回归差集**：formula_hub + formula_management 全量 vs HEAD 基线（分离头 worktree），差集为空才算收口。
5. **真库演练**：回滚事务写后核验 + rollback 零痕迹（`tmp_mn_formula_review/`）。
6. **浏览器**：无头脚本实测【测试】安徽 M/N 公式中心对话框，控制台 0 error。
7. **真实项目只读**：重药安徽 0ec33ac9 M/N 现扫 → `REAL_PROJECT_READCHECK.md`。

## §7 提交与撞车纪律

🔴 **混合文件（必须按 hunk 挑，2026-12-18 现扫确认有并发内容）**：

| 文件 | 并发来源 | 本 spec 的 hunk |
|---|---|---|
| `formula_subjects.py` | f / h / i 三批 check_producer 已入库或在工作区 | M/N 十五科 check_producer 行 |
| `checklist_value_sources.py` | h-cycle 未提交块（839 行超限即此因） | records / prune_prefixes 各一行 M/N 转发 |
| `refresh.py` | 各 cycle linkage 挂点 | `mn_checklist_sources` 步 |
| `table_linkage.py` | 各 cycle 分支 | `mn_codes()` 分支 |
| `value_source_field_names.py` | D4/D6/i 等多批 | M/N 字段中文名 |
| `_impl.py` / `_branches.py` | D/F/H/I 门禁波次 | 薄方法 + 分支（前置 §4.5 检查） |
| `gen_formula_meta.py` | G 系波次 2 | 十五科 GenConfig |
| `config.py` | 已含 M/N，无需改 | — |

提交方法（既有成熟做法）：`tmp_*` 下建备份 → 工作区剔除并发 hunk → `git add` 指定文件 → 恢复备份；或分离头 worktree 只挑本批文件。🔴 大清单 `git add` 后必须核计数（PowerShell 循环 add 会静默漏文件，2026-12-17 实踩）。

推送：`python .git-hooks/push_version.py push -c "…" -c "…"`（先 `$env:PYTHONIOENCODING='utf-8'`）；主工作树脏文件多时先建分离头 worktree 再推。
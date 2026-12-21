# L 循环公式管理第二档收口 — 设计

> 事实基料 = `tmp_l_formula_review/FINDINGS.md`（2026-12-18 现扫）。样板 = I 循环路径 B 三件套（最新）、`i_extra_checks`（勾稽伴生）、`_d_cycle_checks`（门禁统一分支，已收口 v1.0.589）。

## 0. 总体形态

L 系与 I 系同为「审定表锚点标量已在库、行清单真库空」的循环 ⇒ 主体工作 = 值来源记录器转正（R1）+ 勾稽伴生（R2）+ 门禁伴生（R3）+ 守卫/生成器补债（R4）。L 比 I 多两件事：①锚点键是**公式推送规则写入**的（`L{c}.tb_amount`），记录器读的是推送产物而非页面录入；②L7 无标准科目（I5 只是无现行推送规则）。

## 1. 值来源链路（R1）

### 1.1 三件套（照 I 路径 B，`i_cycle_registry` / `checklist_i_sources` / `linkage_i` 同构）

```
checklist_l_sources.py   # 记录器：{科目: ((item_id, field, label), ...)} 标量透传
l_cycle_registry.py      # L_CYCLE_MODULES: {L1..L8: checklist_l_sources} + records_for/prune_items_for
linkage_l.py             # 两挂点（fail-open）：refresh._link_step + on_workpaper_saved
```

- `checklist_value_sources.py` 改动仅两处：records() 加 `elif wp_code.startswith("L")` 分派（懒加载 `l_cycle_registry.records_for`，F/H/I 同款写法）；prune_prefixes() 加 L 分支。**现 708 行 / 800 门**：分派行约 +8 行，若加完超 800 把 L 记录器主体留在 `checklist_l_sources.py`（本来就是独立文件），主文件只留分派。
- 记录器只记 remark 为**可解析数值**的键（`read_number` 判定，照 `checklist_i_sources` 的脏数据不记纪律）；空白/非数值/JSON 载荷不记。
- prune 前缀 = `wp:{wp_code}:{item}:`（同 I），不得含行清单键。

### 1.2 键裁决表（波次 1 逐键真库核实后终裁）

| 键 | 现库状态 | 裁决倾向 |
|---|---|---|
| `L1-1-tb-amount` … `L8-1-tb-amount`（7 科，L6 除外见下） | 各 7 wp，推送规则写入，含真实值 | **记**（值来源 + 绑定候选） |
| `L7-1-tb-amount` | 3 wp（remark=0） | 记值来源可（键真实存在）；**绑定/勾稽不建**（无标准科目，照 I5）；波次 1 若发现该键是旧存量非现行推送产出（L7 无 `L7.tb_amount` 规则？——**FINDINGS 已列 15 条 L 规则含 L7？否：规则清单无 L7.tb_amount**）则不记 |
| `L6-L6-1-total-audited` | 5 wp remark=0，键名双前缀 | **2026-12-18 复盘已坐实：双前缀键 = 现行规则 `L6.tb_amount` 的正式 target（formula_push_rules.json L7549）⇒ 原样登记值来源**（照「找到写入方 ⇒ 登记」分支），备注键名双前缀属规则正式命名；实施免再 grep |
| `L{2,3,4,5,8}-adj-1-*` | 各 5 键，全为首汽租车 E2E seed | **不做记录器**（R1.3） |
| `L2-L2-3-entries` | 2 wp remark=`[]` | 不记（空载荷） |
| `L1-2-rows` / `L1-{int,cred,ovd,plg}-{n}-{field}` | 真库 0 行 | 不记（R1.3） |

🔴 **L7 推送规则核实是波次 1 第一刀**：FINDINGS 的 15 条 L 规则为 L1~L6/L8 的 tb_amount + note.main + 2 条 subtable，**无 L7.tb_amount**（L7 无标准科目被 note_direct 排除）⇒ `L7-1-tb-amount` 3 wp 是历史存量（2026-10 前旧推送），现行链路不再产出 ⇒ **不登记**，与 I5 同款裁决。

### 1.3 绑定登记（R1.4）

- 逐条读 `formula_meta/l{c}.json` 的 `formula` 字段找「TB 核对」语义条目（如 D5 的 `d5-1.trial-balance-diff` 同型）。L 系 REALTIME 30/24/… 条里**没有**明显的 `tb-check` id（与 I 不同，I 有 `i2-1.tb-check`）⇒ 绑定候选需波次 1 从元数据逐条筛：若无同口径条目则 **BINDINGS 保持空、REALTIME 不动**，只做值来源记录（让「数据链路/值来源」面板能回答键从哪来，公式中心亮不亮值另说）。**如实预期：L 系可能零绑定登记**，这不算假绿——值来源记录与公式中心带值是两件事，I 系当时也是先记录后接线。
- 若有条目可绑：`Binding(id, item_key, AGGREGATE_ROW, "value", labels_source=False)` 同 I 样板；REALTIME 删对应 id；夹具现扫刷新。

## 2. 勾稽伴生（R2）

### 2.1 模块形态

`l_extra_checks.py` 单模块管八科，照 `i_extra_checks.py`：每科一个 `l{c}_subject_checks(entries, tb_rows) -> list[dict]`，模块级 `EXTRA_CHECK_IDS` 汇总 + `subject_checks(wp_code, entries, tb_rows)` 分派入口（与 I/D5~D7 同签名，note_direct.entry_checks 直接调）。

### 2.2 候选条目与口径（波次 1 产出 `CHECKS_FINAL.md` 前不下结论，以下为候选）

| 候选 | 两侧来源 | 容差权威 | 三态条件 |
|---|---|---|---|
| L1 tb_diff：审定合计期末审定 − TB(2001,期末) | 审定侧真库 0 ⇒ 现状不产出 | 前端 L1TabAdjudication 核对算法（波次 1 读） | 任一侧缺数不产出 |
| L2 tb_diff（2231，损益外负债口径波次 1 定） | 同上 | 同上 | 同上 |
| L3/L4/L5/L6/L8 tb_diff 同型 | 同上 | 各科前端权威 | 同上 |
| 借贷平衡 L{1,2,3,4,6,7,8}-3/-4 调整分录 | AJE/RJE 行真库 0 ⇒ 不产出 | `\|Σ借−Σ贷\| < 0.01` 严格小于（照 D5/D6 先例；各科前端逐条核实） | 无分录行不产出 |
| L1-4 征信倒轧 diff / L1-5 测算利息 diff | 位置化行键真库 0 ⇒ 裁决建/不建 | `calcCreditDiff` / `calcInterestDiff`（0.01） | 行键缺失不产出 |

🔴 旧 VR-L1-01「期末=期初+新增−偿还」：**前端无同型页面算法**（元数据无此 id）⇒ 属旧体系 A 自创口径。裁决：波次 1 确认前端无同型后，旧 VR **保留不动**（不退役、不重建），函数头注释注明「体系 A 独有口径，公式中心未建同型」——宁缺勿造双向纪律。

### 2.3 TB 侧锚点

科目码来源链：`note_direct.code_note_rows(wp_code, account_name, account_prefixes, tb_data, prior_pl)` 已在 binding 内组装 `tb_rows` 传给 `entry_checks`（f-cycle 已通）⇒ l_extra_checks **只消费 `tb_rows`，不自己查四表**。科目码单一来源 = `wp_account_mapping.json`（经 note_direct `_single_source_codes` → `l_cycle_specs`），**不从 `wp_account_mapping` 手抄科目码进 l_extra_checks**（科目码变化时 binding 层自动跟上）。L8 发生额口径：`_is_pl_code("6603")=True` ⇒ binding 已按发生额取数，勾稽侧无感。

### 2.4 登记

- `formula_subjects.SUBJECTS["L{c}"].check_producer = "{_HUB}.l_extra_checks:subject_checks"`（八科同一 producer 函数，wp_code 分派——比 F 的四个具名函数更简）。🔴 混合文件（并发 D1/D5 hunk）按 hunk 挑。
- `l{c}_value_bindings.CHECK_BINDINGS` 逐条 id→check 标识；REALTIME 删转正 id。
- warn=False（留痕级，不动告警）照 I/D5~D7 纪律。

## 3. 门禁伴生（R3）

### 3.1 文件形态（照 `_d_cycle_checks.py` 已收口样板）

- `_l_checks.py`：`load_l_gate_inputs(db, project_id, year)` 逐科定位底稿（`WpIndex.wp_code == "L{c}"` 未删）→ 无底稿/裁剪 not_applicable；读 responses 组装 entries + tb_rows（与推送同源）→ `build_l_check(db, ...)` 逐科调 `l_extra_checks.subject_checks`，按 `L_BLOCKING_CHECK_IDS`（初版：各科「审定↔TB」金额条，真库演练校准）分 blocking / warning。`SUBJECT_NAMES = {"L1": "L1 短期借款勾稽", ...}`。
- `_l_gate_mixin.py`：`LChecksMixin` 挂 `_gate.py` 组合类。
- `_impl.py`：只加 `@_guarded("l_cycle_hub_checks")` 薄方法（单方法循环八科，照 `_d_cycle_checks` 形态）+ `run_all_checks` 挂一行；`_branches.py` 加 `l_cycle_hub_checks.{l1..l8}.nodata` + `l_cycle_hub_checks.exception`。
- 🔴 旧 `check_l_cycle_triangle_reconciliation`（L1503~1650）**本批不退役**：三条 VR 均无同型新勾稽（tb_diff 口径不同、借贷平衡不含「新增−偿还」）⇒ 三条全保留，只在函数头加一行注释「公式中心 L 系勾稽见 l_extra_checks，本函数三条 VR 为体系 A 独有口径」。这样 `_impl.py` 净增 ≈ +30 行（薄方法）→ 1904 行，仍在软限内；**不删旧函数**。
- 波次排最后：动手前查 `_impl.py` / `_branches.py` mtime，有并发会话在写（F/H/I 门禁波次）则等或挑 hunk。

### 3.2 blocking 白名单校准

D1 教训：warn 类失败淹没 blocking。初版白名单 = 各科 tb_diff（金额勾稽）；真库演练（【测试】安徽，回滚事务内写后核验）看失败分布再调。L 系真库锚点多为 0 ⇒ 预期 blocking 失败少，演练主要是验证「不炸」。

### 3.3 仪表盘

`dashboard_aggregator_service._infer_cycle_from_check`：`CYCLES` 含 "L" ⇒ `name_lower.startswith("l")` 即归 L。**只加单测**钉住「L1 短期借款勾稽:l1.tb_diff」→ "L"，不改生产代码。🔴 注意 `name_lower.startswith` 会先撞「L」单字母——确认 CYCLES 迭代顺序无 "L" 之前的单字母误配（D/E/F… 均不同首字母，安全）。

## 4. 守卫与生成器（R4）

### 4.1 parity 守卫接 standard_suite

八个 `test_l{c}_surfaced_catalog_parity.py` 现 3 用例态。接线步骤（照 F3/G10 样板）：
1. 从 `l{c}_value_bindings` import BINDINGS/CHECK_BINDINGS/REALTIME；
2. 构造 `SuiteData(roster_keys, NO_COMPUTATION, ...)` 调 `standard_suite`；
3. 接线暴露的预存缺陷（幽灵条目 / NO_COMPUTATION 伪证 / PIN 定位失败）逐条修，修不动的如实标注留 tasks。
分批：L6(9)/L7(8)/L5(14) 先接 → L4/L8 → L2/L3 → L1(30) 最后。

### 4.2 subject_guard_registry

补 `L{c}_NO_COMPUTATION: dict[str, str]`（页签清单 − 元数据覆盖现算；程序表 L{c}A 预计是「无计算」主项）。🔴 该文件被 F/G/H/I 并发会话同改，提交按 hunk 挑。

### 4.3 gen_formula_meta.CONFIGS

八个 `GenConfig(subject="L{c}", sheets=…, map=…, hosts=GtL*.vue, expands=())`。页签清单文件名与 map 名以各科 `l{c}_formula_instance.py` 现读为准（波次 5 第一步）。`--check` 基线绿（l*.json 已是生成物 ⇒ 预期直接绿；红了说明前端标签与生成物漂移，如实修）。🔴 与 H/I spec 波次 5 同文件撞车，错峰。

### 4.4 棘轮 L 系子集

`test_formula_meta_subject_ratchet.py` 补 L1~L8 三方双向断言（formula_meta id 集 ↔ SUBJECTS L 键集 ↔ FORMULA_INSTANCE_SUBJECTS 串）。动手前重查：H/I 会话若已落地共用三元棘轮，只登记 L 键不重复建机制。

## 5. 提交与并发纪律

- 本 spec 全部**新增文件独立命名**（`checklist_l_sources` / `l_cycle_registry` / `linkage_l` / `l_extra_checks` / `_l_checks` / `_l_gate_mixin`）⇒ 零撞车。
- 混合文件（按 hunk 挑）：`formula_subjects.py` / `checklist_value_sources.py` / `_branches.py` / `_impl.py` / `_gate.py` / `subject_guard_registry.py` / `gen_formula_meta.py` / `value_source_field_names.py` / `test_value_source_labels_chinese.py` / 八个 value_bindings / 八个 parity 守卫 / 八个夹具。
- 提交前逐个 `git diff <file>` 核对只含本批 hunk（G 系教训：add 后 `git diff --cached --numstat` 数一遍）。
- 门禁波次动手前查 `_impl.py` mtime（F/H/I 会话可能仍在写）。

# 设计：J/K 循环公式管理第二档收口

## 1. 总体架构（照 I 循环三件套 + D 循环门禁）

```
前端 persist（已有，不动）
  └─ checklist_responses（锚点标量 / 行清单 JSON）
       │
       ├─ 统一刷新 link_workpapers 步（refresh._link_step）
       │     └─ linkage_jk.run_jk_checklist_sources ──┐
       └─ WORKPAPER_SAVED（on_workpaper_saved 分派）  ─┤
                                                      ▼
                              jk_cycle_registry → checklist_jk_sources.records()
                                                      ▼
                              formula_value_provenance（wp 域，键 wp:{code}:{item}:{field}）
                                                      ▼
                    {code}_value_bindings.BINDINGS（键有记录才登记，宁缺勿造）
                                                      ▼
                    jk_extra_checks.subject_checks（勾稽，读值来源 + checklist_responses）
                        │                               ▼
                        │              formula_subjects.SUBJECTS[code].check_producer
                        ▼                               ▼
              consistency_gate._jk_checks（门禁分支）   公式中心展示（detail.checks）
```

关键取舍（沿用先例）：

| 决策 | 选择 | 先例 |
|---|---|---|
| 写入方形态 | 循环注册表 + 伴生模块 + linkage 挂钩（路径 B） | `i_cycle_registry` / `linkage_i` |
| 勾稽模块 | J/K 共用一个伴生 `jk_extra_checks.py`（内部按科分函数） | `f_extra_checks`（五科一模块）/ `i_extra_checks`（六科一模块） |
| 门禁 | 伴生 `_jk_checks.py` + `_impl.py` 尾部方法壳 + `_branches.py` 分支 | `f_cycle_hub_checks` |
| 旧体系 A | 并存不退役 | F 循环 `check_f5_f2_triangle_reconciliation` |
| `checklist_value_sources.py` | J/K 逻辑全进伴生，主文件只加 elif 分支 | H/I 循环写法 |

## 2. 写入方三件套（R1）

### 2.1 `jk_cycle_registry.py`

```python
_JK_MODULE = "app.services.formula_hub.checklist_jk_sources"
JK_CYCLE_MODULES: dict[str, str] = {code: _JK_MODULE for code in (...)}  # 波次 1 钉死
def jk_codes() -> tuple[str, ...]
def records_for(code, wp_id, responses) -> list
def prune_items_for(code) -> list[str]
```

- 🔴 不得顶层 import `checklist_value_sources`（反向依赖成环，同 i_cycle_registry 注记）。
- K7 特例：`balance_adj_extract.AUDITED_SOURCES` 已声明 `K7-1-audited-total`（推送读侧），
  写入方不重复登记该键；prune 前缀不得含 `K7-1-audited-total`。

### 2.2 `checklist_jk_sources.py`

- 🔴 **推送键 vs 手输键**（波次 1 KEYS_BASE 标注，口径见 §2.4）：`formula_push_rules.json` 已为
  J/K 登记大量规则——`{code}.tb_amount`（写 `*-1-tb-amount`）、K1 的 8 条 `detail_combo.*`
  （`k1_detail_combo_unadj/baddebt`，K1-2 明细→K1-1 汇总）、3 条 `audited_total.*`
  （`k1_audited_total`）、K2~K7 `audited_total.*`。推送已有后端派生的值**透传优先**：
  写入方直接读 responses 里推送已写入的值透传进 provenance，**禁止写第二份同口径汇总公式**
  （D5-2「同式现算」教训的反向版本：后端已有实现时，抄第二份才是口径漂移源头）。
  至多波次 2 做一次与 `k1_detail_combo_unadj` 的对拍抽查。
- `records(code, wp_id, responses) -> list[Record]`：标量透传（响应 remark 数值化，
  非数值/空 → 不记）；行清单类条目（如 `K1-2-detail-rows`）如需派生合计，先查推送规则是否已覆盖
  （覆盖 ⇒ 透传；未覆盖 ⇒ 口径与前端同式现算，照 D5-2 教训从原始行现算、取模型列会全 0）。
- `prune_items(code) -> list[str]`：该科拥有的条目清单（清旧键用）。
- 数值判定门槛沿用前端惯例 `>= 0.005` 才视为「有值」。

### 2.3 `linkage_jk.py`

- `run_jk_checklist_sources(db, project_id, year, triggered_by)`：遍历 jk_codes，
  取该科底稿的 responses → records → 写 provenance；只 flush 不 commit。
- `on_workpaper_saved` 分派：`table_linkage.py` 现有 F/H/I 分派处并列追加 JK 分支（混合文件，
  提交时按 hunk 挑）。
- 失败语义：单科失败只记降级日志不让整步失败（照 linkage_i）。

### 2.4 键命名（单一来源）

键格式 `wp:{code}:{item}:{field}`，item 直接用 checklist_responses 的 item_id
（真库已证实 J1-1-tb-amount / K1-1-audited-net / K2-1-hall-adj-ending 等稳定存在）。
波次 1 产出 `KEYS.md`：逐科列 item_id → field → 元数据 id 映射表 + **来源列**
（该键由推送规则写入 / 前端手输 / 两者皆可），写入方与绑定表共用。
来源为推送的键在写入方登记时标 `push_derived=True` 备注（审计员可辨值出处）。

## 3. 勾稽伴生 `jk_extra_checks.py`（R2）

### 3.1 首批候选（🔴 2026-12-18 波次 1.3 已逐条核实钉死，**唯一口径见 `tmp_jk_formula_review/CHECKS.md`**；下表保留原候选并标注裁决）

| 候选勾稽 | 裁决 | 口径（前端出处） | 容差 | 数据侧 |
|---|---|---|---|---|
| j1.tb_triangle（原 j1.tb_diff） | ✅ 建 | 审定行三角勾稽 期初+借−贷=期末（同 K1 `calcTriangleReconciliation` 型） | 0.01 | responses |
| j1.allocation_closure | ✅ 建 | 分配闭合：Σ各费用科目分配 − 薪酬贷方增加（`useJ1FormulaEngine.validateAllocationClosure`） | 0.01 | responses（J1-7） |
| k1.tb_triangle | ✅ 建 | 审定小计行三角勾稽（`k1-1.triangle-reconciliation`，`useK1FormulaEngine`） | 0.01 | responses |
| k1.receivable_balance | ✅ 建 | 🔴 **修正：在 K1-1 审定表非 K1-4**；receivable/baddebt 两段各自 Σ借−Σ贷（AND 语义，`useK1Adjudication:488`） | 0.01 | responses |
| k1.aging_check | ✅ 建 | K1-2 明细逐行账龄合计 vs 期末余额（`useK1Detail:337`） | 0.01 | responses（读行清单 JSON，不写值来源） |
| k1.baddebt_cross | ✅ 建 | K1-3 测算应计提 vs 已计提（`useK1BadDebt.crossValidation`，`k1-3.cross-validation`） | 0.01 | responses |
| k1.index_cross | ✅ 建 | 🔴 **新增**：K1-1 vs K1-3/K1-9 fs/转回/核销交叉（`k1IndexCrossCheck`）；首批只做 K1-1 侧 | 0.01 | responses |
| ~~k8.detail_sum~~ | ⛔ 退役 | responses 只有 tb-amount 无明细合计键 ⇒ 两侧数据后端取不到；旧 VR-K8-01 已覆盖 | — | — |
| ~~k9.detail_sum~~ | ⛔ 退役 | 同 K8；旧 VR-K9-01 已覆盖 | — | — |
| ~~k11.impairment_sum~~ | ⛔ 退役 | 四侧来源 H1-14/I3/G14/F2 真库 0 数据（值来源 0 键、responses 无减值标量）⇒ 三态恒不产出；旧 VR-K11-01 已覆盖 | — | — |

约束：

- 数据不足（任一侧无记录）⇒ 不产出该条（三态宁缺勿造），不 warn。
- 全部 `warn=False` 起步（留痕级），blocking 判据在门禁层用金额型白名单表达（见 §4）。
- check_code 命名 `{code小写}.{语义}`，如 `j1.tb_diff` / `k1.baddebt_cross`。

### 3.2 接线

`formula_subjects.SUBJECTS[code].check_producer = "app.services.formula_hub.jk_extra_checks:{fn}_subject_checks"`；
`{code}_value_bindings.CHECK_BINDINGS` 登记 meta_id → check_code；REALTIME 删对应 id。

## 4. 门禁 `_jk_checks.py`（R3）

- `_impl.py` 尾部加 `@_guarded("jk_cycle_hub_checks")` 方法壳：按科目循环调
  `jk_extra_checks` 的 subject_checks，把结果映射成 CheckItem。
- blocking 白名单（初版，真库演练后校准）：金额型 TB 核对类（j1.tb_diff / k1.tb_diff）
  不通过 ⇒ blocking；其余 ⇒ warning。
- `_branches.py` 加分支：`jk_cycle_hub_checks.j1.nodata` … 每科一条 + 方法级
  `jk_cycle_hub_checks.exception`。
- 仪表盘：`CYCLES` 已含 J/K；归属判定照 `_h_checks` / `_f_cycle_checks` 先例**显式登记**
  `SUBJECT_NAMES = {"J1": "J1 应付职工薪酬勾稽", "K1": "K1 其他应收款勾稽", ...}`（wp_code →
  检查项名称前缀），`_infer_cycle_from_check` 按科目名前缀归循环——🔴 不得靠「检查名碰巧含
  cycle 字样」隐式命中（五个先例全是显式登记，无一家赌名字）。只需补单测钉住，不改生产逻辑。
- 旧体系 A 并存：热力图/检查表来源标签处若按 check 名过滤，确认新分支可见。

## 5. 守卫与生成器（R4）

- `gen_formula_meta.CONFIGS` 补 J1/J2/K1~K13：照 G 系写法，`subject_scan_pattern` 用
  宿主数字边界防呆（`GtK1*` 先命中 `GtK10` 的教训——K1 扫描不得吃 K10~K13）。
  J2 宿主在 `components/workpaper/j2/`，J3 无组件不登记。
- parity 守卫升级：J1/K1（大科）先接 `standard_suite`（照 G1/H1 样板：CONFIGS/FORMULA_PIN/
  roster/bindings/backend_owned/source_identifier_problems/realtime_reason_problems 全判据），
  其余科目按科逐个升（波次 5 批量）。K1 103 条 PIN 工作量大，允许波次内先升 J1 打样、
  K1 PIN 以「无绑定态反向断言」过渡。
- 反向断言入骨架（rollout 复盘 P1-③）：键清单非空 ⇒ BINDINGS∪CHECK_BINDINGS∪REALTIME = 全部 meta id。
- `k8-4.use-k8-cross-sheet` source 修复：改 `useK8CrossSheet.ts` JSDoc → `gen --write`。

## 6. 数据事实（波次 1 复核基线，2026-12-18 现扫）

- wp 域值来源 J/K = **0 键**（写入方从未存在，非丢失）。
- 🔴 但 `formula_push_rules.json` 已有 J/K 规则 30+ 条（见 §2.2 首段）：J1/J2/K1~K13 `tb_amount` +
  K1 detail_combo×8 / audited_total×3 + K2~K7 audited_total 系列 + note.main 系列——
  真库 checklist_responses 的 J/K 响应值部分即由该链路写入，非全部手输。
- checklist_responses（未删 wp）：J1 12 / J2 7 / K1 60 / K2 35 / K3 16 / K4 6 / K5 10 /
  K6 9 / K7 9 / K8 7 / K9 10 / K10 12 / K11 7 / K12 8 / K13 7。
- K1 条目分布：审定/未审标量（audited-net、baddebt-r*-unadj 等）+ `K1-2-detail-rows` 行清单 +
  note 行；K2 有 `K2-1-rows` 与逐行 begin/unadj 键；K9 有 `K9-1-rows` / `K9-1-audited-total`。
- 真实项目（重药安徽 0ec33ac9）J/K 值来源 0 键属预期（写入方未建），刷新后复扫待授权。

## 7. 风险与约束

1. **混合文件并发**：`checklist_value_sources.py` / `table_linkage.py` / `refresh.py` /
   `formula_subjects.py` 均可能有并发会话 hunk，提交按 hunk 挑（暂存档→add→还原法）。
2. **行数门**：`checklist_value_sources.py` 2026-12-18 现扫 **708 行**（上限 800；此前 817/800
   超线系 h-cycle 并发块已回落，但 J/K 逻辑仍全进伴生、主文件只加 elif）；`_impl.py` 现扫
   **1881 行**（上限 2000）只加方法壳（≤40 行），超限部分进 `_jk_checks.py`。
3. **K7 撞键**：写入方与推送读侧共用 `K7-1-audited-total`，写入方跳过、绑定可登记（同键同口径）。
4. **行清单派生值**：必须与前端同式现算（D5-2 教训），口径不一致宁可不记。
5. **宁缺勿造**：真库无记录的键不登记绑定；守卫夹具从共享库现扫生成，禁手抄。
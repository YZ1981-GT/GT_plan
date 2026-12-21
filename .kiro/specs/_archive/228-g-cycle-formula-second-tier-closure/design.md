# 设计：G 循环公式管理第二档收口

> spec 铁律「设计阶段必做现状 grep 确认」：以下锚点 2026-12-17 现扫（HEAD = 053adee09 / v1.0.587 之后），证据 `tmp_g_formula_review/scan_g*.py` 与 `REPORT.md`。实施时若与本文数字不符，**以开工时现扫为准并回写本表**。

## 0. 现状确认表

| 项 | 现扫结论 | 对本设计的影响 |
|---|---|---|
| 元数据 | `formula_meta/g*.json` 14 科 280 条（G1 26 / G2 22 / G3 13 / G4 27 / G5 21 / G6 12 / G7 68 / G8 17 / G9 11 / G10 16 / G11 13 / G12 10 / G13 11 / G14 13）；category 分布 计算 162 / 取数 44 / logic_check 74；`expand` 全空；`note.*` 仅 2 条（g1 note.source、g14 note.g14-ecl-cross-ref） | 勾稽候选池 = 74 条 logic_check + 取数类里的 tb-check 型 |
| 值绑定 | 14 个 `g{c}_value_bindings.py`：BINDINGS=() / CHECK_BINDINGS={} / REALTIME=280（逐科 1:1 对账） | 从零建，无重叠裁决 |
| 值来源库 | `formula_value_provenance` wp 域 G 系 0 键；14 个夹具 `value_source_keys/g*.txt` 全空 | 写入方先建、键后扫 |
| `checklist_value_sources` | 无 G 分支；主文件 817 行（工作区含并发 hunk，HEAD 约 591+）已逼近/超 800 门 | 🔴 G 写入方一律伴生模块 |
| 审定表键声明 | `balance_adj_extract.AUDITED_SOURCES` 已声明 G1~G10：G2/G3/G4/G5/G9/G10 有可消费键（结论列 `G{c}-1-adjudicated-amount`）；G1/G6/G8 = Unavailable（前端科目码错配 / 回写覆盖缺陷，见 §8.1） | R2.5 首批做六科；三科缺陷记录不修（前端零改动约束） |
| 前端持久化 | `*-rows` 条目真实存在且真库有样本：`G6-1-rows`（宿主+adjustment composable 双写）、`G7-2-rows`（G7TabDetail 746 行）、`G4-3-rows`、`G5-2/4/11-rows`、`G7-4/5/6/8/9/10/12/16/17-rows`（g7DisclosureCrossSheet 夹具证实结构）、`G1-note-soe-rows`、`G6-disclosure-listed/soe-rows`、`G11-adj-rows`（真库 2480 字符）；G1~G14 responses 条目 10~21 条/科（多为录入项） | R2 盘点按这些条目展开 |
| 门禁 | `consistency_gate/_impl.py` 1965 行（逼近 2000 软限）；🔴 **已有旧 G 三角勾稽** `check_g_cycle_triangle_reconciliation`（VR-G7-01/G11-01/G1-01/G14-01，blocking，读体系 A `parsed_data`，经 `_cycle_checks.py` mixin 暴露）；无「读公式中心产出」的 G 分支 | R4 需旧勾稽裁决（D4 先例）；`_impl.py` 新增一律进伴生、退役删函数体降行数 |
| 守卫 | 14 个 parity 守卫全部 3 用例假绿态（import 了 standard_suite/SuiteData 但零调用）；**g1 有重复 `test_roster_matches_host_dispatch_keys`（117/147 行）** | R0 先清重复再接线 |
| 生成器 | `gen_formula_meta.CONFIGS` 仅 D1~D7/E1/F1~F5；G 系不在（rollout 备注「GenConfig 全齐」不实——批 3 半成品回退后未重落） | R1 补 CONFIGS |
| 已知数据缺陷 | HANDOFF3 探针：幽灵条目（G1-12→真实在 G1-11/G1-2、g1-3 applyAdjustmentWriteback、G1 附注 symbol 等）；NO_COMPUTATION 伪证 ~33 张（G1 5/G2 3/G4 3/G5 6/G6 10/G8 2/G9 2；漏条目 G1-11/G8-6/G9-3/G9-6）；PIN 4 条定位失败（detailCrossVariance/G11_ACCOUNT_CODE/G12_ACCOUNT_CODE/detailMismatch） | R0.4/R0.5 修，不许放宽断言 |
| `realtime_reason_problems` | 骨架判据已有但**未提交**（工作区 hunk，D2/D3 会话产物）；G 系 280 条 REALTIME 理由现扫已是平实中文 | R3.5 接线防回潮，以判据入库为前提 |
| 真实项目 | G 底稿全项目存在（【测试】安徽/重药安徽/宜宾/和平各 89 张）；重药安徽只读核查已授权 | R5.2/R5.3 宿主选定 |
| 并发占用 | `formula_subjects.py` 有 D5/D7 并发脏 hunk；`_impl.py` d-cycle 波次 4 会话在改 | 🔴 G 提交按 hunk 挑；门禁走独立伴生不碰 `_impl.py` 主体（只加一处调用） |

## 1. 架构与文件清单

```
backend/app/services/formula_hub/
  checklist_g_details.py             新建（R2）：G 系逐表/聚合值来源记录（伴生，行数自负）
  checklist_value_sources.py         只动：G 分支入口 + prune 补 G 条目清单（≤30 行）
  g1_extra_checks.py（按需 g4/g5/g6/g13/g14…） 新建（R3）：勾稽 + subject_checks
  g{c}_value_bindings.py             只动：BINDINGS +n / CHECK_BINDINGS +m / REALTIME −(n+m)
  value_source_field_names.py        只动：新字段中文名（🔴 先 grep 同键，D4 重复键教训）
  formula_subjects.py                只动：SUBJECTS["G{c}"] 加 check_producer（混合文件挑 hunk）
backend/scripts/gen/
  gen_formula_meta.py                只动：CONFIGS 追加 G1~G14 十一条目（🔴 追加段勿落 if __name__ 之后）
backend/app/services/consistency_gate/
  _g_checks.py                       新建（R4）：G 勾稽消费（只读 subject_checks）
  _g_gate_mixin.py                   新建（R4）：@_guarded 方法挂 mixin
  _branches.py                       只动：补 G 分支（每科目 4 态）
  _impl.py                           只动：run_all_checks 加一次 checks.extend(await self.check_g_hub(...)) + import
backend/tests/formula_management/
  test_g{1..14}_surfaced_catalog_parity.py  只动：清 g1 重复 def + 接 standard_suite + 修数据缺陷
  test_g1_extra_checks.py 等          新建（R3）：照 D5/D6 样板（三态/容差/方向/变异）
  test_g_gate_branches.py            新建（R4）：分支 + observe/enforce + 白名单
backend/tests/fixtures/value_source_keys/
  g{c}.txt                           真实落库后现扫刷新（禁写死）
audit-platform/frontend/（仅 JSDoc，零逻辑改动）
  g{c}FormulaSheets.ts / 宿主.vue    @sheet 归属修正（幽灵条目）
  useG*.ts 等                        @source 函数名挪结尾括号组（模块名清理）
```

**前端逻辑零改动**；JSDoc 标签改动后必须 `gen_formula_meta --subject G{c} --write` 重生成 + `--check` 复核。

## 2. R0 守卫接线细则

接线样板 = D5/D6 已接先例：在本地用例后插

```python
globals().update(standard_suite(SuiteData(
    cfg=CFG, formula_pin=FORMULA_PIN, roster=_roster, bindings=SUBJECT_BINDINGS,
    pin_exempt=PIN_EXEMPT, host_sheet_keys=_host_dispatch_keys(), read=_read,
)))
```

（SuiteData 具体字段以 `subject_guard_suite.py` 现行为准——D5 接线是最近样板，G1 现有 CFG/FORMULA_PIN/PIN_EXEMPT/_EXTRA_HOST_KEYS/_HOST_ONLY_KEYS 数据表已齐备可直接喂。）

顺序：先 g1 试点接线 → 修 `_b3_g1_run.txt` 17 红 → 全绿后批量接 g2~g14。每科接线暴露的红按 R0.4 三选一处置；**「接线即回退」不允许**——回退 = 假绿残留。

## 3. R2 值来源盘点法（实施第一步，产出对账表后停一次等确认）

对每个 `*-rows` 持久化条目做四列对账：

| 列 | 内容 |
|---|---|
| 条目 | `checklist_responses.item_id`（如 G7-4-rows） |
| 元数据 id | g{c}.json 里依赖该表数据的条目 id |
| 前端权威式 | 逐条读前端计算函数（引擎文件 + composable），抄公式与容差 |
| 可复算性 | 后端能按 responses 原文复算 ⇒ A 类可转正；仅前端派生显示 ⇒ B 类留 REALTIME |

优先级（照 H spec R2.5 同型）：**审定表键 > 明细表键 > 附注披露键**。审定表键口径**不自创**，直接消费 `balance_adj_extract.AUDITED_SOURCES` 已声明条目（G2/G3/G4/G5/G9/G10 六科有键；G1/G6/G8 Unavailable 见 §8）；`g_cycle_adjudication_prefill` 四表带入只是底稿数据来源、不是值来源写入方。G7 系列条目最多（9 张表 persist）放第二批。

伴生模块接口照 F 循环注册表或 D6 伴生：`records(wp_id, responses) -> list[Record]` + `prune_items() -> list[str]`；`checklist_value_sources.records()` 加 `elif wp_code.startswith("G")` 分支转发。写入挂钩走 `linkage` 链路（统一刷新 link_workpapers 步）——G 系目前无 linkage_g*，**新建 `linkage_gcycle.py` 或并入现有 table_linkage 分派**，实施时按现扫描描入口定（D3/D5 先例：save_and_prune 挂钩）。

## 4. R3 勾稽候选与口径纪律

候选池 = 74 条 logic_check 中「两侧数据都在后端可算」的。首批建议（按数据链就绪度排序，最终以盘点为准）：

| 科目 | 候选 check_id | 口径来源（实施时逐条读前端钉死） | 容差（已知线索） |
|---|---|---|---|
| G1 | `g1.tb_diff`（G1-1 审定合计↔TB） | G1TabAdjudication `trialBalanceDiff = totalRow.closingAudited − trialBalanceAmount`（试算表数是用户录入/带入的 ref，非事件链）；🔴 不要用 `adjudicated-amount` 事件链做锚点（G1 科目码 1101/1501 双源冲突致事件从未写入，见 §8.1） | 逐条核 |
| G1 | `g1.voucher-balance`（G1-13/G1-3 借贷平衡） | isDebitCreditBalanced，`< 0.005` 严格小于（D4 先例：100−100.005 边界用 0.01 用例） | 0.005 |
| G4 | `g4.balance-tolerance` | G4-3 balance-tolerance 前端式 | 逐条核 |
| G5 | `g5.tb-check` | G5-1 tb-check | 逐条核 |
| G6 | `g6.balance-tolerance` | G6-4 | 逐条核 |
| G13 | `g13.fv-cross`（G13-2 公允价值变动↔G1-6/G8-4 交叉） | g13-2 is-bs-fv-reconciled / is-pl-reconciled | 逐条核 |

纪律（D7 教训原文）：动手前逐条读前端源码核实两侧取数与容差；容差逐条不同不抽单一常量；三态（数据不足不产出）；金额 round 2；`warn=False`；diff 符号 =「本表 − 对方」。

## 5. R4 门禁设计

- 伴生 `_g_checks.py` 只读 `subject_checks` 产出（与 `_d1_checks` 同型），不重复计算。
- blocking 白名单初版只放「产出方已稳定入库」的金额勾稽条目（建议：tb_diff 类、voucher-balance 类）；**必须真库演练校准**（D1 教训：回滚事务内走完写后核验）。
- `_impl.py` 只加一处 import + 一行 `checks.extend(...)`（该文件 1965 行逼近 2000 软限，禁止在主体新增逻辑）。
- **旧 G 三角勾稽裁决**（`_impl.check_g_cycle_triangle_reconciliation`，4 条 VR-G*）：随波次 5 逐条处置——新勾稽覆盖的退役（删函数体 + `_cycle_checks.py` mixin 行 + 测试），未覆盖的（VR-G7-01 权益法、VR-G11-01 跨循环汇总、VR-G14-01 减值汇总——第一批勾稽不做这些口径）保留并在注释注明「待 g{c}_extra_checks 承接」；裁决表落 `tmp_g_formula_review/GATE_RETIRE_TABLE.md`。
- `_branches.py` 每科目 4 态分支（nodata/未编制/空产出/exception），命名照 D1/D4 一致。
- dashboard `_infer_cycle_from_check` 前缀归集：确认 "G" 前缀已覆盖（D1→D 映射先例），不覆盖则补一行。

## 6. 波次划分（tasks 对应）

1. **波次 1（R0）**：清 g1 重复 def → g1 接线试点 → 修 17 红 → 批量接 g2~g14 → 全绿 + 双变异。
2. **波次 2（R1）**：CONFIGS 补 G → `--check` 覆盖 → 棘轮核对。
3. **波次 3（R2）**：盘点对账表（**停下等用户确认**）→ 伴生写入方 → BINDINGS 登记 → 夹具现扫 → 真库刷新验证。
4. **波次 4（R3）**：勾稽伴生 + CHECK_BINDINGS + check_producer + 守卫 + 变异。
5. **波次 5（R4）**：门禁伴生 + 分支 + 真库演练校准 + dashboard。
6. **波次 6（R5）**：回归差集 + 浏览器实测 + 真实项目只读核查 + 提交推送。

## 7. 混合文件与提交纪律

- `formula_subjects.py`：当前有 D5/D7 并发 hunk ⇒ 「暂存档2版本→add→还原工作区」法只挑 G hunk（D4/D5 先例）。
- `meta_parity_skeleton.py`：`realtime_reason_problems` 是未提交 hunk（D2/D3 会话）⇒ R3.5 接线前确认该判据已由归属会话提交，未提交则本 spec 只登记依赖不代提交。
- `checklist_value_sources.py`：G 分支入口 ≤30 行，若与并发 hunk 混合按同法挑。
- 提交推送：分离头 worktree + `push_version.py`（主树脏文件多时 pre-push 会拒）；INDEX 统计行 Active +1 需单独 chore 提交（三坑先例）。

## 8. 风险与开放问题

1. **G1 科目码双源冲突（2026-12-17 二次核实，已从「疑点」升级为「已坐实的前端缺陷」）**：`useG1Adjudication` 从 `g1AdjudicationItems` 引 `G1_ACCOUNT_CODE`（= `g1AccountScope.G1_GROSS_FALLBACK_STANDARD = '1101'`），而 `useG1Disclosure` / `useG1Adjustment` 各自硬编码 `G1_ACCOUNT_CODE = '1501'`——同名常量双源不同值。`balance_adj_extract` 已据此把 G1 登记为 `Unavailable`（「宿主只收 1501 事件、审定表发 1101，`G1-1-adjudicated-amount` 从未写入」）。**对本 spec 的影响**：①R3 勾稽 `g1.tb_diff` 若以审定发布事件为锚点会恒不产出 ⇒ 锚点改用 `G1-1-rows` persist 或 responses 审定数，不依赖事件链；②`g1-1.trial-balance-diff` 的 PIN 文字「试算平衡表数(1501)」是元数据 source 里的旧文案（运行时取 `trialBalanceAmount`，与 1501/1101 无关），PIN 本身钉的是代码片段、不受科目码影响，但**文案里的 1501 是否要改为 1101 属前端 JSDoc 修正**，与 R0.4 source 清理同批处理；③修前端常量统一属前端逻辑改动、超本 spec 硬约束 ⇒ 记录缺陷、另请用户拍板。
2. **G6 同款科目码错配**：`balance_adj_extract` 记「前端发布 1505 vs 宿主监听 1503」⇒ G6 审定表键同样 Unavailable，R2 首批不含 G6 审定表（G6-4 余额容差勾稽仍可做，走明细键）。
3. **G8 审定合计被覆盖**：`g8CrossHelpers` 把审定合计覆盖成单行金额 ⇒ G8 审定表键不可信，首批不做。
4. **G6-1-rows 双写**（宿主 saveImmediate + useG6MainAdjustment 两处 persist 同 item_id）：写入方消费时以 responses 现值为准即可，但盘点时要确认两处写的是同一结构。
5. **骨架判据未提交依赖**：`meta_parity_skeleton.realtime_reason_problems` 现扫确认**仍是工作区未提交 hunk**（19 行新增，D2/D3 会话产物）⇒ R3.5 接线以其入库为前提；未入库则降级为「登记依赖 + 本 spec 内不代提交、不重复建」。
6. **与并发会话的文件竞争**：`formula_subjects.py` / `checklist_value_sources.py` / `d5_value_bindings.py` / `d7_value_bindings.py` / `meta_parity_skeleton.py` 均有并发脏 hunk（2026-12-17 现扫）；`_impl.py` / `_branches.py` 正被 d-cycle 波次 4 会话改动 ⇒ 波次 5 动手前先看该会话是否已提交；若已提交，`_g_checks` 挂 mixin 的写法直接抄最新样板。
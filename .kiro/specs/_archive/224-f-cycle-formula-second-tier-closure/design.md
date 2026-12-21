# F 循环公式管理第二档收口 — 设计

## 1. 总体架构：全部走既有扩展点，零新机制

F 循环的公式链路骨架（第一档）已就位，本 spec 只往四个既有扩展点填内容：

| 扩展点 | 现状 | 本 spec 动作 |
|---|---|---|
| `f_cycle_registry.F_CYCLE_MODULES` | F1/F2/F3 三行 | +2 行（F4/F5 伴生模块） |
| `formula_subjects.SUBJECTS["Fx"].check_producer` | F 系全 None | 五科指向 `f_extra_checks:subject_checks` |
| `fx_value_bindings.CHECK_BINDINGS` / `BINDINGS` | F 系空 | 勾稽映射 + R4 转正绑定 |
| `consistency_gate/_branches.py` + `_impl.py` | D1/D4/E1 分支 | +F 系分支（伴生实现 + 方法壳挂 _impl） |
| `qc_vr_heatmap._CYCLE_CHECK_MAP["F"]` | 只有旧 `check_f5_f2_triangle_reconciliation` | 追加新检查名（新旧并存） |

主模块 `checklist_value_sources.py` / `refresh.py` / `table_linkage.py` 经注册表自动覆盖 F4/F5，**零改动**（F 分支代码 2026-12 已通用化）。

## 2. R1 写入方设计（checklist_f4_sources / checklist_f5_sources）

### 2.1 模块契约（照 checklist_f1_sources.py，范式铁律）
```python
Record = tuple[str, float, list[dict], str, str]   # (item, value, provenance, label, row_label...)
def records(wp_id, responses) -> list[Record]
def prune_items() -> list[str]
```
- 导入顺序铁律：先主模块（`checklist_value_sources._amount_atom` / `checklist_aggregates._emit`）后伴生，不重排（f2_sources 文件头有详注）。
- 只依赖 `f_cycle_common.js_round2` + `formula_push.js_compat.parse_num`，不 import 前端。
- 行读取 `_rows()`：remark JSON 解析、裸数组/嵌套两种形状兼容照 f2；空白判定 `_is_blank_*` 按「全部数值字段为 0 且名称空」；`__` 前缀 rowId 与 `_is_summary_row` 跳过。

### 2.2 F4 候选表（实施第一步：逐条核实前端落库条目名与 recalc 权威函数，产出对账表后再写码）

🔴 落库条目名以**前端源码 STORAGE_KEY 常量现扫为准**（2026-12-17 已核一批，下表「条目名」列），不要凭表号猜——F5 三个旧稿就把条目名写错过（`F5-2-rows` 实为 LEGACY 键，现行键是 `F5-2-monthly-rows`）。

| 表条目（现扫核实） | 前端权威 | 派生字段（预期） |
|---|---|---|
| `F4-2-rows` 明细 | `useF4Detail`（enrichRow 类；`useF4Adjudication.ts` 也持同键） | 期初审定 / 期末余额 / 期末未审 / 期末审定（四列同 F1-det-rows 形态；注意 `useF4Adjudication.ts` L347-380 有多字段回退链 `closingAdjusted ?? adjustedBalance ?? auditedBalance`，写入方须同链） |
| `F4-1-adj-nature-rows` / `F4-1-adj-aging-rows` 审定表两分类 | `useF4Adjudication` | 两分类逐行审定合计（R2 的 f4.cross_check 数据源；若逐行明细不入库只入合计，则本表可跳过、cross_check 改从合计行取） |
| `F4-3-rows` 调整分录（`F4TabAdjustment.vue`） | 同 Vue 内 recalc | 逐行借/贷（R2 的 f4.balance_check 数据源；同 D4-4/D7-3 借贷平衡先例） |
| `F4-5-rows` 长期挂账 | `useF4LongOutstanding` | 逾期账龄分组金额 |
| `F4-6-rows` 关联方 | `useF4RelatedParty` | 期末余额 / 占比 |
| `F4-9-rows` 供应商融资 | `useF4SupplierFinancing` | 低优先，对账表判定是否纳入 |

🔴 已知陷阱（来自 f4_value_bindings.py 文件头）：F4 没有独立 `f4_value_sources`，`checklist_responses` 里 F4 现只有 `F4-1-tb-amount` 一项——**先确认哪些表真会落 responses**（读前端保存链路），只对确会落库的表写记录器；不会落库的表建了也永远空跑 = 假工程。

### 2.3 F5 候选表（条目名为现扫核实后的现行键，括注 LEGACY 键仅作旧数据兼容参考）

| 表条目（现行键） | 前端权威 | 派生字段（预期） |
|---|---|---|
| `F5-2-monthly-rows` 月度明细 | `useF5MonthlyDetail`（`F5-2-rows` 是 LEGACY 键） | 逐行审定金额（m1..m12 + 合计） |
| `F5-3-other-cost-rows` 其他业务成本 | `useF5OtherCost`（`F5-3-rows` 是 LEGACY 键） | 逐行审定金额 |
| `F5-7-cost-rollforward` 成本倒轧 | `useF5CostRollforward`（注意无 `-rows` 后缀） | 倒轧各行审定值 |
| `F5-4-rows` 调整分录（`F5TabAdjustment.vue`） | 同 Vue 内 recalc | 逐行借/贷（R2 的 f5.balance_check 数据源） |
| `F5-1-adj-main-rows` / `F5-1-adj-other-rows` 审定表 | `useF5Adjudication` / `useF5CrossSheet` | 低优先，对账表判定 |

同样先核实落库条目名（`phase5_f5_*` 同步产物是否写 checklist_responses）与 LEGACY 旧键是否需要兼容读取（F2 写入方对旧版数组形状的做法可参照：只认新形状、宁缺勿造）。

### 2.4 夹具与绑定
- 录入样例数据 → 统一刷新 → 现扫 `value_key LIKE '%F4-%' / 'F5-%'` → 写 `tests/fixtures/value_source_keys/f4.txt` / `f5.txt`。
- 绑定登记：`f4_value_bindings.BINDINGS` / `f5_value_bindings.BINDINGS` 增 EACH_ROW 条目（`labels_source=False`，unit 缺省金额；比率类字段用 `unit="ratio"` 且落库为小数比率——D4 建议 1 教训），对应 id 从 REALTIME 删除。
- ⚠️ Python 字典字面量重复键静默覆盖教训：往 `value_source_field_names.py` FIELD_NAMES 加条目前先 grep 同键。

## 3. R2 勾稽设计（f_extra_checks.py 单模块管五科）

### 3.1 模块骨架（照 d6_extra_checks.py）
```python
CHECK_TB_DIFF_F1 = "f1.tb_diff"; ...
EXTRA_CHECK_IDS = (...)
def subject_checks(entries, tb_rows) -> list[dict]: ...   # check_producer 出口
```
- 每条勾稽 = 独立函数（一致 → dict 含 status=pass / 不一致 → fail + 差额 / 任一侧缺数据 → **不产出**，三态静默）。
- 产出 dict 结构照 d6（id/label/warn/detail），`warn=False`（金额型）。

### 3.2 口径钉死流程（每条勾稽实施前必做，产出记录写进 tasks 备注）
1. 读前端页面判定代码（F1TabDetail tb-check 行 / F3Adjudication / F4Adjudication / F5Adjudication 的 balanced 计算），抄下：比较双方、方向（谁减谁）、容差字面量、显示文案。
2. 数据侧确认：entries 侧从 `d{x}_extra_checks` 已入库的值键取（R1 依赖）；tb 侧从 `tb_rows`（推送同款 code_note_rows）按科目号取。
3. 测试三例 + 变异（方向反转/容差改大）打红。

### 3.3 借贷平衡类统一口径
- F1-3 / F3-3 / F4-3 / F5-4 平衡检查同 D5/D7 先例：Σ借 − Σ贷，`abs(diff) < 0.01`（D7 先例）或 `< 0.005`（D4-4 先例）——**逐科照该科页面 PIN**，不统一抽常量；浮点事实：100−100.005 双精度差 < 字面量 0.005，边界用例须用 0.01 级差异。
- 数据从 responses 的借/贷条目取（2026-12-17 现扫已核实条目名，实施时再核行内字段名与容差字面量）：F1=`F1-aje-rows`（debitAmount/creditAmount，`f1/F1TabAdjustment.vue`，isBalanced 判定在 composable）、F3=`F3-3-rows`、F4=`F4-3-rows`（`f4-accounts-payable/F4TabAdjustment.vue`）、F5=`F5-4-rows`（`f5-cost-of-sales/F5TabAdjustment.vue`）。
- F4 交叉验证 `f4.cross_check`（新增候选）：前端 PIN 已核实——`useF4Adjudication.crossCheckPassed` = 期初段与期末段两个 |性质合计−账龄合计| 均 < `BALANCE_TOLERANCE`=0.005（两段 AND）；数据条目 `F4-1-adj-nature-rows` / `F4-1-adj-aging-rows`（两表均落 responses，不依赖 R1）。

### 3.4 登记
- `formula_subjects.py` 五科 check_producer 补一行字符串（该文件是并发热点，改前查 mtime + 提交时挑 hunk）。
- 各科 `*_value_bindings.py`：CHECK_BINDINGS 增映射、REALTIME 删对应 id。

## 4. R3 门禁设计（consistency_gate）

### 4.1 文件
- `_f_cycle_checks.py`：`collect_f_cycle_checks(entries, tb_rows)` 逐科懒加载 check_producer；四态（无底稿/未编制/空产出/异常）语义照 `_d1_checks.py` / `_d4_checks.py`。
- `_f_cycle_gate_mixin.py`：`@_guarded("f_cycle_hub_checks")` 的 `check_f_cycle_hub`，装配照 `_d1_gate_mixin.py` / `_d4_checks.py`（D4ChecksMixin 样板）。
- 🔴 **`_impl.py` 挂载方式（现扫修正）**：`_impl.py` 现 1965 行 / 119KB。照 D4 先例——**方法壳写在 `_impl.py`**（约 20~30 行：`@_guarded` 装饰 + 签名 + 分支 ID 字面量 + `run_all_checks` 挂一行 + 调伴生取数组装）。分支 ID 字面量**必须留在 `_impl.py`**（AST 双射守卫只扫 `_impl.py`）。旧稿「增量 ≤5 行」不成立，按 D4 实际形态执行。
- `_branches.py` 加 `f_cycle_hub_checks.*` 分支；`qc_vr_heatmap._CYCLE_CHECK_MAP["F"]` 追加新检查名（保留旧 `check_f5_f2_triangle_reconciliation`）。
- `_gate.py` 组合类追加 `FCycleChecksMixin`。

### 4.2 与体系 A 旧检查的关系（新增）
- F 循环**已有**旧检查 `check_f5_f2_triangle_reconciliation`（4 条 VR：VR-F5-01 营业成本三角勾稽 blocking / VR-F5-02 毛利率波动 / VR-F2-01/02 存货比率，数据读各底稿 parsed_data，规则 JSON 在 `backend/data/f_cycle_validation_rules.json`）。
- 本 spec 新接的是**体系 B**（消费公式中心勾稽产出，与推送同一 check_producer），两套数据源不同 ⇒ **并存、旧分支不退役**（退役属旧 VR 规则治理域，需另裁并处理 `test_f5_validation_rules.py` 等守卫）。
- 热力图 `_CYCLE_CHECK_MAP["F"]` 从 `["check_f5_f2_triangle_reconciliation"]` 改为 `["check_f5_f2_triangle_reconciliation", "check_f_cycle_hub_checks"]`；`test_consistency_display_snapshots.HEATMAP` 同步核对。

### 4.3 blocking 白名单（V217 体系，初版候选）
- 初版只放：`f1.tb_diff`、`f3.tb_diff`、`f4.tb_diff`（金额勾稽、写入方稳定后）；`f4.cross_check` 视波次 2 钉死口径后决定是否入列。
- 🔴 校准强制项：【测试】安徽 64a7549f 回滚事务内跑完整门禁，落盘五科产出与判定到 `tmp_f_cycle_gate/`；逐条确认「构造不一致数据 ⇒ 该项真进 blocking 列表」。判据不过 ⇒ 门禁不算接完。

## 5. R4 转正操作序列（零代码，测试操作）

1. 浏览器/接口在【测试】安徽 F2 底稿 `F2-47-rows` / `F2-3-rows`、F3 底稿 `F3-2-rows` / `F3-4-rows` 录入含金额的样例明细（照 f1 夹具数据形态）。
2. 触发底稿保存（on_f_saved 自动记）或统一刷新「底稿表间关联」步骤。
3. 现扫真库键 → 补夹具 f2.txt / f3.txt → `f2/f3_value_bindings.BINDINGS` 增 EACH_ROW → REALTIME 删对应 id → 守卫绿。
4. 若某表录不进数据（前端限制），如实记录「无法转正」原因，不算失败。

## 6. 测试与验证策略

- 新守卫 4 文件（f4/f5 sources + f_extra_checks + gate 分支）；既有守卫零回归。
- 回归选集：`tests/formula_hub` + `tests/formula_management` + consistency_gate 全套；隔离库跑法（DATABASE_URL 设不存在库名，pg_only 显式开）；基线差集按违规集合比对。
- 真库验证：【测试】安徽统一刷新 + 回滚事务门禁演练；真实项目只读核查（已授权口径）确认 F4/F5 键产出后可顺带看真实项目 0 键是否变化。
- 浏览器实测：【测试】安徽 F1/F4 公式中心对话框打开、勾稽条目显示（无头脚本，防并发会话抢 MCP 浏览器）。

## 7. 实施顺序与依赖

```
波次1: R1 F4/F5 写入方 + 夹具 + 绑定（不依赖其他）
波次2: R2 勾稽（依赖波次1入库数据；F1 现有 6934 键可先行）
波次3: R3 门禁（依赖波次2）
波次4: R4 F2/F3 转正（可与波次2并行，纯操作）
波次5: R5 全量回归 + 真库演练 + 浏览器实测
波次6: 提交推送（只挑本批文件；INDEX 登记）
```

## 8. 并发红线

- 不碰 D 系文件（`_d_cycle_checks.py` / d5/d7 未提交产物属并发会话）；`formula_subjects.py` / `checklist_value_sources.py` / `value_source_field_names.py` 是混合热点，提交按 hunk 挑（暂存档法）。
- 开工前查 `d-cycle-formula-second-tier-closure` 会话是否仍活跃（其波次 4 门禁与 R3 同域，若对方在建 `_d_cycle_checks.py`，本 spec 的 `_f_cycle_checks.py` 保持独立文件不合并）。
- 共享库写操作（统一刷新）只在【测试】安徽做；跑测试前清 shell 残留 DATABASE_URL。
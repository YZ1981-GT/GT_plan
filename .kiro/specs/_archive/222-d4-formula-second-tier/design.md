# D4 公式管理第二档：后端勾稽伴生模块 + 截止日持久化（设计）

> 现状事实全部于 2026-12-16 现扫核实（行号以当日工作区为准，实施时如有漂移以代码为准）。

## 1. 现状地图

### 1.1 D4 公式中心链路（第一档已建，本 spec 只动第二档层）

- 元数据 `backend/data/formula_meta/d4.json` 57 条（生成器 `gen_formula_meta.py` `GenConfig["D4"]`，
  标签源 `D4FormulaSheets.ts` 体系）。
- 绑定 `backend/app/services/formula_hub/d4_value_bindings.py`：`BINDINGS` 14 个 meta_id、
  `CHECK_BINDINGS = {}`、`REALTIME` 43 条；三集合须两两不相交且并集 = 元数据全集（parity 守卫
  `meta_parity_skeleton.binding_completeness_problems`，D4 接线在
  `tests/formula_management/test_d4_surfaced_catalog_parity.py` + `subject_guard_suite.py`）。
- `formula_subjects.SUBJECTS["D4"]` **没有 `check_producer`**（默认 None）⇒ `tier_a.entry_checks`
  对 D4 恒返空。D5 样板：`check_producer=f"{_HUB}.d5_extra_checks:subject_checks"`
  + `tests/formula_hub/test_d5_extra_checks.py` 钉 `CHECK_BINDINGS` 值 ⊆ `EXTRA_CHECK_IDS` 且双向相等、
  「既有勾稽又留 REALTIME」打红。

### 1.2 勾稽产出机制（复用，不改）

- `formula_push/bindings/tier_a.py entry_checks(entries)`：按 `SUBJECTS[wp_code].check_producer` 懒解析，
  `tb_rows` 与 `entry_warnings` 同一取法（`note_direct.code_note_rows`，试算表不可用 → None）；
  每项补 `wp_code` 进运行记录 `detail.checks`。
- 结果形状（D5 样板 `_quiet`）：`{check_id, ok, diff, message, warn: False}`；`warn=False` 不进推送告警。
- 勾稽签名限制（接入指南 G9）：`(entries, tb_rows)` 不带项目事实——本 spec 候选全部不依赖账龄段等
  项目事实，无此问题。

### 1.3 候选勾稽的数据可得性（现扫结论）

| 候选（meta_id） | 页面权威 | 左值来源 | 右值来源 | 判定 |
|---|---|---|---|---|
| `d4-2.tb-check` | `useD4RevenueDetail.verificationRow` | `D4-2-rows` 合计本期审定（未审+审计调整；写入方 `_aggregate_d4_walkthrough` 同口径分母已在算） | `tb_rows` 6001（`code_note_rows` 传入） | ✅ 两侧齐，做 |
| `d4-3.tb-check` | `useD4OtherRevenue.verificationRow` | `D4-3-rows` 同上 | `tb_rows` 6051 | ✅ 两侧齐，做 |
| `d4-1.main-cross-validation` | `useD4Adjudication.mainCrossValidation` | D4-1 主营小计行（`D4-1-adj-rows`，未审+AJE） | `D4-2-rows` 明细合计（`currentAudited` 优先，否则 未审+调整，`_aggregate_d4_walkthrough` 分母逻辑同型） | ✅ 两侧齐（均在 checklist），做；**小计行定位口径须在实施时逐字段核对 `sections` 的 subtotalRow 取法** |
| `d4-1.other-cross-validation` | 同上 | D4-1 其他小计 | `D4-3-rows` 合计 | ✅ 同上 |
| `d4-19` 折扣比例表级合计 vs 收入 | `D4TabDiscount` 有合计行 | `D4-19-rows` 折扣额 / 收入额 | 同表 | ⚠️ 两侧同表，勾稽价值低（页面自己就能看）；**默认不做**，实施核实后若发现独立口径再补 |
| `d4-4.balanced` 再登记勾稽出口 | `useD4Adjustment` | 第一档已做值绑定（`D4-4-rows:_aggregate:isBalanced` 等 4 键） | — | ❌ 不做：同 id 已有值绑定，再勾稽会撞「既有绑定又留勾稽」守卫；不平衡告警由页面发布门管 |
| `d4-23.revenue-invoice-diff` | 页面现算 | 两侧数据（D4-23 录入表） | — | ❌ 不做：录入表两侧无后端冗余口径 |
| D4-15/16/21 等检查表核对 | 页面逐行 | 检查表录入 | — | ❌ 不做：与 D1「检查表逐行现算」同理，后端没有同口径汇总记录 |

⇒ 首批勾稽 = **4 条**（D4-2/D4-3 试算表核对 + D4-1 双向交叉核对），全部 `warn=False`。

### 1.4 截止日持久化现状（缺口已精确定位）

- 前端：`D4TabCutoffForward.vue` / `D4TabCutoffBackward.vue`（`d4/inspection/`）L68
  `const cutoffDate = ref('2025-12-31')`；L395/L390 `el-input v-model="cutoffDate" @change=…`（触发 recalc）；
  `persistAll()` 只写 `D4-17-rows` / `-note` / `-conclusion` 三键（L226~228 / L225~227），截止日不落库。
- 后端消费侧**已就绪**：`checklist_aggregates._d4_cutoff_date(responses, item)` 读
  `D4-17-cutoff-date` / `D4-18-cutoff-date` 条目的 `_scalar_of`（remark 纯文本，空/非串 → None）；
  `checklist_value_sources.records` D4 分支对两表逐行调 `_compute_d4_cutoff_days(row, cutoff_date=…)`，
  无截止日整表不记。测试 `test_checklist_value_sources_d247.py` 已钉「显式落库 ⇒ 记天数 / 未落库 ⇒ 空」。
- ⇒ **缺口只有前端写入方一环**。后端零改动（这也是本 spec 不碰 `checklist_value_sources.py` 的原因，
  792/800 行）。

## 2. 设计

### C1 `d4_extra_checks.py`（新文件，预期 ~150 行）

照 `d5_extra_checks.py` 结构：

```python
CHECK_TB_6001 = "d4.tb_6001"        # d4-2.tb-check
CHECK_TB_6051 = "d4.tb_6051"        # d4-3.tb-check
CHECK_MAIN_CROSS = "d4.main-cross"  # d4-1.main-cross-validation
CHECK_OTHER_CROSS = "d4.other-cross"
EXTRA_CHECK_IDS = (CHECK_TB_6001, CHECK_TB_6051, CHECK_MAIN_CROSS, CHECK_OTHER_CROSS)

def subject_checks(entries, tb_rows):
    out = [tb_check(...), tb_check(...), cross_check(...), cross_check(...)]
    return [c for c in out if c is not None]
```

- **口径钉死**（对拍用例点名前端权威）：
  - 试算表核对：明细合计本期审定（未审+审计调整）− `tb_rows` 对应科目期末审定；`|diff| < 0.005` 一致；
    试算表没取到 / 无该科目行 / 明细无行 ⇒ None（不产出）。
  - 交叉核对：D4-1 小计行（未审+AJE）− 明细合计（`currentAudited` 优先，回落 未审+调整）；
    `|diff| > 0.005` 才 `ok=False`（与页面 `Math.abs(diff) > BALANCE_TOLERANCE` 同向）；
    小计行缺失 / 明细无行 ⇒ None。
  - 复用 `checklist_aggregates` 的 `_rows_of` / `_row_id` / `parse_num` 系纯工具（与 D5 复用
    `d5_adjudication` 同构），不复制解析逻辑。
- 结果 `message` 文案写明两侧数值，中文平实口吻。

### C2 登记链（3 个文件小改）

1. `formula_subjects.py`：`"D4"` 增 `check_producer=f"{_HUB}.d4_extra_checks:subject_checks"`，
   模块注释同步（现注释「D4~D7 无勾稽产出」要改成 D4 除外）。
2. `d4_value_bindings.py`：`CHECK_BINDINGS` 4 条映射；`REALTIME` 删同名 4 条
   （`d4-2.tb-check` / `d4-3.tb-check` / `d4-1.main-cross-validation` / `d4-1.other-cross-validation`）；
   `_DIFF` 模板注释相应修订。
3. 守卫：`test_d4_surfaced_catalog_parity.py` 如钉了 `CHECK_BINDINGS == {}` 或 REALTIME 条数（43），
   同步改；新建 `tests/formula_hub/test_d4_extra_checks.py`（照 `test_d5_extra_checks.py`）：
   - `CHECK_BINDINGS` 值 == `EXTRA_CHECK_IDS`（双向）；已勾稽 id 不在 `REALTIME`；
   - 每条勾稽三态（一致 ok=True / 不一致 ok=False+diff / 缺数 None）；
   - 口径对拍：手算样例钉「未审+审计调整」「currentAudited 优先」「0.005 边界（=0.005 不报、>0.005 报）」；
   - 引擎级 1 例：登记后 D4 进 `tier_a.entry_checks` 分派、结果带 `wp_code`（参照 `test_d1_push_run_checks.py`）。

### C3 截止日持久化（前端 2 文件）

- `D4TabCutoffForward.vue` / `D4TabCutoffBackward.vue`：
  - `loadData` / `loadNoteConclusion` 同批加读 `D4-17-cutoff-date`（`props.allResponses.get(...)?.remark`，
    合法 `YYYY-MM-DD` 才采纳，非法/空 → 保持现有默认 `2025-12-31`）；
  - 截止日 `@change` 处理器里走 `persistAll`，并把截止日写进持久化集合：
    `props.allResponses.set('D4-17-cutoff-date', {item_id: 'D4-17-cutoff-date', conclusion: null, remark: cutoffDate.value})`；
    `flushSave` 的 keys 数组同步补该键；
  - 🔴 **只在用户改动时落库**：初始加载与只读态不写（未改过 = 库里没有该键 = 后端整表不记，
    语义与现状「宁缺勿造」完全一致）；
  - 🔴 落库的是**用户当前看到并认可的输入框值**——不在 recalcAll 里回写。
- 守卫：D4 前端既有 `d4CutoffReturnWriteback.spec.ts` 同型追加 2 条（落库键存在 + 初始不写），
  该文件已是源码正则型守卫。
- 后端零改动；`prune_prefixes` 不动（`-cutoff-date` 不是值来源键，走 linkage 常规 responses 保存链，
  实施时确认 `useD4FormData.saveBatch` 对该 item_id 无白名单拦截）。

### C4 `d4-17/18.is-cross-period-*` 两条 REALTIME 的处置

截止日落库后，后端理论上可按 `isCrossPeriodForward/Backward` 同口径（`vd <= cd && dd > cd`）重算
跨期布尔。但它是**逐行布尔**、页面 recalcAll 即算即显，转值绑定要给每行产出记录——收益低。
**裁定：维持 REALTIME**，理由文本改为准确表述：

> 「跨期判定由页面按截止日与凭证/发货日期现算；截止日已随底稿保存，跨期天数见值来源」

（D4-36 的 `d4-36.is-cross-period-forward` 不同表不同数据源，**不动**。）

### C5 键清单与中文名

- 首批勾稽不新增写入方 ⇒ `fixtures/value_source_keys/d4.txt` 不变；
- 截止日落库后 `crossPeriodDays` 从「测试夹具可产生」变「真实可产生」，键形状不变
  （`D4-17-rows:{rowId}:crossPeriodDays` 写入方已存在），键清单不需要重采；
- `value_source_field_names.py` 已登记 `D4-17/18-rows.crossPeriodDays = 跨期天数`，无需改。

## 3. 测试与验证矩阵

| 层 | 用例 | 位置 |
|---|---|---|
| 勾稽纯函数 | 4 条 × 三态 + 口径对拍 + 边界 0.005 | `tests/formula_hub/test_d4_extra_checks.py`（新） |
| 登记守卫 | CHECK_BINDINGS↔EXTRA_CHECK_IDS 双向相等；REALTIME 无残留 | 同上 |
| parity | D4 全套（条数 57 不变、三集合划分变） | `test_d4_surfaced_catalog_parity.py` 改断言 |
| 引擎级 | 推送后 `detail.checks` 含 D4 条目 | `test_d4_extra_checks.py` 内 1 例 |
| 写入方 | 截止日显式落库 ⇒ 天数记录（已有）；未落库 ⇒ 空（已有） | `test_checklist_value_sources_d247.py` 不动 |
| 前端 | 截止日落库键 + 初始不写 | `d4CutoffReturnWriteback.spec.ts` 追加 |
| 回归 | formula_hub + formula_management 差集 vs HEAD 基线，新增红 = 0；行数门 | 任务 6 |
| 真库/浏览器 | 【测试】安徽：设截止日 → 保存 → 统一刷新 → 值来源 + 公式中心；控制台 0 error | 任务 7 |

## 4. 明确不做（防蔓延）

- 不改 `checklist_value_sources.py` / `checklist_aggregates.py`（行数近上限；消费侧已就绪）。
- 不动 D4-36（另一张截止测试表，数据在 `D4-36-data` dict-store，本 spec 范围外）。
- 不做 D4-19 表级勾稽、不为 `d4-4.balanced` 加勾稽出口（理由见 §1.3）。
- 不接 `consistency_gate` / 导出确认链（D1 域并发会话在做，口径先对齐再谈推广）。
- REALTIME 剩余 ~39 条不逐条转正（带值覆盖类工作，ROI 盘点归 rollout 批 8 或另立 spec）。

## 5. 依赖与衔接

- **第一档 7 文件未提交**（`checklist_aggregates.py` / `checklist_value_sources.py` / `d4_value_bindings.py` /
  `value_source_field_names.py` / `d4.txt` / `test_checklist_value_sources_d247.py` /
  `test_value_source_labels_chinese.py`）：本 spec 与它们在同文件上有交叠（`d4_value_bindings.py` 的
  CHECK_BINDINGS/REALTIME、`formula_subjects.py` 新增一行）。实施顺序：第一档先提交（等用户拍板时机），
  本 spec 在其后做；若用户要求一并提交则合并为一个交付单元，提交时都只挑各自文件。
- 与 `formula-center-subject-rollout` 批 3~7（G~N）无关，可并行。
- 与 D2/D5 第二档（并发会话在改 `d5_extra_checks.py` 等）不交叉文件。
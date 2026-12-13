# 任务 8 对账与浏览器实测（d1-formula-center-instance-driven，R6.2 / R6.3）

对象：【测试】安徽 D1 宿主底稿 `449c1fc8-2e64-4d36-956a-ff703fd9ca3d`（项目 `64a7549f-…`），2026-12-13。
全程只读：进程内读共享库后 rollback；没改代码、没改 `.env`、没另起后端。

## 1. 基线对账（R6.3）

脚本 `reconcile.py` → `reconcile_report.json` / `reconcile_off.json` / `reconcile_on.json`。

| 项 | 数 |
|---|---|
| 开关关（手写目录）条目 | 82 |
| 现网 9980 `GET /formulas` 的 surfaced 段 | 82，与进程内开关关输出逐字节一致 |
| 元数据生成物 `d1.json` | 82 |
| 开关开（实例清单）条目 | 93，degraded 0 |
| 对账键六字段完全一致、一对一 | **79** |
| 一对多（按票据种类展开） | **3 条 → 14 条** |
| 手写有、实例缺 | 0 |
| 实例多出、手写无对应 | 0 |
| `sheet_codes` 不一致 | 0 |

对账键 = (row_code, row_name 去「 · 实例后缀」, formula, formula_category, formula_description 去「未识别种类」末尾附注, formula_source)。

### 1.1 预期差异（逐条）

| # | 差异 | 条目 | 说明 |
|---|---|---|---|
| E1 | id 格式 | 全部 82 | `D1-surfaced-{sheet}-{下标}` → `D1:{sheet}:{meta.id}[:{实例键}]`。前端只读判定靠 `readonly:true`（仍在），不依赖 id 形态 |
| E2 | 票据种类展开 | `D1-surfaced-D1-1-0` 从 D1-2 带入原值 | → 5 条：银行承兑 / 商业承兑 / 财务公司承兑 / 信用证 / 未识别种类 |
| E3 | 票据种类展开 | `D1-surfaced-D1-1-1` 从 D1-4 带入坏账准备 | → 5 条，同上 |
| E4 | 票据种类展开 | `D1-surfaced-D1-4-4` 按票据种类小计 | → 4 条：银行承兑 / 商业承兑 / 信用证 / 未识别种类（D1-4 明细没有财务公司承兑行，按实际出行） |
| E5 | 未识别种类条 | 上面 3 组各 1 条 | `formula_description` 末尾追加「D1-x 当前没有认不出票据种类的明细行」 |
| E6 | 新可选字段 | — | `instance_key` 14 条、`value_key` + `current_value` 10 条、`template_ref` 28 条（R7.1 允许） |
| E7 | D1-14 / D1A 无条目 | — | 两表登记「无计算」，开关关、开都是 0 条 |

### 1.2 非预期差异（需审批）

| # | 差异 | 影响 |
|---|---|---|
| **N1** | **表内显示顺序变了**：15 张表里 13 张的条目顺序与手写目录不同（只有 D1-6、D1-9 相同）。原因：`gen_d1_formula_meta.py` 末尾 `entries.sort(key=id)`，实例清单表内沿用元数据顺序，所以按 id 字母序排列，不再是手写目录的业务顺序。例如 D1-1 开关开时首条是「审定数」，「从 D1-2 带入原值」排到第 10 条；附注组「披露表内部勾稽」排到「⑤坏账准备变动表期末」前面 | 只影响公式中心的显示顺序，条目内容不变。明细见 `order_check.json` |
| **N2** | **`current_value` 页面上看不到**：`FormulaManagerDialog` 对 surfaced 行原样 `{...s}` 放进表格，「计算值」列读的是 `formulaResults[row_code‖id]`，不读 `current_value`。开关开时 10 个当前值只出现在 API 响应里，公式中心「计算值」列仍是「—」 | R6.2「当前值与页面一致」只能在 API 层核对（见 §3）。前端要显示需要另改前端，不在本任务范围 |

## 2. 浏览器实测（R6.2）

**取舍**：没有另起 9981 后端。原因：完整启动会拉起约 30 个后台 worker（platform_job / outbox_replay / sla 等），会和 9980 抢共享库的任务并写库，违反只读约束；`run_uvicorn` 的单例启动任务也会和主实例冲突。迁移虽已全部落库（health：pending 0），但写库风险来自 worker，不来自迁移。前端代理固定指向 9980。

**做法**：
- 开关关：直接用 9980（http://127.0.0.1:3030，admin 登录），逐页签打开公式管理中心读表格（`walk_off.js`）。
- 开关开：Playwright 拦截本底稿 `GET /api/workpapers/{wp}/formulas`，向 9980 取真实响应后，只把 `data.surfaced` 换成进程内开关开输出（`reconcile_on.json`，同一段 `_build_surfaced_formulas` 代码、开关置 True、真库读实例），其余（items / extraction / Tier A/B）保持现网原样（`walk_on.js`）。这验证的是真实前端对实例清单的渲染；后端分支由 §1 进程内实测覆盖。用完已 `unroute`、关闭本地 9991 静态服务。

**逐表结果**（surfaced 条数；另有 Tier A/B 溯源行两种模式相同）：

| 页签 | 关 | 开 | 说明 |
|---|---|---|---|
| D1A | 0 | 0 | 无计算 |
| D1-1 | 16 | 24 | +8 = 两组种类展开（每组 1→5） |
| D1-2 / D1-3 | 4 / 6 | 4 / 6 | 一致 |
| D1-4 | 8 | 11 | +3 = 按票据种类小计 1→4 |
| D1-5 / 6 / 7 / 8 / 9 | 3/2/9/3/4 | 同 | 一致 |
| D1-10 / 11 / 12 / 13 | 3/4/4/4 | 同 | 一致 |
| D1-14 | 0 | 0 | 无计算 |
| D1-15 / 16 | 7 / 5 | 同 | 一致 |
| 附注上市 / 附注国企 | 82 / 82 | 93 / 93 | 附注页在 ACNR 里不是编码节点，现有行为是显示整册（两种模式相同） |

- 控制台 error：开关关 **0**，开关开 **0**（warning 是页面既有的，与本改动无关）。
- 截图：`browser_off_D1-1.png`；开关开逐页签 19 张在 `shots_on/`。
- 观察：`shots_on/…D1-4.png` 里「分类」标签列为空白，但同一时刻 DOM 读到的分类文字是「计算 / 逻辑审核」，判断为截图时标签尚未渲染完，不算缺陷。

## 3. 当前值与页面对照（API 层，R6.2）

| 实例条目 | current_value | 页面（D1-1 / D1-5 / D1-12） |
|---|---|---|
| 原值 · 银行承兑 | 11,000,000 | 期末未审 11,000,000.00 ✓ |
| 原值 · 商业承兑 | 5,000,000 | 5,000,000.00 ✓ |
| 原值 · 财务公司承兑 | 1,000,000 | 1,000,000.00 ✓ |
| 原值 · 信用证 | 2,000,000 | 2,000,000.00 ✓ |
| 坏账 · 银行承兑 | 3,300,000 | 3,300,000.00 ✓ |
| 坏账 · 商业承兑 | 190,000 | 190,000.00 ✓ |
| 坏账 · 信用证 | 520,000 | 520,000.00 ✓ |
| 坏账 · 财务公司承兑 | 空 | 0.00（值来源库没有 `bd-c-finance` 记录 ⇒ 按设计不造值） |
| D1-5 借贷平衡校验 | 1 | 借方 150,000 = 贷方 150,000，「借贷平衡」✓ |
| D1-12 质押比例 | 0.0801 | 1,200,000 ÷ 14,990,000 = 8.01% ✓ |
| D1-12 质押比例预警 | 0 | 8.01% 未触发预警 ✓ |

勾稽：公式中心的逻辑审核条目只有算式说明，不带结果值（两种模式相同）。页面勾稽横幅照常出现（D1-12 页显示 D1-15 应计提 450,000 与 D1-4 坏账审定 4,010,000 相差 −3,560,000）。

## 4. 场景实测

- **新增票据种类**（任务 7 加的信用证 `c-fill-cat-lc`）：出现 3 条展开条目——`D1:D1-1:d1-1.gross-from-d1-2:c-fill-cat-lc` 当前值 2,000,000、`D1:D1-1:d1-1.bad-debt-from-d1-4:c-fill-cat-lc` 当前值 520,000、`D1:D1-4:d1-4.note-type-subtotal:c-fill-cat-lc`（无当前值，未登记值键）。浏览器 D1-1 / D1-4 页的公式中心都显示出来了。
- **隐藏表**（纯函数：真实快照的可见表集合去掉一张，再调 `build_entries`；没改底稿）：
  - 去掉 D1-12：93 → 89，只少 D1-12 的 4 条；
  - 去掉 D1-4：93 → 82，只少 D1-4 的 11 条（D1-1「从 D1-4 带入坏账准备」仍在，因为它属于 D1-1）；
  - 只去掉附注上市：93 → 93（附注国企还在，共用的 5 条保留）；
  - 两版附注都去掉：93 → 88（少 5 条附注条目）。

## 5. 待用户审批

1. 预期差异 E1–E7 是否认可。
2. N1 表内顺序：接受字母序，还是要求生成物 / 实例清单按业务顺序输出（例如按源文件里标签出现的顺序，或加 `@order`）。
3. N2 当前值不显示：是否另立前端小改（surfaced 行有 `current_value` 时填进「计算值」列）。
4. 财务公司承兑坏账值键在值来源库里没有记录，页面是 0.00、实例清单留空——是否接受「宁缺勿造」口径。

## 6. N1 / N2 修复复测（2026-12-13，用户审批 E1–E7、财务公司承兑坏账留空口径后）

### 6.1 N1 表内顺序：改用表内 `@order` 标签

**方案比较**：
- 生成物保留源码扫描顺序：条目分散在 9 个文件和声明文件里，扫描顺序是「文件路径 → 文件内位置」，还原不出业务顺序，不可用。
- 单独维护一份顺序清单（按 id 列）：顺序和条目分两处写，改 id 要同步改清单，不满足「改 id 不影响顺序」。
- **选定：每组标签加一个 `@order`（表内序号）**。顺序和公式文字写在同一处；改 id 不动顺序；生成物确定、无时间戳。

**规则**（写进 `gen_d1_formula_meta.py` 文档串）：
- `@order` 是表内序号，正整数，按 10 递增留空位；同一张表里重复 ⇒ 生成器报错；跨表可重复。
- 生成物按 `(首张表在 D1_SHEET_LABEL_MAP 的位置, @order 未写殿后, id)` 排序，新增字段 `order`。
- 实例服务 `_plan` / `degraded_entries` 按「表 → `order`（未写殿后）」排，sort 稳定。一条元数据展开出的多条共用一个排序键，整组落在元数据的位置上（种类按实例出现顺序，未识别种类在组尾，逻辑沿用 `_expand_one`）。
- 新条目落点：要插在两条之间，就取它们 `@order` 之间的数（如 20 和 30 之间取 25）；不写 `@order` ⇒ 排在该表已排序条目之后，多条之间按 id。

**改动**：
- `backend/scripts/gen/gen_d1_formula_meta.py`：解析 `@order`、表内重复校验、新排序键 `sort_key()`、`FIELDS` 加 `order`。
- 前端 9 个文件共 82 组标签，各在 `@id` 行后插一行 `@order N`（只动注释）。序号由 `assign_order.py` 按手写目录（`reconcile_off.json`）的表内位置算出，脚本只插行、保留原换行符。
- `backend/app/services/formula_hub/d1_formula_instance.py`：`_display_rank()`，`_plan` 和 `degraded_entries` 都按它排。
- 生成物 `backend/data/formula_meta/d1.json` 重新生成：82 条；`--check` 通过；连续两次 `--write` 哈希相同。
- 守卫：
  - `test_d1_formula_meta_gen.py` 的「须按 id 排序」改为 `test_generated_order_rule`（按新排序键排序，且 `@order` 表内不重复）。另加两条解析器用例：`@order` 排序、未写殿后、改 id 不改顺序；`@order` 非正整数 / 表内重复报错。
  - `test_d1_instance_catalog_guards.py` 加过渡期断言 `test_display_order_matches_handwritten_catalog`：开关开时每张表内顺序 = 手写目录；展开组连续；未识别种类在组尾。任务 9 退役手写目录时，把它改为钉生成物顺序本身。
  - `test_d1_formula_instance.py::test_aging_without_segments_degrades_that_entry` 原来取 `META[0]` 当「不展开的 D1-1 条目」，这依赖旧的 id 字母序（`d1-1.audited` 排第一）。新顺序下第一条是要展开的「从 D1-2 带入原值」，所以改成显式挑一条不展开的 D1-1 条目。

**变异**（`mutate_order.py`，进程内只改内存）：基线绿；下面 6 个变异全部变红。
- M1：D1-5 两条互换 `@order`
- M2：展开组「从 D1-2 带入原值」的 `@order` 挪到 999
- M3：实例服务排序退回「只按表」，元数据按 id 排（等于修复前的行为）
- M4：源码里改一个 `@order`，`--check` 判为漂移
- M5：生成物打乱一条，排序判据变红
- M6：同一张表 `@order` 重复，生成器报错

### 6.2 N2 计算值列显示 `current_value`

`audit-platform/frontend/src/components/formula/FormulaManagerDialog.vue`：
- 新增 `surfacedCurrentValue(row)`：`formulaResults[row_code‖id]` 有数值时返回 null（以执行结果为准）；否则行有 `current_value` 就按本列金额格式输出（`fmtAmount` 两位小数、千分位）。非数字原样显示。
- 新增 `surfacedCurrentValueTitle(row)`：悬浮提示「当前值 原值；值来源：value_key」。
- 「计算值」列有两处用到它。一是原先的「—」分支前加一个 `v-else-if`（`data-testid="surfaced-current-value"`）。二是有执行轨迹但没有数值时，原先显示「—」的位置也回退到当前值。契约和其他行为都没改。
- 与列内现有格式有一处不同：当前值为 0 时显示 `0.00`，不显示 `-`。0 是值来源库里记了的值（如 D1-12 质押比例预警 = 0 表示未触发），显示成 `-` 会和「没有值」分不出来。

vitest 新增 `components/formula/__tests__/FormulaManagerDialog.surfacedCurrentValue.spec.ts`，3 例：
- 有 `current_value` 时显示金额格式，悬浮提示带值来源键，0 显示 0.00；
- 没有 `current_value`（缺字段 / null / 空串）时仍是「—」；
- `formulaResults` 有数值时优先用它。

结果：与 `trialFailureReason`、`composables/__tests__/FormulaManagerDialog.spec.ts` 合跑 11/11 通过。变异用 `vitest.mutate_n2.config.ts`：在 vue 插件之前改写源码文本（helper 恒返回 null），不改磁盘，结果 1 例变红。`typecheck:region`（FormulaManagerDialog.vue + 新 spec）报 2 个错，都不是这次引入的：`projectFormula.crossCheckByRow`（HEAD 中原就在第 849 行，加行后移到 850）和 `FormulaPublishPreviewDialog.vue:205`；本次改的行没有类型错误。

### 6.3 测试

| 套件 | 结果 |
|---|---|
| `tests/formula_management -k "d1 or D1"` | 449 passed |
| d1_formula_instance + text_single_source + meta_gen + instance_catalog_guards / switch + surfaced_catalog_parity | 353 passed |
| 前端 FormulaManagerDialog 三个 spec | 11 passed |

pytest 均设 `DATABASE_URL=…/nonexistent_iso_db`。

### 6.4 复测对账（`reconcile.py` / `order_check.py` 重跑，真库只读 rollback）

- 数量与 §1 相同：关 82 / 开 93 / 元数据 82；9980 现网 surfaced 与进程内开关关输出逐字节一致；degraded 0；一对一 79；展开 3 组 → 14 条；双向缺失 0；`sheet_codes` 不一致 0；当前值 10 条；新增种类与隐藏表场景结果同 §4。
- **N1：15 张表全部 `same_order: true`**，0 张表顺序不符。修复前 13 张不符。

### 6.5 浏览器复测（`walk_fix.js`，做法同 §2：9980 + Playwright 拦截本底稿 `GET /formulas`，只换 surfaced 段为修复后的 `reconcile_on.json`）

- 控制台 error **0**；warning 是页面原有的。
- D1-1：「从 D1-2 带入原值」5 条排在第一位，计算值依次是 11,000,000.00 / 5,000,000.00 / 1,000,000.00 / 2,000,000.00 / 未识别种类「—」。「从 D1-4 带入坏账准备」：3,300,000.00 / 190,000.00 / 财务公司承兑「—」（按已接受的口径留空）/ 520,000.00 / 未识别种类「—」。之后是审定数……附注五条，与手写目录同序。
- D1-5：借贷平衡校验 1.00（悬浮提示 `…D1-entry-rows:_aggregate:isBalanced`），在「借方合计 / 贷方合计」之后、「账项调整合计」之前。
- D1-12：质押比例 0.08（悬浮提示「当前值 0.0801；值来源：…pledgeRatio」）、质押比例预警 0.00，顺序与手写目录相同。
- 其余页签条目顺序与 `order_check` 一致。没有 `current_value` 的行仍是「—」。
- 截图：`shots_fix/` 19 张（重点看 `___审定表D1-1.png`、`___调整分录汇总表D1-5.png`、`___应收票据质押检查表D1-12.png`）。用完已 `unroute`，9991 静态服务已关闭。

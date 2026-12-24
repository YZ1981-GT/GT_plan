# 设计：E1 值来源覆盖与勾稽收口

## 1. 现状（现扫，2026-12-22）

### 1.1 E1 已有的基础设施（复用，不重建）

| 件 | 文件 | 现状 |
|---|---|---|
| 触发 | `formula_hub/linkage_e1.py` | 已接统一刷新 `_link_step` + `WORKPAPER_SAVED`，读 `E1-%` 全部条目 |
| 行级 compute | `formula_hub/checklist_e1_sources.py` | 已有 E1-2 现金明细、E1-6 余额调节两个 compute（177 行） |
| 注册 | `checklist_value_sources.SPECS["E1"]` | 引上面两个函数 |
| 绑定 | `formula_hub/e1_value_bindings.py` | `BINDINGS` 3 条 / `CHECK_BINDINGS` 4 条 / `REALTIME` 49 条 |
| 勾稽 | `formula_hub/e1_extra_checks.py` | 已有 4 条（tb_diff / check_balance / reconciliation_diff / statement_cross_check） |
| 门禁 | `consistency_gate/_e1_cycle_checks.py` | 已接，blocking 白名单 `{e1.tb_diff}` |

**缺口只有一处**：E1-1 审定表与 E1-3 银行明细的行级值从未入值来源库。

### 1.2 真库数据（8 个真实项目）

`checklist_responses.remark` 列（**不是 `conclusion`**，后者在 E1 域全空）：

| 键 | 覆盖项目 | 说明 |
|---|---|---|
| `E1-cash-detail-opening-unaudited` / `-total-unaudited` | 8 | E1-2 现金明细期初/期末合计 |
| `E1-bank-detail-principal-opening-unaudited` / `-total-unaudited` | 8 | E1-3 本金组 |
| `E1-bank-detail-institution-opening-unaudited` / `-total-unaudited` | 8 | E1-3 机构组 |
| `E1-bank-detail-other-opening-unaudited` / `-total-unaudited` | 8 | E1-3 其他货币资金组 |
| `E1-bank-detail-finance-opening-unaudited` / `-total-unaudited` | 7 | E1-3 财务公司组 |
| `E1-hall-adj-cash-ending` / `-bank_principal-ending` / `-other_mf-ending` | 8 | 大厅已确认调整 |
| `E1-adj-total-1001` / `1002` / `1012`（+ `-opening`） | 8 | **已存的审定合计** —— R4 勾稽的另一侧 |
| `E1-adj-tb-amount-ending` / `-opening` | 7 | 试算平衡表数 |
| `E1-bank-detail-rows` | 7 | 银行账户明细，最长 31797 字符 |
| `E1-digital-total-unaudited` | **0** | ⇒ `e1-1.digital-from-detail` 保留 REALTIME |
| `E1-accrued-interest-rows` | **0** | ⇒ `e1-1.accrued-interest-from-detail` 保留 REALTIME |

## 2. 前端权威口径（逐字钉死，实施时不得凭记忆改）

来源：`composables/useE1FormulaEngine.ts`、`composables/e1AdjustmentFor.ts`、`composables/useE1Adjudication.ts`

### 2.1 行矩阵 `ROW_MATRIX`（L99-115）

| itemKey | 名称 | 科目码 | 未审数来源 |
|---|---|---|---|
| `cash` | 库存现金 | 1001 | `E1-cash-detail-{opening,total}-unaudited` |
| `bank_principal` | 银行存款（本金） | 1002 | `E1-bank-detail-principal-*` |
| `finance_co` | 其中：存放财务公司款项 | — | `E1-bank-detail-finance-*` |
| `bank_institution` | 银行机构存款 | — | `E1-bank-detail-institution-*` |
| `other_mf` | 其他货币资金（本金） | 1012 | `E1-bank-detail-other-*` |
| `digital` | 数字货币（本金） | — | `E1-digital-*`（真库无） |
| `accrued_interest` | 应计利息（小计） | — | 严格汇总四子项 |
| `accrued_{finance,bank,other,digital}` | 应计利息四子项 | — | `E1-accrued-interest-rows` 按 `category` 汇总；行数组为空时回落 `E1-adj-{itemKey}-ending-unadj` |
| `overseas` | 其中：存放在境外的款项总额 | — | `E1-adj-overseas-{opening,ending}-unadj` |

`total` / `tb_amount` / `diff` 是派生行，不在明细矩阵。

### 2.2 计算链

```
未审数（按 itemKey 从上表取）
账项调整 = e1AdjustmentFor(itemKey, period)
         = parseNum(E1-adjustment-by-item-{itemKey}-{period})
         + （period=='ending' 且 itemKey ∈ {cash, bank_principal, other_mf}
            ? parseNum(E1-hall-adj-{itemKey}-ending) : 0)
         🔴 相加不是替换（大厅侧已排除 origin=workpaper 的分录，相加不重计）
审定数 = calcAudited(未审数, 账项调整) = 未审数 + 账项调整
变动额 = calcChange(期末审定, 期初审定) = 期末审定 − 期初审定
变动率 = calcChangeRate(变动额, 期初审定)
```

### 2.3 `calcChangeRate` 的 E1 专属边界语义

```ts
const ending = openingAudited + change
if (openingAudited === 0 && ending === 0) return 0     // 两期皆零 ⇒ 0
if (openingAudited === 0 && ending > 0)  return 1      // 从无到有 ⇒ 1
if (openingAudited === 0)                return ''     // 期初零期末负 ⇒ 空
return change / openingAudited                         // 比率，不乘 100
```

🔴 **不得套用其他科目的变动率**。实证的跨科目差异：

| 科目 | 返回 | prior=0 ∧ cur=0 | prior=0 ∧ cur≠0 | 负 prior |
|---|---|---|---|---|
| **E1** | 比率 | **0** | cur>0 → **1**；cur<0 → **空** | 直除（不取绝对值） |
| H5 / K2 | 百分比（×100） | null / 0 | — | K2 取绝对值 |
| K3 | 比率 | 0 | **1**（含负） | 直除 |
| K4 | 比率 | **null** | 1 | — |
| K1 | 比率 | null | — | **取绝对值** |
| I5 | 比率 | — | null | 直除 |

期初零期末负返回 `''` ⇒ 后端按**宁缺勿造不记该字段**（空字符串不是数值，不能当 0 记）。

### 2.4 应计利息小计（`accrued_interest`）

```
openingAdjustment / endingAdjustment = Σ 四子项的 getAdjustment（不是自身的）
openingUnaudited  = 四子项 opening 全为 0 ? parseNum(E1-adj-accrued_interest-opening-unadj) : Σ 四子项 opening
endingUnaudited   = Σ 四子项 ending
```

### 2.5 合计行（`e1-1.total`，L438-451）

```
summableKeys = ['cash', 'bank_principal', 'other_mf', 'digital', 'accrued_interest']
```

🔴 `finance_co` / `bank_institution` / `accrued_*` 四子项 / `overseas` **不计入合计**（它们是「其中」子项）。
合计行的变动额 / 变动率同样走 2.2 / 2.3 的口径（对合计后的期初期末再算，不是各行变动额相加）。

### 2.6 科目码汇总（`aggregateAuditedByCode`，R4 勾稽的左值）

```
1001 = cash 行审定数
1002 = bank_principal 行审定数          🔴 只取本金，finance_co / bank_institution 不加
1012 = other_mf 行审定数 + digital 行审定数
```

## 3. 设计

### 3.1 新伴生模块 `formula_hub/e1_adjudication_values.py`

`checklist_e1_sources.py` 现 177 行；加 E1-1 审定表（行矩阵 + 调整口径 + 小计 + 合计）约 200 行会逼近行数门，
且 E1-1 的口径复杂度（子项汇总、回落、科目码映射）与现有两个 compute 不同质 ⇒ **独立伴生模块**。

职责：

```python
def adjudication_records(responses) -> list[Record]
    """E1-1 审定表逐行值来源。responses = {item_id: {remark, conclusion}}。

    返回键形如 `E1-adj-rows:{itemKey}:{field}`，field ∈
    {openingUnadjusted, endingUnadjusted, openingAdjustment, endingAdjustment,
     openingAudited, endingAudited, changeAmount, changeRate}
    宁缺勿造：该行全部输入键都缺 ⇒ 整行不记；changeRate 算出 '' ⇒ 该字段不记。
    """

def audited_by_code(responses) -> dict[str, float] | None
    """按 2.6 口径汇总三个科目码；明细行取不到 ⇒ None（供勾稽判 not_executed）。"""
```

键命名跟随平台既有形态（`D4-2-rows:{rowId}:{field}` / `D7-2-rows:...`），`itemKey` 是稳定的
行标识（不是随机 rowId），跨刷新稳定。

### 3.2 E1-3 银行明细行级值

#### 实施后定稿（2026-12-24，逐行核对 `useE1BankDetail`）

实现放独立伴生模块 `formula_hub/e1_bank_values.py`，主文件只懒加载
`bank_detail_records(wp_id, responses)`；字段归一、variant 缺省、三形态判定复用推送层
`e1_calc._normalize_bank_row` / `bank_variant` / `classify_fx_form`，避免再造第二套分派。

`recalcRow` 的六个本位币列按下表复刻：

| variant / 形态 | 期末余额 | 审定数 | `e1-3.fx-convert` |
|---|---|---|---|
| `rmb` | `opening + increase - decrease` | `ending + adjustment` | 不记（页面没有「外币各列折人民币」） |
| `multi` · `base-identity` | 同上，保留本位币录入列 | 同上 | 不记（本位币恒等，不是折算） |
| `multi` · `fc-authoritative` | `(openingFc + increaseFc - decreaseFc) × fxRate` | `(endingFc + adjustmentFc) × fxRate` | 记 `endingRmb = endingFc × fxRate` |
| `multi` · `foreign-pending` 或原币权威但 `fxRate=0` | 页面暂算 0 | 页面暂算 0 | **整行不记**；这是缺必要输入，不是 0 余额 |

行级值键统一为既有持久化条目：

- `E1-bank-detail-rows:{rowId}:ending`（`e1-3.ending-balance`）；
- `E1-bank-detail-rows:{rowId}:audited`（`e1-3.audited`）；
- 原币权威行另记 `E1-bank-detail-rows:{rowId}:endingRmb`（`e1-3.fx-convert`）。

缺 id 的行在前端每次加载都会随机补 id，键不稳定，故不记；重复 id 只记第一行（页面按 id
定位也取第一行），但二者仍进入页面合计。无名称 / 账号 / 总账银行 / 账户类型且八个录入金额全 0
的默认空行不记；有账户标识的零余额行是真实账户，照常记 0。

`calcGroupTotal` 先对每行执行上述 `recalcRow`，再按 `(section, group)` 汇总六列；禁止累加原始
本位币列（原币权威行原始本位币列会被页面覆盖）。分组本身没有元数据消费方，**不造无人消费的
`group-totals` 值来源记录**。有消费方的两个合计直接复用推送层
`e1_calc.load_bank_rows + bank_group_totals`（与页面 `crossSheetValues`、推送写 E1-1 跨表键同源）：

- `E1-bank-detail-rows:_aggregate:principalTotal` = 存款本金段银行机构 + 财务公司期末小计；
- `E1-bank-detail-rows:_aggregate:otherTotal` = 存款本金段其他货币资金期末小计。

两个合计的 `parts` 保存组小计，既满足 R2.2 的分组追溯，又不落孤儿值。前端真 composable
夹具覆盖两 variant、三形态、缺/重复 id 与历史 section/group 回落；后端逐值对拍行值、六列分组
及跨表合计。真库 7 个项目 144 行（138 原币权威、6 本位币恒等）落 440 条来源，两个合计与
页面已存跨表键逐项目差额均 ≤ 0.01。

### 3.3 注册

`checklist_value_sources.SPECS["E1"]` 现引 `checklist_e1_sources` 的两个 compute。
E1-1 / E1-3 的记录不是「逐行 compute 同形」（E1-1 是整表一次算、跨多个标量键），
故走 `records_for` 风格：在 E1 分派处追加对新模块两个函数的调用。

具体接法实施时按 `checklist_value_sources` 的 E1 分派现状定（主文件 755 行，
逼近 800 门禁 ⇒ 新增代码一律进伴生模块，主文件只加调用行）。

### 3.4 绑定登记（`e1_value_bindings.py`）

```python
BINDINGS += (
    Binding('e1-1.cash-from-detail',   item='E1-adj-rows', row='cash',           field='endingUnadjusted'),
    Binding('e1-1.bank-from-detail',   item='E1-adj-rows', row='bank_principal', field='endingUnadjusted'),
    Binding('e1-1.other-mf-from-detail', item='E1-adj-rows', row='other_mf',     field='endingUnadjusted'),
    Binding('e1-1.adjustment-from-detail', item='E1-adj-rows', row='cash',       field='endingAdjustment'),
    Binding('e1-1.opening-audited',    item='E1-adj-rows', row='total',          field='openingAudited'),
    Binding('e1-1.closing-audited',    item='E1-adj-rows', row='total',          field='endingAudited'),
    Binding('e1-1.change-amount',      item='E1-adj-rows', row='total',          field='changeAmount'),
    Binding('e1-1.change-rate',        item='E1-adj-rows', row='total',          field='changeRate', unit='ratio'),
    Binding('e1-1.total',              item='E1-adj-rows', row='total',          field='endingAudited'),
)
```

#### 任务 1 裁决（2026-12-22，已核对 D7 / D5 真实形态）

现扫确认的平台形态：

- `Record = tuple[str, float, list[dict], str, str]` = `(key, value, parts, label, rule)`
- 键 = `wp_value_key(wp_id, item, row, field)` → `wp:{wp_id}:{item}:{row}:{field}`
- `Binding(meta_id, item, row, field, part=None, label=None, labels_source=True, unit=None)`
- 哨兵：`EACH_ROW = "*"`（逐行通配）、`AGGREGATE_ROW = "_aggregate"`；`row` 还支持 `"{前缀}*"`

**裁决：E1-1 走「逐行显式登记」，不用 `EACH_ROW`。** 理由：

1. E1-1 的行集合是代码写死的 `ROW_MATRIX`（`itemKey` 稳定，不是随项目变的随机 `rowId`），
   与 D7 的 `nature-{key}` 同构 —— D7 正是用 `_period_parts` 逐行显式登记的；
2. 显式登记能给每行带中文标签（`label=f"{itemName} · {period}"`），`EACH_ROW` 做不到；
3. `EACH_ROW` 适用于 D5/D7 明细那种「行数随项目变」的表，E1-1 不是。

**挂点裁决**：`checklist_value_sources.records()` 的 if/elif 链当前没有 `E1` 分支
（E1 落 `else` → `cycle_dispatch.records_for("E1")` → `_registry_for` 返回 None → `[]`），
故在 `else` 前新增 `elif wp_code == "E1":` 调新伴生模块；`prune_prefixes()` 同批加 E1 条目。
主文件 756/800 行 ⇒ 只加这两处调用行（约 8 行），逻辑全在伴生模块。

同批从 `REALTIME` 移除这 9 条；`e1-1.digital-from-detail`、`e1-1.accrued-interest-from-detail`
保留并改写理由为真实原因（「真库数字货币明细表无数据」而非「后端没有存这个值」）。

### 3.5 勾稽 `e1.adjudication-vs-stored-total`（R4）

加进现有 `e1_extra_checks.py`（13786 字节，加一条约 50 行，不新建文件）：

```
左值 = audited_by_code(responses)  三码之和
右值 = Σ parseNum(E1-adj-total-{code})  三码
容差 0.01（严格 <，同 E1 其余勾稽；注意 E1-5 用 0.001、tb_diff 用 0.005，本条取 0.01 因为是合计级）
任一侧 None / 取不到 ⇒ not_executed
warn=False
```

#### 任务 4.1 裁决（2026-12-22，已核对 D7 先例）

现扫 E1 元数据：56 个条目里 11 个 `logic_check`，**全部已被现有 4 条勾稽占用或属其他页签**，
`e1-1.total` 又将在 3.4 登记为值绑定 ⇒ **没有可复用的空位**。

但新建元数据条目需改前端 JSDoc + `gen --write`，越出 R5 的「后端单侧」边界；
而这条勾稽本身**在前端没有对应显示**（前端的行与合计由同一次计算产出，恒相等；
本勾稽的价值是发现「库里存的合计是旧会话写的、与当前明细已不一致」—— 纯后端诊断）。

**裁决：加进 `EXTRA_CHECK_IDS` 但不登记 `CHECK_BINDINGS`。**
先例实证（现扫）：`d7_extra_checks.EXTRA_CHECK_IDS` 有 6 条而 `d7_value_bindings.CHECK_BINDINGS`
只 5 条 —— `d7.adjustment_balance` 未映射仍照常运转，经 `check_producer` 出现在 `detail.checks`。
R4.4 由 `check_producer` 路径满足，无需元数据条目、无需前端改动。

## 4. 验证设计

| 层 | 内容 |
|---|---|
| 单测 | 新 `tests/formula_hub/test_e1_adjudication_values.py`：行矩阵逐 itemKey、调整相加不替换、应计小计四子项汇总与回落、合计 summableKeys 排除子项、变动率五种边界（含期初零期末负不记）、宁缺勿造整行跳过 |
| 对拍 | 与前端 `useE1Adjudication` 同输入同输出（按 E1 已有对拍夹具先例） |
| 变异 | 至少 5 处：合计漏排除 `finance_co`、调整改成替换、变动率 prior=0∧ending<0 记 0、科目码 1002 加上 finance_co、宁缺勿造改成填 0 —— 全部必须被测试打红 |
| 真库 | 8 个项目逐个跑 `linkage_e1` 看值来源键落库数；至少 1 个项目核对后端算的审定合计与库里 `E1-adj-total-{code}` 一致 |
| 回归 | 对 HEAD 基线 worktree 做失败集合差集，新增红必须为 0 |
| 守卫 | `gen --check` exit 0；E1 parity 守卫；REALTIME 棘轮；行数门 |

## 5. 风险

| 风险 | 对策 |
|---|---|
| 绑定形态猜错（逐行 vs 合计） | 任务 1 先读已转正科目的真实形态，不照本设计草案直写 |
| 勾稽条目挂载位需要新元数据 ⇒ 越界到前端 | 任务 4 先裁决；若必须改前端则拆出本 spec 另议 |
| `checklist_value_sources` 主文件 755/800 行 | 新代码全进伴生模块，主文件只加调用行 |
| 并发会话正在改 formula_hub | 动手前核对 `git status` 与 mtime；提交时按 hunk 挑 |
| E1-3 逐行算法未钉死 | 任务 3 第一步先读前端 composable，禁凭记忆 |

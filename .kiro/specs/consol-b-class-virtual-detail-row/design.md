# 设计：B 类表差额户虚拟明细行

## 1. 现状与事实（2026-12-27 现扫，文件+行号）

### 1.1 模板结构
- soe：`backend/data/consol_note_sections_soe.json` L10197-10232，五-37-1 rows = 4 账龄段 + 「合  计」（index 0-4）。
- listed：`backend/data/consol_note_sections_listed.json` L20066-20102，同章节 rows = 货款/工程款/「……」占位/空行/「合  计」。
- 行类型不落模板，`consol_note_template_utils._ensure_row_types`（L88-116）加载时现算 `_row_types`；「合计/总计」自动判 total（`note_total_terms.py` L83-95）。**「抵销差额」不含这些词 ⇒ data 行，符合预期。**

### 1.2 差额落位现状
- `consol_note_elim_totals.py:87-131 place_elim_totals`（调用点 `consol_note_subtree_reaggregate.py:568-571`）：差额户 → 逐格并入合计；汇总户 → `_child_marks`（L145-165）三重校验（最后写入方= subtree_aggregate / 骨架行号范围+行名匹配 / 同格同金额按分）认旁注 `_subtree_elim_unallocated`。
- `_apply`（L179-215）非保护格 `rows[r][c] += amount`；小计按 `total_order` 传导；`_derive_ratios` 重算比例。
- `_finish`（L222-260）写旁注/HINT/`_source_trace.issues`（elim_unallocated）。
- unplaced 判定 `consol_note_unplaced_totals.py:35-66`：构成可求和的合计格上「来源金额 vs 构成份额」差 ≠ 0 报 `unplaced_total`；骨架行号经 `_final_index`（L205-210）。
- 骨架构建 `consol_note_reaggregate_rows.py:69-84 section_skeleton`：优先绑定明细模板版本，否则合并模板 rows。

### 1.3 加行影响面（全部读模板 rows 下标）
| 消费方 | 位置 | 影响 |
|---|---|---|
| golden 行数锁 | `gen_note_total_terms_golden.py:58-77`（soe 五-37-1 @L668、listed @L896） | 重生成 |
| 公式行号唯一键 | `consol_push_models.py:89-120` `(template_type, section_id, row_index, col_index)` | **迁移平移** |
| 公式定位 | `consol_note_formula_service._target_row` L1210-1220（行名优先，同号同名） | 加行后行名兜底仍工作，但 row_index 必须修否则 seed 判存错位 |
| 合计构成 | `note_total_terms.total_terms` → `consol_note_table_totals.build_note_rows` L161-267 | golden 重算即对齐 |
| 上级认领 | `consol_note_reaggregate_rows.accumulate_child_rows` L26-52（行名+同名序） | 虚拟行行名唯一，自动对齐 |
| `_final_shape` | elim_totals L166-176（写入行 vs 骨架+浮动区对齐） | 骨架来自模板 rows，加行后自然对齐 |

## 2. 方案

### 2.1 模板加行（D1）
soe 五-37-1：`["3年以上","xx","xx"]` 之后、`["合  计","xx","xx"]` 之前插入 `["抵销差额","",""]`。
listed 五-37-1：`""(空行)` 之后、`"合  计"` 之前插入同名行。
**只动这两个文件的五-37-1**；其他 B 类表（担保/种类）若真实数据出现同类问题，同模式后续加（本次不做，避免无数据验证的空改）。

### 2.2 迁移 Vxxx/Rxxx（D2）
- V：`UPDATE consol_note_formula SET row_index = row_index + 1 WHERE template_type IN ('soe','listed') AND section_id = '五-37-1' AND row_index >= 4 AND col_index 任意`——并把受影响行的描述追加 `;Vxxx row shifted` 以便回滚识别；幂等判存：已带标记不重复 +1。
- R：按标记反向 -1，只动未改过的行。
- 真库执行前查 affected count 并记录（预期 soe 五-37-1 合计行公式 2 格 + listed 同）。

### 2.3 place_elim_totals 虚拟行优先（D3）
`_apply` 前增加落位目标解析：
- 常量 `ELIM_VIRTUAL_LABEL = "抵销差额"`；`_virtual_row_index(rows)` 按 `_first_cell(row).strip() == ELIM_VIRTUAL_LABEL` 找 index，找不到返回 None。
- 差额户分支：若虚拟行存在 → 差额并入虚拟行（同 `_apply` 通路，小计传导照旧，虚拟行是 data 行不进 plans）；不存在 → 现行为（并入合计）不变。
- `_finish` 旁注：认领成功后骨架行号写虚拟行行号（上级 `accumulate_child_rows` 按行名自动对到本级虚拟行）。
- **回退兼容**：下级模板还没加行（旧模板版本）时行名找不到 → 走现有合计并入 + 旁注，行为不变。

### 2.4 宁缺勿造（D4）
- 无差额时不写虚拟行任何格（`_apply` 只在有 amount 时调用，天然满足）。
- 前端不用改：虚拟行是普通 data 行，值空即显示空。

## 3. 测试计划
- 单元：`test_consol_elim_totals.py` 补 3 例（虚拟行存在时差额进虚拟行 / 不存在时回退合计 / 上级按行名认领虚拟行）；变异 ≥2（删虚拟行分支 / 删行名匹配）打红。
- golden：`gen_note_total_terms_golden.py` 重生成 + `--check` 幂等。
- 迁移：一次性 PG 库测 V/R 幂等与行号平移断言。
- 真库：76fecd78 事务内演练（ROLLBACK）五-37-1 差额落虚拟行 + 根节点 unplaced 消失；再真实跑一轮 refresh-all 确认。

## 4. 风险
- 公式行号迁移漏改 ⇒ 合计公式写到错误行：靠「描述标记 + 迁移测试 + `_target_row` 行名兜底」三重防。
- 前端行数硬编码：前端 `noteTotalTerms.ts` 按后端 golden 同步，重生成即对齐；不读模板行数的其他代码未发现（调查第 5 点全列）。
- 五-37-1 若审计员已手工填过 5 行模板之外的数据 ⇒ 模板加行后浮动区/骨架对齐由 `_final_shape` 保护（对不齐不重算），无数据丢失路径。
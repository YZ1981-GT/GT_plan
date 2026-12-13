# D1 公式中心读底稿实例 · 设计

## 1. 数据流

```
前端函数 JSDoc 标签 ──扫描器──▶ backend/data/formula_meta/d1.json   （元数据，入库，--check）
                                          │
checklist_responses(D1 各键) ─┐            ▼
render-config 的 sheet 清单 ──┼──▶ d1_formula_instance.build(wp_id) ──▶ 实例公式清单
项目账龄配置 ─────────────────┤            │   （表过滤 / 种类展开 / 账龄段展开 / 稳定 id / 当前值键）
值来源 wp:{wp_id}:… ──────────┘            ▼
                              wp_formula._build_surfaced_formulas（base=="D1" 分支，开关控制）
                                          ▼
                              list_formulas().surfaced ──▶ FormulaManagerDialog（契约不变）
```

接入点仿 F2 的灰度先例：`wp_formula.py` 里 `base == "F2" and settings.F2_FOUR_TABLE_EXTRACTION_ENABLED` 分支同构。

## 2. 标签规范（元数据只写一次）

函数 / computed / 声明文件里的 JSDoc：

```
/**
 * @formula 期初未审 + 本期增加 − 本期减少
 * @category 计算            // 取数 | 计算 | logic_check
 * @sheet D1-2               // 可多个；附注两版写 附注上市,附注国企
 * @source 模板 H = B + F − G // 可选，模板单元格引用单独成字段，模板改版时单独校验
 * @id d1-2.current-unadjusted
 * @expand noteType          // 可选：按票据种类展开；other 值：agingSegment
 */
```

- 一个函数可写多组标签块（用 `@formula` 重复出现分隔）。
- 无模块级导出的 `computed` 与 (b)(c) 类，放 `composables/d1FormulaDeclarations.ts`，只有 JSDoc 和一个空导出，同一套标签。
- 扫描器只解析 JSDoc 注释块，**不解析函数体**；输出按 `id` 排序、无时间戳。

## 3. 生成物与守卫

- `backend/scripts/gen/gen_d1_formula_meta.py`：`--write`（默认）/ `--check`（漂移 exit 2 并点名新增、删除、改动 id）。
- `backend/data/formula_meta/d1.json`：`{ version, entries: [{id, sheets, name, formula, category, source, template_ref, expand, symbol, file}] }`。
- 一致性测试 `tests/formula_management/test_d1_formula_meta_gen.py`：生成物与扫描结果逐字节一致、id 唯一、分类白名单、每条必有 sheet。

## 4. 实例展开 `d1_formula_instance.py`

输入 `wp_id`；全部读取，不写库。

| 步骤 | 来源 | 规则 |
|---|---|---|
| 表过滤 | render-config / `htmlData.sheets` | 元数据的 `sheets` 与实例实际 sheet 求交；空交集的条目丢弃 |
| 种类展开 | `D1-cat-rows` + `deriveD1NoteTypeRows` 后端移植（`linkage_d1.derive_note_type_rows`） | `expand=noteType` 的条目为每个种类出一条，另出「未识别种类」条 |
| 账龄段展开 | 项目账龄配置（`useAgingConfig` 的后端对应） | `expand=agingSegment` 按实际段数展开 |
| 当前值 | 值来源键 `wp:{wp_id}:{item}:{row}:{field}` | 有值来源记录则附 `value` 与 `value_key`；没有则留空，不造值 |
| 稳定 id | `D1:{sheet}:{meta.id}[:{实例键}]` | 实例键 = 种类 slug / 段 key |

- 输出每条字段 = 现有契约字段 + 可选 `instance_key`、`current_value`、`value_key`、`template_ref`。
- 失败策略：展开任一步异常，整条回退到「元数据原样不展开」并在响应里带 `degraded: true`，不抛 500。

## 5. 收口归一

四处旧文案改为引用元数据 id：

1. `wp_surfaced_d1.py` 的手写目录 → 过渡期保留为对账基线，任务 9 退役（已删，只留 `D1_NO_COMPUTATION_SHEETS` / `D1_SHARED_SHEETS` 两份声明；D1 不再并入 `CYCLE_SHEET_FORMULAS`）。
   - 任务 9 说明：任务 5 变异里的「白名单内改分类并重新生成」（M3a）原先只有「手写目录 ≡ 元数据」对账在拦；手写目录退役后，这类改动只剩「生成物与标签一致」守卫（`test_d1_formula_meta_gen`）。这是有意的：分类和公式文字一样只在前端标签里写一次，标签里改了分类就是改了口径，不再有第二份文字可对照，所以不另加守卫。
2. 守卫 `FORMULA_PIN` 的「目录片段」不再手写，改为取元数据里同 id 的 `formula`；「代码片段」仍手写（钉真实算式）。
3. `formula_push_rules.json` D1 规则的 `formula_text`：改为 `formula_ref: "<meta id>"`，加载时解析；规则文件格式变动须同步 `gen_formula_push_owned_keys` 与规则加载校验。
4. `checklist_value_sources` 的来源标签：从元数据取 `name`。
- 重复文案守卫：扫描上述位置，出现与元数据 `formula` 完全相同的手写文字即红。

## 6. 风险与对策

| 风险 | 对策 |
|---|---|
| 无「前端 TS → 后端」生成先例 | 扫描器只读注释块；`--check` 进守卫；先小批试跑再铺开 |
| 展开后条数与基线对不上 | 任务 8 逐条对账，差异清单入 spec 复盘 |
| 并发会话改同一批文件 | 提交按文件拆；`wp_formula.py` 行数门禁基线 1461（≤1534），实例逻辑放新模块，主文件只加分支 |
| 规则文件格式变动牵连生成物 | `formula_ref` 向后兼容：没有该字段时沿用 `formula_text` |
| 实例读取慢 | 一次查询取 D1 全部 responses；结果带 5 秒 TTL 缓存可选 |

## 7. 回退

开关 `D1_INSTANCE_CATALOG_ENABLED=false` 即回到手写目录；元数据、扫描器、守卫是新增文件，不影响回退。

任务 9 起（手写目录已删、开关默认 `true`），回退语义改为：

| 情况 | D1 公式中心输出 |
|---|---|
| 开关开（默认） | 实例公式清单（表过滤 / 种类展开 / 当前值） |
| 开关开，实例读不到或组装出错 | 元数据原样（82 条），每条 `degraded: true` |
| 开关关（一键回退） | 元数据原样（82 条，`static_entries`）：不读实例、不读库、不展开、不带当前值，**不带** `degraded` —— 这是运维选定的模式，不是故障；id 仍为稳定 id `D1:{sheet}:{meta.id}` |
| 元数据读不出 / 内容损坏 | 空列表 + warning，不抛 500 |

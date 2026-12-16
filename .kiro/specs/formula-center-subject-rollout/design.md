# 设计：公式中心按 D1 机制推广到 D4~N

## 一、现状 grep 确认（2026-12-16 现扫，脚本 `tmp_formula_center_rollout/scan_*.py`）

| 项 | 结果 |
|---|---|
| 已接入元数据机制 | D1 84 条 / D2 61 / D3 33（`FORMULA_INSTANCE_SUBJECTS` 默认 `D1,D2,D3`） |
| 静态目录 | 88 个底稿编码约 2270 条：D4 47 / D5 20 / D6 36 / D7 23 / E1 46 / F1 30 / F2 43 / F3 18 / F4 15 / F5 19 / G 287（14 码）/ H 472（10）/ I 198（6）/ J 100（3）/ K 474（13）/ L 158（8）/ M 175（10）/ N 109（5） |
| 页签标签表 `{code}SheetLabels.ts` | 有：D4~D7、G1、G2、G5、G8~G14、H10；其余要新建 |
| 宿主页签归一 | 78 个宿主 62 种写法；D3/D5/D6/D7 同型（`resolve{C}SheetCode` 在 `use{C}SheetRouting.ts`）；G1/G2/G5/G8/G9 同型（`extract{C}SheetCode`）；其余多为宿主内联 `currentSheet` |
| 多宿主科目 | F2（4 个宿主）、G4 / G6 / G7（各 3 个）；J1~J3 无 `Gt{code}*.vue` 宿主 |
| 值来源库（共享库 `formula_value_provenance`，wp 域） | 有记录：D4 56 / D5 32 / D6 49 / D7 71 / E1 3 / F1 3478 / H1 15；F2~F5、G~N（除 H1）为 0 |
| 后端同口径模块 | `formula_hub/d4_*`（note_main / value_sources / adjudication…）、`d5_*`、`d6_*`、`d7_*`；`checklist_value_sources.SPECS` 覆盖 D4 / D5 / E1；`f_cycle_registry` 覆盖 F1~F3；G~N 无 |
| 既有 parity 守卫（旧式，读静态目录） | D4~D7、E1、F1、F2；F3 起无 |
| 并发 | 另一会话 2026-12-16 00:3x 在改 D1（提交 136df2b0e）；本 spec 不碰 D1 文件，共享文件（`gen_formula_meta.py` CONFIGS、`formula_subjects.py` SUBJECTS、`config.py` 开关）只做追加 |

## 二、批次

| 批 | 科目 | 条数 | 特点 |
|---|---|---|---|
| 0 | 迁移工具 | — | 见第三节 |
| 1 | D7 → D5 → D6 → D4 | 126 | 有标签表、页签路由同 D3、有值来源写入方与旧守卫 |
| 2 | E1、F1~F5 | 171 | E1 / F1 有值来源；F2 四宿主、F2-1 动态条目保留为非元数据条目；F3 利息 ÷360 要钉住 |
| 3 | G1~G14 | 287 | 半数有标签表；G4 / G6 / G7 多宿主 |
| 4 | H1~H10 | 472 | H1 有值来源 |
| 5 | I1~I6、J1~J3 | 298 | J 无宿主，先查页面入口 |
| 6 | K1~K13 | 474 | |
| 7 | L1~L8、M1~M10、N1~N5 | 442 | |
| 8 | D2 / D3 第二档评估 | — | R8 |

每批结束：对账报告交用户确认 → 同批提交退役。批内逐科目推进，一个科目的产物自洽后再做下一个。

## 三、迁移工具（`tmp_formula_center_rollout/`，不入库，程序结束删）

### 3.1 静态目录 → 标签（`migrate_tags.py --subject D7 [--apply]`）

逐条处理 `(name, formula, category, desc, src)`：

1. **挂点**：候选符号 = `desc` 结尾全角括号组与 `src`「模块.符号」里的标识符；在本科目扫描范围内找声明（`function X` / `const X =` / `let X =`，含 composable 函数体内缩进声明）；优先 `src` 列出的模块。找不到或只在跨科目共用模块里 ⇒ 进「待人工」清单，人工挂到本科目调用点（指南 G5），实在没有挂点才进声明文件。
2. **标签**：`@formula` / `@name` / `@category` 逐字；`@sheet` = 目录表键；`@order` = 表内序号 × 10；`@owner` = 声明所在文件名；`@source` = 3.2 清理后的说明。
3. **id**：`{code小写}-{表号}.{符号转短横线，去 calc 前缀}`，附注表用 `note.*`，同表撞名加 `-2`。不用机器翻译名，保证可追溯到代码。
4. **写入**：声明正上方已有紧贴的 JSDoc 且不含本规范标签 ⇒ 在其结尾前追加（空行分隔）；否则新建块；保留文件原行尾与缩进；同一声明多条按目录顺序同块多组。

### 3.2 说明清理（G14 一次做完）

`desc` 里 ≥3 字符的英文标识符（白名单术语、单元格地址除外）按出现顺序移出正文，放进结尾「（A、B）」组；移除后留下的空括号、悬空分隔符删掉。对账时对旧目录 `desc` 施加同一函数再比，确保差异只有这一项。

### 3.3 对账（`reconcile.py --subject D7`）

旧目录输出（照抄 `wp_formula` 静态分支）vs 生成物 `static_entries`，逐条比 `(row_code, sheet_codes, row_name, formula, formula_category, formula_description, formula_source)` 与全册顺序。预期差异只有：说明清理（3.2）、来源列由多模块变单个 owner、幽灵条目修正、扫漏新增。

### 3.4 PIN 建议（`propose_pins.py --subject D7`）

对 PIN 候选，在定义块里找含公式运算符的实现行（单行 `return …` 优先）作代码片段、公式里的运算部分作目录片段，经骨架 `pin_fragment_problems` 验证可用才输出；其余人工钉。人工复核每条建议，不机械照收。

### 3.5 值来源现扫（`provenance_keys.py --subject D7`）

只读 SQL 列共享库该科目底稿的 `item:row:field` 去重键，供值绑定按同口径登记。

## 四、每个科目的产物

| 产物 | 位置 |
|---|---|
| 页签标签表 | `composables/{code}SheetLabels.ts` 的 `{CODE}_SHEET_LABEL_MAP`（键 = 合法 `@sheet`，目录 / 主入口键删掉，附注键用 `附注上市` / `附注国企`），宿主 `KNOWN_HTML_SHEETS` 等由它派生并断言前后相等 |
| 生成器配置 | `gen_formula_meta.py` `CONFIGS[code]` |
| 标签 | 实现旁 JSDoc |
| 页签解析 | `formula_hub/{code}_formula_instance.py` `resolve_{code}_sheet_code`；D3/D5/D6/D7 同型可共用移植骨架，但每科目一个函数、各自用例 |
| 科目登记 | `formula_subjects.SUBJECTS[code]` |
| 值绑定 | `formula_hub/{code}_value_bindings.py`（`BINDINGS` / `CHECK_BINDINGS` / `REALTIME`） |
| 守卫 | `tests/formula_management/test_{code}_surfaced_catalog_parity.py` 改写（新科目新建）；「无计算」登记迁入 `subject_guard_registry.py` |
| 退役 | 删静态目录段与 `{CODE}_NO_COMPUTATION_SHEETS` 等登记；`config.py` 开关默认值加入 |

## 五、取舍

| 决定 | 理由 | 代价 |
|---|---|---|
| 一个总 spec 分批，不按科目另立 88 个 spec | 88 份三件套重复且互相复述，违反膨胀控制 | 每科目现状核对写在 tasks 备注 |
| 工具化迁移 | 2270 条手贴不可行；逐字迁移可机器对账 | 工具只在本程序期间用 |
| id 由符号派生 | 可追溯到代码、确定性；翻译名不稳定 | 风格与 D1~D3 的英文短名略有差别 |
| 说明清理与迁移一次做 | 免得每个文件改两遍；对账时对旧说明施加同一清理函数，差异仍可证明只有这一项 | — |
| G~N 只做第一档 | 共享库这些科目值来源为 0，写入方属第二档 | 公式中心先只有「页面实时计算」徽标 |
| 共享文件只追加 | 并发会话在改 D1 | 提交前按文件挑选 |

## 六、风险

- 前端文件只加注释，不改代码；每科目跑 vitest 相关 spec 与 vue-tsc 比基线。
- 多宿主科目（F2 / G4 / G6 / G7）的 `@owner` 同名函数要写准；守卫的 `sheet_tab` 按真实分发组件登记。
- 共享库实测只读；需要写入的刷新先问用户。

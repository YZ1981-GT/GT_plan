# 设计：底稿披露表与附注表格按实际内容动态出行

## 1. 现状（2026-12-03 只读盘点）

### 1.1 附注端：已同步章节只认投影
- 显示：`views/composables/useNoteTableProjection.ts` 的 `currentNoteTables`。只要 `_source` 是 workpaper，且 `table_data` 带 `sub_table_data`，就用客户端投影 `projectSubTablesClient`。服务端 `_tables` 只按表名提供结构元数据：`structuralKeys` 含 `_row_types`、`headers`、`_column_groups` 等。
- 投影：后端 `note_sub_table_projector.project_sub_tables`，逐行遍历 `sub_table_data[表名]`，行数就是 builder 的输出，只跳过 `row_type=expandable` 的行。Word 导出（`note_content_utils.effective_table_data`）、合并附注拉数（`consol_note_standalone_reader`）都走这份投影。
- 写入：
  - 底稿同步：`wp_disclosure_sync_service.sync_from_workpaper` 按表名浅合并，推送的表整表替换，不动 `_tables`。
  - 公式推送：写 `sub_table_data`，与显示同源，同步后由 `reapply_pushed_cells` 重放。
- 冲突点（本 spec 处理前三项）：
  1. `disclosure_engine._append_missing_template_tables`（生成 / 重新生成对 workpaper 章节调用）把模板表以表对象包装（`{"headers","rows","columns"}`，行带 `values` 与 `_cell_meta`）塞进 `sub_table_data`，模板骨架行和 binding 取数值混进投影。实测【测试】安徽 八、21。
  2. `refill_sections` 只在 `gate.governed` 时拦「投影生效」章节；治理域外的已同步章节照写被遮住的 `_tables`。
  3. 前端 `structuralKeys` 把服务端 `_row_types`（按服务端行数推导）覆盖到客户端动态行上，行数不同就错位。
  4. （不处理）`_validation_rules` 挂在 `_tables` 上；公式推送缺表建骨架。登记为后续项。

### 1.2 底稿端：builder 大多以默认行起表
盘点 78 个 provider，结果按类型分：
- **A 类，写死骨架只填数**：M1~M10、L2/L4/L5/L7/L8、K2~K4、E1、F1/F3/F4、G1/G2/G6/G9~G11、N1、H3/H5~H9 等。
- **B 类，骨架 + 追加未匹配项目**：N2、K7~K13、I1/I2/I4~I6、D4、H1、J1 等。
- **C 类，完全按底稿行**：疑似 G8、H2、D2、G5，均未确认。
- **D 类，只有合计**：G3/G4/G12~G14 等。

已确认的顶替：
- N2 国企没有 N2-2 明细时，本期应交、本期已交按 0 处理，于是期末 = 期初。
- M7 期初、本期增加、本期减少恒为 0。
- M8 期初为 0 时取 M8-2 明细合计。

## 2. 方案

### 2.1 附注端（批 1，后端 + 1 处前端）
- `_append_missing_template_tables`：不再写 `sub_table_data`。章节已由底稿同步时，模板里缺的表只补进 `_tables` 作结构元数据。投影里没有这张表，附注就不显示它。这就是动态出行：底稿没产出的表不出现。
- `refill_sections`：判据从 `gate.governed and container == sub_table` 改为 `container == sub_table`。被拒写入仍走 `gate.record`，记进 `blocked_writes`。治理域外的 `gate.check` 会直接放行，因此这里改为按容器直接构造 `inactive_container` 判定。
- 存量清理工具 `scripts/fix/fix_note_injected_template_subtables.py`：
  - 识别口径：`_source` 为 workpaper，`sub_table_data[表名]` 是 dict 包装；或者它的行带 `values` 列表与 `_cell_meta`（这是模板行特征，builder 行是平铺字段）。
  - 处置：删掉该条，不动 `_tables`。
  - 用法：默认只预览；`--apply` 时须用 `--project` 指定项目，执行前写备份。
- 前端：`structuralKeys` 合并 `_row_types` 时，若服务端数组长度与客户端 rows 长度不等，不采用服务端的值。投影行自带 `is_total`，渲染按 `is_total` 判定。

### 2.2 底稿端（批 2 起）
- 共用 helper `components/workpaper/composables/shared/disclosureDynamicRows.ts`：
  - `pruneEmptyDefaultRows(rows, { defaults, label, values, texts? })`：去掉「标签属于默认行、金额全为空或 0、文字也全为空」的行。合计行、追加行、用户加的行不在 `defaults` 里，不受影响。
  - `orderRowsFromSource(sourceLabels, defaults)`：有源数据时按默认顺序排已出现的项目，未在默认里的追加到末尾。
- 只用于**分类表**的同步载荷，也就是附注那一份；底稿 Tab 的录入界面保持现状。结构类变动表不调用。
- N2（R2.3）：
  - 国企行模型增加可选 `endAudited`：没有 N2-2 明细、用四表种子带入时，填各税种期末未审数。
  - `computeN2SoeEnd` 规则：本期应交与本期已交都为空，且有 `endAudited` 时，期末取 `endAudited`；否则仍按「期初 + 本期应交 − 本期已交」。
  - 种子带入的 `payable` / `paid` 改为 null，原来是 0。
- 批 2 覆盖的 builder：N2、M1、M4、M5、M7、M8、K7、K8、K9、K10、K11、K12、K13。其余 A/B 类留在守卫棘轮清单里，逐个收口。

### 2.3 守卫
- `disclosureDynamicRows.spec.ts`：测 helper 的正反用例。
- `n2SoeEndFromAudited.spec.ts`：国企无明细时期末 ≠ 期初，且合计等于各税种期末之和。
- 已改 builder 的「空默认行不进载荷」表驱动用例：每个码用空回复构造载荷，断言数据行只剩合计行。
- 后端 `test_note_projection_writers.py`：
  - `_append_missing_template_tables` 不写 `sub_table_data`；
  - 治理域外已同步章节 refill 不写 `_tables`，并有被拒记录；
  - 清理工具识别口径有正反用例。
- 磁盘变异：对两处后端改动与 helper 各做一次，确认用例能打红。

## 3. 风险与取舍
- 去掉空默认行后，附注里原本列出、但金额为零的项目不再显示。这是用户要的动态出行。审计上可在附注编辑器手工补行。结构编辑对 workpaper 章节目前是禁用的，属已知限制，登记后续项。
- 分类表与结构表靠 builder 自己声明，不在平台层按「全零即删」一刀切，因为变动表的「本期减少 0」行必须保留。
- N2 期末取审定数而不按公式，会让「期初 + 应交 − 已交 = 期末」暂不成立。本期应交 / 已交留空本身就表示还没录明细，这比把期初当期末更接近真实；底稿勾稽提示照常提醒补录。

## 4. 后续项（不在本 spec）
- `_validation_rules` 迁到按表名挂载。
- 公式推送缺表建骨架只建合计行。
- A/B 类其余 builder 逐个收口（棘轮清单）。
- 附注编辑器对 workpaper 章节开放增删行。
- N2 「待认证 / 待抵扣进项税额」现归「其他」；是否并入「增值税」行按审计口径另定。
- N3 递延所得税负债预填同样一律 `abs()`（`_n3_deferred_tax_liabilities.py`），2901 子科目有借方余额时会同样算错；本轮未改，登记待核。
- 真实项目存量清理（陕西华氏 67 / 重庆和平药房 1 / 另一个项目 1 个章节）待用户放行后按项目 `--apply`。

## 5. 实施记录（2026-12-03）
- 清理工具「人工格」判据从「模式是 manual / locked」改为「模式是 manual / locked 且有值」：模板骨架把无 binding 的格默认标 manual、值为空，按模式判会把 58 张注入表全部误留。
- 【测试】安徽实测时发现 N2 审定表预填符号错误（见 tasks 7），一并修复：`_credit_signed` 读 `opening_direction` / `closing_direction`，借方为负、方向缺失按贷方。修后八、41 期初各税种合计 = 科目期初 −2,562,703.64，期末合计 = 科目未审数 −1,270,034.29；与审定数差 30,000 为 AJE，需在 N2-1 审定表保存后按税种分摊。
- K7 审定表有、默认行没有的补助项目原先被 `fillFromAudited` 直接丢掉，改为补成新行（Tab 带值化身份、离屏身份为空）。
- 回归：前端相关 193 文件全绿；后端 342 文件与干净 HEAD worktree 逐节点比对新增 0；磁盘变异 3/3 RED。

## 6. 第二轮（2026-12-03 用户追加）
- 行数上限：保留各模块原常量名、改为引用 `IMPORT_ROW_LIMIT = sys.maxsize`，原「超限截断 / 告警」分支不再触发（比较、切片、`range`、SQL `LIMIT` 都可直接用）。上传体积仍由全局请求体上限兜住。未放开：批量建项（业务上限）、C24 序时账 20000 行（待定）、自定义底稿渲染扫描 500 行（显示性能，不是导入）。
- 去空行放在后端唯一写入口而不是逐个 builder：普查显示约 45 个底稿、150 张表有全空预置行，逐个 builder 改动面大且新 builder 会再犯；后端一处对 Tab 同步与离屏刷新同时生效，前端 builder 不需要改（第一轮已改的 `pruneEmptyDefaultRows` 保留，作用相同）。判据：有金额列声明的分类表；变动表（行名开头是期间词）不动；段标题 / 段小计随段内容取舍；结构标记行（「……」可扩位）保留。
- 未覆盖：公式推送建的主表骨架（E1 八、1 货币资金 / 八、93 受限资产）不经底稿同步，空行仍在；推送按行名定位，去掉骨架行会让之后有数时找不到行，需在推送侧另做（只建合计行 + 有数时追加行）。`八、42` 其他应付款汇总表是按模板重建的派生表，保持模板三行。
- N2 待认证 / 待抵扣进项税额：动态出行解决了「归到哪一行」——不再猜，也不并进「其他」，合计仍与科目一致。它们按会计准则通常应重分类到其他流动资产 / 其他非流动资产列报（审计调整），这属于审计判断，仍需在 N2-1 审定表 / 重分类分录里处理。

## 7. 第三轮（2026-12-04）
- 标题库只回答「这张表的模板里有没有这一行、排在哪」，不决定写什么；找行仍是 `note_writer.find_row`，找不到才查标题库，查到且值非零才插行。模板格式表（行带 `values`）不动。
- 缺表时仍建完整骨架（`pick_fallback_total` 要靠「减：…准备」行选合计），推送后再修剪全空行。第二次推送若数没变但旧骨架空行还在，`prune_after_push` 的结果也算一次写入，保证落库。
- 行数上限：沿用 `IMPORT_ROW_LIMIT`；批量建项模板只对前 2000 行铺下拉 / 样式。
- 逐项目结果（2026-12-04）：【测试】安徽页面链路 70 章 151 表，空行 11 → 8（八、1 / 八、42 已清，八、93 共享表的按段占位行不动）；公式同步集团 / 甲 / 乙 0。真实项目模拟修剪待清理行数：陕西华氏 462（69 章）、医疗器械 111、和平药房 2025 年 10；真实项目公式推送试运行：华氏 / 四川物流 / 和平物流 无底稿数据全跳过，医疗器械 / 宜宾 / 重药安徽 / 和平药房 无失败。
- 待用户放行：真实项目写入清理（上述三个）；八、31 医疗器械重复值。
## 8. 第四轮（2026-12-04 复盘）
- 14 项「失败」的真因不是失败：G7 走严格批量同步，批里带了「七、子公司基本情况」，单体项目口径不适用，原先抛 `ValueError` 使整批回滚、其余 G7 章节也没同步。改为跳过后和平药房 2025 多同步 14 章。
- 华氏八、32：模板绑定「其他非流动资产 / 合同资产」取试算表 1141，项目没有该科目，解析器 fail-closed 返回 None，整章标错。缺码归零是显式声明（`missing_policy`），只给这一张可选表声明，不放开全局 fail-closed。
- 仍未做：其余 215 个取试算表的绑定没有缺码归零声明，遇到项目没有该科目时同样整章报错，需按表逐个裁决，不一刀切。
## 9. 受限资产按实际内容出段（2026-12-04）
- 共享表的段边界靠落库行的 `_seg` 戳定位。整段去掉后戳消失，旧的「按模板下标裁剪」会越界覆盖别人的行，所以动态表另走 `insert_index`：紧跟模板顺序上最近的前序段之后，没有前序段就放在后序第一个段之前，一个段都没有就放最前（基线剩下的只有尾部兜底 / 合计行）。
- 基线里有「没戳、又不是兜底 / 合计 / 可扩行」的行 ⇒ 历史数据，回到旧口径，不猜位置。
- 范围只限两类表名前缀，不影响外币货币性项目、现金流补充资料等其他共享表。
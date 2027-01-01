# 设计：附注 Word 导出的标题与表格按模板出具

改动都在模板模式的块重建里（`note_template_*` 四个模块 + 一个新伴生模块），不动 `note_word_exporter.py` 与程序化导出。
入口调用链不变：`export_with_meta(mode=template)` → `fill_template_blocks` → `rebuild_block` → `render_cloned_table` /
`_render_table_elements`。

## 1. 数据行样板（R1，`note_template_table_look.py`）

`_pick_prototype(data_rows, label)` 换成一次为整张表规划：`plan_row_prototypes(data_proto, labels) -> list[RowChoice]`。

```text
模板数据行 tpl[j] = (tr, 首列规范化文字)；合计类 T = 首列以 合计/小计/总计 开头；非合计 P
对库内第 i 行（按顺序）：
  同名：从游标往后找同名模板行，找到则用它并把游标移过去；往后没有再从头找
  合计类且无同名：用 T 中同类（首字相同）第一条，否则 T[0]
  其余：记为「普通行」
普通行按连续段处理（段 = 相邻的普通行）：
  样板：段首 P[0]、段末 P[-1]、中间取首个「无上下框线且不加粗」的 P 行，没有则 P[0]
  框线：只有表内第一条数据行保留上框线；只有下一行是合计类（或表尾）的段末保留下框线；其余去掉单元格上 / 下框线
  P 为空：用数据行首条（多为合计行）并去掉加粗
```

`_set_cell_text` 复制样板 run 属性时去掉 `w:color`、`w:highlight`（R1.5）。表头行仍原样保留。
旧测试 `test_prototype_falls_back_to_total_then_first` 断言的是「对不上行名就用合计行」，即本次要修的行为，改为新口径。

## 2. 列按含义对位（R3、R4.2，新模块 `note_template_column_plan.py`）

```text
plan_columns(sample, table) -> ColumnPlan(mode, order, dropped, lost)
  模板键：note_word_table.parse_word_table(sample).header_paths → note_table_header_library.path_keys
          逻辑列数 ≠ 网格列数 ⇒ mode=unknown
  库内键：column_keys(table)，只取 _valid_indices
  单列匹配（模板第 j 列 ↔ 库内第 i 列）：kind 相同；period 相同或任一侧为 None；
          measure 相同，或 库内 measure = (余额计量,) + 模板 measure（余额计量取词表 balance_measures）
          先取精确匹配，唯一才算；否则取余额前缀匹配，唯一才算；一个库内列被两个模板列选中 ⇒ 两边都不算
  列数相同：全部对上且非恒等 ⇒ permutation；否则 identity（按位置，现状）
  列数不同：库内有数的列都对上、且模板独有列都是说明类 ⇒ projected（order 里模板独有列为 None）；
          否则 lossy（lost = 对不上的有数列，missing = 库内没有的模板金额 / 比例列）
  有数 = 任一行该列显示值不为空 / 0 / "-"
```

`render_cloned_table(..., plan=None)` 新增可选参数：不传时内部现算（直调方与既有测试不受影响）；
按 `order` 取值、取 `column_kinds` / `column_ratio_scales`；`mode ∈ {identity, permutation, projected}` 才克隆，否则返回 None。

`split_compound_header_paths(table)`：`note_period_layout.header_paths` 的末级文字按 `_level_parts` 拆层
（「账面余额-金额」→ 账面余额 / 金额；带数字、公式的不拆），有拆分才返回带 `_header_paths` 的浅拷贝，
`_render_table` 据此画三级表头（既有 N 级表头路径）。只用于模板模式回退路径。

## 3. 表位对位（R2、R6，`note_template_block_fill.py`）

`_layout` 收尾：
- 没有表位序号的表（节外收进来的）按顺序取 `max(已有序号)+1` 起的序号（R6.1）；
- 首个「没有表题、没有所属子标题」的表位记 `title_key = _norm_key(块标题)`（R6.2）。

`_match_tables(lay, tables)`：
1. 续表判定：表名带 `（续…）`，或以 `续：` / `续:` 开头，或 `continuation_of_index` 非空。
   续表位：主表表位之后第一个未占用表位，表题是续表表题（带 `（续…）`、正文只有「续」、或以「续：」开头）⇒ 放这里；
   否则按现规则（表名键命中的带续表位）；都没有 ⇒ 跟主表（R2）。
2. 表名键匹配（现状）。
3. 块标题匹配：键 = `title_key` 的表位（R6.2）。
4. 按序号兜底（现状条件），跳过「已有库内表名与块标题相同」而被预留的块标题表位。

`rebuild_block._render`：
- 额外表补表题时，表名键等于块标题键则不补（R6.3）；
- 克隆前先 `plan_columns`，传给 `render_cloned_table`；克隆失败且 `plan.mode ∈ {lossy, unknown}` 且列数不同
  ⇒ 记入 `BlockRebuildStats.platform_layout`（R4.3；额外表 `report_layout=False` 不记，它们在模板里本就没有位置）；
  回退渲染前过 `split_compound_header_paths`，表头行数随之取 3。

## 4. 编号重启按级别（R5，`note_template_docx_base.py`）

新增 `_num_level(el, styles)`：显式 `numPr/ilvl`，否则样式链上的 `numPr/ilvl`（沿 `basedOn`），无编号返回 None。
`_transfer_restarts` 的待转重启改为按级别存：被删的重启段存 `pending[级别]`；保留的重启段清掉同级待转；
保留的、靠样式编号的段只接同级的待转。`transfer_title_restarts`（同为节标题级别）行为不变。

## 5. 空分节（R7，`note_template_doc_ops.py`）

`collapse_empty_sections` 判「节内无内容」时，`##SECTION:…##`、`##/SECTION:…##`、`##STYLE_REF:…##`、
`{{section:…}}`、`{{table:…}}` 段不算内容（`{{seq:…}}` 会填成编号，算内容）。
`_drop_section_break` 仍按原可见判定决定是否删分节符段本身，不会误删带标记文字的段。

## 6. 导出提醒（R4.3，`note_template_export_fill.py` / `note_template_doc_ops.py`）

`DeliveryReport.platform_layout_tables`：`章节称呼「表名」`；提醒：
「以下表格的列与附注模板不同，按平台表结构导出：…」（最多列 6 个，多出写「等 N 处」）。

## 7. 测试

新文件 `tests/services/test_note_template_fidelity.py`（合成文档，不连库）：
- R1：对不上行名的数据行不取合计行、不加粗；首 / 中 / 末框线；只有合计行时去加粗；蓝色去掉；同名行多次按顺序对位。
- R2：「续：」表位接住「（续：期初余额）」表且表头取该表位；以「续：」开头的表名按续表处理。
- R3：递延所得税两列互换按含义重排；应交税费 5 列（本期应交 / 已交无数）投到模板 2 列；有数列对不上 ⇒ 返回 None。
- R4：「账面余额-金额」拆成三级表头；回退表进导出提醒。
- R5：被删 5 级重启不转给 4 级标题；同级照转。
- R6：节外表取到序号；块标题下表位对上库内同名表；与块标题同名的额外表不补表题。
- R7：只剩块标记的横向节被并掉。
- 模板守卫：4 套模板每个表位都有序号，首个无表题表位有块标题键。

变异在 `tmp_note_word_0101/mut_wt`（HEAD 分离 worktree + 本批改动）里做，不在主工作区改源文件（主实例热重载）。

## 8. 验收（R8）
- `tmp_note_word_0101/stats_probe.py` 复跑 7 个项目，与改前 `stats_all.json` 对比；
- `tmp_note_word_0101/base/*.docx`（改前）与改后逐表比对文字，变化逐条归因；
- 浏览器：附注编辑页导出 Word（陕西华氏），Word COM 转 PDF 看应收账款、预付、其他应收款、递延所得税、应交税费、长期待摊费用页；
- 48 个相关测试文件改前 / 改后 junit 差集。

## 9. 文件规模
`table_look` 435 → 约 530；`block_fill` 662 → 约 710；`doc_ops` 485 → 约 505；`docx_base` 181 → 约 215；
新模块约 170；均低于 800 行门。

## 10. 风险
- 列对位只在「含义一一对上」时改变现状，列数相同而含义对不上的表仍按位置写（不扩大影响面）。
- 块标题匹配可能让库内同名表占到块标题表位：只对首个无表题、无子标题的表位生效，并由改前改后逐表比对兜底。

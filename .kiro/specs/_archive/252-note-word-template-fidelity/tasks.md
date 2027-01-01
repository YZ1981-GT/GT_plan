# 任务：附注 Word 导出的标题与表格按模板出具

- [x] 1. 数据行样板规划与批注色
  - `note_template_table_look`：`plan_row_prototypes` 替换 `_pick_prototype`；段首 / 中 / 末样板与框线；只有合计行时去加粗；`_set_cell_text` 去颜色与突出显示
  - 改 `test_prototype_falls_back_to_total_then_first` 为新口径（`test_prototype_unmatched_label_uses_plain_row_not_total`）；新测试覆盖 R1.1–1.5
  - _需求：R1_

- [x] 2. 列按含义对位
  - 新模块 `note_template_column_plan.py`：`plan_columns`、`split_compound_header_paths`
  - `render_cloned_table` 接 `plan`（可选），按 `order` 取值与列类型
  - 测试：递延所得税重排、应交税费投影、有数列对不上返回 None、同列数含义不符保持按位置、说明类模板列留空、余额计量对位
  - _需求：R3、R4.2_

- [x] 3. 续表表位
  - `_match_tables`：续表判定扩到「续：」开头；主表后紧接的续表表位接续表（`_continuation_slot`）
  - 测试：「续：」表位接住「（续：期初余额）」并用其表头；「续：」开头的表名按续表处理
  - _需求：R2_

- [x] 4. 节外表序号、块标题主表、额外表表题去重
  - `_layout` 补序号与 `title_key`；`_match_tables` 块标题匹配与预留；`_render` 同名表题不补
  - 测试 + 4 套模板守卫（每个表位都有序号；国企单体 5 个单表节首表位有块标题键）
  - _需求：R6_

- [x] 5. 编号重启按级别
  - `_num_level`；`_transfer_restarts` 按级别待转
  - 测试：5 级重启不转给 4 级、5 级转给其后 5 级；真实模板端到端「其他应收款项」编号级别与样式一致
  - _需求：R5_

- [x] 6. 空分节判定忽略块标记
  - `collapse_empty_sections` 用 `_deliverable_content`；测试：只剩块标记的横向节被并掉、标记段留给收尾清理
  - _需求：R7_

- [x] 7. 平台结构表的表头与导出提醒
  - `_render` 回退路径：记 `platform_layout`（额外表不记）、拆三级表头；`DeliveryReport.platform_layout_tables` 与提醒文案
  - 测试：回退表进提醒且三级表头；额外表不进提醒
  - _需求：R4_

- [x] 8. 7 个项目复跑与逐表比对
  - `tmp_note_word_0101/stats_probe.py`（改前 `stats_all.json` / 改后 `stats_after.json`）：非合计行用合计行样板 269/1443 → 0/1653、续表表头期别错 7 → 0、
    列错位 7 → 0、编号级别错 9 → 0、标题下重复表题 21 → 0、空分节 7 → 0、表格数据行批注色 77 → 0；回退表 46 → 14
    （7 个项目都剩「按账龄披露其他应收款项」，5 个剩「（1）按账龄披露应收账款」，均进导出提醒；另 2 张是模板里没有位置的额外表）
  - 逐表比对（`base/` ↔ `after/`，`table_diff.txt`）：变化只在 预付款项按账龄、其他应收款汇总表与续表、长期待摊费用 / 销售费用 / 资产减值损失 /
    外币货币性项目 / 所有权受限资产的重复表题、递延所得税列、应交税费、其他收益、投资收益、信用减值损失、固定资产 / 货币资金汇总表归位、
    期末单项计提坏账准备「计提理由」列；保留章节数 7 个项目均不变
  - Word 转 PDF（陕西华氏）：前五名等表数据行不加粗无蓝字、其他应收款汇总表在节首且编号「（1）」、续表表头「期初余额」、递延所得税金额在「递延所得税资产/负债」列、空白页 1 → 0（45 → 43 页）
  - _需求：R8.1、R8.2_

- [x] 9. 浏览器实测
  - `tmp_note_word_0101/e2e_export.mjs`：admin 登录陕西华氏附注编辑页 → 导入导出 → 导出 Word → 确认导出 → 导出核对「仍要导出」→ 下载 96,646 字节；
    导出提醒含「按平台表结构导出：八、5 应收账款「（1）按账龄披露应收账款」、八、9 其他应收款「按账龄披露其他应收款项」」；
    下载件与脚本导出逐表文字一致（`browser_diff.txt` 0 处变化）、编号级别错 / 重复表题 / 空分节 / 批注色均 0；
    控制台唯一报错是导出核对的 409（确认流程本身，属预期）
  - _需求：R8.3_

- [x] 10. 回归、变异与收尾
  - 48 个相关测试文件 + 新测试（`DATABASE_URL` 指向不存在的库）：改前 13 失败 / 1436，改后 13 失败 / 1462（含 26 个新用例），
    两轮失败集合逐条相同（`junit_list.py` 比对），新增红 0、修复 0。13 条改前即红：11 条连不存在的库（`formula_hub/test_consistency_gate_endpoints_pg.py` 10 条、
    `test_deliverable_generation_membership_auth::test_compare_only_reads_this_projects_execution` 1 条，InvalidCatalogNameError），
    `test_sprint6_word_export` 组合导出包 2 条（用例的 mock `execute` 只给 2 次查询结果，附注导出取数时 `StopAsyncIteration`）
  - 变异 20/20 KILLED（`tmp_note_word_0101/mutate.py`，在 HEAD 分离 worktree 里做）；首轮 M11 存活 ⇒ 补强用例（续表表位带真实模板的表题键）后打红
  - INDEX / CATALOG / memory 更新；提交
  - 复盘后再修（同一提交之后的跟进）：列语义按来源列取（目录第 0 项是标签列，重排后金额仍折算、比例不折算）；
    样例行合并单元格时改用一格对一列的行，没有这样的行才按平台表结构导出；同名行用完不再回头对。
    续表没有续表表位时本来就会补表题，块标题表位的预留不挡住后面的表，这两项核对后不改
  - _需求：R8.4_

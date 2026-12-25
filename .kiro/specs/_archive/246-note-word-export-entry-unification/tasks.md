# 实施任务：附注 Word 导出入口统一走模板排版

> 待拍板 D1~D3 见 requirements.md；D1 选 A 或 C 时任务 7 跳过。

- [x] 1. 拍板 D1~D3，结果写回 requirements.md「待拍板」表
  - 2026-12-24 用户拍板三项均选 A；任务 7 随 D1=A 不做
  - _需求: D1, D2, D3_

- [x] 2. 模式判定、模板缺失错误与提醒编码（伴生模块 `note_export_mode.py`）
- [x] 2.1 新建 `resolve_note_export_mode` / `NoteTemplateMissingError` / `encode_export_warnings` 及单测
  - `services/note_export_mode.py`（判定 / 模板缺失消息 / base64url 编码与截断 / 包内提醒正文）；单测 `tests/services/test_note_export_mode.py`
  - _需求: R1.1, R1.2, R2.5, R3.3_
- [x] 2.2 `_export_template_mode_with_meta` 改抛 `NoteTemplateMissingError`，路径只写日志
  - 用例 `test_missing_template_error_hides_the_server_path`：消息含「国企单体附注模板」、不含目录与 `.docx`，路径只在日志
  - _需求: R2.5, R4.3_
- [x] 2.3 交付中心、一键生成全套两处内联判定改调同一函数；先 grep 前端，确认没有调用方给交付中心传别的 `mode` 值
  - 前端唯一调用方 `DeliverableCenter.vue` → `renderDisclosureNotes` 请求体只有 year / selected_sections / consistency_token，不传 `mode`；非法显式值改返 422
  - _需求: R1.3, R1.4_
- [x] 2.4 守卫：`USE_TEMPLATE_FILL_SERVICE` 与 `"programmatic"` 不得出现在同一表达式；变异验证（恢复任一处内联写法必须打红）
  - `tests/test_note_export_mode_single_source.py` 6 例（含判据自检与豁免清单防过期），连同 2.1 单测共 30 passed
  - 变异 11/11 打红后按字节还原（`tmp_word_spec_check/_mutate_r5.py`）：交付中心与一键生成全套恢复内联写法、4 个入口与组合包把模式写死、批量导出不写提醒文件 / README 丢失败原因 / 通用异常泄露原文、组合包不写提醒文件
  - _需求: R1.3_

- [x] 3. 附注编辑页导出、项目附注导出两个端点
  - 请求体加可选 `mode`；改调 `export_with_meta(mode=…, flatten_formulas=True)`；有提醒时带响应头；缺模板返回 503 中文
  - 更新 `test_export_endpoints_acceptance.py` 两组替身与断言；新增缺模板、提醒头截断用例
  - 两端点沿用确认快照（`preloaded_notes` / `unit_policy`）与交付中心同参；`test_export_endpoints_acceptance.py` 23 passed
  - _需求: R2.1~R2.5, R3.3_

- [x] 4. 前端：编辑页导出后弹出导出提醒
  - `noteWordExport.ts` 加 `readExportWarnings`；`showDeliveryWarnings` 抽到 `utils/deliveryWarnings.ts`，交付中心改用共用版；`useNoteExport` 下载后调用
  - vitest：解码往返（中文、截断）、有提醒弹窗、无提醒不弹；交付中心既有用例不回退
  - 新增 3 个 spec，连同编辑页特征测试、composables、交付中心 4 个源码接线 spec 共 9 文件 133 passed
  - _需求: R3.1~R3.4_

- [x] 5. 组合导出包
  - 改调 `export_with_meta`；写 `_附注导出提醒.txt` 并在 manifest 记 `delivery_warnings`；缺模板转 `ExportPackageBuildError`
  - `test_export_package_fail_closed.py` 替身补 `export_with_meta`；新增提醒文件、manifest 字段、缺模板用例
  - 新用例放 `tests/test_export_package_note_mode.py`（原文件加上会到 872 行，超 800 行门），两文件 19 passed
  - 实施中踩到：新导入的 `warnings_text` 覆盖了函数里同名的一致性警告变量，改名导入
  - _需求: R4.1~R4.3_

- [x] 6. 底稿批量导出（数据模式）
  - 改调 `export_with_meta`；写 `_附注/导出提醒.txt` 并登记进 README；附注生成失败时 README 写明原因
  - 新增用例：有提醒写文件、失败写原因、其他文件照常导出
  - `bulk_export_service.py` HEAD 即 961 行（超 800 行门、不在白名单），任何暂存都过不了 pre-commit ⇒ 跳过原因文案、README、附加文件三块原样移到 `bulk_tab/bulk_export_extras.py` 并从原模块重新导出（611 + 418 行，行数门通过）
  - 通用异常给「生成附注时出错（异常类名），请稍后重试…」，不带异常原文；新用例 `tests/services/test_bulk_export_note_mode.py` 5 例，批量导出相关 5 文件 97 passed
  - _需求: R5.1~R5.3_

- [x]* 7. 工作稿导出（仅 D1 选 B）
  - 2026-12-24 D1=A ⇒ 按本任务前置条件不适用，未改代码
  - 编辑页导出改下拉（交付版 / 工作稿）；工作稿文件名带「工作稿」
  - 程序化中文编号超过二十继续用中文（抽共用数字工具，复用 `report_body_postprocess._cn_number` 的算法）
  - _需求: R7.1~R7.3_

- [x] 8. 真实项目验收（重药安徽 0ec33ac9，只读）
  - 探针直接调 `export_with_meta`：按 4 个入口与交付中心的参数分别产出文档，逐项比对可见文字序列、表格数、逐格数值
  - 全空表 0、编制说明段 0、八章编号写法与模板一致；Word COM 只读打开无报错；记录改造前后耗时
  - 浏览器（无头脚本，`http://127.0.0.1:3030`）：编辑页导出 → 下载并弹出提醒；底稿列表批量导出数据 → 包内附注与提醒文件齐全
  - 2026-12-24 结果（记录 `tmp_word_spec_check/R8_REPORT.md`）：4 个入口（编辑页与项目附注导出走 HTTP 9980、组合包与批量导出进程内回滚）及浏览器两份导出件，与交付中心同参产出的可见文字 954 行、单元格 2162 格、表格 49 张全部相同，docx 各部件逐字节相同；导出提醒 7 条在响应头 / manifest / 两个提醒文件 / 浏览器弹窗逐字相同
  - 全空表 0（同一数据程序化排版 158 张里 105 张全空）；`guidance_text` 编制说明 0 段；报表项目注释章 Word 编号 42 项全是「N、」与模板一致；Word COM 只读打开 5 份无报错（59 页）；耗时改造前后持平略快（编辑页 2.1→1.9 秒，组合包 3.2/2.3→2.4/2.1 秒）
  - 🔴 实测发现并修复：确认快照 `_NOTE_FIELDS` 少复制 `section_id`（12-15 加确认令牌时引入）⇒ 模板块按 section_id 兜底认领附注失效，交付中心与两个下载入口少 12 节（四章会计政策等），提醒还误报「模板里没有对应位置」；补列后与读库路径逐行相同。守卫顺着 `note_*` 导入扫出导出链路读的全部附注列并断言快照都有，变异 2/2 打红。12-15 以来没有生成过附注交付件（最后一版 10-16），存量不受影响
  - 范围外发现（未改，见记录 §6）：正文里 6 段「注：企业应…」模板说明未被交付过滤剔除；「X、数据资源」照搬模板的 X；存货表首列过窄；增量导出的上次清单从未落库
  - _需求: R8.1~R8.4_

- [x] 9. 收尾
  - 回归：HEAD 基线 worktree 对同批测试文件跑失败集合差集，新增红 0
  - INDEX 活跃表进度、CATALOG 重新生成并跑两个守卫；本 spec 首次提交时 INDEX 统计行 Active 加 1
  - memory 更新附注导出入口的现状
  - 2026-12-24：引用改动模块的 109 个既有测试文件，HEAD（20a05260b）基线 111 红 / 工作区 107 红；新增红 1 个 `test_pdf_export.py::test_api_get_history` 是两轮并行同时调 LibreOffice 失败，单独重跑 15 passed；修复 5 个（`test_note_template_block_fill` 夹具）。新增 4 个测试文件 38 passed，前端 9 个 spec 133 passed，行数门全过
  - INDEX 活跃行改 13/13、CATALOG 已重新生成；统计行 Active 加 1 留到首次提交（本次未提交，spec 目录未跟踪时现值与已跟踪目录一致）
  - _需求: 全部_

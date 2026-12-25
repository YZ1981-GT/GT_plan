# 设计：附注 Word 导出入口统一走模板排版

## 1. 现状（现扫 2026-12-24）

### 1.1 7 条生成路径

| # | 路径 | 位置 | 怎么定模式 | 结果 |
|---|---|---|---|---|
| 1 | 交付中心「生成附注」 | `routers/deliverable.py` `render_disclosure_notes`（L768~771） | 请求体 `mode` 优先，否则内联 `"template" if settings.USE_TEMPLATE_FILL_SERVICE else "programmatic"` | 模板 |
| 2 | 一键生成全套 | `services/full_deliverables_executor.py` L619 | 同一表达式内联 | 模板 |
| 3 | 交付件增量刷新 | `services/deliverable_refresh_rebuild.rebuild_refresh_block` | 直接走 `note_template_block_fill.rebuild_block` | 模板 |
| 4 | 附注编辑页「导出 Word」 | `routers/disclosure_notes.py` `export_word`（L1258~1268） | 不传，`export()` 默认 | 程序化 |
| 5 | 项目附注导出 | `routers/note_export.py` `export_word`（L55~66） | 不传 | 程序化 |
| 6 | 组合导出包 | `services/export_package_service.py` L164~170 | 不传 | 程序化 |
| 7 | 底稿批量导出（数据模式） | `services/bulk_tab/bulk_export_service.py` L860~866 | 不传 | 程序化 |

前端可达性：路径 4 由 `DisclosureEditor.vue` → `views/composables/useNoteExport.ts` 触发；路径 7 由 `WorkpaperList.vue` → `WpBulkDialog` → `useBulkTabImportExport.exportData` 触发；路径 5、6 的唯一调用方是 `components/ExportDialog.vue`，它只挂在 `components/WorkflowDashboard.vue` 里，而后者在全前端没有挂载点（只出现在 `components.d.ts` 的自动注册里）。

### 1.2 复用的现有件

| 件 | 用途 |
|---|---|
| `NoteWordExporter.export_with_meta(..., mode=...)` | 两种模式的统一出口，返回 `(BytesIO, NoteExportMeta)` |
| `NoteExportMeta.delivery_warnings` | 模板排版产出的导出提醒（交付中心已在用） |
| `prepare_confirmed_note_export` | 确认令牌；不依赖排版模式，本 spec 不动 |
| `services/noteWordExport.ts` `requestNoteWord` | 编辑页与 `ExportDialog` 共用的下载封装，已拿到完整 axios 响应（含 headers） |
| `DeliverableCenter.vue` `showDeliveryWarnings` | 交付中心的提醒弹窗（`ElMessageBox.alert`，逐条转义列出） |

### 1.3 已核对、不需要做的

- 模板克隆路径（`render_cloned_table`）不拦截以 `=` 开头的残留公式串。真库现查（未删项目，jsonpath 检查 `values[*]` 与 `values[*].value`）：**0 条附注带这种单元格**，本 spec 不处理。
- 交付件增量刷新与全量生成用的是同一套重建逻辑（`rebuild_block`），不会混入程序化表格。
- 行数门：`note_word_exporter.py` 白名单 2005、现 2071（+3.3%，门限 5%）；`routers/deliverable.py` 1885，`routers/disclosure_notes.py` 1809，`full_deliverables_executor.py` 808。新逻辑一律放新的伴生模块，调用点只改几行。

## 2. 方案

### 2.1 新伴生模块 `backend/app/services/note_export_mode.py`

```python
NoteExportMode = Literal["template", "programmatic"]

def resolve_note_export_mode(explicit: str | None = None) -> NoteExportMode: ...
    # None → 按模式开关；"template" / "programmatic" → 原样；其他值 → ValueError（路由转 422）

class NoteTemplateMissingError(FileNotFoundError): ...
    # 中文消息只含模板类型与口径（如「国企单体附注模板」），绝对路径只写日志

WARNINGS_HEADER = "X-Note-Export-Warnings"
WARNINGS_HEADER_MAX_CHARS = 2048

def encode_export_warnings(warnings: list[str]) -> str | None: ...
    # 空列表 → None（不发头）
    # base64url(UTF-8 JSON {"items": [...], "omitted": N})；超过上限时从末尾开始丢条目，omitted 记丢掉的条数
```

- `_export_template_mode_with_meta` 里的 `raise FileNotFoundError(...)` 改成 `raise NoteTemplateMissingError(...)`（同一行，不增加行数），路径写日志。它是 `FileNotFoundError` 的子类，已有 `except FileNotFoundError` 的调用方行为不变。
- 路径 1 的内联表达式改为 `resolve_note_export_mode(body.mode)`，路径 2 改为 `resolve_note_export_mode()`。交付中心请求体现有的 `mode` 是 `str | None`，非法值目前被静默忽略、按开关处理；改成同一函数后非法值返回 422。实施前先 grep 前端，确认没有调用方传别的值。
- 守卫：AST 扫描 `backend/app`，除 `note_export_mode.py` 外，`USE_TEMPLATE_FILL_SERVICE` 与字面量 `"programmatic"` 出现在同一个表达式里即红。只读开关做别的事（如报告正文在 `TemplateFillService` 与旧路径之间选择）不受影响。

### 2.2 路径 4、5（直接返回文件流的两个端点）

- 请求体 `NoteWordExportRequest` 增加可选字段 `mode: Literal["template", "programmatic"] | None = None`。D1 选 B 时前端用；选 A 时前端不传。
- 调用改为 `export_with_meta(..., mode=resolve_note_export_mode(body.mode), flatten_formulas=True)`。路径 4 原来没有传 `flatten_formulas`，这次补上。
- 有提醒时响应加 `X-Note-Export-Warnings` 头；`NoteTemplateMissingError` 转 503 + 中文 detail；其他异常维持现状（500）。
- 为什么用响应头：这两个端点直接返回文件流，没有 JSON 包；改成「先落交付件再给下载地址」会让编辑页每导出一次就新增一个交付件版本，副作用太大。头部长度设上限，是因为反向代理默认的响应头缓冲一般只有 4~8 KB，超过会直接 502。

### 2.3 前端（路径 4）

- `services/noteWordExport.ts` 新增 `readExportWarnings(response): { items: string[]; omitted: number }`：读头、base64url 解码、`TextDecoder` 转 UTF-8、`JSON.parse`。头缺失或解析失败时返回空结果，不影响下载。
- 把 `DeliverableCenter.vue` 的 `showDeliveryWarnings` 抽到共用的 `utils/deliveryWarnings.ts`，交付中心与编辑页都用它，不复制第二份。
- `useNoteExport.ts` 下载后调用；有条目时弹窗标题「附注导出提醒（不影响本次导出）」；`omitted > 0` 时末尾加一条「另有 N 条提醒，完整清单请在交付中心生成附注后查看」。
- `ExportDialog.vue` 不改（未挂载）。

### 2.4 路径 6（组合导出包）

- 改调 `export_with_meta(mode=resolve_note_export_mode(), flatten_formulas=True)`。
- 有提醒时写 `_附注导出提醒.txt`（每条一行，UTF-8），manifest 附注条目加 `delivery_warnings`；提醒文件本身也登记进 manifest（type 为 `note_delivery_warnings`）。
- `NoteTemplateMissingError` 包成 `ExportPackageBuildError`，消息中文、不带路径。

### 2.5 路径 7（底稿批量导出，数据模式）

- 改调 `export_with_meta(mode=resolve_note_export_mode(), flatten_formulas=True)`。
- 有提醒时写 `_附注/导出提醒.txt` 并加入 `written`；README 附加文件说明登记「附注导出提醒（未导出的章节等）」。
- 附注生成失败时把中文原因带到 README 附加文件段：「本次未附带附注：<原因>」。其他文件照常导出。

### 2.6 D1 选 B 时（R7）

- 编辑页工具栏「导出 Word」改成下拉：交付版（默认）/ 工作稿（含编制说明）。工作稿请求体带 `mode: "programmatic"`，文件名 `附注_工作稿_{year}.docx`。
- 程序化排版的 `_CN_NUMBERS_PAREN` 只到二十：改成按数字生成中文，复用 `report_body_postprocess._cn_number` 的算法，抽到共用的数字工具。
- 投入产出：选 A 时编号这条只会在开关关闭的应急回退里出现，不做；选 B 时工作稿是用户能点到的出口，必须做。

## 3. 风险与对策

| 风险 | 对策 |
|---|---|
| 模板里没有对应位置的库内章节不会导出（程序化会全部导出） | 导出提醒逐条列出（R3 / R4 / R5）；真实项目验收时核对提醒内容 |
| 编制人习惯了带编制说明的导出件 | D1 拍板；选 B 时保留工作稿 |
| 组合包在模板缺失时整包失败（原来程序化不会因此失败） | 与包内其他来源的「失败不出包」一致；错误文字说明原因 |
| 编辑页导出的文档会带章节书签和内容控件（交付中心导出的同样有） | 与交付中心保持一致，不按入口区分 |
| 导出耗时变化 | R8.3 记录改造前后耗时；超过交付中心同口径导出耗时的 1.5 倍时先定位原因再决定 |

## 4. 验证

- 单测：`resolve_note_export_mode` 的四类输入；`encode_export_warnings` 空、单条、超长截断及解码往返；`NoteTemplateMissingError` 消息不含路径；模式判定守卫（变异：在任一处恢复内联写法必须打红）。
- 接口：`test_export_endpoints_acceptance.py` 两个附注端点的替身改为 `export_with_meta`，断言 `mode`、`flatten_formulas` 与提醒头；缺模板返回 503；`test_export_package_fail_closed.py` 替身补 `export_with_meta`，新增提醒文件与 manifest 字段用例；批量导出补提醒文件与失败原因用例。
- 前端：`readExportWarnings` 解码往返（含中文、截断）；`useNoteExport` 有提醒时弹窗、无提醒不弹；交付中心改用共用弹窗后既有用例不回退。
- 回归：HEAD 基线 worktree 对同批测试文件跑失败集合差集，新增红 0。
- 真实项目（只读）：探针直接调 `export_with_meta`，按 4 个入口与交付中心的参数分别产出文档逐项比对；Word COM 只读打开；浏览器用无头脚本走编辑页导出与底稿批量导出。

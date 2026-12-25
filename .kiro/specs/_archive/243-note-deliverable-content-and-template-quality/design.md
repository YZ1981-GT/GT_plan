# 设计：附注交付正文与 Word 模板质量收口

## 1. 现状与裁决

- 生成链：`note_template_soe.json.text_sections` → `classify_template_content()` → `DisclosureNote.text_content`。
- 交付链：`deliverable_text_blocks()` → `_judge()`；现有 `_NOTE_GUIDE_RE` 漏掉「注：企业应 / 注：1.应披露」。
- R1 采用双层修复：源 JSON / 重建脚本根治新数据，交付过滤精确兼容存量。禁止粗清库。
- R2/R3 定点修改两份 SOE DOCX；上市模板仅回归，不做无证据改动。
- 下载端未知异常脱敏；组合包提醒类文本统一补 SHA-256。空串 mode 在请求模型校验前归一为 None。

## 2. 编制指引治理

### 2.1 生成源

逐章处置已坐实文本：八、36、八、42、八、63、八、89、十一、关联方应收应付款项。

- 已有同义 `tables[].guidance` 的段落从 `text_sections` 删除；必要信息并入 guidance。
- 八、89 两段连续说明作为一个 guidance 块迁移。
- 同步修改会重写这些章节的 `backend/scripts/fix/` 正式脚本，或加生成守卫防回潮。

### 2.2 交付过滤

新增窄判据，仅识别编制语气：

- `注：企业应/应当/应披露/应说明…`
- `注：<数字>.应披露…` 及其连续编号说明。
- 净额填列等「应收/应付」业务词不能因 `应` 字误杀。

用已存在的合法「注：期末余额中无…」作阴性对照；交付层只过滤输出，不写库。

## 3. Word 模板修复

### 3.1 数据资源编号

在两份 SOE 模板中定位 `X、数据资源` 段落：

- 去掉字面 `X、`；
- 复制同章相邻标题的 Word 自动编号属性，保持同一 list / level；
- 若块外标题无法可靠接续，则让 `note_template_export_fill` 直接使用已算出的 `number_regions()[region.order]` 写回标题，禁止另起计数。

最终 DOCX 断言可见标题无 X、编号连续、交叉引用已改写。

### 3.2 存货列宽

修改两份 SOE 模板中两张样板表的 `tblGrid` 与对应 `tcW`：

- 先用 Word COM 读取实际渲染宽度，而非只信 XML grid；
- 两表设 fixed layout；7 列表首列 21%、8 列表首列 20%，金额数据原型 7pt（表头与标签保持原字号）；
- 在金额列不折行前提下提高首列有效宽度；
- 真实长行名与大额数字共同验收。

不改 `render_cloned_table()` 的「继承模板列宽」契约。

## 4. 端点与 manifest

- `disclosure_notes.export_word` / `note_export.export_word`：未知异常 `logger.exception`，返回统一中文 500。
- `NoteWordExportRequest`：Pydantic before validator 将空白字符串转 None；非空非法值由 Literal 422。
- `export_package_service`：提醒文本和强制导出警告均计算 SHA-256；分类保持元数据语义，不套金额单位 policy。
- 测试 ZIP 文件名集合与 manifest（排除 manifest 自身）一一对应。

## 5. 验证

- 生成分类、交付过滤正反例与八、89 连续段变异。
- 四模板扫描、两份 SOE 最终 DOCX、Word COM/PDF 页面。
- 重药安徽只读导出，前后可见正文、表格数、金额一致，只减少指引并修版式。
- 两下载端点 500 脱敏 / 503 保真 / 空串 mode；组合包逐文件哈希。

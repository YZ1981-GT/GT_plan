# 设计：附件内容提取管线与 OCR 单一真源收口

## 1. 现状（2026-12-14 排查坐实）

### 1.1 已正确、不动的部分

| 环节 | 事实 |
|---|---|
| 内网端点 | `paddleocrv6`(:10080/ocr) / `paddleocrvl-1.6`(:10080/layout-parsing) 实测 available（~0.8s/~1.4s）；本机进程内引擎未装（可接受，内网兜底即预期） |
| 路由兜底 | `UnifiedOCRService._recognize_routed` 实测：本机失败→兜底内网，`route.deployment=server`；客户数据政策放行（firm_private+strict+client_data_allowed） |
| 知识库链 | `knowledge_ocr_worker` 完整闭环（认领/租约/写回/刷新索引），是本 spec worker 的范式来源 |
| 底稿同步 OCR 通道 | `workpaper_evidence_intake.intake_ocr_upload` + `record_ocr_response`（底稿内上传→当次识别→写回）已在生产使用，保留不动 |
| 文本层提取先例 | `ocr_service_v2._try_extract_pdf_text`（pypdf，<50 字符判扫描件转 OCR）——思路对，但模块整体要收口（见 1.2-E） |

### 1.2 断点与修正

| # | 断点 | 证据 | 处置 |
|---|---|---|---|
| A | 治理链无执行者 | `acquire_lease`/`complete_recognition` 全仓只有测试调；`ocr_jobs` 53 条全 queued（最早 2026-07-16） | 需求 3：新 worker 消费 |
| B | 上传不触发提取 | `upload_attachment_file` 只写 `task_center` 内存 dict（无消费者）；366 附件全 pending、ocr_text 全空 | 需求 1/2：上传后排队进提取管线 |
| C | `wp_document_recognizer` 假 OCR | L271 只把文件名拼 prompt | **入口已退役**（路由 410，`voucher-workflow-linkage-lineage-closure` R9.3）→ 保持退役（需求 6.4） |
| D | `wp_evidence_ocr_service` stub | TODO + 空模板；`WpEvidenceOcrService` 零生产调用方 | 保持退役（需求 6.4） |
| E | `ocr_service_v2` 分叉 | L35 `from paddleocr import`，三处直连 | 需求 6.2：像素路径收口到统一路由，classify/extract 保留 |
| F | 双真源 | `get_paperless_ocr` 两个生产调用方；`ATTACHMENT_PRIMARY_STORAGE='paperless'` | 需求 4：断 OCR 来源角色，默认存储改 local |

**关键修正（用户 2026-12-14 裁定）**：上传后不是「一律 OCR」，而是**按格式分流**——文本型脚本直读、图像型走 OCR。这同时解决了准确性（文本层直读 100% 忠实）与成本（不烧模型额度）。

## 2. 设计决策

### 2.1 决策 1：提取管线 = 一个 worker + 一个分流器

新建 `app/workers/attachment_ocr_worker.py`（名字保留 ocr 因治理队列叫这个；实际职责是「附件内容提取」）：

```
run(stop):
  while not stop:
    drain_governance_jobs()      # ocr_jobs（治理链，状态机不变）
    drain_attachments()          # attachments.ocr_status='pending'（普通上传队列）
    wait(wake | 30s)
```

分流器 `attachment_content_extractor.py`（新模块，纯函数为主，可单测）：

```
extract(path, file_name) -> ExtractionResult(text, method, engine, structured?)
  1. 扩展名 + 内容探测判定类型（不信任扩展名单独判定，PDF 用 pymupdf 实测文字层）
  2. 文本型 → script 直读（docx/xlsx/csv/txt/文本 PDF）
  3. 图像型 / 文字层不足 → UnifiedOCRService.recognize
  4. 混合 PDF（文字层存在但页面大部分无文字）→ 文字层 + 对无文字页 OCR，合并标注
```

**理由**：一个 worker 管两条队列（识别调用相同，避免两套冷却/退避/容量计量）；分流器独立成模块是因为它要被治理链与附件队列共用，且纯函数好测。

### 2.2 决策 2：分流判定表（内容优先，扩展名只做初筛）

| 类型 | 判定 | 提取方式 | 实现 |
|---|---|---|---|
| Word | `.docx` | 脚本直读 | `python-docx`（已装）：段落 + 表格 → 文本/HTML |
| Word 旧版 | `.doc` | 脚本直读 | `LibreOffice --headless --convert-to docx` 后同 .docx（外部依赖，不可用时如实标失败） |
| Excel | `.xlsx`/`.xlsm` | 脚本直读 | `openpyxl`（已装）：逐 sheet → 表格文本（制表符分隔，保留单元格边界） |
| Excel 旧版 | `.xls` | 脚本直读 | `xlrd`（已装）同上 |
| CSV/文本 | `.csv`/`.txt`/`.md`/`.log` | 脚本直读 | 直读（编码探测：utf-8 → gbk 回退） |
| 文本 PDF | `.pdf` 且 pymupdf 提取文字 ≥ 阈值 | 脚本直读 | `pymupdf`（已装，fitz）：`page.get_text()` 逐页拼接 |
| 图像 | `.png/.jpg/.jpeg/.bmp/.tif/.tiff/.webp` | OCR | 统一路由 |
| 扫描 PDF | `.pdf` 且文字层 < 阈值 | OCR | 统一路由 |
| 混合 PDF | 文字层存在但多数页无文字 | 文字层 + 无文字页 OCR | pymupdf 逐页判定，页级合并 |
| 其他 | `.zip` 等 | 不提取 | 标 `unsupported`，附件保持可用 |

**PDF 阈值**（吸收 `ocr_service_v2` 的 50 字符经验并加强）：
- 单页文字 < 20 字符 且 该页渲染后非空白（用 `page.get_images()` 判有无嵌入图）→ 该页按图像页处理
- 全文档文字 ≥ 200 字符且无图像页占比 > 50% → 纯文本 PDF
- 其余 → 按页分流合并

### 2.3 决策 3：内容落同一列 + 来源可追溯

**不加新列**（ponytail：平台已有的先复用）：
- 文本内容 → `attachments.ocr_text`（既有列；底稿填充/字段提取/检索已全部认它）
- 提取方式与引擎 → `attachments.ocr_fields_cache` JSONB 里加保留键 `_extract_meta: {method: script|ocr|hybrid, engine, script_version, extracted_at, pages?}`（该列本就是 JSONB 元数据位，`_` 前缀避免与业务字段撞名）
- 人工确认 → 沿用 `ocr_confirmed_sha256` 机制（两类来源一致：确认后的 sha 匹配即权威，重提取不静默覆盖——worker 写回前检查 sha，已确认且未变则跳过）

**为什么复用 `ocr_text` 而不新增 `extracted_text`**：下游消费方（`ocr-fields`、函证抽取、账务匹配、底稿策略约 30 处）全部读 `ocr_text`；新增列意味着 30 处消费方改造 + 双列一致性守卫，收益为零。列名里的 "ocr" 变成历史包袱，用 `_extract_meta.method` 如实区分即可。

### 2.4 决策 4：底稿↔附件映射用既有链接表

- `attachment_working_paper`（wp_id + association_type + row_ref）就是地址映射，**不建新表**。
- 底稿证据入口已写定位（`build_position` → sheet/cell/voucher_key/contract_key）；普通上传（`POST /attachments/upload` 带 `reference_id/reference_type`）也已有归属。
- 追溯链：底稿 → `attachment_working_paper` → 附件（`GET /projects/{pid}/attachments?reference_id=`、`GET /attachments/{id}/ocr-text` 全文 + 确认）——**既有端点够用，不新建**。
- 反向（附件 → 底稿）：`attachment_working_paper` 按 attachment_id 查 wp_id + row_ref；前端附件详情补展示（任务 7 实测确认是否已有，缺则补一个只读端点或复用既有 detail）。

### 2.5 决策 5：治理链复用冻结状态机

worker 对 `ocr_jobs` 只做编排：`FOR UPDATE SKIP LOCKED` 认领 → `acquire_lease`（既有，含 attempt+1 与租约）→ 取原件字节 → **分流提取**（不再一律 OCR：治理任务也按 2.2 判定）→ 写 `OcrResult`（raw_text/engine/result_hash）→ `complete_recognition` → `awaiting_confirmation`；失败 `fail_job`（中文原因）。状态机、P9/P10/P11 契约、`OCR_TRANSITIONS` 封闭集全部不动。

Service Identity：worker 用固定 `identity_key='attachment_ocr_worker'`（首用自动建），actor XOR 走 service 侧（`ActorContext.for_service`）。

### 2.6 决策 6：Paperless 降级为归档/检索

| 位置 | 改法 |
|---|---|
| `config.py` `ATTACHMENT_PRIMARY_STORAGE` | 默认 `'paperless'` → `'local'`（新附件不再流入 Paperless） |
| `ocr_fields_service` `plan.kind=="remote"` 分支 | 不再调 `get_paperless_ocr`；改为取原件字节（本地路径或从 Paperless 下载）→ 走提取管线 |
| `confirmation_reply_ocr` 本地缺失回退 | 同上：下载原件 → 提取管线，而不是问 Paperless 要 OCR 结果 |
| `get_paperless_ocr` 方法 | 保留（全文检索链在用），但不得再作为**提取内容**来源（守卫钉住调用点） |

### 2.7 决策 7：`ocr_service_v2` 收口

- 删 `_paddle_ocr` 全局与 `from paddleocr import`；`recognize_single` 与 L466/L789 两处直连改走 `UnifiedOCRService`。
- `_try_extract_pdf_text` **上移进提取管线**（2.2 的 PDF 分流取代它），原函数删除或改薄委托。
- `classify_document`/`extract_fields` 保留（纯文本后处理，`ocr_fields_service` 在用）。

## 3. 关键流程

### 3.1 上传 → 提取 → 底稿可用

```
POST /attachments/upload（或 wp_evidence/upload）
  → AttachmentService.upload_attachment_file（落盘 + 建行 ocr_status='pending'）
  → wake_worker("attachment_ocr_worker")            # 进程内事件，无 IO
  → 立即返回（回执带 extraction_queued）

worker drain_attachments():
  认领 pending（或 processing 超 15min 租约过期）
  → 取原件字节（本地 / Paperless 下载）
  → extract() 分流：
      文本型 → script 直读 → text, method='script'
      图像型 → UnifiedOCRService → text, method='ocr'
      混合   → 合并 → method='hybrid'
  → 围栏写回：ocr_text + _extract_meta + ocr_status='completed'
  → 失败：ocr_status='failed'（中文原因），退避重试 ≤3 次
```

### 3.2 治理队列（不变的状态机 + 新执行者）

见 2.5。存量 53 条 queued 会被按 `created_at` 升序消费；附件已删/版本过期的如实 `fail_job`。

## 4. 风险与降级

| 风险 | 处置 |
|---|---|
| `.doc`/`.xls` 依赖 LibreOffice（外部） | 不可用时如实标 failed + 中文提示「需安装 LibreOffice 或转存为 .docx/.xlsx」；不静默 |
| 内网端点不可达（离网/无 VPN） | 统一路由已有冷却 + 逐候选失败列原因；worker 退避重试，不假成功 |
| 大批附件排队 | worker 一次一份（与知识库 worker 同口径），`OCR_SLOT` 容量计量仍在 |
| 已人工确认的文本被重提取覆盖 | 写回前比对 `ocr_confirmed_sha256`：已确认且内容未变 → 跳过（`force` 才覆盖） |
| 混合 PDF 逐页 OCR 慢 | 页级并发上限 2；单文档页数上限 50（超出标 failed 提示拆分） |
| 存量 366 附件突然全部排队 | 认领按 `updated_at` 升序天然限流；worker 一次一份，不会打爆 |

## 5. 验收方式

- 单测：分流器对 9 种文件类型各出正确 method 与文本；失败路径如实失败；守卫对注入分叉打红。
- 变异：把分流判定恒真（全走 OCR）、把写回围栏去掉、把守卫白名单放宽——都要有测试打红。
- 端到端（真库）：上传真实 .docx 与扫描件 PDF 各一 → 分别落 `method=script` / `method=ocr` → `ocr_text` 非空 → 底稿附件列表可见并可打开全文。
- 治理链：提交 OCR 任务 → job 从 queued 走到 awaiting_confirmation；53 条存量消费完有终态。
- 追溯：从底稿列出附件、从附件反查底稿与 row_ref。
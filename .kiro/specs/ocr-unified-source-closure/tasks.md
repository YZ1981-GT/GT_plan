# 实施任务：附件内容提取管线与 OCR 单一真源收口

## Task Dependency Graph

- Wave 1（可并行，文件不重叠）：1（提取管线模块）、5（守卫脚本）
- Wave 2：2（worker 双队列）、3（上传排队挂点）、4（ocr_service_v2 收口）
- Wave 3：6（Paperless 降级）
- Wave 4：7（端到端实测 + 追溯验证）、8（存量处置 + 回归收口）

---

## Wave 1

- [x] 1. 新建 `app/services/attachment_content_extractor.py`：按格式分流的内容提取管线（需求 1、2、6.3）【完成 2026-12-14：20/20 绿（16 单测 + 4 变异全打红）；变异基建两教训——exec 出的模块须先注册 sys.modules（dataclasses 经 `sys.modules[cls.__module__]` 查命名空间）；unsupported/阈值变异被 extract 总兜底或分支形态吞掉，判据改「原实现 vs 变异体双跑对比」】
  - 纯函数为主的模块（可单测，不依赖 DB）：`extract(path, file_name) -> ExtractionResult(text, method, engine, meta)`。
  - 分流判定（design §2.2 表）：扩展名初筛 + **内容探测**（PDF 用 pymupdf 实测文字层，不信扩展名）；9 类：docx/doc/xlsx/xls/csv·txt/文本PDF/图像/扫描PDF/混合PDF/其他。
  - 文本型：python-docx（段落+表格）、openpyxl、xlrd、pymupdf `get_text()`、直读+编码探测（utf-8→gbk）。
  - `.doc`/旧格式依赖 LibreOffice headless 转换；不可用如实标失败（中文提示）。
  - 图像型/扫描 PDF/混合 PDF 的无文字页 → `UnifiedOCRService().recognize`；混合 PDF 页级合并（单文档 ≤50 页，超出如实标失败）。
  - PDF 阈值按 design §2.2（单页 <20 字符且含嵌入图 → 图像页；全文 ≥200 字符且无图像页占比 ≤50% → 纯文本）。
  - 不可提取类型（zip 等）→ `method='unsupported'`，不抛错。
  - 单测：每类一个真实小文件（docx/xlsx 用 openpyxl/python-docx 现造；PDF 文本层用 pymupdf 造；图像 PNG 造）；OCR 用 mock；变异（判定恒真走 OCR / 阈值反向 / 编码回退去掉）打红。
  - _Requirements: 1.1~1.6, 2.2, 6.3_

- [x] 5. 新增 CI 守卫 `backend/scripts/check/check_ocr_single_source.py`（需求 6.1、6.5、4.1）【完成 2026-12-14：strict 扫描 3349 文件基线外 0 违规、4 条基线债务精确豁免（ocr_service_v2 ×2 / ocr_fields_service / confirmation_reply_ocr，任务 4/6 收口后删行）；内建 --selftest 三类违规全报出白名单零误报；pytest 守卫自检 7 例绿 `tests/scripts/test_check_ocr_single_source.py`；已注册 governance-checks.yml job `ocr-single-source`】
  - 扫 `backend/app/**/*.py`：禁 `from paddleocr import` / `import pytesseract` / `PaddleOCR(`；白名单只含 `unified_ocr_service.py`。
  - 禁 `get_paperless_ocr(` 新增调用点（白名单：仅 `attachment_service.py` 定义处 + 测试）。
  - 注册进 `.github/workflows/governance-checks.yml`；自带用例：注入临时违规文件要报出（检查模式跑脚本断言退出码与输出）。
  - _Requirements: 6.1, 6.5, 4.1_

## Wave 2

- [ ] 2. 新建 `app/workers/attachment_ocr_worker.py`：双队列后台 worker（需求 3、2）
  - 照 `knowledge_ocr_worker.py` 范式：`write_heartbeat` / `register_waker` / 30s 轮询 / `wake()` / 一次一份。
  - 治理队列：`FOR UPDATE SKIP LOCKED` 认领 `ocr_jobs.queued` → `OCRGovernanceOrchestrator.acquire_lease` → 取原件（Paperless 存储先下载字节）→ **任务 1 的 extract()**（治理任务同样按格式分流）→ 写 `OcrResult`（raw_text/engine/result_hash）→ `complete_recognition`；失败 `fail_job`（中文原因）。Service Identity `identity_key='attachment_ocr_worker'` 首用自动建。
  - 附件队列：认领 `attachments.ocr_status='pending'`（含 processing 超 15min 租约过期）→ 取原件 → extract() → 围栏写回 `ocr_text` + `ocr_fields_cache._extract_meta`（method/engine/extracted_at）+ `completed`；失败 `failed` + 退避（60/300/900s，≤3 次）。
  - 人工确认保护：写回前比对 `ocr_confirmed_sha256`，已确认且未变 → 跳过（需求 2.4）。
  - 注册 `startup_registry._WORKER_BINDINGS` + `candidate_identity` skip 名单；开关 `ATTACHMENT_OCR_WORKER_ENABLED=True`（config.py）。
  - 单测：治理链认领/成功/失败、附件队列认领/成功/失败/租约过期重认领、确认保护跳过、开关关闭不启动；变异（去 fail_job / 去 SKIP LOCKED / 去确认保护）打红。
  - _Requirements: 2.1~2.4, 3.1~3.4, 4.3_
  - 注：已起草的 `app/services/attachment_ocr_service.py` 按本任务重构——提取调用改走任务 1 的分流器，删除其中重复的 Paperless 下载逻辑（收敛到一处）。

- [ ] 3. 上传后自动排队（需求 1.1、2.1）
  - `AttachmentService.upload_attachment_file` 成功路径：`wake_worker("attachment_ocr_worker")`（经 `core.worker_wakeup`，不 import worker 模块）；回执加 `extraction_queued`。
  - 不可提取类型（任务 1 判定 unsupported）不排队，直接标 `completed`（method=unsupported）避免僵尸 pending。
  - 两个上传入口（`POST /attachments/upload`、`wp_evidence/upload→create_evidence`）都经此挂点，一处改两处生效。
  - 单测：上传回执带 `extraction_queued`；unsupported 类型不排队。
  - _Requirements: 1.1, 1.6, 2.1_

- [ ] 4. `ocr_service_v2` 收口到统一路由（需求 6.2）
  - 删模块级 `_paddle_ocr` 与 `from paddleocr import`；`recognize_single` 与 L466/L789 直连改走 `UnifiedOCRService`。
  - `_try_extract_pdf_text` 删除（职责已被任务 1 的 PDF 分流取代）或改薄委托 extract()。
  - `classify_document` / `extract_fields` 保留不动（纯文本后处理，`ocr_fields_service` 在用）。
  - 既有测试同步改；跑 ocr_fields 相关用例确认不受影响。
  - _Requirements: 6.1, 6.2_

## Wave 3

- [ ] 6. Paperless 降级：解除其提取内容来源角色（需求 4）
  - `config.py`：`ATTACHMENT_PRIMARY_STORAGE` 默认改 `'local'`。
  - `ocr_fields_service` `plan.kind=="remote"` 分支、`confirmation_reply_ocr` 本地缺失回退：改为取原件字节（本地或 Paperless 下载）→ 走提取管线（任务 1/2 的同一入口），不再调 `get_paperless_ocr` 取结果。
  - `get_paperless_ocr` 方法保留（全文检索链用），调用点归零由任务 5 守卫钉住。
  - 单测：paperless 附件提取走管线且 `_extract_meta.method` 可断言；取不到原件如实报错。
  - _Requirements: 4.1~4.3_

## Wave 4

- [ ] 7. 端到端实测 + 追溯验证（需求 5、7.3）
  - 真库上传真实 `.docx` 与扫描件 PDF 各一 → 轮询到 `completed` → `_extract_meta.method` 分别为 `script` / `ocr`，`ocr_text` 非空。
  - 混合 PDF（部分页有文字层部分纯图）→ `method='hybrid'`，文字层与 OCR 内容都在。
  - 底稿证据入口上传 → `attachment_working_paper` 有行（wp_id + row_ref）→ 底稿附件列表可见、`ocr-text` 全文可开。
  - 附件详情反查底稿与 row_ref（前端实测；缺展示则补最小 UI）。
  - 治理链：提交 OCR 任务 → queued → awaiting_confirmation。
  - 浏览器（`http://127.0.0.1:3030`）0 error；未实测项如实标注。
  - _Requirements: 5.1~5.4, 7.3_

- [ ] 8. 存量处置 + 回归收口（需求 7.1、7.2）
  - 备份共享库 53 条 queued job（`backend/backups/ocr_jobs_backup_20261214.json`）；worker 消费后逐条有终态；处置前后计数追加到本文件。
  - 存量 366 个 pending 附件：确认 worker 消费节奏（一次一份），抽样核对 completed 比例与内容非空。
  - 回归：附件/OCR/证据治理相关测试文件失败集合与 HEAD 基线差集为 0；前端 vue-tsc + 相关 vitest 无新增错误。
  - 守卫自检：任务 5 守卫注入分叉能打红。
  - 更新 memory.md（活跃 spec 一行）；提交只挑本 spec 文件（工作区有并发会话脏文件）。
  - _Requirements: 6.5, 7.1, 7.2_
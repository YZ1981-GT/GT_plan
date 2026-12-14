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

- [x] 5. 新增 CI 守卫 `backend/scripts/check/check_ocr_single_source.py`（需求 6.1、6.5、4.1）【完成 2026-12-14：strict 扫描 3349 文件基线外 0 违规、4 条基线债务精确豁免（ocr_service_v2 ×2 / ocr_fields_service / confirmation_reply_ocr，任务 4/6 收口后删行）；内建 --selftest 三类违规全报出白名单零误报；pytest 守卫自检 7 例绿 `tests/scripts/test_check_ocr_single_source.py`；已注册 governance-checks.yml job `ocr-single-source`。2026-12-14 任务 4/6 收口后基线债务已全部清零（BASELINE_DEBT=空集），strict 扫描 3350 文件 0 违规】
  - 扫 `backend/app/**/*.py`：禁 `from paddleocr import` / `import pytesseract` / `PaddleOCR(`；白名单只含 `unified_ocr_service.py`。
  - 禁 `get_paperless_ocr(` 新增调用点（白名单：仅 `attachment_service.py` 定义处 + 测试）。
  - 注册进 `.github/workflows/governance-checks.yml`；自带用例：注入临时违规文件要报出（检查模式跑脚本断言退出码与输出）。
  - _Requirements: 6.1, 6.5, 4.1_

## Wave 2

- [x] 2. 新建 `app/workers/attachment_ocr_worker.py`：双队列后台 worker（需求 3、2）【完成 2026-12-14：worker 476 行（治理队列 FOR UPDATE SKIP LOCKED + acquire_lease/complete_recognition/fail_job、附件队列 15min 租约重认领 + 60/300/900s 退避 ≤3 次、人工确认保护、unsupported 直标 completed 防僵尸）；startup_registry/candidate_identity/ATTACHMENT_OCR_WORKER_ENABLED 三处注册齐；test_attachment_ocr_worker.py 11/11 绿（SQLite 内存库真 ORM）；变异 3/3 打红（去 fail_job / 去确认保护 / 去退避，`tmp_ocr_task1/mutate_task2_worker.py`）；注记的 `attachment_ocr_service.py` 草稿已不存在、无需重构；SKIP LOCKED 仅 PG 分支、SQLite 自然跳过（任务 8 真库回归覆盖）】
  - 照 `knowledge_ocr_worker.py` 范式：`write_heartbeat` / `register_waker` / 30s 轮询 / `wake()` / 一次一份。
  - 治理队列：`FOR UPDATE SKIP LOCKED` 认领 `ocr_jobs.queued` → `OCRGovernanceOrchestrator.acquire_lease` → 取原件（Paperless 存储先下载字节）→ **任务 1 的 extract()**（治理任务同样按格式分流）→ 写 `OcrResult`（raw_text/engine/result_hash）→ `complete_recognition`；失败 `fail_job`（中文原因）。Service Identity `identity_key='attachment_ocr_worker'` 首用自动建。
  - 附件队列：认领 `attachments.ocr_status='pending'`（含 processing 超 15min 租约过期）→ 取原件 → extract() → 围栏写回 `ocr_text` + `ocr_fields_cache._extract_meta`（method/engine/extracted_at）+ `completed`；失败 `failed` + 退避（60/300/900s，≤3 次）。
  - 人工确认保护：写回前比对 `ocr_confirmed_sha256`，已确认且未变 → 跳过（需求 2.4）。
  - 注册 `startup_registry._WORKER_BINDINGS` + `candidate_identity` skip 名单；开关 `ATTACHMENT_OCR_WORKER_ENABLED=True`（config.py）。
  - 单测：治理链认领/成功/失败、附件队列认领/成功/失败/租约过期重认领、确认保护跳过、开关关闭不启动；变异（去 fail_job / 去 SKIP LOCKED / 去确认保护）打红。
  - _Requirements: 2.1~2.4, 3.1~3.4, 4.3_
  - 注：已起草的 `app/services/attachment_ocr_service.py` 按本任务重构——提取调用改走任务 1 的分流器，删除其中重复的 Paperless 下载逻辑（收敛到一处）。

- [x] 3. 上传后自动排队（需求 1.1、2.1）【完成 2026-12-14：`upload_attachment_file` 成功路径按任务 1 判定分流——unsupported 不排队直接标 completed（防僵尸 pending），其余经 `core.worker_wakeup.wake_worker`（不 import worker 模块）+ 回执 `extraction_queued`；两个上传入口（attachments.py / workpaper_evidence_intake.py→create_evidence）都经此挂点一处改两处生效；test_attachment_upload_extraction_hook.py 4/4 绿（extractable/text/image 唤醒 + unsupported 不排队）】
  - `AttachmentService.upload_attachment_file` 成功路径：`wake_worker("attachment_ocr_worker")`（经 `core.worker_wakeup`，不 import worker 模块）；回执加 `extraction_queued`。
  - 不可提取类型（任务 1 判定 unsupported）不排队，直接标 `completed`（method=unsupported）避免僵尸 pending。
  - 两个上传入口（`POST /attachments/upload`、`wp_evidence/upload→create_evidence`）都经此挂点，一处改两处生效。
  - 单测：上传回执带 `extraction_queued`；unsupported 类型不排队。
  - _Requirements: 1.1, 1.6, 2.1_

- [x] 4. `ocr_service_v2` 收口到统一路由（需求 6.2）【完成 2026-12-14：删模块级 `_paddle_ocr`/`_get_ocr_engine`/`_try_extract_pdf_text`/`_ocr_executor` 与 `from paddleocr import`；`recognize_single` 改走任务 1 提取管线（ocr_call 接缝注入 `UnifiedOCRService.recognize`，PDF 文本层 script 直读不触发 OCR），`_batch_recognize_sync` 直接 await 统一路由，`process_image_bytes`/`process_pdf_bytes` 字节落临时文件走管线（pdf2image 每页渲染路径删除，PDF 分流由管线接管）；OCR 空结果语义改如实失败（success=False+中文原因）；`classify_document`/`extract_fields` 未动；test_ocr_service.py 25/25 绿（新增 PDF 文本层用例）、守卫 strict 基线外 0 违规且 ocr_service_v2 两条基线债务已删、回归 88 passed；行数 728→774 已更新 service_lines baseline】
  - 删模块级 `_paddle_ocr` 与 `from paddleocr import`；`recognize_single` 与 L466/L789 直连改走 `UnifiedOCRService`。
  - `_try_extract_pdf_text` 删除（职责已被任务 1 的 PDF 分流取代）或改薄委托 extract()。
  - `classify_document` / `extract_fields` 保留不动（纯文本后处理，`ocr_fields_service` 在用）。
  - 既有测试同步改；跑 ocr_fields 相关用例确认不受影响。
  - _Requirements: 6.1, 6.2_

## Wave 3

- [x] 6. Paperless 降级：解除其提取内容来源角色（需求 4）【完成 2026-12-14：`ATTACHMENT_PRIMARY_STORAGE` 默认改 `local`（config.py + .env.example；本机 .env 显式 paperless 运行行为不变）；`ocr_fields_service` remote 分支与 `confirmation_reply_ocr` paperless 回退均改「下载原件字节 → 提取管线」，不再调 `get_paperless_ocr`（`get_paperless_ocr` 方法保留给全文检索链）；新增共享入口 `services/attachment_ocr_source.py`（service 层复用 worker 的 fetch_original_bytes/extract，抽桩认一处语义）；守卫 BASELINE_DEBT 清零（strict 3350 文件 0 违规）；单测 test_ocr_fields_paperless_branch.py 3 例 + test_reply_ocr_first.py paperless 用例改钉管线新行为（7/7）；变异 3/3 打红（去如实报错 ×2 / 去 _extract_meta.method，`tmp_ocr_task1/mutate_task6.py`）；回归 attachment 相关 11 文件 171 passed，attachment_evidence_intake/platform_closure/security_baseline 批次的 3 failed + 6 errors 经 stash 归因全为既有红（V211 迁移文件早已被并号改名为 V256、wp_attachment_view 断言缺 contract_key 键、PG 隔离库名），与本轮改动差集 ∅】
  - `config.py`：`ATTACHMENT_PRIMARY_STORAGE` 默认改 `'local'`。
  - `ocr_fields_service` `plan.kind=="remote"` 分支、`confirmation_reply_ocr` 本地缺失回退：改为取原件字节（本地或 Paperless 下载）→ 走提取管线（任务 1/2 的同一入口），不再调 `get_paperless_ocr` 取结果。
  - `get_paperless_ocr` 方法保留（全文检索链用），调用点归零由任务 5 守卫钉住。
  - 单测：paperless 附件提取走管线且 `_extract_meta.method` 可断言；取不到原件如实报错。
  - _Requirements: 4.1~4.3_

## Wave 4

- [x] 7. 端到端实测 + 追溯验证（需求 5、7.3）【完成 2026-12-14：①docx/扫描件/混合 PDF 三件上传→worker 消费全 completed，共享库 `_extract_meta` 实查 method=script(python-docx)/ocr(pymupdf+unified-ocr)/hybrid，ocr_text 非空且中文识别正确（含金额 15451792.21）②证据入口：行级上传（sheet=审定表 cell=E10）→ evidence_links 有行；整稿上传 → attachment_working_paper 有行（ADR-AEI-02 双路径各写各表）；底稿附件列表 2 件可见、ocr-text 全文端点 200 ③附件反查底稿：GET /api/process-record/attachments/{id}/workpapers 对行级/整稿附件都返回 D1-1 ④治理链：POST evidence/ocr/jobs 201 queued → worker transitions queued→running→awaiting_confirmation（actor_type=service）⑤浏览器 127.0.0.1:3030 附件管理页 OCR 确认弹窗全文可见。**实测暴露 2 个真实缺陷已修**：(a) 附件管理页「关联底稿 chip」恒不显示——列表 API 只回 wp_code=null+linked_wp_count，前端 row.wp_code/row.wp_id 从无来源 ⇒ `attachment_wp_view.py` 新增 `linked_wp_codes`（复用 linked_wp_id_sets + JOIN WpIndex，多底稿按编码排序取第一张）并在 `annotate_linked_wp_count` 每行补 wp_code+wp_id；wave1~7 夹具 _CORE_TABLES 同步补 WorkingPaper/WpIndex 表 (b) 治理 OCR 提交对无 attachment_versions 的普通附件 500（FK violation 未翻译）⇒ `ocr_governance.py` submit_ocr_job 加 `_version_exists` 预检，缺失抛 METADATA_INCOMPLETE(422) 中文可行动提示。回归：evidence_governance 200 passed；attachment 批次 345 passed，1 failed+4 errors 经 stash 归因为基线既有红（contract_key 键缺失 / PG 专属），差集 ∅。观察项（未修）：治理提交要求 attachment_versions 有行而普通上传在 M1 相位不投影 ⇒ 治理链只接受证据治理入口上传的附件，预检报错已如实提示。测试附件 8 件已全部软删清理（e2e_ 前缀）。脚本与状态存 `tmp_ocr_task7/`】
  - 真库上传真实 `.docx` 与扫描件 PDF 各一 → 轮询到 `completed` → `_extract_meta.method` 分别为 `script` / `ocr`，`ocr_text` 非空。
  - 混合 PDF（部分页有文字层部分纯图）→ `method='hybrid'`，文字层与 OCR 内容都在。
  - 底稿证据入口上传 → `attachment_working_paper` 有行（wp_id + row_ref）→ 底稿附件列表可见、`ocr-text` 全文可开。
  - 附件详情反查底稿与 row_ref（前端实测；缺展示则补最小 UI）。
  - 治理链：提交 OCR 任务 → queued → awaiting_confirmation。
  - 浏览器（`http://127.0.0.1:3030`）0 error；未实测项如实标注。
  - _Requirements: 5.1~5.4, 7.3_

- [x] 8. 存量处置 + 回归收口（需求 7.1、7.2）【完成 2026-12-14（收尾推送 2b9289081 / v1.0.535 已推 dev1.0）：①备份已做 `backend/backups/ocr_jobs_backup_20261214.json`（53 条全量+列清单+状态计数；注意实际列名是 `state` 非 `status`）②**存量消费已被并发会话完成并有共享库实证**：`service_identities('attachment_ocr_worker')` 10:51:27 首用自动建、ocr_job_transitions 53×3（queued→running→awaiting_confirmation，actor_type=service）、ocr_results 53/53 有文本（engine=text-reader，result_hash 齐全）；附件队列 366 条存量已消费完（pending=0；completed 327=script 209+unsupported 118+pymupdf 1，208 条有 ocr_text；failed 39 为 UAT 垃圾件——69 字节占位 PDF 无文字层无嵌入图 22 条 + MZ 头假 PDF 17 条，attempts=3 如实终态，非 worker 缺陷）③处置前后计数已追加到本节末尾「存量处置计数」④回归差集 ∅ 已做（stash 归因，见任务 6 备注）⑤守卫自检已做（任务 5 备注 + 本会话 strict/selftest 复跑绿）。**已收尾（2026-12-14 晚）**：memory.md 已更新；提交推送已完成——分离头 worktree `tmp_ocr_review/push_wt` 挑 9 个文件提交 2b9289081 / 标签 v1.0.535 推 dev1.0，推后主工作区 update-ref 前移、worktree 已删。🔴 本次顺带发现 worker / attachment_ocr_source / 两个测试文件此前**一直 untracked**（任务 1/2/6 产物从未入库，远端缺整个 worker），已一并补入。**2026-12-14 补**：任务 7 已完成并修复其实测暴露的 2 个缺陷（关联底稿 chip 数据打通 / 治理提交 FK 500→422），测试附件已清理，见任务 7 备注】
  - 备份共享库 53 条 queued job（`backend/backups/ocr_jobs_backup_20261214.json`）；worker 消费后逐条有终态；处置前后计数追加到本文件。
  - 存量 366 个 pending 附件：确认 worker 消费节奏（一次一份），抽样核对 completed 比例与内容非空。
  - 回归：附件/OCR/证据治理相关测试文件失败集合与 HEAD 基线差集为 0；前端 vue-tsc + 相关 vitest 无新增错误。
  - 守卫自检：任务 5 守卫注入分叉能打红。
  - 更新 memory.md（活跃 spec 一行）；提交只挑本 spec 文件（工作区有并发会话脏文件）。
  - _Requirements: 6.5, 7.1, 7.2_

### 存量处置计数（2026-12-14，处置前 → 处置后）

| 项 | 处置前（memory 记载 / 早期快照） | 处置后（2026-12-14 实查共享库） |
|---|---|---|
| ocr_jobs queued | 53 条全 queued（最早 2026-07-16，零消费） | queued=0；53 条 awaiting_confirmation（worker 10:51 消费，transitions 53×3、results 53/53 有文本） |
| attachments pending | 366 条全 pending（ocr_text 全空） | pending=0；completed 327（208 有 ocr_text + 118 unsupported + 1 pymupdf）/ failed 39（UAT 垃圾件如实终态） |
| 备份 | — | `backend/backups/ocr_jobs_backup_20261214.json`（62,970 bytes，含全行+列清单） |
## Wave 5（复盘评审后的修复轮，2026-12-14）

- [x] 9. 复盘评审 P1/P2 缺陷修复（评审报告 `tmp_ocr_review/REVIEW.md`）【完成 2026-12-14：任务 1~8 落地代码的系统性 code review 发现 7 项 P1 + 6 项 P2，本轮修完全部 P1 与两项低成本 P2；变异自检 7/7 全杀（`tmp_ocr_review/mutate_check.py`，基线全绿 → 逐条改回旧行为均打红 → 还原校验通过）】
  - **C-1 附件队列租约 token 围栏**：`AttachmentClaim` 加 `lease_token`（认领时写入 `_extract_meta.lease_token`），`process_attachment_claim` / `_fail_attachment` 写回前经 `_lease_matches` 比对——stale 重认领（租约过期被他人接管）后旧 claim 的写回作废，不再互踩 attempts / 退避。存量无 token 的 processing 行按「缺失即匹配」放行，避免上线瞬间判死在途附件。
  - **C-4 / A-3 / R-2 `ocr_fields_service` 提取字段路径**：blob / local / remote 三条取件路径统一取字节走 `extract_original`（docx/xlsx/text 不再被当图片喂 OCR）；`_extract_meta` 用 `extracted.method` / `engine` 不再硬编码 `"ocr"`；加人工确认保护。
  - **C-7 重试语义**：`ExtractionResult` 加 `retryable`（默认 True）；「OCR 正常返回但无文字」（空白图 / 纯 logo / 无文字层且无图的 PDF / 混合 PDF 全空）标 `retryable=False`，`_fail_attachment` 对不可重试直接终态 failed，不再白烧 3 次额度；引擎真异常仍可重试。
  - **C-5** 删 `classify()` PDF 分支的死 try/except（try 块内无可抛语句，注释名不副实）。
  - **R-6** `_ocr_pdf_image_pages` 的 `asyncio.gather` 加 `return_exceptions=True`：单页失败保留其他页结果并 warning，全败才上抛（原先一页异常整份作废）。
  - **测试补齐**（原报告点名的两个缺口）：worker 5 例（token 写入 / 双 claim 写回围栏 / 失败回写围栏 / 存量无 token 兼容）、extractor 6 例（四类「真无文字」不可重试 + 引擎异常可重试 + 成功结果默认值）、ocr_fields 本地分支 3 例（method 如实 / 确认稿不被覆盖 / 未确认正常写入）。
  - **两个方法论教训**（都是本轮实测抓出来的，不是事后追认）：
    1. **变异脚本传纯 env 字典会毁掉整个对照结论**——首版 `env=ENV` 丢掉 `SYSTEMROOT`，子进程 `import _overlapped` 直接 WinError 10106，基线 7 条全「红」、于是「变异全部 KILLED」看似完美实则毫无意义。改为继承 `os.environ` 后基线全绿，才暴露出下面这条真存活。
    2. **「已确认且文本相同才跳过」是空转保护**——首版 C-4 写成 `is_confirmed(att) and att.ocr_text == ocr_text` 才跳过，而同值写入本就不改变任何东西；真正丢数据的场景恰是「重提取出**不同**文本时覆盖人工确认稿」。变异（把保护改回 `if False`）存活才暴露此点。已改为「`is_confirmed` 且有正文 ⇒ 正文与字段一律以确认稿为准」，测试同步改成会真丢数据的形态。
    3. worker 测试还抓出我自己引入的缺陷：终态 `meta.pop("lease_token")` 会让「无 token」退化成「按调用方令牌放行」，旧 claim 反而能覆盖已完成的行 ⇒ 去掉 pop 并在代码注释钉住原因。
  - **回归**：直接相关 6 文件 + attachment_security_baseline 353 passed；广域 9 文件（evidence_governance / attachment_confirmation_loop / attachment_evidence_intake / ocr_* 系列）502 passed / 10 failed / 13 errors——23 条红全部为基线既有红（`V211__attachment_ocr_confirmation.sql` 文件不存在·该号已被 `V211__account_field_completion.sql` 占用、citation/wave9 的 PG 列漂移与 PG 鉴权），逐个核实**均不 import 本轮改动的三个模块**，与本轮改动差集 ∅。
  - **未修（报告里的 P2，判断为不做或另立）**：A-2 提取实现住 worker 模块（service→workers 方向别扭，纯搬移无逻辑变）、G-2 守卫不拦 importlib 动态 import 与 getattr 绕过、R-1 开关关闭的运维语义未成文、R-5 治理 lease 无续租（租约显示过期但无实害）、P-2 OCR 跨进程容量上限（**未核实**，需读 unified_ocr_service 的 slot/冷却实现）。
  - `_Requirements: 2.3, 2.4, 7.2_`
- [x] 10. 复盘评审剩余 P2 处置 + 任务 12 实测收口（评审报告 `tmp_ocr_review/REVIEW.md` 的「未修」清单）【完成 2026-12-14：任务 9 遗留的 A-2/G-2/R-1/R-5/P-2 五项逐条处置——两项实修（R-1/R-5/C-6）、一项扩守卫（G-2）、两项核实后判定不做（P-2/A-2）；变异自检 3/3 全杀（`tmp_ocr_review/mutate_round2.py`）；端到端实测四件附件全部 completed 且 `_extract_meta` 落库正确（含 lease_token），测试附件已软删清理】
  - **R-1（实修·注释）**：`config.py` 的 `ATTACHMENT_OCR_WORKER_ENABLED` 补运维语义注释——关闭 ⇒ `run()` 提前 return ⇒ 不写 heartbeat ⇒ `EventCascadeHealthService` 判该 worker miss，等于免费的「worker 没在跑」告警。把这条隐式运维语义成文，避免后人误以为关闭是静默的。
  - **C-6（实修·注释）**：`_detect_pdf_profile` 的 `elif not image_pages` 分支补注释——「无嵌入图的 PDF 一律按文本处理」是**有意**设计（不逐页判阈值），理由：没有嵌入图就没有可 OCR 的内容，逐页分流只会把「全文 50 字符 + 无图」这类短文本判成 scan 去白烧一次 OCR 调用。防止后人按 design §2.2 字面「修复」。
  - **R-5（实修·行为）**：治理队列租约按单文档页数上限的最坏提取耗时给足——新增 `GOVERNANCE_LEASE_MINUTES=50` 与 `_governance_lease_duration()`（按 `PDF_MAX_PAGES=50` / `PDF_OCR_CONCURRENCY=2` 算最坏 25 批，取 max(常量下限, 批次数)），`process_governance_job` 的 `acquire_lease` 传该租约。原默认 10 分钟对 50 页扫描件偏紧（租约显示过期虽不致双认领——`_claim_queued_job` 只认 queued——但会让运维看到假过期）。验证 lease=0:50:00。
  - **G-2（实修·守卫扩展）**：`check_ocr_single_source.py` 补两条绕过检测——① `_is_dynamic_paddle_import`：`importlib.import_module("paddleocr")` / `__import__("pytesseract")` 等动态加载（看字符串字面量实参，f-string/变量拼接属已知残余绕过面）报 `DYNAMIC_OCR_IMPORT`；② `getattr(svc, "get_paperless_ocr")` 取方法名同样命中 `PAPERLESS_OCR_CALL`。docstring 同步更新；selftest 扩到五类违规 + 合法对照（`importlib.import_module("json")` 不报、白名单文件内动态加载不报）。新增 4 例 pytest（动态 import 命中/白名单豁免/getattr 绕过/getattr 别的方法不误报），守卫自检 11 passed。
  - **P-2（核实·不做）**：读 `capacity_slots.py` 确认 `OCR_SLOT` 是 `bounded=False`、无 semaphore 准入上限、进程-local 无跨进程协调 ⇒ 多进程 OCR 并发 = 进程数 × 页级并发 2，平台确无全局上限。**但这是既有设计**（模块文档明写「平台从未给 OCR 设过并发上限」），非本 spec 引入；补限流会改 `bounded=False` 声明 + 触发守卫要求同步改，属 `platform-heavy-jobs-and-capacity-closure` 容量治理域，不在 OCR 收口 spec 顺手做。如实记录，不改代码。
  - **A-2（评估·不做）**：三个取件/提取函数（`fetch_original_bytes`/`_write_temp`/`extract_attachment`）自包含、只依赖 stdlib+extractor+config，下沉到伴生模块成本确实低、方向更正。但这是纯搬移无逻辑变、评审自评「无实际问题」「行数不减」「非紧急 P2 亦可」，搬移会扩大 diff+回归面而收益仅「依赖方向好看」。按 YAGNI + ponytail「方案懒 / 删优于加 / 保持现有分层」决定不做；当前 `attachment_ocr_source.py` 注释已解释 service→workers 方向是刻意隔离启动依赖。
  - **测试补齐**：worker 新增 1 例 `test_governance_lease_covers_worst_case_pdf`（钉住 R-5「租约 ≥ 页数上限最坏批次」判据，防有人改回固定 10 分钟）。
  - **变异自检**（`tmp_ocr_review/mutate_round2.py`，继承 os.environ 避免 SYSTEMROOT 丢失假红）：G-2 去动态 import 分支 / G-2 getattr 判据失效 / R-5 租约退回固定 10 分钟——3/3 全杀，基线全绿、还原校验通过。
  - **任务 12 端到端实测**（复用 `tmp_ocr_task7/e2e_upload.py`，真实链路 9980+3030）：上传 docx / 扫描 PDF / 混合 PDF / 证据入口 docx 四件 → worker 消费全部 `completed`；共享库 `_extract_meta` 实查 method/engine 全对（docx→script/python-docx、扫描→ocr/pymupdf+unified-ocr、混合→hybrid/pymupdf+unified-ocr），attempts=1 一次成功，**每行都带 lease_token**（任务 9 的 C-1 围栏在真实链路生效）；OCR 文本非空且金额识别正确（15,451,792.21 / 坏账准备 772589.61）。本轮 R-5 只改治理队列租约、不动附件队列，实测确认附件队列无回归。四件测试附件已软删清理（证据附件先解除证据链接再删）。
  - **回归**：本 spec 全部相关 6 文件 + 守卫自检 **84 passed**（含新 R-5 测试）；守卫 strict 扫描 3352 文件 0 违规。
  - `_Requirements: 6.1, 6.5, 2.4_`
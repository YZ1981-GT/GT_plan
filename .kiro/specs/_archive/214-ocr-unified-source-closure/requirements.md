# 需求：附件内容提取管线与 OCR 单一真源收口

## 背景

2026-12-14 排查确认：致同内网 `paddleocrv6` / `paddleocrvl-1.6` 端点可用、`UnifiedOCRService` 路由正常；但平台存在断链，且「上传即 OCR」的朴素方案对文本型附件（Word/Excel/有文字层的 PDF）不准确也不经济。

用户裁定（2026-12-14）：上传后**按格式分流**——
- **文本型**（Word / Excel / 带文字层的 PDF）→ 脚本直读提取内容（准确、毫秒级、不耗模型额度）
- **图像型**（图片 / 扫描件 PDF / 复杂版式）→ 走统一 OCR 路由（内网 paddleocr）
- 两条路产出的内容**落同一处**供底稿填充；附件与底稿之间建立**地址映射**，从底稿可索引追溯回附件

## 需求

### 需求 1：按格式分流的内容提取

1.1 THE 附件上传成功后 SHALL 进入后台提取管线，SHALL NOT 在上传请求内做提取（多页文件会超时）。
1.2 WHEN 附件是文本型（.docx / .doc / .xlsx / .xls / .csv / .txt / 带文字层的 PDF），THE 管线 SHALL 用本地脚本直读提取文本与表格，SHALL NOT 调用 OCR。
1.3 WHEN 附件是图像型（.png/.jpg/.jpeg/.bmp/.tif/.tiff/.webp）或 PDF 无可用文字层，THE 管线 SHALL 调用统一 OCR 路由（`UnifiedOCRService.recognize`）。
1.4 WHEN 文档同时有文字层与图像页（复杂 PDF），THE 管线 SHALL 先直读文字层；文字层过短或明显缺页时 SHALL 对该部分走 OCR 兜底（判定阈值见 design）。
1.5 THE 分流判定 SHALL 只依赖文件内容与扩展名，SHALL NOT 依赖用户手工指定。
1.6 不可提取的类型（.zip/.rar 等）SHALL 如实标记为「不支持提取」，保持附件可用，不报错阻断上传。

### 需求 2：提取内容落库并可被底稿消费

2.1 THE 提取结果 SHALL 写入附件的统一内容列（与既有 `ocr_text` 同列，另记提取方式与时间），使底稿填充、字段提取、检索都只认这一处。
2.2 THE 提取记录 SHALL 携带来源标识（`script` 直读 / `ocr` 识别 / 两者合并）与实际使用的引擎或脚本名，供追溯与对账。
2.3 WHEN 提取失败，THE 管线 SHALL 如实标记失败与中文原因，SHALL NOT 写入空文本假成功。
2.4 THE 已有人工确认机制（`ocr_confirmed_*`）SHALL 对两类来源一致生效：人工确认后文本即权威，重提取不得静默覆盖。

### 需求 3：证据治理 OCR 任务链有执行者

3.1 THE 平台 SHALL 存在后台 worker 消费 `ocr_jobs` 中 `state='queued'` 的任务；图像型走统一路由，文本型同样按需求 1 分流（治理链的解析配置可指定，默认按文件类型自动）。
3.2 THE worker SHALL 复用 `OCRGovernanceOrchestrator` 的封闭状态机与租约/attempt 围栏，SHALL NOT 复制状态迁移逻辑。
3.3 识别成功 SHALL 写 `OcrResult`（含 raw_text/engine/config 版本）并推进到 `awaiting_confirmation`；失败 SHALL `fail_job` 记录中文原因。
3.4 worker SHALL 注册到 `startup_registry`、受独立开关控制（默认开启）、多进程安全（`FOR UPDATE SKIP LOCKED` 认领）。

### 需求 4：内容来源单一真源

4.1 附件的提取内容 SHALL 只由本管线产出（脚本直读或统一 OCR 路由），SHALL NOT 从 Paperless-ngx 读取其 OCR 结果充当识别文本。
4.2 Paperless-ngx SHALL 只保留归档与全文检索职责；默认存储 SHALL 改为本地（`ATTACHMENT_PRIMARY_STORAGE='local'`）。
4.3 历史 `storage_type='paperless'` 的附件需要提取时 SHALL 取回原件字节后走本管线。

### 需求 5：底稿 ↔ 附件地址映射与追溯

5.1 附件与底稿的关联 SHALL 落在既有链接结构（`attachment_working_paper`：wp_id + association_type + row_ref）上，SHALL NOT 新建平行映射表。
5.2 经底稿证据入口（`wp_evidence/upload` 等）上传的附件 SHALL 自动带定位（表页/单元格/凭证键/合同键，`build_position` 既有机制）。
5.3 从底稿 SHALL 能列出其全部附件及各自的提取状态与内容预览（附件列表 + `ocr-text` 全文 + 确认弹窗既有端点即可满足，SHALL NOT 新建端点，除非实测缺口）。
5.4 从附件 SHALL 能反查其关联的底稿与行级位置（`attachment_working_paper` 反查，前端附件详情展示）。

### 需求 6：识别实现不得分叉、不得造假

6.1 所有像素级 OCR SHALL 经 `UnifiedOCRService`；生产代码 SHALL NOT 直接实例化 PaddleOCR / Tesseract（`unified_ocr_service.py` 为本机引擎链唯一归属地）。
6.2 `ocr_service_v2` 的像素识别路径 SHALL 收敛到统一路由；其纯文本后处理（`classify_document`/`extract_fields`）SHALL 保留。
6.3 任何「提取」SHALL 以真实文件内容为输入；SHALL NOT 只把文件名喂给大模型并标为已识别。
6.4 已退役入口（`wp_document_recognize` 410、`wp_evidence_ocr_service` stub）SHALL 保持退役，SHALL NOT 借本 spec 接活。
6.5 仓库 SHALL 有 CI 守卫钉住 6.1 与 4.1（模式 + 白名单，可持续拦截新分叉）。

### 需求 7：诚实验收

7.1 每项修复 SHALL 有测试：正常路径产出真实内容、失败路径如实失败、守卫可被变异打红。
7.2 存量僵尸数据（共享库 53 条 `queued` job）SHALL 被新 worker 消费或明确处置，处置前备份。
7.3 依赖真实端点/真实文件的验收 SHALL 标明「已实测 / 未实测」。

## 范围外

- 不重建已退役端点与 `wp_evidence_ocr_service` 的凭证结构化提取。
- 不改 Paperless-ngx 部署；不引入本机 PaddleOCR/Tesseract 安装。
- 不动知识库后台 OCR（`knowledge_ocr_worker`，已是正确范式）。
- 不做「上传时同步提取」（保持异步，上传请求只落盘 + 排队）。
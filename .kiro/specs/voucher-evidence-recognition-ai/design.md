# 设计：凭证附件识别、核对建议与 AI 记录

需求见 `requirements.md`。前置 spec：`voucher-sampling-subject-rules`。

## 1. 决策

| 编号 | 决策 | 理由 |
|---|---|---|
| ADR-1 | 识别、单笔检查记录、表级小结登记为三个 AI 任务：`voucher.evidence_extract`（输出结构化字段）、`voucher.check_note`（草稿）、`voucher.sample_summary`（草稿）；都只允许本机 / 事务所内网信任区，经 `ai_task_executor.invoke_ai_task` 调用 | 走平台统一的脱敏、信任区、调用记录与失败语义；未登记任务 fail-closed |
| ADR-2 | 单据字段结构从 `routers/wp_render_strategies/_confirmation_alt_doc_ocr.DOCUMENT_SCHEMAS` 抽到 `services/voucher_doc_schemas.py`，函证替代程序与台账共用 | 已有一份更全的定义，不另写；放在 services 层两处都能引用 |
| ADR-3 | 识别结果按来源分区：`ocr_fields_cache.by_source.{sampling_ledger, alt_doc, workpaper_ocr}`，顶层旧字段只读兼容；写入只替换自己那个分区；`Recognized.from_fields` 依次读本来源分区、其他来源分区、旧顶层 | 现在整块覆盖互相冲掉；分区后可互相复用 |
| ADR-4 | 先识别后匹配：文件名匹配不上的文件，先跑一次识别（不挂载），用凭证号 + 日期 + 金额在台账凭证里找候选，结果与文件名匹配合并后给人确认，确认后才挂载 | 不挂载就识别需要先暂存文件：放到附件暂存区（带过期清理），确认后转正式附件，避免孤儿资产块 |
| ADR-5 | 图像模型兜底：OCR 文字少于 50 字或识别不出任何金额时，把页面图片交给支持图片的模型；模型路由不支持图片时跳过兜底并在结果里说明 | 本地 qwen4 已开图像输入；全仓目前没有任何发图片给模型的代码，先做成可关的兜底 |
| ADR-6 | 核对项建议放行元数据 `_gt.ai`（`{key: {v: yes/no/unknown, why, at}}`），采纳记录 `_gt.ai_adopt`（`{key: {by, at, opened}}`）；前端 `metaOf` 白名单同步加键 | 不新增表；行元数据页面保存时会透传（前置 spec 已扩白名单机制） |
| ADR-7 | 核对项判据映射写在 `backend/data/voucher_check_criteria.json`：按行样式登记「核对列字段 → 判据代码」，判据代码在 `services/voucher_check_criteria.py` 里实现为纯函数 | 各表核对列名不同（`check1OriginalComplete` / `approvalOk` / `checkAuthorized` …），用数据映射，不在判据里写死字段名 |
| ADR-8 | 草稿写入用前缀「【AI 草稿】」，人确认后去前缀；校验器要求草稿里的金额、笔数都能在样本与账面里找到，找不到不写入 | 与平台「AI 内容回写必经确认」一致；防止编造数字 |
| ADR-9 | 批量识别是平台耐久任务 `voucher_evidence_recognize`，并发 2~4（按模型路由能力取），逐张提交，单张失败不影响其他 | 照 `voucher_sampling_jobs` 的写法；执行器需在 `workers/platform_job_worker.py` 的导入清单里登记 |

## 2. 模块

| 模块 | 新 / 改 | 内容 |
|---|---|---|
| `services/voucher_doc_schemas.py` | 新 | 单据类型与字段结构（从函证替代程序抽出） |
| `services/voucher_evidence_extract.py` | 新 | 识别：文本 / OCR / 图像兜底、调 AI 任务、按来源分区写缓存 |
| `services/voucher_check_criteria.py` + `data/voucher_check_criteria.json` | 新 | 判据纯函数与按行样式的映射；生成 `_gt.ai` |
| `services/voucher_evidence_jobs.py` | 新 | 批量识别耐久任务 |
| `services/voucher_evidence_drafts.py` | 新 | 单笔检查记录、表级小结草稿与事实校验 |
| `services/voucher_sampling_ledger_match.py` / `_evidence.py` | 改 | 读写分区缓存；先识别后匹配；按页拆分 |
| `services/attachment_ocr_writeback.py` | 改 | 写入改为按来源分区合并 |
| `services/ai_task_registry.py` + 提示词 | 改 | 登记三个任务 |
| `services/ai_chat/host_context.py` | 改 | 新增「凭证」宿主 |
| `routers/voucher_sampling_ledger.py` | 改 | 暂存识别、确认挂载、zip 上传、批量识别任务、采纳端点 |
| 前端台账弹窗与上传表 | 改 | 候选建议、按页拆分确认、任务进度 |
| 前端 `VoucherRowMetaCell.vue` | 改 | AI 建议徽标与「采纳」、未打开附件提示 |
| 前端底稿抽凭行 | 改 | 拖放挂凭证（经共用组件，不逐表改） |
| 前端一键采纳 | 新 | 台账里按表批量采纳（只限「是」且依据完整） |

## 3. 关键流程

**上传 → 匹配 → 挂载**
1. 前端提交文件名 → 文件名匹配（现有）。
2. 未匹配的文件上传到暂存区并识别 → 按凭证号 + 日期 + 金额在台账凭证里找候选。
3. 合并展示：文件名匹配 / 内容建议 / 多候选 / 未匹配；多凭证 PDF 显示按页拆分方案。
4. 用户确认 → 暂存转正式附件，挂到抽中该凭证的每张底稿（现有 `attach_file`）；未确认的暂存文件 24 小时后清理。

**识别 → 建议**
1. 批量识别任务逐张：取文字（复用 `_attachment_text`）→ 不够时图像兜底 → `voucher.evidence_extract`。
2. 写分区缓存；与账面比对（金额只认合计字段）。
3. 按行样式取判据映射，生成 `_gt.ai`，经 `ChecklistResponseWriter` 写回行（只写元数据，不碰核对列）。

**采纳**
- 单行采纳：把 `_gt.ai[key].v` 写入对应核对列，记 `_gt.ai_adopt`。
- 批量采纳：服务端再校验「是 + 依据完整」，不满足的行跳过并列出。
- 「打开过附件」由前端在用户打开附件预览时记录到 `_gt.ai_adopt.opened`。

## 4. 验证

- 单元：分区缓存读写与旧数据兼容；判据纯函数（每条至少一正一反）；批量采纳只放行合格行；草稿事实校验拦截编造数字；任务登记 fail-closed。
- 集成：一次性 PG 临时库跑上传 → 暂存识别 → 确认挂载 → 识别任务 → 建议 → 采纳全流程（大模型用桩）。
- 真实样张（待环境）：识别字段准确率、文件匹配命中率、误判一致率；本地模型单张耗时与显存，用来定并发数。
- 浏览器：台账上传整包 → 建议 → 确认 → 识别进度 → 行上建议徽标 → 采纳 → 核对列变化；控制台无报错。

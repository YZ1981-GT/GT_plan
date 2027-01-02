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

## 5. 实施后（2026-12-29）

上面的决策原文不改，和实际做法不同的地方记在这里：

- **ADR-5a 图像兜底**：只发往本机 / 所内模型。图片请求的候选路由里只要有别的信任区，`chat_completion_result` 就整次拒绝（`image_route_denied`）；文字部分照常脱敏。PDF 渲染前 3 页，PNG / JPEG 用原图；开关 `VOUCHER_VISION_ENABLED`，默认开。带图失败退回纯文字识别，再退回规则解析。
- **ADR-7a 判据映射**：`voucher_check_criteria.json` 除 `styles` 外还有两段。`values` 按列登记采纳时写什么（照抄页面选项，没登记的列不准采纳，页面没有「未测」档的列无法判断不写）。`item_styles` 给同一行样式下页面核对内容不同的表另指一套判据（K1 族的 G5 / K4 / K5 / K9 与 J1 借方区），键为「抽凭表」或「抽凭表#区段」。采纳只认本表 `styles` 里登记的列，行上留着的旧建议键会被拒绝。H4 增加 / 减少、H8、H6 页面保存时 `checks` 和扁平 `check1..5` 两份都写、读时 `checks` 优先，Excel 导入只写扁平键：采纳时行里没有 `checks` 就先按扁平键补齐，写完同步扁平键。34 个有核对列的行样式里 32 个可采纳；D4 截止、K8 截止的判定列由页面按两侧日期算，改为单据侧「填入」（见 ADR-11）。
- **ADR-8a 草稿**：只写异常说明或支持性文件栏，不改「是否异常」和结论列，有异常时只返回处置入口。小结单独存一条（`{抽凭表}::ai-sample-summary`）。已有未确认草稿时不再生成。事实校验额外放行样本日期里的年、月（模型常写「2025年1月至11月」），「N 笔」「N 元」仍逐个比对。喂给模型的整张凭证借贷合计标明「不是本行金额」。`voucher.check_note` 追加 1.0.1 版提示词，要求直接写记录正文。
- **页面入口**：抽凭行「生成检查记录 / 确认草稿」，台账「抽凭小结」页签。


### 5.1 Criteria coverage (from voucher_check_criteria.json)

| style | workpaper | cols | criteria | adoptable | note |
|---|---|---|---|---|---|
| cutoff | 通用截止 | 0 | -- | no |  |
| d1 | D1应收账款 | 2 | 账务处理正确, 截止正确 | yes |  |
| d2 | D2应收账款检查 | 2 | 账务处理正确, 原始凭证齐全 | yes |  |
| d3 | D3坏账准备 | 4 | 原始凭证齐全, 账务处理正确(2), 截止正确 | yes |  |
| d4_cutoff | D4截止 | 0 | -- | no | fill-only |
| d4_walk | D4穿行 | 0 | -- | no |  |
| d5 | D5 | 0 | -- | no |  |
| d6 | D6 | 3 | 账务处理正确(2), 原始凭证齐全 | yes |  |
| d7 | D7 | 4 | 原始凭证齐全, 账务处理正确(2), 截止正确 | yes |  |
| d7_post | D7期后 | 4 | 原始凭证齐全, 账务处理正确(2), 截止正确 | yes |  |
| e1 | E1货币资金 | 0 | -- | no |  |
| e1_credit | E1贷方 | 1 | 授权审批 | yes |  |
| e1_cutoff | E1截止 | 0 | -- | no |  |
| e1_debit | E1借方 | 0 | -- | no |  |
| e1_journal | E1日记账 | 0 | -- | no |  |
| f1_credit | F1贷方 | 0 | -- | no |  |
| f1_debit | F1借方 | 1 | 授权审批 | yes |  |
| f2_56 | F2-56 | 0 | -- | no |  |
| f2_material | F2领用 | 0 | -- | no |  |
| f2_purchase | F2采购 | 0 | -- | no |  |
| f4 | F4 | 1 | 授权审批 | yes |  |
| f5 | F5 | 0 | -- | no |  |
| g1 | G1 | 5 | 原始凭证齐全, 账务处理正确(2), 截止正确, 授权审批 | yes |  |
| g10 | G10 | 3 | 原始凭证齐全, 授权审批, 账务处理正确 | yes |  |
| g11 | G11 | 5 | 原始凭证齐全, 授权审批, 账务处理正确(2), 截止正确 | yes |  |
| g12 | G12 | 3 | 原始凭证齐全, 授权审批, 账务处理正确 | yes |  |
| g1_deriv | G1衍生 | 0 | -- | no |  |
| g2_credit | G2贷方 | 4 | 原始凭证齐全, 账务处理正确(2), 截止正确 | yes |  |
| g2_debit | G2借方 | 4 | 原始凭证齐全, 账务处理正确(2), 截止正确 | yes |  |
| g3_sub | G3期后 | 4 | 原始凭证齐全, 账务处理正确(2), 截止正确 | yes |  |
| g4 | G4 | 3 | 原始凭证齐全, 授权审批, 账务处理正确 | yes |  |
| g6 | G6 | 3 | 原始凭证齐全, 授权审批, 账务处理正确 | yes |  |
| g7 | G7 | 4 | 原始凭证齐全, 授权审批, 账务处理正确(2) | yes |  |
| g7_sample | G7样本 | 0 | -- | no |  |
| g8 | G8 | 3 | 原始凭证齐全, 授权审批, 账务处理正确 | yes |  |
| g9 | G9 | 3 | 原始凭证齐全, 授权审批, 账务处理正确 | yes |  |
| h1 | H1 | 0 | -- | no |  |
| h10 | H10 | 0 | -- | no |  |
| h1_dec | H1减少 | 0 | -- | no |  |
| h2_add | H2增加 | 0 | -- | no |  |
| h2_dec | H2减少 | 0 | -- | no |  |
| h3_cost | H3成本 | 0 | -- | no |  |
| h3_fair | H3公允 | 0 | -- | no |  |
| h4_add | H4增加 | 5 | 原始凭证齐全, 账务处理正确(2), 截止正确, 往来单位一致 | yes |  |
| h4_dec | H4减少 | 4 | 原始凭证齐全, 账务处理正确(2), 截止正确 | yes |  |
| h5_add | H5增加 | 0 | -- | no |  |
| h5_dec | H5减少 | 0 | -- | no |  |
| h6 | H6 | 4 | 原始凭证齐全, 账务处理正确(2), 截止正确 | yes |  |
| h8 | H8 | 4 | 原始凭证齐全, 账务处理正确(2), 截止正确 | yes |  |
| i1 | I1 | 6 | 原始凭证齐全(2), 授权审批(2), 账务处理正确(2) | yes |  |
| i1_dec | I1减少 | 0 | -- | no |  |
| i2_hours | I2工时 | 0 | -- | no |  |
| i2_material | I2材料 | 0 | -- | no |  |
| i2_outsource | I2外包 | 0 | -- | no |  |
| i2_staff | I2人员 | 0 | -- | no |  |
| i2_targeted | I2定向 | 4 | 原始凭证齐全, 账务处理正确(2), 截止正确 | yes |  |
| k1 | K1 | 5 | 原始凭证齐全, 账务处理正确(2), 截止正确, 往来单位一致 | yes |  |
| k10 | K10 | 0 | -- | no |  |
| k12 | K12 | 4 | 原始凭证齐全, 账务处理正确(2), 截止正确 | yes |  |
| k13 | K13 | 4 | 原始凭证齐全, 账务处理正确(2), 截止正确 | yes |  |
| k1_g5 | K1族G5 | 4 | 原始凭证齐全, 授权审批, 账务处理正确, 往来单位一致 | yes | K1 alt: G5-12-voucher-check |
| k1_j1_debit | K1族J1借方 | 1 | 授权审批 | yes | K1 alt: J1-8-voucher-check#postCollectionRows |
| k1_k4 | K1族K4 | 3 | 账务处理正确(2), 截止正确 | yes | K1 alt: K4-4-voucher-check |
| k1_k5 | K1族K5 | 1 | 截止正确 | yes | K1 alt: K5-7-voucher-check |
| k1_k9 | K1族K9 | 4 | 原始凭证齐全, 账务处理正确(2), 截止正确 | yes | K1 alt: K9-8-voucher-check |
| k3_voucher | K3 | 0 | -- | no |  |
| k5 | K5 | 0 | -- | no |  |
| k8_amort | K8摊销 | 0 | -- | no |  |
| k8_cutoff | K8截止 | 0 | -- | no | fill-only |
| l2 | L2 | 5 | 原始凭证齐全, 授权审批, 账务处理正确(2), 截止正确 | yes |  |
| l8_cutoff | L8截止 | 0 | -- | no |  |
| targeted | 通用targeted | 4 | 原始凭证齐全, 账务处理正确(2), 截止正确 | yes |  |

Total: 72 styles, 37 adoptable, 35 N/A (2 fill-only), 5 K1-family alt mappings.

## 6. 后补决策（R8）

| 编号 | 决策 | 理由 |
|---|---|---|
| ADR-10 | `Recognized` 增加单据级字段（`doc_type` / `doc_no` / `doc_date` / `doc_amount` / `counterparty` / `reviewer` / `voucher_attachment_count` / `lines`），`as_fields` / `from_fields` 用新键存取、旧缓存照读；`criteria_from_recognized` 接收一张凭证的全部识别结果，单据日期只从非记账凭证取 | 原先解析丢掉这些字段，判据拿凭证日期当单据日期，截止恒判「是」；凭证号 / 日期 / 金额的匹配逻辑不变 |
| ADR-11 | 截止表的建议写成 `_gt.ai[字段] = {v: "fill", value, why, at}`；`voucher_check_criteria.json` 的 `fills` 段登记「行样式 → 字段 → 取识别结果的哪一项 + 认哪些单据类型」；采纳 `fill` 只在目标字段为空时写，批量采纳跳过 | 判定列由页面算，写判定没意义；填单据侧输入后页面照常重算；不新增元数据键，前端 `readAi` 多认一种 `v` |
| ADR-12 | 台账接口（采纳、填入、生成 / 确认检查记录、打开附件）写回后，回执带 `versions: [{wp_id, item_id, previous, version}]`；前端 `rebaseChecklistVersions` 把各编辑器保存基线里等于 `previous` 的条目换成 `version` | 这些写入发生在页面之外，页面手里是写前版本，下一次保存被判 409；只换等于写前版本的条目，本地已是别的版本时仍交给原有冲突处理 |

> **ADR-12 scope**：`rebaseChecklistVersions` 只是凭证台账接口的局部补丁。同样的 409 竞态存在于所有在页面之外写 checklist_responses 的服务端路径（公式推送、一致性门禁写入、批量导入、一键抽凭回填），目前各自管理自己的 CAS 或尚未碰到这个竞态。升级为平台级机制需要独立 spec，因为会触及共享的 `ChecklistResponseWriter` 保存协议和所有持有保存基线的页面。


# 任务：知识库检索质量

> 证据与一次性脚本放 `tmp_kb_obsidian/`。改钉住现行为的测试前先在 HEAD 记失败基线，收尾做失败集合差集。

- [x] 1. 起步语料与评测集、改造前基线
  - 经真实上传接口建公共文件夹「平台资料·审计复核要点」（70 篇）「平台资料·底稿编制指引」（402 篇）；限流失败的 208 篇用现行流水线节流重跑，472 篇全部 indexed（哨兵分区 2181 块）
  - 新建 `backend/scripts/verify/kb_doc_golden_queries.json`（39 条）与 `eval_knowledge_doc_retrieval.py`，跑改造前基线 `tmp_kb_obsidian/eval_before.json`
  - _需求：R7.1、R7.2_

- [x] 2. 切块纯函数 `services/knowledge_chunking.py` + 单元 / PBT 测试
  - 标题识别（Markdown、中文结构、代码块内不认）、分节、合并、切分与重叠、表格行、YAML 头、`index_text` / `split_header` / `find_chunk`、lru 缓存
  - _需求：R1.1、R1.2、R1.3、R1.4_

- [x] 3. 迁移 V302/R302 + ORM（属性六列 + 队列两列）并先落共享库
  - `IF NOT EXISTS`、CHECK、部分索引；MigrationRunner 应用后核对 drift 0；ORM 列与 NUL 清洗同批
  - _需求：R3.1、R6.1_

- [x] 4. 索引写入：`incremental_update` 知识文档改新切块 + 残块软删；上下文加权迁伴生模块腾行数
  - _需求：R1.4、R1.5、R8.3_

- [x] 5. 词法层逐块打分 + 同义词 + DocMeta 属性列；删 `best_window` 并改测
  - 新 `data/kb_synonyms.json`；`score_document` 认同义词
  - _需求：R1.6、R2.2_

- [x] 6. 检索编排伴生：全局模式向量 + 重排、重排下限、权威 / 时效权重、`doc_meta` 透传
  - _需求：R2.1、R2.4、R2.5、R3.4_

- [x] 7. 对话上下文：追问补全、相邻块合并、编号渲染、预算回收、引用字段、系统政策
  - 新 `ai_chat/retrieval_query.py`、`ai_chat/knowledge_render.py`；`context_plan`、`doc_ai_context_builder`、`review_mode`、`native_engine` 接线
  - _需求：R2.3、R4.1、R4.2、R4.3、R4.4、R4.5_

- [x] 8. 文档属性：服务（YAML 头解析、校验）、读写接口（表驱动权限测试）、上传时解析 `.md` 头
  - _需求：R3.2、R3.3_

- [x] 9. 索引耐久：队列服务 + worker + 启动注册 + 上传 / 文本创建 / 旧接口 / OCR 接线 + 运维重建脚本
  - 限流退避、租约过期重认领、围栏丢弃迟到结果；相关守卫全跑
  - _需求：R6.1、R6.2、R6.3、R6.4_

- [x] 10. 段落定位后端：`knowledge_jump_route` 带 `chunk`、预览接口返回 `passage`
  - _需求：R5.1、R5.2_

- [x] 11. 前端：属性对话框、段落横幅与文本高亮、深链 `chunk`、聊天引用「资料n」标签；vitest + `npm run typecheck`
  - _需求：R3.5、R4.5、R5.3_

- [x] 12. 回归与变异
  - 钉住现行为用例按新口径更新；受影响测试文件对 HEAD 做失败集合差集（新增红 0）；变异（切块合并、下限方向、权重方向、追问判定、残块边界、围栏）逐个打红
  - _需求：全部_

- [x] 13. 重建语料索引并跑改造后评测，对比基线写结论
  - 全量重启 start-dev（迁移与新 worker 生效）→ `rebuild_knowledge_index.py --apply` → worker 处理完 → `eval_knowledge_doc_retrieval.py --label after`
  - _需求：R7.3_

- [x] 14. 浏览器实测（`http://127.0.0.1:3030`）
  - 知识库页面对话直接问 + 追问、引用跳段落高亮、属性编辑保存、上传带 YAML 头的 `.md`；console error 0
  - _需求：R3.5、R4、R5.3_

- [x] 15. 文档收口：INDEX / CATALOG 登记与守卫、memory 记录、一次性脚本清理
  - _需求：全部_

## 证据

### 改造前基线（2027-01-01，旧切块 500 字，39 条）
- 全局：文档@1 0.667 · 文档@5 0.872 · 段落@1 0.385 · 段落@3 0.462 · 段落@10 0.538 · MRR 0.436 · 平均 0.18 秒；追问段落@10 0.2
- 项目（重药安徽 0ec33ac9）：文档@1 0.641 · 文档@5 0.923 · 段落@1 0.385 · 段落@3 0.538 · 段落@10 0.795 · MRR 0.500 · 平均 3.78 秒；追问段落@10 0.6

### 改造后评测（2027-01-02，任务 13，同一 39 条，`tmp_kb_obsidian/eval_after.json`）

索引：V302 列已在共享库，未再跑迁移。`start-dev.bat` 全量重启成功（9980/3030，`/api/health` `reload.primary_state=ready`，启动任务 `knowledge_index_worker` 为 ok）。`--apply` 重新排队 471 篇（另 1 篇不满足排队条件，保持 indexed）。worker 处理后终态：indexed 426、failed 46、pending 0、indexing 0。46 篇失败都在「平台资料·底稿编制指引」，错误为「多次索引失败：模型提供商限流，请稍后重试」（`index_attempts=5`，次数用尽）。未把 failed 改成 indexed，也未改评测集或权重。

过程计数（本地时间）：23:52 pending 435 / indexing 1 / indexed 36；23:56 pending 255（第 2 次限流）/ indexed 217；00:00 pending 164（第 3 次）/ indexed 308；00:05 pending 106（第 4 次，退避 900 秒）/ indexed 366；00:21 终态如上。

评测调用 `ContextBuilder._search_related_knowledge`，库 `audit_platform`，项目宿主 `0ec33ac9`。日志里各出现一次「重排失败，保持召回顺序」和「向量召回不可用，改用文档词法检索」，原因都是模型提供商限流；未为此重跑。

- 全局：文档@1 0.846 · 文档@5 1.0 · 段落@1 0.795 · 段落@3 0.897 · 段落@10 0.974 · MRR 0.863 · 平均 2.08 秒；追问段落@10 1.0（5 条）
- 项目（重药安徽 0ec33ac9）：文档@1 0.872 · 文档@5 1.0 · 段落@1 0.821 · 段落@3 0.923 · 段落@10 1.0 · MRR 0.889 · 平均 3.41 秒；追问段落@10 1.0（5 条）

R7.3：**达到**。段落@3 全局 0.897≥0.462、项目 0.923≥0.538；追问段落@10 全局 1.0>0.2、项目 1.0>0.6。浏览器实测见下一节。

### 浏览器实测（任务 14，`tmp_kb_obsidian/e2e14.json`，记录时间 2027-01-01T16:44Z）

- 地址 `http://127.0.0.1:3030/knowledge`，对话宿主 `host_type=global_knowledge`。console error 0。两次 `POST /api/ai-chat/runs` 均为 200。
- 直接问「应收账款坏账风险复核要点有哪些」：回复带「资料n」标签，检索非空。
- 追问「那关联方呢？」：上下文换成其他应收款、应收款项融资、信用减值损失。
- 点引用后地址带 `chunk=8`，预览有引用段落，高亮在可见区域。
- 属性编辑、上传带 YAML 头的 `.md`：这份记录里两步都跳过（上一轮已通过且作者已清空；列表里没有 `task14_frontmatter.md`）。更早一次不用 `global_knowledge` 时，知识库页对话 500，约束 `ck_ai_chat_session_project_required`（`chat500.txt`）。
- 未改上面的评测数字。

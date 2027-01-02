# 设计：知识库检索质量

## 1. 改动总览

| 层 | 文件 | 改动 |
|---|---|---|
| 切块 | 新 `services/knowledge_chunking.py` | 纯函数：标题识别、分节、合并 / 切分、块文本、段落查找 |
| 索引 | `knowledge_index_service.py` | `incremental_update` 对知识文档改用新切块 + 清残块；全局检索加向量与重排（实现放伴生模块） |
| 检索伴生 | 新 `services/knowledge_retrieval_extras.py` | 全局模式检索编排、重排下限、权威权重、残块清理、上下文加权（从主文件迁出腾行数） |
| 词法 | `knowledge_doc_search.py` | 逐块打分、同义词、DocMeta 带属性列；删 `best_window` |
| 同义词 | 新 `data/kb_synonyms.json` + `_zh_tokenize` 旁的加载函数 | 同义词组 |
| 对话 | `doc_ai_context_builder.py`、`ai_chat/context_plan.py`、新 `ai_chat/retrieval_query.py`、新 `ai_chat/knowledge_render.py`、`ai_chat/review_mode.py`、`ai_chat/native_engine.py` | 追问补全、相邻块合并、预算回收、编号注入、政策、引用字段 |
| 属性 | 迁移 V302/R302、`knowledge_models.py`、新 `services/knowledge_doc_metadata.py`、新 `routers/knowledge_document_meta.py`、`knowledge_upload_service.py` | 六个属性列 + YAML 头解析 + 读写接口 |
| 耐久 | 同一迁移（两列）、新 `services/knowledge_index_queue.py`、新 `workers/knowledge_index_worker.py`、启动注册、上传 / OCR / 旧接口接线、新运维脚本 | 排队认领 |
| 段落 | `routers/knowledge_folders.py`（预览加 `chunk`）、`note_service.knowledge_jump_route` | 深链带分块号 |
| 前端 | `KnowledgeBase.vue`、新 `KbTextPreview.vue` / `KbPassageBanner.vue` / `KbDocumentMetaDialog.vue`、`PlatformAiChatPanel.vue`、`usePlatformAiChat.ts`、`apiPaths/system.ts` | 属性对话框、段落高亮、引用标签 |
| 评测 | `scripts/verify/eval_knowledge_doc_retrieval.py` + 评测集 | 已建，改造前基线已跑 |

行数门（`check_file_size.py`，白名单 = 基线 ×1.05）：`knowledge_index_service.py` 1355/1372、`native_engine.py` 866/875、`doc_ai_context_builder.py` 914/942、`knowledge_folders.py` 835/876、`KnowledgeBase.vue` 1755/1819。新逻辑一律进伴生模块；`knowledge_index_service.py` 先把上下文加权（`_WP_CYCLE_MAP` / `_ACCOUNT_NAMES` / `_apply_context_boost` 等约 70 行）迁到伴生模块并原名回导出，腾出空间。

## 2. 切块（`knowledge_chunking.py`）

```python
@dataclass(frozen=True)
class DocChunk:
    index: int
    heading_path: tuple[str, ...]
    start: int          # 原文（content_text）中的起点，含
    end: int            # 终点，不含；重叠块的 start < 上一块 end
    body: str           # content_text[start:end].strip()

def chunk_document(text: str) -> tuple[DocChunk, ...]   # lru_cache(maxsize=256)
def index_text(chunk: DocChunk) -> str                  # "〔a › b〕\n" + body；无路径时只有 body
def split_header(text: str) -> tuple[str | None, str]   # 解析块首路径行，注入与引用用
def find_chunk(text: str, index: int) -> DocChunk | None
```

- 标题识别（按行）：Markdown ATX 级别 1–6；非 Markdown 行再认中文结构：`第X编`=1、`第X章`=2、`第X节`=3、行长 ≤40 的 `一、`=4、`（一）`=5、`第X条`=6（条文同行正文保留在块里，路径元素只取「第X条」）。代码块（```）内的行不认标题。
- 分节：标题栈按级别弹出 / 压入；每节 = 标题行到下一个同级或更高级标题前。首个标题之前的文字为无路径节。
- 合并：相邻节都短于 `MIN_CHARS=200` 且合并后 ≤ `MAX_CHARS=800` 时合并，路径取共同前缀（共同前缀为空时不合并）。
- 切分：节长 > `MAX_CHARS` 时，按空行 → 换行 → 句末标点（。；！？）找不超过上限的最后一个切点；下一块起点回退 `OVERLAP=80` 字并对齐到下一个句末标点后；表格行（`|` 开头）整行不拆，找不到切点时按上限硬切。
- YAML 头：`^---\n … \n---\n` 在开头时跳过，块的 start 从其后算。
- 不丢内容：所有块的 [start,end) 之并覆盖除 YAML 头与空白外的全部原文（PBT 校验）。

业务数据仍用 `_chunk_text`（`TestChunkTextHelper` 钉住的行为不变）。`incremental_update` 按 `source_type == knowledge_doc` 分派：块文本 = `index_text(chunk)`，`chunk_index = chunk.index`；写完调用 `purge_surplus_chunks(db, project_id, source_id, len(chunks))` 软删 `chunk_index ≥ n` 的旧块。

## 3. 词法层

- `search()`：候选、判权、读正文流程不变；读到正文后 `chunk_document(content)`，每块用现有 `score_document(terms, name, index_text(chunk), tags=…, in_category=…, boost_terms=…)` 打分，每篇取最高的 `LEXICAL_CHUNKS_PER_DOC=2` 块（第二块须覆盖率 >0），`DocHit.chunk_index = chunk.index`，`snippet = index_text(chunk)`。正文为空只命中文件名 / 标签时返回第 0 块（无块则空片段）。
- 删除 `best_window` 与 `SNIPPET_CHARS`（只剩本模块与 `test_knowledge_doc_search_pure.py` 引用），对应用例改测逐块打分。
- 同义词：`load_synonym_groups()` 读 `data/kb_synonyms.json`（进程内缓存）→ `term → 同组全部写法`。候选 SQL 每个检索词的匹配条件 = 同组写法 ILIKE 的 OR；`score_document` 新增可选 `synonyms` 参数：某检索词的任一写法出现在正文 / 文件名 / 标签里即算覆盖，词频取各写法之和。
- `DocMeta` 增加 `authority_level / published_on / effective_on / expired_on / source_url / author`（候选与可见性查询多取 6 列，不含正文）。

## 4. 检索编排

### 4.1 项目模式 `semantic_search`
流程不变，增加两步（调用伴生函数，主文件各 1 行）：重排后 `drop_below_rerank_floor(results, route)`；之后 `apply_doc_weights(results)`（按 `doc_meta` 乘权重后重排序）。知识文档命中在 `_filter_by_permission` 里从 `DocMeta` 写入 `doc_meta` 字典；词法命中在 `_lexical_doc_hits` 里写入。

### 4.2 全局模式 `search_global_knowledge`
主文件只留委托：`return await global_knowledge_search(self, query, user=…, top_k=…, restrict_to=…)`。伴生实现：
1. `subject = await svc._resolve_subject(user)`；
2. 向量：`svc._vector_search(GLOBAL_KB_PROJECT_ID, q, recall_k, "knowledge_doc")`，异常即空；
3. 判权：`visible_documents(ids, mode=global_, subject, project_id=None)`，并套用 `restrict_to`；
4. 词法：现有 `_lexical_doc_hits(DocSearchRequest(mode=global_, …, top_k=recall_k))`；
5. `rrf_fuse` → `rerank_hits` → 下限 → 权重 → 截断 → `_enrich_results`。
`restrict_to` 非空时向量命中按文档 / 文件夹子树过滤（与项目模式同一个 `resolve_restriction`）。

### 4.3 重排下限
`RERANK_FLOOR = 0.05`：只对带 `rerank_score` 的命中生效（重排失败 / 未启用时不过滤）。

### 4.4 权重
`AUTHORITY_WEIGHTS = {law: 1.15, standard: 1.15, regulation: 1.10, guidance: 1.05, internal: 1.0, external: 0.85}`；`expired_on < today` 再 ×0.6。权重只调序，`score` 记调整后值，原值留在 `pre_weight_score`。

## 5. 对话上下文

### 5.1 追问补全（`ai_chat/retrieval_query.py`）
```python
def is_follow_up(query: str) -> bool
def compose_retrieval_query(query: str, previous_user_texts: Sequence[str]) -> str
async def load_retrieval_query(db, request) -> str   # 读 load_recent_history(limit=6)，取最近一条 role=user、status=completed、run_id≠本轮的消息
```
判定：`query_terms(query)` ≤2 个，或以 `那 / 它 / 这 / 其 / 该 / 还有 / 另外 / 继续 / 具体 / 再` 开头，或含 `上述 / 刚才 / 前面 / 上面 / 以上`。组合 = `上一问\n本轮问`，截到 300 字。读历史失败按本轮原话检索，不阻断。

`build_context_plan` 先算 `retrieval_query`，经 `builder.build(..., retrieval_query=…)` 传入（用 `inspect.signature` 判断，与 `enforce_budget` 同一兼容写法）；`ContextBuilder.build` 用它调 `_search_related_knowledge`，宿主正文等仍用原 query。

### 5.2 相邻块合并与渲染（`ai_chat/knowledge_render.py`）
```python
def merge_adjacent_hits(hits: list[SearchHit]) -> list[SearchHit]   # 同 source 且 chunk_index 连续 → 合并；保留名次最前者的位置
def render_knowledge_block(hits) -> str                             # 【资料n】头 + 去掉路径行的正文
def hit_header(hit, n) -> str
```
合并在 `_search_related_knowledge` 去重之后执行；合并后的 `chunk_index` 取最小值、`content` 以换行相接（第二块去掉路径行与重叠部分：用原文起止位置去重，取不到时按文本前缀去重）。`SystemMessageAssembler` 的知识块改调 `render_knowledge_block`；legacy `build_native_messages`（无 system_message 的旧路径）不改。

### 5.3 预算回收（`context_plan`）
知识槽预算 = `max(allocation.knowledge − relation_budget, policy.total_budget − policy.manifest.total_used)`。只在知识检索之前的各槽位都已记账后计算；总注入预算不变。

### 5.4 引用
`SearchHit` / `Citation` 新增 `heading_path: str = ""`、`doc_meta: dict | None = None`、`number: int | None = None`（注入编号，`_build_citations` 按顺序赋 1..n）。`_citation_payload` 多出 `number / heading_path / authority_level / authority_label`；`_jump_route` 对知识文档带 `chunk`。

### 5.5 系统政策（`NATIVE_SYSTEM_POLICY`，原地改写，行数不增或 ≤+3）
新增三条：①引用关联知识时写「资料n」；②资料没有覆盖就说「提供的资料中没有相关内容」，不编造依据与条款号；③外部观点标明是观点，已失效资料提示已失效。

## 6. 文档属性

### 6.1 迁移 V302 / R302（号码实施时按 `max(磁盘, 已应用)+1` 再取）
```sql
ALTER TABLE knowledge_documents ADD COLUMN IF NOT EXISTS source_url TEXT;
ALTER TABLE knowledge_documents ADD COLUMN IF NOT EXISTS author VARCHAR(200);
ALTER TABLE knowledge_documents ADD COLUMN IF NOT EXISTS published_on DATE;
ALTER TABLE knowledge_documents ADD COLUMN IF NOT EXISTS effective_on DATE;
ALTER TABLE knowledge_documents ADD COLUMN IF NOT EXISTS expired_on DATE;
ALTER TABLE knowledge_documents ADD COLUMN IF NOT EXISTS authority_level VARCHAR(20);
ALTER TABLE knowledge_documents ADD COLUMN IF NOT EXISTS index_attempts INTEGER NOT NULL DEFAULT 0;
ALTER TABLE knowledge_documents ADD COLUMN IF NOT EXISTS index_due_at TIMESTAMPTZ;
-- CHECK：authority_level IS NULL OR IN (law, standard, regulation, guidance, internal, external)
-- 部分索引 ix_knowledge_documents_index_queue ON (index_due_at) WHERE index_status IN ('pending','indexing')
```
R302 依次 DROP 索引、约束、列。迁移先于 ORM 落共享库（运行中的后端会热重载 ORM，列不存在会让知识库查询全部 500）。

### 6.2 服务 `knowledge_doc_metadata.py`
- `AUTHORITY_LABELS`（英文值 → 中文），`parse_authority(value)` 认英文值与中文名。
- `parse_front_matter(text) -> dict`：`yaml.safe_load`，键名认 `source/source_url/url/来源`、`author/发布机构/作者`、`published/published_on/date/发布日期`、`effective/effective_on/生效日期`、`expired/expired_on/失效日期`、`authority/authority_level/权威级别`、`tags/标签`；任何异常返回 `{}`。
- `validate_metadata(payload) -> dict`：URL 仅 http(s) 且 ≤2000；作者 ≤200；日期 ISO；标签 ≤30 个、每个 ≤50 字；失效日期不早于生效日期。
- `apply_metadata(doc, values)`、`metadata_view(doc, can_manage)`。
- 上传：`store_uploaded_files` 在 `.md` 文档写库后调 `apply_front_matter(doc)`（失败只记日志）。

### 6.3 接口 `routers/knowledge_document_meta.py`（前缀 `/api/knowledge-library`，注册进 `router_registry/system.py`）
- `GET /documents/{id}/metadata` → 复用 `knowledge_folders._authorize_document_read`；
- `PUT /documents/{id}/metadata` → `_authorize_document_read` + `_document_chain` + `_assert_chain_manageable` + `_require_write_role`，整条版本链写入后 commit；入参错 422。
权限表：创建者 / 管理员 可写；可读非创建者 403；只读角色 403；不可读 404（与改名一致）。

## 7. 索引耐久

- `knowledge_index_queue.py`（仿 `knowledge_ocr_service`）：`claim_next(db)`（PG `FOR UPDATE SKIP LOCKED` + 以 `index_status / index_attempts` 为围栏的条件更新；可认领 = 未删除 ∧ 不在 OCR 排队 / 识别中 ∧ (`pending` 且到期 ∨ `indexing` 且租约过期)）、`process(claim)`（调 `run_indexing_pipeline(doc_id, attempt=…)`）、`mark_index_pending(doc)`、`LEASE=10 分钟`、`MAX_ATTEMPTS=5`、退避 `(30, 120, 300, 900)` 秒。
- `run_indexing_pipeline` 增加可选 `attempt`：带 attempt 时终态写回用围栏（租约已被接手则丢弃）；限流 / 服务不可用（`AIServiceUnavailableError` 及其 `provider_rate_limited`）→ 回 `pending` + 退避，次数用尽记 `failed`。不带 attempt 的直接调用保持现行为（测试与运维脚本用）。
- `workers/knowledge_index_worker.py`：循环 `drain()`（一次一篇）、30 秒轮询、`wake()` 注册进 `worker_wakeup`；`KNOWLEDGE_INDEX_WORKER_ENABLED`（默认开）；登记 `startup_registry._WORKER_BINDINGS` / `WORKER_TASK_NAMES` 与 `candidate_identity` 跳过表，跑相关守卫。
- 接线：上传末尾、`POST /folders/{id}/documents`、`routers/knowledge_base.py` 上传、OCR `_refresh_index` 改为 `mark_index_pending` + `wake_worker("knowledge_index_worker")`；项目组文档的 `trigger_index_update`（逐项目分区写入）保留。
- `scripts/ops/rebuild_knowledge_index.py [--folder ID] [--apply]`：统计可重建文档（未删除、有正文、非私有）；`--apply` 重置为 `pending`、`index_attempts=0`、`index_due_at=NULL`，worker 接手。

## 8. 段落定位

- `knowledge_jump_route(doc_id=…, folder_id=…, chunk=None)`：`chunk` 非空时追加 `&chunk=N`（现有无 chunk 的断言不变）。
- 预览接口 `GET /documents/{id}/preview?chunk=N`：有正文且 `find_chunk` 命中时响应加 `passage: {index, heading_path, start, end, text}`。
- 前端：`applyDeepLink` 读 `chunk` 传给预览请求；watch 加 `route.query.chunk`；`KbPassageBanner` 在预览体顶部显示段落；文本类预览由 `KbTextPreview` 渲染（`<pre class="gt-kb-preview-text">` 内分三段，中段 `<mark>`，挂载后 `scrollIntoView`）。

## 9. 测试与验证

- 纯函数：切块（标题 / 中文结构 / 合并 / 切分 / 重叠 / 表格 / YAML 头 / 代码块；PBT max_examples=5：覆盖不丢内容、start<end、body==原文切片）、同义词覆盖率、追问判定与组合、相邻合并、渲染格式、权重与下限、YAML 头解析与属性校验。
- 服务：`incremental_update` 残块软删（SQLite 夹具）、队列认领 / 围栏 / 退避 / 租约过期（仿 `test_knowledge_background_ocr.py`）、全局检索编排（向量失败退词法、可见性过滤、restrict_to）、属性接口权限表（表驱动：创建者 / 管理员 / 其他可读用户 / 只读角色 / 不可读）。
- 钉住现行为的用例按新口径改：`test_knowledge_doc_search_pure.py`（`best_window` 系）、`test_doc_ai_context_builder.py`、`dsh_agent_panel/test_task24_phase_b_guards.py`、`test_draft_overlay_version_and_manifest.py`、`test_knowledge_retrieval_fusion.py`、`test_retrieval_phase2_pbt.py`；改前先在 HEAD 跑一遍记基线，改后做失败集合差集。
- 变异：切块合并条件、重排下限比较方向、权重方向、追问判定、残块清理边界、围栏条件，各至少 1 个变异须被测试打红。
- 评测：`rebuild_knowledge_index.py --apply` 重建起步语料后跑 `eval_knowledge_doc_retrieval.py --label after`，与基线对比（R7.3）。
- 浏览器（`http://127.0.0.1:3030`，admin）：知识库页面对话问一条直接问、一条追问，检查回答里「资料n」与引用标签一致、点引用跳到段落并高亮；属性对话框编辑保存后刷新仍在；上传带 YAML 头的 `.md` 属性自动填入；console error 0。

## 10. 风险

- 切块改变 `chunk_index` 语义：旧索引块与新词法块对不上，须全量重建（起步语料 472 篇，内网向量有限流，worker 退避能吃下）。
- 重排下限过高会丢真相关段落：评测里看段落@10 是否下降，必要时调低。
- 全局模式加向量后每问多一次向量 + 重排（项目模式基线单问约 3.8 秒，全局约 0.2 秒）；评测记录耗时，超过 5 秒再议缓存。
- 新 worker 登记涉及启动注册表与候选后端跳过表，守卫较多；先跑 `startup_registry` / `candidate_identity` / `entry_coverage` 相关测试。

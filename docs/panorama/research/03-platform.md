# 平台横切基础设施与代码组织研究简报（03-platform）

> 研究范围：backend/app 横切基础设施（main/core/middleware/router_registry/workers/security/permissions）+ 事件体系、观测、审计链、ACNR、domain-boundaries。
> 方法：源码实证（本简报所有行为描述均来自代码阅读）；规模数字以任务给定基线为"实测"口径引用。
> 撰写：platform-scout（2026-11-28）。

## 0. 规模基线与口径校准

| 维度 | 数值（基线实测） | 本轮复核 |
|------|------------------|----------|
| backend/app 总行数 | 905,948 行 | — |
| routers | 879 文件 / 223,943 行 | route_index 文档提到"2551 条路由"；lazy_api_routes 提到"2550 条路由、构造 5131 次约 5.9s" |
| services | 2,038 文件 | 实测另有 36 个 services 子包（acnr / audit_chain / wp_visibility / evidence_governance / ledger_import / formula_* 等） |
| core | 42 文件 | 实测 39 个 `.py`（startup_registry 1105 行为最大；migration_runner 1075 行次之） |
| middleware | 14 文件（运行时挂 10 个） | 实测 14 个 `.py` ✓（10 个在 main.py `add_middleware`，2 个是异常处理器文件，audit_log_middleware.py 为旧 BaseHTTPMiddleware 版遗留，_asgi.py 为共享工具） |
| security | 13 文件 | 实测 13 个 `.py` ✓（go-live 证据/门禁工具，非运行时认证主体） |
| workers | 25 文件 | 实测 25 个 `.py` ✓（其中 20 个由 startup_registry 启动，3 个目录遗留，2 个是辅助模块） |
| schemas | 38 文件 | 实测 38 个 `.py` ✓ |
| 迁移 | V001–V274 + 214 回滚 | 实测 269 个 `V*.sql`（V 号到 V274，存在空号）+ 214 个 `R*.sql` ✓ |
| 测试 | 1,637 个 | — |

口径警示：README.md（迁移 V001–V118、742 路由）与 `.kiro/steering/architecture.md`（202 路由 / 10 worker / 9 中间件 / 2026-05 快照）均已滞后于当前代码，引用规模时一律以本简报基线为准。
另一个口径修正：`docs/architecture/domain-boundaries.json` **实测 22 个域**（见 §8），任务口径"11 个域"实为 architecture.md 中 router_registry 的旧 11 业务域分组，两者不是同一事物。

---

## 1. 代码分层模型与目录树要点

### 1.1 分层与调用方向

```
Nginx(前端容器: SPA 静态 + API/WOPI 反代, :9980 后端)
  └─ FastAPI app.main:app
       routers/ (879 文件)  ──HTTP 协议层：路径参数/Pydantic 校验/依赖注入门禁
         └─ services/ (2,038 文件 + 36 子包)  ──业务逻辑层：领域服务、编排
              └─ models/  ──SQLAlchemy 2.0 async ORM（Base + SoftDeleteMixin/TimestampMixin）
                   └─ PostgreSQL 16 (asyncpg；PgBouncer 可选 NullPool 模式)
```

各横切件的角色分工：

| 目录/模块 | 角色 |
|-----------|------|
| `routers/` | HTTP 端点；**新 router 必须在 `router_registry/` 注册**，否则前端 404（README 明文铁律） |
| `api/`（7 文件） | 基础设施端点：auth / health / probes(/livez /readyz) / users / wopi |
| `schemas/`（38 文件） | Pydantic 请求/响应契约层 |
| `contracts/`（2 文件） | 跨域冻结契约（domain-boundaries 中归 core 域） |
| `services/wp_visibility/` | 底稿可见性 fail-closed 计算（见 §6.3） |
| `security/`（13 文件） | visibility-isolation 上线证据/门禁工具链（go_live_gate、evidence_manifest、coverage_guard、entry_coverage_scanner 等），CI 侧守卫而非运行时认证主体 |
| `permissions/`（3 文件） | permission_matrix（权限判定单一真源）+ enforcement（require_permission 依赖工厂） |
| `core/`（39 .py） | 配置/DB/Redis/JWT 编解码/迁移/漂移检测/启动注册表/路由索引/GC/优雅停机等平台内核 |
| `workers/`（25 .py） | lifespan 内 async 后台任务 + 选主/心跳辅助（见 §4） |
| `middleware/`（14 .py） | 10 个运行时中间件 + 2 个异常处理器模块 + 旧版遗留 + ASGI 工具 |
| `models/base.py` | UserRole / ProjectUserRole / PermissionLevel 等 PG 枚举（库为准，代码对齐消除 LookupError） |

依赖纪律（domain-boundaries.json 机器可读 + core 内注释自证）：
- `core/worker_wakeup.py`：业务域只依赖"唤醒注册表"，禁 import 具体 worker（7 条 forbidden_edge 的根因修复）；
- `core/typed_event_dispatch.py`：按事件类型分派的派发器注册表中立位（原放 import-export 域导致 core↔import-export 双向依赖）；
- `core/startup_formula.py`：从 startup_registry 抽出（行数门禁）并承载"outbox 专用派发器注册已完成"断言。

### 1.2 目录树要点（backend/app）

```
backend/app/
├── main.py                  # 231 行（实测）：导入期调优 → app 创建 → tracing → 异常处理器 → 10 中间件 → 路由注册 → route_index
├── deps.py                  # 847 行：get_current_user / require_role / require_project_access / require_operation / RLS / 可见集
├── api/                     # auth, health, probes, users, wopi（7 文件）
├── routers/                 # 879 文件，按业务域子目录（wp_render_strategies/ 等）
├── router_registry/         # 5 分组 + 完整性守卫（__init__.py _validate_registry_completeness）
├── services/                # 2,038 文件；36 子包：acnr、audit_chain、evidence_governance、wp_visibility、
│                            #   ledger_import、four_table、*_extraction、formula_*、ai_chat、workpaper_sync…
├── models/ schemas/ contracts/
├── core/                    # 39 .py（详见 §3/§7）
├── middleware/ workers/ security/ permissions/
backend/migrations/          # V*.sql + R*.sql（D6 唯一迁移系统，非 Alembic）
backend/wp_templates/        # 致同底稿模板库（A–S 循环分目录）
backend/tests/               # 1,637 个 test_*.py
```

---

## 2. 请求完整生命周期

洋葱模型（main.py 注释原话，从外到内）：
**CORS → AppVersion → BodyLimit → GZip → Observability → ResponseWrapper → RequestID → LLMRateLimit → AuditLog → InflightTracking（最内）**。
注册顺序与执行顺序相反（LIFO），main.py:204-222 按"先添加=最内层"逐条 `add_middleware`。

| # | 中间件（文件） | 一句话职责 | 关键机制 |
|---|----------------|-----------|----------|
| 1 | CORS（FastAPI 内置） | 跨域白名单 | `settings.CORS_ORIGINS` 逗号分隔；credentials=True |
| 2 | AppVersionHeader（app_version.py） | 每个响应（含错误）注入 `X-App-Version: {git_commit}` | 启动时读一次缓存；zero-downtime Component 1c |
| 3 | RequestBodyLimit（body_limit.py） | Content-Length > `MAX_REQUEST_BODY_MB`（850MB）直接 413 | 纯 ASGI；GET/HEAD/OPTIONS/DELETE 跳过 |
| 4 | OffloadingGZip（gzip_offload.py） | GZip 压缩，≥256KB 的块丢工作线程压（zlib 释放 GIL） | 实测 27.6MB 载荷在事件循环上压 0.35s 会阻塞全局 |
| 5 | Observability（observability.py） | 请求计时 + 慢请求告警（>3s WARNING，AI 路径降 DEBUG） | 纯 ASGI 计时到响应头；响应头加 X-Response-Time |
| 6 | ResponseWrapper（response.py） | 2xx 统一包成 `{code,message,data}` | 跳过 /docs /wopi /api/events /livez 等、二进制、>5MB；preencoded 头按字节拼信封（offloop_json 大 JSON 工作线程编码） |
| 7 | RequestID（request_id.py） | 生成/透传 `X-Request-ID` + ContextVar 供日志 filter | 优先客户端传入 |
| 8 | LLMRateLimit（rate_limiter.py） | LLM/AI 端点令牌桶限流（默认 10 次/分/用户；AI Chat Run 独立 20 次/分） | Redis 分布式，不可用降级放行；typed 429 带 remaining/retry_after |
| 9 | AuditLog（audit_log.py，现行版） | 拦截 POST/PUT/PATCH/DELETE 写操作日志（logs 表） | 自有 async_session 异步写，失败不影响响应；跳过 login/refresh/health/events/docs；JWT 解出 user；累计失败状态进 /api/health（fail-open 但可观测） |
| 10 | InflightTracking（inflight.py） | 进程级 in-flight 计数（drain 依据） | SSE 流式另记子计数（`value_excluding_streams` 供 GC freeze 判空闲） |

异常处理器（main.py:187-202，注册顺序敏感）：HTTPException、RequestValidationError（422 + PDF create 密码 / ai-chat 草稿正文**结构化脱敏**）、ACNR RegistryLockError/VersionNotFound/VersionInvalid、`EvidenceGovernanceError`（脱敏 4xx/5xx，**必须先于泛型 500 注册**）、`AuditChainError`（503 + 中文原因）、泛型 Exception。

请求命中路由前还要过 `route_index`：全仓 2551 条路由按 `path_format` 路径段建前缀树，一次请求只对"可能匹配"的几条调 `matches`（排在后面的接口原逐条扫描约 0.8ms）；`GT_ROUTE_INDEX=0` 可关，只在该 Starlette 0.52.1 校验版本上启用，路由表变更走 VersionedRoutes 版本号自动重建。

### 2.1 请求生命周期时序图（mermaid）

```mermaid
sequenceDiagram
    autonumber
    participant FE as 前端(Nginx反代)
    participant CORS as CORSMiddleware
    participant AV as AppVersionHeader
    participant BL as RequestBodyLimit
    participant GZ as OffloadingGZip
    participant OBS as Observability
    participant RW as ResponseWrapper
    participant RID as RequestID
    participant RL as LLMRateLimit
    participant AL as AuditLogMiddleware
    participant INF as InflightTracking
    participant RI as route_index 前缀树
    participant H as Router Handler
    participant DEP as deps.py门禁
    participant SVC as Service
    participant MDL as Model/PG
    participant BCH as audit_chain 与审计日志worker

    FE->>CORS: HTTP 请求
    CORS->>AV: 预检放行/附 CORS 头
    AV->>BL: 校验 Content-Length(≤850MB, 否则 413)
    BL->>GZ: 透传
    GZ->>OBS: 开始计时
    OBS->>RW: 透传
    RW->>RID: 注入 X-Request-ID(ContextVar)
    RID->>RL: LLM路径令牌桶限流(否则跳过)
    RL->>AL: 记录写请求上下文
    AL->>INF: in-flight +1
    INF->>RI: path 逐段查前缀树候选
    RI->>H: 逐条 matches 取第一条命中
    H->>DEP: Depends 链解析
    DEP->>DEP: JWT黑名单/SoD撤销→decode_token→查用户→require_*/set_rls_context
    DEP->>H: 注入 db(session)+user
    H->>SVC: 调 service
    SVC->>MDL: ORM 查询/写入 (RLS SET LOCAL app.current_project_id)
    MDL-->>SVC: 行数据
    SVC-->>H: 结果 dict/schema
    H-->>RW: 响应(2xx)
    RW->>RW: 包 {code,message,data}(>5MB/二进制/白名单不包)
    RW-->>GZ: 回程
    GZ->>GZ: ≥256KB 块在工作线程 gzip
    GZ-->>OBS: 记录耗时/慢请求告警
    OBS-->>AL: 真实响应状态码
    AL->>BCH: 异步写 logs/审计哈希链(Redis队列→worker落库)
    AL-->>RID: 回程
    RID-->>FE: 响应(+X-Request-ID/X-App-Version)
    INF->>INF: in-flight -1
```

---

## 3. 启动序列（startup_registry 单一真源）

### 3.1 导入期调优（main.py:7-54，先于任何路由模块 import）

1. 第三方库告警抑制（jieba pkg_resources / openpyxl 条件格式扩展）；
2. `sys.setrecursionlimit(10000)` —— FastAPI 每个 include_router 嵌套一层 merged_lifespan（约 950+ 层），lifespan 主体栈已 6000+ 帧，默认 1000、4000 都不够；
3. `configure_gc()`：gen0 阈值 700→10000（导入建约 83 万长寿对象，默认阈值会做约 8 次全量收集约 1.2s）；
4. `install_lazy_api_routes()`：`LazyAPIRoute` 把依赖分析/参数模型构造推迟到首次使用（2550 条路由子路由+include 双次构造共 5131 次 ≈ 5.9s，占导入 app.main 的一半）；仅 FastAPI 0.135.3 校验版本启用，`GT_LAZY_ROUTES=0` 关。

### 3.2 app 组装（main.py:151-231）

FastAPI(lifespan) → `install_deferred_docs`（生产/预发布不注册三个文档端点；开发环境自定义 async `/openapi.json`，schema 在工作线程单飞生成）→ `setup_tracing` → 异常处理器 → 10 中间件 → `register_all_routers(app)` → `install_route_index(app.router)`。

### 3.3 lifespan 启动任务清单（startup_registry.STARTUP_TASKS，冻结序列）

唯一真源铁律：G11 事故——main 与 registry 曾各有一份启动步骤且双向漂移，此后**禁止在 main.py 内联启动步骤**；测试用 `FROZEN_STARTUP_SEQUENCE_NAMES` / `assert_sequence_matches_frozen` 锁顺序与关键性。

| 阶段 | 任务 | 关键性 | 说明 |
|------|------|--------|------|
| bootstrap | setup_logging | critical | 结构化 JSON 日志 + request_id 链路 |
| bootstrap | verify_candidate_tree_identity | critical | 候选实例代码身份（GT_EXPECTED_CANDIDATE_TREE_OID） |
| migration | run_migrations | best_effort | `GT_BOOTSTRAP_DONE=1` 跳过（热重载不重跑迁移） |
| migration | migration_mark_complete | critical | 完整性核验不过即阻断启动 |
| infrastructure | acnr_redis_inject | critical | 向 ACNR epoch 注入 Redis 客户端 |
| handlers | register_event_handlers / register_a13_event_handlers / register_phase_handlers | critical | 业务事件 handler、A13、门禁规则（phase14/eqcr/cross_check/chain/round6/evidence/b60/ai_content/cross_module_conflict）+ 合并 stale/recalc/公式推送 handler |
| handlers | replay_startup_events | best_effort, singleton | **移出启动路径**：只排后台任务（实测前台跑一批 25 条就超 5s、PEL 积压 264 条时启动白等）；2s 后 `heavy_phase` 分批清 Redis Stream 积压，进度回写报告 |
| validation | validate_grammar_on_startup | critical | ACNR 语法校验 |
| validation | check_gin_index_status / check_libreoffice_health / validate_template_manifest / run_schema_drift_check | best_effort | GIN 索引构建态（INDEX_BUILDING 降级扫描）、LibreOffice 池、模板 manifest、schema 漂移（60s 超时，critical>0 → health degraded） |
| validation | validate_procedure_rollout_config | critical | `PROCEDURE_ROW_TASK_WRITE_MODE` 非法组合直接 `sys.exit(1)` |
| validation | check_attachment_security_gates | critical | 证据治理附件安全门禁启动自检 |
| seeds | seed_builtin_template_sets | best_effort, singleton | 内置模板集幂等 seed |
| caches | warm_render_caches | best_effort | RENDERER_DISPATCH / 程序表模板预热 |
| acnr | start_epoch_subscriber | critical | ACNR epoch pub-sub 订阅者 |
| acnr | acnr_invalidation_outbox_start | critical, singleton | ACNR 失效 outbox 派发器 |
| ai | recover_ai_chat_runs / run_ai_chat_health_check | best_effort | AI run 租约过期恢复重投 / 启动健康检查 |
| acnr | acnr_catalog_snapshot_gc | best_effort, singleton | 目录快照 GC（保留 10 版，删除失败如实标 failed） |
| **workers** | 19 个 worker + ImportJobRunner.run_forever（见 §4） | critical, 全部 singleton | 条件开关关闭的 worker 直接退出 |
| caches | warm_workpaper_sync_registry | best_effort, singleton | 事件恢复后 primary 独占预热，结束等空闲窗口 gc.freeze |
| caches | verify_lazy_routes | critical | 候选模式 ready 前**同步全量物化**失败即阻断；普通启动后台低强度验证 |
| caches | prewarm_openapi_schema | best_effort, singleton | 开发环境后台预生成 |
| finalize | install_sigterm_handler / print_ready | critical | SIGTERM→drain；打印 Ready |

执行器语义：串行、无 DAG/并行/自动重试；critical 失败记录后**上抛终止启动**；best_effort 失败仅记录继续；singleton 任务在热重载交接（reload_handoff）中本进程非 primary 时记 `deferred`，成为 primary 后按原顺序后台补跑并回写报告。`startup_report_as_dict()` 输出脱敏报告（password/token/连接串/Bearer 五类正则 `[REDACTED]`，详情截断 500 字符）。

### 3.4 /api/health 与 startup 字段

health.py 返回：`status(healthy|degraded|unhealthy)`、`services{postgres,redis}`、`redis` 详情、`migration{applied_count,disk_count,pending_versions,failures,complete}`、`schema_drift{count,critical_count,items}`、`audit_chain{unacknowledged_forks,quarantined_entries,dead_letter_entries}`（300s 进程级缓存；未知不伪装成 0）、**`startup`（startup_registry 快照：status=complete|not_run + tasks[] + failed/skipped/deferred 清单，只作可观测暴露、不参与 status 判定）**、`audit_log` 失败累计、`events` 补拉可用性、`capacity`（db_pool/event_loop/libreoffice/bulk_import/slots/durable_queues 只读快照）、`gc` freeze 报告、`reload`（mode/primary/last）、`candidate_tree`。
503 判定：PG 或 Redis 不可达；degraded（仍 200）判定：迁移未完成/有 pending/有失败、critical 漂移（orm_extra/enum_mismatch/checksum_drift/scan_failure）、审计链分叉/隔离/死信、reload 降级、审计日志写入失败累计>0。

### 3.5 启动序列图（mermaid）

```mermaid
sequenceDiagram
    autonumber
    participant UV as uvicorn 导入期
    participant MR as main.py
    participant LF as lifespan
    participant SR as startup_registry
    participant PG as PostgreSQL
    participant RD as Redis
    participant WK as workers(asyncio.Task)

    UV->>MR: import app.main
    MR->>MR: setrecursionlimit(10000)→configure_gc→install_lazy_api_routes
    MR->>MR: FastAPI()+tracing+异常处理器+10中间件
    MR->>MR: register_all_routers(5分组)→install_route_index
    MR->>LF: lifespan 进入
    LF->>SR: run_startup_tasks(StartupContext)
    SR->>SR: bootstrap: 日志/候选身份
    SR->>PG: run_migrations(V*.sql, advisory lock GTMIG)
    SR->>SR: migration_mark_complete(核验不过即阻断)
    SR->>RD: acnr_redis_inject
    SR->>SR: 注册事件/门禁/公式推送 handler
    SR->>RD: replay_startup_events→仅排后台drain(2s后分批)
    SR->>PG: 漂移检测/GIN状态(60s超时)
    SR->>SR: 门禁/附件安全自检(critical)
    SR->>RD: start_epoch_subscriber + acnr失效outbox派发器
    SR->>WK: 19 worker + ImportJobRunner(singleton, 条件开关)
    SR->>SR: warm_workpaper_sync_registry→verify_lazy_routes→prewarm_openapi
    SR->>SR: install_sigterm_handler→print_ready
    SR-->>LF: 报告快照(供 /api/health startup)
    LF-->>UV: yield → 开始 accept 流量
    Note over SR,WK: 关闭阶段: handoff预drain检查→close_all(SSE)→drain(in-flight归零,≤30s)→stop_event→停ACNR订阅/派发器→cancel workers→dispose_engine
```

---

## 4. Worker 全景表（25 文件）

启动方式统一为 `async def run(stop_event)`，由 startup_registry worker 段 `asyncio.create_task` 拉起（全部 singleton，热重载时推迟到 primary）。心跳统一走 `worker_helpers.write_heartbeat`（Redis `worker_heartbeat:{name}` TTL 60s，供 EventCascadeHealthService 探活）。

### 4.1 由 startup_registry 启动的 20 个

| Worker | 职责 | 周期 | 锁/开关 |
|--------|------|------|---------|
| sla_worker | SLA 超时升级 + 24h/8h 黄橙前置预警（IssueTicket.due_at，Redis 幂等键 TTL 24h） | 主检查 900s / 心跳 30s | 无选主（代码 TODO 注明应接 @with_leader_lock） |
| event_loop_lag_worker | 事件循环调度延迟采样 → Prometheus/进程快照 | 1s（绝对目标时刻，长阻塞后跳点不忙补） | 无 |
| capacity_queue_worker | 耐久队列（platform_jobs/ai_task_items）深度/排队年龄采样；读不到绝不发布成 0 | 15s | 无；health 只读快照 |
| import_recover_worker | 导入中断恢复（ImportJobRunner.recover_jobs） | 30s | 受 `LEDGER_IMPORT_IN_PROCESS_RUNNER_ENABLED` |
| outbox_replay_worker | import_event_outbox + formula_runtime_outbox 重放（发布 formula_runtime.* SSE）；消费记录清理 | 基础间隔配置+指数退避+jitter | `_supervise_worker` 监督：意外崩溃/return 有限退避重启（唯一使用监督器的 worker） |
| audit_log_writer_worker | Redis List RPOP 批量审计日志 → **哈希链落库**（entry_hash 链式、脱敏、隔离区 quarantine、重试 3 次告警、死信） | 队列消费 | audit_chain/worker.py 语义 |
| budget_alert_worker | 工时预算 80%/100% 预警（PM+signing_partner） | 86400s | 幂等键 budget_alert:{pid}:{threshold}:{YYYYMMDD} |
| dataset_purge_worker | 每日 03:00 清 superseded 数据集（每 (pid,year) 留 3 个，物理 DELETE + REINDEX CONCURRENTLY） | 每日 03:00 | 无 |
| staged_orphan_cleaner | staged>24h 且导入 job 已终态的孤儿 dataset 清理 | 3600s（首次延迟 300s） | 无 |
| export_cleanup_worker | storage/exports/*.zip >24h 清理 | 3600s / 心跳 30s | **leader lock**（try_acquire_leadership, TTL 90s），心跳全副本写 |
| time_machine_cleanup_worker | 时光机快照 >7 天清理（启动若距上次>48h 立即跑） | 86400s（03:00 附近） | 无 |
| procedure_dispatcher_worker | 程序行任务有序 outbox 投递（claim→SSE broadcast_raw） | 空闲 2s / 有事件 0.05s 连拉 | 受 `PROCEDURE_TASK_DISPATCHER_ENABLED`；DB claim |
| invalidation_dispatcher_worker | wp_visibility epoch 失效：subscriber(psubscribe 立即淘汰本地 epoch) + publisher(轮询 wp_visibility_invalidation_outbox → fan-out 项目 channel) | publish 1s / 重连指数退避 ≤30s | 受 `VISIBILITY_INVALIDATION_DISPATCHER_ENABLED`；Redis 永不改变授权结果（DB epoch ≤1s 安全网） |
| knowledge_ocr_worker | 知识库扫描件后台 OCR（claim_next 行认领 → process → 写回正文） | 30s 轮询 + `wake()` 立即处理 | 行认领互斥；受 `KNOWLEDGE_OCR_WORKER_ENABLED` |
| ai_task_worker | 耐久 AI 批任务（附注预填/底稿复核）：目标 baseline 复核（AiTaskTargetStale）+ 逐项事务 | 轮询 + wake | DB 租约围栏（claim/renew/finish），重启自动接管 |
| platform_job_worker | 通用耐久任务（首个对象 bulk-tab import）：进度持久化 + platform.job.updated SSE | 1s | DB claim + lease 300s + attempt fence |
| oo_apply_redrive_worker | OO→HTML apply 中断重驱（一轮一条，走与回调同一入口 attempt=2） | 60s | **leader lock**（TTL 120s） |
| consol_operation_worker | 持久合并 operation 执行（V240）：execute_claim + 执行结果 event_bus 广播 | 0.5s poll + 20s lease 心跳 | **leader lock**（TTL 3s）+ DB claim/lease 为执行权真源 |
| log_retention_worker | 登录日志 180 天 / 操作日志 365 天保留期清理（每表批 5000，应用层算 cutoff 兼容 SQLite） | 86400s | ⚠️ docstring 声称 leader lock，实测未调 try_acquire_leadership（文档漂移点） |
| ImportJobRunner.run_forever | 账表导入主 runner（in-process 模式） | 常驻队列 | 受 `LEDGER_IMPORT_IN_PROCESS_RUNNER_ENABLED`（skip_condition） |

### 4.2 目录中未由 lifespan 启动的 5 个

| 文件 | 说明 |
|------|------|
| import_worker.py | 独立进程入口 `python -m app.workers.import_worker`（SIGTERM/SIGINT→stop_event 协同停机，Windows 回退 signal.signal） |
| qc_rating_worker.py | QC 评级月度快照（每月 1 日凌晨，每小时检查一次日期）——**未挂载**到 startup_registry（休眠保留） |
| reviewer_metrics_worker.py | 复核人指标日快照（凌晨 0 点，每小时检查一次）——**未挂载** |
| _leader_lock.py | 选主锁实现：Redis `SET worker_leader:{key} NX PX ttl`（TTL 默认 60000ms，实例 UUID 前 8 位）→ Redis 不可用降级 `pg_try_advisory_lock(hash)`；`with_leader_lock` 装饰器 |
| worker_helpers.py | write_heartbeat（Redis TTL 60s，last_heartbeat/pid/version/hostname） |

选主锁语义（zero-downtime-deployment Component 9）：防脑裂 TTL 必须 > 单轮任务最长耗时；Redis 与 PG 全不可用则**本轮跳过**（保守）。startup_registry 中 TODO 明示：仍需 in-process 的 worker（sla/outbox/cleanup）每轮应先 try_acquire_leadership——目前仅 3 个 worker 接线（export_cleanup / oo_apply_redrive / consol_operation）。

---

## 5. 事件驱动机制全景

四层结构：**进程内 EventBus（含 Redis Stream 持久化）→ DB outbox（三类）→ Redis pub/sub 失效通道 → SSE 推送前端**。

### 5.1 进程内 EventBus（services/event_bus.py，813 行）

- `publish/subscribe` + **debounce 500ms** 去重缓冲；handler 表 `dict[EventType, list[handler]]`。
- 发布同时 XADD Redis Stream **`audit:events`**（MAXLEN 10000），payload 以 `payload_json` 字段存**完整 EventPayload canonical JSON**（旧扁平四字段降级重建路径保留）；消费组 `event_handlers`，consumer 名 `worker-{pid}`（原全进程共用 worker-1 导致 PEL 条目无人认领的修复）。
- 重启恢复已**移出启动路径**：启动只排后台任务（2s 延迟错峰），`drain_pending_events_in_background` 分批 25 条，PEL 空闲 >60s 才认领；进度回写启动报告 + `/metrics`。
- `YEAR_SCOPED_EVENT_TYPES`：发布方漏传 year 时按项目审计年度补齐；守卫测试现算全仓订阅者防覆盖面缩水。
- `RAW_EVENT_REPLAY_DEGRADED`：40+ 种 raw 事件（SSE 直发、无 typed replay 保证）显式清单，前端重连随 `transport.recovered` 下发，消费者走全量刷新。

### 5.2 三类 DB outbox

| Outbox | 表/服务 | 消费者 | 语义 |
|--------|---------|--------|------|
| import_event_outbox | ImportEventOutboxService | outbox_replay_worker + 启动重放（limit 100, max_attempts） | 失败保留 pending/attempts，指数退避 |
| formula_runtime_outbox | services/formula_runtime/outbox | outbox_replay_worker（恒轮询） | 业务 stale 已在主事务触发，此处只补发 `formula_runtime.*` SSE |
| 程序行任务 outbox | ProcedureDeliveryDispatcher | procedure_dispatcher_worker | 有序投递；开关关闭时保留事件不消费 |

另有 ACNR 失效 outbox（见 5.4）与 wp_visibility 失效 outbox（见 5.5），共同模式：**业务变更同事务写 outbox 行 → commit 后独立派发器投递 → 失败只重试不回滚业务**。

### 5.3 SSE 推送

- 端点 `/api/projects/{project_id}/events/stream`（routers/events.py）：`get_current_user_sse`（Authorization Bearer 优先、原生 EventSource `?token=` 回退）+ `check_project_access`（越权 403 脱敏，先校验后建流）；typed 事件帧带 `id:`（Redis stream id，供前端断线 `?since=` 补拉）；连接注册进 `sse_registry`（drain 时收 `server_draining` 后关闭触发重连）。
- 前端收敛（architecture.md）：每 projectId 一条 fetch-based SharedConnection，`subscribeProjectEvent` fan-out + 引用计数；native EventSource 无法设 Authorization 头是 fetch-based 的根因。
- EventBus 内 `broadcast_raw` 直接推 SSE 队列（不进 audit:events，replay 降级清单管理）；per-project SSE 订阅数上限（SSESubscriptionLimitReached）。

### 5.4 ACNR epoch 失效（列机制）

- ACNR = Address Coordinate & Naming Registry（地址坐标与命名注册表，35 文件：catalog/resolver/grammar/overlay/manifest/snapshot_lifecycle_lock/project_registry_lock 等）。
- 分布式缓存 epoch：Redis Key `acnr:epoch:{project_id}` INCR 单调递增 + pub-sub channel `acnr:invalidate:{project_id}`；startup 任务 `start_epoch_subscriber` 订阅通配 → 清本地缓存回调；断连指数退避（5/10/20/30s）重连后清全部；**轮询兜底 60s** 对比本地 vs Redis epoch；Redis 不可用 → epoch=0 每次重建 + fallback metric。
- `acnr_invalidation_outbox` 表 + InvalidationDispatcher（启动 singleton）：enqueue 与业务变更同事务；派发批 50、间隔 2s；同事务 increment_epoch + mark dispatched，**广播在 commit 之后**（避免回滚后广播虚假失效）；连续失败 ≥10 次进死信（保留供排查），已投递行 7 天 prune。

### 5.5 wp_visibility 失效 dispatcher（invalidation_dispatcher_worker）

- subscriber：psubscribe 全项目失效 channel → `PersistentEpochCache.invalidate(project_id)` 立即丢弃本地 epoch 新鲜度 → 下次请求重读 DB epoch → **撤权 ≤1s 收敛**。
- publisher：轮询 `wp_visibility_invalidation_outbox`（`_bump_epoch` 在权限/委派事务内写入）→ `publish_pending` fan-out 到各项目 Redis channel（自有 session，间隔 1s）。
- 降级铁律：Redis 不可得时 publish 返回 0（no-op），subscriber 断连指数退避重连；正确性不依赖 Redis——**DB epoch ≤1s 安全网兜底 fail-closed，绝不 stale-allow**。
- 撤权一致性（architecture.md）：权限/委派/history/scope/角色变化必须与持久 policy epoch + invalidation outbox **同一事务**提交；Redis 只做提交后 fan-out。

---

## 6. 权限与门禁模型

### 6.1 角色清单

- 系统角色 `UserRole`（8 值，与 PG enum userrole 对齐）：**admin / partner / manager / auditor / qc / eqcr / readonly / site_lead**（site_lead 为 V206 补齐的库侧既有值）。
- 项目角色 `ProjectUserRole`（6 值）：partner / manager / auditor / qc / eqcr / readonly。
- 项目权限级别 `PermissionLevel`：**edit(3) > review(2) > readonly(1)**（PERMISSION_HIERARCHY）。
- permissions/permission_matrix.py：5 审计角色（assistant→auditor、manager、partner、qc_partner→qc、eqcr）`can(role, action, resource, context)` 为**后端安全边界单一真源**；前端 usePermissionMatrix 仅 UX 镜像。operation codes（wp:edit / wp:review / report:sign / note:edit / project:view / archive:manage…）与 permission_matrix_service 同源；角色别名归一化下沉到 service 层（6 处查表点同一对象）。

### 6.2 JWT 认证链（core/security.py + deps.py）

1. `HTTPBearer` 提取 token → **黑名单检查**（Redis，`is_token_blacklisted`；Redis 不可用降级跳过不阻断）→ **SoD 撤销检查**（`sod_revoke:{user_id}`，角色变更后旧 token 失效；项目级撤销键未接线，注释明示）；
2. `decode_token`（HS256, jose）：sub=user_id、type=access、jti（access 默认 1440min=24h，refresh 30 天；短任务可用 expires_delta 独立短令牌）；
3. 查库校验 `is_active && !is_deleted` → 401；
4. 变体：`get_current_user_stream`（流式/文件响应在发送响应体前归还 DB 连接）、`get_current_user_sse`（header 优先 + query token 回退）；
5. 密码 bcrypt（cost 12，72 字节截断）。

依赖工厂族（deps.py，847 行）：
- `require_role([...])`：系统角色白名单；
- `require_project_access(min_permission)`：admin 跳过+RLS；成员行 `project_users.permission_level` 直接查库（**权限缓存已移除**，partner-manager-edit D3）；部门负责人只读兜底（dept_head_visible_project_ids，仅 readonly 不给写）；归档项目 423（PROJECT_ARCHIVED）；**工厂调用期硬校验 level 名（fail-closed）**——曾有 4 个写端点拼错 "editor"/"member" 静默降级为 0 门禁失效；
- `require_operation(operation)`：权限矩阵 + 归档 423（`_OPERATIONS_ALLOWED_ON_ARCHIVED` 仅 project:view/archive:manage）+ 成员 readonly 判定（R3：原先只看矩阵，改路径 id 即可跨项目写）；
- `require_wp_edit_permission / authorize_wp_edit / authorize_wp_read`：角色能力（permission_service.Permission.WORKPAPER_WRITE，qc/readonly 403）→ admin 全局 → partner 仅自己名下项目 → 其余须成员行 edit/readonly；
- `check_consol_lock`：合并锁 423（反查 project_id 失败放行不误拦 EH4）；
- `get_visible_project_ids / readable_project_ids / get_user_scope_cycles`：项目/循环两级可见集（scope_cycles 空集 = 什么都不给，`is not None` 过滤语义）；
- RLS：`set_rls_context` → `SELECT set_config('app.current_project_id', :pid, true)`（SET LOCAL 语义，事务末自动清除；admin 用 SECURITY DEFINER 函数跨项目聚合）。

### 6.3 wp_visibility fail-closed 可见性（services/wp_visibility/，22 文件）

- 可见集唯一公式：**`(Delegated_Set ∪ History_Set) ∩ scope_cycles`**（Req 5.3）。
- access_kind 7 种：admin / supervisor_scope（Admin/Supervisor 显式 grant）/ lead / assignee / reviewer（当前委派）/ lead_history / row_history（不可变快照 `workpaper_delegation_history`，staff 重绑/task 重派不影响历史归属）；每个独立身份产出且仅产出一个已登记 kind，未登记 kind 丢弃（5.15）。
- 查询工程：单次 UNION ALL 无 per-workpaper N+1；scope 空集直接返回空可见集**绝不回退循环级**；查询异常 fail-closed 返回空可见集绝不 500。
- enforcement：列表 / render-config / checklist / download / attachment / OnlyOffice 全部服务端强制（不能靠前端隐藏）；未委派资源统一 **404**（不区分不可见原因，防信息泄露）；仅因 history 可见 → readonly Current_Version。
- 生命周期：`_bump_epoch` 与委派变更同事务 → outbox → invalidation_dispatcher_worker（≤1s 收敛）+ epoch_cache DB 安全网；`role_classifier / effective_scope / wp_bound_gate / program_row_guard / editor_security`（OO 签名令牌恒 fail-closed）等各司其职。

### 6.4 gate_engine（services/gate_engine.py，统一门禁引擎）

- 四类门禁 `GateType`：submit_review（提交复核）/ sign_off（签字）/ eqcr_approval / export_package，提交复核/签字/导出三入口统一走 `GateEngine.evaluate()`。
- 规则模型：`GateRule.check()→GateRuleHit(rule_code, error_code, severity blocking/warning/info)`；`not_executed()`（异常/数据取不到）**不放行**——observe 模式降为 warning、enforce 为 blocking（ADR-CCN-07，enforce 下可逐项确认 gate_acknowledgement）；`not_applicable()`（结构性不适用）恒 warning。
- 规则注册表 `rule_registry`：启动任务 register_phase_handlers 注册 phase14/eqcr/cross_check/consistency/round6/evidence/b60/ai_content/cross_module_conflict 各族规则（QC 28 条、SoD 职责分离等）。
- 结果 `GateEvaluateResult{decision: allow/warn/block, hit_rules, trace_id}` → trace_event_service 留痕（操作留痕/职责分离，Phase 14）。

---

## 7. 可观测与优雅停机

### 7.1 OpenTelemetry（core/tracing.py）

- `setup_tracing(app)`：instrument **FastAPI / asyncpg / redis / httpx** 四层，产生后端→PG→Redis→vLLM 贯穿 trace；httpx 走 W3C TraceContext header 注入（与 trust_env=False 互不干扰）。
- `OTEL_ENABLED=False`（默认）时整个 setup 为 no-op 零开销；SDK 未安装优雅降级；exporter 支持 otlp/grpc 与 console 兜底。

### 7.2 Prometheus /metrics（main.py:174-184 + platform_metrics.py）

- 合并三个 registry：默认 registry + ledger_import.REGISTRY + ai_chat.AI_CHAT_REGISTRY；prometheus_client 未安装返回占位文本。
- 平台级指标：`platform_event_loop_lag_seconds/_max/_observation_seconds`（直方图 buckets 1ms~5s）、`platform_durable_queue_depth{queue,status}`、`platform_durable_queue_oldest_age_seconds{queue}`；**采样失败绝不发布 0**（保留上次已知值 + available=false + stale 判定 60s）。
- 其他来源：db_pool_metrics（InstrumentedAsyncAdaptedQueuePool：容量/持有时长/获取等待/超时）、LibreOffice 池、bulk_tab 导入容量、capacity_slots（LLM/OCR 通道排队在飞）、event_bus 重放报告、审计日志失败累计。/api/health 的 `capacity` 字段聚合同一批只读快照（health 请求内不扫任务表、不执行外部探针）。

### 7.3 优雅停机（graceful_shutdown.py + main.py lifespan 关闭段）

SIGTERM 流程：
1. handler：`shutdown_state.start_draining()` → readyz 立即 503（停止接入新流量）；
2. lifespan 关闭段：若非热交接路径 → `PRE_DRAIN_DELAY`（默认 2s）→ `sse_registry.close_all()`（向所有 SSE 连接收尾/发 server_draining，触发客户端重连到新实例）；
3. `drain_http_requests(GRACEFUL_SHUTDOWN_TIMEOUT=30s)`：等 `inflight_counter.value()` 归零（探针 /livez /readyz 不计数；SSE 单独子计数不阻塞"真空闲"判定）；
4. `stop_event.set()` → 停 ACNR epoch subscriber → 停 ACNR invalidation outbox dispatcher → 逐个 cancel worker task（CancelledError 吞掉）→ `dispose_engine()` 释放连接池。
配置可调：`GRACEFUL_SHUTDOWN_TIMEOUT` / `PRE_DRAIN_DELAY`；Windows 回退 `signal.signal`。

### 7.4 reload_handoff（热重载交接）

- `backend/reload_supervisor.py` 起的每个 worker 带六个交接事件（ready/stop/handoff_stop/primary/primary_ready/primary_failed）+ 候选树身份；状态文件 `GT_RELOAD_STATUS_FILE` 供 /api/health 的 `reload.last`。
- 三模式：**standalone**（首次启动/测试，全部任务照常）；**overlap**（热交接候选：`StartupTaskSpec.singleton` 的任务——19 个 worker、迁移后的事件重放、seed、OpenAPI 预热等——在本进程成为 primary 前不执行，报告记 deferred，成为 primary 后按原顺序后台补跑回写报告）；**never**（`GT_NEVER_PRIMARY=1` 供测量实例，永不执行 singleton）。
- 候选实例在 ready 前必须**同步全量物化 lazy routes**（verify_lazy_routes critical），并做代码树身份校验（candidate_identity，`GT_EXPECTED_CANDIDATE_TREE_OID`）；启动任务与 worker 还要过 `startup_candidate_gate` 的候选门禁适配层。
- 关闭阶段通过 `handoff_pre_drain_complete()` 与普通 SIGTERM 共用 lifespan：热交接时 reload_supervisor 已完成"停 accept → 关 SSE → 0.5s grace"，lifespan 跳过重复的 PRE_DRAIN_DELAY 与第二次 close_all。

### 7.5 审计链与证据治理（fail-closed 语义）

- **audit_chain/**（8 文件）：`head.append_entry` 为唯一写入内核——同一事务内稳定链锁（PG `pg_advisory_xact_lock(hashtextextended('audit_chain:'||key,0))`，按 `project:{pid}` / `__global__` 分链）、链尾惰性初始化、绕过检测（AuditChainBypassed）、v2 哈希写入、链尾推进；**任何读取/校验错误向上抛，绝不退回创世哈希继续写** → `AuditChainError` 由专属处理器转 503+中文原因。forks 扫描分叉/多创世根/成环 + 确认 ack；verify 全链校验；lock_order 约束链锁与业务 advisory lock 顺序。写路径经 audit_log_writer_worker 批量落库（entry_hash 链式、隔离区、死信）。health 直接消费 blocked_chains/quarantine/dead_letter（未知不伪装 0）。
- **evidence_governance/**（38 文件）：strangler facade，**只允许委托 8 个既有引擎**（Attachment/OCR/KnowledgeIndex/AiContentLog/ACNR/StalePropagation/Deliverable/Archive），CI `check_evidence_no_fork.py` 强制。frozen_contracts 冻结契约 v1.0.0：API 根 `/api/projects/{pid}/years/{year}/evidence`、写命令 `Idempotency-Key`、乐观并发 `If-Match`、canonical JSON + 小写 SHA-256、稳定错误码（design §7.2 对应 HTTP 状态）。上传隔离区：`ATTACHMENT_QUARANTINE_ROOT` 必须在任何 Storage root 之外，持久磁盘隔离（生产默认 True）+ TTL 24h reaper 加密擦除；`attachment_security_gates` 启动自检为 critical 任务；`EvidenceGovernanceError`（如 SCOPE_NOT_FOUND_OR_FORBIDDEN）→ 脱敏 4xx/5xx。

### 7.6 ACNR 注册与 epoch 缓存失效（机制层，按任务要求不深入）

- 目录注册：catalog/resolver/grammar（启动校验 critical）/manifest/overlay（项目级覆盖）/project_registry_lock（RegistryLockError → 专属异常处理器）/snapshot_lifecycle_lock/catalog_snapshot_gc（启动 best_effort，保留 10 版，删除失败如实标 failed）。
- epoch 失效：见 §5.4（Redis INCR + pub-sub + 60s 轮询兜底 + outbox 派发器三通道）。

---

## 8. domain-boundaries.json（域划分）

实测 **22 个域**（schema_version 1，每域 paths + may_depend_on 依赖白名单）：
`core / events / auth / projects / four-table / workpaper-rendering / workpapers / formula / reports / notes / import-export / ai / evidence / procedures / consolidation / qc-review`（16 业务域）+ `backend-routers / backend-services / backend-workers`（3 后端分层域）+ `frontend-shell / frontend-shared / frontend-features`（3 前端分层域）。
要点：core 是唯一无指向自身约束的基础域（may_depend_on 9 域不含 qc-review/backend-workers）；events 域收口所有 event/outbox/dispatch 命名模式；formula 与 workpapers、notes 是依赖扇出最大的域（formula 依赖 15 域）；backend-workers 反向依赖几乎所有业务域（合法，因其是调度层）。该文件与 `core/worker_wakeup.py`、`core/typed_event_dispatch.py` 的注释相互印证：域门禁（forbidden_edge）已经实际驱动过代码搬移。
（任务口径"11 个域"与实测不符；11 是 architecture.md 中 router_registry 旧业务分组数。）

---

## 9. 观察到的风险/漂移点（实证）

1. **log_retention_worker docstring 与实现漂移**：声称 leader lock 但未调用 try_acquire_leadership（实测 grep 仅注释命中）；多副本下每日清理可能重复执行（幂等删除本身无害，但与文档不符）。
2. **qc_rating_worker / reviewer_metrics_worker 挂空**：run() 导出但无任何调用方（实测 grep 全仓无 import），月度 QC 快照与复核人指标快照当前不会生成。
3. **README / architecture.md 规模数字滞后**（迁移版本、路由数、worker 数、中间件数），以本简报 §0 为准。
4. **worker 选主接线不全**：startup_registry TODO 自认 sla/outbox/cleanup 等仍需接 @with_leader_lock；当前多副本部署下这些 worker 会重复跑（Redis 心跳/幂等键缓解但不消除）。
5. **core 文件计数口径**：基线 42 vs 实测 39 个 .py（差异或为非 py 文件/统计口径）。
6. import_worker（独立进程模式）与 in-process ImportJobRunner 双轨并存，受同一开关约束，部署矩阵需注意不要双跑导入。

---

## 10. 一页结论

- 平台是"**单一 FastAPI 进程 + lifespan 内 async worker 编队**"形态：无外部队列中间件，耐久性靠 PG outbox/claim+lease，多副本安全靠 Redis/PG 选主锁与行认领，事件无损靠 Redis Stream + outbox 双通道。
- 启动可靠性工程非常重：冻结序列 + 关键性分级 + 脱敏启动报告 + 候选树热交接 + lazy route/deferred docs/GC freeze 三件套，共同把 2500+ 路由的导入/首请求成本压到可部署水平。
- 安全边界收敛在三个单一真源：`permission_matrix.can()`（操作级）、`deps.py assert_project_permission`（项目级+RLS）、`wp_visibility.visibility_query`（底稿级 fail-closed），配合 gate_engine 在四个业务出口做规则化门禁。
- 可观测闭环完整：/api/health（13 字段含 startup/capacity/reload）+ /metrics（三 registry 合流）+ OTel（默认关闭）+ 审计链健康直连 health degraded 判定；所有"未知"状态都被显式表达而非伪装成健康。

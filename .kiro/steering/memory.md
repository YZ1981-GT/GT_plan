---
inclusion: always
---
# 持久记忆

每次对话自动加载。详见 `#architecture` / `#conventions` / `#dev-history`。
**保持本文件 ≤ 300 行**：完成事项 → dev-history / INDEX.md / git 历史；技术决策 → architecture；规范铁律 → conventions。
精简归档历史（含 V3/附注/合并 A-P 系列详细 sprint 日志）见 `git show <旧commit>:.kiro/steering/memory.md` + `docs/proposals/` + `.kiro/specs/INDEX.md`。

## 用户偏好

- 语言中文；本地优先轻量方案；启动 `start-dev.bat`（后端 9980 + 前端 3030）；打包 `build_exe.py`（PyInstaller 不要 .bat） **输出与执行控制铁律（反复强调）**：分步输出，一次不要太长，大改动拆小批次；**但要连续做完整个任务直到完成，不要每段都停问**（分步 ≠ 频繁征求确认，只在真正需决策时停）；用户要求“直接开干”时**不用工作流，主会话直接读写与验证**，同时允许自动调用子代理和 MCP 辅助并行调查/复核
- **tasks.md `*` 标记任务也要做**：run-all-tasks 时 `*` 可选任务也必须做完，除非用户明确说跳过
- **任务标记不能假绿**：标 completed 必须有实际代码+测试通过证据；外部依赖/待环境如实标 `[ ]*`，用"代码已改但未实测"措辞
- **彻底解决不绕开**：错误必复现+定位根因+修主代码+加防御测试，绝不"换参数避开" **触类旁通 grep**：发现一处反模式立即 grep 全仓找同类一次修完
- **改动前先 spec 三件套**：>500 行文件 / 3+ 组件 / 跨前后端 = 先写 spec
- **spec 设计阶段必做"现状 grep 确认"**（G spec 复盘教训）：每项改进先确认迁移/端点/依赖 spec 是否已有产物；外部依赖标明降级方案+切换点；`*` 评估任务在设计阶段直接做 ROI 判断（列改动文件数/收益/风险）
- **spec 三件套膨胀控制**（pm-edit-permission 复盘）：任务按交付单元合并（110→40~50）；验收记录用聚合摘要不逐条展开；需求与设计禁互相复述（三件套 ≤1500 行）；端点权限测试设计阶段规划表驱动；迁移号实施时动态取；推送在 worktree 内完成——详见 #conventions §Spec 三件套膨胀控制
- **改动后必 Playwright 实测**：getDiagnostics 过 ≠ 运行时无错
- **UI 全中文化**：所有用户可见文本中文（技术术语 SQL/PDF/LLM/API/UUID/CAS/编号 保留英文）；不接入 i18n 硬编码 + ESLint 卡点
- 功能收敛停加新功能，核心 6-8 页做到极致，空壳标 developing；前后端必须联动；删除二次确认+先进回收站；一次性脚本用完即删；🔴 **临时产物一律放仓库根 `tmp_<任务名>/`**（用户 2026-10-26：一次性脚本 / 探针输出 / 截图 / 变异备份 / 验证 worktree 都放这里，`tmp_*` 已 gitignore；仓库外读写要用户逐次确认 ⇒ 不再用 `C:\…` 临时目录，此前「放仓库外 / 放 C 盘、不放 D 盘」的写法（含已生成工作流的步骤提示）作废；worktree 里的 node_modules 联接用完即 `cmd /c rmdir`，变异备份存该目录、别在源文件旁留 `*.mutbak`（他会话按仓库根 rglob 还原））
- **文档/文件夹级 LLM 对话是最实用核心功能（2026-05-31 用户强调）**：平台任意文档/文件夹都能发起 AI 对话，自动注入当前文档+关联知识库（同行业/同模板/同科目）作 RAG 上下文；把知识库从"存文件"变"随时可问的专家"；详见 `docs/proposals/global-modules-status-and-improvement-2026-05-31.md` §二十二（spec 名 `doc-level-ai-chat`）
- git 单 commit 提交所有变更；**push 前必先 fetch 同步**（stash → fetch --prune → 评估 ahead/behind → 决策 → pop → commit/push）
- 🔴 **不要新建分支**（用户 2026-10-25）：工作直接提交并推送到当前分支 `spec/disclosure-note-doc-upload-and-batch-fill`（仍不直推 main）；一周以内的分支都合进当前分支后删掉，**一周以上的旧分支不动**（当天误删过 30 本地 + 33 远端旧分支，已按备份 `C:\Users\Administrator\gt_branch_backup\` 原样恢复、被连带关闭的 9 个 PR 已重开）；主工作树有并发会话的脏文件时 pre-push 拒推 ⇒ 用临时分离头 worktree 推 `HEAD:<当前分支>`（钩子对分离头跳过检查，推前手工跑 `backend/scripts/check/check_staged_tree_self_consistency.py`）；GitHub 默认分支实为 `master`；🔴 远端 `dev1.0` 是他人（GitHub `Gwei123-tech`）2026-10-27 10:45 建的版本号标记分支（指向 709b21275 = main + 9 个提交，从当前分支该时点切出），**不在「一周内合并后删除」范围**，未经用户指示不改、不删、不往里推；🔴 **推送必须标版本号和主要变动**（用户 2026-10-27，pre-push 强制，分离头 worktree 推送也查）：`python <主工作树>/.git-hooks/push_version.py push -c "主要变动一" -c "主要变动二" [--branch <远端分支>]` —— 自动 fetch、取下一个 `v1.0.N`（远端 dev1.0 = 1.0；`--bump minor/major` 升次 / 大版本）、在 HEAD 打附注标签（「主要变动：」要点 + 自上一版本以来的提交清单）、`--atomic` 推分支和标签，推送失败删掉本地标签；`--dry-run` 预览、`list` 看历史版本。手工推须 `git push --atomic origin HEAD:refs/heads/<分支> refs/tags/vX.Y.Z`（附注标签、打在推送的最新提交上、大于远端最大版本，说明含「主要变动：」+ 每条 ≥4 字的要点）；不带新提交的推送（新建分支指向已有提交、删分支）不要求。改钩子源后跑 `.git-hooks/install.ps1`（同时复制 push_version.py 进 `.git/hooks/`）
- 提建议前先验证不引用过时记录；完整复盘诚实暴露问题不粉饰；PDCA：建议→spec→实施→复盘；5 角色轮转（合伙人/项目经理/质控/审计助理/EQCR）
- 目标并发 6000 人；底稿编码致同 2025 修订版（`backend/data/wp_account_mapping.json` 206 条 v2025-R5）
- 审计循环代号：A 报表/调整 / B 控制了解 / C 控制测试 / D 销售收入 / E 货币资金 / F 采购存货 / G 投资 / H 固定资产 / I 无形资产 / J 职工薪酬 / K 管理 / L 筹资 / M 股东权益 / N 税费 / S 专项

## 环境配置

- Python 3.12（仓库根 `.venv`）/ Docker / PG 16 / Redis 6379；后端 9980 / 前端 3030 / vLLM 8100；DB 名 `audit_platform`；测试用户 admin/admin123；🔴 浏览器实测 / 探针一律用 `http://127.0.0.1:3030`（`localhost` 每个新连接多等约 300ms，整页慢 1.5~2.5 秒；`platform-perf-hotspots` 任务 12）；🔴 内网地址（本机 `http://192.168.20.60:3030`）走 http 不是安全上下文：浏览器不给 `navigator.locks` / `crypto.randomUUID` / `crypto.subtle` / `navigator.clipboard`（2026-10-31 实测）⇒ 前端用到它们要有回退（UUID 用 `utils/uuid.newUuid`），改动后在内网地址再测一遍；现存没回退的调用点见 spec `workpaper-multi-window-lock-gaps` design §5
- **venv 路径**：backend cwd 用 `..\.venv\Scripts\python.exe`；仓库根 cwd 用 `.venv\Scripts\python.exe`（勿混）
- Docker 容器：`audit-postgres`(5432) / `audit-redis`(6379→6379) / `audit-metabase`(3000)；health 端点 `/api/health`
- 🔴 **Docker Desktop 重启后宿主端口转发可能陈旧**（vpnkit 仍转发到容器旧 IP）：容器 healthy、容器网内 `redis-cli ping` 通，宿主连 6379 却连上即断 ⇒ health 503 + **登录 500**（`auth_service` 的 login / refresh / logout 对 Redis=None 无降级，待修）。确认：`$env:LOCALAPPDATA/Docker/log/host/com.docker.backend.exe.log` 里有 `unable to connect … tcp forward … connection refused`；处置 `docker restart <容器>`（数据卷保留；2026-10-01 实测 DBSIZE 前后一致）
- Kiro 窗口打开慢主因不在仓库：旧会话数据（48.7GB）已按用户确认挪到 `C:\Users\Administrator\kiro_legacy_backup\`（内含恢复说明），`~/.kiro/sessions` 未动（2026-10-20）
- **前端唯一路径**：`audit-platform/frontend/`（仓库根无 `frontend/`；`audit-platform/backend/` 是 7 月误提交的旧副本，2026-10-20 已删，曾让按目录名找仓库根的测试停错层）；views/components/composables 在其 `src/` 下
- Playwright MCP 已装（workspace `.kiro/settings/mcp.json`）；新增依赖见 #dev-history（locust/marked+dompurify/decimal.js/python-docx/PyYAML/fast-check/Jinja2/jsonpatch + 外部 LibreOffice）
- **scripts 规约**：`_` 前缀=一次性用完即删，无前缀=正式工具；`backend/scripts/` 分 8 子目录（check/seed/gen/analyze/ops/fix/migrate/e2e）；仓库根 `scripts/run.py` 统一入口
- **底稿模板源目录**：`backend/wp_templates/`（按审计循环 A~S 分子目录），scan 脚本 `scripts/analyze/scan_wp_templates.py` 扫描后输出 `backend/data/gt_template_library.json`；ROOT 变量 = `backend/`（parent×3）
- **D6 MigrationRunner 是运行时迁移**（不是 alembic）：启动跑 `backend/migrations/V*.sql`；新加列写 `V0XX__*.sql`+`R0XX__*.sql` 配对，CREATE/ALTER 必 `IF NOT EXISTS`；按 version **数字**去重（撞名字母序靠后者静默丢失）；`scan_migrations` 同号检测（重复 version 抛 RuntimeError）；**当前最高以 gt-plan `migration_status` 现扫为准**（2026-10-30 为 V226）；🔴 取号按 `max(磁盘含未跟踪, 共享库已应用) + 1`，且远端的迁移可能已在另一套库按原号落库（2026-10-30 共享库 pg_stat_statements 证实远端 V215 / V216 / V217 / V221 从未在本库执行）⇒ 撞号时改**未推送**一侧的号，并同步改共享库对应 schema_version 行的 version / filename（checksum 不动）：本次本地 V215 / V216 / V217 / V221 → V223 / V224 / V225 / V226；🔴 **开发服务器热重载不跑迁移**（`run_uvicorn.py` 启动时跑一次后设 `GT_BOOTSTRAP_DONE=1`，reload 出的 worker 跳过）⇒ 启动后才加的 V*.sql 不会落到本地库，须全量重启 start-dev 或手动 `MigrationRunner(...).run_pending()`（2026-10-14 V187 因此缺表，模板列表 500）；热重载改为新旧 worker 交接（`backend-startup-and-request-overhead`，`reload_supervisor.py` 在父进程、重启 start-dev 后才生效）：新 worker 就绪才停旧的，18 个只能一个进程做的启动任务（`StartupTaskSpec.singleton`）等旧 worker 退出后才跑，`/api/health` 的 `reload` 看最近一次结果；`GT_OVERLAP_RELOAD` / `GT_LAZY_ROUTES` / `GT_ROUTE_INDEX` / `GT_GC_TUNING` 设 0 分别关闭；2026-10-28 主实例已完整重启并实测 4 轮交接 0 失败；项目事件总线显式 `reconnectOnCleanEnd=true`（有限进度流默认 false），SSE 路由的 `get_db` 必须 `scope="function"`，否则每条长连接长期占一个 `idle in transaction`；V043 pgvector 容错化（无扩展时优雅跳过，降级 VECTOR_STORE_BACKEND=pgtext）
- **真实 PG 数据**：20 个未删除项目（standalone 16 / consolidated 3，3 个合并项目均为【测试】；真实业务合并项目仍 0）；`【测试】公式同步集团有限公司_2025` 已可做合并 TB / 报表 UAT；重药控股安徽有限公司_2025(0ec33ac9) 附注 166 章节最全；和平药房/华氏/宜宾各 166 章节；🔴 **首汽租车已删除**（2026-10-22 确认不在项目列表中）；PG 参数现查（2026-10-30）：shared_buffers 8GB / effective_cache_size 48GB / pg_stat_statements 已加载 / work_mem 32MB（不再提高）；🔴 「经整个应用 / 自建引擎」的既有测试会写这个共享库（HTTP 操作日志 `logs`；`evidence_governance/test_wave9_router_wiring_integration.py` 按设计在重药安徽留证据审计根与 outbox；B22A/B22B/B23/D2 的 PBT 写检查表再删）⇒ 跑大批既有测试前按文件挑掉连真库的，选集要认 `create_async_engine(app_settings.DATABASE_URL)` 与 `from app.main import app`；不设 `DATABASE_URL` 时 `settings` 取代码默认 = 这个共享库（`.env` 没写这一项，主工作区与 worktree 都一样）⇒ 只跑隔离用例就设成不存在的 PG 库名（设 sqlite 会让 `app.core.database` 建引擎报 TypeError；2026-10-31 忘设，经 `app.main` 的编辑锁用例往共享 `logs` 写了 31 行）
- **本地 PG schema 漂移已修**（commit 508393da，965→critical=0）：drift detector 用 pkgutil walk import 全 model 子模块 + 过滤 Metabase 共库污染 + health 按 critical_count（orm_extra+enum_mismatch）判 degraded
- **🔴 projects 表无 year / template_version_id 列**（render-config/prefill-context 曾因此对所有底稿普适 500——PG 首条 UndefinedColumn 使事务 aborted 后续全 500，2026-06-01 已修+契约测试守护）：年度须用 `EXTRACT(YEAR FROM audit_period_end)::int`；materiality 年度列名 `overall_materiality`（非 materiality_level）；人员姓名在 `staff_members.name`（users 无 display_name），JOIN 用 `project_assignments.staff_id`（非 user_id）；**database.py 已加 `async_engine = engine` 别名**（dataset_purge/recycle_bin/ledger_import_health 曾 import 不存在的 async_engine）

## 任务状态

> 详细进度 / 验收证据 / 逐条教训见各 spec 的 tasks.md + design.md；已完成条目全文在 `#dev-history` 末尾「自 memory.md 归档」批次（2026-11-30，26 条）与 `.kiro/specs/INDEX.md` / `CATALOG.md`。

### 活跃 spec / 进行中
- `consol-elimination-single-source-push`（14/15，余 tasks.md 收尾）：ADR-CSP-001~006；唯一来源 `elimination_entries`；计算内核 `consol_report_values`（前缀口径 + 线性分解 + 五度量恒等式 P2）；合并报表全六类生成（V172/V173）；推送服务四步上层联动 + SSE；后端 141 passed、前端 207 passed、浏览器实测通过；顺带修复合并入口页 canceled bug
- `consol-note-header-library-and-node-reaggregate`（56/59）：唯一拉数链路 = V186 明细映射 + 标题行库（`note_table_header_library`，词表 JSON 手工维护、`--check` 幂等）；「🔄 重新汇总」= `consol_note_subtree_reaggregate`（子树后序 + 每章 SAVEPOINT + 差额 `fill_by_formula`）；审核 / 勾稽 / 单元格汇总认列共用标题行库（`column_role` / `rollforward_columns`）。task 22 待拍板（`note_writer.legacy_value_keys`）；R8 批 9b-2 结构改动 + 国企已存附注分组迁移待做（写真库前请用户放行）
- note-pull 系列后续优先：headless 运行观测、PG 连接饱和治理；577 域债与 2983 类型债分批只减（`note-pull-residual-governance-closure` 50/50 ✅，HEADLESS_PROVIDERS 78/78、孤儿 0）
- 逐循环回写系列（上游 umbrella `workpaper-html-onlyoffice-bidirectional-writeback-closure`）：A20 + B10 + C2 已交付 32；余 S（专项 10 条，最后一轮）+ 3 条平台级通用宿主（`gt-custom-wp-editor` / `gt-wp-renderer` / `shared/cycle-standalone-procedure-shell`，后者覆盖 `a-program-console` 32 码）+ A 轮遗漏的 `cash-flow-verification` = 14，合计 46 ✓；方法论铁律 ①~㉗ 见 `#conventions`
- `llm-linkage-audit-practice-closure`（4/17 + 11 项 `[ ]*` 待环境，已推送 v1.0.90）：主干 AiTaskSpec → ContextPlan → LLM Gateway → Verifier → DraftArtifact → 人工决定 → CAS 写回；收尾修 13 类真缺口（门禁吞异常放行 / 角色漏传 / 正文哈希锁 / 验证器字符串比数字等，design §11.2）
- `formula-hub-integrity-closure`（40/40 + 发布验收 8/14；提交在 `refs/wip/formula-hub/r2-C` 未推送）：S3 附注单写入方 WriteGate（8/8；单写入方 D1 待用户拍板）+ S9 利润链种子（6/8）；余全量验收、浏览器复测、X1 共享库迁移 + 推送（按停点交用户）、X2；X3/X4 不执行，X5 按 D1~D15 默认值
- `note-disclosure-pull-regression-and-headless-backend`（19/19 ✅）：待拍板 D6（83 节重注入 rules，无平台入口）/ D7（🔴 主工作树 42 个已修改文件 = 某历史提交原样副本，含 formula_push 三件 ⇒ 主实例 9980 事件推送恒 `TypeError: _skip_note_followup`；谁从主工作树整树提交就再覆盖一次）
- `trim-generation-plan-followup-optimizations`（6/8）：5.5 / 7.4 真实项目只读走查待用户放行
- `procedure-chain-hardening-and-java-contracts`（28/29；批 1~5 已推送）：待放行 E1 第 23 行测试数据清理（备份 `C:\Users\Administrator\ptgd_deliver\cleanup_20261027\`）、存量文件 `--apply`、Playwright 重放测试账号、testuser2/yangzhi 账号恢复与否、`fix_program_override_placement.py --apply`、存量约 2150 行 `file_path` 回填；Java 契约在 `docs/contracts/procedure-chain/`
- `batch-project-authorization-and-lock-hardening`（进行中）：6.5 前几轮复核无 P0/P1；其余待拍板见其 design §10
- `workpaper-writeback-data-loss-and-mirror-consistency-closure`（40/40 + 浏览器 3/5）：D4-8/33/34/36 首次真正镜像写入与 OO 往返同列待补测
- `platform-performance-residual-findings-closure`（39/42 已归档 `_archive/187`）：余 28 / 23a 的 A16 推荐 badge 因预存接线错位未过

### 待拍板 / 范围外未改汇总
- 全链打通阶段三 4 件：①TB 审定数双写入方（发布门直写 `audited_amount` 会被 `recalc_audited` 覆盖）②附注权威源（ADR-DPA-001 留前端 vs 公式管理自动推冲突）③「确认」= 大厅 approved 无撤回出口 ④TB 未审数保持映射聚合只读可见
- `disclosure-note-doc-upload-and-batch-fill`：系统模板树与四版 Word 对齐、模板块缺 `{{section}}` 占位致正文不进交付件、交付件回填改过的块仍带编号 / 标题 / 指引、生成附注的大模型步骤（顶替模板正文、同步 25~50 分钟）、其他模块编辑不盖更新时间、和平 40 行旧结构「五、1~40」
- `disclosure-note-template-word-realignment`（25/28）：表格以 Word 还是底稿 xlsx 为准；和平抽查 4 科目不符（生成链把备抵科目当正数相加）；推送规则标题校验跳过应收账款 / 营业收入；兜底写「小计」后合计不重算；校验预设 md 不在仓库；安徽 / 宜宾公式推送未执行（下次各写 70 / 44 格）
- `excel-style-table-editing`：报表重新生成覆盖权益 / 减值格；查账穿透不带 `?year=` 返 422；权益清空存 `{}` 且未填格显示 0；`useEditMode.exitEdit` 放弃不还原；TB 重分类需点保存 / Ctrl+S；合并「汇总穿透」预存死路径
- 附件系列：按角色只读（质控 / EQCR）是否接到 HTML 渲染器；`SignatureBlock` 签字模型；`data_lifecycle` 恢复 / 清理端点鉴权；领域边界清单（`voucher_evidence` 归属、逐笔全满足）
- `consol-note-formula-scope-and-roles`：共享库合并附注公式与当前模板不同步，打开合并附注公式面板即读时种子化改写全局表，是否正式重新种子化待用户定（只读走查须用只读候选后端）
- `formula-fetch-and-wp-generation-defect-closure`：3.6 附注模板绑定、R4.2/4.3/4.5 后端门禁在并发 spec 未入库改动里、空试算表首次打开底稿时初次预填（含三参 PREV）整体跳过
- `formula-governance-coverage-closure` 范围外：consistency_gate 82 处 `passed=True`（缺数 / 异常即放行签字门禁，需拍板）· 5 条推送规则恒推 0 · 184 条 PREV 三参预设恒 0 · 平台无底稿删除端点
- M 循环范围外未改（`m7-m9-service-modules-and-lazy-import-guard` 登记）：兄弟 M service 查不存在列 `evidence`/`status`、`_m9` 渲染校验读错列 / 字段、科目码两套（4201/4301、4103/4003）
- 平台性能范围外（`platform-performance-user-experience-closure` design §12.6）：报表页 `notes-tree` 404 等未逐项确认是否已被 residual 收口

### 真正待办（外部依赖）
- LLM 真实接入（6 stub 引擎 `WP_AI_SERVICE_ENABLED` 一键切换）/ 6000 并发压测（Locust + 真 PG 大数据）/ 钉集成 / 合并模块真实集团数据 UAT / `knowledge build_index` 接线（需产品裁决）与批量向量化 / MinerU / 旧 `knowledge_base.py` 路由死链（`test_frontend_knowledge_paths_exist._KNOWN_DEAD_PATHS`）

## 操作铁律（标题级，详见 #conventions）

- **三层一致校验**：DB 迁移 + ORM `Mapped[]` + service 方法，任一缺失即伪绿
- **TB 回写只走显式发布门**：审定数入 trial_balance 只能走 POST /api/workpapers/{wpId}/audit-determination/publish-to-tb，必经二次确认；禁在 watch/onMounted/debounce 回调内发布（数据变化只 emit）；旧端点 PUT trial-balance/writeback 及 G6 变体已删；2 道 CI 守卫卡点（check_tb_writeback_no_direct_call / check_tb_publish_confirm_gate）——详 #conventions。**删物理行只走契约逐表 opt-in**：`row_convergence: clear|delete` **默认 clear**，两处 dataclass 默认值（`contracts.TableSpec` / `RowTableSheetSpec`）一改就是全平台同时开始不可逆删行。开表必须①先跑 `backend/scripts/check/check_row_deletion_readiness.py --table <key>` 现算可删比例与锁死原因 ②改 **provider spec** 不能手改契约 JSON（契约由 provider 生成，golden digest 比 disk vs source）③`spec_to_contract_sheet_payload` 只在非默认时写该键（无条件写会让 62 份契约 canonical payload 同时变、门禁一次报全红）④在 `test_row_deletion_contract_gate.OPENED_TABLES` 登记并写明依据。**已开表：仅 `endorse_discount_rows`（D1-8 贴现区，2026-09-30 用户授权）**，同 sheet 兄弟区 `endorse_transfer_rows` 刻意保持 clear 作对照
- **router_registry 必查**：新建 router 必在 `backend/app/router_registry/{group}.py` 注册，否则前端 404；FastAPI 不热加载 router（改后需 start-dev.bat 重启）
- **service 只 flush 不 commit**：跨 service 编排的 router 端点各 service 只 flush，router 统一 commit 保原子
- **PG 运维**：SET 不支持绑定参数（用 set_config）/ ALTER TYPE ADD VALUE 不可事务内即用 / PG-only SQL（jsonb cast/advisory lock/set_config）必加 SQLite dialect 检测
- **历史档案不回填修改**：dev-history / spec-tasks 是 append-only 审计轨迹
- **PowerShell**：写中文/emoji 用 fsWrite（禁 `-replace`/`Set-Content` 处理中文会乱码，用 `python -c read_text/write_text`）；长 commit msg 用 `git commit --% -m "..."` 后不接 `;`；读中文输出先 `chcp 65001 + [Console]::OutputEncoding=UTF8`
- **fsWrite ≥100 行会截断**：大文件分 fsWrite(≤50)+多次小 fsAppend；大块结构删除用临时 python 脚本动态定位边界
- **apiProxy 单层解构**：`api.get/post` 已返业务数据不再 `const {data}=`；但 `http.get/post`（utils/http）返完整响应体需 `.data`
- **ReviewStatusEnum 等枚举成员核对**：引用前用 `python -c "getattr(Enum,'X','MISSING')"` 实证大小写（小写 draft/approved），不信测试与代码哪个对
- **xfail 标"production code bug"= 根因修复信号**：先验证真实定义，修根因后去 xfail 让其真实通过，不留假绿
- **merge 跨阶段签名变更必 grep 调用方**：sync↔async 改 / 删公开方法时全仓 grep 调用点同步改（单阶段 mock 测试全绿不代表跨阶段不断裂）
- **改动后必 Playwright 实测**（运行时 bug 单测/getDiagnostics 抓不到，如包装体解包/CSS 样式孤儿）；改动前后 6 维 git 核查
- **hypothesis PBT 调速**：max_examples 5（用户 2026-06 明确要求降速，禁默认 100）
- **守卫的故障注入不得替换被测生产函数本身**：换成测试里的拷贝 ⇒ 守卫验证的是拷贝（知识库上传真库守卫删掉生产 `begin_nested` 仍全绿，变异才抓到）⇒ 故障注在被测函数的**下一层**，并断言「现行路径 is 生产函数」
- **前端五坑**：①vitest `beforeEach(() => spy.mockReset())` 表达式体把 spy 当返回值交给 vitest，被当作 teardown 每例后再调一次 ⇒ 一律写花括号 ②在渲染上下文外调用 `h()`（`ElNotification` / `ElMessageBox` 的 message）生成的 VNode 不带本组件 scopeId、又挂在 body 下 ⇒ `<style scoped>` 永远匹配不到，必须内联样式 ③同页两个组件几乎同时发同一个 GET（同 URL + params）时，`http` 的 GET 去重会**取消先发的那一个**，被取消方的 catch 会当成失败（2026-10-14 实测：新加的合并锁定查询让锁定横幅不再显示）⇒ 新增与既有组件同端点的 GET 须 `_dedupe: false` 或共享状态；同一组件的 hover 预取也算（附注目录点击后不掐预取，后端慢时晚到的预取取消点击请求 ⇒ 中间栏空白，2026-10-17 已修为 `noteDetailPrefetch` + 点击先 `cancel()`） ④Vue `@click` 绑定带可选参数的函数会自动传 `PointerEvent`；需要无参调用必须写闭包，跨批次保存必须带精确 batch / log id，禁用 `null` 回退到「最近一批」 ⑤父 Renderer 与几十个子宿主的横切能力用 workpaperId 注册表桥接；同一 GET 必做 single-flight，避免平台去重机制取消先发请求
- **项目级鉴权按「谁会用」定级，不一刀切 edit**：`assignment_service.ROLE_MAP` 给合伙人（含签字合伙人）/ 经理的项目级别是 **edit**，质控 / EQCR 的项目级别是 **review**，审计员 / 助理也是 edit；`require_project_access("edit")` 放行 edit 级与 admin，`require_project_access("review")` 放行 review 及以上与 admin ⇒ 编制类 / 签署类写端点挂 edit，纯复核 / 质控类挂 review；附注写操作走附注编辑门禁 `require_note_edit_permission`（本项目 review 及以上 + EQCR 只读 + `note:edit` 能力）；鉴权测试除「未登录 401」外必须测「该放行的角色真能用」（2026-10-19 Phase 8 补鉴权全挂 edit，测试只测 401 全绿，合伙人签不了字；守卫 `test_phase8_endpoint_role_levels.py`）。改了签名里的鉴权依赖，旧测试用 `app.main.app` 直连的会 401/403，按真实判定链补身份（替换缓存 / 归档 / RLS 取数点），禁 override `require_project_access`。🔴 R1（委派自封经理）/ R2（移出团队不撤销成员行）/ R3（全局附注模板端点无鉴权）待另立 spec
- 🔴 **stash 三坑（2026-11-26 实踩）**：①`git stash push -- <路径>` 路径没匹配时**不建条目**，随后 `stash pop` 弹的是别人遗留的旧条目（当时 `stash@{0}` 是 11-06 的）⇒ pop/apply 前先 `git reflog show --date=iso refs/stash` 核对条目时间与基线；②冲突时禁整文件 `--theirs`，也禁用 `reset --hard` 当退路（会清掉主工作区他人未暂存改动）；③事后排查丢失：今天的松散不可达对象（`git fsck --unreachable --no-reflogs` + 对象文件 mtime）+ `%APPDATA%\Kiro\User\History` 当日快照逐个比 HEAD；PowerShell 里 `stash@{0}` 要加引号，`>` 重定向写 UTF-16
- 🔴 **公式域修复收口（2026-11-26，v1.0.352）**：S1 `formula-grammar-resolver-unification` 标 11/11 但生产改动从未入库（测试 11-01 入库、被测函数停在 10-27）⇒ 试算表汇总 `None+Decimal` 与公式试算 `float(None)` 均 500，已补回；Tier A `resolve_effective` 改读 `effective_cell_formulas(include_disabled=True)`；审定表域（运行时适配器 + `AdjudicationWritebackService`）改经 `tb_audited_writer.write_audited_row` 同步回算 `wp_adjustment`（原只改 audited 会被 `recalc_audited` 算回去），删 n1~n4 零调用 `writeback_tb`（UPDATE 无年度条件）。CI 新增 `formula-tests` job（不带 `-x`、不连库，6377 passed），原因是 `backend-tests` 的 `pytest -x` 在第 310 例就停、公式用例从未在 CI 跑过。教训：①`importlib.reload(formula_engine)` 会替换异常类与注册表 ⇒ 大批量运行一片无关用例红（测试间污染），换模块属性代替 ②`AsyncMock()` 会话的 `get_bind` 是协程，真 `AsyncSession.get_bind` 是同步 ⇒ 替身要 `MagicMock(return_value=…dialect)` ③真 PG 用例手建 schema 要跟上后续迁移（V248 provenance / `checklist_responses.conclusion`）④`--ignore` 对命令行显式传入的文件无效 ⇒ 清单先过滤 ⑤PowerShell 单引号里的 `` `n `` 不转义、`Start-Process -ArgumentList` 数组会拆开 `-m "not pg_only"` ⑥调用方回归一律对同批文件跑基线 worktree 做失败集合差集（本轮公式域外 96 文件：基线 47 红 = 本轮 47 红，新增 0）
- **临时 worktree 放仓库根 `tmp_<任务名>/verify_wt`**（2026-10-26 起；不放 `D:\_gt_*`：并发会话会清理这个前缀，2026-10-19 两个在用的验证 worktree 被删）；`git worktree lock --reason`，用完 unlock + 删目录 + prune；别在命令里 `Set-Location` 进临时 worktree（终端进程常驻、一直占着该目录，删不掉），用 cwd 参数
- **多会话主工作区同步与归因**（2026-10-30 同步 v1.0.53 / v1.0.54 复盘，明细见 #conventions §多会话主工作区同步与缺陷归因）：①迁移撞号先查两侧各在哪套库落过（共享库 `schema_version` + `pg_stat_statements`），改**未推送**一侧；改共享库 `schema_version` 这类共享记账先问用户、先备份、写好回退 SQL ②生成文件（`components.d.ts`）不取并集：取一侧或让生成器重建（并集带进陈旧条目，多推了 v1.0.54）③聚合型守卫（行数门 / 裸 SQL 列契约 / 棘轮）基线本就红时按违规集合做差集，按用例比会漏新违规 ④写共享库的演练在回滚事务里走完写后核验；主工作区批量写先逐个试开文件、写进暂存目录核对后一次切换 ⑤从分离头 worktree 推送后把主工作区前移：内容已相同 ⇒ `update-ref` + `reset -q -- <路径>`，仍是旧版 ⇒ 写入推送版，有他人改动 ⇒ 先 `git merge-file -p --diff3` 预演（不前移 ⇒ 主工作区积出「与远端相同」的脏副本，10-30 一次积到落后 80 个提交、566 个路径）⑥跑 PG 用例显式设 `DATABASE_URL`（根 conftest 只读环境变量、不读 `.env`，没设就按 sqlite 判库、`pg_only` 全部静默跳过，主工作区同样；加 `GT_REQUIRE_PG=1` 让它报错而非跳过）⑦缺陷归因用 `git blame -L` 定到行，「最近改过该文件的提交」不算 ⑧「已修复」要有断言真实值的用例，并确认消费方真的显示（R6 target_label 即反例）
- 详细规约（UI 视觉 17 条 / ESLint AST / 测试 fixture / 启动 lifecycle / CI 卡点 / EventBus / 中间件 等）→ `#conventions` + `#dev-history`；**容量收口**：platform_jobs 统一 lease/fence/幂等，导出/公式/合并重汇总走耐久任务，HTTP 无 Web Locks 时用 BroadcastChannel+localStorage lease 共用项目 SSE，真实 6000 VU/PgBouncer 仍须专用环境。
- **编辑锁第二轮教训**：①OO 容器 `JWT_ENABLED=true` 签名令牌决定 mode，前端改 view 无效须服务端降级；`_world.py` 测试世界需 `editing_locks` DDL；`MagicMock().scalars().first()` 是 truthy 须显式 `=None` ②门禁「默认校验+白名单豁免」优于「列出写接口」（第一轮漏了裁决保存/OCR/证据/公式/Univer 保存）；候选树与工作区路由集合不同时 `NON_CONTENT_WRITES` 分别维护（候选树里没有的路由不能登记）


## 关键引用指南
- **仅 memory.md 是 `inclusion: always`（≤300 行约束只针对它）**；architecture/conventions/dev-history 均 `inclusion: manual` 仅 `#` 引用时加载，体量符合参考文档定位**无需裁剪**（dev-history 还是 append-only 审计轨迹）
- 技术事实 / 端点速查 / PG schema / spec 历史详细 → `#dev-history` grep 关键词（2026-11-30 起末尾含「自 memory.md 归档」批次）；架构 / 系统规模 / 数据流 → `#architecture`；编码规范 / UI 视觉补充 / 操作铁律详解 / PG 运维 → `#conventions`；**逐循环 spec 方法论铁律（①~㉗）→ `#conventions` §逐循环 spec 方法论铁律**；spec 状态总览 → `.kiro/specs/INDEX.md`；spec 功能域目录 → `.kiro/specs/CATALOG.md`；合并模块完整体检 → `docs/proposals/consolidation-module-status-and-proposal.md`；全局 7 横切模块盘点 → `docs/proposals/global-modules-status-and-improvement-2026-05-31.md`
- **Java 迁移（2026-11-29，P0–P5 完成）**：代码 `D:\java\gt-xzh` 12 模块 / 30 测试类 / 148 例全绿（真库 68）；Flyway baseline 274 / Maven / MyBatis-Plus / Java21+Boot3.3 虚拟线程 / 若依只借库 / 权限三层 ADR-JAVA-001；验证 PG `gt-java-verify-pg`:15932（Docker Desktop 常停 ⇒ run:0 全跳不算过）；方法论（黄金用例先行 / psql 手工对照 / 禁重新理解业务）与余 P6（AI 编排 sidecar HTTP）→ `D:\java\gt-xzh\PROGRESS.md`
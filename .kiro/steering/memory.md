---
inclusion: always
---

# 持久记忆

每次对话自动加载。长记录不放这里。
**不超过 300 行，一条一事。** 2027-01-02 精简前全文约 14 万字，在 git show dec4c7856:.kiro/steering/memory.md。更早的见 git log 与 dev-history。
细节查 architecture / conventions / dev-history / .kiro/specs/INDEX.md。决策速查 .kiro/steering/preferences.md，冲突以本节为准。

## 用户偏好

- 中文。分步做完，只在真要拍板时停。用户说直接开干：不走工作流，主会话读写并验证。
- tasks.md 里带星号的任务也要做完，除非用户明确说跳过。不能假绿：没有代码和测试就标未完成，写明未实测。
- 先复现、修根因、加防御测试。发现一处反模式就全仓 grep，一次改完。
- 超过 500 行、3 个组件或跨前后端，先写 spec。写之前先 grep 现状，别重复已有迁移或端点。三件套不互相复述，合计不超过 1500 行。
- 改完要在浏览器里看。用户可见文字用中文，SQL / PDF / LLM / API / UUID / CAS / 编号留英文，不接 i18n。
- 少加新功能。空壳标 developing。删除要二次确认，先入回收站。一次性脚本、探针、截图、worktree 放仓库根 tmp_任务名 目录，用完即删，不放仓库外。
- 不新建分支。提交并推当前分支（现为 dev1.0）。新提交用 push_version.py，带 --branch dev1.0 和要点。主工作区脏、或要跳过分支名检查时，用分离头 worktree 推。不要把常驻 shell 的 cwd 留在 worktree。禁止 --no-verify。
- push 前先 fetch。混着他人改动的 memory.md 不要整文件提交。
- 文档或文件夹级 AI 对话是核心：能对当前文档提问，并带上关联知识库。
- 底稿编码用致同 2025（backend/data/wp_account_mapping.json，206 条，v2025-R5）。循环：A 报表/调整，B 控制了解，C 控制测试，D 收入，E 货币，F 采购存货，G 投资，H 固定资产，I 无形，J 薪酬，K 管理，L 筹资，M 权益，N 税费，S 专项。
- 单机外壳定用 Electron（2027-01-02），不用 Tauri / Wails。还没做。Electron 只开窗口，Python / PostgreSQL / Redis 仍走现有启动，开工前先写 spec。

## 环境

- Python 3.12，仓库根 .venv。在 backend 里跑用上级目录的 .venv\Scripts\python.exe。Docker：audit-postgres 5432、audit-redis 6379、audit-metabase 3000。后端 9980，前端 3030，vLLM 8100。库名 audit_platform，测试账号 admin / admin123。浏览器测 http://127.0.0.1:3030，不要用 localhost。
- 前端只在 audit-platform/frontend/。类型检查用 npm run typecheck（vue-tsc，要大堆），不要裸 tsc。
- 启动 start-dev.bat。热重载不跑迁移（GT_BOOTSTRAP_DONE=1）。迁移最高以磁盘 backend/migrations/V*.sql 现扫为准，2027-01-02 是 V302。新号取磁盘和共享库已应用版本的较大者再加 1。
- 重启前清掉 shell 里的 DATABASE_URL，否则会连到隔离库。会写共享库的测试，先设一个不存在的 PG 库名，不要设 sqlite。
- projects 没有 year、template_version_id。年度用 EXTRACT(YEAR FROM audit_period_end)。重要性列是 overall_materiality。姓名在 staff_members.name，委派用 project_assignments.staff_id。
- Docker 重启后，宿主 6379 可能仍转到容器旧 IP：容器内能 ping，宿主一连就断。处理是 docker restart 该容器。登录 500 经常是 Redis 为 None。
- execute_pwsh 的 cwd 必须是路径字符串，传 true 会被拒。这个 cwd 会把常驻 shell 切进该目录。
- 内网 HTTP 没有 crypto.randomUUID、clipboard、locks。UUID 用 utils/uuid.newUuid。
- 本机：9950X，192GB 内存，七彩虹 RTX 5090 D 32GB（不是 24G 的 V2）。本地模型 Basalt 0.12，目录 D:\llm\basalt\basalt-v0.12.0-windows-x64，max-running 1，max-context 1048576，不用磁盘 KV，开了会话缓存。网关 8100，TLS 代理 8443。致同内网 qwen3.8 要绑物理网卡；Clash TUN 会把 DNS 劫持成 198.18.x。
- 上下文窗口按模型查 context_guard_config.py。查不到的模型不提示。
- 致同扫描系统在 D:\GT\GT_notes，HTTP 9090。它的 .venv 没有 rapidocr，本机 Python312 才有。凭证 OCR 用子进程调它的函数，不要把文件上传进 9090。

## 现行状态（2027-01-02）

- HEAD = origin/dev1.0 = dec4c7856 / v1.0.790。活跃 spec 只剩 voucher-evidence-recognition-ai，13/14。任务 11 仍未完成。
- 凭证文字不够时先走 backend/app/services/gt_notes_ocr.py：RapidOCR，仍空再 Paddle，不调 MinerU（9978 没起来会空等约 180 秒）。开关 GT_NOTES_OCR_ENABLED。三份样张结果已记在本节，探针目录已删：银行对账单、网银余额截图、账户清单。发票、记账凭证、出入库单还没有，准确率、匹配率和并发没测。
- 知识库按标题切块（knowledge_chunking.chunk_document）。500 字硬切只给非知识文档。词法每篇最多 2 块，同义词在 backend/data/kb_synonyms.json。无项目对话必须用 host_type=global_knowledge。共享库未删文档 indexed 472、failed 0。索引复用看块正文加模型签名（knowledge_index_reuse.py），不是 chunk_index。
- CHECK_BINDINGS 的值是勾稽 id，例如 d1.provision_gap。换成 RT_CALC / RT_CHECK / RT_FETCH 后，勾稽会全部变成未刷新。这批改动已还原，没有入库。
- 公式约 82 科、2536 条，大约 86% 是 REALTIME，后端不算。不要批量改成 Binding。门禁默认 observe，未执行不拦截。显式可解析的 0（含 M/N checklist_mn_sources）记成 0.00；空白和脏数据不记、不折成 0。空行全 0、除零不产比率不动。旧底稿要保存或统一刷新后才补记。
- 序时账里账簿类型=主账簿曾被模糊匹配成凭证类型，已修并回填（v1.0.743）。去重只处理带序号的序时账行，辅助明细账不去重。
- /wp-index 的 id 是索引 id，底稿 id 是 wp_id。两者在真实项目里从不相同。
- SyncSession 不能做同步查询，驱动仍是 asyncpg。要同步 IO 就用去掉 +asyncpg 的独立引擎。

## 仍开放

- Electron 安装包还没做。
- 同步清册大约 77 条独立入口停在待裁决，要逐个接双向回写。
- 门禁若改成 enforce，会被大量未执行拦住。G4 页面按 1501 取数，后端按 1504，还没改。
- 合并真实集团重庆医药 76fecd78 仍是单层 7 家。B 类差额虚拟明细行已回退，等再出现差额再做。
- 高级查询保持两条：/api/query（合伙人/经理，可跨项目）和 /api/custom-query（全角色，单项目）。不要合成一个入口。

## 操作铁律

- 查一条具体数据从页面跟到库，找到第一个和预期不一致的地方就停。改控件时再测一次清空该项、其他输入不变。
- 迁移、ORM、service 三层缺一层就是假绿。新建 router 必须进 router_registry，否则前端 404，而且改 router 不热加载。
- service 只 flush，跨 service 的提交由 router 统一 commit。
- 审定数进试算表只走 POST /api/workpapers/{wpId}/audit-determination/publish-to-tb，要二次确认。禁止在 watch、onMounted、防抖里发布。
- 删行默认是清空不是物理删除。要改删除策略先跑 check_row_deletion_readiness.py，并改 provider spec，不要手改契约 JSON。
- get_active_filter 失败时会回滚整个事务。写入方事务里查询要传 strict=True。
- 鉴权按角色：编制和签署用 edit，纯复核用 review。测试不能只断言 401，该放行的角色要真能用。
- 合伙人、经理是 edit；质控、EQCR 是 review。附注写入走 require_note_edit_permission。
- 变异不要在主工作区改源文件。3030 会热更新，浏览器会记住加载失败的模块。放到镜像目录或 worktree。
- v-for 里的字符串 ref 会变成数组。模板把顶层 ref 传给要 Ref 的函数时会被自动解包。click 绑定带参函数会把点击事件传进第一个参数。
- api.get / api.post 已经是业务数据，不要再取 data。http.get / http.post 才要取 data。
- vitest 里 beforeEach 如果写成箭头表达式调用 mockReset，会把 spy 当成 teardown。写成花括号函数。
- hypothesis 的 max_examples 用 5。fast-check 的 sample 第三参会被忽略，用对象形式传 seed 和 numRuns。
- 类方法改成模块函数后，先 grep patch.object。守卫注入故障要打在被测函数的下一层，不能换成测试里的拷贝。
- 回归差集不要把新测试文件复制进基线 worktree。新增红先看是不是外键没建、旧 hypothesis 样例，或两轮并行抢 LibreOffice。
- git stash push 带路径时，路径没匹配到就不会建条目，接着 pop 会弹出别人的旧 stash。pop 前看 stash 时间。
- 临时 worktree 放 tmp_任务/verify_wt。node_modules 联接用大写盘符 mklink /J。删之前设 GIT_ASK_YESNO=false。
- 勾了 tasks.md 就要重生成 CATALOG，并跑 INDEX、CATALOG 两个守卫。并发会话造成的进度漂移，等到自己提交时再生成。
- 新归档目录名带数字前缀时，build_spec_catalog.py 要加 OVERRIDES，否则进未归类。INDEX 历史表的数据行插在分隔行后面，不要插在表头和分隔行之间。
- 余额表和辅助表用期初加借减贷等于期末，不要用序时账的借贷差。同码多行按叶子去重。
- 列映射会把期末借方或贷方金额模糊配到 debit_amount，被丢的列在 raw_extra._discarded_mappings。
- 附注有数时读 table_data.sub_table_data，不要读顶层 rows。
- Word 导出默认 programmatic，和模板模式不是同一条路。python-docx 的 doc.paragraphs 不下钻内容控件。

## 工具链

- 代码检索只用 codegraph。codegraphy 索引的是 D:\Sap_Yg，本仓不要用。
- .kiro/settings/ 和用户级 ~/.kiro/settings/ 受权限保护。不要用 shell 绕过去改 mcp.json。
- Kiro hooks 用 .kiro/hooks/*.json，version 为 v1。会话中途装的 SessionStart 钩子不会补跑。
- PowerShell 会吃掉 python -c 里的反引号。要替换带反引号的文本，把脚本写成文件再跑。native 命令的 stderr 用管道接走时，git 成功也可能被报成失败，以 LASTEXITCODE 为准。
- ForEach-Object 里逐个 git add，大清单会静默漏文件。add 之后对一下暂存文件数。
- 中文提交说明不要进会被按 GBK 读的 stdin。用 Python 写 UTF-8 文件，再 git commit -F。
- 推送脚本的 cwd 要用绝对路径。worktree 里相对 .venv\Scripts\python.exe 会解析失败。

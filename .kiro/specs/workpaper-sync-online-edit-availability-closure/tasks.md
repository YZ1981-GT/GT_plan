# 任务：底稿在线编辑可用性收口

> 原则：只改现有脚本 / 服务 / 文案，不新增功能。写真实项目的步骤逐批等用户放行。

- [x] 1. 全量体检（R1）
  - [x] 1.1 `verify_bidirectional_roundtrip.py --pg` 第 ⑤ 路加冻结 digest 比对（contract / template / instrumentation），输出 `current / stale / no_contract` 与按客户聚合，`--json` 写报告；单测覆盖三态判定，变异证明（把比对改恒等 ⇒ 红）
    - 实施补两态：`not_offered`（manifest 生效能力非 bidirectional，界面本不开放）、`unbound`（版本存在但 `working_paper_sync_entry_state` 指针未指向，界面报 `adapter_not_registered`）；可见性与运行时注册同口径（底稿 / 项目 / `wp_index` 未删除）。磁盘变异 5 组全红：比对恒等 / 去可见性过滤 / 去指针判定 / 指针恒真 / 去能力判定
  - [x] 1.2 `verify_d1_full_book_real_stack.py` → `verify_full_book_real_stack.py`，按 `--entry / --wp-id / --all-current --report` 参数化；全程 rollback、产物进临时目录；不能走流程的入口记「未覆盖 + 缺的函数」
    - 注册走生产 `build_production_registry` + `prepare_entry_only` / `bind_registration_to_target`，store 与投影走「在线编辑」入口同一份 `read_store_payload` + `_server_projection`（不用 D1 专用 attach）。只读：同步表行数前后不变。真栈负例（重药安徽 D1）：基线通过；materialize 后改受管区外一格 ⇒ `unmanaged`；反读丢一张表 ⇒ `coverage`；反读改一个录入格 ⇒ `roundtrip`，三组均在对应阶段失败
  - [x] 1.3 并入后删除 `verify_d4_full_book_real_stack.py`，grep 改调用方与文档引用（含 `test_d1_full_book_gate_open_pg.py`）
    - 改 `test_d1_full_book_gate_open_pg.py` / `test_g_foundation_p10_p16_g2_canary.py`（G2 的「下一步」参照脚本改指通用脚本）/ `g5-1-d1-unified-path.spec.ts` 注释；归档 spec、evidence、INDEX 属历史记录不回改。D1 门 7 例真库通过；G2 canary 另有 2 例红（P13 契约与源、P16 审定表已被受管）与本次无关，见 §3.3 登记
  - [x] 1.4 在共享库跑一遍（只读），把报告摘要写进 design §1 附表，作为 R2 / R3 的输入
    - 见 design §1.5：可见 61 份 = current 23 / stale 13 / unbound 6 / not_offered 19；整册 23/23 通过；静态四路 91/92（N1）；R2 输入 19 份

- [x] 2. 重发布一步化（R2）
  - [x] 2.1 `republish_entry_from_template.py` 先经 `ReusingDefinitionPublisher` + 入口模块 `publish_definitions` 发定义，再走现有重投影；`--check` 同事务预演后 rollback
    - 有指针走 `resolve_rehash_plan`、指针缺失（`unbound`）走首次打开同一函数 `ensure_first_publication`；store 用「在线编辑」入口同一份 `read_store_payload`（自写读取对单 / 多 store 判断错，F2 盘点 / F3 / F4 报「载荷须是行数组」）
    - 🔴 首版 `--check` 两次误写共享库：12 份底稿被真的重发布（业务数据未动，用户 2026-12-08 定保留），见 design §3.1。现 `--check` 挂外层事务保存点（`_session_scope`），复跑 19 份 / 7 份预演库内 7 张表计数、指针更新时间、全部底稿 revision 摘要前后一致
  - [x] 2.2 `--from-report`：逐底稿独立事务、有人在线编辑跳过、单个失败不影响其他；结果写 JSON；`--client-filter` 逐批放行
  - [x] 2.3 用例：`tests/scripts/test_republish_entry_from_template.py`（取目标只认 stale / unbound、按客户过滤；真 PG 上被调方自己 commit 仍整体回滚）。变异 4 组：预演走普通会话 / 不过滤状态 / 不按客户过滤 ⇒ 红；去掉 `create_savepoint` 存活 —— SQLAlchemy 默认 `conservative_savepoint` 对已在事务中的连接同样不提交外层，等价变异
  - [x] 2.4 删除 `fix_d1_republish_representation.py`、`fix_l_cycle_republish_representation.py`，改 `test_d1_full_book_gate_open_pg.py`、`fix_d1_template_amount_number_format.py` 里的引用
  - [x] 2.5 【测试】项目已全部删除，无对象；改用外层事务回滚的真实底稿 `--check` 验证（见 2.1）
  - [x] 2.6 真实项目（用户 2026-12-08 放行）：先备份 7 份底稿的 representation / entry_state / revision（`backend/backups/online_edit_republish_backup_20261208.json`，该目录不入库），按客户两批 `--apply`：和平药房 G14 / G3 / K2 / G11 4 份、重药安徽 F2 存货计价 / J2 / G2 3 份，全部 `republished`。复扫：可见 61 份 = current 42 / not_offered 19，stale / unbound 0；整册真栈 42/42 通过（G3 首轮反读缺第二段，attach 漏兄弟 binding，G1 / G3 / G9 同形一并补，变异去掉即红）

- [x] 3. 映射失败修根因（R3，基于 2 完成后的体检结果）
  - [x] 3.1 N1：R40 是「……」续行占位行，受管区改到 R39（`phase5_n1_sheets.LAST_DATA_ROW`），契约重生成；静态四路 92/92
  - [x] 3.2 D4：重发布后整册真栈通过。「反读缺 5 张表」是体检脚本误报（静态表 extract 不出行清单），覆盖判据改为只比契约里带行身份的表，G1 逐字段比对仍覆盖静态表；K1 原缺口照样能抓
  - [x] 3.3 体检新暴露的失败（全部修主代码 + 用例 + 变异）：
    - 注册「主 sheet 锚点未能唯一对齐」（L5 / K1 / F2 盘点：同 sheet 两段）：`published_identity_observer` 按冻结锚点 `uuid_column_letter` ↔ 契约 `uuid_col` 对齐（与发布侧 `_align_specs_to_sibling_tables` 同规则）；原先按 table_name 经 provider 消歧的修法已丢失、用例被 xfail，换成 `TestObserverSameSheetDisambiguation`
    - K1 反读缺 `writeoff`：工厂 cfg 漏传 `instrumentation_specs_fn`（`test_attach_wiring_completeness` 本就在红）
    - G 审定表结构漂移：审定表只进契约没进 instrumentation（`test_published_instrumentation_covers_contract_sheets` 的 KNOWN_UNCOVERED 正是这 13 条）⇒ `phase5_adjudication_sheet.mount_adjudication_static_sheet`；G11~G14 变动率裸 IF 被 OO 崩溃中性化摘 `<f>` ⇒ `auto_source`；G1/G2/G3/G6/G8/G9/G10 审定表按列一种 mode、同列在小计 / 账面价值区是公式 ⇒ 关闭（与 G5 2026-10-08 同处置），KNOWN_UNCOVERED 删 11 条
    - 发布取到旧 bundle（G2 定义回退到旧形态，发布器复用的是较早 approved 的 bundle，按 approved_at 取到的是后来那条）：判据 A 改为与磁盘契约一致的 bundle 优先（`criterion_a_params`，两个调用方共用）
    - G3 主表「匹配到 2 张」：`_row_bearing_table_key` 同 sheet 多段按首张 spec 的 UUID 列选
    - G3 / J2 模板断链外部关系被 OOXML 门拒：`sanitize_f1_f5_template_external_links.py` 改名 `sanitize_template_external_links.py` 并入两册（受管 sheet 逐格 0 diff），同步 TEMPLATE_SHA256、slice、prev3 定位表、模板快照；J 契约生成器补 J2
    - K2 footer：本册是「【注：…】」不是「提示：…」，K 共享内核加可选 `footer_marker`
    - F2-47 `=F20/E20` 缓存 `#DIV/0!`：公式格缓存值是 Excel 错误值时去 `<v>` 交给重算（`excel_materialize._formula_write`）
    - definition_store：契约有变而无底稿可发的入口（G1/G6/G8/G9/G10/G12/G13/N1 及预存的 K4/K5/K6/N2/N3/N5/M6）补发定义件（库操作回滚），`test_published_contracts_are_carried_by_the_definition_store` 只剩预存的 G4/G6 ECL 两条（无 attach 入口，已登记）
    - 磁盘变异：observer 去消歧 / 消歧不比列 / K1 去复数 specs / 审定表不挂 / 错误值照旧规范化 / 主表不按 UUID 列 / 判据 A 不按磁盘契约 / 变动率改回 formula 共 8 组全红

- [x] 4. 发布后不再悄悄失效（R4）
  - [x] 4.1 `check_sync_provider_golden_digest.py --update` 契约或 instrumentation digest 有变时打印受影响 provider 与重发布命令（改基线一家 instrumentation 实测打印 `['b60']`）
  - [x] 4.2 `entry_readiness` 的 `CONTRACT_DRIFT` / `PUBLISHED_IDENTITY_DRIFT` / `RUNTIME_REGISTRATION_FAILED` 改成「模板已更新，需管理员重新发布；在此之前可在结构化视图继续编辑」；`adapter_stale` 归 `CONTRACT_DRIFT`；前端 `entrySyncPresentation` 副文案优先 reason.message（新用例 1 条，sync 目录 1654 例通过）
  - [x] 4.3 浏览器核对：和平药房 G14-2 失效时显示「底稿模板或同步契约已更新，这份底稿的在线编辑版本需要重新发布。」；重发布后同一页出现「结构化视图 / 在线编辑」切换，提示改为「验收证据待更新」（OO 真实验收证据需按新身份重录，属预期）

- [x] 5. 收尾
  - [x] 5.1 回归：改动文件相关后端 / 前端用例对 HEAD 基线新增失败 0；行数门、ruff、区域 vue-tsc
    - 后端 188 个相关文件对 HEAD 基线 worktree 逐例比对新增失败 0、修好基线红 22；前端 sync 目录 1654 例通过；行数门 exit 0；改动行 ruff 无新增（文件内既有告警未动）；`entrySyncPresentation.ts` 单文件 tsc 只报依赖的路径别名
  - [x] 5.2 INDEX.md 登记、design 写复盘；提交推送（`push_version.py`）并 PR 合入 dev1.0
    - v1.0.464（480992166）已推送，PR #24 已合入 dev1.0（242f1ec32，dev1.0 与本分支无内容差异，2026-12-09 核对）

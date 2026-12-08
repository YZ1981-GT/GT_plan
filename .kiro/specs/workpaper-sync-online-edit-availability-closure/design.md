# 设计：底稿在线编辑可用性收口

原则（用户 2026-12-08）：只改现有，不新增功能。下面每一项都落在已有脚本、服务或提示上；新代码只出现在被改的这些文件里。

## 1. 现状核对

### 1.1 两个方向都已经是按钮触发

- 网页 → OnlyOffice：前端点「在线编辑」才调 `POST …/materialize-from-store`（`wp_sync_router.materialize_from_store` → `store_materialize`），网页上每次保存不会触发。
- OnlyOffice → 网页：`WorkpaperSyncEditorHost.onForceSaveClick` → `forceSave` → 后端强制保存 → 回调落盘 → 提取写回；没改动就直接离开。

所以本 spec 不改触发方式，也不新增「导出 Excel / 上传 Excel」路径。

### 1.2 失效版本是第一位的问题

只读探针（与 `adapters.registry.assert_contract_identity_frozen` 同一判据：bundle 的 `contract_slot_digest` 对 `load_contract(adapter_id).canonical_sha256`）：

| 客户 | 当前版本 | 失效 |
|---|---|---|
| 重庆和平药房连锁 | 72 | 34 |
| 重药控股安徽 | 20 | 11 |
| 【测试】4 家 | 4 | 4 |
| 其他 | 3 | 0（1 个 `opaque-*` 无契约） |

失效版本在界面上表现为「在线编辑不可用」（`entry_readiness` 判 `CONTRACT_DRIFT` / `PUBLISHED_IDENTITY_DRIFT`，fail-closed），不会写错数，但用户用不了。原因是改模板 / 契约后没人重发布：今天 D1 就是这样，而且 `republish_entry_from_template.py` 不先发新定义，被 `StaleAdapterError` 拒，只能换 D1 专用脚本。

### 1.3 映射错误集中在少数入口

`working_paper_sync_operation` 失败 / 被拒 259 次，只涉及 5 个入口：D4 营业收入（行集合不一致 45、行身份标记缺失 35、往返不一致 40、受管区外漂移 17 等）、D2 应收账款（往返不一致 12、命令服务返回码 4 / 1 等）、A5-1、G7、H1 各少量。11 月仍出现的只有 D4 三类。静态四路检查另报 N1 instrumentation 失败。

### 1.4 体检脚本现状

| 脚本 | 覆盖 | 问题 |
|---|---|---|
| `scripts/e2e/verify_bidirectional_roundtrip.py` | 92 个入口的静态四路（模板哨兵、插桩、契约一致、空 store 投影）+ `--pg` 查 entry_state / representation 存在 | 不比对冻结 digest，看不出失效 |
| `scripts/e2e/verify_d1_full_book_real_stack.py` | D1 整册生成 → 提取 → 受管区外不变 → 等价 | 写死 D1 |
| `scripts/e2e/verify_d4_full_book_real_stack.py` | D4 同上 | 与 D1 脚本重复；现因结构 hash 漂移跑不起来 |
| `scripts/e2e/verify_*_oo94_roundtrip.py`（11 个） | L / I / J / N 各入口真实 OnlyOffice 往返 | 需要 OnlyOffice 在线，不在本 spec 改动范围 |

### 1.5 R1 实测（2026-12-07，共享库只读）

§1.2 的数字没排除已删除的底稿 / 项目，也没看运行时指针。按运行时同一口径重扫（底稿、项目、`wp_index` 均未删除；版本须被 `working_paper_sync_entry_state.current_representation_id` 指向）：

| 状态 | 份数 | 说明 |
|---|---|---|
| current | 23 | 三个 digest 全对、指针指向 |
| stale | 13 | 和平药房 9、重药安徽 4；槽位不一致以 contract + template + instrumentation 三项全变为主 |
| unbound | 6 | 均为重药安徽（F2 存货计价、G2、G5、J1、J2、L5），2026-10-03 发过版本但 entry_state 无行，界面报 `adapter_not_registered` |
| not_offered | 19 | manifest 生效能力不是 bidirectional（A5-1、B60、I1、H9 等），界面本不开放，不是重发布对象 |
| no_contract | 0 | |

【测试】项目已全部删除，不再计入。指针存在时 87/87 都指向最新一代，所以「取最新一代」与「取指针」只在没有指针时有差别。

整册真栈（`verify_full_book_real_stack.py --all-current`）：23 份 current 全部通过（materialize → extract → 反读覆盖 → G1 往返等价 → 受管区外不变）；首轮误把 J1 / L5 算成 current，就是在注册一步报 `adapter_not_registered` 才发现指针缺失，据此加了 `unbound`。脚本前后同步表行数不变（只读）。

静态四路：91/92，N1 `xlsx/gt-n1-deferred-tax-assets` 插桩失败（明细表 N1-2 声明的受管行区间末行 40）。

R2 输入 = stale 13 + unbound 6 = 19 份。

## 2. R1 全量体检

### 2.1 `verify_bidirectional_roundtrip.py --pg` 第 ⑤ 路

在现有 ⑤ 里，对每个「底稿 × 入口」当前版本（`working_paper_content_representation` 按 `(wp_id, entry_id)` 取最新 generation / created_at）比三项：

- `contract_slot_digest` ↔ `load_contract(adapter_id).canonical_sha256`
- `template_slot_digest` / `instrumentation_slot_digest` ↔ 入口模块现算的 template / instrumentation definition digest（与 `publish_definitions` 同口径，入口模块经 `delivered_contracts_ledger` 的 `provider_module` 取）

判 `current / stale / unbound / no_contract / not_offered`（后两项与运行时可见性、指针同口径，见 §1.5），按客户聚合输出，并用 `--json` 写结构化报告。现有 ①~④ 不动。

### 2.2 整册真栈脚本参数化

`verify_d1_full_book_real_stack.py` 改名为 `verify_full_book_real_stack.py`，不留旧名转发；调用方（文档、`test_d1_full_book_gate_open_pg.py` 等）实施时 grep 后一并改。参数：

- `--entry <entry_id>` / `--wp-id <id>`：单个
- `--all-current --report <R1 报告>`：报告里所有 `current` 版本

逐个执行现有 D1 脚本的同一流程：隔离 attach（`provider.attach_pilot_adapters` 或通用 `attach_adapters`，以入口模块实际暴露的为准）→ 取真实 substrate 字节 → 用底稿当前 store materialize → extract → `verify_unmanaged_regions`（before = 真实 substrate）→ G1 往返等价。只读：session 全程 rollback，产物写临时目录。

D1 脚本里的 D1 专有判断（store item 只从 `all_store_item_ids()` 取、非 rows/dict 受管 spec 显式报错）保留为通用规则；D4 脚本里写死的 `STORE_ITEM_IDS_D45_FIXED` 等如确有必要，改为从入口模块取。D4 脚本删除。

不能走这个流程的入口（入口模块不暴露所需函数），报告里记「未覆盖 + 缺哪个函数」。

### 2.3 报告形态

一份 JSON（`--json`）+ 终端摘要：每行 `client / project_id / wp_id / entry_id / state / stage / error_code / message`。R2 读 `state=stale`，R3 读 `state=current 且整册失败`。

## 3. R2 重发布一步化

改 `scripts/fix/republish_entry_from_template.py`：

1. 在现有 `resolve_rehash_plan` 之前加「发定义」一步：取入口模块（`delivered_contracts_ledger.provider_module`），用现有 `ReusingDefinitionPublisher` 调其 `publish_definitions`（即 `fix_d1_republish_representation.py` 第 ② 步的通用形态；73 个入口模块都有该函数）。已有同 digest 的 approved 定义就复用，否则新建。
2. `--check`：同一事务里发定义 + 解析计划后 rollback，报告「复用 / 新建」阶段与将发的 generation / revision。
3. `--from-report <R1 报告> [--client-filter …]`：逐个底稿独立 session、独立 commit；`live_editors > 0` 跳过；单个失败记入结果继续下一个。
4. store：沿用现脚本「用底稿当前 store」。若 store 行身份与模板骨架不匹配导致发布失败，报告具体字段，不改成传空 store（D1 专用脚本传空 store 是因为当时 D1 store 为空，不作通用做法）。
5. 写真实项目：脚本本身不设白名单，执行前由人逐批确认（spec 任务里写明放行步骤）；默认 `--check`。

`fix_d1_republish_representation.py`、`fix_l_cycle_republish_representation.py` 的功能被上述覆盖后删除；删除前 grep 调用方与文档引用一并改。

### 3.1 实施记录：预演误写共享库（2026-12-08）

首版 `--check` 写成「发定义 → 取计划 → `publish_first_generation` → `session.rollback()`」。`publish_first_generation` 的文档写「不 commit 事务」，实际经 `ContentMutationService.commit` 自己 `session.commit()`（平台唯一 commit 出口），回滚不掉。两次预演（14:34、14:38 UTC）因此真的发布了：

- 新增 content version 21、representation 21、definition bundle 10；第二次的 12 份成为当前版本（和平药房 F2 特殊存货、F2 盘点、K1、K3、N4；重药安徽 F1、F3、F4、D4、J1、L5、G5），第一次的 9 份被第二次取代、不再是当前版本。J1 / L5 / G5 原来没有指针，现在有了。
- 业务数据未动：`checklist_responses` 无更新，store 只作输入。旧版本行都还在。
- 发布后体检：current 23 → 35，整册通过 31；新发布的 12 份里 F2 盘点、K1、L5 在注册一步报「主 sheet 锚点未能唯一对齐」，D4 反读缺 5 张表，见 §4。

修法：`--check` 改为会话挂在外层事务的保存点上（`join_transaction_mode="create_savepoint"`），`ContentMutationService` 的 commit 只释放保存点，最后整体回滚。复跑 19 份预演，7 张同步表行数、指针最大更新时间、全部底稿 revision 摘要前后一致。

是否保留这 12 份由用户决定；回退 = 把 `working_paper_sync_entry_state` 指回各自今天之前的最新版本、删掉 J1 / L5 / G5 三行。

## 4. R3 映射失败修根因

顺序：R2 把失效版本（含 D4）重发布 → R1 重跑 → 只处理仍失败的。已知候选：

| 候选 | 首个排查点 |
|---|---|
| N1 递延所得税资产插桩失败（受管行区间） | `phase5_n1_*` 的受管区声明与权威模板 R40 附近实际行 |
| D4 受管区外结构漂移 | `verify_unmanaged_regions` 报的首个字节差异位置 |
| D4 往返不一致 | `roundtrip_equivalence` 报的 missing / extra 字段 |
| D4 `NameError`（11-17） | 操作记录 `error_detail` 指向的函数 |

每类：真实底稿回放复现 → 修主代码 → 用该形态做夹具的回归用例 → 磁盘变异证明。禁止放宽等价判据、加豁免或改报告口径。

## 5. R4 不再悄悄失效

- `check_sync_provider_golden_digest.py --update`：digest 有变化的 provider，额外打印「已发布的在线编辑版本需重发布：`republish_entry_from_template.py --from-report …`」。不连库。
- `entry_readiness._reason` 的 `CONTRACT_DRIFT` / `PUBLISHED_IDENTITY_DRIFT` 文案改成用户能看懂、能找谁的话（如「底稿模板已更新，需要管理员重新发布在线编辑版本」）；技术说明保留在 detail。前端 `entrySyncPresentation` 标题副文案改为优先显示 reason.message，不再统一显示「当前 adapter、契约或发布版本未通过运行时校验」。

## 6. 不做

- 不新增导出 / 上传 Excel 路径、不改按钮触发方式、不改房间 / 租约。
- 不改 11 个 `verify_*_oo94_roundtrip.py`（需要 OnlyOffice 在线的真实往返）。
- 建议第 2~5 项（导入导出统一到契约、上传 Excel 复用提取流程、LLM 采纳写回、样板代码归并）另立 spec。

## 7. 风险

- 批量重发布写共享库：每批前 `--check`、逐批用户放行；推进的是新 generation，旧版本可查。
- 重发布后用户在线编辑看到的是新模板结构（如 D1 新的固定行），属预期。
- 参数化后部分入口可能第一次被整册真栈检查，暴露出原本没人发现的失败：如实进 R3 清单，不因数量多而降低判据。

## 8. 实施结果与复盘（2026-12-08）

### 8.1 结果

- 可见 61 份已发布版本：current 42 / not_offered 19，stale / unbound 0（开工时 current 23 / stale 13 / unbound 6）。整册真栈 42/42 通过，静态四路 92/92。
- 重发布 19 份：12 份为预演误写（§3.1，用户定保留），7 份经用户放行按客户两批执行；业务数据（`checklist_responses`）无一行变化。
- 回归：选 188 个相关测试文件，对 HEAD 基线 worktree 逐例比对，新增失败 0（唯一新增是本 spec 的真 PG 用例在无库环境报连接失败），顺带修好基线红 22 例；新增逻辑磁盘变异 14 组全红（另 1 组等价变异如实登记）。

### 8.2 修掉的根因（都在平台主代码）

| 现象 | 根因 | 修法 |
|---|---|---|
| 版本存在但界面「未注册」 | 运行时只认 entry_state 指针，体检只看最新一代 | 体检加 `unbound` 态；重发布对缺指针走 `ensure_first_publication` |
| 预演写库 | 发布链内部自己 commit | `--check` 挂外层事务保存点 |
| 同 sheet 两段注册失败（L5 / K1 / F2-25） | observer 只按 sheet_key 对齐 | 按冻结 `uuid_column_letter` ↔ 契约 `uuid_col` |
| 反读缺第二段（K1 / G1 / G3 / G9） | attach 漏兄弟 binding | 补 `instrumentation_specs_fn` / `attach_sibling_bindings` |
| G 审定表结构漂移 | 审定表只进契约没进插桩 | `mount_adjudication_static_sheet`；变动率裸 IF 改 `auto_source`；按列 mode 与模板冲突的 7 张关闭 |
| 发布取到旧 bundle | 判据 A 只按 approved_at 取 | 与磁盘契约一致的 bundle 优先 |
| G3 主表「匹配到 2 张」 | 主表推导不认同 sheet 多段 | 按首张 spec 的 UUID 列 |
| G3 / J2 被 OOXML 门拒 | 模板带断链外部关系 | 净化模板（受管 sheet 0 diff） |
| K2 footer 找不到 | 本册措辞不同 | K 内核可选 `footer_marker` |
| F2-47 `#DIV/0!` | 公式格错误缓存值按 amount 规范化 | 错误值去 `<v>` 交给重算 |
| N1 插桩失败 | R40 占位行算进受管区 | 受管到 R39 |
| 失效后用户只看到「未通过运行时校验」 | 文案是技术说明 | readiness 文案改为可执行的话，前端优先显示 |

### 8.3 复盘

1. **「不 commit」的文档不可信，预演必须在事务外层兜底**：`publish_first_generation` 文档写「不 commit 事务」，实际经唯一 commit 出口提交。只要被调方可能 commit，「走完再 rollback」就不是预演。已改为外层事务保存点，并用真 PG 用例钉住「被调方 commit 后仍整体回滚」。
2. **登记过的已知缺口就是现成的修复清单**：`KNOWN_UNCOVERED`（13 张审定表）、`test_attach_wiring_completeness`（K1 / G1 / G3 / G9）、被 xfail 的 L5 消歧用例，都在 HEAD 上红着或被豁免，正是这次在线编辑不可用的根因。看到「已登记缺口」先问它是否就是当下问题。
3. **体检判据也会误报**：D4「反读缺 5 张表」是覆盖判据把静态表算进去了；第一版改成「projection 有行才比」又会漏掉 K1 那类缺口（真实 store 常为空），最后改为按契约行身份表比，并用真栈变异确认仍能抓到。
4. **分批写库前先复核清理脚本的作用面**：清理 definition_store 孤儿件时漏追模板二级引用，删掉了 3 个已入库 bundle 引用的模板件，按 sha 从权威模板恢复，并对全库 approved 定义逐件核对文件存在（9 月遗留的未入库件不是本次造成）。

### 8.4 未做 / 后续

- G1~G10 审定表要支持在线编辑，需要审定表按格声明 mode（另立 spec）。
- `test_attach_wiring_completeness` 仍有 F2 / F3 / F4 / F5 / H3 / H7 / I5 的形态红（真栈已通过的几条是判据没认出兄弟 binding 的写法，属判据过期），未在本 spec 处理。
- G4 / G6 ECL 两条契约没有 attach 入口，definition_store 判据仍为它们报红（已登记）。
- 重发布后的 OO 真实验收证据需按新身份重录（界面显示「验收证据待更新」）。

# 设计：底稿双向同步第一期验收

## 1. 现有发布链与它的缺口

一条入口从「有取数模块」到「能双向」要走的链（代码现读）：

| 步骤 | 现有实现 | 目标底稿怎么挑 | 缺口 |
|---|---|---|---|
| 定义与 bundle 发布 | `fix_task76_provision_projection_definitions.py` | 支持 `--project-id` | bundle 是全局的，已存在则复用；不另写到测试项目 |
| 首版发布 | `fix_projection_first_publication.py --apply`；运行时 `first_publication_on_demand.ensure_first_publication` | 宿主脚本**全库**按 `TARGET_ORDER_SQL` 挑，`resolve_projection_target` 支持 `project_id` 但宿主没传 | 加 `--project-id` |
| 结构一致性预检 | `fix_projection_representation_rehash.py --check` | 取全库**最早**的可见版本 | 加 `--project-id`：只看该项目底稿上的版本 |
| 注册预检 | `check_pending_entry_runtime_readiness.py` | `ORDER BY wp_id LIMIT 1`，不看项目与可见性 | 加 `--project-id`、`--entries`、`--output`，并把已终裁入口也纳入（名义双向 27 条要用） |
| 写 overlay | `apply_pending_runtime_adjudications.py` | 读写死在已归档 spec 目录下的两份证据文件 | 加 `--runtime-evidence` / `--preflight-evidence` / `--roundtrip-evidence`，默认值不变 |
| 往返验证 | 只有 J1 专用脚本 | 显式 `--project-id --wp-id` | 新建通用版（§3） |

请求期注册按目标底稿绑定（`target_bound_registration.bind_registration_to_target`）：入口级注册只要**任一可见**底稿有版本即可，所以只在【测试】项目上发布，清册层面的裁决对真实项目同样生效；真实项目的底稿第一次进入在线编辑时会按需发布首版（这是现有设计，不在本期改）。

🔴 风险：【测试】项目若被软删，它上面的版本对入口级注册不可见，只在它上面发布过的入口会退回「名义双向」。⇒ 验收完成后**保留**该项目，并在 memory 记明；清理另议。

## 2. 【测试】项目

`backend/scripts/seed/seed_wpsync_acceptance_project.py`（正式工具，第二、三期复用）：

- 项目名 `【测试】底稿双向同步验收有限公司_2025`，按名字幂等：已存在就复用，不重复建。
- 用 `project_wizard_service.create_project` 建项目（照 `seed_note_text_batch_uat.py` 的写法）。
- 底稿编码取自 `workpaper_sync_entry_wp_code_adjudication.json` 里第一期入口的 `wp_codes`，用 `TemplateEngine.generate_project_workpapers(selected_codes=...)` 生成。
- `--entries` 指定入口清单（默认第一期 51 条，清单放 `backend/data/workpaper_sync_phase1_entries.json`，含分组：`nominal_bidirectional` / `t1_pending`）。
- 输出项目 id 与「入口 → 底稿 id」对照到 JSON，供后续脚本读取。

## 3. 通用往返验证

`backend/scripts/e2e/verify_entry_oo_roundtrip.py --project-id <id> --entries <...> --evidence-dir <dir>`：

逐入口：
1. 在该项目上取入口的底稿，`build_production_registry` + `bind_registration_to_target` 拿到 adapter。
2. `CanonicalResolutionService.resolve(extract)` 拿已发布底板（substrate）。
3. 用平台的 store 投影入口（`read_store_payload` + 取数模块的投影函数）得到 HTML 侧投影，`adapter.materialize` 生成 xlsx。
4. 在 xlsx 里按契约的**可编辑字段**写入合成值（数字字段写可识别的金额，文本字段写标记串；公式字段和受保护区不动）。
5. 经 OnlyOffice ConvertService 重存（复用 J1 脚本的 `oo_resave`，带 JWT）。
6. `adapter.extract` 抽回投影，逐字段核对第 4 步写入的值都回来了，未改的字段不变；再走 J1 脚本同款等价判据。
7. 全程只读库：核对该底稿 `checklist_responses` 指纹前后一致。
8. 证据落 `<evidence-dir>/<entry>.json`：入口、底稿、OnlyOffice 版本、提交号、四个定义摘要、改了哪些字段、结论。

先在一条已经一致的终裁入口（D2 应收明细或 H1）上把工具跑通，再铺开。

## 4. 名义双向 27 条（R2）

对每条：§2 项目上发布首版 → 结构预检 `already_consistent` → 注册预检 `runtime_ready` → §3 往返通过。四步都过的，在 overlay 补 `evidence_patch`（`contract_test` 指向注册预检证据、`browser_case` 指向往返证据）。失败的逐条看根因：
- 取数模块或契约缺陷 ⇒ 修；
- 修不了 ⇒ overlay 去掉 `capability`/`adapter_id`，降回待裁决并写明阻断项，同时改掉对应的旧测试判据。

## 5. T1 待裁决 24 条（R3）

按缺陷类型分批，每批修完跑 §4 同一套四步：

| 批 | 入口 | 做什么 |
|---|---|---|
| A 只差发布 | D7、G4/G6 预期信用损失、H2、H4、I5、K10、N5 | 在测试项目发布后跑四步 |
| B 结构漂移 | D5、D6、H3、H9、I1、I3、M6、N1、N2、N3 | 找漂移来源（模板改过 / 契约改过），按 `template → instrumentation → contract → bundle → representation` 重新发布 |
| C 代码缺陷 | E1（编码）、D3（契约）、C 循环控制测试（冻结锚点） | 逐条修取数模块或契约 |
| D a51 | a51 | 改成按存储项组织（参照 C 循环控制测试的逐字段存储做法）、修宿主回写函数 |
| E D2 检查工作簿 | gt-d2-inspection | 新建独立宿主组件（文件路径直接派生入口 id），删补充入口规则，matcher 与主 D2 用 sheet_key 区分 |
| F 目标单向 | B60 | 摸底显示它缺 HTML 对端结论；先查清有无 HTML 对端再定双向或单向 |

全部通过的批次，按 `apply_pending_runtime_adjudications` 的规则写 overlay、重生成清册与产物，并改写钉住旧状态的测试。

## 6. 测试与验证

- 工具改动（§1 的 `--project-id` 等）：单测覆盖「指定项目只挑该项目底稿」与「不指定时行为不变」，变异检验打红。
- 往返工具：用一条已一致入口跑通，并做一次故意改坏（如抽取时丢一个字段）证明它能报失败。
- 每批改完：相关 `backend/tests/workpaper_sync` 测试对 HEAD 做差集；生成器 `--check` 退出 0。
- 浏览器：每循环挑一条，在测试项目上进在线编辑改值、切回页面核对。
- 共享库指纹：开始前对真实项目的 `working_paper_sync_entry_state` / `working_paper_content_representation` / `checklist_responses` 做指纹，结束后比对。

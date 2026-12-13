# Implementation Plan: 公式中心机制通用化与 D1 覆盖面

## Overview

按交付单元合并为 14 个工作任务 + 3 个检查点（批 1 通用化 / 批 2 覆盖面 / 批 3 D2 接入各一次提交推送，最后 PR 合入 dev1.0）。语言：后端 Python 3.12（hypothesis），前端 TypeScript / Vue 3（vitest + fast-check）。设计见 design.md（C1~C12、P1~P12、待决 Q1~Q10），需求编号 R1~R13。

**依赖关系**：1 → 2、3（可并行）；3 → 4、5（可并行）；2、4 → 6；4、5、6 → 检查点 7；7 → 8、9、11（可并行）；8 → 10；8、9、10、11 → 12 → 检查点 13；13 → 14 → 15；15 → 16 → 检查点 17。

**通用纪律**（每个任务都适用，不再逐条重复）：
- 改文件前看 `git status` 与该文件 diff，只动本 spec 的行；他会话的未提交改动不碰。
- 后端用例设 `DATABASE_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/nonexistent_iso_db`；连共享库的验证单独跑并回滚或按备份还原；hypothesis `max_examples=5`，fast-check `numRuns: 5`。
- 变异一律进程内改内存文本，不写磁盘；写共享库前确认没有变异脚本在跑。
- 临时脚本、截图、对账输出放 `tmp_formula_center_generalization/`。
- 改了 JSDoc 标签就重跑生成器 `--write` 并带上生成物；改了 D1 前端计算就重建离屏执行器产物（`node node_modules/vite/bin/vite.js build --config tools/headless-disclosure/vite.config.ts`）。
- 勾选须有代码 + 测试通过证据；未实测的如实不勾，写「代码已改但未实测」。
- 待决问题未获答复时按 design「待决问题」推荐值执行，并在任务备注写明采用了哪条推荐。

## Tasks

- [x] 1. 基线：未提交 D1 修复合入 dev1.0 与回归基线
  - [x] 1.1 未提交修复走 PR
    - 先问清主工作区 18 个未提交文件（D1 中文标签 / 0 显示 / `Binding.unit` / 行视图与面板改动、`test_d1_value_source_labels_chinese.py`、`sourceValueFormat.ts`）与左栏 sheet 识别修复的所属会话是否已完成；完成后按 design「提交与分支 · 基线」导出到 verify_wt，推 `work/2026-12-13-d1-label-zero-unit` 并开 PR 合入 dev1.0；未完成则等待，不替他人提交半成品
    - 验收：PR 已合入；`git fetch --prune` 后 `origin/dev1.0` 含这批文件；主工作区对应文件与远端一致
    - _Requirements: R13.4_
    - 备注（2026-12-13）：所属会话确认后提交 24 个文件（21 改 + 3 新增，含左栏全册上下文修复与 memory.md），分 4 个提交 e6a9022fe / c2e6bda2d / d91332314 / 01ff95de2，版本 v1.0.521；PR #37 合入 dev1.0，合并提交 3dabfe846，远端工作分支已删。回归：`gen_d1_formula_meta --check`（84 条）/ `gen_formula_push_owned_keys --check`（178 键）/ 暂存树自洽 / 行数门（改动文件）均 exit 0；spec 索引与目录守卫 27 passed；后端 formula_management + formula_hub 全量（隔离库名）与 8379a4d10 同批基线失败集合均为 51 项，差集新增 0、修复 0（通过 3179 → 3187）；前端 components/formula + shell/formula + FormulaManagerDialog 101 文件 1218 passed / 3 skipped / 0 失败。主工作区 24 个文件与 origin/dev1.0 行尾归一后逐个一致，本地 dev1.0 已前移到 3dabfe846
  - [x] 1.2 本 spec 分支、基线与 D1 对账采集
    - 基于合入后的 `origin/dev1.0` 建 `tmp_formula_center_generalization/verify_wt`（分离头 + lock）；在基准上跑 design「回归口径」全部选集，保存失败集合 `baseline_failures.txt`
    - 采集 D1 四项对账基准：`d1.json` 副本、共享库 D1 底稿 449c1fc8 的 `GET /formulas`（开关开 / 关各一份）、该底稿值来源全部标签、最近运行记录 `detail.checks`，存 `d1_before_*.json`；`GET /formulas` 5 次中位记入备注
    - _Requirements: R13.3, R5.3_
    - 备注（2026-12-13）：verify_wt = `tmp_formula_center_generalization/verify_wt`，分离头 3dabfe846（`git fetch --prune` 后的 origin/dev1.0），已 `worktree lock`；内含一次性 `audit-platform/frontend/vitest.wt.config.ts`（基础配置 + `resolve.preserveSymlinks` + include 读 `front_selection.txt`）与 `node_modules` 联接，保留到任务 17 清理，推送前临时移出。
      - 回归基线（`baseline_failures.txt`，后端 / 前端分段，写明选集与命令；差集脚本 `diff_failures.py <基线> <候选> [--section 后端|前端]`，输入 junit XML / vitest JSON / 节点清单 / 本基线文件，有新增退出码 1）：后端 4992 例（formula_management + formula_hub + `test_formula_push*.py` 63 个文件 + `test_note_direct_binding.py`，`run_backend.ps1`）passed 4632 / skipped 304 / failed 51 / error 5，失败 56 项全为环境类（TestClient 收尾 CancelledError 42、提交型夹具拒绝非快照库 6、隔离库名不存在 6、`test_pg_harness` 需真实 PG 2）；其中 formula_management + formula_hub 的 51 项与任务 1.1 的 PR #37 候选集合逐项相同，另 5 项是本次新纳入的 `test_formula_push_*_pg.py`。前端 193 个文件（components/formula 82、shell/formula 17、文件名含 d1/D1 52、d2/D2 41、FormulaManagerDialog* 4，去重）2505 例 passed 2502 / skipped 3 / 失败 0，无超时，没有需要标为偶发的用例。`vue-tsc --noEmit` 本任务未跑，留到任务 11.1 与改动后同批比。
      - D1 对账基准（`d1_capture.py before`，cwd = 主工作区 backend，只读）：`d1_before_meta.json`（`d1.json` 原样字节，49551 字节，84 条）；`d1_before_formulas_on.json`（HTTP `GET /api/workpapers/449c1fc8…/formulas` 的 data，surfaced 98 条，6 次响应逐字节一致）；`d1_before_formulas_off.json`（取法：进程内调用路由函数 `wp_formula.list_formulas`，临时设 `settings.D1_INSTANCE_CATALOG_ENABLED=False`、独立会话结束回滚，不改运行中服务配置；surfaced 84 条；同法开关开取一份与 HTTP 结果相同，证明取法等价）；`d1_before_value_labels.json`（`formula_value_provenance` 中 `wp:449c1fc8…:` 前缀 92 条，含 value / label / rule / 输入原子，去掉 run_id、attempt_id、computed_at、computed_by）；`d1_before_checks.json`（运行 585a1396-5f8a-4b07-abcd-01858e913fe3，succeeded，完成于 2026-12-13T13:10:38Z，勾稽 2 项 `d1.provision_gap`、`d1.prior_adjustment_not_rolled`，均 ok、diff 0）；汇总 `d1_before_summary.json`。`after` 模式逐项比较 before（meta / formulas 逐字节，不同时列逐键差异；值来源按 value_key；checks 比勾稽列表），`--rerun-push [--steps push_formulas]` 在采集前三项之后走统一刷新重跑推送再取 checks；本任务未触发刷新。
      - `GET /formulas` 预热 1 次后计时 5 次：116.8 / 158.2 / 112.6 / 153.3 / 119.8 ms，中位 119.8 ms（前一轮采集中位 114.8 ms）

- [x] 2. 通用元数据生成器（C2）
  - [x] 2.1 `gen_formula_meta.py` 与 D1 薄包装
    - 新建 `backend/scripts/gen/gen_formula_meta.py`（`GenConfig` / `CONFIGS` / `--subject`）；`gen_d1_formula_meta.py` 改为薄包装，模块属性 `SCAN_GLOBS` / `SHEET_LABELS_FILE` / `OUTPUT_PATH` / `EXPANDS` / `scan_sources` / `collect_sources` / `render` / `main` 保留
    - 验收：`gen_formula_meta.py --subject D1 --check` 与 `gen_d1_formula_meta.py --check` 都返回 0，`d1.json` 与 `d1_before` 逐字节相同；`test_d1_formula_meta_gen.py`、`test_d1_instance_catalog_guards.py` 不改 import 全过；不指定 Subject 时全部处理、构造一个出错配置返回非 0
    - _Requirements: R1.1, R1.2, R1.3, R1.4, R1.5_
    - 备注（2026-12-13，未提交）：新建 `backend/scripts/gen/gen_formula_meta.py`（由旧文件拷出再改，解析逻辑不动）：`GenConfig` 六字段 + `CONFIGS={"D1": …}`；`_LABEL_MAP_RE` 改 `_label_map_re(sheet_map_name)`（lru_cache 现编）；`parse_known_sheets(text, sheet_map_name=D1)`、`_group_to_entry(…, config=D1)`、`scan_sources(sources, config=D1)`、`collect_sources(config=D1, src_root, *, reader)`；单科目处理抽成 `run_subject(config, check, output, rerun_hint)`；`main(argv, *, configs=None, rerun_hint=None, description=None)` 支持 `--subject`（可重复、大小写不敏感）/ `--write` / `--check` / `--output`（仅单科目可用，多科目返回 1），多科目全部处理完返回第一个非 0 退出码。错误与提示文字里的科目名、标签表文件与变量名取配置值，D1 下逐字不变；`--check` 漂移提示在通用入口写「请运行 gen_formula_meta.py --subject {科目} --write」，经薄包装运行仍是原文「请运行 gen_d1_formula_meta.py --write」。`gen_d1_formula_meta.py` 改为薄包装（369 行 → 61 行；通用模块 404 行）：复制通用模块全部非 dunder 名字（含 `_normalize_newlines` 等下划线辅助），`SCAN_GLOBS` / `SHEET_LABELS_FILE` / `OUTPUT_PATH` / `EXPANDS` 绑定为 D1 配置值；`scan_sources` / `collect_sources` / `main` 每次调用按这些属性的当前值拼配置，所以 monkeypatch 能生效；直接按路径运行与包内导入都可用。全仓引用 grep：只有两个既有测试文件 import 它（都不 monkeypatch，只用 `gen.CATEGORIES` / `scan_sources` / `collect_sources` / `render` / `diff_ids` / `sort_key` / `parse_known_sheets` / `SHEET_LABELS_FILE` / `OUTPUT_PATH` / `FIELDS` / `ScanResult` / `_normalize_newlines` / `main`），其余是注释与文档；`scripts/run.py`、`.git-hooks`、CI 没有调用。
      - 验收：两个 `--check` 均 exit 0（84 条），不带 `--subject` 的 `--check` exit 0；`--subject d1 --write --output` 写出物与 `d1_before_meta.json` 逐字节相同（49551 字节），仓库 `d1.json` 未变。新用例 `tests/formula_management/test_formula_meta_gen_config.py` 8 例（`--subject D1 --check` 通过 / 漂移 exit 2 并点名科目与新增·删除·改动 id / 不指定科目遍历全部 / 出错配置排在 D1 前时返回 1 且 D1 仍处理、出错不写生成物 / `@expand` 白名单按科目 / `--output` 仅单科目 / 错误文字取配置值 / 薄包装绑定 D1 且 patch 生效），连同两个既有文件共 57 passed；进程内变异 6/6 打红（多科目退出码后者覆盖、首个科目即返回、表名写死 D1、只处理第一个科目、`@expand` 白名单写死 D1、薄包装忽略模块属性），变异脚本 `mut_gen21.py`。
      - 回归：cwd=backend、隔离库名，`tests/formula_management -k "d1 or meta_gen"` 507 passed / 0 failed；`diff_failures.py` 对 `baseline_failures.txt` 后端段新增 0（显示「修复 56」是因为子集选集没跑那些环境类用例，不是真修复）。
      - 未做：任务 2.2 / 2.3 的性质测试；`collect_sources` 未强制把页签标签表纳入扫描（D1 的 `composables/d1*.ts` 已覆盖 `d1SheetLabels.ts`），D2 配置时 `scan_globs` 须覆盖其标签表文件，否则报「读不到 …」。
  - [x] 2.2 性质测试：生成器配置化等价
    - **Property 1: 生成器配置化等价**（参考副本取自基准提交的 `gen_d1_formula_meta.py`）
    - **Validates: Requirements 1.2**
  - [x] 2.3 性质测试：元数据渲染往返
    - **Property 2: 元数据渲染往返**
    - **Validates: Requirements 1.6**

- [x] 3. Subject 登记与通用值绑定 / 值组装（C1、C4）
  - [x] 3.1 登记、绑定、组装三个通用模块
    - 新建 `formula_hub/formula_subjects.py`（D1 一项）、`formula_value_bindings.py`（含 `"{前缀}*"` 通配）、`formula_values.py`；`d1_value_bindings.py` 加 `SUBJECT_BINDINGS` 并把旧函数改为 `subject="D1"` 包装；`d1_formula_values.py` 改为包装；`checklist_aggregates._field_label` 改按条目前缀找 Subject
    - 新守卫 `tests/formula_hub/test_formula_subjects_registry.py`：每个登记路径可 `resolve`；绑定模块与登记模块只 import 标准库（ast）；跨 Subject `(条目, 字段)` 不相交
    - 验收：`test_d1_value_bindings*.py`、`test_d1_formula_values*.py`、`test_d1_formula_text_single_source.py` 不改断言全过；D1 值来源标签与 `d1_before` 逐条相同
    - _Requirements: R3.1, R3.2, R3.3, R3.4, R3.5_
    - 备注（2026-12-13，主工作区 dev1.0 = 3dabfe846，未提交）：
      - 新增 `formula_subjects.py`（`SubjectSpec` / `SUBJECTS["D1"]` / `META_SUBJECTS` / `meta_path` / `resolve`（lru_cache）/ `subject_for_item`（按 `item_prefixes` 最长前缀找科目，`_field_label` 用）；D1 的 `expand_plugins` / `facts_loader` 留空待 4.1、`check_producer` 为 None 待 5.1，均有注释）、`formula_value_bindings.py`（`Binding` / `UNITS` / `SubjectBindings` / `build_indexes` / `label_ref` / `bindings_for` / `value_shape` / `shape_of` / `check_bindings` / `cross_subject_collisions`；逐行判定 `is_each_row` = `"*"` 或 `"{前缀}*"`，视图按科目缓存、登记对象换了即重建）、`formula_values.py`（`attach_values` / `attach_check` / `single_value_key` 带 subject；逐行前缀 = `wp:{wp}:{item}:{row 前缀}`，`"*"` 时与原实现逐字相同）。
      - `d1_value_bindings.py` 只留数据与 `SUBJECT_BINDINGS`，`Binding` 等从通用模块重导出（`vb.Binding is fvb.Binding`），旧函数签名不变（传 `bindings=` 时仍现建索引）；`d1_formula_values.py` 改为 subject="D1" 包装；`checklist_aggregates._field_label` 改为 `subject_for_item` → 通用 `label_ref` → `meta_name(科目, …)` → `_D1_FIELD_NAMES` → 原字段名。两个纯模块只依赖标准库与彼此 / `formula_meta`，`checklist_aggregates` 顶层 import 它们不引入循环，科目绑定经 `resolve` 懒加载。
      - 白名单：`test_d1_value_bindings.py` 新增 `SAME_PACKAGE_PURE_MODULES = {"app.services.formula_hub.formula_value_bindings"}`（按完整模块名逐个登记，写明理由：重导出同一个 `Binding`，该模块的纯标准库由新守卫传递闭包断言），`non_stdlib_imports` 只对该模块（含 `from 父包 import 该子模块`）放行；原有断言与 3 个 import 变异未改，仍打红。
      - 新守卫 `tests/formula_hub/test_formula_subjects_registry.py` 18 例：登记路径逐项 `resolve`（None / 空串跳过）、登记形状、D1 登记即 `d1_value_bindings` 数据、`PURE_MODULES`（formula_subjects / formula_value_bindings / formula_meta）各自 ast 只 import 标准库（`sys.stdlib_module_names`）或彼此、跨科目 `(条目, 字段)` 不相交；变异（进程内构造撞键表、三种写错的登记路径、两入口模块各注入 4 种非标准库 import）全部打红。
      - 验收：`test_d1_value_bindings*.py`、`test_d1_formula_values*.py`（含 fault）、`test_d1_value_source_labels_chinese.py`、`test_d1_check_status_properties.py`、`test_d1_formula_instance_checks.py`、`formula_management/test_d1_formula_text_single_source.py` + 新守卫 97 passed，断言未改。D1 值来源对账（`tmp_formula_center_generalization/d1_label_compare.py`，只读共享库、会话 rollback）：进程内读 449c1fc8 的 checklist（`linkage_d1._read_responses`）、四表种子（同 `d1_value_sources.save` 的开关口径）与已审批分录组，跑 `checklist_value_sources.records(…, "D1")` + `d1_value_sources.all_records`，按 value_key 与 `d1_before_value_labels.json` 的 `last` 比 label / rule / 输入原子 (kind, key, source_ref) 多重集（库里原子按 key 排过序、值为字符串，故不比原子顺序与值）：92 / 92 条全部相同。另在 verify_wt（基准代码）跑同一脚本：共有 91 键中 87 键 value / label / rule / 原子逐字相同，差异只在 `D1-cat-rows`（verify_wt 进程四表种子没生效，走了「手工录入」分支，`d1_value_sources` 本任务未改），不涉及本次改动。前缀通配冒烟（`t31_prefix_probe.py`，进程内临时登记科目）：`"net-*"` 只数 net- 行、`"*"` 数全部逐行，前缀字段符合设计。
      - 回归：cwd=backend、隔离库名，`tests/formula_hub tests/formula_management -k "d1 or checklist or subjects"` 871 passed / 0 failed；`diff_failures.py baseline_failures.txt t31_junit.xml --section 后端` 新增 0（「修复 56」是本选集未选中的基线环境类失败，不算修复）。ruff 对改动文件只报 `checklist_aggregates.py:176 ChecklistSpec` F821（改动前已有，非本任务行）。
  - [x] 3.2 性质测试：多科目值绑定视图
    - **Property 5: 多科目值绑定视图**
    - **Validates: Requirements 3.1, 3.4**
  - [x] 3.3 性质测试：值组装只用已有记录（含前缀通配）
    - **Property 6: 值组装只用已有记录（含前缀通配）**
    - 变异：前缀通配退化为 `*` ⇒ 红
    - **Validates: Requirements 3.5**

- [ ] 4. 通用实例服务、展开插件、开关与接线（C3、C6）
  - [x] 4.1 `formula_instance.py` 与 D1 门面
    - 新建 `formula_hub/formula_instance.py`（含按 Subject 筛选的 `_latest_checks`）；`d1_formula_instance.py` 改为 D1 Subject 定义 + 门面（两插件、`facts_loader`、旧名重导出、`InstanceSnapshot` 兼容工厂）；逐个核对 12 处 `monkeypatch.setattr(fi, …)` 的目标在门面上仍生效
    - `config.py` 加 `FORMULA_INSTANCE_SUBJECTS`（本批默认 `"D1"`）；`wp_formula.py` D1 分支换成按 `META_SUBJECTS` 分派（净增 0 行，`check_file_size.py` 通过）
    - 验收：`tests/formula_hub/test_*d1*.py` 与 `tests/formula_management -k d1` 不改断言全过；`GET /formulas`（开关开 / 关）与 `d1_before` 逐字节相同
    - _Requirements: R2.1, R2.3, R2.4, R2.5, R5.1, R5.2, R5.3, R5.4, R13.1, R13.5_
    - 备注（2026-12-13，主工作区 dev1.0 = 3dabfe846，未提交）：
      - 新增 `formula_hub/formula_instance.py`（470 行）：`Instance` / `ExpandPlugin` / `Snapshot(subject, wp_id, sheets, facts, values, checks, checks_at)` / `_canonical_sheets` / `_placement`（`{code}-1`）/ `_sheet_order`（`^{code}-(\d+)$`）/ `stable_id`（`{code}:`）/ `_entry` / `_plan` / `build_entries(spec, meta, snap, *, sheet_codes_of)` / `static_entries` / `degraded_entries` / `manifest_sheet_codes(db, wp_id, spec)` / `_read_wp_values` / `_project_year` / `_latest_checks(db, project_id, year, code)` / `load_snapshot`（清册 → facts_loader → 年度 → 值来源 → 运行记录，各步保存点同现状）/ `build_for_wp` / `surfaced`（三级回退）/ `surfaced_for_wp(db, wp, subject)` / `instance_on` / `instance_subjects`，`META_SUBJECTS` 从 formula_subjects 重导出；未登记的 `expand` 抛错 ⇒ `_plan` 单条回退 `degraded` + warning（R2.3）；日志文字由「D1 …」改为「{科目} …」，D1 下逐字不变。
      - 可替换依赖：新增 `Ops`（12 个步骤），通用函数都接 `ops=`；科目定义模块（`sheet_resolver` 所在模块）导出 `instance_ops()` 时 `surfaced_for_wp` 用它（`ops_for`，加载失败按读取失败返回 `[]`）。没用 import 时登记：变异用例会 exec 门面源码成新模块，import 时登记会把全局登记换成变异模块。
      - `d1_formula_instance.py`（497 → 330 行）改为 D1 科目定义 + 门面：保留 `resolve_d1_sheet_code` / `note_type_facts` / `_disambiguate` / `NoteKind` / `_note_type_upstream`；`NOTE_TYPE_PLUGIN` / `AGING_PLUGIN` 由原 `_expand_one` 两分支原样搬出；`facts_loader`（checklist 与账龄配置各自保存点，同现状）；`InstanceSnapshot` 为兼容工厂（旧关键字转 `facts`）；旧名旧签名全部保留。`formula_subjects.SUBJECTS["D1"]` 只登记了 `expand_plugins` 与 `facts_loader` 两个字段。
      - 门面 patch 点核对（grep `tests/` 全部 `monkeypatch.setattr(fi, …)` 与 `fi.xxx`）：被 patch 的 `manifest_sheet_codes` / `_read_wp_values` / `load_snapshot` / `build_entries` / `build_for_wp` / `load_meta` / `_canonical_sheets` 都在门面上定义，`instance_ops()` 用 lambda 在调用时取门面全局名，从 `wp_formula` 接线路径进来时 patch 照样生效（`_read_wp_values` 的 spy 断言「定义在门面模块、qualname 不变」、调用次数与位置参数均通过）；`test_d1_manifest_savepoint` 的变异靶点（清册读取保存点两行）在门面 `_read_sheets` 中恰好一处，exec 变异模块后翻转判据仍成立；`fi._plan` / `candidate_value_keys` / `_latest_d1_checks` / `_CODED_SHEET` / `EXPAND_*` / `UNCLASSIFIED_*` / `stable_id` 均可用；warning 由通用模块 logger 发出，既有用例只断言 `caplog.text`，均通过。
      - `config.py` 加 `FORMULA_INSTANCE_SUBJECTS: str = "D1"`（保留 `D1_INSTANCE_CATALOG_ENABLED`）；`wp_formula.py` D1 分支 3 行换成 design C6 的 3 行，仍 1532 行，`check_file_size.py` 对三个文件 exit 0。
      - 改了 1 处断言（偏离「不改断言」，原因是 design C6 换掉的正是被断言的源码文字）：`test_d1_instance_catalog_switch.py::test_switch_declared_default_on_and_wired` 原断言 `wp_formula.py` 含 `surfaced_for_wp(db, wp, instance=settings.D1_INSTANCE_CATALOG_ENABLED)`，改为断言含 `if base in META_SUBJECTS:` 与 `surfaced_for_wp(db, wp, base)`，并补断言 `instance_on("D1")` 跟随 `D1_INSTANCE_CATALOG_ENABLED` 开 / 关。其余断言未改。
      - 验收：`tests/formula_hub -k "d1 or subjects"` 268 passed；`tests/formula_management -k d1` 502 passed。D1 四项对账（`d1_capture.py after`，只读，未加 `--rerun-push`；采集前 `/api/health` 正常、热重载最近一次 23:20:35 ok，且进程内开关开结果与 HTTP 结果相同）：`d1.json` 逐字节相同（49551 字节）、`GET /formulas` 开关开逐字节相同（62520 字节）、开关关逐字节相同（48449 字节）、值来源 92 条消失 0 / 新增 0 / 变化 0、checks 同一运行 585a1396 相同。`GET /formulas` 5 次 152.4 / 120.5 / 111.6 / 159.1 / 174.4 ms，中位 152.4 ms。
      - 回归：cwd=backend、隔离库名，`tests/formula_management tests/formula_hub` 全量 3228 passed / 304 skipped / 46 failed / 5 error；`diff_failures.py` 对 `baseline_failures.txt` 后端段新增 0（「修复 5」是本选集未含的 `test_formula_push_*_pg.py`，不算修复）。
      - 未做：4.2~4.4 的性质 / 开关组合用例；`FORMULA_INSTANCE_SUBJECTS` 不含 D1 时的端到端用例（留 4.4）；推送相关测试本任务未跑。
  - [x] 4.2 性质测试：D1 实例清单等价
    - **Property 3: D1 实例清单等价**（参考副本取自基准提交的 `d1_formula_instance.build_entries` 及其依赖）
    - 变异：通用 `_sheet_order` 只认 `D1-`、noteType 插件不追加未识别种类 ⇒ 各自红
    - **Validates: Requirements 2.2**
    - 备注（2026-12-13，主工作区 dev1.0 = 3dabfe846，未提交）：
      - 新增 `tests/formula_hub/test_d1_instance_equivalence_properties.py` 与三个参考副本 `_d1_formula_instance_ref.py` / `_d1_formula_values_ref.py` / `_d1_value_bindings_ref.py`（`git show 3dabfe846:…` 原样拷出；文件头写出处与原文 sha256，前两个各把一处内部 import 改指下一个副本，用例 `test_reference_is_verbatim_copy` 还原该行后按 sha256 校验逐字节一致，并断言副本不转调通用模块）。本任务未改生产代码与他人测试文件。
      - 判据：hypothesis 生成元数据子集（真实 `d1.json` 84 条随机取、随机顺序，逐条随机去掉 / 撞 `order`、多挂表、未知 `expand`、加 `template_ref`）× 快照（随机种类含同名「信用证」、只在 D1-4 的种类、未识别行、账龄段可空、按参考副本绑定拼出的值键 + 噪声键、勾稽映射或 None）；门面 `fi.build_entries` 与直接调用通用 `formula_instance.build_entries(SUBJECTS["D1"], …)` 两条路都须等于参考输出。两边值绑定数据钉成参考副本的 `BINDINGS` / `CHECK_BINDINGS`（用例内替换 `formula_value_bindings.subject_bindings`），后续任务给 D1 新增绑定不会误红。另加「科目改名不变」：科目 D1→X1、子表 `D1-n`→`X1-n`，通用实现输出 = 参考输出同规则改名（D1 自身等价判不出通用代码写死 D1，`_sheet_order` 变异靠这条打红；改名科目的票据种类插件把表名换回 D1 再交给 D1 插件，ACNR 别名两边都不查）。固定例 FULL_CASE（全部元数据 × 全部表）/ EMPTY_FACTS_CASE（无种类、无账龄段、勾稽读取失败），防空转用例断言全量例真的出了未识别种类、账龄段、同名消歧、三种值形状、勾稽状态、degraded 条目，且 D1-2 排在 D1-10 前。
      - 结果：本文件 9 passed（2 个性质 max_examples=5 + 2 个 @example、防空转 1、副本校验 3、副本独立 1、变异 2）；一次性加大样本 150 例（两条性质同跑）全过，非空清单 144 / 150。变异（进程内改源码文本 exec 成新模块，不写磁盘）2/2 打红：通用 `_sheet_order` 正则改 `r"^D1-(\d+)$"` ⇒ 改名不变用例红；D1 门面 noteType 插件删掉追加「未识别种类」那一行 ⇒ D1 等价用例红。
      - 回归：cwd=backend、隔离库名，`tests/formula_hub -k "d1 or subjects"` 291 passed / 1 failed，失败项 `test_formula_instance_switch_fallback.py::test_get_never_refreshes_or_writes[D1-False]` 属任务 4.4 正在写的未跟踪文件，去掉本文件后同样失败、单跑该文件 2 failed，与本任务无关。ruff 对新增 4 个文件通过。
  - [x] 4.3 性质测试：展开插件契约
    - **Property 4: 展开插件契约**
    - **Validates: Requirements 2.3, 2.4**
    - 备注（2026-12-13，未提交）：新增 `backend/tests/formula_hub/test_formula_instance_expand_contract.py`（只新增这一个测试文件，未改生产代码），12 例全过。
      - 通用实例服务性质（hypothesis 5 例）：随机科目代号（ZX / Q7 / AB）、随机登记的测试插件子集（`alpha` 按 facts 出实例 / `beta` 按 facts 抛错 / `boom` 恒抛错，另有永不登记的 `ghost`）、随机共用页签声明与可见表；断言 id 形如 `{科目}:{表}:{元数据 id}[:{实例键}]` 且两两不同、`(id, degraded, 实例键)` 多重集等于本文件独立写的参考判定（可见表过滤与共用归并不调用被测函数）、未登记或抛错的条目每张表恰一条 `degraded: true` 原样条目（元数据名与说明、不带实例键与值字段）且 warning 条数相等、其余条目与「去掉这些元数据单独组装」的输出逐条相同（含顺序）。
      - D1 门面插件性质（hypothesis 5 例）：真实 `d1.json` 子集（强制含 noteType 与 agingSegment 各一条）× 随机种类 / 同名种类（经 `_disambiguate`）/ D1-4 子集 / 未识别 / 账龄段；断言 id 唯一且形状符合、票据种类实例键 = 本表种类 slug + `unclassified`、账龄段键 = 生效段 key、无生效段每表一条 degraded；两插件对「同 facts、换底稿 id / 可见表 / 值 / 勾稽」的快照输出相同（抛错也同样抛）；门面 `build_entries` 与通用入口结果相同。另有单测：D1 元数据出现的 `expand` 都有登记插件、插件名与常量一致。
      - 进程内变异 8/8 打红（改内存源码 exec 成新模块，不写磁盘；明细脚本 `tmp_formula_center_generalization/mut_43_report.py`）：通用模块 5 个（回退条目不带 degraded / 稳定 id 丢实例键 / 未登记 expand 当作不展开 / 回退不记 warning / 回退波及其他条目），D1 插件 3 个（账龄无生效段不抛错 / 种类实例键改用名称 / 插件输出依赖勾稽），每个都由对应判定打红。
      - 回归：cwd=backend、隔离库名，`tests/formula_hub -k "d1 or subjects"` 273 passed / 0 failed。
  - [x] 4.4 开关、回退与只读用例
    - `instance_on` 四种组合（列表含 / 不含 D1 × 旧开关开 / 关）；三级回退；故障注在会话 `execute` 层后同一会话仍可查询；GET 不调用刷新入口（被调即失败的替身）
    - _Requirements: R4.4, R5.1, R5.2, R5.4, R2.5_
    - 备注（2026-12-13，主工作区 dev1.0 = 3dabfe846，未提交；只新增测试文件，生产代码未改，未发现生产缺陷）：
      - 新增 `tests/formula_hub/test_formula_instance_switch_fallback.py` 31 例，31 passed。真 SQLite 会话（aiosqlite in-memory；建 marks / projects / checklist_responses 原生表与 ORM 的 `formula_push_run` / `formula_value_provenance`，预置 1 条值来源 `D1-pledge-rows:_aggregate:pledgeRatio`=0.25 与 1 条含 D1 勾稽的已完成运行）；页签清册与账龄配置用替身（不在本任务范围）。
      - `instance_on`：`FORMULA_INSTANCE_SUBJECTS` 取 `D1` / `D1,D2` / ` d1 , e1 ` / `D2` / `E1,D2` / 空 × 旧开关开 / 关共 12 例，断言 D1 = 列表含 D1 且旧开关开、D2 不受旧开关约束；默认值含 D1（不钉死 `"D1"`，批 3 改 `"D1,D2"` 后仍成立）。
      - 经 `wp_formula._build_surfaced_formulas` 接线的端到端（4.1 留下的）：列表不含 D1（`D2` / 空，旧开关开或关）与「列表含 D1 但旧开关关」共 4 例，输出与 `static_entries` 逐字节相同、84 条、不带 degraded / 值 / 勾稽字段，会话 execute 一次都没调；另用一次性脚本 `t44_off_compare.py` 比 `d1_before_formulas_off.json` 的 surfaced：`""` / `"D2"` / `"E1,D2"` 三种取值都 84 条且相等。开关开：输出 = 基准快照下 `build_entries`，值与勾稽状态都挂上（正对照）。
      - 三级回退：元数据读不出 ⇒ `[]` + warning（D1 门面与通用 `default_ops` 各开 / 关 2 例，且不发 SQL）；组装失败（故障注在下一层 `attach_values`）⇒ 每条 degraded + warning，会话仍可查询；账龄无生效段 ⇒ 只有账龄条目单条 degraded。
      - 故障注在会话 `execute` 层（`Probe` 包住真会话的 execute：命中目标查询时先插 fault 标记，再执行一条必错 SQL，是真数据库错误，被测函数不替换）。目标为 checklist_responses / projects 年度 / 值来源 / 运行记录 4 例：前两者整份 degraded，值来源 ⇒ 等于 `values={}` 的清单，运行记录 ⇒ 等于 `checks=None` 的清单，均带对应 warning；之后同一会话 `SELECT 1` 正常、`in_transaction()`，marks 只剩调用方的 `caller`（fault 标记随保存点回滚）；`functools.wraps` spy 断言该步骤生产函数（`formula_instance._read_wp_values` / `_latest_checks` / `_project_year`、`d1_formula_instance.facts_loader`）被调用且定义在生产模块。
      - GET 只读：统一刷新入口按 grep 结果替换为「被调即失败」（`refresh.run_refresh`、`refresh_jobs.enqueue_refresh` / `retry_failed_steps`、`refresh_executor.execute_formula_hub_refresh`、`formula_push.engine.run` / `run_and_commit`、`table_linkage.run_linkage`、`d1_value_sources.save`、`checklist_value_sources.save` / `save_and_prune`、勾稽重算 `disclosure_checks` / `subject_checks`），会话 commit / flush / add 被调即失败；开、关、列表不含 D1 三种情况下生产路径发出的语句全是 SELECT，开关关时一条都不发，运行记录与值来源行数不变。
      - 进程内变异 12/12 打红（`tmp_formula_center_generalization/mut_t44.py`，子进程内改内存源码 exec 后替换模块属性，不写磁盘）：值来源 / 运行记录 / 年度 / checklist 读取各去保存点、值来源读取失败不吞、`instance_on` 忽略旧开关、忽略科目列表、开关关仍读实例、元数据读不出上抛、组装失败上抛、接线恒开、GET 里触发 `run_refresh`。
      - 回归：cwd=backend、隔离库名，`tests/formula_hub -k "d1 or subjects or instance"` 324 passed / 0 failed；ruff 通过。未跑全量回归（按本任务范围）。SQLite 出错不会让事务进入 aborted 状态，「同一会话仍可查询」在 SQLite 上主要靠 fault 标记被回滚来证明保存点生效；PG 上的 aborted 语义本任务未实测。

- [ ] 5. 通用勾稽产出（C5）
  - [x] 5.1 Check_Producer 登记与 `warn` 字段
    - `tier_a.entry_checks` 改为按 `SUBJECTS[wp_code].check_producer` 调用并传 `tb_rows`；`d1_disclosure_extract` 加 `subject_checks(entries, tb_rows)`，`disclosure_warnings` 只派生 `warn` 为真的项（实例服务的 `_latest_checks(…, code)` 已在 4.1 通用化）
    - 验收：SQLite 引擎级用例跑 D1 推送，`detail.checks` 与 `d1_before` 同一 checklist 下相同；8 个告警场景文字改前改后逐字一致（沿用上游 spec 的场景快照）
    - _Requirements: R4.1, R4.2, R4.3_
    - 备注（2026-12-13，主工作区 dev1.0 = 3dabfe846，未提交）：
      - 改动：`d1_disclosure_extract.py` 的 `CheckResult` 加可选 `warn: NotRequired[bool]`（缺省视为 True）；新增 `warnings_of(checks)`（对不上且 `warn` 为真的说明）与 `subject_checks(entries, tb_rows)`（叠加层 `{条目: remark}` → `disclosure_checks`，`tb_rows` 本批不读，留给 9.1 的试算表勾稽）；`disclosure_warnings` 改为 `warnings_of(disclosure_checks(…))`。`formula_subjects.SUBJECTS["D1"].check_producer = "…d1_disclosure_extract:subject_checks"`（懒加载字符串）。`tier_a.entry_checks` 去掉 `wp_code != "D1"` 早退，改为取 `SUBJECTS.get(wp_code)`，未登记或登记为空返回 `[]`，否则 `resolve(check_producer)(entries, tb_rows)`，`tb_rows` 与 `entry_warnings` 同一取法（`_last_tb_data` 为 None 时传 None，否则 `code_note_rows(…)`），每项补 `wp_code`。`results.RunResult.add_check` 只在产出方给出 `warn` 时记该键，既有勾稽的记录形状不变。`engine.py` 未改（其注释「只 D1 产出」仍成立：目前只有 D1 登记）。本任务未新增勾稽。
      - 验收证据：①SQLite 引擎级对账（一次性 `tmp_formula_center_generalization/test_t51_engine.py`）：只读导出共享库 449c1fc8 的 checklist（53 行，其后无更新，`max(updated_at)` 12:47:10Z 早于运行 585a1396 的 13:10:37Z）灌进 `env_soe` 跑 D1 推送，`detail.checks` 两项 `d1.provision_gap` / `d1.prior_adjustment_not_rolled` 与 `d1_before_checks.json` 逐项相等，1 passed。②8 个告警场景（上游快照 `tmp_d1_value_binding/warn_snapshot_81_*.json` 已不在磁盘，按其场景口径重建：SOURCES / 无期初调整的一致例 / 核销不一致 / 坏账不一致 / 三条齐出 / 无 D1-16 / 期初侧人工覆盖 / 空；脚本 `warn_snapshot_51.py`，改前改后各跑一次存 `warn_snapshot_51_{before,after}.json`）：`disclosure_warnings` / `provision_gap` / `entry_warnings` / `disclosure_checks` 8/8 逐字相同；`entry_checks` 只多出每项的 `wp_code` 键（进运行记录前 `add_check` 本来就写同一值），去掉后 8/8 相同。③`test_d1_push_run_checks.py` 新增 3 例：按登记分派（D1 登记即 `subject_checks`、临时登记 D2 生效且收到同取法 `tb_rows` / 试算表不可用收 None、D1 登记置空不产出）、`warn` 只在给出时记录且 `warnings_of` 过滤、真跑推送时 `warn=False` 勾稽进 `detail.checks` 不进 `detail.warnings` 且产出收到非空 `tb_rows`；连同既有 `test_d1_disclosure_checks_properties` / `test_d1_disclosure_extract` / `test_d1_formula_instance_checks` / `test_formula_subjects_registry` 共 70 passed。进程内变异 6/6 打红（`mut_t51.py`：恢复 D1 早退、不看登记写死 D1、`tb_rows` 恒 None、告警不看 `warn`、运行记录丢 `warn`、登记为空不早退）。
      - 回归：cwd=backend、隔离库名，`run_backend.ps1` 全选集（formula_management + formula_hub + `test_formula_push*.py` + `test_note_direct_binding.py`）4676 passed / 304 skipped / 51 failed / 5 error；`diff_failures.py` 对 `baseline_failures.txt` 后端段：基线 56 / 候选 56 / 新增 0 / 修复 0。`check_file_size.py` 对改动文件 exit 0，`wp_formula.py` 仍 1532 行，ruff 通过。既有断言未改。
      - 未做：Property 7 性质测试（任务 5.2）；共享库重跑推送对账（`d1_capture.py --rerun-push`）未做，用 SQLite 同一 checklist 对账代替；D2 Check_Producer（`d2.tb_gap`）不在本任务。
  - [x] 5.2 性质测试：告警文字由勾稽派生且不变
    - **Property 7: 告警文字由勾稽派生且不变**
    - 变异：`warn` 判定去掉 ⇒ 红
    - **Validates: Requirements 4.2, 9.3**
    - 备注（2026-12-13，主工作区 dev1.0 = 3dabfe846，未提交，只新增测试文件）：
      - 参考副本 `tests/formula_hub/_d1_disclosure_extract_ref_3dabfe846.py`：`git show 3dabfe846:backend/app/services/formula_hub/d1_disclosure_extract.py` 原样拷出，只在文件头加 3 行注释注明提交号（无 `warnings_of` / `subject_checks`，依赖 `linkage_d1` / `js_compat` 用生产模块）。
      - 用例 `tests/formula_hub/test_formula_center_warnings_properties.py` 4 例：①responses 性质（生成器复用 `test_d1_disclosure_checks_properties._checklist`：D1-4 单项 / 组合、D1-16 缺 / 任意 / 与 D1-4 一致、D1-2、审定表人工覆盖）断言 `disclosure_checks` 与参考副本相等、`disclosure_warnings` 与参考副本逐字相同且 = `warnings_of(disclosure_checks)`、`warnings_of(subject_checks(entries, None))` 同一告警、混入任意 `warn=False` 勾稽后告警不变，3 个固定例；②任意勾稽列表（`warn` 缺省 / True / False × `ok` 任意）`warnings_of` = 对不上且 `warn` 不为 False 的说明、次序不变；③参考副本是独立实现、现行路径是生产函数；④变异。hypothesis max_examples=5，4 passed；连同 `test_d1_disclosure_checks_properties` 8 passed，`tests/formula_hub -k "d1_push or disclosure"` 75 passed，ruff 通过。
      - 变异（进程内把 `inspect.getsource(dx)` 的 ` and c.get("warn", True)]` 换掉后重编译，不写磁盘）：先确认未变异两条性质通过，变异后两条各自打红（2/2）。

- [ ] 6. 通用守卫骨架与 D1 守卫改造（C7）
  - [x] 6.1 `meta_parity_skeleton.py` 与 D1 守卫改用骨架
    - 新建 `backend/tests/formula_management/meta_parity_skeleton.py`（design C7 全部函数）；`test_d1_surfaced_catalog_parity.py` 本地实现换成调用骨架，数据表与阈值不动
    - 验收：改前改后 `tests/formula_management -k d1` 的用例名集合与结果相同；上游 spec 的 D1 变异（`debitTotal` 求和字段、`isPledgeWarning` 阈值、页面 365 → 360）在新实现下仍打红
    - _Requirements: R6.1, R6.2_
    - 备注（2026-12-13，主工作区 dev1.0 = 3dabfe846，未提交）：
      - 新增 `meta_parity_skeleton.py`（非测试模块）：`SubjectGuardConfig`（C7 九个字段 + 缺省 `repo`）、`load_meta(subject)`（经 `formula_subjects.meta_path` + `formula_instance.load_meta` 读 `formula_meta/{code}.json`）、`definition_block` / `definition_block_in`、`pin_candidates` / `pin_coverage` / `pin_coverage_problems`、`pin_fragment_problems`、`guidance_constant_in` / `guidance_problems`（页面侧 + 元数据侧）、`declaration_problems`、`coverage_problems`（= `sheet_coverage_problems` + `no_computation_hits`，跨表容器按 `workpaper_dir` 相对路径排除）、`binding_completeness_problems(subject, meta, realtime, *, bindings=None)`（未绑定 / Realtime 里已绑定 / Realtime 失效 id / 理由为空各点名 id），另有 `cited_symbol_problems` / `owner_problems` / `lazy_owner_ids`。读文件的函数收 `read=`，守卫传自己的 `_read`，原变异检验替换 `guard._read` 仍生效。
      - D1 守卫 707 → 543 行：数据表（`FORMULA_PIN` / `PIN_EXEMPT` / `DECLARATION_REGISTRY` / `GUIDANCE_PIN` / `SHEET_TAB` / `SHARED`）、`PIN_COVERAGE_MIN = 0.9`、19 张表断言原样保留；`pin_candidates` / `pin_coverage` / `guidance_*` / `_OPERATOR` / `_guidance_texts` / `_meta*` 仍以原名导出（`test_d1_pin_coverage_properties` / `test_d1_guidance_pin` / `test_d1_surfaced_parity_mutations` 经模块属性取用，未改）。新增 `test_meta_parity_skeleton.py` 7 例（虚构科目 X9，用例名不含 d1）覆盖 D1 守卫尚未调用的判据（绑定完备性、无声明文件、覆盖率阈值、跨表容器排除）。
      - 验收：改前 `t61_before_{collect,results}.txt` / 改后 `t61_after_*` 对比（`t61_compare.py`）：收集 502 = 502、差集空；结果 502 passed = 502 passed、逐例状态差集空。进程内变异 `t61_mut.py`（替换 `guard._read`，前后 sha256 证磁盘未改）4/4 打红且点名：`debitTotal` 求和字段 → `[d1-5.debit-credit-total]`、`isPledgeWarning` 0.5→0.6 → `[d1-12.pledge-warning]`、`D1TabInterestCheck.vue` 365→360 → `[d1-9.discount-interest]`、D1A 页面引用 `calcSubtotal` → 无计算证伪红。骨架用例 7 passed，ruff 通过。
      - 未做：D1 守卫的 `binding_completeness_problems` 断言（任务 8.2）；未跑全量回归（按分工只跑 `-k d1` 与骨架用例）。

- [-] 7. 检查点：批 1 回归、四项对账与提交推送
  - 回归与 `baseline_failures.txt` 做失败集合差集，新增红为 0；D1 四项对账逐字节相同；按 design「提交与分支」导入 verify_wt，跑 `--check` 与门禁，`push_version.py push --branch spec/formula-center-generalization-and-coverage -c "公式中心元数据与实例清单按科目通用化" -c "D1 改为通用机制的第一个接入方且输出不变"`；有疑问问用户

- [ ] 8. D1 值覆盖：A / B 类（C9）
  - [~] 8.1 写入方新增同口径记录
    - `d1_value_sources`：`summary_records`（`D1-adj-summary`）、D1-2 / D1-4 逐行 `prior-aud` / `current-aud`、`D1-bd-total`、`D1-bd-notetype`；`checklist_value_sources` / `checklist_aggregates`：`D1-interest-rows` / `D1-ecl-total` / `D1-writeoff-total` / `D1-endorse-total` 聚合与 D1-13 `checkedCount` / `checkedAmountTotal`；新模块 `d1_note_value_sources.py`（只写本项目模板那一版）；新前缀登记进各自 `prune_prefixes`
    - 验收：既有值来源测试与基线差集为空；新键在 SQLite 落库用例中 `save` + `prune` 正确；`note.soe-portfolio-*` 若后端无构建函数则按 C9 降为 R 并写备注
    - _Requirements: R8.2_
  - [~] 8.2 绑定登记、Realtime_Registry 与完备性守卫
    - `d1_value_bindings.BINDINGS` 按 C9 补 A / B 类；`Realtime_Registry` 放 `d1_value_bindings.REALTIME`（id → 理由，26 条）；D1 守卫加 `binding_completeness_problems` 断言
    - 变异：删一条 REALTIME 登记 / REALTIME 里放一个已绑定 id ⇒ 各自红
    - _Requirements: R8.1, R8.4, R6.4_
  - [~] 8.3 对拍夹具
    - 新 vitest 生成器 `audit-platform/frontend/src/components/workpaper/composables/__tests__/generateFormulaMetaParityFixture.spec.ts` 用前端真函数为 B 类每个值算期望，写 `backend/tests/fixtures/formula_meta_value_parity_d1.json`（无时间戳）；后端 `tests/formula_hub/test_d1_meta_value_parity.py` 逐值断言
    - 对拍不等的值：该条降为 R，REALTIME 写差异，备注列出
    - _Requirements: R8.3_
  - [~] 8.4 性质测试：写入集合只增
    - **Property 9: 写入集合只增**（参考副本取自基准提交的写入方）
    - **Validates: Requirements 8.2**
  - [~] 8.5 性质测试：绑定完备性判定
    - **Property 10: 绑定完备性判定**
    - **Validates: Requirements 6.4**

- [ ] 9. D1 勾稽覆盖：C 类（C9）
  - [~] 9.1 新增 8 个勾稽与绑定
    - `d1_disclosure_extract.subject_checks` 加 `d1.gross_vs_d1_2`、`d1.tb_check_current`、`d1.tb_check_prior`、`d1.note_type_vs_subtotal`、`d1.ecl_vs_d1_4`、`d1.sampling_exceeds_tolerance`、`d1.reversal_vs_d1_4`、`d1.writeoff_vs_provision`（`warn=False`，容差与方向按 C9）；`CHECK_BINDINGS` 补 9 个元数据 id（`d1.ecl_vs_d1_4` 绑两条）
    - 实施时核对 `entry_checks` 拿到的 `tb_rows` 含 1121 与 1231 备抵；拿不到则 TB 两条不产出并在备注写明
    - 验收：每个勾稽一组「一致 / 不一致 / 一侧缺数」用例；告警快照不变
    - _Requirements: R9.1, R9.2, R9.3_
  - [~] 9.2 性质测试：勾稽方向与状态映射
    - **Property 8: 勾稽方向与状态映射**
    - 变异：任一新勾稽 `diff` 取反 ⇒ 红
    - **Validates: Requirements 4.3, 9.2**

- [ ] 10. 全循环值来源标签中文化（C10）
  - [~] 10.1 字段中文名登记与写入方修正
    - 新建 `formula_hub/value_source_field_names.py`（收 `_D1_FIELD_NAMES` 与 D2~D7、E1、F1~F3 全部产出字段）；`_field_label` 回落改读它；删 `checklist_f1/f2/f3_sources.py`、D2-12、D7-3 原子名里的英文后缀；D6-6 方向映射中文
    - 守卫 `tests/formula_hub/test_value_source_labels_chinese.py` 取代 D1 专用文件（用例并入后删旧文件），判据按 C10
    - 验收：守卫全绿；`checklist_value_sources.records` 全 Subject 与 F 循环写入方的既有测试与基线差集为空
    - _Requirements: R10.1, R10.2_
  - [~] 10.2 性质测试：值来源标签全中文
    - **Property 11: 值来源标签全中文**
    - 变异：字段中文名表删一项 ⇒ 红
    - **Validates: Requirements 10.1, 10.3**

- [ ] 11. 前端：说明 / 来源列与判定型徽标（C11）
  - [~] 11.1 行视图函数与对话框绑定
    - `formulaSurfacedRowView.ts` 加 `splitDescription` / `surfacedDescriptionText` / `surfacedDescriptionTitle` / `surfacedSourceText` / `surfacedSourceTitle`，`surfacedCheckBadge` 处理 `diff=null`；`FormulaManagerDialog.vue` 只改两列插值与 `:title`
    - 验收：`components/formula` 全部 spec 过；`vue-tsc --noEmit` 按（文件, 错误码）新增 0；对话框净增行只含绑定与调用
    - _Requirements: R11.1, R11.2, R11.3, R13.5_
  - [~] 11.2 性质测试：说明与来源拆分
    - **Property 12: 说明与来源拆分**
    - 变异：允许中文标识符 ⇒ 红
    - **Validates: Requirements 11.1, 11.2**
  - [~] 11.3 挂载用例
    - 说明列不含「（computePledgeRatio）」、悬浮含「实现：computePledgeRatio」；来源列显示「D1-12 页面计算」；判定型勾稽显示「不一致」
    - _Requirements: R11.1, R11.2_

- [ ] 12. 批 2 真库对账与浏览器实测
  - [~] 12.1 真库对账
    - 【测试】安徽 D1 底稿 449c1fc8：写前备份涉及 checklist 键，重建离屏执行器产物后统一刷新；脚本 `reconcile_d1.py` 比较「`BINDINGS` 中有记录的 id」与「公式中心带值的 id」两集合相等；逐个 C 类勾稽给出 `check_status`；`GET /formulas` 5 次中位 < 300 ms
    - _Requirements: R8.5, R9.1, R5.5_
  - [~] 12.2 浏览器实测
    - Playwright 打开 `http://127.0.0.1:3030` 的 D1 公式中心：逐表核对新增的行数 / 多段 / 单值、9 条新绑定勾稽条目的徽标、说明列悬浮、来源列、下钻；控制台 0 error；截图存 `shots/`；内网 `http://192.168.20.60:3030` 复测一次
    - _Requirements: R8.5, R11.1, R11.2_

- [~] 13. 检查点：批 2 回归与提交推送
  - 回归差集新增红为 0；推送 `-c "D1 公式中心当前值与勾稽覆盖扩大"` `-c "全循环值来源标签中文化"` `-c "公式中心说明列不再显示函数名"`；有疑问问用户

- [ ] 14. D2 标签迁移与对账（C8 第 1~3 步）
  - [~] 14.1 页签标签表与生成器 D2 配置
    - 新建 `composables/d2SheetLabels.ts`，宿主 `KNOWN_HTML_SHEETS` 改为由它派生；`gen_formula_meta.CONFIGS` 加 D2；后端 `d2_formula_instance.resolve_d2_sheet_code` 移植 `normalizeD2SheetName`，用例照搬 `d2SheetRouting.spec.ts` 输入输出表
    - _Requirements: R7.1_
  - [~] 14.2 标签迁移、`d2.json` 与对账报告
    - 草稿脚本生成标签，逐条贴到声明正上方（无可依附声明的进 `d2FormulaDeclarations.ts` 并登记）；生成 `d2.json`；`d2_reconcile.py` 出 `d2_reconcile.md`
    - **停下问用户**确认差异清单；未确认不进入任务 15 的旧目录删除
    - _Requirements: R7.1, R7.3_

- [ ] 15. D2 后端接入与守卫（C8 第 4~7 步）
  - [~] 15.1 登记、绑定、勾稽与旧目录退役
    - `formula_subjects.SUBJECTS` 加 D2；`d2_value_bindings.py`（按 `d2_keys.txt` 登记已有记录绑定）；`d2_note_main.subject_checks` 产出 `d2.tb_gap` 并绑定；删除 D2 静态目录段，`FORMULA_INSTANCE_SUBJECTS` 默认改 `"D1,D2"`（与旧目录删除同批）
    - 验收：`CYCLE_SHEET_FORMULAS` 无 D2；SQLite 引擎级用例 D2 推送 `detail.checks` 含 `d2.tb_gap`；D2 告警文字不变
    - _Requirements: R7.2, R7.4, R7.5, R4.1_
  - [~] 15.2 D2 守卫改写
    - `test_d2_surfaced_catalog_parity.py` 改读 `d2.json`、用骨架；保留四条判据，加 PIN 覆盖率与绑定完备性（未绑定的有计算条目登记 REALTIME「D2 后续 spec 评估」）
    - 变异：`FORMULA_PIN` 一条算式改常数、`D2_NO_COMPUTATION` 登记一张有计算的表 ⇒ 各自红
    - _Requirements: R6.3, R6.4_
  - [~] 15.3 D2 真库与浏览器实测
    - 【测试】安徽 D2 底稿 992e4d27：统一刷新后公式中心 D2 条目带值数 = 绑定中有记录的 id 数；`d2.tb_gap` 徽标；`GET /formulas` 5 次中位 < 300 ms；Playwright 逐表核对与内网复测，控制台 0 error
    - _Requirements: R7.3, R7.4, R7.5, R5.5_

- [ ] 16. 新科目接入指南
  - [~] 16.1 `docs/proposals/formula-center-subject-onboarding-guide.md`
    - 以 D1、D2 为例写接入步骤（标签 → 生成器配置 → Subject 登记 → 页签解析 / 插件 → 值绑定 → 勾稽 → 守卫 → 对账 → 开关）、验收清单、守卫清单、C12 接入清单；常见坑：生成物行尾 LF、标签搬回代码旁、声明文件登记、值绑定单一登记、零值也写、勾稽方向与元数据同向、离屏执行器产物需重建、共享库写前备份、热重载不跑迁移、变异只改内存；原修复方案文档开头加一行指向本指南
    - _Requirements: R12.1, R12.2_

- [~] 17. 最终检查点：回归、PR 合入与登记
  - 回归差集新增红为 0；推送 `-c "D2 应收账款接入公式元数据机制"` `-c "新增公式中心科目接入指南"`；开 PR 合入 dev1.0；更新 `.kiro/specs/INDEX.md`、重跑 `build_spec_catalog.py`、memory.md 留一行锚点（细节下沉 dev-history）；清理 verify_wt 与 `tmp_formula_center_generalization/` 一次性文件（共享库测试数据按备份还原后再删备份）；有疑问问用户

## Notes

- 性质测试子任务按用户偏好与实现任务一样必须完成，不作可选跳过。
- 每个性质测试注释标签 `Feature: formula-center-generalization-and-coverage, Property N: …`。
- 参考副本（P1、P3、P7、P9）从基准提交原样拷出，注明提交号，不随实现同步修改。

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2"] },
    { "id": 2, "tasks": ["2.1", "3.1"] },
    { "id": 3, "tasks": ["2.2", "2.3", "3.2", "3.3", "4.1", "5.1"] },
    { "id": 4, "tasks": ["4.2", "4.3", "4.4", "5.2", "6.1"] },
    { "id": 5, "tasks": ["8.1", "9.1", "11.1"] },
    { "id": 6, "tasks": ["8.2", "8.3", "9.2", "11.2", "11.3"] },
    { "id": 7, "tasks": ["8.4", "8.5", "10.1"] },
    { "id": 8, "tasks": ["10.2", "12.1"] },
    { "id": 9, "tasks": ["12.2"] },
    { "id": 10, "tasks": ["14.1"] },
    { "id": 11, "tasks": ["14.2"] },
    { "id": 12, "tasks": ["15.1"] },
    { "id": 13, "tasks": ["15.2"] },
    { "id": 14, "tasks": ["15.3", "16.1"] }
  ]
}
```

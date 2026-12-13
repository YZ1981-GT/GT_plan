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

- [x] 7. 检查点：批 1 回归、四项对账与提交推送
  - 回归与 `baseline_failures.txt` 做失败集合差集，新增红为 0；D1 四项对账逐字节相同；按 design「提交与分支」导入 verify_wt，跑 `--check` 与门禁，`push_version.py push --branch spec/formula-center-generalization-and-coverage -c "公式中心元数据与实例清单按科目通用化" -c "D1 改为通用机制的第一个接入方且输出不变"`；有疑问问用户
  - 备注（2026-12-14）：
    - 回归：后端在主工作区跑「回归口径」全选集（`run_backend.ps1`，隔离库名，junit `t7_backend_junit.xml`）4739 passed / 304 skipped / 51 failed / 5 error；`diff_failures.py` 后端段基线 56 / 候选 56 / 新增 0 / 修复 0。前端在 verify_wt 导入改动后跑同 193 文件选集（`vitest.wt.config.ts`，junit `t7_front_junit.xml`）2505 例 passed 2502 / skipped 3 / 失败 0，前端段差集新增 0（批 1 没有前端改动）。
    - D1 四项对账（`d1_capture.py after`，cwd = 主工作区 backend，只读；先查 `/api/health` 为 healthy）：`d1.json` 逐字节相同（49551 字节）、`GET /formulas` 开关开逐字节相同（62520 字节，5 次响应一致，中位 107.3 ms）、开关关逐字节相同（48449 字节）、值来源 92 条消失 0 / 新增 0 / 变化 0、勾稽同一运行 585a1396 相同，结论四项一致。
    - 提交前补的两处（都属本 spec 文件或本 spec 带来的登记）：①`test_d1_instance_equivalence_properties.py::test_reference_is_verbatim_copy` 读参考副本后先把 CRLF 归一为 LF（仓库 `core.autocrlf=true`、参考副本无 `eol=lf`，Windows 新检出为 CRLF 时按 `----\n` 切分与 sha256 都会失败；同 `test_preset_library_registered_functions` 的 LF 归一做法）；②新 spec 目录让 `test_spec_index_consistency.py` 4 例、`test_spec_catalog_consistency.py` 1 例变红 ⇒ INDEX 活跃表补本 spec 一行、统计 Active 5 → 6，重跑 `build_spec_catalog.py` 生成 CATALOG；两文件提交前在主工作区均无他人改动。补后在 verify_wt 跑这两个守卫与等价性用例 36 passed。
    - 门禁（verify_wt）：`gen_formula_meta.py --check`、`gen_d1_formula_meta.py --check`（84 条）、`gen_formula_push_owned_keys.py --check`（178 键）、`check_staged_tree_self_consistency.py`、`check_file_size.py --staged`（43 个改动文件）均 exit 0；pre-commit（gitleaks / 行数 / UTF-8）通过。
    - 提交：主工作区 git status 里除 `tmp_*` 外 43 个文件（14 改 + 27 新增 + INDEX / CATALOG）全部属本 spec，未发现他会话文件交叉；复制到 verify_wt（分离头，基于 3dabfe846）分 3 个提交 57355ac9a（生成器配置化）/ 00ed318d6（实例清单、值绑定、勾稽产出通用化）/ 2ea7d374e（spec 三件套与索引），提交内容与主工作区 `git hash-object` 逐个一致。推送前 `git fetch --prune`、`ls-remote` 确认 dev1.0 仍为 3dabfe846、目标分支不存在；`vitest.wt.config.ts` 推前移出、推后移回。`push_version.py push --branch spec/formula-center-generalization-and-coverage`（先 `--dry-run`）推出版本 v1.0.522，远端分支头 2ea7d374e。未推 dev1.0，未用 --force / --no-verify。主工作区仍在 dev1.0，改动保留未提交；提交里的 tasks.md 中任务 7 仍是 `[-]`，本备注只在主工作区，随批 2 提交。

- [ ] 8. D1 值覆盖：A / B 类（C9）
  - [x] 8.1 写入方新增同口径记录
    - `d1_value_sources`：`summary_records`（`D1-adj-summary`）、D1-2 / D1-4 逐行 `prior-aud` / `current-aud`、`D1-bd-total`、`D1-bd-notetype`；`checklist_value_sources` / `checklist_aggregates`：`D1-interest-rows` / `D1-ecl-total` / `D1-writeoff-total` / `D1-endorse-total` 聚合与 D1-13 `checkedCount` / `checkedAmountTotal`；新模块 `d1_note_value_sources.py`（只写本项目模板那一版）；新前缀登记进各自 `prune_prefixes`
    - 验收：既有值来源测试与基线差集为空；新键在 SQLite 落库用例中 `save` + `prune` 正确；`note.soe-portfolio-*` 若后端无构建函数则按 C9 降为 R 并写备注
    - _Requirements: R8.2_
    - 备注（2026-12-14，主工作区 dev1.0，未提交；未改 `d1_value_bindings.BINDINGS` 与 `d1_disclosure_extract.py`）：
      - `d1_value_sources.py`（229 → 397 行）：`summary_records`：`D1-adj-summary:net-{种类}:{期}-{未审|aje|rje|aud}` 与 `:change`（`d1NetAmounts` 逐列相减）、`total-{gross|bd|net}` 八格与 `:change`（`buildSubtotalRow` 各行逐列求和），另记 `D1-adj-rows:{gross|bd}-{种类}:change`（期末审定 − 期初审定）；`detail_total_records`：D1-2 / D1-4 每行 `prior-aud` / `current-aud`（`recalcRow`，同条目 rowId 重复只记首行）、`D1-cat-rows:_aggregate:*` 八格（页面全部行逐列求和）、`D1-bd-total:_aggregate:*` 八格（单项 + 组合全部行，含「其中：」子行）与 `:net-provision`（Σ本期计提 − |Σ本期转回|，收回不计，同 `calcSourceEclProfitLoss`）、`D1-bd-notetype:{种类}:*` 八格（`derive_note_type_rows`，未识别行不记）；`all_records` 并入两者；清理前缀新增 `PRUNE_EXTRA_ITEMS`（三个条目）。
      - `checklist_value_sources.py`（769 → 789 行）：抽出 `d1_interest_values`（行级与合计共用，行级记录不变）；`_aggregate_d1_sampling` 在原例外率之后追加 `checkedCount` / `checkedAmountTotal`（有行就记，核查合计 0 时例外率仍不记）；`records(…, "D1")` 懒加载新伴生模块 `checklist_d1_totals.py`（127 行）：`D1-interest-rows:_aggregate:{noteAmountTotal|interestTotal|bookInterestTotal|differenceTotal|diffCount|maxAbsDiff}`、`D1-ecl-total:_aggregate:{shouldProvision|actualProvision|difference}`（组合合计 + 单项合计）、`D1-writeoff-total:_aggregate:{reversalTotal|priorProvisionTotal|writeoffTotal}`、`D1-endorse-total:_aggregate:{discountTotal|discountNotDerecognized|endorseTransferTotal}`；表里没有行不记。`prune_prefixes("D1")` 加 `D1-ecl-total` / `D1-writeoff-total` / `D1-endorse-total`（D1-9、D1-13 合计在原条目前缀内）。口径照页面：D1-9 合计与笔数按 `useD1InterestCheck` 全部行参与（页面反序列化不保留 `rowType`，库里若存了合计行页面也会计入；行级记录仍跳过合计行）；D1-8 `discountTotal` 取贴现区全部行，另两项按 `useD1CrossSheet` 跳过 `rowType=summary`、「是否终止确认」不 strip。
      - 新模块 `d1_note_value_sources.py`（175 行）：模板类型取 `DisclosureEngine._get_active_template_type`（与推送同源；读不到不写不清），只写该版；`D1-note-category-summary:cat-{种类}:{end|prior}{Balance|Provision|BookValue}`（`summary_rows`，无审定表数时按导入行 rowId 记、输入标手工）、`D1-note-class-{end|prior}-rows:{rowId}:{ratio|lossRate|bookValue}`（`_class` 取数后按 `deriveClassRow` + `safeDivide` 现算，比率 4 位；分类表不取数时不记）、`D1-note-movement-rows:{rowId}:endBalance`（`build_movement` 后按 `calcDisclosureBadDebtEnd` 算）、`D1-note-{pledged|endorsed|transfer}-rows:_aggregate:{各金额列}`；清理前缀 7 个条目；`linkage_d1._save_provenance` 末尾加一行调用（失败只记日志）。
      - 降为 R：`note.soe-portfolio-subtotals`、`note.soe-portfolio-aging`（后端无 `buildD1SoeAgingRows` 的构建函数，只在页面计算），由 8.2 写进 Realtime_Registry。
      - 标签：新增合计字段尚未登记值绑定，过渡期中文名写进 `checklist_aggregates._D1_FIELD_NAMES`（17 项，名与 C9 对应元数据段名一致），`test_d1_formula_text_single_source.LABEL_FIELDS_KEPT` 同步登记理由「待任务 8.2 登记」，8.2 绑定后两处须删（`test_label_whitelist_has_no_stale_entries` 会点名）；该守卫夹具补 D1-8 两区各一行、条目集合补三个新条目、`CHECKLIST_SOURCES` 补新伴生模块（规则说明「Σ 背书区汇票金额」与元数据 d1-8.endorsed-transfer-total 同字被打红，已改写）。
      - 既有断言改动（新记录是本任务的预期行为）：`test_checklist_value_sources.py` 4 例由「总条数 / 空列表」改为「逐行记录条数不变 + 合计另记」，D1-13 合计 0 例改为断言例外率不记、已核对 0 / 0 照记。
      - 测试：新增 `tests/formula_hub/test_d1_value_sources_totals.py` 6 例（各新值按页面口径手算比对、无行不记、附注只写所选版本、上市变动表只有合计行、标签无英文标识符；SQLite 真 ORM 三个写入方 `save` 后新键全在，注入 8 个过期键 + 1 个外部键再保存且 D1-8 两区清空 ⇒ 过期键与贴现背书合计 / 附注背书合计被删、外部键保留）；进程内变异 6/6 打红（`mut_81.py`：d1_value_sources 不清理新条目、附注不清理、净计提计入收回、ECL 合计漏单项、已核对笔数不累计、变动表期末不减其他）。回归 cwd=backend、隔离库名，`tests/formula_hub tests/formula_management -k "value_source or checklist or d1"` 907 passed / 0 failed；`diff_failures.py --section 后端` 新增 0（「修复 56」是本选集未选中的基线环境类失败）。行数门对 9 个改动文件 exit 0；ruff 对新增 / 改动行通过（`checklist_value_sources.py` 余下 4 条为改动前已有）。
      - 未做：前端真函数对拍夹具（任务 8.3）、共享库真库对账（任务 12.1）；附注各表值取的是推送写进披露表的构建值，审计员在披露表手改后页面显示值与记录值会不同。
  - [x] 8.2 绑定登记、Realtime_Registry 与完备性守卫
    - `d1_value_bindings.BINDINGS` 按 C9 补 A / B 类；`Realtime_Registry` 放 `d1_value_bindings.REALTIME`（id → 理由，26 条）；D1 守卫加 `binding_completeness_problems` 断言
    - 变异：删一条 REALTIME 登记 / REALTIME 里放一个已绑定 id ⇒ 各自红
    - _Requirements: R8.1, R8.4, R6.4_
    - 备注（2026-12-14，主工作区 dev1.0，未提交；未动 CHECK_BINDINGS）：
      - `d1_value_bindings.py`（→ 204 行，仍只 import 标准库与 `formula_value_bindings`）：BINDINGS 18 → 45 个值绑定元数据 id（绑定 99 条），新增 27 个 = A 4（`d1-1.audited` `D1-adj-rows` `gross-*` / `bd-*` 的 `prior-aud` / `current-aud`；`d1-2.current-unadjusted` / `d1-4.current-unadjusted` 明细 `*:row`；`d1-7.status-movements` 三列）+ B 23（`d1-1.net-value` `net-*`、`section-subtotal` `total-*` 八字段、`change-amount` 两条目 `*:change`；D1-2 / D1-4 逐行审定；`d1-2.total` / `d1-4.subtotal` / `d1-4.note-type-subtotal`（`{k}`）三段「期初未审 / 期末未审 / 期末审定」；`d1-4.net-provision`；D1-8 三条；`d1-9.totals` 六段；`d1-10.book-balance` = `D1-adj-summary:total-gross:current-aud`；`d1-13.checked`；`d1-15.total` 三段；`d1-16.totals` 三段；附注四条，比例 / 损失率 `unit="ratio"`）。写入方自拼标签的绑定（d1_value_sources / d1_note_value_sources / D1-8 背书区合计第二段）`labels_source=False`；「背书区合计」与「已背书转让未到期合计」同一值 `endorseTransferTotal`，标签来源登记在后者。新增 `REALTIME` 28 条 = C9 的 R 26 条 + 任务 8.1 降级的 `note.soe-portfolio-subtotals` / `note.soe-portfolio-aging`（后端无 `buildD1SoeAgingRows` 构建函数）；84 条元数据 = 值绑定 45 + 只有勾稽绑定 11 + REALTIME 28，三者不相交。
      - 过渡项：D1-8 三个、D1-13 两个、D1-16 三个合计改取元数据 name，已从 `checklist_aggregates._D1_FIELD_NAMES` 与 `LABEL_FIELDS_KEPT` 删除；D1-9 六个、D1-15 三个合计的元数据 name（「合计与差异统计」「合计」）不按「 / 」分段，取元数据 name 会让各值标签相同，故绑定 `labels_source=False` + 段名 `label`，中文名表保留并把理由改为永久理由（同 d1-7.status-movements 先例）。计数值（`diffCount` / `checkedCount`）无计数单位，公式中心按金额两位小数显示。
      - 守卫：`test_d1_surfaced_catalog_parity.py` 新增判据 5 `test_every_meta_entry_bound_or_registered_realtime`（`sk.binding_completeness_problems("D1", meta, REALTIME) == []`）。进程内变异 5/5 打红（`mut_82.py`，前后 sha256 证磁盘未改）：删 REALTIME[`d1-1.change-rate`]、删 REALTIME[`note.soe-portfolio-aging`]、REALTIME 加值已绑定 `d1-9.totals`、加勾稽已绑定 `d1-16.reversal-diff`、理由为空，各自点名 id。
      - 改了既有断言（均因绑定扩充）：`test_d1_value_bindings.py` 夹具补 D1-8 两区、D1-2 / D1-4 明细行，产出改为三个写入方（`cvs.records` + `dvs.all_records` + `nvs.records(…, "soe")`，附注用去掉单项行与审定表覆盖的一份），`row_matches` 支持 `"{前缀}*"`，比率单位表加附注两项，变异表加「逐行前缀写错」；`test_d1_formula_values.py::test_unbound_meta_untouched` 的未绑定示例 `d1-2.current-unadjusted` 已绑定，改用 REALTIME 里的 `d1-3.current-unadjusted` 并断言其在 REALTIME 中。
      - 回归：cwd=backend、隔离库名，`tests/formula_hub tests/formula_management -k "d1 or binding or subjects or value"` 991 passed / 2 skipped / 1 failed（`test_report_config_execute_trace::test_bs002_trace_sum_equals_value_pg`，基线已有）；`diff_failures.py --section 后端` 新增 0（「修复 55」是本选集未选中的基线失败）。`test_formula_subjects_registry`（只 import 标准库、跨科目不相交）通过；4.2 等价性质测试钉参考副本绑定，不受影响。`check_file_size.py` exit 0；ruff 仅 `checklist_aggregates.py:186 ChecklistSpec` F821（改动前已有）。
      - 未做：B 类值的前端真函数对拍（任务 8.3，对拍不等再降为 R）；真库与浏览器看新值（任务 12）。
  - [x] 8.3 对拍夹具
    - 新 vitest 生成器 `audit-platform/frontend/src/components/workpaper/composables/__tests__/generateFormulaMetaParityFixture.spec.ts` 用前端真函数为 B 类每个值算期望，写 `backend/tests/fixtures/formula_meta_value_parity_d1.json`（无时间戳）；后端 `tests/formula_hub/test_d1_meta_value_parity.py` 逐值断言
    - 对拍不等的值：该条降为 R，REALTIME 写差异，备注列出
    - _Requirements: R8.3_
    - 备注（2026-12-14，主工作区 dev1.0，未提交；未改任何生产代码，BINDINGS / REALTIME 不变）：
      - 生成器（333 行）挂载页面真 composable 取值，与打开页面同序：先 `useD1Adjudication`（immediate watch 把明细同步进 `D1-adj-rows`），再 `useD1InventoryCount` / `useD1DetailCategory` / `useD1BadDebt` / `useD1EndorsementDetail` + `useD1CrossSheet` / `useD1InterestCheck` / `useD1SamplingVouching` / `useD1EclCalc`（调 `hydrate()`，同页面 onMounted）/ `useD1WriteoffCheck` / `useD1Disclosure`；取 `adjudicationSections` 各行与小计（`buildRow` / `buildSubtotalRow`）、`bookBalance`、D1-2 / D1-4 `rows` / `subtotalRow` / `noteTypeRows`（slug 用 `d1CategorySlug`）、`calcSourceEclProfitLoss`、`discountTotal` / `endorseTotal` / `discountNotDerecognizedTotal` / `endorsedTransferTotal`、`totalRow` / `totalDifference` / `differenceCount` / `maxDifference`、`checkedCount` / `checkedAmountTotal`、`grandTotalRow`、`reversalTotalE` / `reversalTotalF` / `writeoffTotalC`、附注 `categorySummaryRows` / `classEndRows` / `classPriorRows`（`deriveClassRows`）/ 变动表逐行 `calcDisclosureBadDebtEnd` / `pledgedTotal` / `endorsedTotal` / `transferTotal`。只在表里有行时取该表的值、逐行值只取库里存了的行（与后端「宁缺勿造」同口径）。默认只比对，`UPDATE_FORMULA_META_PARITY=1` 才写盘；条目按 key + meta 排序、LF、无时间戳。
      - 夹具 3 个用例共 404 条（398 个不同值键，带元数据 id 的 297 条；`meta=null` 是写入方也记但公式中心未绑定的字段，如净值行未审 / 调整列、合计行其余 5 列）：`main`（D1-1/2/4/8/9/10/13/15/16，含第三位小数、S2 人工覆盖与手工调整、动态信用证、显式 / 行名 / 找不到票据种类、0 利率与缺日期、0.004 小差异、「不适用」、未填终止确认、Σ转回为负）136 条；`note_soe` 135 条、`note_listed` 133 条（输入取 `d1_disclosure_extract_contract.json` 的源数据与推送写进 `D1-disc-*` 的行）。同一键由页面两个函数给出的两处（`d1-10.book-balance` 与审定表原值小计期末审定、`d1-8.section-totals` 背书区合计与 `d1-8.endorsed-transfer-total`）各记一条、分别断言。
      - 后端测试 9 例：键集合相等 + 每值 == `round(页面值, digits)`（金额 2 位、比率 4 位）×3 用例；条目落在该元数据 id 的值绑定上且比率单位与 `Binding.unit` 一致 ×3；23 个 B 类 id 全覆盖且不在 REALTIME；附注两例断言 `D1-disc-*` 输入 == `d1_disclosure_extract.disclosure_value` 对同一源数据的产出。后端口径按保存链路：先 `linkage_d1.sync_derived_into_rows` 再跑 `summary_records` / `detail_total_records` / `checklist_d1_totals.d1_total_records` / D1-13 两个已核对值 / `d1_note_value_sources.records`。
      - 对拍结果：23 个 B 类 id 全部相等，无不等项，无降为 R 的条目。
      - 变异（`tmp_formula_center_generalization/mut_83.py`，进程内改内存源码重新执行、跑完还原，前后 sha256 证磁盘未改）9/9 打红：小计漏加最后一行、净计提不取转回绝对值、变动额不减期初、ECL 合计漏单项、未终止确认漏掉未填行、差异笔数加 0.01 容差、已核对笔数多计、附注比例分母多 1、变动表期末不减其他。首轮 7/9：净计提与差异笔数两条存活（原输入 Σ转回为正、没有不足一分的差异），补「Σ转回为负」与 0.004 差异行后重生成夹具才打红。
      - 回归：cwd=backend、隔离库名，`tests/formula_hub tests/formula_management -k "d1 or value or binding"` 990 passed / 2 skipped / 1 failed（`test_report_config_execute_trace::test_bs002_trace_sum_equals_value_pg`，基线已有）；`diff_failures.py --section 后端` 新增 0（「修复 55」是本选集未选中的基线失败）。前端 `__tests__/d1*` + `useD1*` + 两个对拍生成器 47 个文件 503 passed / 0 失败。ESLint / ruff / 行数门对新文件通过。
      - 观察项（未改）：D1-13 后端判「已核对」对核对值做 `strip()`，页面只排除空串与「不适用」，核对值为纯空格时两侧不同（下拉选项不会产生，夹具未覆盖）；D1-2 固定行 rowId 重复时页面只取第一行进合计、后端全部求和（同样未覆盖）。
  - [x] 8.4 性质测试：写入集合只增
    - **Property 9: 写入集合只增**（参考副本取自基准提交的写入方）
    - **Validates: Requirements 8.2**
    - 备注（2026-12-14，主工作区 dev1.0，未提交；只新增测试文件与参考副本，未改生产代码）：
      - 参考副本 3 个（`git show 3dabfe846:…` 原样拷出，文件头写原文 sha256；生成脚本 `tmp_formula_center_generalization/p9/make_refs.py`）：`tests/formula_hub/_d1_value_sources_ref_3dabfe846.py`（2 处 import 改指既有 `_d1_disclosure_extract_ref_3dabfe846`）、`_checklist_value_sources_ref_3dabfe846.py`（1 处改指伴生副本）、`_checklist_aggregates_ref_3dabfe846.py`（5 处：主模块两处、`label_ref` 改指既有 `_d1_value_bindings_ref`、`d1_disclosure_extract`、`adj_value_key`）。`test_reference_is_verbatim_copy` 改回 import 行后比 sha256（读时 CRLF→LF）；副本仍借用的生产模块 `d1_adjustment_bringin` / `formula_meta` / `value_provenance` / `js_compat` 钉基准 sha256，`linkage_d1` 按 AST 剔掉 `_save_provenance`（自基准起唯一改动，写库挂钩）后钉 sha256，防「旧写入方」悄悄变新。
      - 用例 `tests/formula_hub/test_d1_value_sources_superset_properties.py`（18 例）：hypothesis（max_examples=5）随机生成 D1-1 审定表 / D1-2 / D1-4 明细 / D1-5（新旧两种行格式）/ D1-7 备查簿两桶 + 截止日 / D1-8 两区 / D1-9 / D1-12 / D1-13 + 可容忍误差率 / D1-15 两表 / D1-16 两区，外加四表种子与调整分录台账、附注模板（无 / 国企 / 上市），另 `@example` 一个每张表都有数据的固定用例。断言：旧集合（参考 `all_records` + `records(…, "D1")`）每个键在新集合（生产 `all_records` + `records(…, "D1")` + `d1_note_value_sources.records`）里都有、同键条数与逐条记录相等（NaN 视为相等）；新增键只落在 8.1 登记的范围（`D1-adj-summary` / `D1-bd-total` / `D1-bd-notetype` / `D1-ecl-total` / `D1-writeoff-total` / `D1-endorse-total` / `D1-note-*` 整条目，`D1-adj-rows:*:change`，明细三表 `prior-aud` / `current-aud`，`D1-cat-rows` 与 `D1-interest-rows` 的 `_aggregate`，D1-13 `_aggregate` 的 `checkedCount` / `checkedAmountTotal`）。
      - 与任务 10.1 的交互：实测 10.1 在跑本任务期间改了 D1 记录的展示文字——逐行记录口径说明 `checklist_compute:{条目}` → `ROW_RULE`「检查表逐行重算（与页面同口径）」、D1-5 输入原子名「Σmax(借,贷)」→「Σ借贷较大者」与口径「Σ max(借方, 贷方)」→「Σ 借方与贷方中较大者」；值、原子 kind / value / source_ref、键均未变。故按指示加「中文化映射」豁免 `_text_ok`：标签 / 口径说明 / 输入原子名三类文字，旧文字含 ASCII 标识符（判据同 C10，去掉 TB/AJE/RJE/ECL 等白名单）且新文字不含 ⇒ 放行，其余逐字比；`test_chinese_exemption_is_narrow` 钉住中文改中文、新文字仍含英文、改值 / source_ref 都红。未改 10.1 的任何文件。
      - 变异（进程内改内存源码 exec 成新模块，不写磁盘）6/6 打红：删 D1-12 质押聚合整类、删审定表审定格记录、明细期末未审 +0.01、明细行标签改字、质押金额输入原子改名、汇总条目改名（新键越界）。
      - 回归：cwd=backend、隔离库名，本文件 18 passed；`tests/formula_hub -k "d1 and value"` 133 passed / 0 failed（中途一次 collection ERROR 是 10.1 正在删除 `test_d1_value_source_labels_chinese.py`，重跑消失）。ruff 通过。
  - [x] 8.5 性质测试：绑定完备性判定
    - **Property 10: 绑定完备性判定**
    - **Validates: Requirements 6.4**
    - 备注（2026-12-14，主工作区 dev1.0，未提交；只新增测试文件，未改骨架与生产代码）：
      - 新增 `backend/tests/formula_management/test_meta_parity_skeleton_binding_properties.py` 2 条性质（hypothesis `max_examples=5`，虚构科目 X7，用 `SubjectBindings` / `Binding` 构造）：①问题集合与集合运算独立算出的期望按「(类别, id)」计数逐条相等（未登记 = 元数据 − 值 − 勾稽 − Realtime；已有值绑定 = Realtime ∩ 值；已有勾稽绑定 = Realtime ∩ 勾稽 − 值；失效 = Realtime − 元数据；空理由 = strip 后为空），并断言「无问题 ⇔ 三组覆盖元数据且 Realtime 与绑定不相交、都在元数据里、理由非空」；固定例让五类问题各出现一次 ②每个 id 随机分到 值 / 勾稽 / 两者 / Realtime（理由非空）时返回空。
      - 结果：2 passed；`tests/formula_management -k "skeleton or d1_surfaced"` 194 passed；ruff 通过。
      - 变异（`tmp_formula_center_generalization/mut_85.py`，进程内改 `binding_completeness_problems` 内存源码重新编译，前后 sha256 证骨架文件未改）5/5 打红：已绑定只看值绑定、未登记判定不扣 Realtime、不查失效登记、空理由不 strip、过期登记一律说值绑定。

- [ ] 9. D1 勾稽覆盖：C 类（C9）
  - [x] 9.1 新增 8 个勾稽与绑定
    - `d1_disclosure_extract.subject_checks` 加 `d1.gross_vs_d1_2`、`d1.tb_check_current`、`d1.tb_check_prior`、`d1.note_type_vs_subtotal`、`d1.ecl_vs_d1_4`、`d1.sampling_exceeds_tolerance`、`d1.reversal_vs_d1_4`、`d1.writeoff_vs_provision`（`warn=False`，容差与方向按 C9）；`CHECK_BINDINGS` 补 9 个元数据 id（`d1.ecl_vs_d1_4` 绑两条）
    - 实施时核对 `entry_checks` 拿到的 `tb_rows` 含 1121 与 1231 备抵；拿不到则 TB 两条不产出并在备注写明
    - 验收：每个勾稽一组「一致 / 不一致 / 一侧缺数」用例；告警快照不变
    - _Requirements: R9.1, R9.2, R9.3_
    - 备注（2026-12-14，主工作区 dev1.0，未提交）：
      - 改动：`d1_disclosure_extract.py` 的 `subject_checks` = `disclosure_checks` + 8 个 C 类勾稽（新常量 `CHECK_GROSS_VS_D1_2` 等、`_quiet` 统一 `warn=False`、新函数 `bad_debt_change_totals` = 前端 `readD1BadDebtChangeTotals` 移植），`CheckResult.diff` 放宽为 `float | None`（判定型用 None；`add_check` / `attach_check` / `_check_of` 原本就接受 None）；`disclosure_checks` / `disclosure_warnings` 未改。`d1_value_bindings.CHECK_BINDINGS` 补 9 个 id（`d1-1.gross-vs-d1-2` / `d1-1.tb-check-current` / `d1-1.tb-check-prior` / `d1-4.note-type-check` / `d1-4.ecl-difference` / `d1-15.ecl-vs-d1-4` / `d1-13.exceeds-tolerance` / `d1-16.reversal-diff` / `d1-16.writeoff-exceeds-provision`，均在 `d1.json`、均 `logic_check`、不带 `expand`），BINDINGS 未动。
      - 口径（diff = 元数据公式左 − 右，按分取整；是否一致按未取整差额判）：gross_vs_d1_2 = 审定表 `grossTotal.currentUnadjusted` − Σ`read_category_amounts` 期末未审，容差 0.005，D1-2 无行不产出；tb_check_current / prior = 净值小计审定（原值合计审定 − 坏账合计审定）− (`tb_rows` 1121 − 1231-01)，期末取 `ending`、期初取 `opening`，容差 0.005，`tb_rows` 为 None、缺 1121 行、该期 1121 未取到或审定表 `hasData` 假不产出；note_type_vs_subtotal = Σ按票据种类小计 − 本表全部明细行合计（期末未审，期末一致再比期初未审），容差 0.01，D1-4 无明细金额不产出；ecl_vs_d1_4 = Σ(余额 × 损失率)（D1-15 单项 + 组合）− D1-4 期末审定（`bad_debt_totals`），容差 1，ECL 或 D1-4 无行不产出（D1-4 页前端提示阈值 0.005，按 C9 统一用 1）；sampling_exceeds_tolerance：任一例外占比（不取整）> 可容忍误差率 ⇒ 不一致，`diff=None`，核查金额口径同 `_aggregate_d1_sampling`，核查金额合计 0 不产出；reversal_vs_d1_4 = D1-16 转回合计 − D1-4 Σ(本期转回 + 收回)，容差 0.005；writeoff_vs_provision：核销合计 > D1-4 本期计提合计（不含 AJE / RJE）⇒ 不一致（严格大于，同 `isWriteoffExceedsProvision`），diff = 核销 − 计提，D1-4 无行或计提 ≤ 0 不产出。补充裁定：reversal / writeoff_vs_provision 在 D1-16 对应区没有行时也不产出（与既有 `d1.writeoff_d14_vs_d16` 同规则；前端此时按 0 显示）。抽凭勾稽在本模块按同口径现算，未复用 `_aggregate_d1_sampling`：那里存的是 4 位小数占比，用它比阈值会在边界与前端不同，且该文件正由任务 8.1 修改。
      - tb_rows 核对：`tier_a.binding_for("D1").account_prefixes == ("1121", "1231-01")`，`code_note_rows` 产出 `D1-note-1121` / `D1-note-1231-01`（`contra`）/ `D1-note-total` 三行 ⇒ 两条 TB 勾稽能产出。SQLite 引擎级一次性对账（`tmp_formula_center_generalization/test_t91_engine.py`，449c1fc8 的 checklist 灌进 `env_soe` 真跑 D1 推送，临时复制进 tests 跑完即删）：原有两项与 `d1_before_checks.json` 相同；新增 6 项进 `detail.checks`（含 `d1.tb_check_current` / `d1.tb_check_prior`，夹具试算表与真实审定数不同故不一致），均 `warn=false`，`detail.warnings` 为空；该 checklist 下 D1-16 无对应行，reversal / writeoff_vs_provision 未产出。输出 `t91_engine_checks.json`。
      - 测试：新增 `tests/formula_hub/test_d1_subject_checks_c9.py` 17 例（tb_rows 科目核对 1、全部新勾稽 warn=False 且原有勾稽在前原样且告警不变 1、8 个勾稽各一组一致 / 不一致 / 一侧缺数共 7 例、新勾稽都有绑定 8 例）。改了 3 处既有断言（原因均为绑定表扩充）：`test_d1_formula_instance_checks.py::test_check_bindings_finalized` 的定稿表加 9 项；同文件 `test_attach_check_mapping` 的「未绑定」示例从 `d1-4.note-type-check`（现已绑定）换成 R 类 `d1-7.memo-vs-ledger`；`test_get_attaches_latest_checks_without_refreshing` 带 `check_status` 的集合改为「元数据 id 在 CHECK_BINDINGS 中的条目」，并断言新绑定条目在旧运行记录下为未刷新；`test_d1_push_run_checks.py::test_entry_checks_dispatch_by_subject_registry` 期望改为 `subject_checks(entries, None)`，并断言原有勾稽在前、原样。这 4 个文件 + Property 7（`test_formula_center_warnings_properties.py`）共 43 passed。
      - 告警快照：`warn_snapshot_51.py` 重跑存 `warn_snapshot_91_after.json`，`t91_warn_compare.py` 对比 `warn_snapshot_51_before.json`：8 个场景 `disclosure_warnings` / `provision_gap` / `entry_warnings` / `disclosure_checks` 逐字相同，`entry_checks` 去掉 `wp_code` 与新增项后相同，新增项全为 `warn=False`。
      - 回归：cwd=backend、隔离库名，`tests/formula_hub -k "d1 or disclosure or push or subjects"` + `tests/test_formula_push*.py`：1816 passed / 3 skipped / 5 failed（均为基线已有的 `_pg` 用例）；`diff_failures.py --section 后端` 新增 0（「修复 51」是本选集未选中的基线失败）。第一次跑时 `test_checklist_value_sources::test_d1_13_zero_total_not_recorded` 红过一次，单跑与重跑全选集均过，系 8.1 并发修改 `checklist_value_sources.py` 期间的中间态。ruff 通过，`check_file_size.py` 对改动文件 exit 0。
      - 未做：Property 8 性质测试与 diff 取反变异（任务 9.2）；共享库统一刷新重跑未做（不写共享库）；前端判定型徽标（任务 11.1）。
  - [x] 9.2 性质测试：勾稽方向与状态映射
    - **Property 8: 勾稽方向与状态映射**
    - 变异：任一新勾稽 `diff` 取反 ⇒ 红
    - **Validates: Requirements 4.3, 9.2**
    - 备注（2026-12-14，主工作区 dev1.0，未提交；只新增测试文件，生产代码未改，未发现生产缺陷）：
      - 新增 `backend/tests/formula_hub/test_d1_subject_checks_direction_properties.py`，11 例全过。方向性质（hypothesis 5 例 + 两个 @example「全一致 / 全不一致」）：一次生成 D1-2（银承 + 可选财务公司种类）、D1-4（银承 / 信用证明细行，信用证即未识别种类）、审定表商业承兑人工期末未审、试算表（无 / 全 / 期初未取到）、D1-15（无 / 贴着 D1-4 期末审定 ± 0.1 × 偏移 / 随机）、D1-13 抽凭、D1-16 转回（无 / 恰好相等 / 随机）与核销，本文件按构造独立算出 8 个勾稽的左、右两侧（不调用被测函数，容差按 C9 写死：0.005 / 票据种类 0.01 / ECL 1）。断言：产出集合等于按缺数规则推出的集合；数值型 `diff == round(左 − 右, 2)`、`ok == |左 − 右| ≤ 容差`（票据种类先期末后期初，期末一致才报期初差额）；核销 vs 计提是单侧阈值，按 `ok == 核销 ≤ 计提` 判（diff 仍 = 核销 − 计提）；抽凭判定型 `diff is None`、`ok` 等于本文件「任一例外占比 > 可容忍误差率」判定（可容忍误差率非法串回落 0.05）；全部 `warn is False`。状态映射性质（5 例 + 1 个 @example）：勾稽结果带 `wp_code` 经 JSON 往返，再走 `formula_instance._check_of`（公式中心读运行记录的同一转换），随机丢掉部分勾稽，对 `d1.json` 全部元数据 id 加两个不存在的 id 调 `formula_values.attach_check`：在 `check_bindings("D1")` 里的带 `check_status`，`ok` / `diff` 等于勾稽结果，被丢掉的为 None，`at` 原样；不在其中的不带；映射为 None（运行记录读取失败）都不带。`CHECK_BINDINGS` 运行时读取，未钉死（8.2 并行改 BINDINGS 不影响）。
      - 防空转：两个固定例都产出全部 8 个新勾稽，全一致例全 `ok`，全不一致例全不 `ok` 且 7 个数值型差额非 0。一次性加大样本 300 例（`tmp_formula_center_generalization/p8_big_sample.py`，用完已删）全过，8 个勾稽一致与不一致各至少出现 20 次。
      - 变异 7/7 打红（读被测文件源码、内存中替换后 exec 成新模块，不写磁盘；先断言靶点恰好出现一次，另有用例证明不改源码 exec 出的模块与生产模块输出相同）：gross_vs_d1_2 / 两条试算表（同一函数 `net - tb`）/ 票据种类 / ECL / 转回 / 核销 vs 计提各取反一次，再加 `_quiet` 统一取反；每个都由方向判定在「全不一致」例上报出符号相反的差额。判定型抽凭没有差额，不做取反变异。
      - 回归：cwd=backend、隔离库名，`tests/formula_hub -k "d1 and (check or disclosure)"` 121 passed / 0 failed；ruff 对新文件通过。

- [ ] 10. 全循环值来源标签中文化（C10）
  - [x] 10.1 字段中文名登记与写入方修正
    - 新建 `formula_hub/value_source_field_names.py`（收 `_D1_FIELD_NAMES` 与 D2~D7、E1、F1~F3 全部产出字段）；`_field_label` 回落改读它；删 `checklist_f1/f2/f3_sources.py`、D2-12、D7-3 原子名里的英文后缀；D6-6 方向映射中文
    - 守卫 `tests/formula_hub/test_value_source_labels_chinese.py` 取代 D1 专用文件（用例并入后删旧文件），判据按 C10
    - 验收：守卫全绿；`checklist_value_sources.records` 全 Subject 与 F 循环写入方的既有测试与基线差集为空
    - _Requirements: R10.1, R10.2_
    - 备注（2026-12-14，主工作区 dev1.0，未提交）：
      - 中文名表 `value_source_field_names.FIELD_NAMES`（条目 → 字段 → 中文，只 import 标准库，守卫用 ast 断言）37 个条目 100 项：D1 20（原 `_D1_FIELD_NAMES` 20 项整体迁入后删掉该常量；D1 那一节键集合 = `test_d1_formula_text_single_source.LABEL_FIELDS_KEPT`，该用例改读新表）、D2 14、D4 7、D5 3、D6 3、D7 7、E1 6、F1 7、F2 25（F2-3~F2-8 六张明细各 3 项）、F3 8；D3 无检查表来源。`_field_label` 改为：元数据 name → `field_name(item, field)` → 字段名。原来手写项目名的聚合器（D2-12 质押 / 保理、D2-7、D4-14、D6-6、D7-3、D7-7）改为经 `_field_label` 取名，生成的标签文字不变；这样中文名表删一项，标签即回落英文、守卫打红。
      - 改掉的英文：①逐行记录口径 `checklist_compute:{条目}` → `checklist_aggregates.ROW_RULE`「检查表逐行重算（与页面同口径）」（来源面板「口径」列会显示它）；②原子名英文后缀全部删除：F1 18 处、F2 21 处、F3 19 处、`checklist_value_sources` 逐行 spec 35 处（E1-2 / E1-6 / D5-4 / D2-9 / D2-10 / D4-19 / D4-17·18），`Σamount` → `Σ金额`；③D2-12「风险已转移 riskTransferred」「保留控制 controlRetained」「质押金额合计 ΣpledgeAmount / pledgeTotal」「ΣendBalance」，口径「Σ pledgeAmount」「Σ endBalance（模板 B19）」「计数 derecognition == 终止确认」；④D7-3「ΣdebitAmount / ΣcreditAmount / debitTotal / creditTotal / balanceDiff」及口径「Σ debitAmount / Σ creditAmount」；⑤D6-6 原子「检查金额 Σ{debitAmount|creditAmount}」→「检查金额 Σ借方金额 / Σ贷方金额」（方向本就是中文「本期借方 / 本期贷方 / 期后结转」，值键 `ratio_{方向}` 不改）；⑥D2-7 / D7-7 / D4-14 口径与原子里的 `debitAmount`、`isAbnormal`、`voucher.amount`、`abnormalCount`、`checkedCount`、`totalVoucherAmount`、`totalRevenueAudited`、`targetSampleSize`，`min(…, 100)` → 「…（最高 100）」；⑦D1-5「Σmax(借,贷)」→「Σ借贷较大者」、口径「Σ max(借方, 贷方)」→「Σ 借方与贷方中较大者」；⑧D4-17 / D4-18 标签表名「D4-17-rows 截止测试」→「D4-17 截止测试」；⑨`d2_value_sources` 口径「SUMIF(信用风险组合方式 = X)」「SUMIF(D2-2 信用风险组合方式)」→「按 … 条件求和」（SUMIF 不在 C10 白名单）。值、键、`source_ref` 均未改。
      - 守卫 `test_value_source_labels_chinese.py` 11 例：夹具 = `test_d1_value_bindings._D1_RESPONSES` / `_NOTE_RESPONSES` + 本文件 D2~D7、E1、F1~F3 每个检查表条目一行 + D2 审定表明细 / 坏账区；覆盖 `checklist_value_sources.records` 11 个科目代号（D3 无产出）、`d1_value_sources.all_records`、`d1_note_value_sources.records`（国企 / 上市）、`d2_value_sources.all_records`，共 333 条记录；判据按 C10 正则 + 白名单，查标签 / 口径 / 原子名；另有完备（检查表每个字段取元数据 name 或在中文名表）、无多余项、表内中文名本身无英文、纯标准库、`ROW_RULE` 中文；旧文件三例（夹具产出、无驼峰、驼峰变异）并入后删 `test_d1_value_source_labels_chinese.py`，变异扩为驼峰 / 小写词 / 下划线五种 + 白名单术语不红，另加「中文名表删 F3-4 `payableInterest` ⇒ 标签回落英文且完备性红」。改动前探针 `tmp_formula_center_generalization/scan_labels.py` 对同一批产出命中 239 处（去重 193 类），改后 0。
      - 改了的既有断言：`test_checklist_f1/f2/f3_sources.py` 各一处 `rec[4] == "checklist_compute:…"` 改为 `== ROW_RULE`（口径文字按本任务改成中文，断言语义「带规则标识」不变）；`test_d1_formula_text_single_source.test_label_whitelist_fields_have_chinese_names` 改读新表的 D1 节，`CHECKLIST_SOURCES` 补 `value_source_field_names.py`。任务 8.4 的 `test_d1_value_sources_superset_properties` 已预留中文化豁免，未改。
      - 验证：cwd=backend、隔离库名，`tests/formula_hub tests/formula_management -k "value or checklist or label or d1 or d2 or d3 or d4 or d5 or d6 or d7 or e1 or f1 or f2 or f3"` 1586 passed / 4 skipped / 1 failed（`test_report_config_execute_trace::test_bs002_trace_sum_equals_value_pg`，基线已有的 `_pg` 用例）；`diff_failures.py baseline_failures.txt t101_junit.xml --section 后端`：候选失败 1 / 新增 0（「修复 55」是本选集未选中的基线失败）。`test_d1_meta_value_parity.py`、8.2 的 D1 守卫均在选集内且通过。ruff 对改动文件只报改动前已有的 5 条（`checklist_aggregates.py` `ChecklistSpec` F821、`checklist_value_sources.py` 未用 import / `row_id_cache`）；`check_file_size.py` 对改动文件 exit 0。
      - 未做：D3~D7 审定表写入方（`d3/d4/d7_value_sources`、`d5/d6_linkage_parts`、`class_value_sources`）不在 C10 覆盖清单内，未扫也未改，其口径里仍有「SUMIF」等字样；真库旧标签要等下次关联刷新才重写，本任务未连共享库实测。
  - [x] 10.2 性质测试：值来源标签全中文
    - **Property 11: 值来源标签全中文**
    - 变异：字段中文名表删一项 ⇒ 红
    - **Validates: Requirements 10.1, 10.3**
    - 备注（2026-12-14，主工作区 dev1.0，未提交；只新增测试文件，未改生产代码）：
      - 用例 `tests/formula_hub/test_value_source_labels_chinese_properties.py`（106 例）：以 10.1 守卫夹具（`_D1_RESPONSES` + `_OTHER_RESPONSES` + `_D2_REMARKS`）为模板逐字段随机化（hypothesis，max_examples=5）——数值列取 0 / 空 / 负数 / 小数 / 非数字串，日期列含非法日期，布尔列取各种真假写法，文字列取原值或中英文混合的录入名称（含 `AcmeGlobal` 这类本身像标识符的），行主键取原值或随机主键，每表 0~3 行，条目随机缺失或 JSON 损坏；跑 `checklist_value_sources.records` 全科目（D1~D7、E1、F1~F3）+ D1 审定表 / 明细 / 合计 + D1 附注两版（另跑一份去掉审定表覆盖与单项行的）+ D2 审定表写入方。第二个性质复用任务 8.4 的 `d1_case` 补 D1 四表种子、调整分录台账、三种附注模板分支。`@example` 是守卫夹具原样。
      - 平台文字与用户录入的区分（design C10 没规定，取舍如下）：名称与行主键原样进标签是 `_row_label` 的设计行为，判据只放行「整体落在本例生成的某个录入串里」的命中词，拼进平台文字的英文字段名照红；录入串只用固定英文词表拼，`test_user_vocabulary_cannot_hide_field_names` 钉住任何字段名都不是录入串的子串。数值列的非数字串、模板里的结构化行主键（`fixed-bank` 等）不算录入内容，进标签即红。另有 `test_user_entered_english_name_is_not_platform_text` 钉住判据：录入英文名原判据红、本判据放行，拼回 `debitAmount` 仍红。
      - 变异（monkeypatch，不写磁盘）全部打红：中文名表 37 个条目 100 项逐项删除（参数化 100 例）；`_field_label` 回落顺序改为先字段名（被 `checklist_value_sources` / `checklist_d1_totals` 按名 import，故在内存里改源码后换 `__code__`）。
      - 放大探针 `tmp_formula_center_generalization/probe_p11.py`（300 例，database=None）：73217 条记录、7048 条标签含英文录入名，0 违规；`d1_case` 300 例 0 违规。
      - 回归：cwd=backend、隔离库名，本文件 106 passed；`tests/formula_hub -k "label or value_source"` 251 passed / 0 failed；ruff 通过。
      - 未覆盖：D3~D7 审定表写入方不在 C10 清单内（同 10.1）；随机化只覆盖模板里出现过的列，模板没有的列不会生成。

- [ ] 11. 前端：说明 / 来源列与判定型徽标（C11）
  - [x] 11.1 行视图函数与对话框绑定
    - `formulaSurfacedRowView.ts` 加 `splitDescription` / `surfacedDescriptionText` / `surfacedDescriptionTitle` / `surfacedSourceText` / `surfacedSourceTitle`，`surfacedCheckBadge` 处理 `diff=null`；`FormulaManagerDialog.vue` 只改两列插值与 `:title`
    - 验收：`components/formula` 全部 spec 过；`vue-tsc --noEmit` 按（文件, 错误码）新增 0；对话框净增行只含绑定与调用
    - _Requirements: R11.1, R11.2, R11.3, R13.5_
    - 备注（2026-12-14，主工作区未提交）：`formulaSurfacedRowView.ts` +72 行：`splitDescription(text)` 只拆结尾全角括号段，括号内按「、」「，」「,」「/」分段、每段都是 ASCII 标识符才拆（d1.json 84 条里「，」分隔最多，design 只写了「、」「/」，补上「，」「,」；含中文 / 连字符 / 空段原样）；`surfacedDescriptionText/Title` 只对 `isReadonlyProjectionRow` 行拆，悬浮为「实现：A、B」与「模板单元格：…」换行拼接，都没有给 undefined；`surfacedSourceText/Title` 只读行来源按「/」分段全是 ASCII 标识符 ⇒「{row_code} 页面计算」+「模块：A / B」，否则原样 + undefined；`surfacedCheckBadge` 在 `ok=false` 且 diff 不是数值时显示「不一致」（原为「差异」）。`SurfacedRow` 补 `readonly` / `formula_description` / `formula_source` 三个可选字段。对话框：说明列换成两个调用；来源列只读分支加 `:title="surfacedSourceTitle(row)"`，文字在来源是模块名时显示 `surfacedSourceText`，否则仍显示「只读」（此前只读行来源列一律显示「只读」，直接显示原样来源会把「报表规则映射(report_config BS-002)」「四表库(tb_balance 叶子)」这类含英文标识符的文字新露出来）；import 去掉已不用的 `surfacedTemplateTip`；净增 1 行（import 折行），其余为同行替换。新增 `__tests__/formulaSurfacedRowView.descSource.spec.ts` 12 例。验证：`npx vitest run src/components/formula` 83 文件 1124 passed / 3 skipped / 0 失败；vue-tsc（`--max-old-space-size=40960`，不加会 OOM）在 verify_wt 2ea7d374e 跑基线、复制三个文件后跑候选，均 1096 条，按（文件, 错误码）新增 0（脚本 `vuetsc_diff_11_1.py`），跑完 verify_wt 已还原；`check_file_size.py` 两文件 exit 0。已知边界：静态目录 D3-3 一条来源是 `formula_hub`（后端带入），按本规则会显示「D3-3 页面计算」，属目录来源字段写法问题，未改；浏览器实测留 12.2。
  - [x] 11.2 性质测试：说明与来源拆分
    - **Property 12: 说明与来源拆分**
    - 变异：允许中文标识符 ⇒ 红
    - **Validates: Requirements 11.1, 11.2**
    - 备注（2026-12-14，主工作区未提交）：新增 `__tests__/formulaSurfacedRowView.descSource.pbt.spec.ts`（6 例，fast-check numRuns 5，文件头 `@vitest-environment node`，因 esbuild 在 jsdom 下 TextEncoder 校验失败；被测函数不依赖 DOM）。四条性质：①往返——前缀（中文 / 数字 / 空格 / 标点含全角括号，不含 ASCII 字母与 `_` `$`）+ 1~4 个 ASCII 标识符 + 分隔（「、」「，」「,」「/」「 / 」五选一），`text` 等于前缀、`symbols` 等于原列表且全为 ASCII 标识符、`text + （ + symbols.join(分隔) + ）` 还原原文，显示文字不含任何标识符，悬浮为「实现：…」；②括号内至少一个中文标识符（其余 ASCII，顺序打乱）⇒ 原样、symbols 空、悬浮 undefined；③来源为 1~3 个小写开头模块名以「/」或「 / 」连接 ⇒ 显示「{row_code} 页面计算」且不含模块名、悬浮含全部模块名；④来源段含中文标识符 ⇒ 原样、悬浮 undefined。变异：读源码「说明列 / 来源列」一节（`const ASCII_IDENT_RE` 到「实例展开行」注释），esbuild 去类型后 `new Function` 在内存执行（注入真 `isReadonlyProjectionRow` / `surfacedTemplateTip`），不写磁盘；原样重建四条性质全绿（证明重建可信），把 `ASCII_IDENT_RE` 放宽到含 `\u4e00-\u9fff` 后②④两条均打红（断言替换靶点确实命中，防空变异）。验证：单文件 6 passed；`npx vitest run src/components/formula` 84 文件 1130 passed / 3 skipped / 0 失败。
  - [x] 11.3 挂载用例
    - 说明列不含「（computePledgeRatio）」、悬浮含「实现：computePledgeRatio」；来源列显示「D1-12 页面计算」；判定型勾稽显示「不一致」
    - _Requirements: R11.1, R11.2_
    - 备注（2026-12-14，主工作区未提交，只新增测试、未改生产代码）：新增 `components/formula/__tests__/FormulaManagerDialog.descSourceBadge.spec.ts`（3 例），挂载与 mock 照搬 `FormulaManagerDialog.surfacedCurrentValue.spec.ts`（shallowMount + 表格 / 列 / 提示框 / 对话框桩），另加 `ElTag` 桩渲染默认插槽（`renderStubDefaultSlot:false` 下原生 el-tag 桩不出文字）。行数据：D1-12 质押比例 `formula_source=useD1PledgeCheck`（取自 d1.json `d1-12.pledge-ratio` 的 owner）、说明「质押金额合计 ÷ 净值（computePledgeRatio）」；判定型勾稽行 `check_status={ok:false, diff:null}`；对照行来源「报表规则映射(report_config BS-002)」。断言：①说明列文字为「质押金额合计 ÷ 净值」、不含「（computePledgeRatio）」，`title` 含「实现：computePledgeRatio」②来源列显示「D1-12 页面计算」、`title`=「模块：useD1PledgeCheck」，对照行仍显示「只读」且无 `title` ③「计算值」列徽标文字「不一致」、type=danger、不含「差异」。验证：单文件 3 passed；`npx vitest run src/components/formula` 85 文件 1133 passed / 3 skipped / 0 失败（stderr 的 `fmt` 属性告警是 FormulaDashboardDialog 在 shallowMount 下的既有告警，同类挂载用例都有）。三条断言都与 11.1 之前的行为不同（旧来源列一律「只读」、旧徽标「差异」、旧说明原样），未另做变异。

- [ ] 12. 批 2 真库对账与浏览器实测
  - [x] 12.1 真库对账
    - 【测试】安徽 D1 底稿 449c1fc8：写前备份涉及 checklist 键，重建离屏执行器产物后统一刷新；脚本 `reconcile_d1.py` 比较「`BINDINGS` 中有记录的 id」与「公式中心带值的 id」两集合相等；逐个 C 类勾稽给出 `check_status`；`GET /formulas` 5 次中位 < 300 ms
    - _Requirements: R8.5, R9.1, R5.5_
    - 备注（2026-12-14，主工作区 dev1.0，未提交；未改生产代码）：
      - 环境：`/api/health` healthy，热重载最近一次 17:28:19Z ok（交接用时 26 秒），晚于本 spec 改动文件最后 mtime 17:27:41Z ⇒ 已加载新代码，未重启；未发现变异脚本进程；离屏执行器产物已重建（`vite build --config tools/headless-disclosure/vite.config.ts`，产物 17:36:53Z）。
      - 写共享库：为让 D1-16 三条勾稽两侧有数，先 `r121_fill.py backup` 备份底稿全部 53 个 checklist 键到 `r121_backup.json`（两目标键标「原来无」），再经 PUT 写 `D1-writeoff-reversal-rows`（2 行，合计 15,000 = D1-4 本期转回与收回）与 `D1-writeoff-writeoff-rows`（1 行 30,000），读回一致。**暂不还原**（留给 12.2 浏览器实测），任务 17 清理前执行 `r121_fill.py restore`（SQL 改回备份值、删掉备份时不存在的键）后再跑一次统一刷新。
      - 统一刷新 job 8d74fe01-5f72-4e7c-a3a8-73a623bbd635（四步，year 2025），succeeded，用时 25 秒；对应推送运行 f89fd328-c282-4934-b530-55dbee2ea78c。
      - 值覆盖（R8.5）：该底稿 wp 域值来源 254 条；BINDINGS 45 个元数据 id 中 A（有记录）44 个、B（公式中心带值）44 个，两集合相等。唯一无记录的 `note.class-derived-columns` 属设计行为：D1-15 单项计提区有余额（500,000）时 `_class` 不取数（「存在单项计提，单项余额无法拆到票据种类」），公式中心同样不带值（`r121_class_reason.py`）。
      - 勾稽（R9.1）：11 个勾稽绑定（9.1 新增 8 个勾稽 / 9 个元数据 id + 原有 `d1.provision_gap`、`d1.writeoff_d14_vs_d16`）全部有运行结果，公式中心 `check_status` 与运行记录 `detail.checks` 的 ok / diff 逐项相同：gross_vs_d1_2 一致 0；tb_check_current 不一致 −2,847,711.97；tb_check_prior 不一致 −762,867.75；note_type_vs_subtotal 一致 0；ecl_vs_d1_4 不一致 −3,560,000（两条元数据同值）；sampling_exceeds_tolerance 不一致（diff 为空）；reversal_vs_d1_4 一致 0；writeoff_vs_provision 一致 −195,000；provision_gap 一致 0；writeoff_d14_vs_d16 不一致 30,000。`detail.warnings` 中 D1 只有原有勾稽 writeoff_d14_vs_d16 的告警（测试行触发，文字是改动前就有的），新勾稽无告警。
      - 性能（R5.5）：`GET /formulas` 预热 1 次后 5 次 137.0 / 136.3 / 158.7 / 149.2 / 132.3 ms，中位 137.0 ms；6 次响应一致；surfaced 98 条。
      - 报告 `reconcile_d1_report.json` / `.md`，日志 `reconcile_d1_run2.log`（run1 是脚本 httpx 客户端用法错误，未发出刷新请求）。
  - [x] 12.2 浏览器实测
    - Playwright 打开 `http://127.0.0.1:3030` 的 D1 公式中心：逐表核对新增的行数 / 多段 / 单值、9 条新绑定勾稽条目的徽标、说明列悬浮、来源列、下钻；控制台 0 error；截图存 `shots/`；内网 `http://192.168.20.60:3030` 复测一次
    - _Requirements: R8.5, R11.1, R11.2_
    - 备注（2026-12-14，主工作区 dev1.0，未提交；未改生产代码，未写共享库，12.1 的两个 D1-16 测试键保留）：
      - 执行情况：第一次执行超时中止，当时已完成本机逐表截图与 DOM 采集；本次接着做比对、本机控制台复核和内网复测，本机截图没有重拍。`git diff --stat` 显示前端生产代码只有 11.1 改的 `FormulaManagerDialog.vue` / `formulaSurfacedRowView.ts`，超时那次执行没有改其他代码。
      - 本机（127.0.0.1）：底稿 449c1fc8 公式中心共 110 行。`b122_dom_local.json` 与 `GET /formulas`（`b122_api.json`，98 条 surfaced）按 `b122_compare.py` 逐行比对，API 条目在页面全部找到（未找到 0）。单值 13 条、多段 15 条、逐行行数 22 条、勾稽徽标 11 条，与 API 全部一致。判定型 `d1-13.exceeds-tolerance` 显示「不一致」，没有差额；其余如 D1-1 期末试算「差异 -2,847,711.97」、D1-16 核销差异「差异 30,000.00」、转回差异「一致」，均与 12.1 运行结果相同。说明列以「（标识符…）」结尾的行剩 0 行，85 行悬浮含「实现：…」。98 行来源列显示「D1-xx 页面计算」，悬浮为「模块：…」。截图：`shots/00_open`、D1-1/2/4/5/7/8/9/10/12/13/15/16 各表、`D1-1_drill_rows`、`D1-8_drill_zero`（下钻面板中文，0 显示 0.00）、`D1-16_drill_chain`、`D1-16_drill_panel`。控制台 error 0（本次重新打开公式中心计数，整个浏览器会话 53 条消息，其中 0 error、42 warning）。
      - 内网（192.168.20.60:3030，admin 登录）：采集同样 110 行，存 `b122_dom_intranet.json`。比对计数与本机完全相同，与本机 DOM 只有空白差异（textContent 与 innerText 换行不同）。按表核对 D1-12：质押比例 7.41%、预警「否」、来源「D1-12 页面计算」、悬浮「模块：useD1PledgeCheck」、说明悬浮「实现：computePledgeRatio」。核对 D1-16：三段合计 15,000.00 / 80,000.00 / 30,000.00，转回差异「一致」，核销差异「差异 30,000.00」。D1-16 多段值下钻到「数据链路」后列出 3 条值来源，项目与口径为中文，金额与页面一致。控制台 error 0（25 条消息，22 warning）。截图：`shots/intranet_D1-16.png`、`shots/intranet_D1-16_drill_chain.png`。
      - 比对脚本另报「说明列含标识符」14 行，不属于缺陷。这些行的说明不以「（标识符）」结尾，R11.1 规定这类行原样显示。分三种情况：①括号里夹中文，如 D1-1 原值 4 行「（readD1CategoryAmounts，经 readD1AdjudicationTotals 合并）」；②元数据括号后面还有文字，如 D1-1 变动率、期末 / 期初试算、D1-4 按种类小计 4 行、D1-6 业务模式、附注上市派生列；③实例服务在说明后追加了「；D1-x 当前没有认不出票据种类的明细行」，如 D1-1 原值 / 坏账「未分类」两行。审计员在这些行仍能看到函数名。要去掉，需要改元数据文字（R11.3 不允许）或放宽拆分规则（改 design C11），留给后续决定。

- [-] 13. 检查点：批 2 回归与提交推送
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

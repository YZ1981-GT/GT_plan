# 任务：公式中心按 D1 机制推广到 D4~N

> 每个科目完成标准 = 指南第四节验收清单 1~11（第 12 项实测见批末任务）。数字在备注里写现扫值与日期。

- [x] 0. 迁移工具（design 第三节）
  - 0.1 `migrate_tags.py`：挂点查找、标签生成、说明清理、写入（保留行尾）；D7 演练 `--dry-run` 输出待人工清单
  - 0.2 `reconcile.py`：旧目录 vs 生成物逐字段对账，清理函数对旧说明同样施加
  - 0.3 `propose_pins.py`：PIN 建议 + 骨架验证
  - 0.4 `provenance_keys.py`：共享库只读现扫值来源键
  - 备注（2026-12-16）：另有 `scan_gaps.py`（扫漏）、`dead_tags.py`（标签挂在没人读的 computed 上）、`probe_formulas.py`（真库只读探针）、`fc_e2e.mjs`（浏览器无头实测）、`diff_junit.py`（回归差集）、`PLAYBOOK.md`（子代理执行手册）

- [x] 1. 批 1：D 循环（D7 → D5 → D6 → D4）
  - [x] 1.1 D7 第一档（标签表改形、生成器、标签、页签解析、登记、值绑定、守卫改写、对账）
  - [x] 1.2 D5 第一档
  - [x] 1.3 D6 第一档
  - [x] 1.4 D4 第一档
  - [x] 1.5 批 1 对账报告交用户确认；确认后退役旧目录 + 开关 + 回归差集 + 提交推送
  - 备注（2026-12-16，工作区未提交）：
    - 页签清单改放新文件 `{code}FormulaSheets.ts`（不改 `*SheetLabels.ts`：它在 ACNR 发布输入指纹里）；D4 / D7 宿主 `KNOWN_HTML_SHEETS` 由清单派生，D5 / D6 宿主保留字面量、守卫比对
    - 条数 旧→新（合并 / 删除 / 扫漏）：D4 47→56（1/4/14）、D5 20→22（1/1/4）、D6 36→36（2/1/3）、D7 23→30（1/0/8）；对账意外差异 0（`tmp_formula_center_rollout/reconcile_D{4..7}.md`）
    - 值绑定 / REALTIME / PIN：D4 10 / 46 / 44，D5 10 / 12 / 18，D6 10 / 26 / 29，D7 9 / 21 / 23
    - 退役已在工作区做完：`wp_surfaced_d.py` 删 D5~D7 段与 D4 并入、删 `wp_surfaced_d_catalog_d2d4.py`、「无计算」登记迁入 `subject_guard_registry.py`、开关默认 `D1~D7`
    - 验证：真库只读探针 5 张底稿（含重药控股安徽 D4）带值 id = 有记录的绑定 id、0 降级、中位 114~144 ms；浏览器无头实测 D4~D7 公式中心值显示 10/10/10/9、控制台 0 error；formula_management + formula_hub 回归差集只多 D1 hypothesis 用例（D1 代码既有，非本工作）；formula_push + note_direct 差集 0；前端 D4~D7 相关 138 个用例文件全过；vue-tsc 改动文件无新增错误；行数门禁过
    - 用户 2026-12-16 确认「有问题及时改，用数据测试验证」⇒ 下列 4 个缺陷已修（前后端用例 + 变异反证 + 【测试】安徽真实数据核对，详见同日 memory 锚点）：D5 OCI 改为只按 D5-4 测算项目计 Σ(票面 − 公允价值)（该项目 OCI 943,950.68 → 20,950.68）；D6-3 核对改比坏账准备小计；D4 附注报表校对改比明细审定合计（该项目显出差异 195,000.00）；D4-10 回标改落 D4-9 客户行；后续批次对账无意外差异即直接提交
    - 发现的计算缺陷（原记录）：D4-10 价格异常回标按「D4-2 产品名 = 客户名」匹配，客户名改取 D4-9 后基本落不到行上；D4 附注「报表校对」两边取同一个数、差异恒 0；D6-3「减值准备明细与审定表核对」比的是 D6-1 坏账准备区块扣减「列示于其他非流动资产」后的合计，而该区块本身按 D6-3 明细汇总，差异只会等于扣减行金额（D6-8 同类核对取扣减前小计）；D5 有 D5-4 行时 OCI 期末 = 两类小计 − D5-4 公允价值合计，而 D5-4「从 D5-2 导入」只导应收票据类，应收账款类没手工补进 D5-4 时其余额整笔被当成 OCI 扣掉

- [x] 2. 批 2：E1、F1~F5（各科目第一档；F2-1 动态条目保留为非元数据条目；对账确认后退役、提交）
  - 备注（2026-12-16，已提交 25625adb1 / v1.0.560 推 dev1.0）：
    - 条数：E1 56 / F1 53 / F2 47 / F3 41 / F4 56 / F5 49；对账意外差异全 0（`tmp_formula_center_rollout/reconcile_{E1,F1..F5}.md`）；`gen_formula_meta.py --check` 13 科目全一致
    - 守卫：六科目 parity 守卫 + `test_formula_subjects_registry` 合跑 507 passed；F3/F4/F5 新建（元数据驱动骨架），E1/F1/F2 旧守卫保留（读旧目录，退役时改写）；F3/F4/F5「无计算」登记迁 `subject_guard_registry`（F3/F4/F5_NO_COMPUTATION 各 1 条 {c}A）、F3_SHARED_SHEETS 迁 `wp_surfaced_f`（与 D5~D7 同形）
    - SUBJECTS 登记 E1/F1~F5：resolver=`{c}_formula_instance:resolve_{c}_sheet_code`、bindings=`{c}_value_bindings:SUBJECT_BINDINGS`、item_prefixes=({E1-,F1-,…},)；无展开维度、不读 checklist、无勾稽产出；只有 F3 带 shared_sheets（附注国企→附注上市），F1 附注条目双表挂载不需归并，F2 旧目录 __shared__ 7 对在元数据里没有对应表 ⇒ 不登记；`SubjectSpec.shared_sheets` 改默认空串
    - 接线：`wp_formula._build_surfaced_formulas` 的 META_SUBJECTS 分支不再整体短路——E1 运行时动态条目（TB 核对 BS-002 + 四表叶子取数，BATCH2_BRIEF 明示保留）与 F2 灰度动态条目（F2_FOUR_TABLE_EXTRACTION_ENABLED 开时，默认关不接线）照出；E1/F1~F5 旧静态目录条目随之停产（退役时删旧目录）
    - 值绑定：E1 BINDINGS 1 条目（E1-cash-detail-rows 三字段）、F1 3 条目（det/lt/rp-rows 逐行）、F2/F3/F4/F5 BINDINGS=()（共享库现扫 0 条记录，宁缺勿造，全部 REALTIME 带理由）；夹具 `tests/fixtures/value_source_keys/{e1..f5}.txt`
    - 回归差集（工作区 vs 基线 worktree cd422f34c，选集 tests/formula_management + tests/formula_hub，隔离库）：工作区 57 failed + 5 errors / 4844 passed；基线 69 failed + 5 errors；**本批新增红 = 0**，基线独有 12 条全被本批修掉（D1 gen 守卫 8 条 `@symbol crossCheckRows` 补齐 + hypothesis 陈旧样本 4 条）；共有 57 = HEAD 预存环境红（连真库 PG 用例等）
    - 遗留：旧运行时接线退役（wp_surfaced_f.CATALOG 的 F1~F5 段、wp_surfaced_e1 旧目录、E1/F1/F2 旧守卫改写）待用户确认新链路生效后做；F2-1 灰度接线（surface.py 动态条目替代静态 F2-1）不在本批
    - 遗留退役已完成（2026-12-16，随 v1.0.560 提交）：`wp_surfaced_e1.py` 重写为只保留运行时动态叶子取数（删死数据 E1_SHEET_FORMULAS / E1_1_FORMULAS / TB 核对 / 1c）；`wp_formula.py` import 改名 + 删死 fallback `if base == "E1"` 分支；`wp_surfaced_f.py` 删 CATALOG（F1/F2/F3/F4/F5 段）与 F1_NO_COMPUTATION / F1_UNCATALOGUED（迁 registry），保留 F3_SHARED_SHEETS；`wp_surfaced_formulas.py` 删 F merge 块；`subject_guard_registry.py` 补 F1_NO_COMPUTATION / E1_NO_COMPUTATION / F2_NO_COMPUTATION；旧守卫 `test_e1/f1/f2_surfaced_catalog_parity.py` 删除。验证：`gen_formula_meta --check` 13 科目全一致（exit 0）；`test_formula_subjects_registry` 18 passed；`formula_management` 全目录 1800 passed / 6 skipped / 1 failed（唯一红 = `test_wp_formula_atomic_cas_pg.py` pg_only 用例，隔离库下连不上属环境红，真实共享库跑 1 passed）⇒ **批 2 退役改动零新增红**。上一会话的批 3 半成品（formula_subjects.py G1~G14 登记 / gen_formula_meta.py G 配置 / 14 个 g*.txt 夹具）已回退，批 3 从头做
    - **真实项目实测（2026-12-16，用户授权重药安徽 0ec33ac9 + 其他 4 个有 E1/F 底稿的项目）**：E1/F1 值绑定条目（E1-cash-detail-rows / F1-det-lt-rp-rows）在真实项目**无写入方**（只有【测试】安徽有记录），F2~F5 BINDINGS=() 空（共享库现扫 0 条）⇒ 真实项目公式中心显示「无值」而非错误值，**预期行为非缺陷**；重药安徽 E1 27 张 / F1 8 张 / F2~F5 44 种编码底稿存在但无值来源记录，与批 2 设计一致

- [ ] 3. 批 3：G1~G14（上一会话半成品已回退：G 登记/生成器配置/夹具全部撤销，从头做；probe 收集的宿主分发键事实见 `tmp_formula_center_rollout/_probe*.out`——G4/G6/G7 宿主用小写英文分发键、G7a/G7b 无 currentSheet 分发，接入设计要先处理）

- [ ] 4. 批 4：H1~H10

- [ ] 5. 批 5：I1~I6、J1~J3

- [ ] 6. 批 6：K1~K13

- [ ] 7. 批 7：L1~L8、M1~M10、N1~N5

- [ ] 8. 批 8：D2 / D3 第二档 ROI 评估（R8），只做收益明确项

- [ ] 9. 收尾：真库 + 浏览器实测汇总（有测试底稿的科目）、指南第八节清单更新、INDEX / memory 锚点、清理 `tmp_formula_center_rollout/`

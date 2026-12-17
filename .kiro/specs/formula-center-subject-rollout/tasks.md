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

- [x] 3. 批 3：G1~G14（上一会话半成品已回退：G 登记/生成器配置/夹具全部撤销，从头做；probe 收集的宿主分发键事实见 `tmp_formula_center_rollout/_probe*.out`——G4/G6/G7 宿主用小写英文分发键、G7a/G7b 无 currentSheet 分发，接入设计要先处理）
  - 备注（2026-12-17，验证收口会话，工作区未提交）：G1~G14 第一档迁移完成——14 个 `g{c}FormulaSheets.ts` + 宿主 JSDoc 标签 + `formula_meta/g{c}.json` + `g{c}_formula_instance.py` + `g{c}_value_bindings.py` + `formula_subjects` SUBJECTS 登记 + GenConfig 全齐；条数旧→新 G1 26→26 / G2 22→22 / G3 14→13 / G4 27→27 / G5 21→21 / G6 13→12 / G7 68→68 / G8 17→17 / G9 12→11 / G10 17→16 / G11 14→13 / G12 11→10 / G13 12→11 / G14 13→13（合计 288→280）；G 系全部 BINDINGS=()（共享库值来源现扫 0 条，宁缺勿造）、REALTIME=全部条目、PIN 覆盖 G10 13/13 G11 10/10 G12 8/8 G13 9/9 G14 10/10 零豁免（`_verify_pins_g1014.out`）。
  - `gen_formula_meta.py --check` exit 0（2026-12-17 0:40 复跑，`gen_check_out.txt`；先前 G6 `@sheet 'L2-2'` 报错系 g6CrossHelpers.ts 并发改动窗口所致，0:28 该文件被改后已无任何 @sheet 标签、g6.json 无 L2-2 引用，本会话未做修改）；reconcile_G1~G14.md 14 份齐全、意外差异 0。
  - 守卫最终态：g10~g14 五个守卫文件照 g9 结构（roster/roundtrip/no-bindings 3 本地用例 + CFG/PIN 数据表齐备），**未接 `standard_suite`**——接线会立即暴露 16 条预存数据缺陷红（见下），本任务按「只列不改」裁定保持与 g1~g9 相同的 3 用例态，接线 + 数据修复留待 HANDOFF3 步骤 B/C（`tmp_formula_center_rollout/HANDOFF3_G_TAIL_20261217.md`）。隔离库实测：g9~g14 六文件 18 passed / 0 failed。
  - 验证（隔离库 nonexistent_iso_db）：`tests/formula_management` 全量（g10~g14 接线态试跑时）2021 passed / 17 failed，其中 16 红全部为接线后暴露的**预存数据缺陷**（本会话按裁定回退为未接线态后不复现）：幽灵条目 cited_symbols 5 条（g10-2 期末余额 calcG10DetailClosingBalance 页面在 useG10Detail、g12-2 公允价值变动、g12-2 套期无效部分、g12-x 凭证异常、g13-2 variance）；NO_COMPUTATION 伪证 7 条（G10-4/5/7/8、G11-5、G12-4/6——页面 import 共享引擎 parseNum 等被判可证伪）；PIN 变异探测 4 条（detailCrossVariance / G11_ACCOUNT_CODE / G12_ACCOUNT_CODE / detailMismatch 在骨架 `definition_block` 按定义文件精确查找下定位失败，骨架未提交改动所致）。另 1 红 `test_wp_formula_atomic_cas_pg` 为隔离库无 PG 的环境红。修复路径见 HANDOFF3 步骤 C（改前端 JSDoc @sheet 归属 / 补条目 / 移出伪证 NO_COMPUTATION 后重跑 gen --write）；g1 接线同型 17 红见 `_b3_g1_run.txt`。接线工具 `_wire_suite_g1014.py` 保留备用。`tests/formula_hub -k "g or registry or config"` 1447 passed / 57 failed + 5 errors，失败全为 D1 域并发未提交产物与环境红（consistency_gate / draft_refresh / formula_execute_budget / report_* / attachment_lineage 等），零 G10~G14 条目；`-k "rollout or registry or subjects"` 75 passed 全绿。

- [x] 4. 批 4：H1~H10
  - 备注（2026-12-17，工作区未提交）：H1~H10 第一档收口完成。产物：`formula_meta/h{1..10}.json`（H1 100 / H2 41 / H3 32 / H4 38 / H5 30 / H6 40 / H7 25 / H8 84 / H9 47 / H10 31 条，gen --check 全一致 exit 0）、`h{1..10}_formula_instance.py`（resolve_h{c}_sheet_code）、`h{1..10}_value_bindings.py`（10 个；H1 BINDINGS 3 条=共享库现扫 15 键，H2~H10 现扫 0 键 ⇒ BINDINGS=() 宁缺勿造、全 REALTIME）、`composables/h{1..10}FormulaSheets.ts` + 宿主 JSDoc 标签、`formula_subjects.SUBJECTS` 追加 H1~H10（无 shared_sheets，附注用 h{c}-note.* 各挂各表）。
  - 守卫：`test_h{1..10}_surfaced_catalog_parity.py` 各 3 用例态（roster/roundtrip/no-bindings，不接 standard_suite——与 G 系同裁定，接 suite 会暴露大批预存数据缺陷红另议）；H1 _HOST_ONLY_KEYS 剔 8 键（H1/H1A/H1-9~11/16~18）、H2~H10 同类剔无元数据覆盖的分发键；NO_COMPUTATION 就地空表（registry 无 H{c}_NO_COMPUTATION，待接 standard_suite 时再逐科目补登）。
  - 验证（隔离库 nonexistent_iso_db）：H1~H10 parity 30 passed；registry + H parity 合跑 48 passed；rollout 相关守卫（test_rollout_value_bindings / instance_catalog_switch / value_source_labels_chinese / formula_value_bindings_properties / formula_values_properties）61 passed 均不点名 H；`gen_formula_meta.py --check` exit 0。reconcile_H{1..10}.md 全部「意外差异：0」（前序会话 01:32 重生成）。**未提交**（工作区混并发 D1/D3/D4/D5 会话改动，提交时只挑 H 系文件 + formula_subjects H 段）。
  - 遗留（与 G 系同）：接 standard_suite + 修幽灵条目/NO_COMPUTATION 伪证/PIN 定位（见 HANDOFF3 步骤 B/C 的同型问题）；`wp_surfaced_h.py` 旧静态目录退役；真库 + 浏览器实测（任务 9 汇总）。

- [x] 5. 批 5：I1~I6、J1~J3
  - 备注（2026-12-17，工作区未提交）：I1~I6、J1~J3 第一档收口。产物：`formula_meta/i{1..6}.json`+`j{1..3}.json`（I1 59 / I2 41 / I3 33 / I4 23 / I5 16 / I6 22 / J1 42 / J2 13 / J3 0 条，gen --check 全一致 exit 0）、`i/j{c}_formula_instance.py`（resolve，宿主 currentSheet 逐行移植）、`i/j{c}_value_bindings.py`（9 个；共享库现扫 0 键 ⇒ BINDINGS=()、全 REALTIME，理由平实中文）、`composables/i/j{c}FormulaSheets.ts`、`formula_subjects.SUBJECTS` 追加 I1~J3（无 shared_sheets）。
  - 🔴 design 说的「J 无宿主」不成立：J 宿主在子目录 `workpaper/j1/GtJ1EmployeeCompensation.vue` / `j2/GtJ2DefinedBenefitPlan.vue` / `j3/GtJ3ShareBasedPayment.vue`（根目录 glob 找不到）；resolve 按宿主逐行移植（J1/J3 有原名透传兜底、J2 用 `^J2-\d+` 锚定）。
  - 守卫：`test_i/j{1..3}_surfaced_catalog_parity.py` 9 个 3 用例态（不接 standard_suite，与 G/H 同裁定）。_HOST_ONLY_KEYS 只剔「不在页签清单」的宿主分发键（I/J 清单含 A 键 ⇒ 与 H 系剔 A 键语义不同）；J2 的 J2-4 宿主有分发键但无元数据覆盖 ⇒ 宿主侧 _HOST_ONLY + 清单侧新增 _ROSTER_ONLY 两侧同剔（未放宽断言）。
  - 验证（隔离库）：registry 18 passed、9 parity 27 passed、rollout 相关守卫 44 passed（只列 D4~D7 不点名 I/J）、gen --check exit 0。J3 0 条目未引发守卫红（不要求 bindings 非空，未造假条目）。**未提交**（工作区混并发会话改动，提交只挑 I/J 系文件 + formula_subjects I/J 段）。
  - 遗留（与 G/H 同）：接 standard_suite + 修幽灵条目/NO_COMPUTATION 伪证；`wp_surfaced_i/j` 旧静态目录退役；真库 + 浏览器实测（任务 9 汇总）。

- [x] 6. 批 6：K1~K13
  - 备注（2026-12-17，工作区未提交）：K1~K13 第一档 + parity 守卫全部落地。
    - 产物：`formula_meta/k{1..13}.json` × 13（K1 103 / K2 21 / K3 29 / K4 18 / K5 27 / K6 32 / K7 18 / K8 58 / K9 45 / K10 24 / K11 24 / K12 16 / K13 22 条，前端 JSDoc 标签生成）、`k{c}_formula_instance.py` × 13（resolve，宿主 currentSheet 逐行移植）、`k{c}_value_bindings.py` × 13（共享库现扫 K 系 13 科全部 0 条 ⇒ BINDINGS=() / CHECK_BINDINGS={}，全部条目登记 REALTIME，理由平实中文）、`composables/k{c}FormulaSheets.ts` × 13（附注两键补引号，与 L1 同格式，否则守卫正则读不到值）、`formula_subjects.SUBJECTS` 追加 K1~K13（J3 后 L1 前）、`config.FORMULA_INSTANCE_SUBJECTS` 追加 K1~K13、对账报告 `tmp_formula_center_rollout/reconcile_K{1..13}.md` × 13、夹具 `value_source_keys/k{c}.txt` × 13（现扫重写，全空）。
    - 守卫：`test_k{c}_surfaced_catalog_parity.py` × 13（3 用例态：页签清单 ↔ 宿主分发键 / 默认页签名 resolve 回环 / 无值来源记录不得登记绑定；不接 standard_suite——G/H/I/J/L/M/N 同裁定）。验证（隔离 DATABASE_URL）：13 parity 39 passed + `test_formula_subjects_registry` 18 passed 合跑 **57 passed / 0 failed**；`formula_hub -k rollout` 44 passed 无新增红。K 不在 `gen_formula_meta.CONFIGS` ⇒ gen --check 跳过。
    - 守卫侧如实记录的剔除键（未放宽断言）：各科宿主 `_HOST_ONLY_KEYS` 剔底稿目录（K{c}）/程序表（K{c}A）/无元数据覆盖的分发键（K2-3 / K3-3 / K5-3 / K6-3 / K7-3 / K9-5 / K10-3 / K12-3 / K13-4；K11 只剔 K11，K4/K8 只剔目录与程序表）。生成器踩坑：宿主定位 glob `GtK1*.vue` 会先命中 GtK10，已按「K{c} 后一位不是数字」排除。
    - 遗留：接 standard_suite 与数据修复另议；K 值来源写入方未建（库里有记录后按写入方口径登记绑定并从 REALTIME 删对应 id，宁缺勿造）；真库刷新 + 浏览器实测归任务 9。

- [x] 7. 批 7：L1~L8、M1~M10、N1~N5
  - 备注（2026-12-17，工作区未提交）：23 科第一档 + parity 守卫全部落地。
    - 产物：`{l,m,n}{c}_formula_instance.py` × 23（页签名解析，逐行移植宿主 currentSheet / SheetRouting 判定）、`{l,m,n}{c}_value_bindings.py` × 23（值来源现扫 0 条 ⇒ BINDINGS=() / CHECK_BINDINGS={}，全部条目登记 REALTIME，理由平实中文）、`formula_meta/{l,m,n}{c}.json` × 23、前端 `{l,m,n}{c}FormulaSheets.ts` × 23、`formula_subjects.SUBJECTS` 登记 23 科、对账报告 `tmp_formula_center_rollout/reconcile_{L,M,N}*.md` × 23。
    - 守卫：`test_{c}_surfaced_catalog_parity.py` × 23（3 用例态：页签清单 ↔ 宿主分发键 / 默认页签名 resolve 回环 / 无值来源记录不得登记绑定；不接 standard_suite——G/H/I/J 同裁定，接线会暴露预存数据缺陷另议）。验证：隔离 DATABASE_URL 下 23 守卫 + `test_formula_subjects_registry` 合跑 **69 passed / 0 failed**（2026-12-17）。
    - 守卫侧发现并如实记录的预存缺口（未修，另议）：①M3 清单有「附注国企」键但宿主无 disclosure-soe 分支、m3.json 也无该表条目（两侧同剔 `_ROSTER_ONLY`）②M10 宿主 soe 分支认「国企」简称（`_NON_ROUNDTRIP_KEYS` 特例）③M6 宿主有 skip-q6a 跳过键（无公式，剔除）④L4/L5/L7/L8 等宿主有分发但元数据未覆盖的检查表键（`_HOST_ONLY_KEYS` 剔除，与 H1 先例同款）。
    - 遗留：接 standard_suite 与上述数据修复另议；L/M/N 值来源写入方未建（库里有记录后按写入方口径登记绑定并从 REALTIME 删对应 id，宁缺勿造）。

- [x] 8. 批 8：D2 / D3 第二档 ROI 评估（R8），只做收益明确项
  - 备注（2026-12-16，工作区未提交）：ROI 表 `tmp_formula_center_rollout/ROI_D2D3.md`（候选项/收益/改动量/风险/裁定 + 实施结果）。
    - **D3 零实施**：第二档候选（带值转正 10→~24/33、账龄↔试算表勾稽 2 条）全部由 `d3-value-coverage-and-crosscheck` spec 承接（该 spec 任务 2/3 已落地未提交），重复实施会撞同一批文件；剩余 REALTIME 12 条属页面派生/录入判定，宁缺勿造留 REALTIME。
    - **D2 实施 2 条金额勾稽**：新建 `d2_extra_checks.py`（`d2.vs_d2_2` 明细合计↔审定合计、`d2.bad_debt_vs_d2_9`，容差 ≤0.01 同前端、三态、warn=False）+ `formula_subjects` D2 check_producer 改接线 + CHECK_BINDINGS 1→3 / REALTIME 47→45；`d2.tb_gap` 行为不变（委托）。守卫 165 passed；`gen_formula_meta --check` exit 0；回归差集本批新增红 0（D1 域 9 条与 warnings PBT 均 HEAD 基线复现，gen_config 红 = 并发 I/J 未跟踪配置）。
    - **REPORT P2 的 5 条收缩为 2 条**（按「勾稽纯函数吃 checklist 快照」的实现路径逐一核实数据链）：`d2-3.ecl-difference` 前端比的是宿主 `eclTestTotal`（恒 0 假一致）剔除；`d2-11.reversal-vs-d2-3` D2-3 侧本期转回无 checklist 聚合键、`d2-4.balance-check` D2-4 行不在 responses ⇒ 剔除并记录。
    - **待拍板**（不实施）：D2-7 覆盖率分母（须打通 linkage→TB，另行立项）/ D2-8 vs D2-10 迁徙率平均口径（业务定）/ 判定型勾稽 / D2 零值确认（已拍板挂合并附注链路）/ D2-2 逐行值来源（需求未证实）。P1 三项现扫已被并发会话做掉或不属本批（质押分母聚合器已产 `pledgeRatio`）。

- [x] 9. 收尾：真库 + 浏览器实测汇总（有测试底稿的科目）、指南第八节清单更新、INDEX / memory 锚点、清理 `tmp_formula_center_rollout/`
  - 备注（2026-12-17，实测收口，未提交）：
    - **真库只读探针**（`_probe_t9.py` → `_probe_t9_result.json`，只 GET + 只读 SQL）：
      - D4~D7 复验（开关开）：带值 25/13/16/9 条，与批 1 实测（10/10/10/9）口径一致偏多——批 1 后 D4/D5/D6 值来源写入方持续在落新键（共享库现扫 D4 56 / D5 32 / D6 49 / D7 71 键），非回归
      - K1（【测试】安徽）103 条全 REALTIME 徽标、L1 30 条全 REALTIME 徽标，0 带值 0 error——无写入方科目「显示页面实时计算」符合设计
      - 🔴 **发现开关缺陷**：`backend/app/core/config.py` 的 `FORMULA_INSTANCE_SUBJECTS` 默认串只含 D1~D7 + K/L/M/N（批 1/6/7 加入），**漏批 2 的 E1/F1~F5、批 3 的 G1~G14、批 4 的 H1~H10、批 5 的 I1~I6/J1~J3 共 32 科** ⇒ `instance_on()` False ⇒ 这些科目公式中心走「元数据原样」分支：不读实例、不过滤页签、0 值 0 hint（实测 H1 100 条 / E1 56 条 / F1 57 条全部无值无徽标，K1/L1 在列表里则全带 REALTIME 说明，行为差异与开关完全吻合）。绑定链路本身已本地复现正常（`build_entries` 喂 H1 15 键即出 `value_summary.count=3`，99 条带 REALTIME hint）；修法 = 把 32 科补进默认串（一行配置），**本会话按指令未改**，随收尾提交批处理
      - ✅ **开关缺陷已修（2026-12-17）**：32 科已按批顺序补进 `FORMULA_INSTANCE_SUBJECTS` 默认串（默认串共 82 科，config.py 一行 + 注释）；本地链路探针 `_probe_t9_fix.py`（共享库只读取值键喂 `build_entries`，不走 9980 旧默认值服务）复测通过：H1 15 键 → 1 条带值（h1-1.adjudication-from-detail）+ 99 条 REALTIME hint、E1 3 键 → 3 条带值、F1 3478 键 → 7 条带值，三科 `instance_on()` 均 True；守卫 109 + 63 passed（rollout / instance_catalog_switch / registry / switch fallback / formula_hub -k switch）
    - **浏览器实测**（`fc_e2e_t9.mjs` 无头脚本，`shots/t9/`）：H1（重药安徽，15 值键）对话框打开 100 行 / 审定表 18 行、K1（【测试】安徽）103 行 / 审定表 31 行全 REALTIME 徽标；console 0 error / page 0 error / 失败请求 0。H1 带值 0 条属开关缺陷预期（见上），开关已修（2026-12-17，见上「已修」行 + 指南 §8.3），浏览器复测待服务重启后随收尾批做
    - 中位耗时：D4~D7 复验同批 1 量级；K1 78.6 ms / L1 64.8 ms（无值科目更快，正常）
    - **文档更新**：指南第八节重构为 8.1 接入状态总表（88 码分 8 批 + 守卫态 + 值来源现扫）+ 8.2 原静态目录对照（历史存档）+ 8.3 开关缺陷记录；INDEX 状态行 8/15 → 15/15（批 1~9 完成、待用户确认提交推送）；memory 锚点行原地更新（文件 177 行 ≤300）
    - **未提交状态说明**：批 1/批 2 已随历史版本推送（cd422f34c / 25625adb1 系）；批 3~5 主体已随 32af835bd 系入库（G/H/I/J 模块 + formula_subjects 登记，11:23~11:30）；批 5 I/J 值绑定与守卫、批 6 K、批 7 L/M/N 仍在工作区未提交（混并发会话脏文件，提交须按批挑 hunk）
    - **遗留（交收尾提交批 / 另议）**：①修 `FORMULA_INSTANCE_SUBJECTS` 漏 32 科 + H1 开关修复后复测带值 ②G/H/I/J/K/L/M/N 接 standard_suite + 预存数据缺陷修复（幽灵条目 / NO_COMPUTATION 伪证 / PIN 定位，HANDOFF3 步骤 B/C）③K~N / G / I / J 值来源写入方未建（共享库 0 键，宁缺勿造全 REALTIME；库里有记录后按写入方口径登记绑定并从 REALTIME 删对应 id）④`wp_surfaced_h/i/j` 旧静态目录退役
    - **清理清单建议**（`tmp_formula_center_rollout/` 1617 文件，🔴 本任务只出建议不删，留待用户拍板）：
      - **可删**（一次性过程产物，约 1600+）：`_*` 前缀全部探针/中间输出（`_b*` 421 个批次备份输出、`_f*` 139、`_mig_*` 67、`_orch_*` 81、`_probe*` / `_k_probe*` 88、`_gen_G*` 等，含本任务 `_probe_t9*` / `_e2e_t9*` / `_mem_*`）；`gaps_*.txt` 59（扫漏快照，已消费完）；`catalog_*.json` 79（旧目录快照，对账已归档结论）；`pins_*.txt` 76（PIN 建议中间稿，结论已进守卫）；`manual_*.md` 79（逐条人工清单，结论已进 reconcile）；`backup_batch1` / `backup_batch2_F1` / `backup_f3` / `backup_F4` / `f2_orig` / `mut_backup` 备份目录（变异/迁移备份，源文件已还原且已入库）；`__pycache__` / `_hypo_bak`
      - **必须留**（审计轨迹与复用工具）：`reconcile_*.md` 70（各批对账报告，唯一差异记录）；`plan_*.md` 160 中的方案裁定类（可按批抽读）；`PLAYBOOK.md` / `HANDOFF_20261216.md` / `HANDOFF2_20261216.md` / `HANDOFF3_G_TAIL_20261217.md` / `ROI_D2D3.md`；工具脚本 `rollout_common.py` / `probe_formulas.py` / `fc_e2e.mjs` / `fc_e2e_t9.mjs` / `migrate_tags.py` / `reconcile.py` / `propose_pins.py` / `provenance_keys.py` / `scan_gaps.py` / `dead_tags.py` / `diff_junit.py`（后续批接 standard_suite 还要用）；`shots/` 浏览器证据截图；`_probe_t9_result.json`（开关缺陷证据）

# L 循环公式管理第二档收口 — 任务

> 波次制：1 盘点钉口径 → 2 值来源 → 3 勾稽 → 4 门禁 → 5 守卫/生成器 → 6 验证提交。
> 🔴 每波次动手前查相关混合文件 mtime（F/H/I 并发会话可能在写）；每任务完成即回写勾选。

## 波次 1：盘点与口径钉死（纯只读，产出 CHECKS_FINAL.md / KEYS_FINAL.md）

- [x] 1.1 **键终裁**：真库逐键核实 `L{c}-1-tb-amount`（7 科）remark 数值形态；核实 `L7-1-tb-amount`（预期：无 `L7.tb_amount` 推送规则 ⇒ 历史存量不登记）；`L6-L6-1-total-audited` **裁决已坐实（2026-12-18 复盘 grep）**：双前缀键 = 现行规则 `L6.tb_amount` 的正式 target ⇒ **原样登记值来源**，本项只需复核 prune 前缀不写错；确认 `L{2,3,4,5,8}-adj-1-*` 全为首汽 E2E seed ⇒ 整类跳过。产出 `tmp_l_formula_review/KEYS_FINAL.md`。✅ 2026-12-18：KEYS_FINAL.md 落盘；L4/L5 seed 修正为宜宾测试项目（裁决不变）
- [x] 1.2 **绑定候选逐条筛**：读 `formula_meta/l{c}.json` 全部 156 条的 `formula` 字段，找「TB 核对」语义条目；无同口径条目 ⇒ BINDINGS 保持空、只记值来源（如实预期，不算假绿）。产出候选清单进 KEYS_FINAL.md。✅ 156 条逐筛无「审定 vs TB 核对」语义条目 ⇒ BINDINGS 空、REALTIME 不动
- [x] 1.3 **勾稽口径钉死**：逐条读前端权威算法（L{c}TabAdjudication 审定↔TB 核对、L{c}TabAdjustment 借贷平衡、L1-4 calcCreditDiff、L1-5 calcInterestDiff），钉两侧取数 + 容差 + 三态条件；**复盘补三条科目内勾稽候选（比 tb_diff 更可能当场出结果，逐条裁决）**：`l2-1.recon-rows`（useL2Adjudication.ts 财报核对区：合计=应付利息审定+应付股利+其他手填，差异=合计−报表数）/ `l4-8.book-recon-vs-subsequent`（useL4BookRecon.ts）/ `l5-1.recon-total`（L5TabAdjudication.vue）；旧 VR-L1-01/L3-01「期末=期初+新增−偿还」确认前端无同型 ⇒ 旧 VR 保留不退役。产出 `tmp_l_formula_review/CHECKS_FINAL.md`（波次 3 唯一口径来源）。✅ CHECKS_FINAL.md 落盘：A1~A7 建、B 表不建、C 实施核对清单 5 项
- [x] 1.4 科目码核对：`wp_account_mapping.json` L1~L8 account_codes 与 `l_cycle_specs` 兜底码逐科比对一致（2001/2231/2501/2502/2701/2711/[]/6603）；L8 发生额口径确认。✅ 八科逐一对账一致（KEYS_FINAL 1.4 表）

## 波次 2：值来源记录器（R1）

- [x] 2.1 建 `checklist_l_sources.py`（照 `checklist_i_sources.py`：标量透传、read_number 判定、脏数据不记）+ `l_cycle_registry.py`（L_CYCLE_MODULES + records_for/prune_items_for）。✅ 已落盘，未跟踪
- [x] 2.2 建 `linkage_l.py`（挂 refresh `_link_step` + `on_workpaper_saved`，两挂点 fail-open，照 `linkage_i.py`）；`checklist_value_sources.py` records()/prune_prefixes 加 L 分支（混合文件挑 hunk；加完行数超 800 报用户）。✅ 三挂点均已接线（refresh.py L142 / table_linkage.py L486 / checklist_value_sources L709+L764）
- [x] 2.3 `value_source_field_names.py` 补新键中文名（先 grep 同键防重复覆盖）+ `test_value_source_labels_chinese` CHECKLIST_CODES 扩 L 系 + 夹具补数据。✅ 7 键中文名落盘、CHECKLIST_CODES 含 L1~L8、L7 豁免注释在（当前该文件 2 红全为并发 H 会话 H2 夹具产物，非 L 域，归属 H 会话收口）
- [x] 2.4 若 1.2 有绑定候选：`l{c}_value_bindings.BINDINGS` 登记 + REALTIME 删对应 id；夹具 `value_source_keys/l{c}.txt` 真库现扫刷新。✅ 1.2 终裁无绑定候选 ⇒ 本项按裁决不适用（BINDINGS 保持空）
- [x] 2.5 新守卫 `test_checklist_l_sources.py`（照 I 版 11 例：数值记/空不记/JSON 不记/prune 前缀/registry 分派）+ 变异打红。✅ 11 例全绿（含 3 个变异：错键/L6 单前缀改写/删科）
- [x] 2.6 真库演练：回滚事务内跑记录器，核验 written 数与 remark 一致、rollback 零痕迹；**显式断言 `L6-L6-1-total-audited` 记录条数与 prune 前缀**（该键双前缀，prune 前缀想当然写 `L6-L6-1-tb-amount` 会打空）。✅ 本会话补做（`tmp_l_formula_review/drill_26.py`）：真库 41 锚点行 → written=40 与 remark 数值形态逐 wp 一致（L7 不产）、L6 双前缀键 3 条产出且 prune 前缀精确等于 `L6-L6-1-total-audited`、rollback 后 provenance 计数 0→0 零痕迹

## 波次 3：勾稽伴生（R2）

- [x] 3.1 建 `l_extra_checks.py`（CHECKS_FINAL.md 逐条实现；三态不产出；warn=False）。
- [x] 3.2 `formula_subjects.SUBJECTS["L{c}"].check_producer` 八科接线（挑 hunk）+ `l{c}_value_bindings.CHECK_BINDINGS` + REALTIME 删转正 id。
- [x] 3.3 守卫 `test_l_extra_checks.py`（每科正反例 + 三态 + 容差边界；浮点边界用 0.01 非 0.005，D4 教训）。✅ 27 例全绿（三态/容差边界/键族三形态/L1 缺键vs零值/L6L7 一条不匹配不产出/L8 降级链/16 条绑定映射钉死）；🔴 与 I 版差异：不断言全登记（l4/l5/l8 balance_check 无 id 有意不登记）。
- [x] 3.4 变异反证：改容差/方向/锚点打红，`-p no:cacheprovider`，还原后 grep mutated。✅ 2026-12-18 续接会话重跑（上一轮 mutation_results.txt 全 error 系源文件被变异脚本写坏成乱码所致、非真变异结果；已用 Kiro History 10:29 干净快照恢复源文件，27 passed 与 guard_run1 一致）：4/4 killed（容差0.1→3f / <=改<→1f / L5双改单→1f / L6空当0→2f），restore=True，防假绿判据=排除收集错误；证据 `tmp_l_formula_review/MUT_RUN2_RESULTS.txt`

## 波次 4：门禁（R3，波次最后，查 `_impl.py` mtime 错峰）

- [x] 4.1 前置确认：`_impl.py` / `_branches.py` / `_gate.py` 无并发会话在写（mtime 数分钟内变动 = 等）；**并 `git log -1` 确认 F/H/I 门禁波次均已推送**（2026-12-18 08:09 现扫：F 已推 a39d1143e、H 波次 5 在跑 ⇒ 错峰判据以「已推送」为准，不等固定名单）。`_impl.py` 预算按现 1881 行重算（三件套立项时写 1874）。
- [x] 4.2 建 `_l_checks.py`（load_l_gate_inputs + build_l_check + SUBJECT_NAMES + L_BLOCKING_CHECK_IDS 初版=各科 tb_diff）+ `_l_gate_mixin.py`；`_gate.py` 组合类挂 Mixin（挑 hunk）。
- [x] 4.3 `_impl.py` 加 `@_guarded("l_cycle_hub_checks")` 薄方法 + `run_all_checks` 挂一行（挑 hunk；净增记 design）；旧 `check_l_cycle_triangle_reconciliation` 不退役，只加函数头注释。
- [x] 4.4 `_branches.py` 加 `l_cycle_hub_checks.{l1..l8}.nodata` + `.exception`（挑 hunk）。
- [x] 4.5 仪表盘单测：「L1 短期借款勾稽:…」→ "L"（不改生产代码）；**升级为三元断言**：`_branches.py` 的 `l_cycle_hub_checks.*` 分支 ID 集合 == `_l_checks.SUBJECT_NAMES` 键集（防「加了检查忘加分支」静默，D1 实施期教训）。
- [x] 4.6 真库演练校准 blocking 白名单（【测试】安徽，回滚事务内写后核验，D1 教训）。✅ 2026-12-18 实施记录：①blocking 白名单初版**空集**（L 无 tb_diff），守卫 test_blocking_whitelist_is_empty_by_design 显式钉住「空集是有意初版」防永红静默；②三件套内 |新文件 `_l_checks.py`/`_l_gate_mixin.py`（JkChecksMixin 同型）+ `_gate.py` 挂 LCycleChecksMixin + `_impl.py` 薄方法+八科出口（两行紧凑形态）+ run_all 挂一行 + 旧三角勾稽函数头注释；③热力图 _CYCLE_CHECK_MAP['L'] 补 check_l_cycle_hub_checks（旧方法并存）；④test_consistency_gate_branches 计数 20→21；⑤行数门：_impl 2041→2219 （白名单同步上调，内含 jk 会话未提交块 ~+25 行，jk 收口时回调）；🔴 收口重建记录（12-19）：drill_46 证据核验通过（三项目 failed=0、白名单维持空集不回填），但波次 4 四处 L 接线块曾被并发会话 23:54 覆盖从工作区挤掉（jk HANDOFF 预告过；jk 的 run_all 挂载行同被挤掉、随本批一并恢复、归属 jk 收口），经 L 会话自存快照 _append_impl.py 恢复（mixin 借三成员含 SUFFIXES），门禁选集 21 passed / 3 skipped / 新增红 0，冒烟 rebuild_smoke.txt 0 AttributeError（8 条 CheckItem + branch_id 集合精确 + run_all 属性借用断言），变异 1/1 打红（l1.nodata 改名 2 例红、还原后复绿），_impl 终值 2419 行白名单已登记（2325→2419 净增 +94）。

## 波次 5：守卫与生成器补债（R4）

③**真库演练已做（2026-12-18 15:10，drill_46.py 只读）**：三项目（【测试】安徽 64a7549f / 宜宾临港店 c8621493 / 和平物流 b39809ed）跑 check_l_cycle_hub_checks 全通过——not_applicable（和平 L7 无底稿）/ not_executed（未编制、空产出）出口真实触达、0 error、failed n=0；**校准结论 = 白名单维持空集**（当前数据形态下任何成员都恒 0，无意义），待 6.2 真实刷新 L 底稿带值后复校（届时若 adjudication_vs_detail/balance_check 真报金额差异再入 blocking）。证据 tmp_l_formula_review/drill_46_result.txt。
- [x] 5.1 `subject_guard_registry` 补 `L{1..8}_NO_COMPUTATION`（挑 hunk）。
- [x] 5.2 八科 parity 守卫接 `standard_suite`：L6/L7/L5 → L4/L8 → L2/L3 → L1；接线暴露的预存缺陷逐条修或如实标注。✅ 2026-12-18 实施：①骨架 meta_parity_skeleton 加 `alias_imports`（L 系页面 @/ 别名 import，原 _IMPORT_RE 只认相对路径 ⇒ 判据1 假红 48 例根因）+ `cited_exempt`（跨表数据链条目豁免，照 skip_ids 先例）+ symbol=None 健壮性（取数类条目无 @symbol，L2-2 整批）；②八科接 standard_suite，FORMULA_PIN 初版空 + pin_min=0.0 显式登记（I 会话卡点同型：L 系候选须逐条人工钉片段，后续批回 1.00，不破铁律）；③接线暴露的预存缺陷修了 14 条 @source 开发措辞（saveAndWriteback/creditVsDetail/adjudicationVsDetail/estimatedVsBooked 等）+ l1-4.credit-vs-detail @sheet 补真实消费页 L1-1（order 30→35 防表内重复）；④l5 三条跨表勾稽 + l3-1.subtotal/l4-8.book-recon-vs-subsequent 共五条 cited_exempt（16:30 验证 _verify_l134b.txt：L1 全文件 75p 只剩 8 pin_covers + L1A 证伪两红——pin 诊断线索见 HANDOFF4 更新节）；原 ④l5 三条跨表勾稽（adjudication-vs-detail/unrecognized-vs-amortization/publish-amortization-calculated）走 cited_exempt 如实登记（实现于 useL5CrossSheet、写 checklist_responses 由 L8-4 利息汇聚跨表消费，无单页签挂点——数据链形态非缺陷）；⑤现跑 413p/13f（余 8 条 pin_covers + 1 条 L1A no_computation 证伪 + 4 条 cited 见 tasks 5.2b），新增红 0 归 PIN 缺口与预存项。
- [x] 5.3 `gen_formula_meta.CONFIGS` 补 L1~L8 + `--check` 基线绿（与 H/I 会话错峰/挑 hunk）。✅ 八科 GenConfig 落盘（scan_globs 照 GEN_GLOBS_PROBE 现扫：L1/L3 另有 src/composables 一份）；`--check` 全科跑：**L1~L8 全部一致**（30/24/27/21/14/9/8/23 条）；🔴 预存 K1 drift（k1-12 八条幽灵：97a018902 生成时源标签已不在 useK1VoucherCheck，json 未同步重生成）**归 jk 会话收口**（其正改 k1_value_bindings），非本批引入。
- [x] 5.4 棘轮 L 系子集（动手前查 H/I 是否已落地共用三元棘轮）。✅ 棘轮守卫已有 test_{g,h,i,mn}_subjects_all_covered 先例（共用三元断言机制），照式补 test_l_subjects_all_covered（meta 文件 ↔ SUBJECTS ↔ FORMULA_INSTANCE_SUBJECTS 三集合包含断言）。

## 波次 6：验证与提交（R5）

- [x] 6.1 回归差集：formula_hub + formula_management 全量对 HEAD 基线 worktree，新增红才修，并发产物红记归属。✅ 2026-12-19：工作区 9325p/126f/0e/438s，基线 6671p/48f/12 收集错误/369s（基线 g/h parity 12 文件在 HEAD 引用骨架新参数而 HEAD 骨架没有=HEAD 自身提交不同步历史遗留，`--continue-on-collection-errors` 绕过跑完）；新增红 114 条归因=[(a) L 域真缺陷 0 条 (b) 5.2 已知 9 条 0 条——HANDOFF4 中间态残红已被后续钉针批次修复，工作区 l1~l8 现 pin_min=1.0+FORMULA_PIN 逐条钉片段，L 选集复跑 430p/8s+pin/no_computation 157p/14s 全绿 (c) 并发会话域 114 条：mn parity 半程红 100（m1~m10/n1~n5 cited+roster+every_sheet，归 mn 会话波次 5.2/5.3 未完）+test_mn_configs_registered_and_check_clean 1（mn GenConfig 未补）+labels_chinese_properties 3（labels 会话半程），记归属不修]；消失红 48 条=[12 收集错误归零（工作区骨架 M 版兼容化）+36 用例：gen no_subject 全科红 1 条=本批 5.3 正向修复（CONFIGS 补 L1~L8），其余 35 条（realtime_reasons 21/i_gate_branches 9/其他 5）归并发正向修复]；两侧共红 12 条（D1 域 10+labels::ascii 1+presets::i1 1）=预存环境红非本批引入；行数门 _impl.py 2419 已登记 0 红；修复动作=[无须修——新增红 0 条属 (a)/(b)]；证据 reg_ws_full.txt/reg_wt_full.txt/reg_diff.txt（人工归因结论附文末）/reg_ws_lsel.txt/reg_ws_pin.txt
- [x] 6.2 真库实测：【测试】安徽统一刷新后现扫 L 系值键 + `detail.checks` 勾稽产出（note_direct entry_checks 接线自证）。✅ 2026-12-19：统一刷新（POST /formula-hub/refresh，steps=[link_workpapers,push_formulas]，依赖 recalc_tb 自动补齐）job bfc4b848 终态 **succeeded**；值键刷新前 7 条（L1~L5/L8 各 1 tb-amount + L6 特例键 total-audited，无 L7=预期）→ 刷新后仍 7 条逐条同值同 updated_at（digest 未变 unchanged=454 幂等 ✓，≥ 刷新前）；push run 5ea4823f（17:47:04Z，succeeded）detail.checks 总 88 条其中 **L 系 17 条全产出**（ok=true 12 / ok=false 5 / exception=0）——链路零 exception 自证成立；刷新真实联动证据 = l3.adjudication_vs_detail 由刷新前 ok=false diff=-1,500,000 转刷新后 ok=true diff=0（link 步更新 L3-1 审定聚合 5,000,000→6,500,000）；ok=false 5 条（l1.adjudication_vs_detail/l1.balance_check/l4.book_recon/l6.adjudication_vs_detail/l6.balance_check）均测试项目种子数据真实勾稽差异非链路缺陷；另刷新前 run 5f4c20e7（12-18 11:33Z）已含同 17 条 L checks = 接线在运行后端先行自证。查询口径注记：formula_value_provenance 无 wp_id 列，值键='wp:{wp_id}:{键}:_aggregate:value'（科目段=split_part 第 3 段）；formula_push_run 时间列 started_at/finished_at；刷新响应 job 字段为顶层 job_id。零持久纪律：仅业务刷新写（仅该项目 2025 年度联动）+ 只读 SQL。证据 verify_db.txt（含 17 条明细）。
- [x] 6.3 浏览器实测：无头脚本只读打开【测试】安徽 L1 公式中心（带值/勾稽显示 + 0 console error），证据 `tmp_l_formula_review/EVIDENCE.md`。✅ 2026-12-19：独立无头 Chromium（playwright 1.60，不占共享 MCP 浏览器，全程只读不点刷新/推送/保存）6/6 PASS——公式中心（.gt-fm-dialog）打开后全册视图勾稽 4 条与 6.2 库内 detail.checks 逐条一致（审定表↔明细「差异 100.00」/借贷平衡「差异 50,000.00」/征信「一致」/利息「一致」，「截至 2026-12-19 01:47」时间戳与刷新 push run 5ea4823f 时刻同源）；L1-1 页签 12 条公式渲染正常；数据链路 Tab 值来源面板亮 5 项含 L1-1-tb-amount=236,912,472.13（推送规则 L1.tb_amount）+ 附注推送 3 条（期末 236,912,472.13 / 期初 202,767,406.65）；console error=0（首轮 1 条 editing-locks 409=并发会话短暂持锁的环境状态、TTL 自愈后消失，非公式中心缺陷）、pageerror=0、warning 24 条全归 WorkpaperEditor 页面壳 Transition 警告与 ElPlus 内部警告（均与本批无关）。判定通过无缺陷；脚本 browser_e2e.mjs、结果 E2E_RESULT_63.json、截图 e2e_shots_63/（02 全册 /03 L1-1 /04 数据链路）。
- [x] 6.4 真实项目只读核查（重药安徽 0ec33ac9，已授权只读）：L 系值键与勾稽现状记录。✅ 2026-12-19：全程只读 SELECT——①项目确认 0ec33ac9-3de5-4e65-b3bf-f9dccd7b2a49 / 2025 年度 ②L 系值键 **0 条**（formula_value_provenance 全科目段现扫无任何 L 开头段；该项目值来源只覆盖 D/E/F/H/I+note-sync）③L 勾稽 **0 条**（全历史 205 个 formula_push_run 逐个解析 lower(check_id) LIKE 'l%' 均为 0；最近 succeeded run b9ac2f68 2026-12-16 14:10Z detail checks=10 条全部 D1/D2/D4，数组 wp 58/items 534/forced 0/blocked_writes 0）④L 底稿结构完整：L1~L5、L8 存在未删（含各自子表），L6/L7 整科软删除（符合预期，6.2【测试】安徽 L7 同为 0 键）。结论=属预期（真实项目未授权统一刷新，写入方链路已由 6.2 在【测试】安徽自证），无阻塞项。证据 tmp_l_formula_review/REAL_PROJECT_READCHECK.md。
- [x] 6.5 提交：只挑本批文件（逐文件 diff 核对只含本批 hunk；`git diff --cached --numstat` 数一遍防 PowerShell 循环 add 漏文件，2026-12-17 教训）✅ 2026-12-19：commit 71f3e2904（66 文件 staged；stage_wt 选集 238p/4f[HEAD 预存已归因 jk+labels 域]/6s；ascii+计数两条 L 域修复后转绿）；FIELD_NAMES 7 键中文名随批补登（2.3 曾被并发覆盖丢失）；INDEX 统计行与推送归 6.6。证据 COMMIT_REPORT.md/stage_wt_sel2.txt/commit_log_stat.txt
- [x] 6.6 推送：push_version 打版本（`$env:PYTHONIOENCODING='utf-8'` 先行）；主工作区脏时经分离头 worktree 推。✅ 2026-12-19：chore `7ec11bfa8`（INDEX 活跃表 l-cycle 行 0/31→✅ 31/31 + 统计行 Active 15→16 对齐入库口径；CATALOG 重生成 7 行 f/g/h/i/m-n 进度刷新；INDEX 守卫 23p / CATALOG 4p 绿）→ 分离头 worktree push_version 推送 **v1.0.602**（b86ee06ec..7ec11bfa8 → origin/dev1.0 + 附注标签，含主要变动 2 条 + 自 v1.0.601 起 3 提交清单；pre-push 版本标签/INDEX 归档路径校验全过）。证据 PUSH_LOG.md
- [x] 6.7 收尾：INDEX.md 活跃表登记核对 + memory.md 锚点更新 + 探针 tmp 清理（meta_scan.py 删，FINDINGS/KEYS_FINAL/CHECKS_FINAL/EVIDENCE 留）。✅ 2026-12-19：memory L 行 🟡→🟢 收口态（31/31、v1.0.602/603、两处并发覆盖挤掉教训入档）；6.5 勾选补登；stage_wt worktree 清理；探针删除 331 个留 47 个（清单在 COMMIT_PROGRESS）

## 验收记录

（实施时聚合摘要，不逐条展开）

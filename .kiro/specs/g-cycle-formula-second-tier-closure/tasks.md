# 任务：G 循环公式管理第二档收口

> 波次与依赖见 design.md §6。每个任务完成后在行尾标 `[x]` 并写一行验证证据（测试数 / exit code / 文件路径）。
> 🔴 混合文件（formula_subjects.py / checklist_value_sources.py / meta_parity_skeleton.py）按 design §7 挑 hunk；动手前查并发会话。

## 波次 1：守卫债务清偿（R0）

- [ ] 1.1 清理 `test_g1_surfaced_catalog_parity.py` 重复的 `test_roster_matches_host_dispatch_keys`（117/147 行两份，保留一份），跑 `python -m pytest backend/tests/formula_management/test_g1_surfaced_catalog_parity.py` 确认 3 passed
- [ ] 1.2 G1 接线试点：插入 `globals().update(standard_suite(SuiteData(...)))`（照 D5/D6 已接样板），跑守卫收集接线后暴露的全部红（预期 ~17 条，参照 `tmp_formula_center_rollout/_b3_g1_run.txt`）
- [ ] 1.3 修 G1 幽灵条目：逐条核实真实执行页面（G1-12 三条→G1-11/G1-2、g1-3 applyAdjustmentWriteback→useG1Adjudication、G1 附注 symbol），改 `g1FormulaSheets.ts`/宿主 JSDoc @sheet → `python backend/scripts/gen/gen_formula_meta.py --subject G1 --write` 重生成 → 红转绿
- [ ] 1.4 修 G1 NO_COMPUTATION 伪证 5 张（G1-4 型共享计算移出 / G1-11 补条目 calcCountDiff / G1-7/9/14 纯 parseNum 补 shared_modules 归属或改写理由）；G1 PIN 如有定位失败按现骨架重钉（钉前核对代码里真有该片段）
- [ ] 1.5 G1 全绿后批量接 g2~g9（每科接线→修红→全绿），NO_COMPUTATION 伪证按 HANDOFF3 清单处置（G2 3 / G4 3 / G5 6 / G6 10 / G8 2 / G9 2；漏条目 G8-6/G9-3 借贷平衡补条目、G9-6 补条目）
- [ ] 1.6 接 g10~g14（PIN 定位失败 3 条 G11_ACCOUNT_CODE/G12_ACCOUNT_CODE/detailCrossVariance 按现骨架重钉）
- [ ] 1.7 全部 14 科接线态全绿 + 双变异抽查（每科至少 1 条变异打红）；`python -m pytest backend/tests/formula_management -k "g1 or g2 or ... or g14" surfaced` 记录通过数

## 波次 2：生成器补债（R1）

- [ ] 2.1 `gen_formula_meta.py` CONFIGS 追加 G1~G14（逐科核对页签标签表文件/变量名/scan_globs/合法 @expand；🔴 追加段落 if __name__ 之前）；`--check` 逐科过、最终 exit 0
- [ ] 2.2 棘轮核对：确认 `formula_meta/g*.json` 键集 ↔ `SUBJECTS` 键集 ↔ `FORMULA_INSTANCE_SUBJECTS` 一致性守卫已覆盖 G（H spec R4.4 全局版入库则只核对；未入库则在本 spec 建 G 系子集守卫并记录）
- [ ] 2.3 source 残留模块名清理：扫 g*.json 的 source 字段含 `use[A-Z]` 标识符的条目，改前端 JSDoc @source（函数名挪结尾括号组）→ `--write` 重生成 → `realtime_reason_problems`/骨架判据绿

## 波次 3：值来源登记（R2）

- [ ] 3.1 盘点：逐科列「前端持久化 `*-rows` 条目 ↔ 元数据 id ↔ 前端权威式 ↔ 可复算性 A/B 类」对账表，落 `tmp_g_value_coverage/ROI_TABLE.md`；**停下请用户确认范围**（D3 检查点先例）
- [ ] 3.2 审定表键写入方（首批，照 `balance_adj_extract.AUDITED_SOURCES` 已声明口径）：新建伴生 `checklist_g_details.py`（接口照 D6 伴生 records/prune_items），G2/G3/G4/G5/G9/G10 六科审定数（结论列 `G{c}-1-adjudicated-amount` 或前端发布键）按前端权威口径落 `formula_value_provenance` wp 域；`checklist_value_sources.py` 加 G 分支入口 + prune 清单（≤30 行）；写入挂钩接统一刷新链路（save_and_prune 或 linkage，按现扫描描入口定）。🔴 G1/G6/G8 审定表键 `Unavailable`（科目码错配/回写覆盖，design §8.1~8.3）⇒ 不登记、保留 REALTIME，盘点表记录缺陷供用户拍板是否另修前端
- [ ] 3.3 `g{c}_value_bindings.BINDINGS` 登记同口径绑定 + REALTIME 删对应 id（首批科目）；新字段中文名进 `value_source_field_names`（🔴 先 grep 同键防 D4 重复键教训）；labels_chinese 守卫同步
- [ ] 3.4 明细表键写入方（第二批，按 3.1 对账表结论）：G7 系列 9 张表优先（数据最丰富）
- [ ] 3.5 真库刷新验证：【测试】安徽统一刷新后现扫 G 系新值键（`formula_value_provenance` 按 wp 域 + G 前缀键名过滤），键清单夹具 `value_source_keys/g{c}.txt` 现扫刷新（禁写死）；`test_rollout_value_bindings[G*]` 全绿
- [ ] 3.6 变异反证：每条绑定改键名/改口径必须打红

## 波次 4：结构化勾稽（R3）

- [ ] 4.1 勾稽口径逐条钉死：按 design §4 候选表逐条读前端源码核实两侧取数与容差（🔴 G1 tb_diff 锚点禁用 adjudicated-amount 事件链——科目码 1101/1501 双源冲突恒不写入；G6-1-rows 双写结构核实），产出 `tmp_g_formula_review/CHECK_FACTS.md`（D7_FACTS 同型）
- [ ] 4.2 首批勾稽伴生（候选 `g1_extra_checks.py` / `g4` / `g5` / `g6` / `g13`，按 4.1 裁决取舍）：三态 / warn=False / 金额 round 2 / 容差逐条不抽常量
- [ ] 4.3 `formula_subjects.SUBJECTS["G{c}"]` 登记 check_producer（🔴 挑 hunk）+ `g{c}_value_bindings.CHECK_BINDINGS` 映射 + REALTIME 删转正 id
- [ ] 4.4 守卫：每科 `test_g{c}_extra_checks.py` 照 D5/D6 样板（三态/容差边界/方向/缺数据不产出），变异反证（改容差/改锚点必须打红）
- [ ] 4.5 `realtime_reason_problems` 判据接线到 14 个 G 守卫（前提：骨架判据已由归属会话提交；未提交则登记依赖跳过并记录）

## 波次 5：一致性门禁（R4）

- [ ] 5.1 前置核实：d-cycle 波次 4 会话的 `_d_cycle_checks.py` / `_impl.py` 改动状态（已提交则抄最新样板；在改则等或避开 `_impl.py` 冲突区）
- [ ] 5.2 旧 G 三角勾稽裁决（R4.4）：逐条处置 `_impl.check_g_cycle_triangle_reconciliation` 的 VR-G7-01/G11-01/G1-01/G14-01——新勾稽覆盖的退役（删函数体 + `_cycle_checks.py` mixin 行 + 对应测试，行数下降）；未覆盖口径保留并注释「待 g{c}_extra_checks 承接」；裁决表 `tmp_g_formula_review/GATE_RETIRE_TABLE.md`
- [ ] 5.3 新建 `_g_checks.py` + `_g_gate_mixin.py`：只读 subject_checks 产出；blocking 白名单初版只放产出方已稳定入库的金额勾稽
- [ ] 5.4 `_branches.py` 补 G 分支（每科 4 态）+ `_impl.py` 只加一处调用 + dashboard 归集核对（"G" 前缀映射）
- [ ] 5.5 真库演练校准 blocking 白名单：【测试】安徽回滚事务内走完写后核验，记录 blocking 失败数与判据（D1 教训：判据被 C 类淹没即回退白名单方案）
- [ ] 5.6 守卫 `test_g_gate_branches.py`：分支 4 态 + observe/enforce + 白名单生效性

## 波次 6：验证与收口（R5）

- [ ] 6.1 回归差集：formula_hub + formula_management 选集，HEAD 基线 worktree 对照，新增红 = 0（D1/D5/D7/H 并发产物不计但须列明）
- [ ] 6.2 浏览器实测（无头脚本，遵守多会话占用铁律）：【测试】安徽 G 底稿公式中心对话框——带值条目显示值、勾稽条目显示结果、REALTIME 条目显示中文理由；console 0 error
- [ ] 6.3 真实项目只读核查（已授权）：重药安徽 G 系值键与 responses 现扫，只读不写入，记录结论
- [ ] 6.4 提交推送：只挑本 spec 文件 + 混合文件按 hunk 挑；分离头 worktree 经 `push_version.py` 推送；INDEX 统计行单独 chore 提交
- [ ] 6.5 复盘：完成事项回写 memory 锚点（≤300 行硬约束，细节下沉 dev-history）；临时产物 `tmp_g_formula_review/` `tmp_g_value_coverage/` 保留证据文件、清探针脚本
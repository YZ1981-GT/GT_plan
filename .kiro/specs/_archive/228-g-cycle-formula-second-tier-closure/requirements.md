# 需求：G 循环公式管理第二档收口（g-cycle-formula-second-tier-closure）

> 体检报告（全部现扫实测数字）见 `tmp_g_formula_review/REPORT.md`。
> 用户 2026-12-17：「你分析下平台的公式管理功能，特别是D1的，参照D1你在分析修改下G循环的所有底稿，还有哪些改进建议，生成改进三件套」。

## 背景

G 循环（G1 交易性金融资产 / G2 应收利息 / G3 应收股利 / G4 债权投资 / G5 长期应收款 / G6 其他债权投资 / G7 长期股权投资 / G8 其他权益工具投资 / G9 其他非流动金融资产 / G10 交易性金融负债 / G11 投资收益 / G12 套期 / G13 公允价值变动损益 / G14 减值损失）已随 `formula-center-subject-rollout` 批 3 接入公式中心第一档：280 条元数据、14 个页签解析器、14 个 parity 守卫（3 用例态）、`FORMULA_INSTANCE_SUBJECTS` 开关。

D1 是公式管理最完整的样板：元数据 → 实例清单 → 值来源写入方（`checklist_value_sources` SPECS + 伴生）→ 值绑定 → 后端勾稽（`d1_extra_checks` 20 条）→ 一致性门禁（`_d1_checks` + 金额白名单 blocking）。D 循环 D2~D7 / E1 已把第二档逐科补齐；H 循环已立同构 spec `h-cycle-formula-second-tier-closure`。G 循环第二档全部空白。

## 现状确认（2026-12-17 现扫，非记忆；证据 `tmp_g_formula_review/`）

- **带值覆盖 0/280**：14 个 `g{c}_value_bindings.py` 全部 `BINDINGS=()`、`CHECK_BINDINGS={}`、REALTIME=全部条目（280 条 1:1 对账）；共享库 `formula_value_provenance` wp 域 G 系 **0 键**；14 个键清单夹具 `tests/fixtures/value_source_keys/g*.txt` 全空。
- **勾稽 0 条**：无 `g{c}_extra_checks.py`、`SUBJECTS["G{c}"]` 无 `check_producer`、consistency_gate 无「读公式中心产出」的 G 分支；全仓亦无旧 G 勾稽体系（不同于 D4/H1 有 VR 僵尸需裁决）。🔴 但**体系 A 旧三角勾稽已存在**：`_impl.check_g_cycle_triangle_reconciliation` 挂 4 条 blocking（VR-G7-01 权益法 / VR-G11-01 投资收益汇总 / VR-G1-01 公允价值变动 / VR-G14-01 信用减值汇总，经 `_cycle_checks.py` mixin 暴露），读体系 A `parsed_data` 硬编码键——与新公式中心勾稽的口径重叠裁决是 R4 的必做项（原三件套误记「无 G 分支、无僵尸」，2026-12-17 二次核实纠正）。
- **写入方缺登记不缺数据，且审定表键有一批已知前端缺陷**：前端 persist 落库的 G 系 `*-rows` 条目真实存在（`G6-1-rows` / `G7-2-rows` / `G4-3-rows` / `G5-2-rows` / `G7-4/5/6/8/9/10/12/16/17-rows` / `G1-note-soe-rows` / `G6-disclosure-listed/soe-rows` / `G11-adj-rows` 等，真库有非空 remark 样本），但 `checklist_value_sources` 无 G 分支 ⇒ 公式中心读不到。🔴 2026-12-17 二次核实补充：`formula_push.bindings.balance_adj_extract.AUDITED_SOURCES` **已逐科声明 G1~G10 审定表键口径**（与 H 系同等待遇），其中 G2/G3/G4/G5/G9/G10 六科已有可消费键（`G{c}-1-adjudicated-amount` 结论列 / 前端发布的审定数），G1/G6/G8 三科登记为 `Unavailable` 且注明**真实前端缺陷**——G1：审定表按科目码 1101 发事件而宿主只收 1501（`useG1Adjudication` 引 `g1AdjudicationItems.G1_ACCOUNT_CODE = g1AccountScope.G1_GROSS_FALLBACK_STANDARD = '1101'`，而 `useG1Disclosure` / `useG1Adjustment` 各自硬编码 `'1501'`，同名常量双源不同值 ⇒ `G1-1-adjudicated-amount` 从未写入）；G6：发布 1505 vs 宿主监听 1503 同款错配；G8：审定合计被 `g8CrossHelpers` 调整回写覆盖成单行金额。R2 盘点必须把这批缺陷与「审定表键优先」策略对账（缺陷修复属前端逻辑改动、超出本 spec 前端零改动硬约束 ⇒ 三科按 Unavailable 保留 REALTIME + 在盘点表记录缺陷，另列用户拍板项）。
- **守卫债**：14 个 parity 守卫全部未接 `standard_suite`（各 3 本地用例假绿态，roster/roundtrip/no-bindings）；`test_g1_surfaced_catalog_parity.py` 存在**重复的 `test_roster_matches_host_dispatch_keys` 定义**（117 与 147 行，后定义遮蔽前定义，接线前必须先清）。
- **生成器盲区**：G1~G14 不在 `gen_formula_meta.CONFIGS`（现仅 D1~D7 / E1 / F1~F5）⇒ 前端 JSDoc 标签改动无漂移检测；rollout tasks 备注「GenConfig 全齐」与现状不符（批 3 会话曾回退过 G 半成品，重做时 GenConfig 未再落）。
- **已知数据缺陷**（HANDOFF3 探针实测，`tmp_formula_center_rollout/HANDOFF3_G_TAIL_20261217.md` + `_b3_nc_probe.out`）：
  - 幽灵/归属错条目：@sheet 写成声明文件所在地而非真实执行页面（G1-12 三条真实执行在 G1-11/G1-2；g1-3 applyAdjustmentWriteback 在 useG1Adjudication；G1 附注 symbol 在页面闭包里无处调用等，其余科目同类清单在探针输出）。
  - `NO_COMPUTATION` 伪证 ~33 张表：页面闭包引用 parseNum/calcSubtotal 等工具函数的表被登记成无计算；G1 5 张 / G2 3 / G4 3 / G5 6 / G6 10 / G8 2 / G9 2，其中 G1-11（calcCountDiff）、G8-6（借贷平衡）、G9-3（借贷平衡）、G9-6 属**漏条目**应补。
  - PIN 定位 4 条在骨架 `definition_block` 下失败（detailCrossVariance / G11_ACCOUNT_CODE / G12_ACCOUNT_CODE / detailMismatch，骨架未提交改动所致，需按现骨架重钉）。
- **真实项目数据**：G 底稿存在于全部主要项目（【测试】安徽 / 重药安徽 / 宜宾 / 和平等各 89 张），但值来源 0 键；responses 有 G 系条目（G1~G14 每科 10~21 条）但绝大多数为录入项（无派生值）。

## 需求

### R0 守卫债务清偿（接线前置，不接新判据）

- R0.1 清理 `test_g1_surfaced_catalog_parity.py` 的重复函数定义（保留一份）。
- R0.2 G10~G14 五个守卫文件核对完整性（HANDOFF3 说已落盘且 3 用例态跑绿——现状核实为已存在，只需数据表核对，不需重建）。
- R0.3 全部 14 个守卫接 `standard_suite`（`globals().update(standard_suite(SuiteData(...)))`，参照 D5/D6 已接先例），随接线修复 R0.4 暴露的全部数据缺陷，**不许放宽断言**。
- R0.4 数据缺陷三选一处置（HANDOFF3 步骤 C 同口径）：
  - 幽灵条目：逐条把 @sheet 改到真实执行页面（改 `g{c}FormulaSheets.ts` / 宿主 JSDoc → `gen_formula_meta --subject G{c} --write` 重生成）；
  - NO_COMPUTATION 伪证：命中真计算的表补条目（G1-11 / G8-6 / G9-3 / G9-6 型）、共享计算表移出 NO_COMPUTATION、纯工具函数引用的表补 shared_modules 归属或改写理由；
  - source 残留模块名：改前端 JSDoc `@source`（函数名挪结尾括号组）后重生成。
- R0.5 PIN 4 条按现骨架重钉（先核实骨架 `definition_block` 现行为，钉前核对代码里真有该片段，D3 PIN 教训）。

### R1 生成器补债

- R1.1 G1~G14 进 `gen_formula_meta.CONFIGS`（逐科核对页签标签表文件与变量名、scan_globs、合法 @expand），使 `--check` 覆盖 G 系漂移；接入后 `--check` exit 0。
- R1.2 棘轮守卫（rollout 复盘 P0-①，若 H spec R4.4 已做全局版则只核对 G 系覆盖，不重复建）：`formula_meta/g*.json` 键集 ↔ `SUBJECTS` 键集 ↔ `FORMULA_INSTANCE_SUBJECTS` 双向一致。

### R2 值来源登记（带值覆盖转正）

- R2.1 按前端实际持久化结构建立 G 系值来源写入方：`checklist_value_sources` 增加 G 分支 + 伴生模块（**新建 `checklist_g_details.py` 类伴生，主文件行数预算已被 D 系占满，G 一律走伴生**），把已落库 `*-rows` 条目与审定表键的派生值按前端权威口径重算后写入 `formula_value_provenance`（wp 域），并在 `g{c}_value_bindings.BINDINGS` 登记同口径绑定、REALTIME 删除已转正 id。写入方形态照 D5-2 `row_value_records`（逐行三值键）/ D6 `checklist_d6_details` 样板，按各科前端实际持久化结构定。
- R2.2 盘点先行：逐科列「前端持久化条目 ↔ 元数据 id ↔ 可否后端复算」对账表（照 D3 ROI_TABLE 法），实施前把对账表落 `tmp_g_value_coverage/ROI_TABLE.md` 并请用户确认范围（D3 检查点先例）。
- R2.3 宁缺勿造不变：前端没有实际持久化的表 ⇒ 不登记、保留 REALTIME；键清单夹具 `value_source_keys/g{c}.txt` 按写入方口径在真实落库后现扫刷新（禁写死）。
- R2.4 值来源中文标签：新增字段名进 `value_source_field_names`（守卫 `test_value_source_labels_chinese` 同步）。🔴 加字典条目前先 grep 同键是否已存在（D4 教训：重复键静默覆盖）。
- R2.5 审定表类键优先（照 `balance_adj_extract.AUDITED_SOURCES` 已声明口径，勿自创）：G2/G3/G4/G5/G9/G10 六科有现成键（结论列 `G{c}-1-adjudicated-amount`），**首批做这六科**；G1/G6/G8 审定表键 `Unavailable`（前端科目码错配 / 回写覆盖缺陷，见「现状确认」）⇒ 保留 REALTIME，盘点表记录缺陷、是否修前端另请用户拍板；G7 另有专属 binding、明细表键（G7 系列最丰富）第二批。

### R3 结构化勾稽（check_producer）

- R3.1 为金额数据链齐全的科目建勾稽伴生模块（候选按盘点结论定，首批候选：`g1_extra_checks.py`（G1-1 审定↔TB1101/1501、G1-13/G1-3 借贷平衡、G1-12 盘点倒轧）、`g4_extra_checks.py`（G4-3 余额容差、G4-4 利率预警）、`g5_extra_checks.py`（G5-1 tb-check）、`g6_extra_checks.py`（G6-4 余额容差）、`g13_extra_checks.py`（G13-2 公允价值变动↔报表勾稽）、`g14_extra_checks.py`（G14-2 减值与 D1/ECL 交叉）），其余科目按盘点结论取舍。
- R3.2 口径钉死原则（D7 教训）：每条勾稽动手前**逐条读前端源码核实两侧取数与容差**（G 系容差已知不统一：0.005 与 0.01 并存），不得按元数据文字推断；容差逐条不同不抽单一常量。
- R3.3 全部 `warn=False` 留痕级（与 D5/D6 一致），三态：数据不足不产出；金额 round 2。
- R3.4 `formula_subjects.SUBJECTS["G{c}"]` 登记 `check_producer`；`g{c}_value_bindings.CHECK_BINDINGS` 登记映射；REALTIME 删除已转正 id。🔴 `formula_subjects.py` 是热点混合文件（当前有 D5/D7 并发脏 hunk），改动按 hunk 挑（D4/D5 先例：暂存档2版本→add→还原工作区）。
- R3.5 REALTIME 理由中文化核查：`meta_parity_skeleton.realtime_reason_problems` 判据接线到 14 个 G 守卫（该判据现为工作区未提交状态，接线时以其入库为前提；理由已现扫确认是平实中文，预期零违规，接线防回潮）。

### R4 一致性门禁接入与旧 G 三角勾稽裁决

- R4.1 照 `_d1_checks` / `_d4_checks` 样板建 G 循环门禁伴生模块（`_g_checks.py` + mixin）：只读消费 R3 的 `subject_checks` 产出，金额型白名单不通过 ⇒ blocking，其余 ⇒ warning；无底稿/裁剪 ⇒ not_applicable，未编制/空产出 ⇒ not_executed。🔴 与 `d-cycle-formula-second-tier-closure` 波次 4 的 `_d_cycle_checks.py` 同型不共文件（G 独立伴生，避免撞 `_impl.py`——该文件现 1965 行、逼近 2000 软限：退役是删函数体（行数下降），新增一律进伴生模块）。
- R4.2 真库演练校准 blocking 白名单（D1 教训：「warn=True 不通过即 blocking」判据会被 C 类项淹没，必须拿真实项目数据走一遍；回滚事务内演练，写后核验）。
- R4.3 `_branches.py` 补 G 分支（每科目 4 态：nodata / 未编制 / 空产出 / exception）；dashboard 归集确认 G 前缀映射（`_infer_cycle_from_check` 现覆盖则不动）。
- R4.4 **旧 G 三角勾稽裁决（2026-12-17 二次核实新增，原 R4.4「无僵尸」结论作废）**：`_impl.check_g_cycle_triangle_reconciliation` 的 4 条 VR-G*（读体系 A `parsed_data` 硬编码键，blocking 级）与新公式中心勾稽口径重叠——照 D4 `check_d4_revenue_reconciliation` 裁决先例逐条处置：新勾稽覆盖的退役（删函数体 + `_cycle_checks.py` mixin 行 + 对应测试）；新勾稽不覆盖的口径（如 VR-G7-01 权益法、VR-G11-01 跨循环汇总——G11/G14 勾稽候选第一批不做）保留旧检查并在注释注明「待 g{c}_extra_checks 承接」。裁决表随 4.1 口径钉死一并产出。

### R5 验证与实测

- R5.1 回归差集：formula_hub + formula_management 相关选集，对 HEAD 基线（分离头 worktree）做失败集合差集（新增红才修；D1/D5/D7/H 域并发会话产物引起的红不计）。
- R5.2 真库实测：【测试】安徽项目统一刷新（link_workpapers + push_formulas）后现扫 G 系新值键与勾稽产出；浏览器（无头脚本，遵守多会话浏览器占用铁律）实测公式中心带值与勾稽显示，console 0 error。
- R5.3 真实项目只读核查（已授权口径同 rollout 批 9）：重药安徽 G 系值键与 responses 现扫，只读、不写入。
- R5.4 变异反证：每条勾稽改容差/改锚点必须打红（照 D6/D7 样板）。

## 验收标准

1. 14 个 parity 守卫全部接 `standard_suite` 且全绿（含双变异）；g1 重复定义清除。
2. `gen_formula_meta.py --check` 覆盖 G1~G14 且 exit 0；G 系不在 CONFIGS 的盲区关闭。
3. 至少 4 个科目建立值来源写入方并在共享库出现真实值键（首批候选 = `balance_adj_extract` 已声明可消费键的 G2/G3/G4/G5/G9/G10 六科中按盘点择足；G1/G6/G8 审定表键 Unavailable 不在此列）；`g{c}_value_bindings.BINDINGS` 非空且 REALTIME 相应减少；对账表经用户确认。
4. 至少 4 条金额勾稽落库产出（【测试】安徽刷新后 `formula_value_provenance` / subject_checks 可查到）；每条有变异反证。
5. 门禁 G 分支生效：真库演练记录在案，blocking 白名单经校准；旧 G 三角勾稽 4 条逐条裁决（退役 / 保留注明）记录在 `GATE_RETIRE_TABLE.md`。
6. 回归差集新增红 = 0；浏览器实测 0 error；真实项目只读核查记录在案。

## 明确不做

- 展开插件 / facts_loader（G 系无票据种类、账龄类展开维度，`expand` 全空属科目性质差异非缺口——现扫 280 条 entries `expand` 均 null）。
- 页面实时计算逻辑改动（前端零改动是硬约束，除 JSDoc @sheet/@source 修正外）。
- G 系勾稽并入 D/H 循环伴生模块（用户拍板的合批范围是各循环独立；G 独立伴生避免撞 `_impl.py`）。
- D1 型零值确认（挂合并附注链路，等业务反馈；D5/D6 同款搁置先例）。
- G12 套期 / G7 权益法复杂表的深度勾稽（数据链复杂，按盘点结论可能列第二批）。
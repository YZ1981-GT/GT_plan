# 需求：J/K 循环公式管理第二档收口

> spec 代号：`jk-cycle-formula-second-tier-closure`
> 立项依据：2026-12-18 体检（探针 `tmp_jk_formula_review/`，现扫数据为准）。
> 标杆：D1（`d1_extra_checks` + `_d1_checks` 门禁）与 I/H 循环第二档三件套（`i_cycle_registry` / `checklist_i_sources` / `linkage_i` / `i_extra_checks`）。

## 背景

公式管理分两档（见 `docs/proposals/formula-center-subject-onboarding-guide.md`）：

- **第一档**（前端 JSDoc 标签 → 元数据 → 实例 → 值绑定 → 守卫）：J1~J3 + K1~K13 共 16 科已随
  `formula-center-subject-rollout` 批 5/6 接入，无漏网。
- **第二档**（值来源写入方 → 结构化勾稽 → 一致性门禁）：J/K 循环**全部空白**——这是本 spec 的范围。

## 现状（2026-12-18 现扫）

| 层 | J/K 现状 | 对照标杆（D1 / I / H） |
|---|---|---|
| 公式元数据 | J1 42 / J2 13 / J3 0；K1 103 / K8 58 / K9 45 … 16 科共 492 条（J 系 55 + K 系 437） | 同为生成物，但 **gen CONFIGS 无 J/K**（改前端标签不报 drift） |
| 值绑定 | **0 条**（16 科全 REALTIME，共 492 条，理由已平实中文） | D1 127 / I 系已转正一批 |
| 值来源写入方 | **无**（无 j/k_cycle_registry、无 linkage_jk、checklist_value_sources 无 J/K 分支、wp_table_linkage 无 J/K 条目） | F/H/I 三件套齐 |
| 结构化勾稽 | **0 条**（无 jk_extra_checks、check_producer 全 None） | D 循环 5 科 + E1/F/H/I 各数条 |
| 门禁（ConsistencyGate） | 只有旧体系 A 三条 J（VR-J1-01/02/03）+ 三条 K（VR-K8/K9/K11-01），**读 parsed_data 硬编码键**，与公式中心两套并行 | D/E/F/H/I 已接体系 B 分支 |
| parity 守卫 | 3 用例态（页签清单/回环/无绑定），不接 standard_suite | G/H/I 已接标准 suite |
| 真库数据 | wp 域值来源 **0 键**；但 checklist_responses 有真实记录：J1 12 / J2 7 / K1 60 / K2 35 / K3 16 / K8 7 / K9 10 / K10 12 / K11 7 / K12 8 / K13 7 | F 循环写入方运转正常（6934 键） |
| 公式推送规则 | 🔴 **非空白**：已有 `J1/J2/K1~K13.tb_amount`（stage=source，写 TB 数进 `*-1-tb-amount`）+ **K1 8 条 `detail_combo.*` + 3 条 `audited_total.*` 后端派生**（`k1_detail_combo_unadj/baddebt` / `k1_audited_total`）+ K2~K7 `audited_total.*` 系列 | L 循环 `L{c}.tb_amount` 同型先例；真库 J/K 那批响应值即由该链路写入 |

已知小缺陷：

- `k8.json` 条目 `k8-4.use-k8-cross-sheet` 的 `source` 含实现符号 `useK8CrossSheet`（措辞残留）。
- `balance_adj_extract.AUDITED_SOURCES` 只声明 K7 一科 K 系审定表键（K2/K3 走 AdjudicationSpec 行模式，推送侧已覆盖，非缺口，登记备查）。

## 需求

### R1 值来源写入方（照 I 循环三件套样板）

J/K 审定表**不做行同步**（不进 wp_table_linkage），只把前端已存锚点标量与行清单派生值写进值来源库：

- R1.1 新建 `jk_cycle_registry.py` + `checklist_jk_sources.py` + `linkage_jk.py` 三件套，
  挂 `refresh._link_step` 与 `WORKPAPER_SAVED` 保存事件（照 `linkage_i`）。
- R1.2 键名逐科钉死（波次 1 盘点产出 KEYS 表），宁缺勿造：真库无记录的键不登记绑定。
  KEYS 表须区分「推送规则已写入的键」（`formula_push_rules.json` 的 tb_amount / detail_combo /
  audited_total 系列）与「前端手输键」——两者数据可靠性与语义不同；推送已有后端派生的值
  （尤其 K1 行清单汇总）**透传优先，禁止写第二份同口径公式**。
- R1.3 `checklist_value_sources.py` records/prune_items 加 J/K 分支（该文件行数预算紧张，逻辑全部进伴生模块）。
- R1.4 各科 `{code}_value_bindings.py` 按写入方口径登记绑定、删对应 REALTIME id。
- R1.5 键清单夹具 `tests/fixtures/value_source_keys/{code}.txt` 重生成。

### R2 结构化勾稽（伴生 `jk_extra_checks.py`，单模块管 J/K）

- R2.1 口径逐条读前端钉死（容差以页面为准：J1 分配闭合 `<0.01`、K1 各交叉核对 `<0.01`、
  K1-4 借贷平衡 `<0.01`），三态（通过/不通过/数据不足不产出），`warn=False` 留痕级起步。
- R2.2 `formula_subjects` 对应科目登记 `check_producer`；`CHECK_BINDINGS` 同步、REALTIME 删对应 id。
- R2.3 首批科目（波次 1 盘点后钉死，候选）：J1（三角勾稽/分配闭合）、K1（TB 核对/借贷平衡/账龄/坏账交叉/转回核销一致性）、K8/K9（明细合计）、K11（减值汇总，跨循环）。

### R3 一致性门禁（伴生 `_jk_checks.py`，独立文件不碰 `_impl.py` 方法体）

- R3.1 照 F/H 先例：新分支 `jk_cycle_hub_checks.{j1,k1,…}.nodata` 进 `_branches.py`，
  方法壳挂 `_impl.py` 尾部（分支 ID 字面量必须留 `_impl`，AST 双射只扫它）。
- R3.2 旧体系 A 六条 VR **并存不退役**（F 循环先例），热力图 J/K 映射追加新检查。
- R3.3 blocking 判据经真库演练校准（照 D1/D 循环「金额型白名单」先例），永红门禁=没门禁。

### R4 守卫与生成器

- R4.1 `gen_formula_meta.CONFIGS` 补 J1/J2/K1~K13（代号后接 `[A-Za-z]` 防 K1 吃 K10~K13），
  `--check` 覆盖 J/K；k8-4 source 措辞修复走前端标签 → `gen --write`。
- R4.2 parity 守卫从 3 用例态升级接 `standard_suite`（照 G/H/I 样板，含反向断言：键清单非空 ⇒ 全 id 被三视图覆盖）。
- R4.3 新守卫：写入方三件套（照 `test_checklist_i_sources.py` 11 例样板）、勾稽（照 `test_i_extra_checks` 样板）、门禁分支。
- R4.4 REALTIME 理由合规判据（骨架 `realtime_reason_problems`）接入 J/K parity 守卫。

### R5 验证与提交

- R5.1 守卫全绿 + 双变异抽查（写入方/勾稽各一轮）。
- R5.2 真库演练（回滚事务）：至少 J1 + K1 两科走「保存 → 值来源落库 → 绑定生效 → 勾稽产出」。
- R5.3 浏览器实测公式中心（【测试】安徽项目，只读零写入）。
- R5.4 真实项目（重药安徽）只读核查已授权；写入型刷新仍需用户确认。
- R5.5 提交只挑本批文件（工作区混并发会话脏文件，混合文件按 hunk 挑）。

## 验收标准

1. J/K 至少 3 科（J1/K1/K8 或波次 1 裁定数）有真实值来源记录 + 绑定 + 勾稽产出，其余科目如实留 REALTIME（宁缺勿造）。
2. 新勾稽进 ConsistencyGate（J/K 分支），真库演练 blocking 判据经校准。
3. `gen_formula_meta.py --check` 对 J/K 全绿；J/K parity 守卫接 standard_suite。
4. 回归差集（对 HEAD 基线）新增红 = 0。
5. 三件套 ≤1500 行；`checklist_value_sources.py` 行数不升破白名单。

## 明确不做

## 明确不做

- J3（股份支付）**不实施**，仅在盘点表登记理由。⚠️ 2026-12-18 波次 1.4 事实修正：组件目录
  `components/workpaper/j3/` **存在**（7 个组件）——原「无前端组件」措辞作废；真正理由 = 组件内
  0 个 `@formula` 标签 + 无公式引擎 + `formula_meta/j3.json` 0 条目 + 真库 0 行（`J3_RULING.md`）。
  页签清单 `j3FormulaSheets.ts` 已登记 4 页签备用（存在 ≠ 有公式条目）；gen CONFIGS 不登记 J3。
- 审定表行同步（路径 A / wp_table_linkage）不做——J/K 明细行由前端 persist 自管，写入方只透传锚点标量。
- 旧体系 A 六条 VR 退役（留待各循环统一裁决，F 循环先例是并存）。
- 前端任何改动（R4.1 source 措辞除外，那只动 JSDoc 注释）。
- 零值确认机制（等业务反馈，D5/D6 先例同样挂起）。
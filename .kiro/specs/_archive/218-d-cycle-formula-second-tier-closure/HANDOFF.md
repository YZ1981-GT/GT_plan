# 交接：D 循环公式管理第二档统一收口（实施用）

> 本 spec 2026-12-17 立项，同日二次修订（D6/D2 批已入库）。**实施 0 步**。新会话按 tasks.md 波次 1 起做。

## 〇、开工前必核（🔴 本文数字是 2026-12-17 二次现扫，HEAD = v1.0.585）

并发会话推进快，开工第一件事重跑核对，与本文不符以现扫为准并回写 design §0：

```
git log --oneline -1                          # 确认 HEAD 未变
git status --porcelain backend/app/services/consistency_gate/   # 应干净
git status --porcelain backend/app/services/formula_hub/d7_value_bindings.py  # 应干净
Test-Path backend/app/services/formula_hub/d6_extra_checks.py   # 应 True（已入库）
```

## 一、开工前必读

1. `requirements.md` §背景表现扫数字 + §明确不做（避免范围漂移）
2. `design.md` §0 现状确认表 + §2 **D7 勾稽口径已钉死表**（含四处对初稿的修正）+ §3.1 D7 全部 21 条 REALTIME 逐条处置表 + **§6 混合文件提交策略**
3. 🔴 **`tmp_d_cycle_verification/D7_FACTS.md`**：D7 口径核实证据（文件:行号）+ **§二 4 个待核项**（responses item 确切名等，键名写错 = 恒不产出的静默故障，tasks 2.1 首步做）
4. `tasks.md` 波次划分（design §5）——同波内串行，因多处共改 `formula_subjects.py` / `checklist_value_sources.py`

## 二、🔴 已被别人做掉的事（别重复实施）

| 事 | 状态 | 落点 |
|---|---|---|
| **D6 勾稽 6 条 + ECL/转回核销值来源 + 守卫** | ✅ 已实施推送 53ac91490 / v1.0.576 | `d6_extra_checks.py` / `checklist_d6_details.py` / `d6_value_bindings`（CHECK 6 / REALTIME 14） |
| **D6 note.percentage 国企版** | ✅ 已核实「国企版无占比列」不扩 | 见 d6 spec tasks 备注 |
| **D2 勾稽 3 条 + D2-4 借贷平衡** | ✅ 已入库 37adac4fd / v1.0.578 | `d2_extra_checks.py`（CHECK 4） |
| **D2-7 覆盖率分母 coverageRatio 全链** | ✅ 已入库 v1.0.578（含 `get_active_filter` 整事务回滚根因修复） | `tb_balance_rollup` / `checklist_aggregates` |
| **D3 带值+勾稽+change-rate 转正** | ✅ 已收口（8/8 + 小修 v1.0.572） | `d3_aging_tb_check` / `d3_value_sources` |
| **D4 值覆盖与门禁** | ✅ 已收口 17/17（v1.0.570） | `d4_extra_checks` / `check_d4_revenue_hub_checks` |

⇒ **本 spec 真正要做的只剩**：D7 勾稽 + D7/D5/D2 值来源转正 + 五科目门禁统一分支 + D6 旧 spec 归档。

## 三、与既有 spec 的关系

| spec | 状态 | 关系 |
|---|---|---|
| `d6-value-coverage-and-crosscheck` | 7/7 已推送（待归档） | **tasks 1 就是把它归档**，不重做其实施 |
| `d3-value-coverage-and-crosscheck` | 8/8 已推送 | D3 已完成，本 spec 只补其排除的门禁部分 |
| `d4-value-coverage-and-gate-closure` | 17/17 已推送 v1.0.570 | D4 已收口，本 spec 不动 D4 |
| `d1-checks-consistency-gate` | 已推送 | D1 门禁样板，波次 4 照它的伴生形态做 |
| `formula-center-subject-rollout` | 15/15 已推送 v1.0.584~585 | 非 D 循环科目归它；其批 6/7 脏 hunk 曾混在 `formula_subjects.py`（D6/D2 批入库后仍在） |

## 四、环境陷阱（memory 已记，这里只列本 spec 会用到的）

- 跑测试前 `Remove-Item Env:\DATABASE_URL`；只跑隔离用例时显式设成不存在的 PG 库名（默认值会连共享库）
- 混合文件提交：暂存档2版本 → `git add` → 还原工作区 → 核对 `git diff --cached`（照 D4/D5 先例）
- `checklist_value_sources.py` 现 591 行（D6 批拆分后门压缓解）⇒ D7 写入方**仍走伴生模块**
- `_impl.py` 已 2048 行超 2000 软限 ⇒ 门禁逻辑放伴生，`_impl.py` 只加一处调用
- 无头浏览器自写脚本（Playwright MCP 被多会话共用），端口隔离 998x/303x
- push_version 前 `$env:PYTHONIOENCODING='utf-8'`
- INDEX 活跃表插入行必须在**表内**（不能落在表后空行之后，守卫 `_active_table_rows` 遇非 `|` 行即 break）——立项时已踩

## 五、本 spec 的实测宿主

- 【测试】安徽 `64a7549f`（D7 宿主底稿 `bc8a0162`，现有 71 键全段；D6 宿主 `92f417c8`，49 键）
- 重药安徽 `0ec33ac9`（D7 宿主 `6f23dcce`，仅 50 键审定段）刷新**需用户授权**；只读核查已授权（tasks 9.3b）

## 六、待用户拍板项（tasks 11 留档，实施时不自行决定）

1. D7-2 逐行三值键（tasks 4，标 `[ ]*` 可做可不做）
2. D2 迁徙率口径争议（D2-8 vs D2-10，疑似真实缺陷，须业务定口径）
3. 门禁 blocking 白名单最终条目（tasks 7.2 真库演练后定）

## 七、已在设计上定死、实施时不再议的项（2026-12-17 核实收口）

| 原「待定」 | 裁定 | 依据 |
|---|---|---|
| `d7.cross-validation` 能否产出非零差异 | **建这条勾稽**（nature/aging 两个可独立覆盖的模型段，非恒真），容差 0.01 | `useD7Adjudication.ts:163-168` |
| `d7.aging_tb_diff_prior` 要不要做 | **不做**（前端只有 `trialBalance.current` 期末，无期初权威 ⇒ 宁缺勿造） | `useD7Adjudication.ts:115` |
| `d7.detail_tb_check` 要不要查 TB 表 | **不查**，直接读 responses 键 `D7-2-tb-priorAudited`/`D7-2-tb-currentAudited` | `useD7Detail.ts:283-288` |
| split-diff 方向 | `D7-4-*-total − Σrows[].amount`（初稿写反已修） | `useD7Analysis.ts:130,160` |
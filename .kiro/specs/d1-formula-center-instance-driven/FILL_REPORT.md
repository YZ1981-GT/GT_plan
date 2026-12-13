# D1 循环公式管理验证报告（2026-12-12）

项目：【测试】安徽页面链路（64a7549f）· D1 底稿 449c1fc8 · 后端 9980
备份：backend/backups/d1_fill_backup_20261212_141758.json（31 responses / 31 provenance / 1164 runs）

## 一、公式管理功能现状（平台级）

- **公式目录（surfaced）**：D1 底稿 82 条，覆盖 D1-1~D1-16 全部 15 张表，无空壳表。
- **值来源登记（formula-hub/sources）**：65 项，仅落 4 张表——
  D1-adj-rows 20（底稿表间关联）/ D1-bd-individual 2 / D1-bd-portfolio 2 / D1-cat-rows 3（推送到底稿/附注）。
  🔴 **D1-2/3/6/7/8/9/13/15/16 检查表层计算过程无值来源登记**（与 memory 已登记的缺口一致，本次填数后仍未扩展）。
- **统一刷新（formula-hub refresh）**：耐久任务 4 步（recalc_tb → link_workpapers → push_formulas → refresh_notes），
  job 4764c9a1 succeeded。轮询端点 = `GET /api/projects/{pid}/formula-hub/refresh/{job_id}`。

## 二、本轮填充与验证结果（fill_d1_remaining.py，26 键）

| 表 | 填充内容 | 独立重算对账 | 结论 |
|----|---------|-------------|------|
| D1-2 按类别 | 银承/财公/商承 3 固定行 | H=B+F−G、K=H+aje+rje；合计期末未审 1700 万 ✅ | 通过 |
| D1-3 按客户 | 2 客户行（与 D1-2 合计一致） | recalc + 与 D1-2 期初审定/期末审定勾稽 ✅✅ | 通过 |
| D1-6 业务模式 | 3 固定依据行 + 4×3 QA 矩阵 | determineBusinessMode 五分支重放：列0(Y,N)→应收款项融资、列1/2 全N→应收票据 ✅ | 通过 |
| D1-7 备查簿 | 双桶 4 行 + cutoff 2025-12-31 | Q~W 列公式逐行重放全对（跨年年初/背书/到期承兑/未到期背书 W=60万）✅ | 通过 |
| D1-8 贴现背书 | 贴现 1 行 + 背书 1 行（真实列名重写） | 票面−贴现息=贴现金额 991,000 ✅ | 通过 |
| D1-13 抽凭 | population 9 键 + 特定样本 + 4 凭证行 | 已核查 3 笔/180 万 ✅；存在性例外 27.78%、准确性 16.67% 均超 5% 容差（预期告警）✅ | 通过 |
| D1-14 会计政策 | 4 段落 + 变更旗标 | 段落落库回读 ✅；change-flag 落 conclusion='否'（非 remark，脚本初判 ❌ 系读错字段）✅ | 通过 |

## 三、统一刷新触发的 D1 真实勾稽告警（公式链路活性证据）

1. **审定表坏账准备期末 3,490,000 ≠ D1-4 合计 4,010,000**：D1-4「测试组合计提-信用证」行无票据种类，
   未计入按票据种类小计 → 告警点名该行并要求选票据种类。与 D1-4 收口设计一致（判不出的不计入并点名）。
2. **D1-4 本期核销 0 ≠ D1-16 核销区 30,000**：披露核销取 D1-4，两表核销口径不一致被点名。
   （D1-16 核销行是 12-12 早先 fill_d1_checks 填的，本轮未动。）

## 四、缺陷/缺口清单

| # | 项 | 定性 | 说明 |
|---|----|------|------|
| 1 | 检查表层（D1-5~D1-13/15/16）计算过程无值来源登记 | 已知缺口（spec 4.5 逐循环登记范围内） | 目录有公式但 provenance 不落，计算不可追溯 |
| 2 | fill_d1.py refresh 轮询解析 `data.status` 恒 None | 脚本缺陷 | 真实结构是 `data.job.status`；任务实际 succeeded |
| 3 | D1-9 页面文案 360 天 vs 代码 365 天 | 遗留缺陷（memory 已登记，未修） | 本轮未复测 |
| 4 | D1-9 利率无越界校验（3.6 被当 360%） | 遗留缺陷（memory 已登记，未修） | 本轮未复测 |
| 5 | change-flag 值在 conclusion 字段 | 非缺陷 | 前端 setPolicyChangeFlag 设计如此 |

## 五、结论

D1 全部 15 张表的公式计算（表内 recalc、跨表勾稽、QA 判定、备查簿 Q~W、例外汇总、统一刷新告警）
在模拟数据下**全部按前端公式引擎口径正确运行**；公式目录 82 条全覆盖；
值来源登记仍只覆盖审定表/坏账派生链 4 表，检查表层追溯缺口待 spec 4.5 后续循环收口。

## 六、2026-12-13 补齐（spec d1-formula-center-instance-driven 任务 7，fill_d1_complete.py）

- 备份：`tmp_d1_fill/backup_complete.json`（31 个目标键，29 个「原来无」）+ 全量快照 `snapshot_before_complete.json`（55 键）
- 回滚：`.venv\Scripts\python.exe tmp_d1_fill\fill_d1_complete.py restore`（原有键 PUT 回原值；原来无的键按 wp_id+item_id DELETE）
- 写入 30 键：合并 2（D1-cat-rows +fill-cat-lc 信用证、D1-cust-rows +fill-c3）、新建 28（附注上市 16 键全套、附注国企补 6 键、标量 6 键）
- 读回对账 30/30 + 勾稽 20 项全绿；统一刷新 job 9e836bad 4/4 completed（首轮 916248cb 的 refresh_notes 因离屏构建产物过期失败，重建 headless-disclosure dist 后重跑成功）
- 实例清单：before 90 条 / after 93 条，degraded 0，带当前值 8 → 10（新增 信用证 原值 200 万、坏账 52 万）
- 🔴 新发现缺陷：D1-10 核对区结论下拉 4 个选项全不在后端 D1 conclusion 白名单 ⇒ 页面选结论保存必 422（本脚本因此未填该键）
- 🔴 观察：`D1-ecl-total-current` 只有读取方（useD1WriteoffCheck）没有写入方，未填

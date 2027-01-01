# 设计：抽凭按科目规则抽、参数由用户判断，截止性测试完善

需求见 `requirements.md`；现状与实测数据见 `docs/proposals/voucher-sampling-rules-and-evidence-2026-12-29.md` 第三、十节。

## 1. 决策（ADR）

| 编号 | 决策 | 理由 |
|---|---|---|
| ADR-1 | 表的结构性规则（测试类型、方向、子科目、截止参数存哪个键、取哪一侧）加进 `BatchTarget` 字段，和目录写在一起；数据文件 `backend/data/voucher_sampling_rules.json` 只放可调的默认值（系数、上限、前 N 笔、全查门槛、穿行笔数、截止默认、样本量表）。没写 `kind` 的表按 `period` 推（`post` → 期后，其余 → 细节测试） | 复盘修订：初稿把例外规则也放 JSON，同一张表的信息分在代码和 JSON 两处，要靠守卫防漂移；结构性规则本来就跟着 `item_id` 与行样式走，改它总要改代码 |
| ADR-2 | 默认笔数在**预检时**算，不在列表接口算 | 列表要对约 100 张表各跑一次总体统计，华氏 70 万行的表单次就要秒级；预检本来就在后台任务里跑。列表只返回规则、参数默认值和上次参数 |
| ADR-3 | 两段抽取复用 `voucher_extract`：关键项目段 `specific_item` + `amount_min=阈值`；代表性样本段原方法 + `amount_max=阈值-0.01` | 两段金额区间不相交，天然不重复；不另写一套抽样 |
| ADR-4 | 一张表内两段只建一次自动快照：用 ContextVar `skip_sampling_snapshot` 让后续调用跳过 `create_snapshot_fire_and_forget` | 每次调用都建快照会触发「每底稿保留 5 个」裁剪，冲掉用户的历史版本（12-26 实踩）。shortcut：上下文变量，以后 `voucher_extract` 拆出服务层函数时改为参数 |
| ADR-5 | 参数「沿用上次」读该表最近一条未撤销的一键抽凭日志 `extraction_criteria.plan` | 不新增表；日志本来就记批次参数 |
| ADR-6 | 截止参数每表一份，存在各表**页面已有或新增的 criteria 键**里；页面和一键抽凭读写同一份 | 用户在页面改过的窗口，一键抽凭直接用；一键抽凭里改了，页面打开也看到 |
| ADR-7 | 结转凭证判据 = 同一张凭证（公司代码 + 日期 + 凭证字 + 凭证号）里有本年利润分录；本年利润的客户科目经 `resolve_effective_codes(['4103'])` 取 | 7 个真实项目上与「摘要含结转 / 损益」结果逐笔一致，且不受摘要写法影响 |
| ADR-8 | 每张截止表的窗口取侧可选（前 / 后 / 两侧）。默认：账到单据取截止日前，单据到账取截止日后（用户 2026-12-29 拍板）；L8-5 期前 / 期后固定一侧。取侧是截止参数的第六项 `window_side`，`BatchTarget.cutoff_side` 给默认 | 用序时账近似时，账到单据测提前入账（多记）看期前入账，单据到账测推迟入账（漏记）看期后入账。注意截止面板的 `cutoffDirection`（post_cutoff / pre_cutoff / window）是判定模式，不是取侧，两者分开 |
| ADR-10 | 确认写入沿用预检抽中的分录：预检结果每表存抽中分录指纹与账套版本；确认时账套版本一致就按指纹取回分录写入，不一致或取不回的表不写并提示重新预检 | 华氏 12-28 那批：46 张表预检 161 秒、确认 139 秒，确认等于重抽一遍；两段抽取后耗时还会增加。按指纹取回也保证「预检看到的就是写进去的」 |
| ADR-11 | 单表重新预检：预检任务支持只对一张表重跑，结果替换该表那一行 | 改参数是常见操作，不能每次重跑 40 张表 |
| ADR-12 | 台账删除样本时在原批次日志 `extraction_criteria.released_line_fps` 追加被删分录（不改已有字段）；`collect_exclusions` 和台账正向筛选都扣掉它们 | 日志是权威留痕不能删指纹；现在删了行这笔分录就永远被排除，正向台账还显示「底稿中已无此行」 |
| ADR-13 | 截止表的已抽排除同时读 `voucher_sampling` 与 `cutoff` 两类日志；页面截止填充也登记 `sampled_vouchers` | 现在两类日志互不排除，同一张表页面抽过的分录一键抽凭还会抽；凭证影像逐笔统计读的是 `sampled_vouchers`，页面截止样本不在里面 |
| ADR-14 | 按批次撤销在服务端删行：复用台账删除的 `drop_rows`（按位置 + 分录指纹核对）只删 `_gt.b` 等于本批次且未核对的行，再把日志标撤销、软删登记投影；新端点 `POST /api/projects/{pid}/sampling/batch-jobs/{job_id}/undo`，一表一事务 | 单底稿撤销靠页面删行，一键抽凭一次写几十张表，不能要求用户逐张打开；台账删除已有按位置核对的删行实现，判「未核对」用现有 `is_checked` / `_touched` 口径 |
| ADR-15 | 台账跳转只用现有路由：底稿 `/projects/{pid}/workpapers/{wp_id}/edit?sheet=<页签>`，序时账用 `ledgerRouteOfVoucherKey` | 不新增路由；行级定位不在本 spec（页面没有按行定位能力） |
| ADR-9 | 凭证影像提示走现有证据声明（建议级）+ 合伙人签字就绪检查里加一条提示项，提示项不参与 `all_passed` | 建议级本来就只提示；签字前看到逐笔缺口，满足「只提示、不阻断」。影响：这些底稿的证据就绪状态会从「未声明」变成「就绪（有建议项提示）」，两者都按充分处理；`not_ready` 的底稿数必须不变（验证时 8 个真实项目逐个比对） |

## 2. 数据

### 2.1 规则（`BatchTarget` 新字段 + 默认值文件）

`BatchTarget` 新增：`kind`、`sub_accounts`、`criteria_key`、`criteria_format`、`cutoff_date_key`、`cutoff_side`（`pre` / `post` / `both`，L8-5 固定）。下面 JSON 示例里的 `rules` 段改为写在 `BATCH_TARGETS` 里，JSON 文件只保留 `version` 与 `defaults`。

原示例（`rules` 段仅作字段说明）：

```json
{
  "version": "2026-12-29.1",
  "defaults": {
    "method": "mus", "risk": "medium", "key_ratio": 0.5, "key_cap": 20, "key_top_n": 5,
    "full_check_max": 10, "walkthrough_size": 2,
    "cutoff": {"days_before": 5, "days_after": 5, "exclude_closing": true, "amount_min": 0},
    "size_table": [
      {"max_rows": 50,   "low": 5,  "medium": 8,  "high": 10},
      {"max_rows": 250,  "low": 8,  "medium": 12, "high": 20},
      {"max_rows": 1000, "low": 10, "medium": 20, "high": 30},
      {"max_rows": null, "low": 15, "medium": 25, "high": 40}
    ]
  },
  "rules": {
    "E1-largecheck-pack": {"kind": "large"},
    "D4-14-transactions": {"kind": "walkthrough"},
    "F2-33-rows": {"side": "debit"},
    "F2-34-rows": {"side": "credit"},
    "K3-5-row-vouchers": {"kind": "anchored"},
    "K3-6-row-vouchers": {"kind": "anchored"},
    "I2-13-rows": {"kind": "cutoff", "criteria_key": "I2-13-sample-criteria", "criteria_format": "cycle"},
    "K8-6-rows":  {"kind": "cutoff", "criteria_key": "K8-6-criteria", "criteria_format": "k8"},
    "L8-5-pre-period":  {"kind": "cutoff", "cutoff_side": "pre",  "criteria_key": "L8-5-cutoff-window", "cutoff_date_key": "L8-5-reportDate"},
    "D4-17-rows": {"kind": "cutoff", "criteria_key": "D4-17-cutoff-window", "cutoff_date_key": "D4-17-cutoff-date"}
  }
}
```

- `kind`：`detail` / `large` / `cutoff` / `post` / `walkthrough` / `anchored`；总体 ≤ `full_check_max` 时运行时改判 `full`。
- 截止表共 10 张：I2-13/14、I6-5/6、K8-6/7、L8-5 期前 / 期后、D4-17/18（新增）。`criteria_format`：`cycle`（I2 / I6 现有 `{cutoffDate, daysBefore, daysAfter, amountThreshold, ...}`）、`k8`（现有 `{sampleDays, ...}`，改为另加 `daysBefore / daysAfter`）、缺省 `window`（新键 `{daysBefore, daysAfter, excludeClosing, amountMin}`）。所有格式都加 `excludeClosing`。
- F2-56 子科目：实施时查 `wp_account_mapping.json` 与客户科目表，能定位合同履约成本科目就写 `"sub_accounts": [...]`，定位不到不写并在 `_comment` 说明。
- 守卫：每个 `BATCH_TARGETS.item_id` 都能解析出规则；规则里的 `item_id` 都在目录里；截止表都有 `criteria_key`。

### 2.2 请求参数（向后兼容）

`BatchRunRequest` 增加可选 `plan`；不带 `plan` = 统一笔数方式，行为不变（`sample_size` 仍为 1~30）。

```python
class CutoffParams(BaseModel):
    cutoff_date: date | None = None          # None = 项目审计期末
    days_before: int = Field(5, ge=1, le=60)
    days_after: int = Field(5, ge=1, le=60)
    window_side: Literal["pre", "post", "both"] | None = None  # None = 该表默认（账到单据 pre / 单据到账 post）
    exclude_closing: bool = True
    amount_min: Decimal = Field(Decimal("0"), ge=0)

class SamplingPlan(BaseModel):
    mode: Literal["rule", "custom"] = "rule"
    method: Literal["random", "mus"] = "mus"
    risk: Literal["low", "medium", "high"] = "medium"
    sample_size: int | None = Field(None, ge=0, le=200)   # None = 按样本量表
    key_ratio: Decimal = Field(Decimal("0.5"), gt=0, le=1)
    key_cap: int = Field(20, ge=0, le=100)
    key_top_n: int = Field(5, ge=0, le=100)               # 没有重要性时
    cutoff: CutoffParams | None = None
    scale: Literal["0.5", "1", "1.5"] = "1"
```

### 2.3 预检 / 写入结果每表新增字段

```text
plan_resolved: {kind, method, risk, threshold, threshold_source(pm|top_n|none), threshold_raised_from,
                key_hits, key_taken, sample_size_used, size_basis{rest_rows, rest_amount, bucket},
                cutoff{date, window, closing_excluded}, rule_version}
samples: [{voucher_date, voucher_no, account_code, side, amount, reason, other_wp_codes}]  # 每表最多 200 条
seed: int
line_fps: [str]        # 抽中分录指纹，确认写入按它取回（ADR-10）
dataset_id: str | None # 预检时的账套版本
```

批次日志 `extraction_criteria` 增加 `plan`（请求参数）与 `plan_resolved`。

### 2.4 行元数据

后端 `voucher_sampling_rows._meta` 增加 `why`（选取原因代码）；前端 `voucherCheckFill.metaOf` 白名单增加 `why`，`VoucherRowMetaCell` 显示中文原因。

## 3. 模块

| 模块 | 新 / 改 | 内容 | 行数预算 |
|---|---|---|---|
| `services/voucher_sampling_rules.py` | 新 | 读规则（按修改时间重读）、`rule_for(target)`、`size_from_table`、`resolve_kind` | ≤ 200 |
| `services/voucher_sampling_plan.py` | 新 | `run_plan(...)`：阈值（PM × 系数 / 前 N 笔 / 抬阈值）、两段抽取、选取原因、`plan_resolved` | ≤ 350 |
| `services/voucher_sampling_cutoff_params.py` | 新 | 截止参数读 / 写各表 criteria 键（三种格式）、截止日默认项目期末 | ≤ 200 |
| `services/ledger_scope_filters.py` | 新 | `closing_voucher_clause(tbl, codes)`（NOT EXISTS）；`include_vouchers_clause(tbl, keys)`（锚点往来单位的凭证）；`anchor_voucher_keys(...)`（从辅助明细账按往来单位 + 科目取凭证键，只读当前账套）；`population_stats(...)`（笔数、金额、≥阈值笔数与金额、第 k 大金额） | ≤ 200 |
| `services/ledger_sampling_service.py` | 改 | `LedgerQueryFilters.exclude_closing_codes` / `include_voucher_keys`；`build_ledger_query` 调新子句 | +≤ 10（基线 1044，现 1076，上限 1096） |
| `routers/voucher_sampling.py` | 改 | 读 `filters.exclude_closing`、ContextVar 跳过快照 | +≤ 20（现 1368，上限 1509） |
| `routers/voucher_sampling_batch.py` | 改 | `BatchRunRequest.plan`；`_process_target` 有 plan 时交 `run_plan`；列表返回规则 / 上次参数 / 期后数据状态；确认写入时回写截止参数 | 现 653，≤ 800 |
| `services/voucher_sampling_batch.py` | 改 | `BatchTarget` 新字段并填写例外表；新增 D4-17/18 目标；`extract_filters` 接截止窗口与取侧 | 现 698，≤ 800；超出时把目录 `BATCH_TARGETS` 抽到伴生模块 |
| `services/voucher_sampling_rows_extra.py` | 改 | 新行样式 `d4_cutoff_fwd / d4_cutoff_bwd`；`k8_cutoff` 去预填；截止行金额按实际发生方 | 现 152 |
| `routers/cutoff_sampling.py` | 改 | `CutoffExtractRequest` 默认后 5 天、`exclude_closing` | 现 335 |
| `services/sampling_enhanced_service.py` + router | 改 | cutoff-test 返回凭证键 / 指纹、`exclude_closing`、可选排除已抽 | 现 420 |
| `services/l8_financial_expenses_service.py` + router | 改 | 截止提取：鉴权、当前账套、科目映射、统一窗口与判定 | — |
| `services/voucher_sampling_jobs.py` | 改 | 确认任务按预检指纹取回分录写入；单表重新预检替换结果行 | 现 137 |
| `services/voucher_sampling_batch_undo.py` | 新 | 按批次撤销：逐表判最新、删本批次未核对行、标日志撤销、软删投影 | ≤ 200 |
| 前端 `VoucherSamplingLedgerDialog.vue` | 改 | 「撤销本次一键抽凭」、「打开底稿」「查看凭证」、改名「刷新全部抽凭」 | 现 573 |
| `services/voucher_sampling_exclusion.py` | 改 | 扣除 `released_line_fps`；截止表同时读 `cutoff` 类日志 | 现 183 |
| `services/voucher_sampling_ledger_delete.py` / `voucher_sampling_ledger.py` | 改 | 删除时追加 `released_line_fps`；正向台账扣除 | 现 174 / 465 |
| `routers/cutoff_sampling.py` 登记段 | 改 | `cutoff` 类填充也登记 `sampled_vouchers` | — |
| `services/voucher_sampling_ledger_match.py` / `_evidence.py` | 改 | 规则回退金额不判一致；大模型改走 `chat_completion_result` | 现 243 / 311 |
| `data/workpaper_evidence_requirements.json` | 改 | 一键抽凭涉及的底稿编码加凭证影像（建议级） | — |
| `services/evidence_readiness.py` | 改 | 凭证类声明有逐笔缺口时加不阻断提示 | 小改 |
| `services/partner_service.py` | 改 | 签字就绪检查加「凭证影像（提示）」项，不计入 `all_passed` | 小改 |
| 前端 `BatchVoucherSamplingDialog.vue` | 改 | 方式切换、每表参数列、预检样本展开、种子、工作量与 ×0.5/×1/×1.5 | 现 542；新内容抽子组件 |
| 前端 `voucher-sampling/BatchPlanEditor.vue` | 新 | 单表参数编辑（含截止五项） | ≤ 300 |
| 前端 `voucher-sampling/BatchPreviewSamples.vue` | 新 | 单表样本明细与依据 | ≤ 250 |
| 前端 `useCutoffAutoSampling.ts` / `cutoffJudgment` | 改 | 默认 5/5、截止日默认项目期末、`exclude_closing`、两按钮同一判定 | 现 681 |
| 前端 `useCycleCutoff.ts` | 改 | criteria 加 `excludeClosing`；自动提取后经 `cutoff-fill` 留痕 | 现 945 |
| 前端 `useK8Cutoff.ts` + K8 两页签 | 改 | 前后两个天数、去写死日期、文案 | — |
| 前端 D4-17/18、L8-5 页签 | 改 | 保存窗口参数；L8 传新参数 | — |
| 前端 `voucherCheckFill.ts`、`VoucherRowMetaCell.vue` | 改 | 白名单 `why`、显示原因 | 现 862 / 60 |
| 前端 D2 / D7 / F3 / F4 / L8-5 抽凭页签 | 改 | 补挂 `VoucherRowMetaCell` | — |
| 前端 `WpSamplingMethodologyBar` 数据源 | 改 | 一键抽凭写入后可显示（实施时先查它读哪里） | — |

## 4. 关键流程

### 4.1 `run_plan`（单表）

1. 解析规则 → `kind`；读参数（请求 `plan`，缺省用规则默认）。
2. 组总体条件：科目（规则子科目优先）、方向（规则 > 目标）、期间（本期 / 期后 / 截止窗口；截止表读 4.3 的参数）、结转排除、金额下限；`kind=anchored` 再加「只取锚点行往来单位的凭证」（`anchor_voucher_keys` → `include_voucher_keys`），锚点行没有往来单位时直接空抽并说明。
3. 统计总体：`population_stats` 用同一组条件一次查出笔数、金额、≥阈值的笔数与金额、第 k 大金额（不能复用第一段 `voucher_extract` 的 stats：那一段带了金额下限，只是关键项目的统计）。已抽排除与 `voucher_extract` 同口径（`collect_exclusions`）。
4. 阈值：有实际执行的重要性（`materiality.performance_materiality`，按项目 + 年度取最新未删除）→ `PM × key_ratio`；没有 → 总体金额前 `key_top_n` 笔的最小金额；`key_cap` 内取不下 → 抬到第 `key_cap` 大金额（新查询：按金额降序取第 k 行）。`kind=walkthrough` 不设阈值；`kind=large` 只做第一段。
5. 第一段：`specific_item(threshold)`，原因 `key`。
6. 第二段：剩余笔数 `rest_rows` → 默认笔数查样本量表 × `scale`（用户填了就用用户的）；`method` 抽样，`amount_max = threshold - 0.01`，原因 `mus` / `random`；`kind=cutoff` 的原因记 `cutoff`。
7. 总体 ≤ `full_check_max` → 一次 `specific_item(0)` 全取，原因 `full`。
8. 合并两段，按分录指纹去重，返回样本 + `plan_resolved`。
9. 年审口径（只抽剩余期间 / 全年扣除预审）对两段都生效：两段都经 `voucher_extract`，`final_population_mode` 原样传入；`population_stats` 用同一窗口和排除。

### 4.2 列表接口 `GET /batch-targets` 新增

每表：`rule{kind, label}`、`defaults`（规则默认参数）、`last_plan`（最近一条未撤销一键抽凭日志的 `plan`）、`cutoff_params`（截止表：从 criteria 键读，读不到给默认）、`post_data`（期后表：项目有没有资产负债表日后分录，一次查询按项目算）。期后表没有期后分录时 `population_status = "no_post_ledger"`，`ready = false`。

### 4.3 截止参数读写

- 读：`criteria_key` 的 remark JSON → 统一为 `CutoffParams`；`k8` 格式只有 `sampleDays` 时前后都取它；截止日取 `cutoff_date_key` 或 criteria 里的 `cutoffDate`，都没有用项目 `audit_period_end`。
- 写：确认写入成功的截止表，把本次参数合并写回 criteria 键（只改窗口相关字段，其他字段原样保留），经 `ChecklistResponseWriter`。

### 4.4 结转凭证排除

```sql
NOT EXISTS (SELECT 1 FROM tb_ledger c
            WHERE c.project_id = l.project_id AND c.dataset_id = l.dataset_id
              AND c.company_code IS NOT DISTINCT FROM l.company_code
              AND c.voucher_date = l.voucher_date
              AND COALESCE(c.voucher_type,'') = COALESCE(l.voucher_type,'')
              AND c.voucher_no = l.voucher_no
              AND (c.account_code LIKE :p0 OR ...))
```

结果统计里带 `closing_excluded`（同条件不排除时的笔数减排除后的笔数，只对截止表算）。实施时在华氏 12 月窗口上看执行计划，必要时补索引迁移（先确认现有索引）。

### 4.5 截止判定统一

前端新增一个函数 `cutoffStatusOf(voucherDate, documentDate, cutoffDate)`：两侧都有 → 分处截止日两侧为「可能跨期」否则「正常」；缺单据日期 → 「待补单据日期」。`triggerExtraction` 与 `triggerCutoffFetch` 都用它；`CutoffStatus` 类型加「待补单据日期」。L8 后端提取同口径：没有单据日期时 `is_cross_period=false`、`cutoff_status="待补单据日期"`。

## 5. 验证

- 单元：规则解析与守卫、样本量表分档、阈值三种来源与抬阈值、两段不相交、截止参数三种格式读写、结转子句、截止判定函数、行样式不预填结论。
- 真库（陕西华氏，外层事务回滚，事后核对日志条数不变）：按规则预检 40 张表；截止表样本全在窗口内且无结转凭证；E1 大额检查样本全部 ≥ 阈值；F2-33 全借、F2-34 全贷；K1 含全部关键项目；期后表为「需导入期后序时账」；重药安徽阈值被抬高并提示；四川物流（无重要性）按金额前 N 笔。
- 回归：抽凭 / 截止 / 台账 / 证据相关测试对干净 HEAD worktree 做失败集合差集，新增红 0。
- 浏览器（华氏，测试后按备份还原）：一键抽凭改参数 → 预检看样本 → 确认 → 底稿「来源」列显示原因、方法学条有内容；I2-13 页面改窗口后一键抽凭沿用；签字就绪页看到凭证影像提示且不阻断。

**2027-01-01 补注（spec voucher-sampling-batch-hardening R13）**：上节「截止表共 10 张」是设计时的口径。落地后一键抽凭目录里的截止表不止这 10 张（含各循环已登记的截止页签），以 `BATCH_TARGETS` 里 `kind=cutoff` 的现扫为准，不回改上表。期后空窗的用户可见文案已改为「期后序时账要与本年一起导入」（期后分录与本年同一套序时账导入，不是另开次年账套）。`POST /batch-run`、`POST /batch-preview` 已下线，预检与写入只走 `/batch-jobs`。

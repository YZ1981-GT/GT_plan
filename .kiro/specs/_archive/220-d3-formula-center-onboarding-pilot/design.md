# D3 公式中心接入试点 · 设计

## Overview

本设计只写「怎么做」，需求见 requirements.md（R1~R11）。按接入指南九步走，每步结束把指南没写 / 写错 / 不够照做的地方记进「指南勘误」（G 编号），最后一批回改指南。分三批交付：

- **批 1 迁移与对账**：前端页签前置修正、生成器配置、标签迁移、`d3.json`、新旧目录对账。对账报告**停下请用户确认**后才进批 2。
- **批 2 接入与退役**：科目登记、第一档值绑定、第二档两项写入方记录与对拍夹具、守卫改写（含后端实现条目判据）、旧目录退役与开关、真库与浏览器实测。
- **批 3 指南回改**：按勘误表逐条改指南，写入「接入分两档」，第七节 D3 改为已接入；PR 合入 dev1.0。

D3 档位：第一档全做；第二档只做 B1（D3-2 三列合计）、B2（性质与账龄合计差额），理由见「第二档取舍」。

## 现状 grep 确认（2026-12-14，HEAD = origin/dev1.0 = 50d6346f1）

| 事项 | 现状 | 对设计的影响 |
|---|---|---|
| 工作区 | dev1.0；他会话未提交：`meta_parity_skeleton.py`（新增 `source_identifier_problems`「说明正文不露标识符」判据，+34 行）、`FormulaManagerDialog.vue` / `FormulaHubPanel.vue`（PR #38 布局）、memory、上一 spec tasks、D1 修复方案文档 1 行 | 骨架改动须等该会话提交后在其之上做（C7）；其余文件本 spec 不碰 |
| 静态目录 | `CATALOG["D3"]` 在 `wp_surfaced_d.py` 本文件（不像 D2 在伴生模块，G17），9 张表 30 条：D3-1 8、D3-2 5、D3-3 2、D3-4 7、D3-5 1、D3-6 2、D3-7 3、附注上市 1、附注国企 1；计算 16 / 取数 9 / logic_check 5（与指南 9 / 30 一致） | 两版附注各写一条、内容相同，迁成一条 `@sheet 附注上市, 附注国企`，对账行数预期变化见 C3 |
| 「无计算」与共用 | `D3_NO_COMPUTATION_SHEETS={"D3A": …}`、`D3_SHARED_SHEETS={"附注国企":"附注上市"}`；前者另被 `test_d0_surfaced_catalog_exemption.py` import | 照 D2：前者搬进守卫模块、D0 守卫改取别名；后者留原处供实例服务读 |
| 旧目录说明里的非前端标识符 | D3-3「已审批调整带入明细」来源列 `formula_hub`、说明「后端统一刷新时带入（d3_adjustment_bringin）」；D3-4「借贷差异」说明含 `d3_analysis_totals`；D3-1 变动率说明句中两个函数名 | D3-3 那条无前端挂点（G6，C2）；句中标识符与并发会话的新判据冲突（G14） |
| 前端模块 | `useD3*.ts` 23 个、`d3*.ts` 9 个（含 `d3SheetLabels.ts`、`d3AdjudicationModel.ts`）、`d3/` 下 14 个 ts / vue、宿主 `GtD3PrepaidAccounts.vue`；D3 引用的跨循环共用模块 `natureAgingDiff.ts`（F1 也用）、`templateChangeRate.ts`（全循环） | `scan_globs` 照 D2 五条；共用模块不进扫描范围（C2） |
| 页签标签表 | `d3SheetLabels.ts` **已存在**且已导出 `D3_SHEET_LABEL_MAP`（11 键，首键是主入口 `D3: 'D3'`）、`D3_INDEX_ROWS`、`D3_PROC_INDEX_SHEET_MAP`、`resolveD3SheetLabel`；文件 CRLF、每行之间空一行 | 复用，删主入口键（G2，C1） |
| 前端页签归一 | 不在 `d3Constants.ts`，在 `composables/useD3SheetRouting.ts` 的 `resolveD3SheetCode`：先 `isSkipWorkpaperSheet` → skip，空 → D3，含「目录」→ directory，主入口 → D3，尾部 `D3A` / `D3-n` → 编码，附注含「国企」/「上市」，再按关键字兜底，否则原名 | 后端移植须连 skip 判定一起移（G1）。**缺陷**：标签表默认名「附注披露信息（国有企业）」含「国有」不含「国企」，路由返回原名而非 `附注国企`（`resolveD3SheetLabel` 认「国有」、D2 路由也认）（G4，C1） |
| 宿主页签集合 | `KNOWN_HTML_SHEETS = {'directory','D3','D3A','D3-1'…'D3-7','附注上市','附注国企'}`（目录键是 `directory`，D2 是 `目录`） | 派生写法按宿主现有集合（G3） |
| 页签清册 | Host_WP 的 render-config 顶层 `sheets` 11 页：底稿目录、D3A、D3-1~D3-7、附注（上市公司）、附注（国企）；**没有**页面自带页签 | `own_node_sheets = ()`；指南第二节缺「查页签清册」一行（G15） |
| 值来源（Host_WP，只读 SQL） | 58 条（指南写 62）：`D3-adj` 37（按性质 4 行 + 按账龄 4 行的 `prior/current-unadj`、`-aud`，`nature-total` / `aging-total` 的 `-aud`；`-aje` / `-rje` 只在非 0 时有，本项目仅 `nature-other:current-aje`）、`D3-det-rows` 19（`total:E,Q`；`nature-{4}:E,Q`，F/G/R/S 非 0 才写；`aging-{段 key}:agingAudited,agingPrior`，无合计行）、`D3-ana-tb-debit-total` / `-credit-total` 各 1 | 第一档只绑「总会写」的字段（G10，C5） |
| 写入方 | `d3_value_sources.detail_records` / `aging_records` / `adjudication_records`；aje / rje / F / G / R / S 为 0 时 `continue`；标签由写入方拼中文（`_FIELD_LABELS` 缺 O） | 绑定全部 `labels_source=False`；B1 补 O 标签 |
| 后端同口径函数 | `d3_adjudication.totals`（前端 `readD3AdjudicationModel` 移植，夹具 `d3_adjudication_parity.json` 前后端对拍，含 `detailTotal`、`agingGap`）；`d3_detail_seed.recalc_row`（前端 `recalcRowFormulas` 移植：H / O / Q / T） | B1、B2 复用，不新写口径 |
| 推送与告警 | `tier_a._HUB_NOTE_MAIN["D3"]`；`d3_note_main.warnings(entries, tb_rows, segments=())` 推送路径**不传账龄段**；`tb_gap` 按「按性质合计」比试算表 | 页面试算表差异按「按账龄合计」比 ⇒ 同名勾稽口径不同，D3 不做勾稽（G9、G12） |
| 页面上有、旧目录没有的计算 | `useD3Adjudication.trialBalanceDiff`（按账龄合计期末审定 − 试算表数）、`trialBalanceDiffPrior`（期初，未取数为 null），页面「试算平衡表差异」两行 | 候选新增条目，单列对账（G8，C3） |
| 文字与代码 | 「性质≠账龄差额」公式写「≥ 0.01 → 提示」，代码 `Math.abs(diff) < 0.005` 不提示 | 迁移逐字保留，对账报告列出请用户定（C3） |
| 既有守卫 | `test_d3_surfaced_catalog_parity.py` 278 行：四条判据 + `FORMULA_PIN` 24 条（文件 + 符号 + 片段）+ `REMOVED_SYMBOLS` + `test_detail_end_balance_starts_from_unadjusted_not_audited` | PIN 片段原样归到 id；两个专有判据保留（G16） |
| 公式中心现状 | Host_WP 的 `GET /formulas` surfaced 30 条（行次 D3-1 10 含两条附注），首次请求 364 ms（冷） | 对账与性能基准在任务 1 采集 |
| 接线 / 行数 | `wp_formula.py` 1534 行 = 上限；D3 走 `CYCLE_SHEET_FORMULAS` 分支 | 不改，登记即接入 |
| 开关 | `FORMULA_INSTANCE_SUBJECTS` 默认 `"D1,D2"` | 退役同批改 `"D1,D2,D3"` |

## Architecture

```mermaid
flowchart LR
  subgraph 前端
    L[d3SheetLabels.ts\n去主入口键] --> G
    R[useD3SheetRouting\n认「国有」] -.移植.-> SR
    T[D3 composable JSDoc] --> G
    DF[d3FormulaDeclarations.ts\n后端实现条目] --> G
    PF[对拍夹具生成器 D3 段] --> FX[(formula_meta_value_parity_d3.json\nd3_sheet_code_parity.json)]
  end
  G[gen_formula_meta.py\nCONFIGS D3] --> M[(d3.json)]
  REG[SUBJECTS D3] --> I[formula_instance]
  SR[d3_formula_instance\nresolve_d3_sheet_code] --> REG
  B[d3_value_bindings\n第一档 + B1/B2 + REALTIME] --> REG
  W[d3_value_sources\n+ H/O/T 合计 + 性质账龄差额] --> P[(formula_value_provenance)]
  M & P --> I --> API[GET /formulas]
  SK[meta_parity_skeleton\n+ 后端实现条目判据] --> GD[D3 守卫]
  FX --> GD
```

## Components and Interfaces

### C1 页签标签表与页签解析（R1）

- `d3SheetLabels.ts`：删 `D3: 'D3'` 一行。消费方 `resolveD3SheetLabel` / `getSheetNameFromD3Code` 对未命中的 code 回退返回 code 本身，`'D3'` 结果不变；`cycleProcedureSheets.ts` 只取 `D3A`。其余导出不动，行尾保持 CRLF。
- `useD3SheetRouting.ts`：附注国企判定改为「含附注且（含国企或国有）」，与 `resolveD3SheetLabel`、D2 一致（Q2）。
- 宿主 `KNOWN_HTML_SHEETS` 改为 `new Set(['directory', 'D3', ...Object.keys(D3_SHEET_LABEL_MAP)])`，集合与原 12 项相等。
- 前端用例（`__tests__/useD3SheetRouting.spec.ts` 增补）：键与顺序钉死、每个默认名经路由回到自己的键、宿主集合相等。
- 后端 `formula_hub/d3_formula_instance.py` 只含 `resolve_d3_sheet_code`（逐行移植路由，含 `workpaperSkipSheets` 判定所需常量；JS `$` → `\Z`、`\d` → `re.ASCII`）。用例照搬前端表 + 交叉语言夹具（P1）。

### C2 生成器配置与标签迁移（R2）

- `CONFIGS["D3"]`：`scan_globs` = `composables/useD3*.ts`、`composables/d3*.ts`、`d3/**/*.ts`、`d3/**/*.vue`、`GtD3PrepaidAccounts.vue`；`sheet_labels_file` = `d3SheetLabels.ts`；`sheet_map_name = "D3_SHEET_LABEL_MAP"`；`expands=()`；输出 `d3.json`。先 `--write` 空生成物。
- 迁移脚本 `tmp_d3_formula_onboarding/d3_tag_draft.py` / `d3_tag_apply.py`（照 D2 14.2）：`@formula` / `@name` / `@category` / `@source` 逐字取旧目录，`@order` 按表内顺序 10、20…，`@owner` 只在旧来源 ≠ 所在文件名时写。只加注释、保留 CRLF。
- 挂点表（id 前缀省略 `d3-`；同一函数多条在同一注释块写多组）：

| 表 | 条目 | 挂点（文件 · 声明） | id |
|---|---|---|---|
| D3-1 | 审定数 / 合计 / 变动额 / 变动率 | `useD3FormulaEngine` · `calcAuditedAmount` / `calcSubtotal` / `calcChangeAmount` / `calcAdjudicationChangeRate` | `1.audited` `1.total` `1.change-amount` `1.change-rate` |
| D3-1 | 按款项性质 / 按审定账龄从 D3-2 聚合 | `useD3CrossSheet` · `natureAggregation` / 账龄聚合 computed | `1.nature-from-d3-2` `1.aging-from-d3-2` |
| D3-1 | CAS14 合同负债提示 | `useD3Adjudication` · `contractLiabilityWarning` | `1.contract-liability-hint` |
| D3-1 | 性质≠账龄差额勾稽 | `useD3Adjudication` · `crossValidationWarning`，`@symbol natureAgingDiffWarning`、`@owner natureAgingDiff` | `1.nature-aging-diff` |
| D3-1 | （候选新增）试算平衡表差异 期末 / 期初 | `useD3Adjudication` · `trialBalanceDiff` / `trialBalanceDiffPrior` | `1.tb-diff` `1.tb-diff-prior` |
| D3-2 | 行内四列重算 / H / O / Q / T | `useD3Detail` · `recalcRowFormulas`；`useD3FormulaEngine` · `calcPriorAudited` / `calcEndBalance` / `calcEndUnadjusted` / `calcEndAudited` | `2.recalc-row` `2.prior-audited` `2.end-balance` `2.end-unadjusted` `2.end-audited` |
| D3-3 | 借贷平衡校验 | `useD3Adjustment` · `checkBalance` | `3.debit-credit-balance` |
| D3-3 | 已审批调整带入明细 | `d3FormulaDeclarations.ts`（后端实现条目，C7） | `3.approved-adjustment-bringin` |
| D3-4 | 借方 / 贷方分拆合计 | `useD3FormulaEngine` · `calcSubtotal` | `4.debit-split-total` `4.credit-split-total` |
| D3-4 | 借贷差异 / Top5 / 集中度警告 | `useD3Analysis` · 差异行声明 / `computeTop5` | `4.split-diff` `4.top5` `4.concentration-warning` |
| D3-4 | Top5 变动额 / 变动比例 | `useD3FormulaEngine` · `calcChangeAmount` / `calcChangeRate` | `4.top5-change-amount` `4.top5-change-rate` |
| D3-5 / D3-6 | 导入长期行 / 导入关联方行 | `useD3CrossSheet` · `longTermRows` / `relatedPartyRows` | `5.long-term-import` `6.related-party-import` |
| D3-6 | 关联方期末余额 | `useD3FormulaEngine` · `calcRelatedPartyEndBalance` | `6.related-party-end-balance` |
| D3-7 | 异常率 / 跨期疑点 / 期后结转聚合 | `useD3VoucherCheck` · `computeAnomalyRate` / `shouldMarkCrossPeriod`；`useD3CrossSheet` · `postPeriodSettlementSync` | `7.anomaly-rate` `7.cross-period` `7.post-period-by-customer` |
| 附注 | 附注披露金额 | `useD3CrossSheet` · `adjudicationForDisclosure`，`@sheet 附注上市, 附注国企` | `note.disclosure-amounts` |

「账龄聚合 computed」「差异行声明」的确切声明名在任务 3.2 读源码确定，挂不上的才进声明文件并登记理由。

### C3 对账与新增条目（R3）

- `tmp_d3_formula_onboarding/d3_reconcile.py`：旧目录输出（照抄 `wp_formula` 静态分支）vs `d3.json` 经 `static_entries`（临时 SubjectSpec 带 `D3_SHARED_SHEETS`）的输出，比七字段与全册顺序；自检脚本做四种篡改各报红。
- 预期差异（逐条在报告里写原因，不预设结论）：①两版附注合并为一条后输出行数 30 → 29 或 sheet_codes 形状变化（以实测为准）；②后端实现条目的 `formula_source`。
- 扫漏：一次性脚本列 D3 composable 导出的 computed / 函数中被页面使用、又没被任何条目 `symbol` 引用者，人工判定后列为候选新增条目（已知 `trialBalanceDiff` / `trialBalanceDiffPrior`）。新增条目单列（同 D2 截止测试），文字由实施者按代码口径写、请用户复核。
- 文字与代码差异单列：「性质≠账龄差额」阈值（Q5）；并发会话的说明正文判据若已入库，列出句中标识符条目与建议改法（G14），迁移时不改。
- **停下请用户确认**：差异清单、候选新增条目、Q5。

### C4 科目登记、开关与退役（R4）

- `SUBJECTS["D3"]` = `sheet_resolver="…d3_formula_instance:resolve_d3_sheet_code"`、`shared_sheets="app.routers.wp_surfaced_d:D3_SHARED_SHEETS"`、`bindings="…d3_value_bindings:SUBJECT_BINDINGS"`、`check_producer=None`、`item_prefixes=("D3-",)`、`expand_plugins=()`、`facts_loader=None`、`own_node_sheets=()`。
- 退役同批：删 `wp_surfaced_d.CATALOG["D3"]`；`D3_NO_COMPUTATION_SHEETS` 搬进守卫（D0 守卫取别名）；`FORMULA_INSTANCE_SUBJECTS` 默认 `"D1,D2,D3"`；grep `CATALOG["D3"]` / `CYCLE_SHEET_FORMULAS["D3"]` 只剩文档。

### C5 值绑定（R5、R6）

`d3_value_bindings.py`（照 D2，只依赖标准库与 `formula_value_bindings`），全部 `labels_source=False`。第一档（已有记录，以任务 1 的 `d3_keys.txt` 为准）：

| id | 条目 · 行 · 字段 | 形状 |
|---|---|---|
| `d3-1.audited`、`d3-1.nature-from-d3-2` | `D3-adj` · `nature-{fixed-asset-sales,land-use-right,contract-invalid,other}` · `prior-aud` / `current-aud` | 固定行 8 段（账龄行随项目账龄配置变，不登记固定行） |
| `d3-1.total` | `D3-adj` · `nature-total` / `aging-total` · `prior-aud` / `current-aud` | 4 段 |
| `d3-1.aging-from-d3-2` | `D3-det-rows` · `aging-*` · `agingAudited`、`agingPrior` | 逐行（无合计行，前缀通配安全） |
| `d3-1.contract-liability-hint` | `D3-adj` · `nature-other` · `current-aud` | 单值（「其他」类期末审定，判定 >0 在页面） |
| `d3-2.end-unadjusted` | `D3-det-rows` · `total` · `Q` | 单值 |

不绑：`-aje` / `-rje` / F / G / R / S（为 0 不写，固定段会时有时无）；`D3-det-rows` `E` 合计（无对应条目）；`D3-ana-tb-*-total`（只是「借贷差异」右侧）。

第二档：

| id | 新记录（写入方） | 形状 |
|---|---|---|
| `d3-2.prior-audited` / `d3-2.end-balance` / `d3-2.end-audited` | `D3-det-rows:total:H` / `:O` / `:T` | 单值 |
| `d3-2.recalc-row` | 上三条 + 已有 `total:Q` | 4 段 |
| `d3-1.nature-aging-diff` | `D3-adj:cross-check:current-diff` | 单值 |

其余 id 全部进 `REALTIME`，理由分三类（页面计算 / 页面勾稽或判定 / 页面取数带入）并点名具体原因（如「右侧分拆合计后端未读」「后端实现、无前端值」）。

### C6 写入方 B1 / B2（R6）

- B1：`detail_records` 在 `total` 循环后追加 H / O / T 合计：逐行用 `d3_detail_seed.recalc_row` 的同口径重算后求和（与页面 `recalcRowFormulas` 同序相加）；任务先核对页面 D3-2 合计行取的是重算值还是存储值，按页面口径定，结论写进任务备注。`_FIELD_LABELS` 补 `"O": "期末余额"`。算出 0 也写。
- B2：`adjudication_records` 末尾追加 `cross-check:current-diff` = 按性质合计期末审定 − 按账龄合计期末审定（同一 `model`），原子为两侧合计的值键，标签「D3-1 审定表 · 按性质合计 − 按账龄合计 · 期末审定」。
- 清理：D3 记录经 `d2_value_sources.save` 按底稿整批替换，新键无需另登清理前缀（任务核实；若按前缀清理则登记）。
- 对拍夹具：`generateFormulaMetaParityFixture.spec.ts` 加 D3 段，用页面调用的纯函数（`recalcRowFormulas`、`readD3AdjudicationModel`）对 fast-check 生成的明细行算期望，写 `formula_meta_value_parity_d3.json`（排序、LF、无时间戳，登记 `eol=lf`）；后端 `test_d3_meta_value_parity.py` 逐值断言。

### C7 守卫与后端实现条目（R8）

- 骨架新增 `backend_owned_problems(meta, registry)`：`BACKEND_OWNED = {id: ("模块:属性", 理由)}`，判 importlib 可解析、理由非空、id 在元数据里且其 `owner` 以 `backend:` 开头；`cited_symbol_problems` / `owner_problems` 跳过这些 id。声明文件条目写 `@owner backend:app.services.formula_hub.d3_adjustment_bringin`、`@symbol plan`（Q1）。
- 并发：骨架工作区有他会话改动（`source_identifier_problems`）。任务开始前 `git diff` 确认已提交；未提交则等，不在其上叠改。
- D3 守卫改写照 D2 15.2：`SubjectGuardConfig(subject="D3", sheet_tab=SHEET_TAB, host=HOST, shared_modules=SHARED, cross_table_containers=…, no_computation=D3_NO_COMPUTATION, shared_sheets=D3_SHARED_SHEETS, declaration_file="…/d3FormulaDeclarations.ts")`；`FORMULA_PIN` 24 条片段按 id 归位并补公式侧片段，新钉 `natureAgingDiff` 0.005、`computeTop5` 0.5、变动率 0.3；`REMOVED_SYMBOLS` 判据改查元数据 formula / source / symbol / owner；O 列起算判据改读元数据条目 `d3-2.end-balance`。

### C8 真库与浏览器（R9）

脚本 `tmp_d3_formula_onboarding/reconcile_d3.py`（照 D2 `reconcile_d2.py`）：写前备份 Host_WP 全部 checklist 键（含「原来无」标记）→ 重建离屏执行器产物（D3 前端标签改动后）→ 统一刷新 → 比「绑定中有记录的 id」与「公式中心带值的 id」→ `GET /formulas` 5 次中位 → D3 告警与改前逐字比 → D1 / D2 底稿四项对账。本 spec 不写测试数据（58 条已覆盖绑定所需），若某绑定在 Host_WP 无记录则先查原因再定是否填数。浏览器：Playwright 打开 `http://127.0.0.1:3030` 与 `http://192.168.20.60:3030`，逐表核对条目数、值、说明悬浮、来源列、下钻。

### C9 指南回改（R10）

批 3 按「指南勘误」表逐条改 `formula-center-subject-onboarding-guide.md`；新增一节「接入分两档」（定义、必做项、验收口径、D1 / D2 / D3 档位）；第七节 D3 行改为已接入并写数字。勘误不改的写理由。

## Data Models

| 对象 | 变化 |
|---|---|
| `formula_meta/d3.json` | 新增，约 31~32 条（30 旧条目合并附注 + 候选新增，以用户确认为准） |
| `formula_value_provenance` | Host_WP 新增 4 键：`D3-det-rows:total:H/O/T`、`D3-adj:cross-check:current-diff` |
| `SUBJECTS` / `FORMULA_INSTANCE_SUBJECTS` | 加 D3 |
| 夹具 | 新增 `formula_meta_value_parity_d3.json`、`d3_sheet_code_parity.json` |

无表结构变化，不需要迁移（R11.6）。

## 第二档取舍（设计阶段 ROI 判断）

候选只取「后端已有同口径函数、两侧都有数」的项；改动文件数含测试与夹具。

| 编号 | 项 | 改动文件 | 收益 | 风险 | 结论 |
|---|---|---|---|---|---|
| B1 | D3-2 H / O / T 列合计（4 个 id：行内四列、H、O、T） | `d3_value_sources.py`、`d3_value_bindings.py`、对拍生成器 D3 段、夹具、`test_d3_meta_value_parity.py`（5） | 4 个 id 有值；D3-2 是全科目数据枢纽，合计常被核对 | 低：`recalc_row` 已是 `recalcRowFormulas` 移植；页面合计口径（重算 / 存储）任务先核对，夹具兜底 | **做** |
| B2 | 性质≠账龄差额值记录（1 个 id） | 同上文件，夹具共用（+0） | logic_check 条目显示差额，非 0 即可见 | 低：两侧合计已由 `d3_adjudication_parity.json` 前后端对拍 | **做** |
| C1 | 勾稽 `d3.tb_gap`（D3-1 与试算表核对） | `d3_note_main.py`、登记、绑定、新增条目、引擎级用例（5+） | 公式中心显示试算表核对徽标 | 高：页面按「按账龄合计」比、后端按「按性质合计」比，两者在交叉核对不通过时结论相反，会误导 | 不做，`d3-1.tb-diff*` 登记 REALTIME 并写口径差异 |
| C2 | 性质≠账龄做成勾稽 | `tier_a` 或勾稽签名改动 | 徽标 | 中：推送路径不带账龄段，需改通用接口 | 不做，改走 B2 值记录 |
| C3 | CAS14 判定型勾稽 | `d3_note_main.py`、登记、用例（3+） | 徽标「不一致」 | 低，但收益小：第一档已绑「其他」类金额 | 不做 |
| B3 | D3-4 借 / 贷分拆合计与借贷差异（3 个 id） | 新写 D3-4 分拆行解析 + 写入方 + 夹具（4+） | 3 个 id 有值 | 中：后端无现成读取函数，要新写口径 | 不做，REALTIME「分拆行后端未读」 |
| B4 | D3-1 变动额 / 变动率 | 写入方 + 夹具（3） | 2 个 id；页面由两个已记录审定值算出 | 低 | 不做，收益低 |
| B5 | D3-5 / 6 / 7 检查表值 | `checklist_value_sources` D3 规格（4+） | 6 个 id | 中：违背既有「D3 检查表层不接」决定 | 不做 |

D3 本期覆盖（目标）：约 31 条中值绑定 11 个 id（第一档 6 + 第二档 5），勾稽绑定 0，其余进 REALTIME。

## 指南勘误（G 编号；批 3 回改，实施中新发现的追加到本表）

| 编号 | 指南位置 | 现象（D3 实查） | D3 的处理 | 指南改法 |
|---|---|---|---|---|
| G1 | 二「前端页签名归一」 | D3 归一函数在独立模块 `useD3SheetRouting.resolveD3SheetCode`，返回 skip / directory / 主入口 / 原名透传，依赖 `workpaperSkipSheets` | 连 skip 判定一起移植 | 改为「从宿主 `currentSheet` 的计算处找归一函数」，列出非编码返回值要一并移植 |
| G2 | 三·第 2 步「新建标签表」 | `d3SheetLabels.ts` 已存在、同名导出、含主入口键、另有其他导出 | 复用；删主入口键（回退等值） | 补「已存在时复用；主入口 / 目录键删掉并核消费方回退；其他导出不动」 |
| G3 | 三·第 2 步宿主派生示例 | 宿主目录键是 `directory` 不是 `目录` | 按宿主现有集合派生 | 示例改为「按宿主现有集合派生并断言前后相等」 |
| G4 | 三·第 4 步页签解析用例 | 标签表默认名「（国有企业）」不被路由认 | 修路由认「国有」 | 加必做用例「每个默认名经前端归一回到自己的键」（D2 做了、指南没写） |
| G5 | 三·第 1 步声明文件 | 共用模块（`natureAgingDiff`、`templateChangeRate`）里的函数被引导去声明文件 | 挂本科目调用点，`@symbol` / `@owner` 指共用函数与模块 | 写「优先挂本科目调用点」，声明文件降为最后选择 |
| G6 | 三·第 1 步 | 后端实现条目（来源 `formula_hub`）无前端挂点，owner 判据无法通过 | 声明文件 + `@owner backend:…` + 骨架后端判据 | 新增「后端实现条目」小节与 `BACKEND_OWNED` 登记 |
| G7 | 三·第 1 步「从静态目录迁」 | 旧目录两版附注各写一条相同条目 | 合并为一条两页签，对账单列行数变化 | 写明这种情况与对账预期 |
| G8 | 三·第 8 步对账 | 「表全覆盖」只查表有条目，查不出表内漏登（D3-1 试算表差异） | 迁移时做扫漏，新增条目单列请确认 | 第 1 步加「扫漏」步骤与脚本思路 |
| G9 | 三·第 6 步 | 勾稽签名 `(entries, tb_rows)` 不带项目事实；推送路径 D3 附注取数不传账龄段 | 按账龄的勾稽改走值记录或 REALTIME | 写明限制与两种替代 |
| G10 | 三·第 5 步、六「全零不记录」 | 写入方对调整列为 0 不写，固定段会时有时无 | 只绑总会写的字段 | 第 5 步加「绑定前先读写入方的跳过条件」 |
| G11 | 七 D3 行 | 值来源写 62，现扫 58；接入后状态 | 现扫为准 | 更新数字与状态 |
| G12 | 二「既有勾稽 / 告警」 | 页面与后端同名核对口径不同（按账龄 vs 按性质） | 不做勾稽 | 「Check_Producer 能复用哪些取数」前加「先比两侧口径」 |
| G13 | 全文 | 没有「接入分两档」 | 本 spec 第一档全做、第二档 B1 / B2 | 新增一节 |
| G14 | 三·第 1 步 / 五 | 并发会话新增「说明正文不露标识符」判据；旧目录说明句中有函数名 | 迁移逐字保留，对账后单列整理 | 写「先逐字迁、对账确认后再整理说明」 |
| G15 | 二 | 没有「页签清册」核对行（D2 到 14.2 才发现清册缺截止测试）；render-config 无 `data` 信封，页签在顶层 `sheets[].sheet_name` | 现状核对已查 | 加一行与取法 |
| G16 | 三·第 7 步 | 「本文件只留数据表与用例外壳」与科目专有判据（D3 `REMOVED_SYMBOLS`、O 列起算）冲突 | 保留专有判据 | 改为「科目专有判据保留，改读元数据」 |
| G17 | 三·第 9 步退役 | D3 目录在 `wp_surfaced_d.py` 本文件，不是伴生模块 | 删本文件 `CATALOG` 的 D3 键 | 写「目录可能在伴生模块或本文件」 |

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: 页签解析前后端一致

*For any* 页签名（由中文前缀、可选编码 `D3A` / `D3-n`、关键字、附注与上市 / 国企 / 国有、跳过页名、空白与尾随空格组合生成），后端 `resolve_d3_sheet_code` 的结果 SHALL 等于前端 `resolveD3SheetCode` 的结果（前端生成夹具、后端重放）。

**Validates: Requirements 1.4, 1.5**

### Property 2: 新增值来源与页面真函数一致

*For any* D3-2 明细行集合（性质取四类或类外、各金额列含 0 与负数、账龄段任意）与账龄段配置，写入方新增的 H / O / T 合计与性质账龄差额 SHALL 等于页面真函数（`recalcRowFormulas` 求和、`readD3AdjudicationModel` 两合计相减）按两位小数的结果；全零输入也产出记录且值为 0。

**Validates: Requirements 6.1, 6.2, 6.3**

### Property 3: 写入方只追加

*For any* remarks（明细、审定表手工格、试算表数、账龄段任意），改动后 `d3_value_sources.all_records` 的产出 SHALL 包含基准提交参考副本产出的每一条记录，且键、值、标签、规则、原子逐项相同。

**Validates: Requirements 6.4**

## Error Handling

| 场景 | 处理 | 依据 |
|---|---|---|
| `d3.json` 读不出 / 损坏 | 实例服务三级回退：`[]` + warning | 通用机制 |
| 开关开但实例读不到 | 元数据原样、每条 `degraded` | 通用机制 |
| 后端实现条目登记的模块改名 | 守卫 `backend_owned_problems` 红并点名 id | R8.3 |
| B1 页面合计口径与重算不一致 | 夹具对拍红；改按页面口径，写进任务备注 | R6.3 |
| Host_WP 某绑定无记录 | 不绑或查写入方原因，不造值 | R5.1 |
| 统一刷新报 `HeadlessRefreshUnavailable` | 重建离屏执行器产物再刷新 | 指南六 |
| 骨架有他会话未提交改动 | 等其提交，不叠改 | C7 |

## Testing Strategy

- **PBT 适用性**：页签解析（P1）、写入方新增值（P2）、写入方只追加（P3）是纯函数，适合性质测试；登记、开关、守卫、对账、浏览器用例子 / 冒烟 / 实测。
- **库**：后端 hypothesis，前端 fast-check。按用户偏好 `max_examples=5` / `numRuns: 5`（偏离工作流默认 100 次，用户 2026-06 明确要求降速）。每个性质一个测试，注释标签 `Feature: d3-formula-center-onboarding-pilot, Property N: …`。P1 / P2 的随机输入在前端生成并写夹具（夹具即性质的样本集），后端逐条断言；另加若干固定例（全零、类外性质、空明细、跳过页名）。P3 参考副本从基准提交原样拷出，注明提交号与 sha256，读时 CRLF → LF。
- **单元 / 例子**：`test_d3_sheet_code.py`（前端用例表）、`test_d3_value_bindings.py`（登记路径、开关、旧目录已删、每条绑定在 `EXISTING_KEYS` 有记录、组装形状、告警场景快照前后一致）、登记守卫与全循环中文标签守卫加 D3。
- **守卫与变异**（进程内改内存）：PIN 改常数（0.005、0.5、365 外的 D3 常数）、「无计算」登记一张有计算的表、REALTIME 删一条 / 放已绑定 id、PIN 删到覆盖率 < 0.9、后端实现条目模块写错 / 理由为空、路由去掉「国有」、B1 求和漏一列、B2 方向取反，各自打红并点名。
- **回归口径**：`tests/formula_management` + `tests/formula_hub` 全量 + `tests/test_formula_push*.py` + `test_note_direct_binding.py`，基线 worktree 与改动后同批跑，按失败集合差集，设 Isolated_DB；前端 `npx vitest run src/components/formula` 与 D3 相关 spec；`vue-tsc --noEmit`（`--max-old-space-size=40960`）按（文件, 错误码）比新增。

## 待决问题（给推荐值；Q4、Q5 在对账检查点随报告一起问用户，其余未答复按推荐执行）

| 编号 | 问题 | 推荐 | 理由 |
|---|---|---|---|
| Q1 | 后端实现条目怎么挂 | 声明文件 + `@owner backend:…` + 骨架后端判据 | 不丢条目，后端改名有守卫；备选「删条目」丢信息 |
| Q2 | 附注国企默认名不被路由认 | 改路由认「国有」 | 与 `resolveD3SheetLabel`、D2 一致；改默认名会动页面显示 |
| Q3 | 标签表主入口键 | 删 | 消费方回退等值；备选给生成器加排除键是只为 D3 的特例 |
| Q4 | 候选新增条目（试算表差异期末 / 期初 + 扫漏所得）是否补 | 补，登记 REALTIME 写口径差异 | 页面有计算、公式中心不该看不到 |
| Q5 | 「性质≠账龄」文字「≥ 0.01」vs 代码 0.005 | 文字不改，PIN 钉代码 0.005，说明里注明「差额四舍五入到分不为 0 即提示」 | 两者在显示到分时等价 |
| Q6 | 第二档范围 | B1、B2 | 见取舍表 |

## 提交与分支

- 工作分支 `spec/d3-formula-center-onboarding-pilot`（基于当时的 `origin/dev1.0`）；主工作区有并发会话时，在 `tmp_d3_formula_onboarding/verify_wt`（分离头 + `git worktree lock`）按文件导入本批改动再提交；推前 `git ls-remote` 核远端头。
- 推送：`$env:PYTHONIOENCODING='utf-8'; python D:/GT_plan/.git-hooks/push_version.py push --branch spec/d3-formula-center-onboarding-pilot -c "…" -c "…"`，先 `--dry-run`。
- 同批约束：改标签必带重新生成的 `d3.json`；绑定、写入方、守卫同批；旧目录删除、开关默认值、生成物、守卫改写同批。
- 新 spec 目录会让 `test_spec_index_consistency.py` / `test_spec_catalog_consistency.py` 变红 ⇒ 任务 1 在 INDEX 活跃表补一行、重跑 `build_spec_catalog.py`。
- 合入：`gh pr create --base dev1.0`，合并后主工作区按 `update-ref` + `reset -q -- <路径>` 前移，不用 `reset --hard`。

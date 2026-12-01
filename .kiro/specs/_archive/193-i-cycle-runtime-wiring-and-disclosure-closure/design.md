# 设计文档：I 类运行取数、公式预设与披露附注闭环

## 一、设计结论

本次不重建任何已有主链，而是在现有链路中修正三个接缝：

1. `i_cycle_accounts` 与报表生成、试算表报表行汇总同一取数口径：报表公式优先；公式为空的行（现状只有 I5）才读已确认的项目报表行映射补位；公式在用而映射另有科目时只给诊断、不改取数。四表入库后的客户科目映射、标准科目和报表行由此闭合，底稿数与报表数一致。
2. 公式预设库保留 sheet 身份，并将当前 sheet 的 I 类预设作为只读 surfaced 公式呈现在公式管理中。
3. 页面和 headless 共用的六组披露 builder 按 xlsx 主表 + 2026.01 Word 补充披露结构校准，再通过既有同步服务写附注。

完整数据流：

```text
客户原始科目/余额
  → account_mapping（原始码→标准码）
  → TrialBalanceService.recalc_unadjusted（叶子、最长祖先映射、发生额）
  → trial_balance（标准科目未审/审定）
  → report_config 公式（本项目 → 适用准则 → 任一非项目配置，过行名闸）
      公式为空的行 → report_line_mapping（本项目已确认，按行名对上本循环，add/subtract）
      公式在用 → 映射只核对，不一致给 project_mapping_differs_from_formula 诊断
  → I 类分段解析（I1 三段，其余单段/两段）
  → tb_balance 明细叶子 + trial_balance 合计
  → adjudication_prefill / tb_source_codes
  → I 类明细、审定、披露 composable
  → buildI*SyncPayloads（动态业务行目标态）
  → sync-from-workpaper（事务、WriteGate、来源信封）
  → disclosure_notes.sub_table_data
  → note_sub_table_projector（附注 TAB/表格）
```

## 二、权威来源裁决

### 2.1 表结构双权威

两类模板解决不同问题，不强行选一个覆盖全部：

- **I 类 xlsx**：已接底稿明细和公式的主表列、底稿当页字段、内部分析列。
- **2026.01 Word**：章节位置、法定披露表、xlsx 未承载的补充表、表后披露文字。
- **note_template JSON**：派生产物，不作为裁决依据。

冲突时按以下规则处理：

1. xlsx 与 Word 都有同一主表：金额字段和底稿取数按 xlsx，动态性、法定标题与说明按 Word。
2. Word 有、xlsx 无的补充表：在底稿披露页新增独立区块，结构按 Word。
3. xlsx 有、Word 无的审计分析列：留在底稿，不同步成附注列。
4. 任何表格预留行数都只代表模板容量；业务行可动态扩展。

### 2.2 已核实的 Word 专有结构

- I1 两版：独立“确认为无形资产的数据资源”表。
- I2 上市：资本化三字段属于 xlsx 续表，不属于主表；国企只在表后说明。
- I3 上市：关键假设为“假设行 × 动态资产组列”的二维表；业绩承诺为项目 + 本期/上期各三项业绩 + 本期/上期减值的三级表头。
- I5 两版：合同取得成本表；上市有“本年计提减值损失”行，国企没有。
- I4/I6：Word 没有文本框对象，只有普通表后段落。
## 三、后端设计

### 3.1 项目报表行映射读取

在 `four_table` 域新增窄模块 `i_cycle_project_mapping.py`，只负责 IO，不复制 I 类业务声明。

```python
@dataclass(frozen=True)
class ProjectReportAccount:
    standard_code: str
    report_line_code: str      # 映射种子编号，不是 report_config 行次，只作溯源展示
    report_line_name: str
    report_type: str
    mapping_sign: str          # 'add' | 'subtract'

async def load_confirmed_project_report_accounts(
    ctx, wp_code: str, expected_names
) -> tuple[list[ProjectReportAccount], list[dict]]:
    ...
```

查询放在 SAVEPOINT 里（`begin_nested`）：PG 上失败的语句会让整个事务 aborted，只吞异常不回滚到保存点，后续 `report_config` / 四表取数会全部连带失败。查询失败返回空列表 + `project_mapping_query_failed` 诊断。

查询条件：

- `project_id = ctx.project_id`
- `is_confirmed = true`
- `is_deleted = false`
- I1～I5 `report_type = balance_sheet`，I6 `income_statement`
- `report_line_name` 命中 `I_CYCLE_EXPECTED_NAMES[wp_code]`

去重键为 `(standard_code, report_line_code, normalized_name, sign)`。同键重复只取一条并给 `duplicate_project_mapping`；命中两条以上不同的本循环报表行（行编号 + 规范化行名）给 `ambiguous_project_report_lines` 并整体返回空；同一标准码既加又减给 `ambiguous_project_mapping_sign` 并剔除该码。读出的映射是否参与取数由 §3.2 决定（公式为空才用）。

### 3.2 来源优先级与分段规则

`resolve_i_cycle_accounts` 与报表生成、试算表报表行汇总同一口径：

1. 报表行公式：本项目 `report_config`（`project:{id}`）→ 适用准则 → 任一非项目配置；行名不符即丢弃（行名闸）。本项目行存在但公式为空 = 本项目停用该行，不退回准则行（formula-global-settings-sync R1.1 同口径）。
2. 公式在用：段取公式认领的码（`resolved_from='report_config'`）。同时读已确认项目映射，与公式科目（含方向）比对，不一致给一条 `project_mapping_differs_from_formula`（`mapping_only` / `formula_only` / `lines`），**不改取数**。
3. 公式为空：读已确认项目映射，按段认领（`claim_project_mapping_codes`），`resolved_from='report_line_mapping'`；带符号码取映射方向。
4. 再缺：段兜底码（`resolved_from='fallback'`；I5 兜底为空，宁缺勿造）。

报表行身份（`row_code`）恒取 `I_CYCLE_ROW_CODES`（`report_config` 行次），不取映射的种子编号。

认领规则集中在 `i_cycle_segment_claim.py`（纯函数，`i_cycle_accounts` 重新导出 `claim_segments` 保持旧调用方不变）：

- `claim_codes`：公式码与映射码共用入口。没有标准科目的段（I5，`fallback=()`）不看名称：公式码要求科目表查得到名称（`TB('1911')` 在本项目无此科目时仍是「无科目」，不变成「有科目、余额为 0」）；映射码 `accept_unnamed=True` 全收（项目可映射 1922 等任意码）。
- I1：按科目名经 `claim_segments` 分类；映射的 `subtract` 只能进入累计摊销或减值段，`add` 进入原值段。名称和方向矛盾时拒绝该码并给 `project_mapping_sign_mismatch`。
- I2/I3/I4/I6（有标准科目的单段）：映射码要按科目名认领、方向须为加项，名称取不到或不符给 `project_mapping_unclaimed`，不入账（实证：宜宾研发费用行挂了营业外收入 5301、财务费用 5603）。
- 命中两条以上不同的本循环报表行（安徽 I6 两行都叫研发费用）⇒ `ambiguous_project_report_lines`，整体不用映射。

无论来自公式还是映射，都继续调用 `to_original_codes_with_flag()`，保证 `tb_balance` 按客户原始码取数。

`ICycleAccounts.as_dict()` 增加（映射来源时才非空）：

```json
{
  "mapping_source": "report_line_mapping",
  "report_lines": [{"report_line_code":"BS-050","report_line_name":"其他非流动资产","report_type":"balance_sheet"}],
  "mapping_signs": {"1922": 1},
  "diagnostics": []
}
```

前端 `tbSourceCodes.ts` 的 `tbProjectMappingIssueTexts` 把诊断翻成中文，`WpFourTableSourcePanel` 在溯源面板显示「本项目报表行映射有需核对的地方」。

### 3.3 金额与真零

`_fetch_trial_balance` 保持标准科目聚合，但用显式存在性判断替代布尔回退：

```python
occurrence = tb_value if tb_value is not None else debit_fallback
```

这样 `trial_balance=0` 不会被 `tb_balance.debit!=0` 覆盖。审定数同理。

若同一标准科目同时存在父级和更细标准码，先按最长映射码归属，再按标准科目叶子规则去重；不得把父子两行一起累计。

### 3.4 映射行编号不是报表行次

`report_line_mapping.report_line_code` 与 `report_config.row_code` 是两套编号：映射行编号来自映射种子，`report_config` 里 `BS-045` 是应付账款、`BS-050` 是其他应付款、`IS-024` 是「四、净利润」，而真库映射把它们用作无形资产 / 其他非流动资产 / 研发费用。因此：

- 报表行身份恒取 `report_config` 行次；映射只按 `report_line_name` 语义对上本循环，种子编号只用于溯源展示；
- 不得用映射行编号反查 `report_config`，否则会取到应付账款等无关行；
- 报表生成（`report_engine`）只认 `report_config` 公式，试算表报表行汇总也是公式优先、公式为空才按行名用映射。底稿若改成映射优先，会与这两处给出不同的数（初稿需求 1.1 的问题，已撤回）。

公式在用而映射不同的项目（真库实测：宜宾 I1 的 1702 标为加项、I2 映射 4301 而公式是 1704、I6 多出 5301 / 5603；华氏 I6 映射 5301 而公式是 6604；医疗器械、和平药房 I1 映射缺 1703）现在都按公式取数并显示诊断。这些项目相关金额目前均为 0，不影响已有数据。
## 四、公式管理设计

### 4.1 预设库保留 sheet 身份

扩展 `formula_management.preset_library.PresetEntry`：

```python
sheet_name: str | None = None
```

`convert_prefill_presets()` 从每个 mapping block 读取 `sheet`。workpaper 预设去重键改为 `(page_key, sheet_name, target_cell)`；report/note 沿用无 sheet 的语义。API 返回 additive `sheet_name`，不破坏旧调用方。

该调整解决当前同一 I 工作簿多个 sheet 使用相同 `cell_ref` 时被 145 条全局去重吞掉的问题。库存统计按真实 sheet+格计数重算。

### 4.2 当前页只读 surfaced

`wp_formula._build_surfaced_formulas()` 对 I1～I6 调用 `find_presets_for_page('workpaper:I1')`，转换为：

```json
{
  "id": "I1-preset-<sheet>-<cell>",
  "readonly": true,
  "kind": "surfaced",
  "sheet_codes": ["I1"],
  "sheet_name": "审定表I1",
  "target_cell": "D12",
  "formula": "TB(...) ",
  "formula_source": "公式预设(prefill_formula_mapping)",
  "execution_state": "supported|unsupported",
  "unsupported_functions": []
}
```

实现落在 `formula_management/wp_surfaced_presets.py`（`wp_formula.py` 已在行数门上限附近，只留接线）：

- `resolve_acnr_sheet_code`：sheet 名 / 编码 / 别名只经 `acnr.exact_identity.sheet_of` 判定，判不出（目录缺页、多义）返回 `None`，该预设不显示并告警，不挂到父节点。否决按正则从 sheet 名猜编码：I1 审定表在 ACNR 的编码是 `I1`，按正则会得到错的 `I1-1`，前端按编码精确比对时选中该页永远看不到。
- `i_cycle_preset_rows`：行 id 为 `{base}-preset-{sheet_code}-{cell}`，执行能力用保存门同一个函数门判定（`execution_state` / `unsupported_functions` / `execution_issues`）。
- `_build_surfaced_formulas` 对 I 类**追加**预设行，静态公式目录（`wp_surfaced_formulas` CATALOG）照常输出（实施中修过一个回归：曾对 I 类提前 return，整份 CATALOG 被丢掉）。
- `with_acnr_sheet_code`：CATALOG 行的 `sheet_codes` 若只是 ACNR 别名，追加 ACNR 编码（只追加不替换）。实测命中 6 个 sheet（I1-1→I1、D5-1→D5 同型），一并修复。
- 已知目录缺口：ACNR 缺 I1-10、I4-7 两张 sheet，对应 10 条预设不显示（fail-closed），测试 `_KNOWN_ACNR_GAPS` 登记、只许变短。

### 4.3 导入预设与保存语义

`FormulaManagerDialog.onImportPresetFormulas()` 在 `settingsDomain='wp'` 时重新加载当前底稿公式接口，不另写入数据库；提示改为“已加载当前页 N 条预设公式”。

surfaced 行保持只读，后端 `_reject_non_wp_kind` 不变。

I 类正式自定义公式：

- 仍允许保存定义和预览；
- I 类结构化页未建立目标锚点时，不调用 `write_cell_to_parsed_data`；
- 回执增加 `writeback_state='definition_only'` 和中文原因；
- 四表带入与披露刷新继续走专属 composable，不由公式管理直接写 checklist。

这避免新增第二写入方，同时满足“当页可看、可解释、不可假应用”。

## 五、前端披露模型设计

### 5.1 公共规则

1. 所有新增动态行使用 `newRowIdentity()`，存储时保留 `rowId`；同步 builder 生成确定性 `row_key`。
2. builder 输出时过滤完全空白行，但保留用户明确输入的零值行。
3. 合计由 builder 重算，页面合计仅作即时展示。
4. 页面与 headless 共用 composable、snapshot 和 builder；headless 不隐式改底稿。
5. 旧结构读回采用迁移函数，首次保存写新结构；不在读取时写库。
### 5.2 I1

- 修正 `listed-sale` / `soe-sale` 标题为高价出售说明。
- 抽取数据资源表模型为两版共用状态；上市、国企 builder 都可按有内容条件发送。
- Word 数据资源表是固定 27 行 × 动态 3 类来源列；现阶段保留三类 Word 列，不从 I1 主表类别列推导。
- 国企文本段与 Word 的产权、寿命、抵押、减值、高价出售逐项对应；xlsx 专有评估/未达可使用状态保留为底稿说明，只有 Word 有目标段时才同步。

### 5.3 I2

- `I2_LISTED_MOVEMENT_COLUMNS` 删除资本化三列；主表行也不再携带这三键。
- 上市续表继续从同一 movement row 提取资本化时点、依据、进度，避免重复存储。
- `I2_SOE_MOVEMENT_COLUMNS` 删除三列；国企把三项格式化为 `soe-main` 正文。
- 保留上市研发支出、重要项目、减值准备等 Word/底稿结构；章节边界在来源元数据中标明“附注六研发支出引用”，不把它伪装成五、27原生表。

### 5.4 I3

- 主变动表不变。
- CGU 行不再丢弃：用 `noteCgu` + `cguRows` 确定性生成资产组说明段。
- 上市关键假设改为转置结构：行固定为毛利率/增长率/折现率，动态资产组作为列，列键由稳定 CGU id 派生。
- 上市业绩承诺模型扩为：本期/上期承诺业绩、实际业绩、完成率，以及本期/上期商誉减值；三级表头按 Word 输出。
- 旧三列业绩承诺数据迁到本期列，旧关键假设横行迁为动态资产组列。
- 底稿辅助备注保留在审计说明，不进入 Word 未定义列。

### 5.5 I4

- 主表不变。
- 上市正文保留 Word 两段提示；xlsx“1年内到期…详见附注五、11”标记为底稿扩展说明，不覆盖 Word正文。
- 国企删除/停止同步模板不存在的通用 `soe-other` 正文；既有数据仍在底稿中可见，不自动删除。

### 5.6 I5

新增合同取得成本状态：

```typescript
interface I5ContractCostState {
  categories: Array<{ id: string; label: string }>
  rows: Array<{ key: string; label: string; values: Record<string, number> }>
  policyCapitalization: string
  policyShortTerm: string
}
```

- 上市行：期初、本年增加、本年摊销、本年计提减值损失、期末。
- 国企行：期初、本年增加、本年摊销、期末。
- 类别列可增删，默认 `[佣金支出]` + 合计；稳定列键由 category id 派生。
- 两版 builder 都发送“合同取得成本”和两段正文。
- I5 事件和 AI 上下文不再写死 1911，改用 `tb_source_codes` 的报表取数口径摘要（报表公式，公式为空时项目报表行映射）；两处都没有时显示「本项目报表取数口径中没有其他非流动资产科目」，不取试算表数。

### 5.7 I6

- 同步列维持三列。
- UI 将变动额、变动率、占比放入“底稿分析”区域，不作为披露表列。
- 行 `remark` 作为底稿审计说明持久化；不进入附注表列。上市只同步 Word 的两段普通提示，国企无附加正文。
- 所有 6602 文案和触发判断改为 6604 或项目映射来源。
## 六、附注模板与同步设计

### 6.1 种子修订

扩展既有 `fix_note_i_cycle_structure.py`，不新增第二个修订器：

- I3 上市关键假设表按 Word 转置；
- I3 上市业绩承诺表恢复三级列头；
- I5 两版合同取得成本表支持动态类别列，并保持两版行集差异；
- I1 数据资源表标记 Word 权威来源；
- I4/I6 区分 `word_paragraph` 与 `xlsx_only_guidance`；
- I2 上市表记录跨章节来源，国企资本化说明保持正文。

JSON 不引入运行时专用字段；来源证据放在生成/对齐元数据中，避免影响编辑器协议。

### 6.2 旧表清理

builder 改名/拆表时发送 `_removed_table_keys`：

- I2 主表旧 10/11 列由同名覆盖，无需删表；
- I3 旧关键假设和业绩承诺同名覆盖；
- 只有实际改名的旧键进入清单。

不得以空对象表示删除，避免同步失败时清空用户数据。

### 6.3 公式推送接缝

- I2、I4、I6 规则的 `target.table` 改为与 builder/模板的精确表名一致。
- 纯同步新建章节后，`reapply_pushed_cells` 能在 `sub_table_data` 目标表找到合计行。
- I1 上市继续不按合计二维矩阵强写；国企四段合计可写。
- I5 继续无 `note.main`。

### 6.4 存量项目

本次代码交付不自动批量改真实项目。提供 dry-run 诊断：

- 列出 12 个目标章节的当前 `_source`、子表键、列结构和人工覆盖状态；
- 只报告可安全重建/需人工确认；
- 实际重建另需用户放行。

## 七、文件影响面

### 后端

- `backend/app/services/four_table/i_cycle_accounts.py`
- `backend/app/services/four_table/i_cycle_extraction.py`
- `backend/app/services/four_table/i_cycle_project_mapping.py`（新 IO 适配层）
- `backend/app/services/four_table/i_cycle_segment_claim.py`（新：公式码 / 映射码认领、映射差异诊断，纯函数）
- `backend/app/services/formula_management/preset_library.py`
- `backend/app/services/formula_management/wp_surfaced_presets.py`（新：ACNR sheet 归属、I 类预设投影、保存回执）
- `backend/app/routers/wp_formula.py`
- `backend/app/routers/wp_surfaced_i.py`（静态公式目录文案按报表取数口径）
- `backend/scripts/diagnose/verify_i_cycle_live.py`（真库只读验收，D4 独立重查公式）
- `backend/data/formula_push_rules.json`
- `backend/data/note_template_listed.json`
- `backend/data/note_template_soe.json`
- `backend/scripts/fix/fix_note_i_cycle_structure.py`

### 前端

- `shared/tbSourceCodes.ts`（映射诊断中文说明）+ `shared/WpFourTableSourcePanel.vue`（溯源面板告警）
- `i5ContractCostModel.ts` + `i5/core/I5ContractCostBlock.vue`（新：合同取得成本）
- `i1DisclosureSyncPayload.ts` ～ `i6DisclosureSyncPayload.ts`
- `useI1Disclosure` ～ `useI6Disclosure` 及对应模型
- I1～I6 上市/国企披露 Tab
- I3/I5 新增的窄模型模块（避免继续膨胀大组件）
- `FormulaManagerDialog.vue` 仅做底稿域“加载当前页预设”最小接线

FormulaManagerDialog 当前在主工作树有并发修改，实施只在隔离 worktree 进行；合入前按目标分支最新版本三方合并，禁止整文件覆盖。

## 八、验证方案

1. 现有 I 类后端测试与 formula preset/structure 守卫。
2. 现有 I 类前端披露、headless、列结构和动态行测试。
3. `fix_i_cycle_prefill_presets.py --check`、`seed_formula_presets.py --check`、I 类 note 结构修订器 `--check`。
4. 共享 PG 只读对拍：至少安徽、和平药房、医疗器械、【测试】安徽四项目，比较旧/新来源与金额；允许来源改善，不允许金额无解释漂移。
5. 浏览器只在【测试】项目写入，快照 checklist responses、disclosure_notes 和来源信封；验证后逐项恢复并对账。
6. 若某项没有可用【测试】数据，保留未完成，不借真实项目造数。

## 九、风险与回退

- 项目报表映射可能有历史重复行：读侧去重并诊断，不直接清库。
- I3/I5 模型升级可能遇旧数据：只做读时迁移，写新结构；不破坏旧键。
- Word 补充表会增加 payload：同步仍在单节行锁事务内，行数有限。
- 公式库存去重键变化会改变统计：先 dry-run 比较增量，确认只是同格不同 sheet 被恢复。
- 任一阶段失败可按模块回退；不含迁移和自动数据改写。

## 十、实施期勘误与已知边界（2026-12-01）

### 10.1 口径反转

初稿「已确认 `report_line_mapping` 优先」已撤回，现行口径见 §3.2 / §3.4 与 requirements 二、勘误。撤回依据（均为只读实证）：

- 报表生成只认 `report_config`，试算表报表行汇总有公式按公式；映射优先会让底稿与两者不一致。
- 映射行编号是种子编号（`BS-045` 在报表里是应付账款），不能当报表行次。
- 真库映射本身有错（宜宾研发费用行挂营业外收入 / 财务费用、I1 累计摊销标成加项）。

### 10.2 I5 与报表生成仍有一处差别

I5 四准则 `BS-037` 公式为空：底稿按项目映射取数，与试算表报表行汇总一致；但报表生成对公式为空的行不取数。真库现状：甲测试、宜宾、安徽、华氏只靠映射，这几个项目映射科目的审定数和报表 `BS-037` 都是 0；医疗器械有本项目公式 `TB('1922','期末余额')`，报表与试算表都是 230,778.76。映射科目一旦有余额，报表该行会是 0 而底稿有数。处置：溯源面板 I5 提示「要让报表也出数，请在公式管理给本项目该行设公式」；是否给四准则 `BS-037` 补公式属报表模板范围，本次不改。

### 10.3 范围外缺陷（只登记，未改）

| 问题 | 实证 | 影响 |
|---|---|---|
| `report_stale_service.mark_if_mapped` 用映射的 `report_line_code` 去更新 `financial_report.row_code` | 两套编号（§3.4）；I1 的 1701 映射行编号 `BS-045` 在报表里是应付账款 | 底稿保存后标错报表行的 stale，全循环共用 |
| `publish-to-tb` 路径②（`writeback_rows`）不校验科目是否属于本底稿 | `wp_html_save.publish_determination_to_tb` 直接采用请求体里的 `account_code` | 有编辑权的用户可把审定数发到任意科目；前端 I 类按报表取数口径只发本底稿科目 |
| I4 / I5 一年内到期重分类 RJE 草稿记 `1461 一年内到期的非流动资产` | 标准科目表 `1461` 是存货跌价准备；「一年内到期的非流动资产」四准则公式为空、没有标准科目；G5 同型记 `1481`（持有待售资产） | 推送到调整分录并审批后会改动存货跌价准备；记哪个科目需要产品裁决 |
| ACNR 缺 `I1-10`、`I4-7` 两张 sheet | `test_wp_surfaced_presets._KNOWN_ACNR_GAPS` | 对应 10 条预设在公式管理不显示（fail-closed） |

### 10.4 映射差异实例（按公式取数，只显示诊断，未改数据）

宜宾：I1 的 1702 标为加项、I2 映射 4301 而公式是 1704、I6 映射多出 5301 营业外收入 / 5603 财务费用；华氏：I6 映射 5301 研发支出而公式是 6604；医疗器械、和平药房：I1 映射缺 1703；安徽：I6 两条映射行都叫研发费用（`ambiguous_project_report_lines`，整体不用映射）。以上金额目前均为 0。

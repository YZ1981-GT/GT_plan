# 附注公式管理与披露表取数链路收口 — 需求

> 源于用户 2026-12-20 指令：「全面修复附注模块下的公式管理功能，一定通过公式管理功能获取数据，与披露表之间」。
> 诊断证据：`tmp_refresh_verify/note_data_report.md`、context-gatherer 全链路调查（2026-12-20）。

## 背景与问题

重药安徽真实项目一键刷新后附注数据核验发现：

1. **附注数值权威完全在底稿投影侧**：55 个带值章节中 54 个 `_source='workpaper'`（底稿「附注披露信息（国企）」tab 经离屏投影写入），公式管理（附注公式执行器）在这些章节上**结构上永远无法成为数值来源**——`note_formula_run` 5202 次运行 updated_count 恒 0。
2. **公式执行器空转**：投影表「底稿数值权威、公式只补空」（`kept_workpaper`）+ foreign_value 人工值保护 + 值相同不计数，四道闸门叠加 ⇒ 附注公式执行在真实数据形态下只产生失败统计不产生数值。
3. **失败统计口径失真**：`failed_count` 把设计性跳过（行超界/循环引用/空行不算比例/审核类不回填）全计入 ⇒ 36623 个「失败」单元大半不是缺陷，与真缺陷混在一起无法治理。
4. **三写者无优先级治理**：wp_disclosure_sync（行锁）/ note_section_write_kernel（advisory `0x6E6F7465`）/ note_formula_provenance（advisory `note_formula:`）三套锁命名空间互不排斥 + 执行器 SELECT 无 FOR UPDATE ⇒ `UPDATE disclosure_notes` 死锁 25 次（结构性）。
5. **通道竞争实证**：八、18 长期股权投资走 formula_push 旧数据（12-04），不随 workpaper 同步刷新，数值陈旧风险无告警。
6. **公式定义体系分裂**：附注公式存 `table_data._formulas`/`_user_formulas` + 预设现算；公式中心（formula_meta 单一来源/值绑定/勾稽/门禁）完全不覆盖附注域；两套 UI（NoteFormulaDialog vs FormulaManagerDialog）。

## 需求

### R1 数值权威与取数链路明确（核心）
附注章节数值的来源归属必须显式化、可配置、可追溯：
- 底稿投影值（workpaper）与公式计算值（formula）各有明确归属规则：投影表上公式默认只补空（保持现状语义），但**用户公式必须可覆盖**（现状已支持，须守卫）；
- 公式推送（formula_push note 域）与底稿投影写同一章节时必须有优先级裁决与陈旧告警（八、18 型问题可被发现）；
- 附注公式执行的产出语义不变：值相同不更新、人工值保护、底稿权威保留——这些是正确语义不是缺陷，**不反转**。

### R2 失败统计口径分层
`note_formula_run` 的 failed_count 只计真缺陷（执行异常/死锁/回填失败），设计性跳过（NO_VALUE 投影空行/行超界/循环引用/审核类不回填）单列口径，使「36623 失败」可治理：真缺陷可被棘轮守卫、设计性跳过可被解释。

### R3 死锁治理
统一附注写者的锁命名空间（收口到 note_section_write_kernel 单一 advisory + 执行器 SELECT 补 FOR UPDATE），消除 `UPDATE disclosure_notes` 结构性死锁；验收 = 一键刷新与并发用户编辑场景下死锁 0 次。

### R4 通道竞争治理
formula_push 写入的附注章节若被 workpaper 同步覆盖或长期未同步，必须有可发现的告警/标记（陈旧检测），不允许静默陈旧。

### R5 不做清单（防膨胀）
- **不做**附注公式定义迁公式中心 formula_meta（两套定义体系合并是大工程，另立 spec；本 spec 只治理链路与统计）；
- **不做**附注勾稽接 consistency_gate（附注域勾稽现状为零属设计空洞，另议）；
- **不做** NoteFormulaDialog / FormulaManagerDialog UI 合并；
- **不反转**底稿投影数值权威（这是审计正确性设计：底稿是数出地，附注公式只补算表内派生值）。

## 验收标准

1. 一键刷新后 `note_formula_run` 的 failed_count 只含真缺陷；设计性跳过可在运行记录或日志中区分（R2）。
2. 重药安徽全量一键刷新 + 并发编辑场景下 `UPDATE disclosure_notes` 死锁 0 次（R3，真库演练）。
3. formula_push 与 workpaper 写同一章节的陈旧场景可被检测并告警（R4，构造场景验证）。
4. 既有附注公式测试全绿不回归；新增守卫覆盖 R2 口径分层与 R3 锁统一（变异打红）。
5. 回归差集（附注/公式域测试文件集）对 HEAD 基线新增红 0。
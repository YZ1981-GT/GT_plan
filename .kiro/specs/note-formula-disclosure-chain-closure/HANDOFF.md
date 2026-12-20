# 交接：附注公式管理与披露表取数链路收口（2026-12-20 上下文 69% 停手）

> spec `note-formula-disclosure-chain-closure` 三件套已写并登记 INDEX（守卫 23 passed）。
> 波次 1 代码已改完但**未提交**；波次 2/3 未开工。本会话上下文 69%，交新会话继续。

## 已完成（未提交）

### 任务一：5601 孤立金额处置（真库写操作，已完成收口）
- 根因坐实：项目科目表 `account_chart` 有多准则遗留科目 **5601 销售费用**（source=standard，2026-07-09 建账时带入），
  但平台标准科目表 `standard_account_chart.json` **只有 6601**（5601 在 multi_standard_charts.json 是
  民间非营利/小企业准则的「销售费用/所得税费用/以前年度损益调整」多义码）；报表公式 IS-004 只取 6601。
- 10 组测试分录（AJE-011~020，全部 5601 借/2241 贷，描述带【测试】【验证】）已全删：
  5 笔 approved 先 revoke-review（TB aje 归零）→ 10 组 delete（pending 的先 withdraw-submission 再 delete，
  需 role_manager 账号删，preparer 无 delete 权）。
- 重跑一键刷新 job `76f55088-ac66-484d-9924-372eac2382bc` succeeded；TB 5601 aje=0 / audited=0，2241 aje=0。
- ⚠️ TB 5601 空行仍在（unadjusted=0/aje=0/audited=0，12-04 建），未删——如需清理另行处理。

### 波次 1：R2 失败统计口径分层（代码改完，测试待跑全）
- `backend/migrations/V293__note_formula_run_skipped_count.sql` + `R293`（note_formula_run 加 skipped_count 列）
- `backend/app/models/note_formula_models.py`：NoteFormulaRun 加 skipped_count 列
- `backend/app/services/note_formula_provenance.py`：
  - `_advisory_lock` 改用 note_section_write_kernel 同命名空间（`_ADVISORY_NAMESPACE=0x6E6F7465` + key
    `note_section:{pid}:{year}:{section}`）——**这其实是波次 2 的锁统一，已顺手做了**
  - 新增 `_DESIGN_SKIPPED_REASONS` 枚举 + `_is_design_skip_reason()`（精确 + 前缀匹配）
  - `execute_with_run` 统计分层：failed_count 只计真缺陷，设计性 skipped 计 skipped_count，
    skipped_manual 计 skipped，未知原因保守计 failed
- `backend/tests/formula_hub/test_note_formula_run_skip_taxonomy.py`：新守卫 5 例
  - **当前 1 例红**：`test_design_skip_enum_covers_all_executor_reason_literals` 抓到
    `note_formula_tables.py:247 '没有金额列'`——核实这是**预设公式生成阶段 notes**（table_preset_formulas
    返回的说明），**不是 skipped 分支的 reason**，属守卫误报，需修守卫判据（见下「下一步」）
- py_compile 两文件过

## 下一步（新会话按序）

1. **修守卫误报**：`test_note_formula_run_skip_taxonomy.py` 的枚举覆盖判据应只校验 **skipped 分支真正
   产出的 reason**（generator 的 status=skipped 分支 + tables.evaluate 的 reason），不应把
   `table_preset_formulas` 生成阶段 notes 的「没有金额列」算进来。修法：判据改为扫
   `"status": "skipped"` 邻近的 reason，或把「没有金额列」加入 non_skip 白名单并注明它是生成阶段说明。
2. **跑波次 1 全测试**：test_note_formula_run_skip_taxonomy + test_note_formula_run_failure_durability
   （需 GT_R4_DURABILITY_DB 一次性 PG 库）+ test_formula_provenance_report_schema（AST 断言 execute_with_run
   仍调 _note_run_lock/_advisory_lock——已确认保留）。
3. **波次 2 收尾**：锁统一已做（_advisory_lock 改 kernel 命名空间），还差——执行器读章节 SELECT 补 FOR UPDATE
   （generator L505-512）+ 锁序铁律注释 + 锁序守卫 + 真库并发演练死锁 0。
4. **波次 3**：R4 通道竞争可发现性（formula_push 覆盖新 workpaper 数据告警 + sync 回报 overridden_formula_sections）。
5. **波次 4**：回归差集 + 真库一键刷新复验 + 提交推送（挑 hunk，工作区有并发脏文件）。

## 关键代码位置
- 执行器：`backend/app/services/note_formula_generator.py`（_execute_note_formulas_body L460-733，
  skipped reason 字面量 L561/574/580/591/615/658/704）
- 求值 reason：`backend/app/services/note_formula_tables.py` evaluate L396-460（公式为空/取不到/除数为0/
  算式写法无法识别/引用的单元格都没有数）
- 运行记录与锁：`backend/app/services/note_formula_provenance.py`（execute_with_run L258+，_advisory_lock L202+）
- 锁内核：`backend/app/services/disclosure/note_section_write_kernel.py`（_ADVISORY_NAMESPACE L49，_acquire_section_lock L211+）

## 用户新问题（待拍板，不在本 spec 范围）
用户问「公式管理能否解决浮动行/固定行定位取值」——结论：附注公式只支持固定行（行号引用，增删行指错格）；
公式中心 D1 样板靠实例展开+稳定 id 支持浮动行。**附注侧支持浮动行需引入行身份（rowId/行标签键），是独立能力缺口，
建议另立 spec**（不并入本 spec，本 spec 聚焦统计口径/死锁/通道竞争）。
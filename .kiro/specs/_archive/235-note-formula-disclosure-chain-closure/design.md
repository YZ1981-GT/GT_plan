# 附注公式管理与披露表取数链路收口 — 设计

## 0. 现状链路图（context-gatherer 调查结论，2026-12-20）

```
一键刷新 refresh_notes 步（formula_hub/refresh.py::_notes_step L207）
  → note_headless_refresh_service（Node 离屏执行器 tools/headless-disclosure）
    → 回环 HTTP：
      ① pull-from-workpapers?prepare（note_stage=False，只推底稿规则）
      ② sync-from-workpaper（逐底稿 sub_table_data 写附注，_source='workpaper' 打标）
      ③ pull-from-workpapers?push（note_stage=True，formula_push note 域 86 条规则写附注主表）
      ④ _apply_note_formulas → execute_note_formulas（note_formula_generator.py L1372）
           → execute_with_run（note_formula_provenance.py L258）记 note_formula_run
           → _execute_note_formulas_body（L460-733）逐格求值回填
```

三个生产调用方：附注页 apply_formulas 端点（disclosure_notes.py ~L1452）、
note_workpaper_pull_service._apply_note_formulas（~L215）、一次性脚本 purge_orphan_push_states.py。

## 1. R2 失败统计口径分层（波次 1）

**改动点**：`note_formula_provenance.py::execute_with_run` L305-310 的 failed_count 计算。

现状：
```python
run.failed_count = sum(
    1 for item in rows
    if item.get("status") in {"failed", "error"}
    or (item.get("status") == "skipped" and item.get("reason") != "审核类公式不回填单元格")
)
```

设计：
- 新增 `skipped_count` 列（NoteFormulaRun ORM + 迁移 V293/R293，`ALTER TABLE ... ADD COLUMN IF NOT EXISTS skipped_count integer NOT NULL DEFAULT 0`）；
- failed_count 只计 `status in {failed, error}`；
- 设计性跳过（skipped 且 reason ∈ 设计性枚举：NO_VALUE 投影空行/行超界/循环引用/空行不算比例/审核类不回填）计 skipped_count；
- **非设计性 skipped**（原因不在枚举内的）仍计 failed（保守：未知原因当缺陷）；
- status 判定：failed_count>0 → partial/failed 语义不变，skipped 不影响 status；
- `result` 里同步返回 `skipped` 计数供前端/日志消费。

设计性跳过 reason 枚举从执行器现扫钉死（note_formula_generator.py L600-700 区间的 reason 字面量），
守卫断言枚举与执行器字面量一致（防执行器加新 reason 忘同步）。

## 2. R3 死锁治理（波次 2）

**现状三套锁**：
| 写者 | 锁 | 位置 |
|---|---|---|
| wp_disclosure_sync_service.sync_from_workpaper | SELECT FOR UPDATE 行锁 | L818+ |
| disclosure/note_section_write_kernel.py | advisory ns `0x6E6F7465` + key `note_section:{pid}:{year}:{section}` + FOR UPDATE | L~224 |
| note_formula_provenance._advisory_lock | advisory（hashtextextended 无 ns）key `note_formula:{pid}:{year}:{section}`；SELECT 无 FOR UPDATE | L202 / generator L505 |

**设计（初版）**：执行器 advisory 锁统一进 write_kernel 命名空间 + SELECT 补 FOR UPDATE。

**🔴 真库演练推翻 FOR UPDATE 部分（2026-12-20 实施裁决）**：
- 初版按设计补了 `SELECT ... FOR UPDATE`，但重药安徽真库复验（job 12fc1a9f）证明：离屏链
  多章节并发刷新时，多事务各自 FOR UPDATE 不同章节会因连接池交错成环、**加剧**死锁
  （治理后单轮 9 次 vs 治理前更低）。
- **裁决：回退 FOR UPDATE**。同章节串行已由 advisory 锁（execute_with_run 先拿）保证，
  跨章节是不同行、无需行锁互斥。锁序铁律 = 先 advisory → 再写（不加行锁）。
- 回退后（job 467d99ca）死锁从单轮 9 次降到 3 次（八、6/八、16，ShareLock 交叉等待），
  **改善显著但未根除**。剩余 3 次属离屏渲染器多章节并发模型的深层问题（空章节也触发
  ShareLock 交叉），超出本 spec「锁命名空间统一」范围 ⇒ 另立并发模型治理项，不在此假绿。

**最终实施**：
- `execute_note_formulas` 章节锁改用 note_section_write_kernel 同一 advisory（同 ns 同 key）；
- 执行器读章节 SELECT **不加** FOR UPDATE（真库裁决，注释钉死）；
- 锁序铁律 = 先 advisory → 再写。

## 3. R4 通道竞争治理（波次 3）

**现状**：formula_push note_writer 写章节记 `last_sync_source='formula_push'`；workpaper 同步记
`last_sync_source='workpaper'`；互不感知对方存在 ⇒ 八、18 型陈旧无告警。

**设计**（轻量，不建 big table）：
- formula_push 写附注章节成功后，若该章节 `last_sync_source='workpaper'` 且 `last_sync_at` 晚于本次
  推送 ⇒ 说明推送在覆盖更新的底稿数据（陈旧推送），在 formula_push_run detail 记 warning；
- 反向：workpaper 同步覆盖 formula_push 写过且底稿侧无对应披露数据的章节 ⇒ sync 结果里回报
  `overridden_formula_sections` 列表（前端附注页「此数据由底稿同步」提示条已有，补公式覆盖提示）；
- 不做自动合并/仲裁（超出范围），只做**可发现性**。

## 4. 不做的事（防膨胀，与 requirements R5 对齐）

- 公式定义体系合并（table_data._formulas → formula_meta）：另立 spec；
- 附注勾稽接门禁：另议；
- UI 合并：不做；
- 反转底稿数值权威：不做（审计正确性）。

## 5. 迁移与兼容

- V293/R293：`note_formula_run` 加 `skipped_count` 列（NOT NULL DEFAULT 0，IF NOT EXISTS）；
- 历史行 skipped_count=0（旧口径数据不回填，语义注记在迁移注释）；
- ORM `NoteFormulaRun` 同步加列；三层一致（DB/ORM/service）。

## 6. 测试与守卫

- R2：新守卫断言 failed_count 只含真缺陷 + skipped 枚举与执行器字面量一致（变异：执行器加新 reason
  不同步枚举 ⇒ 红）；既有 `test_note_formula_run_failure_durability.py` / `test_formula_provenance_report_schema.py` 不回归；
- R3：锁序守卫（三写者同锁序 AST/文本断言）+ 真库并发演练死锁 0；
- R4：构造 formula_push 覆盖新 workpaper 数据场景 ⇒ warning 产出；
- 回归：附注公式相关 ~25 个测试文件（test_note_formula_* / test_note_workpaper_pull_service /
  test_disclosure_sync_characterization / test_formula_push_batch_c_note 等）对 HEAD 基线差集新增红 0。

## 7. 波次划分

| 波次 | 内容 | 依赖 |
|---|---|---|
| 1 | R2 统计口径分层（迁移 V293 + ORM + execute_with_run + 守卫） | 无 |
| 2 | R3 锁统一（kernel advisory + FOR UPDATE + 锁序守卫 + 真库演练） | 无（与波次 1 并行亦可，文件不重叠） |
| 3 | R4 通道竞争可发现性（push/sync 双向 warning + 构造验证） | 波次 1/2 后 |
| 4 | 回归差集 + 真库一键刷新复验 + 提交推送 | 全部 |
# 需求：公式推送附注锁序接入与附注公式可诊断性

来源：2026-12-22 公式管理第六轮体检（`tmp_fm_eval_1222/y_audit_*.txt`、`y_verdict.txt`），用户「按你建议来」。
体检列的三项里 **B（D5 裸 KeyError `'end'`）经核实已由 `a88e30fbf`（2026-12-12 22:49）修复，本 spec 不含**。

## R1 公式推送的附注写入接入章节 advisory 锁序（真缺陷，今天仍在发生）

**现状（真库实测）**：`formula_push` 的 note 阶段写 `disclosure_notes` 时只取项目级咨询锁
`formula_push:{project_id}:{year}`（`engine.py:170 _advisory_lock`），章节行直接
`SELECT … with_for_update()`（`engine.py:729-736`），**不在 `note_section_lock_order` 协议内**。
与附注公式执行器 / 离屏刷新并发时两边持有集相交、获取时机相反 ⇒ PG 判 ShareLock 死锁。

实测证据（重药安徽，`y_verdict.txt`）：
- 12-22 单日 **14 张底稿**推送失败（D3 / F1 / F2 / G2 / G3 / G4 / G7 / H2 / H3 / I1 / K1 / K6 / K8 / L4），
  12-21 另 5 张（F2 / H2 / K9 / L4 / N5），错误全是 `DeadlockDetectedError`
- 死锁 SQL 是 `SELECT disclosure_notes.*`，对手方时刻完全重合：
  push_run 01:45:42~01:45:55 vs `note_formula_run` 01:45:42.438 / 01:45:44.857
- 失败后 `engine.py:480` 回滚整张底稿保存点 ⇒ 该底稿本次推送全部白跑

**要求**：
1.1 推送的 note 阶段在取任何 `disclosure_notes` 行锁之前，按 `note_section_lock_order.acquire_section_locks`
   拿到本次要写章节的 advisory 锁；取锁在**进入逐规则循环之前整批**完成（与 sync 批量编排同一做法 ——
   逐条取会退化成规则声明序，仍可成环）。
1.2 章节号动态定位（`engine.py:748-765` 按 `section_title` + 章节前缀 `LIKE` 回退）不得在未持 advisory 锁时
   锁住候选行：定位查询改为不带 `with_for_update`，定位到真实章节号后再按协议补取该章节的 advisory 锁，
   然后才取行锁。
1.3 锁序不得与现有协议成环：推送侧顺序固定为「项目级 `formula_push` 锁 → 章节级 `note_section` 锁 → 行锁」；
   附注侧写者只取章节级与行锁，不反向等项目级锁。该顺序须有守卫钉住。
1.4 非 PG 方言（SQLite 测试库）no-op，与 `acquire_section_locks` 既有语义一致。

**验收**：真库并发演练（推送与附注刷新同时跑）死锁增量为 0；对照组（不接锁序）能复现死锁，否则判据空转。

## R2 附注公式运行记录可回溯逐格失败（可诊断性）

**现状**：`note_formula_run` 只有计数列（13 列），`error_summary` 仅在执行体抛异常时由
`record_run_failure`（`note_formula_provenance.py:288`）写入；status='partial'（有 failed 格）时
执行体正常返回、没有异常对象，`error_summary` 结构性恒 NULL，逐格失败原因全丢。
对比 `formula_push_run` 有 `detail` jsonb 存逐底稿明细。

**已证实不是现行缺陷的部分**：partial 共 6298 次 / failed 80765 **全部**落在 R2 口径分层提交
（`3d52da076`，2026-12-20 18:05）之前，分界后 **0 条 partial**。即当前 `failed_count` 恒 0，
本项是防患不是救火。

**要求**：
2.1 `note_formula_run` 增加逐格失败明细（章节内 cell key + 状态 + reason），只在有 failed 格时写，
   容量设上限（避免一节几千格把 jsonb 撑爆），超限截断并标注「还有 N 条未列出」。
2.2 `failed_count > 0` 的运行记录必须能回答「哪几格、为什么」；`skipped_count` 的设计性跳过不进明细
   （它们是预期行为，进明细会淹没真失败）。
2.3 明细写入失败不得影响公式执行结果（与 `record_run_failure` 同样「留痕尽力而为」）。

**验收**：构造一条未知 reason 的跳过（绕过设计性枚举）⇒ 运行记录 status=partial 且明细里能看到该格与原因；
去掉明细写入 ⇒ 守卫打红。

## 不做
- 不改 `failed_count` / `skipped_count` 的口径（`3d52da076` 刚分层完，再动会推翻刚验收的结论）
- 不回填历史 partial 行的明细（旧口径数据，无源可回填）
- 不动 `formula_push` 的项目级锁粒度（它防的是「两个推送互相覆盖」，与本 spec 的章节锁正交）
- 39 科零绑定、G~N 真库 0 覆盖：属「底稿未录入」与「宁缺勿造」，不在本 spec

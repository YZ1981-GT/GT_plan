# 设计：公式推送附注锁序接入与附注公式可诊断性

## D1 推送 note 阶段接入章节 advisory 锁序（R1）

### 现状结构
`_push_workpaper`（`engine.py:594-670`）在逐条目 CAS 写完底稿后进 note 阶段：

```python
if push_note:
    for rule in (r for r in rules if r.stage == "note"):
        section = await _push_note(ctx, rule=rule, ...)   # engine.py:648-667
```

`_push_note`（`engine.py:713` 起）自己按规则声明的章节号取行锁：
- `729-736`：`SELECT DisclosureNote WHERE note_section == section … with_for_update()`
- `748-757`：章节标题不匹配时按 `section_title` + 章节前缀 `LIKE` 回退，**也带 `with_for_update()`**，
  且可能锁住多行（`scalars().all()`），命中唯一时把 `section` 改写成实际章节号（`763`）

### 为什么会成环
`note_section_lock_order` 模块 docstring 已写明环型 2 的成因：「单章节事务按调用方给定顺序逐行
`SELECT FOR UPDATE`，它在 advisory 协议外，与批量事务交错时两边持有集相交、获取时机相反」。
推送就是这种事务 —— 它持有的是项目级 `formula_push` 锁（附注侧不等这把），章节行锁则完全裸奔。
附注公式执行器 `_advisory_lock`（`note_formula_provenance.py:231`）已按 `note_section:{pid}:{year}:{section}`
取锁，两边于是在**行锁层**互等。

### 改法
1. **整批取锁点放在 note 循环之前**（而不是 `_push_note` 内部逐条取）。理由同 sync 批量编排：
   逐条取会退化成「规则声明序」，两个推送 / 推送与 sync 之间仍可能顺序相反。
   新增 `_acquire_note_section_locks(ctx, rules, sources)`：收集 `rule.target.sections.get(template_type)`
   的非空章节号 → 交给 `note_section_lock_order.acquire_section_locks`（它自己排序去重）。
2. **动态定位查询去掉 `with_for_update`**（R1.2）：它的用途只是「按标题找出真实章节号」，不需要锁。
   定位命中后对新章节号**补取一把** advisory 锁再继续（事务级锁幂等；此时尚未持有该章节的行锁，
   补取不会与已持有的锁构成环 —— 已持有的是别的章节的 advisory，advisory 之间不成环）。
3. **锁序固定为**：项目级 `formula_push:{pid}:{year}` → 章节级 `note_section:{pid}:{year}:{section}`（排序）→ 行锁。
   附注侧（执行器 / sync / stale）只取后两层，不反向等项目级锁 ⇒ 不成环。

### 为什么不改成「推送也放弃行锁」
行锁是 CAS 语义的一部分（`FROZEN_NOTE_STATUSES` 判定与 `table_data` 读改写之间不能被插入）。
note-stale 那轮的教训是「加行锁可能适得其反」，但这里不是加行锁，是**给已有行锁补上游 advisory 串行化**，
与该 spec R2.1 的修法同构。

### 守卫
- AST 守卫：`_push_note` 的 `DisclosureNote` 查询里不得出现 `with_for_update`（定位查询），
  且 `_push_workpaper` 的 note 循环前必须调 `acquire_section_locks`（钉住调用存在与位置）。
- 锁序守卫：推送路径取锁顺序与 `note_section_lock_order.ADVISORY_NAMESPACE` 一致。

### 真库验收（必须有对照组）
推送与附注刷新并发跑 N 轮，比 `pg_stat_database.deadlocks` 增量；**对照组 = 临时关掉章节锁**
（环境变量或直接改内存函数）必须能复现死锁，否则判据空转（note-stale 那轮踩过「对照组打不红 = 没有验收」）。

## D2 附注公式运行记录逐格失败明细（R2）

### 现状
`note_formula_run` 13 列无明细；`error_summary` 只在 `record_run_failure`（异常路径，status 恒 `failed`）写。
`execute_with_run`（`note_formula_provenance.py:352-382`）正常收尾时只写四个计数。

### 改法
迁移 `V294 / R294` 加一列 `failed_details jsonb NULL`（不复用 `error_summary`：那是异常摘要文本，
语义是「整次运行挂了」，和「逐格失败清单」不是一回事，混用会让两类诊断互相覆盖）。

`execute_with_run` 在统计循环里顺带收集被判 failed 的格：
```python
failed_items.append({"cell": item.get("cell"), "status": status, "reason": reason})
```
只在 `failed > 0` 时写，上限 `_FAILED_DETAIL_CAP = 50` 条，超限写
`{"truncated": True, "total": failed, "listed": 50}` 同级标注。
设计性跳过（命中 `_DESIGN_SKIPPED_REASONS`）与 `skipped_manual` 不进明细（R2.2）。

写明细本身不抛（R2.3）：它在已有的 `await db.flush()` 之前赋值，列不存在时（迁移未落）
`table_available` 已经挡在外层；赋值用 `setattr` 容错不做额外 I/O。

### 守卫
- 未知 reason 的跳过 ⇒ status=partial 且 `failed_details` 含该格与原因
- 设计性跳过 ⇒ `failed_details` 为 NULL（不被噪声淹没）
- 超过 50 条 ⇒ 截断标注
- 变异：去掉明细收集 / 把设计性跳过也收进来 ⇒ 守卫各自打红

## 验证
- 单测：锁序（SQLite no-op + PG 取锁调用）、明细三态、截断
- 变异：锁序去掉调用、定位查询改回 `with_for_update`、明细四组
- 真库：并发演练死锁增量 0 + 对照组复现；重药安徽推送复跑 14 张失败底稿转为成功
- 回归差集：`formula_push` / `formula_hub` / `note_formula` 相关选集对 HEAD 基线新增红 0

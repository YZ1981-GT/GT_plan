# 附注 stale 并发死锁根除 — 需求

> 源于 `note-formula-disclosure-chain-closure` 任务 2.5 遗留：advisory 锁统一后死锁从单轮 9 次降到 2~3 次但未根除，剩余 ShareLock on transaction 交叉属离屏并发模型深层问题，经用户拍板（2026-12-21）另立本 spec。
> 调查证据：context-gatherer 全链报告（本目录 design.md §1 事实清单）。

## R1 坐实成因（设计前置，不坐实不动代码）

- R1.1 真库 EXPLAIN 验证 `_ids_locked_in_order` 子查询的实际执行计划：当前是否 seq scan（若是，`ORDER BY id FOR UPDATE` 的「按 id 顺序取锁」假设不成立，实际加锁顺序=堆顺序）。
- R1.2 双事务复现脚本：构造两个并发事务各自批量 `clear_note_stale`（章节集合重叠、获取顺序不同），在真库稳定复现 ShareLock on transaction 死锁；治理后同脚本零死锁。

## R2 全局锁序统一（主方案）

- R2.1 stale_state 的 mark/clear 批量写纳入 advisory 协议：入口取 `note_section:{pid}:{year}:{section}` 命名空间 advisory 锁，**按章节字符串排序逐把获取**（全局排序获取即无环），升格「advisory → 行锁 → 写」为全平台唯一锁序。
- R2.2 `_ids_locked_in_order` 的假前提修复：按 R1.1 结论选择实现（应用侧先查 ids 排序后分条写 / 或保留单语句但放弃锁序假设改走 R2.1 串行化），禁止保留「子查询 FOR UPDATE 保证 id 序」的注释性谎言。
- R2.3 sync_from_workpaper / sync_from_html 的事务内 advisory 获取与批量 clear 的锁获取顺序一致化（单章节事务取同 key advisory 后再动行）。

## R3 项目级 stale 串行化（备选/叠加，按 R1 结论定）

- R3.1 若 R2 组合后仍有环（mark 整项目 × clear 章节集），批量 stale 写前取一把 `note_stale:{pid}:{year}` 粗粒度 advisory 锁做项目级串行；stale 清理是维护性写、频次低，串行代价小。

## R4 死锁兜底重试

- R4.1 sync-from-workpaper 端点与离屏 provider 对 `asyncpg DeadlockDetectedError` 做有限次退避重试（幂等重放），作为兜底而非替代；重试次数与退避参数进配置，超限如实报失败不吞。

## R5 验证与收口

- R5.1 守卫：锁序 AST 守卫扩展（stale_state 入口必须取 advisory、排序获取；禁回退裸批量 FOR UPDATE）+ 复现脚本入测试资产。
- R5.2 真库多轮演练：重药安徽 + 和平物流一键刷新各 ≥3 轮，死锁计数 0（对比治理前基线 2~3 次/单轮）。
- R5.3 note-formula-disclosure-chain-closure 任务 2.5 的「未根除」标注随本 spec 收口更新。

## 非目标

- 不改前端 CONCURRENCY=4 与并查集分组（写竞争守卫已正确，本 spec 治的是后端事务间锁序）。
- 不动 note_formula 执行器既有 advisory 协议（已验证正确）。
- 不做 stale 机制本身的语义变更（粘性态/三态规则不变）。
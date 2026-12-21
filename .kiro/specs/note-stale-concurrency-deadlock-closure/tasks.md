# 附注 stale 并发死锁根除 — 任务

> 依据 requirements R1~R5 与 design §2。铁律：任务完成须有实际代码+测试证据；R1 不坐实不动 R2 代码。

## 波次 1：坐实成因（R1，设计前置）

- [ ] 1.1 真库 EXPLAIN 验证 `_ids_locked_in_order` 子查询执行计划（是否 seq scan），结论写 design §1.2 补记
- [ ] 1.2 双事务复现脚本：两个并发事务批量 clear 重叠章节集合，真库稳定复现 ShareLock 死锁；脚本入测试资产（隔离库或真库 savepoint），治理前打红（有死锁）

## 波次 2：全局锁序统一（R2，主方案）

- [ ] 2.1 stale_state mark/clear 入口纳入 advisory 协议：章节排序逐把取 `note_section:` key advisory 锁后再行更新；docstring 假前提修正
- [ ] 2.2 `_ids_locked_in_order` 按 1.1 结论处置（简化去 FOR UPDATE / 或保留+计划守卫）
- [ ] 2.3 sync_from_workpaper / sync_from_html 事务内 advisory 获取与批量 clear 锁序一致化
- [ ] 2.4 守卫扩展：stale_state 入口必须取 advisory + 排序获取；禁回退裸批量 FOR UPDATE（AST）；变异打红

## 波次 3：兜底与（条件）项目级串行（R4 / R3）

- [ ] 3.1 sync-from-workpaper 端点 DeadlockDetectedError 有限退避重试（幂等重放，参数进配置，超限如实失败）+ 测试
- [ ]* 3.2 仅当波次 2 后复现脚本仍出环：加 `note_stale:{pid}:{year}` 项目级 advisory 串行锁（R3）；否则 YAGNI 不做并记录裁决

## 波次 4：验证与收口（R5）

- [ ] 4.1 回归：note_formula 锁序守卫 3 例 + stale_state 测试 + sync 域测试全绿；变异验证
- [ ] 4.2 真库多轮演练：重药安徽 + 和平物流一键刷新各 ≥3 轮死锁计数 0（对比基线 2~3 次/单轮）；复现脚本治理后零死锁
- [ ] 4.3 note-formula-disclosure-chain-closure 任务 2.5 标注更新（指向本 spec 收口）+ 提交推送 + INDEX/CATALOG 双守卫全跑
# 任务：底稿批量增量导出基线完整性

## Wave 1：基线纯逻辑

- [x] 1.1 定义 v2 data-only 基线与 `addr_id` 稳定键，旧 / template 记录忽略
- [x] 1.2 导出循环登记 `computed_hashes`，与 ZIP manifest 裁剪解耦
- [x] 1.3 实现累计合并，保留未选、不可见、未变化和 fail-soft 条目
- [x] 1.4 连续三轮、部分循环、only-with-data、模板隔离与键碰撞单测

## Wave 2：持久化与同步路由

- [x] 2.1 抽 `persist_incremental_baseline`：项目行锁、重读 JSON、只改目标键、失败不吞
- [x] 2.2 调整结果边界：ZIP finalize / AES 复核成功后才允许准备基线更新
- [x] 2.3 同步 data 路由在项目锁内 persist + commit；失败 rollback；template 不写
- [x] 2.4 incremental 全部 unchanged 返回可行动中文 422；非增量零 Tab 仍 422
- [x] 2.5 PG 事务与并发测试：成功可见、失败不可见、其他 wizard_state 键不丢

## Wave 3：异步 worker

- [x] 3.1 改为临时文件写入 + `os.replace`，落盘后 persist + commit，最后标 complete
- [x] 3.2 写盘 / replace / persist / commit 故障全部 fail，回滚并清孤儿文件
- [x] 3.3 同步+异步共享行锁累计合并，模板异步不推进数据基线

## Wave 4：前端接线（移出本 spec）

前端 async 状态、SSE 完成下载与取消语义属于独立体验功能，不是修复基线完整性的必要条件；现有 UI 保持同步导出，后端 async API 仅修正事务与原子文件边界。本轮不新增前端功能，也不把移出范围伪标为完成。

## Wave 5：真实验收与收尾

- [x] 5.1 重药安徽浏览器跑首次 / 无变化两轮并恢复基线；单格变化在隔离测试三轮覆盖
- [x] 5.2 变异验证：删 commit、覆盖而非合并、模板写基线、提前写基线、吞错、raw ZIP 哈希均打红
- [x] 5.3 HEAD 基线失败集合差集新增红 0，更新 INDEX/CATALOG/memory 与验收记录

## 2026-12-24 实施与验收摘要

- 基线：新增 v2 data-only `{addr_id: sha256}`；`computed_hashes` 在 unchanged 前登记，行锁后累计合并并保留 `wizard_state` 其他键。原始 XLSX 字节哈希因 ZIP 时间 / Office core 元数据每轮漂移，真实浏览器抓到后改为按排序解压成员的语义哈希并排除 `docProps/core.xml`。
- 事务：同步路径按「生成完整 ZIP / AES 复核 → persist → commit → 返回流」；异步路径按「生成 → 临时文件 → `os.replace` → persist → commit → complete」，任一失败 rollback 并清理文件；模板不读写数据基线。
- 验证：非 PG 合并选集 120 passed（最终总数以回归记录为准）；一次性 `gt_bulk_baseline_*` PG 库验证 commit / rollback 与两个 stale identity session 并发合并，残留库 0；变异 6/6 KILLED 并按字节哈希还原。
- 浏览器：重药安徽仅选 F，首次 200 下载 483571 bytes，基线 47 键且非 F 键 0；第二轮 47 条 unchanged 返回中文 422；console / page / 相关失败请求均 0。验收前该 key 不存在，完成后已删除并核对恢复。
- 回归：288 个 HEAD 测试文件候选 220 failed / 8527 passed，基线 225 failed / 8506 passed；失败集合新增 0、转绿 5。10 个新增测试文件 70 passed / 1 pg_only skipped；PG 用例另在一次性库真实通过。
- 全局生成物：CATALOG `--check` 与 4 个守卫通过；INDEX 27 例中 24 通过，3 例只因并发 spec `checklist-response-write-contract-closure` 仍在任务 9 且尚未登记活跃行，本批两个 spec 的行与进度已更新。writer inventory 在比较前被同一并发 spec 的迁移中 overlay 旧 writer ID 阻断；未擅自重生成或改其 overlay。
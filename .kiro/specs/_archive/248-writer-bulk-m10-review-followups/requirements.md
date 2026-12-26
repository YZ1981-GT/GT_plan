# 需求：writer / 批量导入导出 / M10 复盘后续修复

## 背景

`checklist-response-write-contract-closure`（`_archive/245`）与 `bulk-export-incremental-baseline-integrity`（`_archive/244`）已随 v1.0.678 推送。复盘与本轮现扫发现以下相邻缺陷：

- **writer 清册失真**：spec 245 把 63 个写入点改成 `writer = await ChecklistResponseWriter.for_workpaper(...)` + `writer.upsert(...)`。清册生成器只解析模块函数和 `<导入类>.method` 静态调用，看不到实例方法调用，这 63 行掉出 writer 集合，overlay 里的裁决变成「源码不存在」，`--check` 失败（HEAD 前一版已因 `_upsert_d1_cell` 红 1 行，本次 65 行）。
- **manifest 双哈希混用**：spec 244 把 `files[].sha256` 改成 XLSX 语义哈希，导入侧仍按原始字节核对，原样导出的数据包导回必报「SHA256 完整性校验失败」。
- **导入门禁与回填流程冲突**（HEAD 起就有）：导入按原始字节逐文件核对，用户改过任何一个文件、或按 README 删掉未修改的文件，整包都被拒；原 spec Req 2.8 与 README 要求「删改的文件标 missing、继续导入」。直接放开又会让未修改的空模板表写入 `[]`，清空库里已有明细（D3 适配器忽略冲突策略，`writer.upsert(item_id, remark="[]")`）。
- **导入未绑定路由项目**：`align()` 用 manifest 里的 `wp_id` 优先于当前项目拓扑，逐资源 preflight 也不校验底稿属于路由项目；同一用户对两个项目都有编辑权时，把 A 项目的包传到 B 项目的导入端点，会写进 A 项目的底稿。
- **M10 明细两套存储**：后端导入写 `M10-2-row-0001` + `conclusion` + snake_case，前端保存写 `M10-2-row-{n}-data` + `remark` + camelCase，导出只读 `conclusion`。
- **writer 并发与留痕**：`for_workpaper` 解析 active 底稿后不加锁，生产调用方基本不传 `updated_by`。

## R0 writer 清册保真

1. 生成器 SHALL 把「持有某类实例并调用该类中直接以 SQL 写内容库的方法」的函数识别为委派 writer；spec 245 迁移的写入点 SHALL 重新出现在清册里，原裁决继续有效。
2. 源码里已删除的函数 SHALL 从 overlay 移除裁决（实施时改定：记入 `retired_adjudications` 会被 writer 门禁判为 `retired_writer_not_verifiable`，退役记录本身就是红；删除事实由 git 历史与生成器「源码不存在」检查承担）。
3. 清册中出现的每个 writer SHALL 有裁决；`generate_workpaper_writer_inventory.py --check` SHALL 通过。

## R1 manifest 双哈希

1. `files[].sha256` SHALL 是 ZIP 内该文件原始字节的 SHA-256，可用通用工具离线核对。
2. `files[].content_sha256` SHALL 是 XLSX 语义哈希，只用于增量基线；基线登记与比较 SHALL 用它。
3. 原样导出的包 SHALL 通过导入侧 ZIP 检查并能预检。

## R2 导入门禁

1. 用户改过的文件 SHALL 照常导入，不得因与导出时不一致而整包拒绝。
2. manifest 列出但 ZIP 中被删掉的文件 SHALL 标 `missing` 并继续导入其余文件。
3. 与导出时原始字节一致或语义哈希一致的文件 SHALL 跳过、不写库、不建快照，报告标「未修改，已跳过」。
4. ZIP 成员损坏（CRC 校验失败）SHALL 整包拒绝，零写入，给出中文原因。

## R3 导入绑定路由项目

1. 导入写入的底稿 SHALL 以当前项目的导入拓扑为准，manifest 里的 `wp_id` 只用于一致性核对。
2. manifest 的 `project_id` 或某个 `wp_id` 与当前项目不一致 SHALL 整包拒绝，零写入，中文原因说明是其他项目的包或导出后底稿已重建。
3. 逐资源 preflight SHALL 校验底稿属于调用方给出的路由项目，不属于时按统一 404 拒绝；所有调用方 SHALL 传入路由项目。

## R4 M10 明细单一存储

1. M10 明细 SHALL 只有一种落库形态（条目键、字段名、存储列统一）。
2. 读取 SHALL 兼容已落库的旧形态；保存、导入、导出 SHALL 只用权威形态。
3. 导入 → 编辑 → 删行 → 刷新 → 导出 → 再导入 后，行数与数值一致、无重复行。

## R5 writer 加固

1. PostgreSQL 下解析 active 底稿 SHALL 对该行加共享锁，并发软删不能在其后写入孤儿条目。
2. HTTP 写入与用户发起的后台任务写入 SHALL 记录操作人。
3. 同一底稿同一条目键的并发写 SHALL 只留一行（真 PG 测试）。
4. 生产代码 SHALL NOT 绕过 writer 用 ORM 直接新增或合并 `ChecklistResponse`（守卫）。

## R6 验收

1. 后端改动有真 PG 或隔离库测试；用户可见流程有真实浏览器实测（bulk 原包导回、改包导回、M10 往返）。
2. 共享库测试数据精确恢复并核对。
3. 与 HEAD 基线失败集合比，新增红为 0。
4. 本轮不提交、不推送。

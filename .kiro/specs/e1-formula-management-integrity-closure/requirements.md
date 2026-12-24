# 需求：E1 公式管理可诊断性与完整性最终收口

## 背景

`e1-value-coverage-and-crosscheck` 已把 E1-1 / E1-3 的 14 个公式条目转成真实值来源，
但复盘仍发现三类端到端缺口：

1. E1 勾稽缺数据时由 `subject_checks()` 返回 `None`，运行记录不留痕，公式中心无法区分
   “从未刷新”和“已执行但数据不足”；
2. checklist 保存与值来源写入是两个事务，事件在 500ms 防抖前可丢；统一刷新又先关联、后推送，
   推送改完 E1 键后来源可能立即过期；
3. E1-3 缺失或重复 row id 时，页面合计包含该行但逐行值来源跳过，形成不可追溯差额。

本 spec 只收口 E1 已有公式管理链路，不给没有真实数据的公式造值。

## R1 数据不足原因进入运行记录并可见

1. WHEN E1 check producer 被执行 THEN 四个已映射勾稽 SHALL 总是写入本次运行记录：
   已比较写布尔结论；缺数据写 `status="not_executed"`、`ok=null`、稳定 `reason_code` 与中文 `reason`。
2. 缺数原因 SHALL 至少区分：审定行缺失、试算表数缺失、调整分录缺失、余额调节表缺失、
   银行明细缺失、两表没有同账号。
3. `subject_checks()` SHALL 保持旧契约，只返回已执行的布尔勾稽，确保一致性门禁不把数据不足误判失败。
4. 运行记录 JSONB SHALL 向后兼容旧 `{ok: bool}`；未知状态或结构损坏 SHALL 按读取失败降级，不猜结论。
5. 公式中心 SHALL 显示四态：一致 / 差异 / 数据不足（带具体原因）/ 未刷新；真正前端现算的条目仍显示“页面实时计算”。
6. 未映射的 `e1.adjudication_vs_stored_total` SHALL 继续只进运行记录，不臆造元数据条目。

## R2 E1 值来源写入可靠且新鲜

1. WHEN checklist 来源记录生成非空 THEN 保存失败 SHALL 不执行 prune，返回写入数 SHALL 是实际写入数，不得用计划条数假报成功。
2. WHEN E1 checklist 批量保存提交成功 THEN 系统 SHALL 立即尝试独立事务刷新 E1 值来源；成功后事件处理器不得重复刷新，失败时保留事件异步重试且不回滚业务保存。
3. WHEN 任意公式推送包含 E1 THEN 推送提交后 SHALL 重建并提交 E1 值来源，消除“先关联、后推送”造成的刚刷新即过期。
4. 公式中心读取 E1 时 SHALL 以当前 `checklist_responses` 走生产计算函数生成 expected，和 provenance 的 key/value/更新时间精确核对。
5. 健康状态 SHALL 区分 `fresh / stale / missing / invalid / no_source`，并包含 expected/actual 数量和中文原因。
6. 健康检查 SHALL 只读、fail-open；读取失败显示“无法核验”，不得阻断公式列表。
7. 前端 SHALL 在 E1 公式管理中只显示一条科目级健康提示，避免每行重复；fresh 也应明确显示已同步。

## R3 银行明细行身份完整

1. 前端加载和保存 E1-3 行时 SHALL 使用同一 canonicalizer：保留第一个非空唯一 id；
   对缺 id 与第二个起的重复 id 生成新的稳定唯一 id。
2. 修复后的 id SHALL 与 rows、variant、跨表合计在同一批保存中提交；更新和删除 SHALL 不再命中多行。
3. 后端批量保存入口 SHALL 对非空的 `E1-bank-detail-rows` 做防御校验，缺 id / 重复 id / 非数组返回 422；
   `null / ""` 保留为未填写态、`[]` 为合法空数组；其他 checklist 条目行为不变，且不得静默改写客户端 JSON。
4. provenance 层 SHALL 继续防御性跳过非法行；E1 source health SHALL 把身份异常标为 `invalid`。
5. 已有真实项目合法 id SHALL 原样保留，不因打开页面产生无意义改写。

## R4 计算契约收敛

1. `e1_bank_values` SHALL 不再依赖 `e1_calc` 的私有解析 / 归一函数。
2. E1 银行行 JSON 解析、legacy section/group 回落、fxRate 三态 SHALL 经窄公开纯函数复用。
3. 前后端 parity、既有推送结果和 440 条真库来源值 SHALL 保持不变。

## R5 验证与真实验收

1. 新协议 SHALL 有旧记录、新 not_executed、未知状态、缺 check id、最近运行覆盖旧运行的测试。
2. 值来源 SHALL 有保存失败不 prune、实际写入计数、推送后重建、fresh/stale/missing/invalid/no_source 测试。
3. 行 id SHALL 有缺失、重复、二次 canonicalize 幂等、后端 422、合法行不变测试。
4. 改动 SHALL 通过 E1 元数据、绑定、独占键、行数门、前后端定向回归与变异测试。
5. SHALL 用真实项目验证 health=fresh、四态文案和零控制台 / 请求错误；破坏性 stale/invalid 场景只在事务回滚或隔离环境演练。

## R6 旧 spec 收口与归档

1. SHALL 修正 `e1-value-coverage-and-crosscheck` 的 R2.2、R4.3、R4.4、绑定计数和提交标签文档漂移。
2. 旧 spec SHALL 移入执行时现取的下一 `_archive/NNN-*` 目录，INDEX 由活跃行转历史行，CATALOG 重生成。
3. 本 spec 完成后 SHALL 如实记录验证边界；是否同批归档以全部任务及守卫结果为准。

## 明确不做

- 不给真实 144 行均无数据的对账单 / 函证差异补值；
- 不给真实项目覆盖为 0 的数字货币 / 应计利息造写入方；
- 不把 rich not_executed 强制推广到其他科目；协议只做兼容扩展，其他科目可后续 opt-in；
- 不新增数据库迁移，运行记录继续使用 JSONB 可选字段；
- 不把 provenance 失败反向变成 checklist 保存失败；业务保存仍优先成功，但健康状态必须能暴露失败。

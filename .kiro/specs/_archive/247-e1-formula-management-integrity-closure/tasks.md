# 任务：E1 公式管理可诊断性与完整性最终收口

- [x] 1. 固化基线与契约
- [x] 1.1 记录当前 E1 真库来源数、检查运行记录与浏览器四态基线
  - 基线：8 个活动 E1 项目；旧运行 `e3f3675d…` 的 E1 checks 只有 `tb_diff` / `adjudication_vs_stored_total` 两条布尔结果
  - _需求: R1, R2, R5_
- [x] 1.2 补 wire schema 与 source health 的纯函数红灯测试
  - legacy bool、rich not_executed、未知状态、五态 health 与 UTC 时间均有守卫
  - _需求: R1.4, R2.4-R2.6_

- [x] 2. 数据不足原因链
- [x] 2.1 在 `e1_extra_checks` 实现 rich outcomes 与稳定原因码
  - `subject_checks` 旧布尔契约不变
  - _需求: R1.1-R1.3_
- [x] 2.2 扩展 `RunResult.add_check`、运行记录读取和 `attach_check`
  - 旧 JSON 形状兼容；缺 check id 仍是未刷新
  - _需求: R1.4_
- [x] 2.3 E1Binding 接 rich 入口，前端显示“数据不足”及具体原因
  - 未映射第五项不新建公式条目
  - _需求: R1.5, R1.6_

- [x] 3. 值来源写入可靠性
- [x] 3.1 修 `save_and_prune` 实际计数与保存失败不 prune
  - `upsert_values` 实证返回计划记录数且每次 upsert 推进 `updated_at`；局部写故障注入不 prune
  - _需求: R2.1_
- [x] 3.2 E1 checklist 保存后同步刷新，事件只作失败兜底
  - 同步成功事件带 `e1_sources_synced`；失败不带，由事件重试
  - _需求: R2.2_
- [x] 3.3 公式推送提交后统一重建 E1 值来源
  - persistence post-commit hook 在通知前经独立事务重建；dry-run / 非 E1 / 非 pushed 跳过
  - _需求: R2.3_

- [x] 4. Source health
- [x] 4.1 实现 E1 expected/actual/更新时间/身份完整性的五态健康计算
  - source 时间按真实 adjudication 输入 item 集计算，禁止从 provenance 输出前缀反推
  - _需求: R2.4-R2.6, R3.4_
- [x] 4.2 E1 `facts_loader` 把科目级 health 附到 surfaced
  - 沿用通用实例管线，不新增自定义 instance ops
  - _需求: R2.4-R2.6_
- [x] 4.3 公式管理弹窗显示单一健康提示
  - _需求: R2.7_

- [x] 5. 银行行身份与计算 API
- [x] 5.1 前端 canonicalizer 修复缺失/重复 id，保存前再次归一
  - _需求: R3.1, R3.2, R3.5_
- [x] 5.2 后端 E1-bank-detail-rows 保存校验返回结构化 422
  - 非空坏载荷在任何 UPSERT 前整批预检；null / 空串保持未填写态
  - _需求: R3.3, R3.4_
- [x] 5.3 提升 E1 银行解析/归一公共 API，移除跨模块私有调用
  - _需求: R4_

- [x] 6. 验证
- [x] 6.1 后端单元、故障注入、性质与变异测试
  - 后端共同回归 1640 passed；新测试 12 passed；关键分支变异 15/15 KILLED
  - _需求: R5.1-R5.3_
- [x] 6.2 前端 composable、状态机和弹窗测试
  - E1 / 公式管理选集 122 passed；ESLint 0 error
  - _需求: R1.5, R2.7, R3.1-R3.2_
- [x] 6.3 回归差集、元数据、绑定、独占键、行数门
  - 干净 HEAD：后端 1617p vs 候选 1640p、前端 116p vs 候选 122p，新增红 0
  - 全量 tsc 两侧各 1917 个预存诊断，候选新增 0；E1 元数据 56 条一致；行数门通过
  - _需求: R5.4_
- [x] 6.4 真库事务演练与真实浏览器验收
  - 8 项目重建后全部 fresh；陕西华氏真实推送 run `821efa82…` 产出 5 条 E1 checks
  - invalid / stale / missing 均在事务内演练后回滚；浏览器 health + 数据不足原因可见，console/page/request error 0
  - _需求: R5.5_

- [x] 7. 文档、归档与交付
- [x] 7.1 修正旧 spec R2/R4、绑定计数与提交标签漂移
  - _需求: R6.1_
- [x] 7.2 归档旧 `e1-value-coverage-and-crosscheck`，更新 INDEX/CATALOG/memory
  - 归档到 `_archive/240-e1-value-coverage-and-crosscheck`
  - _需求: R6.2_
- [x] 7.3 收口本 spec 验收证据；全部完成后归档或登记归档就绪
  - 本 spec 代码与环境验收已完成；待 7.4 推送成功后即可归档
  - _需求: R6.3_
- [x] 7.4 分离 worktree 单提交并经 `push_version.py` 推送 dev1.0
  - v1.0.677 `fix(formula): 收口 E1 公式管理完整性` (613b07b0b) 已推送 dev1.0；v1.0.678 包含 spec 归档
  - _需求: 全部_

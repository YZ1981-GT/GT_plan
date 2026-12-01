# 合并自动树与公式全链路一致性收口 — 任务

> 所有任务均须完成。完成标记必须同时具备代码、目标测试和真实行为证据；不能用历史 spec 的通过记录代替本轮复跑。  
> 临时产物统一放仓库根 `tmp_consolidation_chain/`；真实写入仅限【测试】项目或回滚事务。

## 0. 基线与三件套

- [x] 0.1 现状审计：三码树、母分聚合、批量导入、差额单源、四表链和真实 PG 分布
- [x] 0.2 对照归档 spec 与 2026-11-10 review，剔除已交付项和过时结论
- [x] 0.3 完成 requirements/design/tasks，明确“四维显示”和“四表”的不同含义
- [x] 0.4 在 INDEX 登记 active spec；保存干净 `origin/dev1.0` 基线测试集合

## 1. 自动树只读化与确认合同

- [x] 1.1 后端增加 `group_relation_confirmation` 合同和统一校验函数
- [x] 1.2 单建/编辑缺确认 428、错确认 409、正确确认写入 wizard_state
- [x] 1.3 BasicInfoStep 发送/恢复确认值，三码变化清除旧确认
- [x] 1.4 批量 plan 生成三码自引用确认清单和计数
- [x] 1.5 batch apply 校验确认集合恰好相等，回执/审计记录确认事实
- [x] 1.6 BatchImportDialog 展示逐企业确认并与计划恢复、过期、幂等联动
- [x] 1.7 ConsolidationHub 移除拖拽改上级，改为项目基本信息/当前树回导入口
- [x] 1.8 树纯函数与端点回归：单体不建三角色、合并恰建三角色、母分递归恒等式

## 2. 左树与右侧内容联动

- [x] 2.1 抽取树刷新后的节点解析/提交函数，节点消失时原子回根
- [x] 2.2 修复中栏查看报表先加载旧 reportType 的时序
- [x] 2.3 删除 ConsolNoteTab 对 catalog 的重复全局订阅，父组件成为唯一导航入口
- [x] 2.4 清理节点缓存和飞行中请求，确保树/项目/年度变化后旧响应不提交
- [x] 2.5 合并附注多级表头与权威列树做四版模板全量对拍
- [x] 2.6 挂载真实 ConsolidationIndex 的组件集成测试：一次点击一次请求
- [x] 2.7 浏览器只读验证所有节点与右侧报表/附注/试算/差额联动

## 3. 合并 operation 动作语义

- [x] 3.1 建 requested actions 单一解析与 `is_full_operation_request`
- [x] 3.2 修 queued 合并：full 吸收局部，refresh_all 恒全量
- [x] 3.3 runner 将 actions 传给 push；未知/混合 action 安全走全量
- [x] 3.4 push 支持 notes-only，保持完整四步既有顺序、锁和运行记录
- [x] 3.5 operation/status API 返回 requested_actions 与完整运行资格
- [x] 3.6 readiness、签字、快照、归档和交付门只认完整 succeeded operation
- [x] 3.7 actions 判定表、调用顺序、发布资格与磁盘变异全绿

## 4. 运行中输入变化与 stale 补偿

- [x] 4.1 operation 路径延迟成功 SSE 到 post-vector 校验之后
- [x] 4.2 新建 stale 补偿服务：精确标 trial、report run、当前报表行、notes
- [x] 4.3 增 `input_version_changed` stale 原因与前端中文显示
- [x] 4.4 stale 后广播 operation/run/reason，页面重读权威状态
- [x] 4.5 PG 参数化测试六类输入变化；旧 run 补偿不误伤新 run
- [x] 4.6 变异逐项摘补偿/延迟广播/readiness 门，目标判据精确打红

## 5. 四表到单体披露的耐久自动链

- [x] 5.1 EventPayload 增 actor_id，并贯通四表激活、调整审批、底稿发布事件
- [x] 5.2 实现自动任务授权主体解析，不回退全局 admin
- [x] 5.3 实现 note_headless_refresh platform job 入队合并：一个 running + 一个补跑
- [x] 5.4 实现 durable executor 与 platform worker 注册
- [x] 5.5 扩展 Python headless 服务：strict 结果、PG 锁、取消/lease 终止子进程
- [x] 5.6 扩展 Node 结果契约：provider/push/final formula 失败使 strict 任务失败
- [x] 5.7 TB 事件成功入队后不再即时 formula_push；合并项目与 WORKPAPER_SAVED 行为不变
- [x] 5.8 任务状态、失败 SSE、重试入口和构建 manifest 健康信息可见
- [x] 5.9 事件幂等、防回环、部分失败、保护性跳过、租约接管和构建过期测试
- [x] 5.10 真事件注册 + platform worker + 测试数据库端到端，不手工调用相邻阶段

## 6. 导入导出治理

- [x] 6.1 退役通用 trial_balance/report/disclosure_note/workpaper validate/import，统一 410 契约
- [x] 6.2 `/types` 返回 writable、退役原因和替代入口
- [x] 6.3 删除四个幽灵 `_import_*` 和不存在的 `upsert_*` 调用，清除 `year or 2025`
- [x] 6.4 移除四页 UnifiedImportDialog；保留四表 v2、adjustments、staff、WpImportDialog
- [x] 6.5 后端端点、AST 守卫和前端挂载守卫；专用入口正向回归
- [x] 6.6 复跑项目批量模板/当前树导出/三码文本列/计划 CAS 全套

## 7. 合并与单体全链验收

- [x] 7.1 后端定向、真实 PG、前端 Vitest、区域 vue-tsc、ESLint 和行数门
- [x] 7.2 关键判据磁盘变异；逐字节恢复并核红点
- [ ]* 7.3 【测试】集团：自动树、母分汇总、抵销审批→合并试算/报表/附注→撤销恢复
- [ ]* 7.4 【测试】单体：TB 变化后不开页面，耐久任务完成底稿披露和附注更新
- [ ]* 7.5 批量项目：导出→关系回导→确认→apply→树自动刷新→幂等重放→恢复
- [ ]* 7.6 Playwright 走查 127.0.0.1，console/page error 0，截图与临时数据清理
- [ ] 7.7 候选树相对 origin/dev1.0 新增失败 0；复核所有用户成功标准

## 8. 提交、合并与清理

- [ ] 8.1 更新 tasks 验收记录、INDEX、CATALOG、memory/dev-history（只追加历史）
- [ ] 8.2 单一 Conventional Commit，pre-commit/pre-push 与暂存树自洽通过
- [ ] 8.3 fetch 后用 `push_version.py` 版本化推送工作分支
- [ ] 8.4 创建并审核 PR，合入 `dev1.0`，确认远端目标提交与检查状态
- [ ] 8.5 删除远端/本地工作分支，解除并删除隔离 worktree，prune 后核对主工作区未受影响

## 依赖关系

```text
1 → 2
3 → 4
5 可与 1~4 并行，但 5.7 依赖 5.3~5.6
6 可独立并行
1~6 → 7 → 8
```

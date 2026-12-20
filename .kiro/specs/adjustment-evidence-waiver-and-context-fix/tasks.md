# 任务：调整分录证据豁免审批 + evidence_refs.context 类型缺陷修复

> 执行顺序：先修 context 缺陷（小、独立、有明确复现），再做豁免机制（router → service → coordinator → 审计 → 前端 → 测试），最后回归与真库验证。

## 波次 1：context 类型缺陷修复（独立、小改动）

- [ ] 1.1 修改 `evidence_ref_service.py`：INSERT 前校验 `context`，纯文本拒绝（422）、JSON 字符串或 dict 接受
- [ ] 1.2 修改 `evidence_ref_router.py::CreateRefRequest.context`：改为 `dict[str, Any] | str | None`，路由层转换
- [ ] 1.3 新建守卫测试 `test_evidence_ref_context.py`：纯文本拒绝 / JSON 字符串接受 / dict 接受
- [ ] 1.4 触类旁通 grep：确认 `evidence_ref_service.py` 无其他 jsonb 列直绑字符串

## 波次 2：证据豁免机制——后端

- [ ] 2.1 迁移 V292/R292：`adjustment_review_tasks` 加 `evidence_waived` bool + `waiver_reason` text 两列
- [ ] 2.2 修改 `adjustment_review_models.py::AdjustmentReviewTask`：加两列 ORM 定义
- [ ] 2.3 修改 `adjustment_review_task_service.py::decide_task`：签名加 `evidence_waived` / `waiver_reason`，写审计
- [ ] 2.4 修改 `adjustment_review_coordinator.py::decide`：签名加豁免参数，`evidence_required` 分支加豁免路径（校验合伙人 + 理由必填 + 标记审计）
- [ ] 2.5 修改 `adjustment_review_service.py::review_groups`：签名加豁免参数，透传给 coordinator
- [ ] 2.6 修改 `routers/adjustment_review.py::BatchReviewRequest`：加 `waive_evidence` / `waiver_reason` 字段，路由透传

## 波次 3：证据豁免机制——前端

- [ ] 3.1 修改 `auditPlatformApi.ts::reviewAdjustmentsBatch`：body 加 `waive_evidence` / `waiver_reason`
- [ ] 3.2 修改 `useAdjustmentHallActions.ts::approve`：检查 `evidence_required` 且用户是合伙人时加勾选项 + 理由输入，调用时传豁免参数
- [ ] 3.3 确认用户角色判定来源（从 opts 或全局状态取当前用户角色）

## 波次 4：测试用例

- [ ] 4.1 `test_adjustment_review_flow.py` 加用例：合伙人豁免批准成功（审计记录持久化）
- [ ] 4.2 `test_adjustment_review_flow.py` 加用例：经理豁免被拒
- [ ] 4.3 `test_adjustment_review_flow.py` 加用例：豁免缺理由被拒
- [ ] 4.4 `test_adjustment_review_flow.py` 加用例：豁免后补挂证据确认可行

## 波次 5：回归与真库验证

- [ ] 5.1 回归测试：`test_adjustment_review_flow.py` 全量
- [ ] 5.2 回归测试：`test_evidence_ref_context.py`（新建）
- [ ] 5.3 回归测试：`test_adjustment_booking_single_source.py`（确认豁免不破坏既有）
- [ ] 5.4 真库验证：新建高风险分录 → 合伙人豁免批准 → 核 TB 变化 + 审计记录 → 补挂证据确认可行
- [ ] 5.5 context 真库验证：纯文本 422 或包装成 JSON

## 波次 6：提交推送

- [ ] 6.1 挑 hunk 提交（工作区可能有并发脏文件）
- [ ] 6.2 迁移 V292/R292 落库（开发服务器重启或手动 `MigrationRunner(...).run_pending()`）
- [ ] 6.3 推送按仓库规范（分离头 worktree + push_version）
- [ ] 6.4 INDEX 登记（活跃表加一行）
- [ ] 6.5 memory 收口（状态更新）

## 验收标准

1. 合伙人豁免批准成功，审计记录（`evidence_waived=True` + `waiver_reason`）持久化。
2. 经理豁免被拒，缺理由被拒。
3. 豁免后补挂证据确认可行。
4. context 纯文本不再 500（422 或包装）。
5. 回归测试全绿，新守卫覆盖豁免路径与 context 修复。
6. 真库验证通过。
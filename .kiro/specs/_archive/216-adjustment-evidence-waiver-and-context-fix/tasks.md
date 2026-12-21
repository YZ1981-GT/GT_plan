# 任务：调整分录证据豁免审批 + evidence_refs.context 类型缺陷修复

> 执行顺序：先修 context 缺陷（小、独立、有明确复现），再做豁免机制（router → service → coordinator → 审计 → 前端 → 测试），最后回归与真库验证。
>
> **实施收口（2026-12-20）**：波次 1~4 + 5.1~5.3 + 6.1/6.3/6.4 全部完成并推送（cac34a1c0 主体 + 521543c23 chore / v1.0.638 → dev1.0）。剩余 5.4/5.5 真库验证与 6.2 迁移落库待开发服务器全量重启（热重载不跑迁移铁律）后执行；6.5 memory 收口随本批。

## 波次 1：context 类型缺陷修复（独立、小改动）

- [x] 1.1 修改 `evidence_ref_service.py`：新增 `_context_value` 纯函数（None 透传 / dict 序列化 / 合法 JSON 字符串归一化 / 纯文本拒绝 METADATA_INCOMPLETE 422），INSERT 绑定改用它；`CreateEvidenceRefRequest.context` 放宽为 `dict | str | None`
- [x] 1.2 修改 `evidence_ref_router.py::CreateRefRequest.context`：改为 `dict[str, Any] | str | None`，路由层 `context=body.context` 直传（服务层统一转换）
- [x] 1.3 新建守卫测试 `test_evidence_ref_context_coercion.py`：9 例（None/dict/keys 排序/合法 JSON 字符串/数组/纯文本拒绝/空串拒绝/非 dict 非 str 拒绝/unicode 保留）全绿
- [x] 1.4 触类旁通核查：`evidence_ref_service.py` 仅 `context` 是 JSONB 列；`source_version`/`target_version`/`target_hash` 均 VARCHAR 经 `_ver_str` 转换无问题

## 波次 2：证据豁免机制——后端

- [x] 2.1 迁移 V292/R292：`adjustment_review_tasks` 加 `evidence_waived` BOOLEAN NOT NULL DEFAULT false + `waiver_reason` TEXT 两列（`IF NOT EXISTS` 配对）
- [x] 2.2 修改 `adjustment_review_models.py::AdjustmentReviewTask`：加两列 ORM 定义（server_default false）
- [x] 2.3 修改 `adjustment_review_task_service.py::decide_task`：签名加 `evidence_waived` / `waiver_reason`，豁免时记理由、非豁免清空（避免旧值残留）
- [x] 2.4 修改 `adjustment_review_coordinator.py::decide`：签名加豁免参数；`evidence_required` 分支加豁免路径（`resolve_project_context` 校验合伙人级 → `EVIDENCE_WAIVER_PARTNER_REQUIRED`；理由 strip 后空 → `WAIVER_REASON_REQUIRED`；标记 `evidence_waived` 传入 `decide_task`；返回 `info["evidence_waived"]` + `info["waiver_reason"]`）
- [x] 2.5 修改 `adjustment_review_service.py::review_groups`：签名加豁免参数，逐笔透传给 coordinator.decide
- [x] 2.6 修改 `routers/adjustment_review.py::BatchReviewRequest`：加 `waive_evidence` / `waiver_reason` 字段，路由透传；`_http` 加 `EVIDENCE_WAIVER_PARTNER_REQUIRED` → 403 映射

## 波次 3：证据豁免机制——前端

- [x] 3.1 修改 `auditPlatformApi.ts::reviewAdjustmentsBatch`：body 加 `waive_evidence?` / `waiver_reason?`
- [x] 3.2 修改 `useAdjustmentHallActions.ts::approve`：`evidence_required > 0 && roleCtx.isPartner` 时走豁免决策弹窗（`confirmWaiverDecision`）+ 理由输入（`confirmWaiveEvidence`）；只在真正豁免时传豁免字段（普通批准保持原请求体形状，向后兼容既有测试）；新增 `confirm.ts` 两个语义化函数（遵守「禁直接用 ElMessageBox」规约）
- [x] 3.3 用户角色判定来源：`useRoleContextStore().isPartner`（`effectiveRole in {admin, partner}`）；后端仍独立校验合伙人级（前端提前挡住非合伙人无效尝试）

## 波次 4：测试用例

- [x] 4.1 `test_adjustment_review_flow.py::test_partner_waives_evidence_and_approval_succeeds_with_audit`：合伙人豁免批准成功 + 审计记录（task.evidence_waived/waiver_reason）持久化 + 前置确认无证据时被门禁拦
- [x] 4.2 `test_partner_waiver_without_reason_rejected` + `test_partner_waiver_blank_reason_rejected`：缺理由 / 纯空白理由被拒（WAIVER_REASON_REQUIRED），分录仍待复核
- [x] 4.3 `test_waiver_only_applies_when_evidence_required`：非证据分录（manager 级）传豁免标记不生效，evidence_waived 保持 False
- [x] 4.4 `test_waived_entry_then_attach_evidence_succeeds`：豁免批准（已进 TB）后补挂证据可被 active_adjustment_evidence 读回
- 注：经理豁免被拒由既有 `test_material_adjustment_requires_partner_and_valid_evidence` 的 `PARTNER_APPROVAL_REQUIRED` 路径覆盖（require_decidable_task 对 partner 级任务强制合伙人，经理根本拿不到决策权，豁免分支不可达）

## 波次 5：回归与真库验证

- [x] 5.1 回归测试：`test_adjustment_review_flow.py` 全量 17 passed（12 既有 + 5 豁免）
- [x] 5.2 回归测试：`test_evidence_ref_context_coercion.py` 9 passed + `test_evidence_ref_service_wave3_4_2.py`/`test_evidence_ref_schema.py` 28 passed
- [x] 5.3 回归测试：`test_adjustment_booking_single_source.py` 4 passed（豁免不破坏既有）
- [x] 5.4 真库验证：新建高风险分录 → 合伙人豁免批准 → 核 TB 变化 + 审计记录 → 补挂证据确认可行（**2026-12-20 真库完成**：开发服务器重启加载 v1.0.638 + V292 落库后，重药安徽走 HTTP 全链路——新建 AJE-017（10 万超重要性 257%）→ 无证据批准被拒 ADJUSTMENT_EVIDENCE_REQUIRED → 合伙人豁免批准成功（evidence_waived=True + 理由透传）→ TB 5601/2241 各 +100000 → adjustment_review_tasks 审计留痕（approved/partner/True/理由）→ 豁免后补挂凭证证据成功；空白理由拒 WAIVER_REASON_REQUIRED；经理路径被前置门禁拦截实证（PARTNER_REVIEWER_REQUIRED 提交环节 409 / NOT_ASSIGNED_REVIEWER），EVIDENCE_WAIVER_PARTNER_REQUIRED 属第三道纵深防御（任务层已确保经理不可决断，真库不可达——与 tasks 4 注一致）。证据 `tmp_role_setup/step2_waiver_out.txt` / `step2c_out.txt`）
- [x] 5.5 context 真库验证：纯文本 422（**2026-12-20 真库完成**：端点级三态——纯文本 422 METADATA_INCOMPLETE（不再 500）/ dict 结构化 201 且 GET 回读+DB 落库均为 JSON 对象 / 合法 JSON 字符串向后兼容归一化。**验证注意**：intent_hash=hash(source_type+source_id+evidence_type+evidence_id) 不含 label/context，幂等判重会挡住同 intent 的负例——负例须换 evidence_id 制造新 intent。证据 `tmp_role_setup/step2b_context_out.txt`）

## 波次 6：提交推送

- [x] 6.1 挑 hunk 提交：只 add 本批 18 文件（排除并发会话的 memory.md 与 check_scratch_schema_residue.py）；主体 cac34a1c0（18 files, 1128 insertions）
- [x] 6.2 迁移 V292/R292 落库（**2026-12-20 完成**：开发服务器经 start-dev.bat 全量重启（清 DATABASE_URL 后），schema_version 现扫 289~292 齐，adjustment_review_tasks.evidence_waived/waiver_reason 两列在库）
- [x] 6.3 推送按仓库规范：分离头 worktree（tmp_evidence_waiver/verify_wt）+ push_version 推 dev1.0 + v1.0.638（含 pre-push 自动修的 INDEX 统计行 chore 提交 521543c23）
- [x] 6.4 INDEX 登记：活跃表加一行（统计行 Active 20→21 经 pre-push 钩子自动修 + chore 提交）；test_spec_index_consistency 23 passed
- [x] 6.5 memory 收口：随本批推送后更新（状态：实施完成已推送，真库验证待服务器重启）

## 验收标准

1. ✅ 合伙人豁免批准成功，审计记录（`evidence_waived=True` + `waiver_reason`）持久化（单元测试覆盖）。
2. ✅ 经理豁免被拒（PARTNER_APPROVAL_REQUIRED，既有测试覆盖），缺理由被拒（WAIVER_REASON_REQUIRED，新增测试）。
3. ✅ 豁免后补挂证据确认可行（单元测试覆盖）。
4. ✅ context 纯文本不再 500（`_context_value` 拒绝为 METADATA_INCOMPLETE 422，单元测试钉死）。
5. ✅ 回归测试全绿（复核流 17 + context 9 + evidence_ref 28 + booking 4 + migration 37 + INDEX 23），新守卫覆盖豁免路径与 context 修复。
6. ✅ 真库验证通过（2026-12-20，重药安徽 0ec33ac9 全链路 HTTP 实测：豁免批准+审计+TB 重算+补挂证据 / context 三态；详 5.4/5.5 补记）。
7. 验证副产物：服务重启前旧进程跑的代码不含豁免/context 修复 ⇒ 真库首轮 18 FAIL 全部归因「服务未重启」，重启后 22/25→全过（剩余 3 项均为脚本判定语义与纵深防御不可达路径，非产品缺陷）。
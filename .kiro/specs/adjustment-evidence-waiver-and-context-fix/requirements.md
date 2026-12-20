# 需求：调整分录证据豁免审批 + evidence_refs.context 类型缺陷修复

> 源于用户 2026-12-20 指令：「这里调整分录关联证据增加一个豁免附件证据的审批，让合伙人批准同意可暂不关联，后续再补充。evidence_refs.context 要修」。
> 交接文档 `tmp_role_setup/HANDOFF_evidence_waiver_and_context_fix.md`。两项合并为一个 spec。

## 一、需求 1：证据豁免审批机制

### 背景（已实测坐实）
- 高风险调整（金额超重要性水平 → `required_level=partner` + `evidence_required=True`）批准时**强制**要求活动证据，无证据返回 `ADJUSTMENT_EVIDENCE_REQUIRED`（409/400），业务流程卡死。
- 证据门禁位置：`adjustment_review_coordinator.py::decide` 内 `status == approved and risk["evidence_required"]` 时调 `require_adjustment_evidence`。

### 用户要的语义
- 合伙人批准时可以**豁免证据**：同意「暂不关联证据、后续再补充」即放行批准。
- 豁免必须是**显式动作**（不是静默跳过），要留审计轨迹（谁豁免的、何时、为什么）。
- 「后续再补充」意味着豁免后分录已 approved 进入 TB，证据补挂是事后动作。

### 需求 R1：请求形态
- `POST /adjustments/review-batch` 的 `BatchReviewRequest` 加可选字段：
  - `waive_evidence: bool = False`（是否豁免证据）
  - `waiver_reason: str | None = None`（豁免理由，豁免时必填）

### 需求 R2：权限
- 豁免只允许 partner/admin（`adjustment:approve` 权限本来就要求 partner 级）。
- 复用 `require_decidable_task` 的合伙人级校验（`required_level == "partner"` 时已强制 `system_role in {admin, partner}` 或 `project_role in {partner, signing_partner}`）。
- 经理尝试豁免 → 拒绝（`PARTNER_APPROVAL_REQUIRED` 或新错误码）。

### 需求 R3：coordinator 改动
- `decide` 里 `evidence_required` 分支——若 `waive_evidence=True` 则跳过 `require_adjustment_evidence`，但必须：
  - 校验 actor 是合伙人级（防经理绕过）；
  - 写审计记录（记 entry_group_id / actor / reason / 时间）；
  - 返回里标注 `evidence_waived: true`（前端可见）。
- 缺理由被拒（`waiver_reason` 为空或纯空白）。

### 需求 R4：事后补证据
- 豁免批准后证据仍可经 `POST .../evidence/refs/references` 补挂（source_type=adjustment），已有链路无需改。

### 需求 R5：审计留痕
- 复用 `AdjustmentReviewTask` 表加两列（避免新表）：
  - `evidence_waived: bool`（默认 False）
  - `waiver_reason: str | None`（豁免理由，豁免时必填）
- 迁移 V292（`IF NOT EXISTS` 配对）。

### 需求 R6：前端
- 调整大厅批准弹窗（`useAdjustmentHallActions.ts` 的 `approve()`）对 `evidence_required` 且用户是合伙人的场景加「暂不关联，后续补充」勾选项 + 理由输入。
- 勾选项只在 `risk.evidence_required == true` 且当前用户有合伙人权限时显示。

### 需求 R7：测试
- `test_adjustment_review_flow.py` 已有证据门禁用例——加豁免路径正反用例：
  - 合伙人豁免批准成功（`evidence_waived: true` + 审计记录存在）
  - 经理豁免被拒（`PARTNER_APPROVAL_REQUIRED`）
  - 缺理由被拒（`waiver_reason` 为空）
  - 豁免后补挂证据确认可行

### 需求 R8：守卫
- 确认证据豁免不破坏 `test_adjustment_booking_single_source.py` 等既有用例。

## 二、需求 2：evidence_refs.context 类型缺陷修复

### 背景（已实测坐实）
- DB 列：`evidence_refs.context` 是 **jsonb**（现有行形态 `{"purpose": "adjustment_review_evidence"}`）。
- 请求模型：`evidence_ref_router.py::CreateRefRequest.context: str | None`。
- service：`evidence_ref_service.py::CreateEvidenceRefRequest.context: str | None`，L274 `"context": request.context` 直接绑字符串。
- 实测：传纯文本 → HTTP 500（asyncpg `InvalidTextRepresentationError: invalid input syntax for type json`）；传合法 JSON 字符串（如 `'{"purpose": "..."}'`）→ 201 成功。

### 需求 R9：修复方向（方案 A）
- 请求模型 `context` 改为接受结构化数据（`dict | str | None` 或 `Json` 类型）。
- service 层绑定前：
  - dict → `json.dumps` 成字符串；
  - 已是 JSON 字符串时校验合法性（`json.loads` 成功才绑）；
  - 纯文本 → 拒绝（422）或包装成 JSON 对象（裁决：拒绝更安全，避免歧义）。
- 保持对既有 JSON 字符串调用的兼容。

### 需求 R10：守卫测试
- 纯文本 context 不再 500，要么 422 明确拒绝、要么按方案 A 包装成 JSON 存。
- 检查 `evidence_ref_service.py` 同文件是否还有其他 jsonb 列同样直绑字符串（触类旁通 grep）。

## 三、验收标准

1. 合伙人豁免批准成功，审计记录（`evidence_waived=True` + `waiver_reason`）持久化。
2. 经理豁免被拒，缺理由被拒。
3. 豁免后补挂证据确认可行。
4. context 纯文本不再 500（422 或包装）。
5. 回归测试全绿，新守卫覆盖豁免路径与 context 修复。
6. 真库验证：新建高风险分录 → 合伙人豁免批准 → 核 TB 变化 + 审计记录 → 补挂证据确认可行。
# 设计：调整分录证据豁免审批 + evidence_refs.context 类型缺陷修复

## 一、证据豁免审批机制

### 1.1 请求形态扩展

**位置**：`backend/app/routers/adjustment_review.py::BatchReviewRequest`

```python
class BatchReviewRequest(BaseModel):
    entry_group_ids: list[UUID] = Field(min_length=1, max_length=500)
    status: ReviewStatus
    reason: str | None = Field(default=None, max_length=1000)
    reasons: dict[str, str] | None = None
    # 新增：证据豁免
    waive_evidence: bool = False
    waiver_reason: str | None = Field(default=None, max_length=1000)
```

**路由传递**：`review_adjustments_batch` 端点把 `waive_evidence` 和 `waiver_reason` 透传给 `review.review_groups`。

### 1.2 service 层透传

**位置**：`backend/app/services/adjustment_review_service.py::review_groups`

签名加参数：
```python
async def review_groups(
    db: AsyncSession,
    project_id: UUID,
    *,
    group_ids: Sequence[UUID],
    status: ReviewStatus,
    actor: Any,
    reason: str | None = None,
    reasons: dict[str, str] | None = None,
    waive_evidence: bool = False,  # 新增
    waiver_reason: str | None = None,  # 新增
) -> dict:
```

调用 `coordinator.decide` 时透传：
```python
decision = await coordinator.decide(
    project_id=project_id,
    entry_group_id=gid,
    status=status,
    actor=actor,
    reason=decision_reason or None,
    waive_evidence=waive_evidence,  # 新增
    waiver_reason=waiver_reason,  # 新增
)
```

### 1.3 coordinator 改动

**位置**：`backend/app/services/adjustment_review_coordinator.py::decide`

签名加参数：
```python
async def decide(
    self,
    *,
    project_id: UUID,
    entry_group_id: UUID,
    status: ReviewStatus,
    actor: Any,
    reason: str | None = None,
    waive_evidence: bool = False,  # 新增
    waiver_reason: str | None = None,  # 新增
) -> AdjustmentDecisionResult:
```

**证据门禁逻辑改动**（L134-140 区域）：
```python
if status == ReviewStatus.approved and risk["evidence_required"]:
    if waive_evidence:
        # 豁免路径：校验合伙人级 + 理由必填 + 写审计
        from app.services.project_permissions import resolve_project_context
        context = await resolve_project_context(self.db, actor, project_id)
        if context.system_role not in {"admin", "partner"} and context.project_role not in {"partner", "signing_partner"}:
            raise ValueError("EVIDENCE_WAIVER_PARTNER_REQUIRED", "证据豁免只允许合伙人或管理员")
        if not (waiver_reason or "").strip():
            raise ValueError("WAIVER_REASON_REQUIRED", "豁免证据必须填写理由")
        # 审计留痕：写 AdjustmentReviewTask 的两列（见 1.4）
        # 这里先标记，实际写在 decide_task 里
        evidence_waived = True
    else:
        from app.services.adjustment_evidence_service import require_adjustment_evidence
        evidence = await require_adjustment_evidence(
            self.db, project_id=project_id, year=int(rows[0].year),
            entry_group_id=entry_group_id,
        )
else:
    evidence_waived = False
```

**决策时写审计**（调用 `decide_task` 时传豁免标记）：
```python
await review_tasks.decide_task(
    self.db,
    task,
    actor_id=actor.id,
    status=status.value,
    reason=reason,
    evidence_waived=evidence_waived,  # 新增
    waiver_reason=(waiver_reason or "").strip() if evidence_waived else None,  # 新增
)
```

**返回里标注**：
```python
info["evidence_waived"] = evidence_waived
if evidence_waived:
    info["waiver_reason"] = (waiver_reason or "").strip()
```

### 1.4 审计留痕：AdjustmentReviewTask 加两列

**位置**：`backend/app/models/adjustment_review_models.py::AdjustmentReviewTask`

```python
class AdjustmentReviewTask(Base, SoftDeleteMixin, TimestampMixin):
    # ... 现有字段 ...
    decision_reason: Mapped[str | None] = mapped_column(sa.Text, nullable=True)
    self_review_override_reason: Mapped[str | None] = mapped_column(sa.Text, nullable=True)
    # 新增：证据豁免审计
    evidence_waived: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=False, server_default=sa.text("false"),
    )
    waiver_reason: Mapped[str | None] = mapped_column(sa.Text, nullable=True)
```

**迁移**：`backend/migrations/V292__adjustment_review_task_evidence_waiver.sql`

```sql
-- V292: 调整分录复核任务加证据豁免审计两列
ALTER TABLE adjustment_review_tasks
  ADD COLUMN IF NOT EXISTS evidence_waived BOOLEAN NOT NULL DEFAULT false,
  ADD COLUMN IF NOT EXISTS waiver_reason TEXT;

COMMENT ON COLUMN adjustment_review_tasks.evidence_waived IS '是否豁免了证据要求（合伙人批准时可豁免，后续补挂）';
COMMENT ON COLUMN adjustment_review_tasks.waiver_reason IS '豁免证据的理由（豁免时必填）';
```

**回滚**：`backend/migrations/R292__adjustment_review_task_evidence_waiver.sql`

```sql
-- R292: 回滚证据豁免审计两列
ALTER TABLE adjustment_review_tasks
  DROP COLUMN IF EXISTS evidence_waived,
  DROP COLUMN IF EXISTS waiver_reason;
```

### 1.5 decide_task 签名扩展

**位置**：`backend/app/services/adjustment_review_task_service.py::decide_task`

```python
async def decide_task(
    db: AsyncSession,
    task: AdjustmentReviewTask,
    *,
    actor_id: UUID,
    status: str,
    reason: str | None = None,
    evidence_waived: bool = False,  # 新增
    waiver_reason: str | None = None,  # 新增
) -> None:
    if status not in {"approved", "rejected"}:
        raise AdjustmentReviewTaskError("INVALID_TASK_STATUS", "复核任务只能批准或驳回")
    task.status = status
    task.decided_by = actor_id
    task.decided_at = datetime.now(timezone.utc)
    task.decision_reason = (reason or "").strip() or None
    task.revision += 1
    # 新增：写豁免审计
    task.evidence_waived = evidence_waived
    task.waiver_reason = (waiver_reason or "").strip() if evidence_waived else None
    await db.flush()
```

### 1.6 前端：批准弹窗加勾选项

**位置**：`audit-platform/frontend/src/composables/useAdjustmentHallActions.ts::approve`

在 `approve()` 函数里，检查 `evidenceRequired` 且用户有合伙人权限时，加勾选项：

```typescript
async function approve(rows: HallEntry[]): Promise<boolean> {
  const workpaperCount = rows.filter((row) => row.origin === 'workpaper').length
  const manualCount = rows.length - workpaperCount
  const scope = rows.length === 1 ? `分录 ${rows[0].adjustment_no || ''}`.trim() : `选中的 ${rows.length} 笔调整分录`
  const partnerCount = rows.filter((row) => row.risk?.required_level === 'partner').length
  const evidenceRequired = rows.filter((row) => row.risk?.evidence_required).length
  
  // 新增：检查是否有豁免选项（evidence_required 且用户是合伙人）
  const canWaive = evidenceRequired > 0 && /* 检查用户角色，从 opts 或全局状态取 */
  
  const effects: string[] = []
  if (manualCount) effects.push(`${manualCount} 笔手工分录将在批准事务中计入试算表审定数`)
  if (workpaperCount) effects.push(`${workpaperCount} 笔底稿来源分录批准后允许来源底稿显式发布，不会重复计入 AJE/RJE 列`)
  if (partnerCount) effects.push(`${partnerCount} 笔达到执行重要性或命中性质风险，必须由合伙人终审`)
  if (evidenceRequired) effects.push(`${evidenceRequired} 笔批准前必须已有有效证据引用`)
  
  let waiveEvidence = false
  let waiverReason: string | undefined
  
  if (canWaive) {
    try {
      // 用 ElMessageBox 或自定义弹窗让用户勾选「暂不关联，后续补充」+ 输入理由
      await ElMessageBox.confirm(
        `<p>${effects.join('；')}。</p>
         <p>报表与附注由后台刷新，完成后各页面显示最新数，并通知编制人。</p>
         <el-checkbox v-model="waiveEvidence">暂不关联证据，后续补充</el-checkbox>
         <el-input v-if="waiveEvidence" v-model="waiverReason" placeholder="豁免理由（必填）" />`,
        '确认通过调整分录',
        { confirmButtonText: '确认通过', cancelButtonText: '取消', dangerouslyUseHTMLString: true }
      )
    } catch { return false }
  } else {
    try {
      await confirmDangerous({
        title: rows.length === 1 ? '确认通过调整分录' : '批量通过',
        confirmText: rows.length === 1 ? '确认通过' : `通过 ${rows.length} 笔`,
        message: `确认通过${scope}？${effects.join('；')}。报表与附注由后台刷新，完成后各页面显示最新数，并通知编制人。`,
      })
    } catch { return false }
  }
  
  return review(rows, 'approved', { 
    waive_evidence: waiveEvidence,
    waiver_reason: waiveEvidence ? waiverReason : undefined,
  })
}
```

**注意**：实际实现要用 Vue 的响应式状态管理勾选项与理由输入，不能用字符串模板。这里只示意逻辑。

### 1.7 API 层扩展

**位置**：`audit-platform/frontend/src/services/auditPlatformApi.ts::reviewAdjustmentsBatch`

```typescript
async function reviewAdjustmentsBatch(projectId: string, body: {
  entry_group_ids: string[]
  status: 'approved' | 'rejected'
  reason?: string
  reasons?: Record<string, string>
  waive_evidence?: boolean  // 新增
  waiver_reason?: string  // 新增
}): Promise<AdjustmentFlowResult> {
  const { data } = await http.post(P_adj.reviewBatch(projectId), body, { _silent: true } as any)
  return data
}
```

## 二、evidence_refs.context 类型缺陷修复

### 2.1 根因

- DB 列：`evidence_refs.context` 是 `JSONB`（ORM 定义 `Mapped[dict | None]`）。
- service 层 L274 直接绑 `request.context`（`str | None`），PG 拒绝纯文本 → 500。

### 2.2 修复方案（方案 A）

**位置**：`backend/app/services/evidence_governance/evidence_ref_service.py`

在 `create_ref` 的 `_business` 函数里，INSERT 前校验并转换 `context`：

```python
import json

# 在 INSERT 语句前（约 L240 区域）加校验：
if request.context is not None:
    try:
        # 尝试解析为 JSON
        parsed = json.loads(request.context) if isinstance(request.context, str) else request.context
        # 如果是 dict，序列化回字符串
        context_value = json.dumps(parsed) if isinstance(parsed, dict) else request.context
    except (json.JSONDecodeError, TypeError):
        # 纯文本 → 拒绝（422）
        raise EvidenceGovernanceError(
            EvidenceErrorCode.METADATA_INCOMPLETE,
            "context must be valid JSON or a JSON object",
        )
else:
    context_value = None
```

然后 INSERT 时用 `context_value`：
```python
"context": context_value,
```

### 2.3 请求模型扩展（可选，更友好）

**位置**：`backend/app/routers/evidence_ref_router.py::CreateRefRequest`

```python
from typing import Any

class CreateRefRequest(BaseModel):
    # ... 现有字段 ...
    context: dict[str, Any] | str | None = None  # 改为接受 dict 或 str
```

**路由转换**（L~430 区域）：
```python
req = CreateEvidenceRefRequest(
    # ... 现有字段 ...
    context=(
        json.dumps(body.context) if isinstance(body.context, dict) else body.context
    ),
)
```

### 2.4 守卫测试

**位置**：`backend/tests/test_evidence_ref_context.py`（新建）

```python
import pytest
from app.services.evidence_governance.evidence_ref_service import (
    EvidenceRefService,
    CreateEvidenceRefRequest,
)
from app.services.evidence_governance.frozen_contracts import (
    ActorContext,
    EvidenceErrorCode,
    EvidenceGovernanceError,
)

@pytest.mark.asyncio
async def test_context_plain_text_rejected(db):
    """纯文本 context 被拒绝（422），不再 500。"""
    svc = EvidenceRefService(db)
    request = CreateEvidenceRefRequest(
        project_id=...,
        audit_year=2025,
        source_type="adjustment",
        source_id="...",
        evidence_type="voucher",
        evidence_id="...",
        context="plain text",  # 纯文本
    )
    with pytest.raises(EvidenceGovernanceError) as exc_info:
        await svc.create_ref(
            request=request,
            actor=ActorContext.for_user(...),
            actor_role="partner",
        )
    assert exc_info.value.error_code == EvidenceErrorCode.METADATA_INCOMPLETE

@pytest.mark.asyncio
async def test_context_json_string_accepted(db):
    """合法 JSON 字符串 context 被接受。"""
    svc = EvidenceRefService(db)
    request = CreateEvidenceRefRequest(
        project_id=...,
        audit_year=2025,
        source_type="adjustment",
        source_id="...",
        evidence_type="voucher",
        evidence_id="...",
        context='{"purpose": "test"}',  # JSON 字符串
    )
    result = await svc.create_ref(
        request=request,
        actor=ActorContext.for_user(...),
        actor_role="partner",
    )
    assert result.ref_id is not None
```

### 2.5 触类旁通检查

grep `evidence_ref_service.py` 同文件是否还有其他 jsonb 列同样直绑字符串：
- `target_version` / `source_version`：已是 `VARCHAR`，用 `_ver_str` 转换，无问题。
- `target_hash`：`VARCHAR`，无问题。
- 只有 `context` 是 `JSONB`，本次修复已覆盖。

## 三、测试用例

### 3.1 豁免机制测试

**位置**：`backend/tests/test_adjustment_review_flow.py`（扩展）

```python
@pytest.mark.asyncio
async def test_partner_waives_evidence_and_approval_succeeds(db, world):
    """合伙人豁免证据批准成功，审计记录持久化。"""
    w = world
    partner = await _user(db, "partner_waiver", UserRole.partner)
    await _member(db, w.pid, partner, "partner", PermissionLevel.edit)
    
    # 建重要性水平
    db.add(Materiality(
        project_id=w.pid, year=YEAR, benchmark_type="revenue",
        benchmark_amount=Decimal("10000"), overall_percentage=Decimal("10"),
        overall_materiality=Decimal("1000"), performance_ratio=Decimal("10"),
        performance_materiality=Decimal("100"), trivial_ratio=Decimal("5"),
        trivial_threshold=Decimal("50"), calculated_by=partner.id,
    ))
    await db.commit()
    
    # 建高风险分录（超重要性）
    gid = await _entry(db, w, "100000")  # 超 1000
    w.current = w.preparer
    submitted = await w.client.post(_url(w, "/submit-review"), json={
        "entry_group_ids": [gid], "reviewer_ids": [str(partner.id)],
    })
    assert submitted.status_code == 200
    
    # 合伙人豁免批准
    w.current = partner
    approved = await w.client.post(_url(w, "/review-batch"), json={
        "entry_group_ids": [gid],
        "status": "approved",
        "waive_evidence": True,
        "waiver_reason": "客户承诺后续补充凭证",
    })
    assert len(approved.json()["succeeded"]) == 1
    assert approved.json()["succeeded"][0]["evidence_waived"] is True
    
    # 核审计记录
    task = (await db.execute(sa.select(AdjustmentReviewTask).where(
        AdjustmentReviewTask.entry_group_id == uuid.UUID(gid),
    ))).scalar_one()
    assert task.evidence_waived is True
    assert task.waiver_reason == "客户承诺后续补充凭证"
    assert await _status(db, gid) == ReviewStatus.approved

@pytest.mark.asyncio
async def test_manager_waiver_rejected(db, world):
    """经理尝试豁免被拒。"""
    w = world
    # 建高风险分录
    gid = await _entry(db, w, "100000")
    w.current = w.preparer
    await w.client.post(_url(w, "/submit-review"), json={
        "entry_group_ids": [gid], "reviewer_ids": [str(w.reviewer.id)],
    })
    
    # 经理尝试豁免
    w.current = w.reviewer
    result = await w.client.post(_url(w, "/review-batch"), json={
        "entry_group_ids": [gid],
        "status": "approved",
        "waive_evidence": True,
        "waiver_reason": "测试",
    })
    # 经理无合伙人权限，require_decidable_task 会拒绝
    assert result.json()["failed"][0]["error_code"] == "PARTNER_APPROVAL_REQUIRED"

@pytest.mark.asyncio
async def test_waiver_without_reason_rejected(db, world):
    """豁免缺理由被拒。"""
    w = world
    partner = await _user(db, "partner_no_reason", UserRole.partner)
    await _member(db, w.pid, partner, "partner", PermissionLevel.edit)
    
    gid = await _entry(db, w, "100000")
    w.current = w.preparer
    await w.client.post(_url(w, "/submit-review"), json={
        "entry_group_ids": [gid], "reviewer_ids": [str(partner.id)],
    })
    
    # 合伙人豁免但缺理由
    w.current = partner
    result = await w.client.post(_url(w, "/review-batch"), json={
        "entry_group_ids": [gid],
        "status": "approved",
        "waive_evidence": True,
        # 缺 waiver_reason
    })
    assert result.json()["failed"][0]["error_code"] == "WAIVER_REASON_REQUIRED"

@pytest.mark.asyncio
async def test_waiver_then_attach_evidence_succeeds(db, world):
    """豁免批准后补挂证据确认可行。"""
    w = world
    partner = await _user(db, "partner_attach_later", UserRole.partner)
    await _member(db, w.pid, partner, "partner", PermissionLevel.edit)
    
    gid = await _entry(db, w, "100000")
    w.current = w.preparer
    await w.client.post(_url(w, "/submit-review"), json={
        "entry_group_ids": [gid], "reviewer_ids": [str(partner.id)],
    })
    
    # 豁免批准
    w.current = partner
    approved = await w.client.post(_url(w, "/review-batch"), json={
        "entry_group_ids": [gid],
        "status": "approved",
        "waive_evidence": True,
        "waiver_reason": "后续补充",
    })
    assert len(approved.json()["succeeded"]) == 1
    
    # 补挂证据（经 evidence_refs 端点）
    # ... 建 AttachmentVersion + EvidenceRef ...
    # assert POST /evidence/refs/references 成功
```

### 3.2 context 修复测试

见 2.4 节。

## 四、回归与真库验证

### 4.1 回归测试

- `test_adjustment_review_flow.py` 全量（含新用例）。
- `test_evidence_ref_context.py`（新建）。
- `test_adjustment_booking_single_source.py`（确认豁免不破坏既有）。

### 4.2 真库验证

1. 新建高风险分录（超重要性水平）。
2. 合伙人豁免批准。
3. 核 TB 变化（分录进入审定数）。
4. 核审计记录（`evidence_waived=True` + `waiver_reason` 持久化）。
5. 补挂证据确认可行（经 `POST .../evidence/refs/references`）。
6. context 纯文本测试（422 或包装成 JSON）。

## 五、提交推送

- 挑 hunk 提交（工作区可能有并发脏文件）。
- 迁移 V292/R292 落库（开发服务器重启或手动 `MigrationRunner(...).run_pending()`）。
- 推送按仓库规范（分离头 worktree + push_version）。
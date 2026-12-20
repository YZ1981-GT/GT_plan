-- V292: 调整分录复核任务加证据豁免审计两列（spec adjustment-evidence-waiver-and-context-fix 需求 R5）
-- 高风险调整（required_level=partner + evidence_required）批准时强制要求活动证据，
-- 无证据即卡死。用户要求合伙人批准时可显式豁免证据（暂不关联、后续补挂），
-- 豁免须留审计轨迹（谁豁免、何时、为什么）。本迁移在 adjustment_review_tasks 加：
--   evidence_waived BOOLEAN：是否豁免了证据要求（默认 false）
--   waiver_reason   TEXT：豁免理由（豁免时必填，非豁免为 NULL）
-- 复用现有 task 表避免新表；与 decision_reason / decided_by / decided_at 同轮写入。
ALTER TABLE adjustment_review_tasks
    ADD COLUMN IF NOT EXISTS evidence_waived BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE adjustment_review_tasks
    ADD COLUMN IF NOT EXISTS waiver_reason TEXT;

COMMENT ON COLUMN adjustment_review_tasks.evidence_waived IS '是否豁免了证据要求（合伙人批准时可豁免，后续补挂证据）';
COMMENT ON COLUMN adjustment_review_tasks.waiver_reason IS '豁免证据的理由（豁免时必填，非豁免为 NULL）';
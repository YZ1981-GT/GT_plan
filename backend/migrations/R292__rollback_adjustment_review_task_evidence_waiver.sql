-- R292: 回滚 V292（调整分录复核任务证据豁免审计两列）
ALTER TABLE adjustment_review_tasks
    DROP COLUMN IF EXISTS evidence_waived;
ALTER TABLE adjustment_review_tasks
    DROP COLUMN IF EXISTS waiver_reason;
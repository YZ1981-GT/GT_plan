-- R295: 回滚 V295 —— 重建 V149 的两张 MCP 审计表与 ai_chat_runs 的三个计量列。
-- 注意：这是**恢复原状**用的脚本；V295 的裁决是永久删除（实现走 Redis + audit_log），
--       本脚本只在需要复原 V149 结构时才执行。
BEGIN;

ALTER TABLE ai_chat_runs
    ADD COLUMN IF NOT EXISTS mcp_token_issued BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE ai_chat_runs
    ADD COLUMN IF NOT EXISTS mcp_calls_used INTEGER NOT NULL DEFAULT 0;
ALTER TABLE ai_chat_runs
    ADD COLUMN IF NOT EXISTS mcp_total_bytes BIGINT NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS ai_chat_mcp_call_log (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id UUID NOT NULL,
    tool_call_id VARCHAR(128) NOT NULL,
    tool_name VARCHAR(64) NOT NULL,
    token_id VARCHAR(32) NOT NULL,
    user_id UUID NOT NULL,
    project_id UUID NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'started',
    result_bytes INTEGER NOT NULL DEFAULT 0,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    error_code VARCHAR(64),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_ai_chat_mcp_call_log_run
    ON ai_chat_mcp_call_log (run_id, created_at);
CREATE INDEX IF NOT EXISTS idx_ai_chat_mcp_call_log_token
    ON ai_chat_mcp_call_log (token_id);

CREATE TABLE IF NOT EXISTS ai_chat_mcp_token_revocations (
    token_id VARCHAR(32) PRIMARY KEY,
    run_id UUID NOT NULL,
    user_id UUID NOT NULL,
    revoked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    reason VARCHAR(64) NOT NULL DEFAULT 'run_terminal'
);
CREATE INDEX IF NOT EXISTS idx_ai_chat_mcp_token_revocations_run
    ON ai_chat_mcp_token_revocations (run_id);

COMMIT;
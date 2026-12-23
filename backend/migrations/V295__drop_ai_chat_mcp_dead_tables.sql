-- V295: 删除 V149 遗留的两张 MCP 审计死表 + ai_chat_runs 的三个 MCP 计量列
--
-- 裁决依据（2026-12-20 死表盘点，见 .kiro/steering/memory.md「死表盘点」节）：
-- 这两张表自 V149（dsh-agent-panel-integration Task 25）建表起就**从未被任何代码读写**：
--   · 配额 → services/ai_chat/mcp_budget.py 走 Redis Lua（键 ai:mcp:budget:{run_id}）跨 worker
--   · 撤销 → services/ai_chat/mcp_token.py 走 Redis SET（带 TTL）
--   · 审计 → 已有 audit_log（哈希链）承担
-- ⇒ DB 表是设计意图与实现不符的残留（V149 注释称「持久化，跨进程可见」，实现是进程内 + Redis），
--    接通它属重复建设，故选回滚删表而非补 ORM。ai_chat_runs 的三列（mcp_token_issued /
--    mcp_calls_used / mcp_total_bytes）与这两张表同因，一并删除。
--
-- 安全：全后端零读写（grep mcp_token_issued / mcp_calls_used / mcp_total_bytes 仅命中迁移与
--       schema_drift_detector 豁免表），且删表前先断言两张表无数据。
-- 同步：schema_drift_detector.py 的 5 条豁免（两张表 + 三列）已在同批删除。

BEGIN;

-- 守卫：任一表存在数据即拒绝，避免误删审计残留
DO $$
DECLARE
    v_rows BIGINT;
BEGIN
    IF to_regclass('public.ai_chat_mcp_call_log') IS NOT NULL THEN
        EXECUTE 'SELECT count(*) FROM ai_chat_mcp_call_log' INTO v_rows;
        IF v_rows > 0 THEN
            RAISE EXCEPTION 'V295 拒绝执行：ai_chat_mcp_call_log 有 % 行数据', v_rows;
        END IF;
    END IF;
    IF to_regclass('public.ai_chat_mcp_token_revocations') IS NOT NULL THEN
        EXECUTE 'SELECT count(*) FROM ai_chat_mcp_token_revocations' INTO v_rows;
        IF v_rows > 0 THEN
            RAISE EXCEPTION 'V295 拒绝执行：ai_chat_mcp_token_revocations 有 % 行数据', v_rows;
        END IF;
    END IF;
END $$;

DROP INDEX IF EXISTS idx_ai_chat_mcp_token_revocations_run;
DROP TABLE IF EXISTS ai_chat_mcp_token_revocations;

DROP INDEX IF EXISTS idx_ai_chat_mcp_call_log_run;
DROP INDEX IF EXISTS idx_ai_chat_mcp_call_log_token;
DROP TABLE IF EXISTS ai_chat_mcp_call_log;

ALTER TABLE ai_chat_runs DROP COLUMN IF EXISTS mcp_total_bytes;
ALTER TABLE ai_chat_runs DROP COLUMN IF EXISTS mcp_calls_used;
ALTER TABLE ai_chat_runs DROP COLUMN IF EXISTS mcp_token_issued;

COMMIT;
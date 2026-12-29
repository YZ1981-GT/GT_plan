-- 凭证宿主：会话 / run 的 host_type 允许 voucher；host_id 放宽到凭证键上限。

ALTER TABLE ai_chat_session DROP CONSTRAINT IF EXISTS ck_ai_chat_session_host_type;
ALTER TABLE ai_chat_session ADD CONSTRAINT ck_ai_chat_session_host_type
    CHECK (host_type IS NULL OR host_type IN (
        'workpaper', 'note', 'report', 'knowledge_doc',
        'knowledge_folder', 'global_knowledge', 'voucher'
    ));

ALTER TABLE ai_chat_runs DROP CONSTRAINT IF EXISTS ck_ai_chat_runs_host_type;
ALTER TABLE ai_chat_runs ADD CONSTRAINT ck_ai_chat_runs_host_type
    CHECK (host_type IN (
        'workpaper', 'note', 'report', 'knowledge_doc',
        'knowledge_folder', 'global_knowledge', 'voucher'
    ));

ALTER TABLE ai_chat_session ALTER COLUMN host_id TYPE VARCHAR(600);
ALTER TABLE ai_chat_runs ALTER COLUMN host_id TYPE VARCHAR(600);

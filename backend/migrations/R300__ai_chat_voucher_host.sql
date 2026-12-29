-- 回滚 V300。host_id 不缩回 128：已写入的凭证键可能更长，缩列会失败。

ALTER TABLE ai_chat_session DROP CONSTRAINT IF EXISTS ck_ai_chat_session_host_type;
ALTER TABLE ai_chat_session ADD CONSTRAINT ck_ai_chat_session_host_type
    CHECK (host_type IS NULL OR host_type IN (
        'workpaper', 'note', 'report', 'knowledge_doc',
        'knowledge_folder', 'global_knowledge'
    ));

ALTER TABLE ai_chat_runs DROP CONSTRAINT IF EXISTS ck_ai_chat_runs_host_type;
ALTER TABLE ai_chat_runs ADD CONSTRAINT ck_ai_chat_runs_host_type
    CHECK (host_type IN (
        'workpaper', 'note', 'report', 'knowledge_doc',
        'knowledge_folder', 'global_knowledge'
    ));

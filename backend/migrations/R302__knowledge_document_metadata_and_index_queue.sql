-- R302: 回滚 V302 —— 去掉知识文档属性列与检索索引排队列（index_status 原列保留）。
DROP INDEX IF EXISTS ix_knowledge_documents_index_queue;
ALTER TABLE knowledge_documents DROP CONSTRAINT IF EXISTS ck_knowledge_documents_authority_level;
ALTER TABLE knowledge_documents DROP COLUMN IF EXISTS index_due_at;
ALTER TABLE knowledge_documents DROP COLUMN IF EXISTS index_attempts;
ALTER TABLE knowledge_documents DROP COLUMN IF EXISTS authority_level;
ALTER TABLE knowledge_documents DROP COLUMN IF EXISTS expired_on;
ALTER TABLE knowledge_documents DROP COLUMN IF EXISTS effective_on;
ALTER TABLE knowledge_documents DROP COLUMN IF EXISTS published_on;
ALTER TABLE knowledge_documents DROP COLUMN IF EXISTS author;
ALTER TABLE knowledge_documents DROP COLUMN IF EXISTS source_url;

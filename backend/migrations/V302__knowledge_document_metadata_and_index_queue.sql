-- V302: 知识文档属性 + 检索索引排队（spec knowledge-retrieval-quality R3 / R6）。
--
-- 属性：来源链接、作者 / 发布机构、发布 / 生效 / 失效日期、权威级别（检索排序权重用）。
-- authority_level：law 法律法规 / standard 准则 / regulation 监管规定 / guidance 指引 /
--   internal 所内资料 / external 外部观点；NULL = 未标。
-- 索引排队：index_status 沿用（pending 待索引 / indexing 索引中 / indexed / failed / skipped …）；
--   index_due_at：pending 时 = 下次可尝试时间（退避）；indexing 时 = 租约到期（过期可被重新认领）；
--   index_attempts：已认领次数，写回以它为围栏 —— 只有当前租约持有者能落库。
-- 不回填：存量文档 index_status 保持原值；切块规则变更后用 scripts/ops/rebuild_knowledge_index.py 重新排队。
ALTER TABLE knowledge_documents ADD COLUMN IF NOT EXISTS source_url TEXT;
ALTER TABLE knowledge_documents ADD COLUMN IF NOT EXISTS author VARCHAR(200);
ALTER TABLE knowledge_documents ADD COLUMN IF NOT EXISTS published_on DATE;
ALTER TABLE knowledge_documents ADD COLUMN IF NOT EXISTS effective_on DATE;
ALTER TABLE knowledge_documents ADD COLUMN IF NOT EXISTS expired_on DATE;
ALTER TABLE knowledge_documents ADD COLUMN IF NOT EXISTS authority_level VARCHAR(20);
ALTER TABLE knowledge_documents ADD COLUMN IF NOT EXISTS index_attempts INTEGER NOT NULL DEFAULT 0;
ALTER TABLE knowledge_documents ADD COLUMN IF NOT EXISTS index_due_at TIMESTAMPTZ;
ALTER TABLE knowledge_documents DROP CONSTRAINT IF EXISTS ck_knowledge_documents_authority_level;
ALTER TABLE knowledge_documents ADD CONSTRAINT ck_knowledge_documents_authority_level
    CHECK (authority_level IS NULL OR authority_level IN
        ('law', 'standard', 'regulation', 'guidance', 'internal', 'external'));
CREATE INDEX IF NOT EXISTS ix_knowledge_documents_index_queue
    ON knowledge_documents (index_due_at)
    WHERE index_status IN ('pending', 'indexing');

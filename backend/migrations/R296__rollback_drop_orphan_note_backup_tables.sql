-- R296: 回滚 V296 —— 重建两张被删的附注治理备份表（空表）。
-- 列结构按删表前真库 information_schema 现扫复刻（2026-12-23）。
-- 注意：原表数据（2 / 4 行）无法恢复，本脚本只恢复结构；若需数据须从备份文件找回。
BEGIN;

CREATE TABLE IF NOT EXISTS _note_ai_text_backup (
    id UUID PRIMARY KEY,
    project_id UUID NOT NULL,
    year INTEGER NOT NULL,
    note_section VARCHAR(255),
    text_content TEXT,
    backup_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS _note_wrong_year_orphan_backup (
    id UUID PRIMARY KEY,
    backed_up_at TIMESTAMPTZ,
    row_json JSONB
);

COMMIT;
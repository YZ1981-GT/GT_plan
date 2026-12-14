-- V287: 合并附注明细映射工作台
-- spec: consol-note-mapping-workbench 任务 1
--
-- 3 张新表：
--   consol_note_table_mapping     — 表对应（单体某张表 → 合并某张表，项目级人工确认）
--   consol_note_workbench_draft   — 工作台草稿（按项目 + 年度 + 节点 + 科目，CAS 版本号）
--   consol_note_mapping_template  — 规则模板（按科目打包表对应 + 行对应；仅自己 / 本项目组）
-- ─── 1. 表对应 ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS consol_note_table_mapping (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id              UUID         NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    year                    INTEGER      NOT NULL,
    consol_section_id       VARCHAR(64)  NOT NULL,
    entity_node_key         VARCHAR(128) NOT NULL,
    entity_project_id       UUID         NOT NULL,
    standalone_note_section VARCHAR(64)  NOT NULL DEFAULT '',
    source_table_key        VARCHAR(255) NOT NULL,
    source_table_name       VARCHAR(255) NOT NULL DEFAULT '',
    source_table_ordinal    INTEGER      NOT NULL DEFAULT 0,
    match_type              VARCHAR(32)  NOT NULL DEFAULT 'manual',
    confirmed_by            UUID         REFERENCES users(id) ON DELETE SET NULL,
    confirmed_at            TIMESTAMPTZ,
    is_active               BOOLEAN      NOT NULL DEFAULT true,
    created_at              TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT ck_cntm_ordinal CHECK (source_table_ordinal >= 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_cntm_active
    ON consol_note_table_mapping (project_id, year, consol_section_id, entity_node_key,
                                  source_table_key, source_table_ordinal)
    WHERE is_active = true;
CREATE INDEX IF NOT EXISTS idx_cntm_project_entity
    ON consol_note_table_mapping (project_id, year, entity_node_key)
    WHERE is_active = true;
-- ─── 2. 工作台草稿 ────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS consol_note_workbench_draft (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id      UUID         NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    year            INTEGER      NOT NULL,
    node_key        VARCHAR(128) NOT NULL,
    consol_parent   VARCHAR(128) NOT NULL,
    payload         JSONB        NOT NULL DEFAULT '{}'::jsonb,
    version         INTEGER      NOT NULL DEFAULT 1,
    updated_by      UUID         REFERENCES users(id) ON DELETE SET NULL,
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT ck_cnwd_version_positive CHECK (version > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_cnwd_scope
    ON consol_note_workbench_draft (project_id, year, node_key, consol_parent);
-- ─── 3. 规则模板 ──────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS consol_note_mapping_template (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name              VARCHAR(200) NOT NULL,
    description       TEXT,
    template_type     VARCHAR(20)  NOT NULL,
    consol_parent     VARCHAR(128) NOT NULL,
    share_scope       VARCHAR(20)  NOT NULL DEFAULT 'personal',
    owner_user_id     UUID         REFERENCES users(id) ON DELETE SET NULL,
    owner_project_id  UUID         REFERENCES projects(id) ON DELETE SET NULL,
    payload           JSONB        NOT NULL DEFAULT '{}'::jsonb,
    version           INTEGER      NOT NULL DEFAULT 1,
    created_by        UUID         REFERENCES users(id) ON DELETE SET NULL,
    updated_by        UUID         REFERENCES users(id) ON DELETE SET NULL,
    created_at        TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ  NOT NULL DEFAULT now(),
    is_deleted        BOOLEAN      NOT NULL DEFAULT false,
    CONSTRAINT ck_cnmt_template_type CHECK (template_type IN ('soe', 'listed')),
    CONSTRAINT ck_cnmt_share_scope   CHECK (share_scope IN ('personal', 'team')),
    CONSTRAINT ck_cnmt_team_owner    CHECK (share_scope <> 'team' OR owner_project_id IS NOT NULL),
    CONSTRAINT ck_cnmt_version_positive CHECK (version > 0)
);
CREATE INDEX IF NOT EXISTS idx_cnmt_parent
    ON consol_note_mapping_template (template_type, consol_parent)
    WHERE is_deleted = false;
CREATE INDEX IF NOT EXISTS idx_cnmt_owner_project
    ON consol_note_mapping_template (owner_project_id)
    WHERE is_deleted = false;

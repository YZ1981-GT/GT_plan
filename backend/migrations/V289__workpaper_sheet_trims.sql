-- V289: 底稿表级裁剪（C 类一键裁剪）
-- spec: c-class-one-click-trim 任务 2
--
-- 一行 = 本项目裁掉的一张底稿表（trim_key 为表编码，如 D1-6）或一个程序表程序行（K8A#6）。
-- 不放 procedure_instances：wp_index 编码 D2-6 是「应收账款检查」整册，表编码 D2-6 只是其中的关联方检查表，
-- 放进程序行会被粗裁判定成整册裁掉。恢复 = 软删（记 deleted_by / deleted_at），再裁 = 新插一行。
CREATE TABLE IF NOT EXISTS workpaper_sheet_trims (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id      UUID         NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    trim_key        VARCHAR(64)  NOT NULL,
    kind            VARCHAR(20)  NOT NULL DEFAULT 'sheet',
    account_code    VARCHAR(20)  NOT NULL,
    reason          TEXT         NOT NULL,
    reason_code     VARCHAR(50)  NOT NULL DEFAULT 'c_class_simplified',
    source          VARCHAR(30)  NOT NULL DEFAULT 'c_class_profile',
    profile_version VARCHAR(30),
    created_by      UUID         REFERENCES users(id) ON DELETE SET NULL,
    deleted_by      UUID         REFERENCES users(id) ON DELETE SET NULL,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    is_deleted      BOOLEAN      NOT NULL DEFAULT false,
    deleted_at      TIMESTAMPTZ,
    CONSTRAINT ck_wst_kind CHECK (kind IN ('sheet', 'program_row')),
    CONSTRAINT ck_wst_key_not_blank CHECK (trim(trim_key) <> '')
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_wst_active
    ON workpaper_sheet_trims (project_id, trim_key)
    WHERE is_deleted = false;

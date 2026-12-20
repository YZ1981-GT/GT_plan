-- V291: 公式片段库落库（公式管理体检 #2，2026-12-20）
-- 此前 useFormulaSnippetLibrary 是纯前端 localStorage（key=gt-formula-snippets:{projectId}）：
-- 换浏览器/清缓存即丢、跨设备不同步 ⇒ 落库做项目级 + 用户级持久化。
-- 与自定义函数（V290，全局 admin-only）不同：片段是普通审计员的项目级个人数据，
-- 门控走项目访问权限（非 admin-only）。同项目同用户同名覆盖（对应原 localStorage 同名覆盖语义）。
CREATE TABLE IF NOT EXISTS formula_snippets (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id   UUID         NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    user_id      UUID         NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name         VARCHAR(128) NOT NULL,
    expression   TEXT         NOT NULL,
    created_at   TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT uq_formula_snippet_project_user_name UNIQUE (project_id, user_id, name),
    CONSTRAINT ck_formula_snippet_name_not_blank CHECK (trim(name) <> ''),
    CONSTRAINT ck_formula_snippet_expression_not_blank CHECK (trim(expression) <> '')
);

CREATE INDEX IF NOT EXISTS ix_formula_snippets_project_user
    ON formula_snippets (project_id, user_id);
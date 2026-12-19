-- V290: 自定义公式函数落库（tmp_formula_review2/HANDOFF_3TASKS.md 任务 1）
-- 此前 formula_custom_functions 服务注册表是进程内 dict：重启丢失、多 worker 各一份、
-- 前端零入口 ⇒ 写接口停用（501 FORMULA_CUSTOM_FUNCTION_NOT_PERSISTED）。
-- 本迁移建持久表，服务层改 DB 读写后路由摘 501。
-- 全局能力（无项目维度，ADR-FMC-06）；name 统一大写入，唯一约束防重。
CREATE TABLE IF NOT EXISTS formula_custom_functions (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name         VARCHAR(64)  NOT NULL,
    expression   TEXT         NOT NULL,
    description  TEXT         NOT NULL DEFAULT '',
    param_names  JSONB        NOT NULL DEFAULT '[]'::jsonb,
    created_by   UUID         NULL REFERENCES users(id) ON DELETE SET NULL,
    created_at   TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT uq_formula_custom_function_name UNIQUE (name),
    CONSTRAINT ck_fcf_name_not_blank CHECK (trim(name) <> ''),
    CONSTRAINT ck_fcf_expression_not_blank CHECK (trim(expression) <> '')
);
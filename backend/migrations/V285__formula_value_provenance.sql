-- spec formula-hub-data-chain-closure R2：试算表 / 调整分录 / 底稿格的值来源入库。
-- formula_value_run：一次记录来源的运行（试算表重算、发布、底稿关联）。
-- formula_value_provenance：每个值一行，(project_id, year, domain, value_key) 唯一；
--   provenance 为 FinalValueProvenanceV1（formula_provenance.py）。
CREATE TABLE IF NOT EXISTS formula_value_run (
    id UUID PRIMARY KEY,
    project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    year INTEGER NOT NULL,
    domain VARCHAR(32) NOT NULL,
    trigger VARCHAR(64) NOT NULL,
    triggered_by UUID NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'succeeded',
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ NULL,
    summary JSONB NULL
);
CREATE INDEX IF NOT EXISTS idx_formula_value_run_project_year
    ON formula_value_run (project_id, year, domain, started_at);

CREATE TABLE IF NOT EXISTS formula_value_provenance (
    id UUID PRIMARY KEY,
    project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    year INTEGER NOT NULL,
    domain VARCHAR(32) NOT NULL,
    value_key VARCHAR(512) NOT NULL,
    value JSONB NULL,
    provenance JSONB NOT NULL,
    run_id UUID NULL REFERENCES formula_value_run(id) ON DELETE SET NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_formula_value_provenance_key UNIQUE (project_id, year, domain, value_key)
);
CREATE INDEX IF NOT EXISTS idx_formula_value_provenance_run
    ON formula_value_provenance (run_id);

-- R298: 回滚 V298 —— 重建 advanced_query_writeback（空表，列与索引按删表前真库现扫复刻，2026-12-28）。
BEGIN;
CREATE TABLE IF NOT EXISTS advanced_query_writeback (
  id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  project_id    UUID NOT NULL,
  addr_id       TEXT NOT NULL,
  wp_id         UUID,
  old_value     JSONB,
  new_value     JSONB,
  operator_id   UUID NOT NULL,
  result        TEXT NOT NULL,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_aqw_addr_id ON advanced_query_writeback (addr_id);
CREATE INDEX IF NOT EXISTS idx_aqw_project ON advanced_query_writeback (project_id, created_at DESC);
COMMIT;

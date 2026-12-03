-- 回滚 V284：重建 plain 窗口索引。大库上非并发建索引会长时间锁表，
-- 请改用 python backend/scripts/ops/build_ledger_query_indexes.py --index ledger-window --index aux-window --apply --confirm BUILD_LEDGER_INDEXES
CREATE INDEX IF NOT EXISTS idx_tb_ledger_active_window
    ON public.tb_ledger (project_id, year, dataset_id, account_code, voucher_date ASC NULLS LAST, voucher_no ASC NULLS LAST, id ASC)
    WHERE is_deleted = false;
CREATE INDEX IF NOT EXISTS idx_tb_aux_ledger_active_window
    ON public.tb_aux_ledger (project_id, year, dataset_id, account_code, aux_type, aux_code, voucher_date ASC NULLS LAST, voucher_no ASC NULLS LAST, id ASC)
    WHERE is_deleted = false;

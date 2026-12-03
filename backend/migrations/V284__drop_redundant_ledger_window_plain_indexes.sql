-- 删除被 V283 cover 索引完全覆盖的 plain 窗口索引（V222 建）。
-- cover 与 plain 键列逐列相同、多带 INCLUDE(debit_amount, credit_amount)，是严格超集。
-- 收益：两表合计释放约 3169 MB，序时账导入 COPY 约快 13%（2026-12-02 实测）。
-- 能力不丢：大科目翻页原先挑 plain，删后改走 cover，代价差在索引体积 4% 以内。
-- 回滚见 R284（非并发重建；大库请改用 build_ledger_query_indexes.py --index ledger-window --index aux-window）。
DROP INDEX IF EXISTS public.idx_tb_ledger_active_window;
DROP INDEX IF EXISTS public.idx_tb_aux_ledger_active_window;

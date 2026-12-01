-- 账套窗口查询的锚点聚合改为 index-only scan
--
-- 背景（2026-12-01 实测，tb_ledger 8,405,414 行 / 11 GB，tb_aux_ledger 18,319,459 行 / 27 GB）：
--   ledger_window_service._range_opening 的 SUM 必须扫「游标之前的全部行」。
--   在 2,532,279 行的数据集上、account_code='2221.01.21'、游标落在 90% 处（OFFSET 490000）：
--
--     无覆盖索引           481.953 ms   Heap Fetches 441,864   Buffers 444,532
--     有覆盖索引（未 VACUUM）350.989 ms   Heap Fetches 441,864   Buffers 444,532
--     有覆盖索引 + VACUUM   109.002 ms   Heap Fetches     509   Buffers   7,543
--
--   深翻页本身只要 2.863 ms —— keyset 让窗口函数只聚合游标之后的 51 行，锚点由
--   _range_opening 单独算。所以成本全在锚点，不在翻页。
--
-- 🔴 建完索引必须 VACUUM 这两张表，否则可见性映射未置位、仍是 heap fetch，
--    实测只快 27%（481 → 351 ms）。VACUUM 不能在事务块内执行，故不写进本迁移：
--        VACUUM (ANALYZE) tb_ledger;
--        VACUUM (ANALYZE) tb_aux_ledger;
--
-- 索引列序必须与 ledger_window_service._order() 的规范账序一致
-- （voucher_date NULLS LAST, voucher_no NULLS LAST, id），且把 debit_amount /
-- credit_amount 放进 INCLUDE，锚点 SUM 才能只读索引不回表。

CREATE INDEX IF NOT EXISTS idx_tb_ledger_active_window_cover
    ON tb_ledger (project_id, year, dataset_id, account_code, voucher_date, voucher_no, id)
    INCLUDE (debit_amount, credit_amount)
    WHERE is_deleted = false;

CREATE INDEX IF NOT EXISTS idx_tb_aux_ledger_active_window_cover
    ON tb_aux_ledger (
        project_id, year, dataset_id, account_code, aux_type, aux_code,
        voucher_date, voucher_no, id
    )
    INCLUDE (debit_amount, credit_amount)
    WHERE is_deleted = false;

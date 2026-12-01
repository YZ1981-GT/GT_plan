-- R283: 回滚 V283（账套窗口锚点覆盖索引）
--
-- V283 只建两个纯覆盖索引（`CREATE INDEX IF NOT EXISTS ... INCLUDE (...)`，无数据改写、
-- 无约束依赖）。回滚 = 直接 DROP，查询会退回到既有 `idx_*_active_window` 索引，
-- 功能不受影响、仅锚点聚合变慢（实测 109 ms → 481 ms，见 V283 注释的实测表）。
--
-- 🔴 注意：`DROP INDEX` 与 V283 的 `CREATE INDEX` 必须成对。若生产已按 V283 建索引，
-- 回滚会立刻失去 index-only scan 能力；若只想「暂不生效」而不是「丢索引」，
-- 应改 `ledger_window_service` 的查询而非跑本 R 文件。
DROP INDEX IF EXISTS idx_tb_ledger_active_window_cover;
DROP INDEX IF EXISTS idx_tb_aux_ledger_active_window_cover;

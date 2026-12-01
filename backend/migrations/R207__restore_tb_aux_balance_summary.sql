-- R207: 回滚 V207（补建 tb_aux_balance_summary 汇总表）
--
-- V207 补的是一张**裸 SQL 表**（无 ORM 映射，历史 Alembic 迁移建的），
-- 用于账套导入 pipeline 的「重建辅助汇总」阶段。
-- 回滚 = DROP TABLE；该表由 `rebuild_aux_balance_summary` 从 tb_aux_balance 现算重建，
-- 本表不含独有业务数据（可随时重建），DROP 不丢源头数据。
DROP TABLE IF EXISTS tb_aux_balance_summary;

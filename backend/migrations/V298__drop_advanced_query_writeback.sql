-- V298: 删除高级查询回写身份表 advanced_query_writeback
--
-- 依据（2026-12-28 高级查询死代码清退）：
--   · 高级查询三个回写端点已退役为 410 桩，写入方 snapshot_writer 族已删除；
--   · 全后端没有任何代码读写该表（ORM 类 AdvancedQueryWriteback 同批删除），共享库现存 0 行。
--
-- 安全：表里有数据即拒绝（防止盘点后又有新写入），表不存在则跳过。
BEGIN;
DO $$
DECLARE
    v_rows BIGINT;
BEGIN
    IF to_regclass('public.advanced_query_writeback') IS NOT NULL THEN
        EXECUTE 'SELECT count(*) FROM advanced_query_writeback' INTO v_rows;
        IF v_rows <> 0 THEN
            RAISE EXCEPTION 'advanced_query_writeback 仍有 % 行，拒绝删除', v_rows;
        END IF;
        EXECUTE 'DROP TABLE advanced_query_writeback';
    END IF;
END $$;
COMMIT;

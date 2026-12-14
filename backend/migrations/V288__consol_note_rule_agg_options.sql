-- V288: 合并附注映射规则加三档汇总选项列 -- spec: consol-note-agg-rules-three-tiers 任务 3
--
-- consol_note_mapping_rule 新增可空 JSONB 列 agg_options：
--   {scope: {kind: direct|all|picked, node_keys?}, floating_mode: flatten|by_column,
--    merge_column: {header, index} | null, merge_column_auto: bool}（design §2）
--   NULL = 现状行为（固定行累加 + 全范围），存量零迁移（R6.2）。
ALTER TABLE consol_note_mapping_rule ADD COLUMN IF NOT EXISTS agg_options JSONB;
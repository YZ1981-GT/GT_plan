-- R288: 回滚 V288（spec consol-note-agg-rules-three-tiers 任务 3）
ALTER TABLE consol_note_mapping_rule DROP COLUMN IF EXISTS agg_options;
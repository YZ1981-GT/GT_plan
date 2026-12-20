-- R293: 回滚 V293（附注公式运行记录 skipped_count 列）
ALTER TABLE note_formula_run
    DROP COLUMN IF EXISTS skipped_count;
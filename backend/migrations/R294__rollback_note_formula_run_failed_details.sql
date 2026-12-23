-- R294: 回滚 V294（附注公式运行记录 failed_details 列）
ALTER TABLE note_formula_run
    DROP COLUMN IF EXISTS failed_details;

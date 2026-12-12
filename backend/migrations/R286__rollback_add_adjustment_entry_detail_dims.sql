-- R286: 回滚 V286 —— 删除 adjustment_entries.detail_dims 列
-- spec: adjustment-detail-dimensions
-- 幂等：列存在才删除。additive 列，删除只丢维度，不影响科目、金额与试算表。
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.columns
    WHERE table_name = 'adjustment_entries' AND column_name = 'detail_dims') THEN
    ALTER TABLE adjustment_entries DROP COLUMN detail_dims;
  END IF;
END $$;

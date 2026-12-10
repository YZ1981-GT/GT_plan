-- V286: adjustment_entries 表增加 detail_dims 列（调整分录行的明细维度）
-- spec: adjustment-detail-dimensions
--   detail_dims — {"counterparty": 往来单位, "aging": 账龄段名, "classification": 计提方式, "category": 类别, "item": 项目}，可空。
--     NULL = 没带维度（历史行为：审定表带入按摘要 / 科目名猜目标行）。
-- 目的：调整分录能精确推到底稿审定表 / 明细表的具体行与账龄段；试算表重算只按科目汇总，不读本列。
-- 幂等：information_schema.columns 检测列存在性；additive，旧数据默认 NULL。
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.columns
    WHERE table_name = 'adjustment_entries' AND column_name = 'detail_dims') THEN
    ALTER TABLE adjustment_entries ADD COLUMN detail_dims JSONB;
  END IF;
END $$;

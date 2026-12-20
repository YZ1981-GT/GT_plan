-- V293: 附注公式运行记录加设计性跳过计数列（spec note-formula-disclosure-chain-closure 需求 R2）。
-- 背景：failed_count 原把设计性跳过（投影空行 NO_VALUE / 行超界 / 循环引用 / 空行不算比例 /
-- 审核类不回填 / 找不到存储位置等）全计入失败，重药安徽真库 36623 个「失败」单元大半是
-- 设计性不产出，与真缺陷混在一起无法治理。本迁移把两类口径分开：
--   failed_count  只计真缺陷（执行异常 / 死锁 / 回填失败 / 未知原因跳过）；
--   skipped_count 计设计性跳过（枚举见 note_formula_provenance._DESIGN_SKIPPED_REASONS）。
-- 历史行 skipped_count=0（旧口径数据不回填，语义注记于此）。
ALTER TABLE note_formula_run
    ADD COLUMN IF NOT EXISTS skipped_count INTEGER NOT NULL DEFAULT 0;
COMMENT ON COLUMN note_formula_run.skipped_count IS
    '设计性跳过计数（投影空行/行超界/循环引用/空行不算比例/审核类不回填等，非缺陷）';
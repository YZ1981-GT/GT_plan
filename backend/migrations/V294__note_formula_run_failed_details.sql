-- V294: 附注公式运行记录加逐格失败明细列（spec formula-push-note-lock-and-diagnosability 需求 R2）。
-- 背景：note_formula_run 只有计数列，error_summary 仅在执行体抛异常时由 record_run_failure 写入
-- （那条记录 status 恒 failed）。status='partial'（有 failed 格）时执行体正常返回、没有异常对象，
-- error_summary 结构性恒 NULL，逐格失败原因全丢 —— failed_count=8 无从回溯是哪 8 格、什么原因，
-- 只能去 disclosure_notes.table_data._formula_provenance 里按 error_code 逐格翻。
-- 对比 formula_push_run 有 detail jsonb 存逐底稿明细。
--
-- 不复用 error_summary：那是「整次运行挂了」的异常摘要文本，与「逐格失败清单」不是一回事，
-- 混用会让两类诊断互相覆盖。
--
-- 形状：{"items": [{"cell": "0:3:2", "status": "skipped", "reason": "…"}], "total": 8, "listed": 8}
-- 超过上限（_FAILED_DETAIL_CAP）时 listed < total 且带 "truncated": true。
-- 只在 failed_count > 0 时写；设计性跳过与 skipped_manual 不进明细（它们是预期行为，进来会淹没真失败）。
-- 历史行保持 NULL（旧口径 partial 数据无源可回填）。
ALTER TABLE note_formula_run
    ADD COLUMN IF NOT EXISTS failed_details JSONB;
COMMENT ON COLUMN note_formula_run.failed_details IS
    '逐格失败明细（仅 failed_count>0 时写；设计性跳过不进）：{items:[{cell,status,reason}],total,listed[,truncated]}';

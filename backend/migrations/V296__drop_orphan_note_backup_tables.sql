-- V296: 删除两张「清理脚本已删、回滚能力已失」的附注治理备份表
--
-- 裁决依据（2026-12-23 死表盘点第二轮，逐表探针坐实）：
--   · _note_ai_text_backup（2 行）：建表脚本 backend/scripts/fix/_fix_clear_stale_ai_text_content.py
--     已不在仓库（违反「一次性脚本用完即删」时表应同批处置的约定），--rollback 能力已失；
--     其使命（清理 text_content 残留 AI 草稿）2026-07 已完成，残留 2 行无回滚对象价值。
--   · _note_wrong_year_orphan_backup（4 行）：建表脚本同样不在仓库；2026-07-26 联动评审
--     （docs/proposals/disclosure-note-linkage-review-2026-07-26.md §4）已写明「使命完成并复核，可 drop」。
--   · 豁免同批处理：_note_text_ch8_backup 在 KNOWN_ALLOWLIST 的条目是死条目（表已不在库，
--     to_regclass=NULL），一并移除；_note_guidance_split_backup 保留（pg_only 测试夹具仍建表写入）。
--   · 有回滚能力的备份表不动：_note_text_markdown_backup（216 行，脚本 + --rollback 仍在）、
--     _sign_migration_backup / _category_correction_backup（脚本仍在）、
--     procedure_instance_identity_v217_backup / project_classification_v219_backup（R225/R219 回滚依赖）。
--
-- 安全：删表前断言两张表行数与盘点一致（2 / 4），不符即拒绝，防止盘点后又有新写入。

BEGIN;

DO $$
DECLARE
    v_rows BIGINT;
BEGIN
    IF to_regclass('public._note_ai_text_backup') IS NOT NULL THEN
        EXECUTE 'SELECT count(*) FROM _note_ai_text_backup' INTO v_rows;
        IF v_rows <> 2 THEN
            RAISE EXCEPTION 'V296 拒绝执行：_note_ai_text_backup 行数 % ≠ 盘点值 2（可能有新写入）', v_rows;
        END IF;
    END IF;
    IF to_regclass('public._note_wrong_year_orphan_backup') IS NOT NULL THEN
        EXECUTE 'SELECT count(*) FROM _note_wrong_year_orphan_backup' INTO v_rows;
        IF v_rows <> 4 THEN
            RAISE EXCEPTION 'V296 拒绝执行：_note_wrong_year_orphan_backup 行数 % ≠ 盘点值 4（可能有新写入）', v_rows;
        END IF;
    END IF;
END $$;

DROP TABLE IF EXISTS _note_wrong_year_orphan_backup;
DROP TABLE IF EXISTS _note_ai_text_backup;

COMMIT;
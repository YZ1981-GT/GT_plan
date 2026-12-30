-- V301: 补齐 docx / 虚拟码底稿的归类行（种子清单 seed_docx_document_classification.DOCX_DOCS）
--
-- spec page-4xx-and-open-without-write R1.7。种子脚本只能手工跑，后来追加进清单的编码（B60A~B60D、B60-2-*、B60-3、
-- B1-3/B1-4/B1-7、K14~K18、M1A、S12A、S33-REV、B5附件）从没进过库：/api/wp-classifications 404，B60C 退到 Excel 编辑器、
-- xlsx-to-json 对 docx 报 400；M1A 不走 m1-dividends-payable。真实项目 226 个缺归类行的编码里有 20 个因此 404，全部在清单里。
-- 这里按清单全部编码补一行（sheet_name = wp_code，与种子脚本一致），componentType 仍由 wp_code_overrides 决定。
--
-- 幂等：(wp_code, sheet_name) 有唯一索引，已存在（手工跑过种子的库）就跳过、不改。
-- id = md5('V301:' || wp_code)::uuid：R301 只删这些确定 id 的行，手工种子插入的行（随机 id）不受影响。
-- 清单以后再追加编码，要另写迁移；守卫 test_docx_classification_seed_migrated 会按清单逐个检查。

INSERT INTO workpaper_sheet_classification (
    id, wp_code, sheet_name, class_code, class, is_real_workpaper, exclude_from_archive,
    exclude_from_progress, is_static_doc, scope, template_version_id, created_at, updated_at
)
SELECT md5('V301:' || v.wp_code)::uuid, v.wp_code, v.wp_code, v.class_code, v.class, true, false,
       false, false, 'standalone',
       (SELECT id FROM workpaper_template_version WHERE is_current = TRUE LIMIT 1),
       now(), now()
FROM (VALUES
    ('A18', 'A-报告文档', 'A'),
    ('A18-1', 'A-报告文档', 'A'),
    ('A18-2', 'A-报告文档', 'A'),
    ('A26', 'A-报告文档', 'A'),
    ('A26-1', 'A-报告文档', 'A'),
    ('A26-2', 'A-报告文档', 'A'),
    ('A26-3', 'A-报告文档', 'A'),
    ('A26-4', 'A-报告文档', 'A'),
    ('A27', 'A-报告文档', 'A'),
    ('A27-1', 'A-报告文档', 'A'),
    ('B5', 'B-报告文档', 'B'),
    ('K14', 'K-审定表', 'K'),
    ('K15', 'K-审定表', 'K'),
    ('K16', 'K-审定表', 'K'),
    ('K17', 'K-审定表', 'K'),
    ('K18', 'K-审定表', 'K'),
    ('S17', 'S-审定表', 'S'),
    ('B1-3', 'A-程序表', 'A'),
    ('B1-4', 'A-报告文档', 'A'),
    ('B1-7', 'A-报告文档', 'A'),
    ('B60A', 'B-报告文档', 'B'),
    ('B60B', 'B-报告文档', 'B'),
    ('B60C', 'B-报告文档', 'B'),
    ('B60D', 'B-报告文档', 'B'),
    ('B60-2-1', 'B-报告文档', 'B'),
    ('B60-2-2', 'B-报告文档', 'B'),
    ('B60-2-3', 'B-报告文档', 'B'),
    ('B60-3', 'B-报告文档', 'B'),
    ('M1A', 'A-实质性程序', 'A'),
    ('B5附件', 'B-报告文档', 'B'),
    ('S12A', 'S-审定表', 'S'),
    ('S33-REV', 'S-审定表', 'S')
) AS v(wp_code, class_code, class)
ON CONFLICT (wp_code, sheet_name) DO NOTHING;

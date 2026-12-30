-- R301: 回滚 V301 —— 只删 V301 插入的归类行（id = md5('V301:' || wp_code)::uuid）
--
-- 手工跑种子脚本插入的同编码行是随机 id，不删。

DELETE FROM workpaper_sheet_classification c
USING (VALUES
    ('A18'),
    ('A18-1'),
    ('A18-2'),
    ('A26'),
    ('A26-1'),
    ('A26-2'),
    ('A26-3'),
    ('A26-4'),
    ('A27'),
    ('A27-1'),
    ('B5'),
    ('K14'),
    ('K15'),
    ('K16'),
    ('K17'),
    ('K18'),
    ('S17'),
    ('B1-3'),
    ('B1-4'),
    ('B1-7'),
    ('B60A'),
    ('B60B'),
    ('B60C'),
    ('B60D'),
    ('B60-2-1'),
    ('B60-2-2'),
    ('B60-2-3'),
    ('B60-3'),
    ('M1A'),
    ('B5附件'),
    ('S12A'),
    ('S33-REV')
) AS v(wp_code)
WHERE c.wp_code = v.wp_code
  AND c.sheet_name = v.wp_code
  AND c.id = md5('V301:' || v.wp_code)::uuid;

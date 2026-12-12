"""连真库的 checklist 写入用例取底稿的唯一口径（2026-12-11）。

🔴 原先 10 个用例各自 ``SELECT id, project_id FROM working_paper LIMIT 1``：取到哪个项目全凭表的物理顺序，
2026-12-11 实测取到的是真实项目（重庆和平药房 A16-5），而清理按 ``item_id LIKE '<前缀>-%'`` 删整张底稿的
条目 —— 表顺序一变就会删掉审计师录入的数据。这里只取【测试】项目里**一行 checklist 都没有**的底稿：
前缀清理只能删到用例自己写的行。
"""
from __future__ import annotations

from sqlalchemy import text

TEST_PROJECT_MARK = "【测试】"

_SQL = text(
    """
    SELECT w.id, w.project_id
    FROM working_paper w
    JOIN projects p ON p.id = w.project_id
    WHERE p.name LIKE :mark
      AND COALESCE(p.is_deleted, false) = false
      AND COALESCE(w.is_deleted, false) = false
      AND NOT EXISTS (SELECT 1 FROM checklist_responses c WHERE c.wp_id = w.id)
    ORDER BY w.id
    LIMIT 1
    """
)


async def pick_blank_test_project_wp(conn):
    """返回【测试】项目里一张没有 checklist 行的底稿（``id`` / ``project_id``），没有则 ``None``。"""
    result = await conn.execute(_SQL, {"mark": f"%{TEST_PROJECT_MARK}%"})
    return result.fetchone()

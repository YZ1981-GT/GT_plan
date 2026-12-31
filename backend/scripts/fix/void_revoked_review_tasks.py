"""存量修正：分录已撤回复核（不再是已批准）但复核任务仍是「已批准」的，改为作废（spec trim-review-pending-decisions R2）。

撤回复核原先只把分录退回草稿、不动复核任务 ⇒ 复核历史与导出仍显示「已批准」。修正口径与现行撤回一致：
``status='stale'``、``decision_reason='已撤回复核（存量修正）'``，批准人与批准时间保留。
只处理分录组还有行（含回收站里软删的）、且所有行都不是已批准的；分录行已不存在的组归孤立记录清理脚本。

用法（仓库根目录）::

    python backend/scripts/fix/void_revoked_review_tasks.py            # 演练：列出将修改的任务，事务回滚
    python backend/scripts/fix/void_revoked_review_tasks.py --apply    # 整行备份到 backend/backups/ 后提交
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

import sqlalchemy as sa  # noqa: E402

REASON = "已撤回复核（存量修正）"
_CANDIDATES = sa.text("""
    SELECT t.id::text, p.name, t.entry_group_id::text
    FROM adjustment_review_tasks t JOIN projects p ON p.id = t.project_id
    WHERE t.status = 'approved' AND COALESCE(t.is_deleted, false) = false
      AND EXISTS (SELECT 1 FROM adjustments a WHERE a.entry_group_id = t.entry_group_id AND a.project_id = t.project_id)
      AND NOT EXISTS (SELECT 1 FROM adjustments a WHERE a.entry_group_id = t.entry_group_id
                      AND a.project_id = t.project_id AND a.review_status = 'approved')
    ORDER BY p.name, t.decided_at
""")


async def run(apply: bool, out: Path | None) -> int:
    from app.core.database import async_session

    async with async_session() as db:
        rows = (await db.execute(_CANDIDATES)).all()
        ids = [r[0] for r in rows]
        report = [{"task_id": r[0], "project": r[1], "entry_group_id": r[2]} for r in rows]
        if ids:
            backup = (await db.execute(sa.text(
                "SELECT row_to_json(t)::text FROM adjustment_review_tasks t WHERE t.id::text = ANY(:ids)"),
                {"ids": ids})).scalars().all()
            await db.execute(sa.text(
                "UPDATE adjustment_review_tasks SET status = 'stale', decision_reason = :r, revision = revision + 1, "
                "updated_at = now() WHERE id::text = ANY(:ids) AND status = 'approved'"), {"r": REASON, "ids": ids})
        if apply and ids:
            path = BACKEND / "backups" / f"void_revoked_review_tasks_{datetime.now():%Y%m%d_%H%M%S}.jsonl"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("".join(line + "\n" for line in backup), encoding="utf-8")
            await db.commit()
            print(f"已修正 {len(ids)} 条，备份 {path}")
        else:
            await db.rollback()
            print(f"{'演练' if not apply else '无需修正'}：{len(ids)} 条（未提交）")
    if out:
        out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="备份后提交（默认演练回滚）")
    parser.add_argument("--json", type=Path, help="把将修改的任务写成 JSON")
    args = parser.parse_args()
    return asyncio.run(run(args.apply, args.json))


if __name__ == "__main__":
    sys.exit(main())

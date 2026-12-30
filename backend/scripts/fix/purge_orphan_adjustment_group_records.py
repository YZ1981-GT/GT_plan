"""清理分录组已不存在的组级工作流数据（spec trim-review-followup-closure R3 / R5.1）。

回收站永久删除原先只删分录行（修复前），复核任务 / 处理事件 / 客户入账 / 协作 / 编辑锁 / 通知都留下并指向已不存在的
分录组。本脚本按永久删除的同一规则（``app.services.adjustment_group_purge``）清理这些存量孤立记录：
试算表变更历史、值来源、审计日志、导入结果不动；多组批量通知不动。

默认演练：删除在事务里做完再回滚，打印每个分录组各表删除行数；``--apply`` 才提交，提交前把要删的行整行备份到
``backend/backups/orphan_adjustment_group_records_<时间>.jsonl``。

用法：
  python backend/scripts/fix/purge_orphan_adjustment_group_records.py [--json <输出文件>] [--apply]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND))

import sqlalchemy as sa  # noqa: E402

from app.services.adjustment_group_purge import orphan_groups, purge_orphan_group  # noqa: E402

#: 备份范围（表, 匹配本组的条件）；与 purge_group_records 删除范围一致
_BACKUP = (
    ("adjustment_treatment_events", "entry_group_id = CAST(:g AS uuid)"),
    ("adjustment_client_bookings", "entry_group_id = CAST(:g AS uuid)"),
    ("adjustment_review_tasks", "entry_group_id = CAST(:g AS uuid)"),
    ("adjustment_collaboration_event", "collaboration_id IN (SELECT id FROM adjustment_collaboration "
                                       "WHERE entry_group_id = CAST(:g AS uuid))"),
    ("adjustment_collaboration", "entry_group_id = CAST(:g AS uuid)"),
    ("adjustment_editing_locks", "entry_group_id = CAST(:g AS uuid)"),
    ("notifications", "related_object_type = 'adjustment' AND related_object_id = CAST(:g AS uuid)"),
)


async def run(args: argparse.Namespace) -> int:
    from app.core.database import async_session

    results, backup = [], []
    async with async_session() as db:
        names = {str(r[0]): (r[1], bool(r[2])) for r in (await db.execute(sa.text(
            "SELECT id, name, COALESCE(is_deleted, false) FROM projects"))).all()}
        for project_id, gid in await orphan_groups(db):
            for table, cond in _BACKUP:
                rows = (await db.execute(sa.text(
                    f"SELECT row_to_json(t)::text FROM {table} t WHERE {cond}"), {"g": str(gid)})).scalars().all()  # noqa: S608
                backup += [{"table": table, "entry_group_id": str(gid), "row": json.loads(r)} for r in rows]
            counts = await purge_orphan_group(db, project_id, gid)
            name, deleted = names.get(str(project_id), ("（项目未知）", False))
            results.append({"project_id": str(project_id) if project_id else None, "project": name,
                            "project_deleted": deleted, "entry_group_id": str(gid),
                            "deleted": {k: v for k, v in counts.items() if v}})
        if args.apply:
            path = BACKEND / "backups" / f"orphan_adjustment_group_records_{datetime.now():%Y%m%d_%H%M%S}.jsonl"
            path.parent.mkdir(exist_ok=True)
            path.write_text("\n".join(json.dumps(r, ensure_ascii=False, default=str) for r in backup) + "\n",
                            encoding="utf-8")
            await db.commit()
            print(f"已提交；备份 {len(backup)} 行 → {path}")
        else:
            await db.rollback()
            print(f"演练：已回滚（加 --apply 才写入；备份将有 {len(backup)} 行）")
    for r in results:
        flag = "（项目已删除）" if r["project_deleted"] else ""
        detail = "、".join(f"{t} {n}" for t, n in r["deleted"].items()) or "无"
        print(f"{r['project']}{flag} 分录组 {r['entry_group_id']}：{detail}")
    print(f"共 {len(results)} 个孤立分录组")
    if args.json:
        Path(args.json).write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="清理分录组已不存在的组级工作流数据")
    parser.add_argument("--json", help="结果另写成 JSON 文件")
    parser.add_argument("--apply", action="store_true", help="提交删除（默认演练后回滚）")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())

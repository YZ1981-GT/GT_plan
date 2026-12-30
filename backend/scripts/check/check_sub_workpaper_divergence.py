"""子编码底稿与科目主底稿的数据分叉对账（spec trim-refresh-sampling-defect-closure R3 / T4）。

子编码底稿（D2-6、H1-1 …）与科目主底稿用同一个科目组件：页面现在打开子底稿会转到主底稿，但转之前
子底稿自己存过、主底稿没有或内容不同的条目会看不到，打开时只提示、不转。本脚本列出这些条目。

默认只读，列出每个项目的分叉条目（exit 0 = 没有，exit 2 = 有）。
``--copy-missing --apply``：只把「主底稿没有」的条目原样复制进主底稿（经 ChecklistResponseWriter），
「内容不同」的条目一概不动、留给编制人决定；复制前把要写的条目整行备份到 backend/backups/。
不带 ``--apply`` 时复制在事务里演练后回滚。

用法：
  python backend/scripts/check/check_sub_workpaper_divergence.py [--project <id>] [--json <输出文件>]
  python backend/scripts/check/check_sub_workpaper_divergence.py --project <id> --copy-missing [--apply]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND))

import sqlalchemy as sa  # noqa: E402

from app.services.c_class_trim_profile import account_of_table  # noqa: E402
from app.services.wp_account_host import MISSING_IN_HOST, resolve_account_host, same_account_component  # noqa: E402
from app.services.wp_code_override_loader import load_wp_code_overrides  # noqa: E402


async def _projects(db, project: str | None) -> list[tuple[str, str]]:
    sql = "SELECT id::text, name FROM projects WHERE COALESCE(is_deleted, false) = false"
    params: dict[str, Any] = {}
    if project:
        sql += " AND id = CAST(:pid AS uuid)"
        params["pid"] = project
    return [(r[0], r[1]) for r in (await db.execute(sa.text(sql + " ORDER BY name"), params)).all()]


async def _sub_workpapers(db, project_id: str, overrides: dict[str, str]) -> list[tuple[str, str]]:
    rows = (await db.execute(sa.text("""
        SELECT wp.id::text, wi.wp_code FROM working_paper wp JOIN wp_index wi ON wi.id = wp.wp_index_id
        WHERE wp.project_id = CAST(:pid AS uuid)
          AND COALESCE(wp.is_deleted, false) = false AND COALESCE(wi.is_deleted, false) = false
        ORDER BY wi.wp_code
    """), {"pid": project_id})).all()
    out = []
    for wp_id, raw in rows:
        code = str(raw or "").strip().upper()
        account = account_of_table(code)
        if account and account != code and same_account_component(code, account, overrides):
            out.append((wp_id, code))
    return out


async def _rows(db, wp_id: str, items: list[str]) -> list[dict[str, Any]]:
    rows = (await db.execute(sa.text(
        "SELECT item_id, remark, conclusion, wp_ref FROM checklist_responses "
        "WHERE wp_id = CAST(:wp AS uuid) AND item_id = ANY(:items) ORDER BY item_id"),
        {"wp": wp_id, "items": items})).all()
    return [{"item_id": r[0], "remark": r[1], "conclusion": r[2], "wp_ref": r[3]} for r in rows]


async def _copy_missing(db, project_id: str, sub_id: str, host_id: str, items: list[str]) -> list[dict[str, Any]]:
    from app.services.checklist_response_writer import ChecklistResponseWriter

    rows = await _rows(db, sub_id, items)
    writer = await ChecklistResponseWriter.for_workpaper(db, host_id, expected_project_id=project_id, updated_by=None)
    for row in rows:
        await writer.upsert(row["item_id"], remark=row["remark"], conclusion=row["conclusion"], wp_ref=row["wp_ref"])
    return rows


async def run(args: argparse.Namespace) -> int:
    from app.core.database import async_session

    overrides = load_wp_code_overrides()
    report: list[dict[str, Any]] = []
    copied: list[dict[str, Any]] = []
    async with async_session() as db:
        for project_id, name in await _projects(db, args.project):
            for sub_id, code in await _sub_workpapers(db, project_id, overrides):
                info = await resolve_account_host(db, sub_id)
                if info is None or not info.divergent:
                    continue
                entry = {"project_id": project_id, "project": name, "wp_id": sub_id, "wp_code": code,
                         "host_wp_id": info.host_wp_id, "host_wp_code": info.host_wp_code,
                         "divergent": info.divergent}
                report.append(entry)
                missing = [d["item_id"] for d in info.divergent if d["state"] == MISSING_IN_HOST]
                if args.copy_missing and missing and info.host_wp_id:
                    for row in await _copy_missing(db, project_id, sub_id, info.host_wp_id, missing):
                        copied.append({"project_id": project_id, "from_wp_id": sub_id, "from_wp_code": code,
                                       "host_wp_id": info.host_wp_id, "host_wp_code": info.host_wp_code, **row})
        if args.copy_missing and args.apply and copied:
            backup_dir = BACKEND / "backups"
            backup_dir.mkdir(exist_ok=True)
            path = backup_dir / f"sub_wp_copy_missing_{datetime.now():%Y%m%d_%H%M%S}.jsonl"
            path.write_text("\n".join(json.dumps(r, ensure_ascii=False, default=str) for r in copied) + "\n",
                            encoding="utf-8")
            await db.commit()
            print(f"已复制 {len(copied)} 个条目进主底稿（回退：按 {path.name} 删除这些 host_wp_id + item_id 行）")
        else:
            await db.rollback()
            if args.copy_missing:
                print(f"演练：可复制 {len(copied)} 个「主底稿没有」的条目，已回滚；加 --apply 才写入")

    for entry in report:
        items = "、".join(f"{d['item_id']}（{d['label']}）" for d in entry["divergent"])
        print(f"{entry['project']} {entry['wp_code']} → {entry['host_wp_code']}：{items}")
    print(f"共 {len(report)} 张子底稿有未合并的数据")
    if args.json:
        Path(args.json).write_text(json.dumps({"divergent": report, "copied": copied}, ensure_ascii=False,
                                              indent=2, default=str), encoding="utf-8")
    return 2 if report else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="子编码底稿与科目主底稿的数据分叉对账")
    parser.add_argument("--project", help="只查一个项目（UUID）")
    parser.add_argument("--json", help="结果另写成 JSON 文件")
    parser.add_argument("--copy-missing", action="store_true", help="把主底稿没有的条目复制进主底稿（内容不同的不动）")
    parser.add_argument("--apply", action="store_true", help="与 --copy-missing 同用才真写入；否则演练后回滚")
    args = parser.parse_args()
    if args.apply and not args.copy_missing:
        parser.error("--apply 只能与 --copy-missing 一起用")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())

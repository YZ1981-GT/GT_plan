"""子编码底稿数据归一到科目主底稿（spec trim-review-followup-closure R4.3 / R5.3）。

规则见 ``app.services.wp_sub_merge``。默认演练：全部写入在事务里做完再回滚，打印每张子底稿每个条目的处置；
``--apply`` 才提交，提交前把子底稿全部条目、主底稿被改条目的原值、值来源、改挂的抽凭行整行备份到
``backend/backups/sub_wp_merge_<时间>.jsonl``（回退：按备份恢复子底稿条目与抽凭行的底稿 id）。
每张子底稿各用一个保存点：一张失败（如抽凭行唯一约束冲突）只跳过它，不影响其余。

用法：
  python backend/scripts/fix/merge_sub_workpaper_data.py [--project <id>] [--json <输出文件>] [--apply]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND))

import sqlalchemy as sa  # noqa: E402

from app.services.wp_sub_merge import candidate_subs, merge_sub  # noqa: E402

ACTION_LABELS = {"blank": "空值删除", "same": "与主底稿相同删除", "derived": "派生条目删除（刷新重建）",
                 "copy": "复制进主底稿", "merge": "抽凭批次并入", "conflict": "内容不同，以主底稿为准"}


async def run(args: argparse.Namespace) -> int:
    from app.core.database import async_session

    reports = []
    failures: list[str] = []
    async with async_session() as db:
        sql = "SELECT id::text, name FROM projects WHERE COALESCE(is_deleted, false) = false"
        params = {}
        if args.project:
            sql += " AND id = CAST(:p AS uuid)"
            params["p"] = args.project
        for pid, name in (await db.execute(sa.text(sql + " ORDER BY name"), params)).all():
            for sub_id in await candidate_subs(db, pid):
                savepoint = await db.begin_nested()
                try:
                    report = await merge_sub(db, sub_id)
                except Exception as exc:  # noqa: BLE001 —— 一张失败不影响其余，报告原因
                    await savepoint.rollback()
                    failures.append(f"{name} {sub_id}：{type(exc).__name__} {exc}"[:300])
                    continue
                await savepoint.commit()
                if report is not None:
                    reports.append((name, report))
        backup = [row for _name, r in reports for row in r.backup]
        if args.apply:
            path = BACKEND / "backups" / f"sub_wp_merge_{datetime.now():%Y%m%d_%H%M%S}.jsonl"
            path.parent.mkdir(exist_ok=True)
            path.write_text("\n".join(json.dumps(r, ensure_ascii=False, default=str) for r in backup) + "\n",
                            encoding="utf-8")
            await db.commit()
            print(f"已提交；备份 {len(backup)} 行 → {path}")
        else:
            await db.rollback()
            print(f"演练：已回滚（加 --apply 才写入；备份将有 {len(backup)} 行）")

    for name, r in reports:
        head = f"{name} {r.sub_code} → {r.host_code}"
        if r.skipped:
            print(f"{head}：跳过，{r.skipped}")
            continue
        items = "、".join(f"{i['item_id']}（{ACTION_LABELS[i['action']]}"
                         + (f"，批次 {len(i['batches'])} 个" if i.get("batches") else "")
                         + (f"，{i['manual_rows_not_merged']} 行手工行未并入" if i.get("manual_rows_not_merged") else "")
                         + "）" for i in r.items)
        extra = []
        if r.moved_rows:
            extra.append("抽凭行改挂主底稿 " + "、".join(f"{t} {n}" for t, n in r.moved_rows.items()))
        if r.kept_rows:
            extra.append("与主底稿已有登记冲突、留在子底稿 " + "、".join(f"{t} {n}" for t, n in r.kept_rows.items()))
        if r.provenance_deleted:
            extra.append(f"值来源删除 {r.provenance_deleted} 行")
        if r.online_versions:
            extra.append(f"在线编辑内容 {r.online_versions} 个版本保留在子底稿")
        print(f"{head}：{items or '无条目'}" + (f"；{'；'.join(extra)}" if extra else ""))
    for line in failures:
        print(f"失败：{line}")
    print(f"共处理 {len(reports)} 张子底稿，失败 {len(failures)} 张")
    if args.json:
        Path(args.json).write_text(json.dumps(
            {"reports": [{"project": n, **{k: v for k, v in asdict(r).items() if k != "backup"}} for n, r in reports],
             "failures": failures}, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="子编码底稿数据归一到科目主底稿")
    parser.add_argument("--project", help="只处理一个项目（UUID）")
    parser.add_argument("--json", help="结果另写成 JSON 文件")
    parser.add_argument("--apply", action="store_true", help="提交写入（默认演练后回滚）")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())

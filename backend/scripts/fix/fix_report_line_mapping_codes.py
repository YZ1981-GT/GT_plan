"""按行名修正报表行映射里对不上的行编码（D5~D7 实测 2026-12-11）。

``ai_suggest_mappings`` 过去直接用 ``account_to_report_line_seed.json`` 的行编码，而它按
``report_config_seed.json`` 版式生成，与运行时 ``report_config`` 不是一套版式 ⇒ 真实项目
已确认的映射约六成「行名对、编码指到别的行」（1122 应收账款 → BS-008 预付款项），
报表穿透、过期标记、调整影响预览都按编码查，于是查到别的科目。

规则（与 ``report_line_code_resolver`` 同口径）：
- 只改 ``ai_suggested`` / ``reference_copied``；``manual`` 是用户自己选的行，只报告不改；
- 编码所指行的名称与存的行名一致 ⇒ 不动；
- 否则按存的行名在项目有效配置里解析，解析到 ⇒ 改编码（行名取报表里的写法）；
  解析不到 ⇒ 不动，列入报告。

用法（仓库根）::

    .venv\\Scripts\\python.exe backend/scripts/fix/fix_report_line_mapping_codes.py            # 预览
    .venv\\Scripts\\python.exe backend/scripts/fix/fix_report_line_mapping_codes.py --apply    # 写入
    .venv\\Scripts\\python.exe backend/scripts/fix/fix_report_line_mapping_codes.py --restore <备份>

``--apply`` 先把要改的行原样写进 ``backend/backups/report_line_mapping_codes_<时间>.json``。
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

FIXABLE = ("ai_suggested", "reference_copied")


def _compact(s) -> str:
    return "".join(str(s or "").split())


async def plan(db) -> tuple[list[dict], list[dict]]:
    """返回 (要改的行, 只报告的行)。"""
    import sqlalchemy as sa

    from app.services.four_table.report_config_account_names import normalize_name
    from app.services.report_line_code_resolver import load_project_line_indexes
    from app.services.report_line_mapping_service import _derive_applicable_standard

    projects = (await db.execute(sa.text(
        "SELECT id, name, template_type, report_scope FROM projects "
        "WHERE NOT coalesce(is_deleted, false)"))).mappings().all()
    changes: list[dict] = []
    report: list[dict] = []
    for p in projects:
        std = _derive_applicable_standard(p["template_type"], p["report_scope"])
        indexes = await load_project_line_indexes(db, p["id"], std)
        rows = (await db.execute(sa.text(
            "SELECT id, standard_account_code, report_type::text AS report_type, report_line_code, "
            "report_line_name, mapping_type::text AS mapping_type, is_confirmed "
            "FROM report_line_mapping WHERE project_id = :pid AND NOT is_deleted"),
            {"pid": p["id"]})).mappings().all()
        for m in rows:
            idx = indexes.get(m["report_type"])
            if idx is None:
                continue
            current = idx.names.get(m["report_line_code"])
            if current is not None and normalize_name(current) == normalize_name(m["report_line_name"]):
                continue
            resolved = idx.resolve(m["report_line_name"])
            item = {"project": p["name"], "project_id": str(p["id"]), **{k: (str(v) if k == "id" else v) for k, v in m.items()},
                    "current_row_name": current,
                    "resolved": list(resolved) if resolved else None}
            # manual 是用户自己选的行：只在编码已不存在（如旧格式 BS009）时按行名补正
            fixable = m["mapping_type"] in FIXABLE or current is None
            if fixable and resolved and resolved[0] != m["report_line_code"]:
                changes.append({**item, "action": "recode"})
            elif m["mapping_type"] in FIXABLE and resolved is None:
                # 项目报表没有这一行（应收利息 / 油气资产）⇒ 指向别的行的映射作废（宁缺勿造）
                changes.append({**item, "action": "delete"})
            else:
                report.append(item)
    return changes, report


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true", help="写入（默认只预览）")
    ap.add_argument("--restore", help="按备份文件把编码 / 行名改回去")
    args = ap.parse_args()

    import sqlalchemy as sa

    from app.core.database import async_session, engine

    try:
        async with async_session() as db:
            if args.restore:
                saved = json.loads(Path(args.restore).read_text(encoding="utf-8"))
                for it in saved:
                    await db.execute(sa.text(
                        "UPDATE report_line_mapping SET report_line_code = :c, report_line_name = :n, "
                        "is_deleted = false WHERE id = CAST(:id AS uuid)"),
                        {"c": it["report_line_code"], "n": it["report_line_name"], "id": it["id"]})
                await db.commit()
                print(f"已按备份还原 {len(saved)} 行")
                return 0
            changes, report = await plan(db)
            by_project: dict[str, int] = {}
            for c in changes:
                by_project[c["project"]] = by_project.get(c["project"], 0) + 1
            print(f"要改 {len(changes)} 行：{by_project}")
            for c in [c for c in changes if c["action"] == "delete"] + changes[:15]:
                target = c["resolved"][0] if c["resolved"] else "作废"
                print(f"  {c['project']} [{c['mapping_type']}] {c['standard_account_code']} {c['report_line_name']}: "
                      f"{c['report_line_code']}（现为「{c['current_row_name']}」）→ {target}")
            print(f"只报告不改 {len(report)} 行：")
            for r in report:
                print(f"  {r['project']} [{r['mapping_type']}] {r['standard_account_code']} "
                      f"{r['report_line_name']} @ {r['report_line_code']}（现为「{r['current_row_name']}」）"
                      f" 解析={r['resolved']}")
            if not args.apply or not changes:
                return 0
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            backup = BACKEND / "backups" / f"report_line_mapping_codes_{stamp}.json"
            backup.parent.mkdir(parents=True, exist_ok=True)
            backup.write_text(json.dumps(changes, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
            for c in changes:
                if c["action"] == "delete":
                    await db.execute(sa.text(
                        "UPDATE report_line_mapping SET is_deleted = true, updated_at = now() "
                        "WHERE id = CAST(:id AS uuid)"), {"id": c["id"]})
                    continue
                await db.execute(sa.text(
                    "UPDATE report_line_mapping SET report_line_code = :c, report_line_name = :n, "
                    "updated_at = now() WHERE id = CAST(:id AS uuid)"),
                    {"c": c["resolved"][0], "n": c["resolved"][1], "id": c["id"]})
            await db.commit()
            print(f"已改 {len(changes)} 行，备份 {backup}")
            return 0
    finally:
        await engine.dispose()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

"""清掉被「生成 / 重新生成」塞进已同步章节投影（``sub_table_data``）的模板骨架表。

spec disclosure-dynamic-rows-from-workpaper R1.3。``disclosure_engine._append_missing_template_tables`` 原先把模板里有、
底稿没产出的表，以表对象包装（``{"headers", "rows", "columns"}``，行带 ``values`` 列表与 ``_cell_meta``）写进
``sub_table_data``，模板骨架行和 binding 取数值因此混进附注显示。已修为只补 ``_tables``；本工具清理存量。

识别口径（两条都要满足才删）：
* 章节 ``table_data._source`` 是 workpaper / workpaper_html；
* ``sub_table_data[表名]`` 是 dict 包装且含 ``rows``，或其行（任一）带 ``values`` 列表 —— builder 写的行是平铺字段，
  不会有 ``values`` 列表。

只删 ``sub_table_data`` 与 ``_sub_table_columns`` 里的这一条，不动 ``_tables``（模板结构元数据仍在）。

用法::

    python backend/scripts/fix/fix_note_injected_template_subtables.py                    # 全库预览
    python backend/scripts/fix/fix_note_injected_template_subtables.py --project <id>     # 单项目预览
    python backend/scripts/fix/fix_note_injected_template_subtables.py --project <id> --apply

``--apply`` 必须指定 ``--project``；执行前把被改章节原样备份到 ``backend/backups/``。
"""
from __future__ import annotations

import argparse
import asyncio
import copy
import datetime as _dt
import json
import sys
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[2]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

WORKPAPER_SOURCES = ("workpaper", "workpaper_html")


def _is_template_rows(rows: Any) -> bool:
    return isinstance(rows, list) and any(
        isinstance(r, dict) and isinstance(r.get("values"), list) for r in rows
    )


def _rows_of(value: Any) -> list:
    if isinstance(value, dict):
        value = value.get("rows")
    return value if isinstance(value, list) else []


def has_manual_cells(value: Any) -> bool:
    """注入表里有人工填写 / 锁定且有值的格（附注编辑器回写过）⇒ 不自动删，留给人工判断。

    模板骨架把没有 binding 的格默认标 ``manual``、值为空（真库实测 58 张全是这种）——那不是人填的，不算。
    """
    for row in _rows_of(value):
        if not isinstance(row, dict):
            continue
        modes = row.get("_cell_modes") if isinstance(row.get("_cell_modes"), dict) else {}
        values = row.get("values") if isinstance(row.get("values"), list) else []
        for col, mode in modes.items():
            if mode not in ("manual", "locked"):
                continue
            try:
                cell = values[int(col)]
            except (ValueError, IndexError, TypeError):
                cell = row.get(col)
            if cell not in (None, ""):
                return True
        meta = row.get("_cell_meta") if isinstance(row.get("_cell_meta"), dict) else {}
        if any(isinstance(m, dict) and m.get("manual_value") not in (None, "") for m in meta.values()):
            return True
    return False


def injected_keys(table_data: Any, *, include_manual: bool = False) -> list[str]:
    """``sub_table_data`` 里被注入的模板骨架表名（纯函数）；默认不含有人工格的表。"""
    if not isinstance(table_data, dict) or table_data.get("_source") not in WORKPAPER_SOURCES:
        return []
    sub = table_data.get("sub_table_data")
    if not isinstance(sub, dict):
        return []
    out = []
    for key, value in sub.items():
        if not isinstance(key, str) or key.startswith("_"):
            continue
        if not ((isinstance(value, dict) and "rows" in value) or _is_template_rows(value)):
            continue
        if not include_manual and has_manual_cells(value):
            continue
        out.append(key)
    return out


def strip_injected(table_data: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """返回 (清理后的副本, 删掉的表名)。"""
    keys = injected_keys(table_data)
    if not keys:
        return table_data, []
    td = copy.deepcopy(table_data)
    for key in keys:
        td["sub_table_data"].pop(key, None)
        cols = td.get("_sub_table_columns")
        if isinstance(cols, dict):
            cols.pop(key, None)
    return td, keys


async def _main(project: str | None, apply: bool) -> int:
    import logging

    logging.disable(logging.CRITICAL)
    from sqlalchemy import text

    from app.core.database import async_engine

    sql = ("select d.id, d.project_id, p.name, d.year, d.note_section, d.table_data from disclosure_notes d "
           "join projects p on p.id = d.project_id where d.is_deleted = false")
    params: dict[str, Any] = {}
    if project:
        sql += " and d.project_id = :p"
        params["p"] = project
    async with async_engine.connect() as conn:
        rows = (await conn.execute(text(sql), params)).all()
    hits = []
    manual_kept = 0
    for nid, pid, name, year, sec, td in rows:
        new_td, keys = strip_injected(td) if isinstance(td, dict) else (td, [])
        if keys:
            hits.append((nid, pid, name, year, sec, td, new_td, keys))
        if isinstance(td, dict):
            extra = set(injected_keys(td, include_manual=True)) - set(keys)
            if extra:
                manual_kept += len(extra)
                print(f"[保留·有人工格] {name} {sec}: {sorted(extra)}")
    by_project: dict[str, int] = {}
    for _nid, _pid, name, _y, sec, _td, _new, keys in hits:
        by_project[name] = by_project.get(name, 0) + 1
        print(f"{name} {sec}: {keys}")
    print(f"共 {len(hits)} 个章节、{sum(len(h[7]) for h in hits)} 张注入表；项目 {len(by_project)} 个；"
          f"有人工格保留 {manual_kept} 张")
    for name, n in sorted(by_project.items()):
        print(f"  {name}: {n} 个章节")
    if not apply or not hits:
        return 0
    backup = BACKEND / "backups" / f"note_injected_template_subtables_{_dt.datetime.now():%Y%m%d_%H%M%S}.json"
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_text(json.dumps([{"id": str(h[0]), "note_section": h[4], "table_data": h[5]} for h in hits],
                                 ensure_ascii=False, default=str), encoding="utf-8")
    async with async_engine.begin() as conn:
        for nid, *_rest, new_td, _keys in hits:
            await conn.execute(
                text("update disclosure_notes set table_data = cast(:td as jsonb), updated_at = now() where id = :id"),
                {"td": json.dumps(new_td, ensure_ascii=False), "id": nid},
            )
    print(f"已清理；备份 {backup}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--project")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    if args.apply and not args.project:
        ap.error("--apply 必须指定 --project")
    return asyncio.run(_main(args.project, args.apply))


if __name__ == "__main__":
    raise SystemExit(main())

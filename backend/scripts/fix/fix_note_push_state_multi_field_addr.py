"""清理多列附注推送规则的旧推送状态（地址不带字段）。

同一期间写多列的附注规则（D1 / D6 账面余额 / 坏账准备 / 账面价值、各子表变动表）原先每格共用一个地址，推送状态
互相覆盖、同步后无法还原是哪一列（spec d5-d6-d7-formula-hub-linkage §11）。现在逐列一个地址（``…/合计.end#end_provision``），
旧地址的状态只剩最后一列的值，留着会被附注编辑器 / 数据链路当成推送写定格误判 ⇒ 删除；下一次推送按新地址重写。

用法（仓库根）::

    .venv\\Scripts\\python.exe backend/scripts/fix/fix_note_push_state_multi_field_addr.py            # 预览
    .venv\\Scripts\\python.exe backend/scripts/fix/fix_note_push_state_multi_field_addr.py --apply    # 删除（先留底）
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


def multi_field_rules() -> set[str]:
    from app.services.formula_push.note_writer import NOTE_FIELDS
    from app.services.formula_push.rules import load_rules

    out = set()
    for rule in load_rules():
        if rule.target.domain != "note":
            continue
        periods = [NOTE_FIELDS.get(f, ("", ""))[1] for f in rule.target.fields]
        if any(periods.count(p) > 1 for p in ("end", "prior")):
            out.add(rule.rule_id)
    return out


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    import sqlalchemy as sa

    from app.core.database import async_session, engine

    rules = sorted(multi_field_rules())
    try:
        async with async_session() as db:
            rows = (await db.execute(sa.text(
                "SELECT id::text, project_id::text, year, addr_id, rule_id, state, last_pushed_value, "
                "last_formula_value, note_section, updated_at::text FROM formula_push_state "
                "WHERE domain = 'note' AND rule_id = ANY(:r) AND position('#' in addr_id) = 0"), {"r": rules})).mappings().all()
            print(f"多列附注规则 {len(rules)} 条；旧地址推送状态 {len(rows)} 行")
            for r in rows[:10]:
                print(f"  {r['rule_id']} {r['addr_id']} = {r['last_pushed_value']}")
            if not args.apply or not rows:
                return 0
            backup = BACKEND / "backups" / f"note_push_state_multi_field_{datetime.now():%Y%m%d_%H%M%S}.json"
            backup.parent.mkdir(parents=True, exist_ok=True)
            backup.write_text(json.dumps([dict(r) for r in rows], ensure_ascii=False, indent=1, default=str),
                              encoding="utf-8")
            await db.execute(sa.text("DELETE FROM formula_push_state WHERE id = ANY(CAST(:ids AS uuid[]))"),
                             {"ids": [r["id"] for r in rows]})
            await db.commit()
            print(f"已删除 {len(rows)} 行，留底 {backup}")
            return 0
    finally:
        await engine.dispose()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

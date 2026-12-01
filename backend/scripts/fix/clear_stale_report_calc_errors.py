"""清理报表行上**不可能由现行公式定义产生**的陈旧 `calc_error` 残留。

spec formula-explainability-and-operability-closure R8。

背景：`financial_report.calc_error` 上有一类残留 ——
``公式来源加载失败：TB：列名「发生额」未注册``。它来自早期某版公式把 TB 取数的列名写成了裸
``'发生额'``（合法写法是 ``'本期发生额'`` / ``'上期发生额'`` 这类带期间前缀的）。公式早已改对，
但**报表行上的错误文本留在了库里**，而这些行 ``generated_at`` 为空、从未成功生成过，
于是界面上长期显示一个按现行定义根本复现不了的失败原因，并把 `calc_error` 的计数抬高
（口径一失真，就没人再把它当信号看）。

本脚本只清 `calc_error` 这一个字段，**不动金额、不动 `is_stale`、不删行** ——
这些行确实仍需重新生成，要去掉的只是误导性的失败文本。

安全设计（都会在 dry-run 里打印）：
1. **先核验前提**：现行有效定义（全局 `report_config.formula` + 治理层
   `formula_setting.definition`）里不得存在裸 ``'发生额'`` 写法。查到一条就中止 ——
   那说明这个错误**还会再产生**，属于要修公式而不是清残留。
2. **项目白名单按 UUID 精确匹配**，不用 ``name LIKE '%测试%'`` 这类启发式（真实项目也可能
   取名带「测试」）。命中白名单之外的项目即中止并逐个列出。
3. **只认完全相等的错误文本**，不做模糊匹配；并要求目标行 ``generated_at IS NULL``
   （从未成功生成）—— 对成功生成过又带这条错误的行一律不动、单独报出来等人看。
4. `--apply` 前把被改行整行 ``row_to_json`` 存到 ``backend/backups/``，同时生成**回退 SQL**。

用法：
  python backend/scripts/fix/clear_stale_report_calc_errors.py              # 只预演（默认）
  python backend/scripts/fix/clear_stale_report_calc_errors.py --apply --confirm
  python backend/scripts/fix/clear_stale_report_calc_errors.py --check      # 残留为 0 则 exit 0
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import sqlalchemy as sa  # noqa: E402

BACKUP_DIR = ROOT / "backups"

#: 要清理的错误文本（完全相等，不做模糊匹配）
STALE_ERROR = "公式来源加载失败：TB：列名「发生额」未注册"

#: 允许触及的项目（UUID 精确匹配）。2026-12-01 现算：7 个项目 × 8 行 = 56 行，
#: 全在 `cash_flow_supplement`、同一组 8 个行次（CFSS-003/004/005/007/009/011/012/013）。
#: 🔴 requirements R8.3 只列了 2 个项目，那是按**过期快照**写的（见 tasks.md 勘误 E21）。
#: 名字留作可读性与核对用；判定只看 UUID。
ALLOWED_PROJECTS: dict[str, str] = {
    "9d350629-7ab5-4c10-96ba-5801a5db1943": "某测试集团有限公司北京分公司_2098",
    "52b181b4-13c3-4c9c-b556-e85ab26a2b9e": "甲测试有限公司上海分公司_2098",
    "277fb5ef-1c77-4054-ad2a-f990b51876ed": "乙测试有限公司_2098",
    "b55fc976-99ff-4d58-ba8e-2f6bdb271895": "甲测试有限公司_2098",
    "2cc9e44e-7d88-4d2f-951e-b571dd433dfa": "【测试】安徽链路复刻有限公司_2025（已软删）",
    "eed90a05-b633-4448-a8e1-1290afba8541": "【测试】安徽链路复刻有限公司_2025（已软删）",
    "cff0e968-2919-4b34-94c9-9b5298381a79": "【测试】安徽链路复刻有限公司_2025（已软删）",
}

#: 裸列名 `'发生额'`（含两侧单引号）。合法写法是 `'本期发生额'` / `'上期发生额'` 这类带期间前缀的，
#: 它们**不含**这个子串 —— 撇号紧邻的是「本」而不是「发」⇒ 天然排除，不需要额外的排除条件。
#:
#: 🔴 首版写成 ``裸写法命中 AND NOT 合法写法命中``，被自己的用例抓出漏判：那个判据是**按整串**
#: 算的，于是「同一条公式里既有裸写法又有合法写法」时，合法写法会把裸写法**掩盖**掉。
#: 去掉排除项后真库命中仍是 0，而正反对照（裸命中 / 四种带前缀都不命中）都成立 ——
#: 既更准也不再有掩盖问题。对照见
#: `backend/tests/formula_hub/test_clear_stale_report_calc_errors.py`。
BARE_COLUMN = "'发生额'"

_PREMISE_SQL = """
SELECT 'report_config' AS src, id::text AS id, row_code, formula AS definition
FROM report_config
WHERE formula LIKE :pat
UNION ALL
SELECT 'formula_setting', id::text, slot_key, definition::text
FROM formula_setting
WHERE NOT is_deleted AND definition::text LIKE :pat
"""

_TARGET_SQL = """
SELECT fr.id::text AS id, fr.project_id::text AS project_id, p.name AS project_name,
       p.is_deleted, fr.year, fr.report_type::text AS report_type, fr.row_code,
       fr.generated_at, fr.is_stale
FROM financial_report fr
JOIN projects p ON p.id = fr.project_id
WHERE fr.calc_error = :err
ORDER BY p.name, fr.year, fr.row_code
"""


async def _load(db):
    offenders = (await db.execute(sa.text(_PREMISE_SQL),
                                  {"pat": f"%{BARE_COLUMN}%"})).mappings().all()
    rows = (await db.execute(sa.text(_TARGET_SQL), {"err": STALE_ERROR})).mappings().all()
    return offenders, rows


def _report(offenders, rows) -> tuple[list[dict], list[dict], list[str]]:
    """打印现状，返回 (可清理行, 需人工看的行, 白名单外项目)。"""
    print(f"目标错误文本：{STALE_ERROR}")
    print(f"命中行 {len(rows)} 条，涉及项目 {len({r['project_id'] for r in rows})} 个")

    if offenders:
        print(f"\n[前提不成立] 现行定义里仍有 {len(offenders)} 处裸 {BARE_COLUMN} 写法：")
        for o in offenders[:20]:
            print(f"  {o['src']} {o['id']} {o['row_code']}: {str(o['definition'])[:110]}")
        print("  ⇒ 这个错误还会再产生，要修公式而不是清残留。已中止。")
        return [], [], []

    outsiders = sorted({r["project_id"] for r in rows} - set(ALLOWED_PROJECTS))
    if outsiders:
        print(f"\n[白名单外] {len(outsiders)} 个项目不在允许清理的清单里：")
        for pid in outsiders:
            hit = next(r for r in rows if r["project_id"] == pid)
            print(f"  {pid}  {hit['project_name']}  {sum(1 for r in rows if r['project_id'] == pid)} 行")
        print("  ⇒ 已中止。确认这些项目确实该清后，把 UUID 加进 ALLOWED_PROJECTS。")
        return [], [], outsiders

    # generated_at 非空 = 曾经成功生成过还带着这条错误：形态与「从未生成的残留」不同，不自动动
    clearable = [dict(r) for r in rows if r["generated_at"] is None]
    manual = [dict(r) for r in rows if r["generated_at"] is not None]
    by_project: dict[str, int] = {}
    for r in clearable:
        key = f"{r['project_name']}{'（已软删）' if r['is_deleted'] else ''}"
        by_project[key] = by_project.get(key, 0) + 1
    print("\n可清理（generated_at 为空 = 从未成功生成）：")
    for name, n in sorted(by_project.items()):
        print(f"  {n:>3} 行  {name}")
    print(f"  合计 {len(clearable)} 行；行次 "
          f"{sorted({r['row_code'] for r in clearable})}")
    if manual:
        print(f"\n[需人工确认] {len(manual)} 行 generated_at 非空（曾成功生成过却带这条错误），不自动清：")
        for r in manual[:20]:
            print(f"  {r['project_name']} {r['year']} {r['row_code']} generated_at={r['generated_at']}")
    return clearable, manual, []


async def _apply(db, clearable: list[dict]) -> Path:
    ids = [r["id"] for r in clearable]
    full = (await db.execute(sa.text(
        "SELECT row_to_json(fr) AS j FROM financial_report fr WHERE fr.id = ANY(:ids::uuid[])"),
        {"ids": ids})).scalars().all()
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    backup = BACKUP_DIR / f"report_calc_error_residue_{stamp}.json"
    backup.write_text(json.dumps(
        {"error_text": STALE_ERROR, "taken_at": stamp, "rows": full}, ensure_ascii=False, indent=2),
        encoding="utf-8")

    rollback = BACKUP_DIR / f"report_calc_error_residue_{stamp}_rollback.sql"
    quoted = ",\n  ".join(f"'{i}'::uuid" for i in ids)
    rollback.write_text(
        "-- 回退：把 calc_error 写回原值（只影响本次清理的行）\n"
        f"UPDATE financial_report SET calc_error = {_sql_literal(STALE_ERROR)}\n"
        f"WHERE id IN (\n  {quoted}\n);\n", encoding="utf-8")

    result = await db.execute(sa.text(
        "UPDATE financial_report SET calc_error = NULL "
        "WHERE id = ANY(:ids::uuid[]) AND calc_error = :err"),
        {"ids": ids, "err": STALE_ERROR})
    await db.commit()
    print(f"\n已清理 {result.rowcount} 行（请求 {len(ids)} 行）")
    print(f"备份：{backup}")
    print(f"回退 SQL：{rollback}")
    return backup


def _sql_literal(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


async def _run(apply: bool, confirm: bool, check: bool) -> int:
    from app.core.database import async_session

    async with async_session() as db:
        offenders, rows = await _load(db)
        if check:
            # --check：残留应已清零（前提不成立时也算失败）
            residue = [r for r in rows if r["generated_at"] is None]
            print(f"残留 {len(residue)} 行；现行定义违规 {len(offenders)} 处")
            return 0 if not residue and not offenders else 2
        clearable, _manual, outsiders = _report(offenders, rows)
        if offenders or outsiders:
            return 2
        if not clearable:
            print("\n没有可清理的残留。")
            return 0
        if not apply:
            print("\n[DRY RUN] 没有改任何数据。确认后加 --apply --confirm 执行。")
            return 0
        if not confirm:
            print("\n--apply 必须同时带 --confirm（防止误触）。")
            return 2
        await _apply(db, clearable)
        return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="清理报表行上陈旧的 calc_error 残留（默认只预演）")
    ap.add_argument("--apply", action="store_true", help="真正写库（须同时带 --confirm）")
    ap.add_argument("--confirm", action="store_true", help="与 --apply 配对使用")
    ap.add_argument("--check", action="store_true", help="只检查残留是否已清零（CI 用，残留非 0 返回 2）")
    args = ap.parse_args()
    return asyncio.run(_run(args.apply, args.confirm, args.check))


if __name__ == "__main__":
    sys.exit(main())

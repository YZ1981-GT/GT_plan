"""利润表归属行 8 行的真库状态守卫（spec formula-hub-integrity-closure 任务 19；需求 6.6；ADR-FHIC-23；决策项 X2）。
判据：国企两套、上市两套的「归属于母公司 / 少数股东的综合收益总额」每行要么已是目标定义（需求 6.1；按行名解析组成行），
要么逐字等于升级工具登记的已知坏式（``KNOWN_BAD``，待升级）；出现第三种定义（含缺行）即红。
2026-12-11 报表版式归一（spec formula-hub-data-chain-closure §12）后库内编码以库为准：同名重复行改为版式别名行
（``formula_source=layout_alias``，值 = ROW(留下的行)），本守卫按行名定位时排除别名行，合计行 / 组成行一律取库内
留下的那一行的编码（不再要求与快照库的 IS-074 / IS-075、IS-051 / IS-052 同号）。
待升级清单写进 junit property ``pending_upgrade``。行与行名用本文件自己的 SQL 读，归类判定在本文件另写。
自检 :func:`test_injected_third_definition_is_caught`：回滚事务内把国企合并少数股东综合收益总额改成第三种定义 ⇒ 问题清单恰好多这一条。
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import text

from scripts.fix.republish_report_seed_rows import ATTRIBUTION, KNOWN_BAD, STANDARDS
from tests.formula_hub._report_definition_rows import require_snapshot

pytestmark = pytest.mark.pg_only
_ROWS_SQL = text(
    "SELECT applicable_standard, row_code, row_name, formula FROM report_config WHERE is_deleted = false "
    "AND report_type = 'income_statement' AND applicable_standard = ANY(:stds) "
    "AND coalesce(formula_source, '') <> 'layout_alias'")


async def _state(db) -> tuple[dict[tuple[str, str], dict], list[str]]:
    """{(准则, 快照行次): {code, name, target, formula, known_bad}}，以及定位问题。"""
    rows = (await db.execute(_ROWS_SQL, {"stds": list(STANDARDS)})).all()
    by_name: dict[tuple[str, str], list[tuple[str, str | None]]] = {}
    for std, code, name, formula in rows:
        by_name.setdefault((std, name or ""), []).append((code, formula))
    problems: list[str] = []

    def locate(std: str, name: str) -> tuple[str, str | None] | None:
        hits = by_name.get((std, name), [])
        if len(hits) == 1:
            return hits[0]
        problems.append(f"{std} 利润表找不到行名「{name}」" if not hits
                        else f"{std} 利润表行名「{name}」不唯一（{'、'.join(sorted(h[0] for h in hits))}）")
        return None

    out: dict[tuple[str, str], dict] = {}
    for std, totals in ATTRIBUTION.items():
        for snap_code, name, parts in totals:
            hit = locate(std, name)
            part_hits = [locate(std, p) for p in parts] if parts else []
            if hit is None or None in part_hits:
                continue
            target = "+".join(f"ROW('{h[0]}')" for h in part_hits) or None
            out[(std, snap_code)] = {"code": hit[0], "name": name, "target": target, "formula": hit[1],
                                     "known_bad": KNOWN_BAD[(std, snap_code)]}
    return out, problems


def verdicts(state: dict[tuple[str, str], dict], locate_problems: list[str]) -> tuple[list[str], list[dict]]:
    """（问题清单, 待升级清单）。已是目标 = 去首尾空白后等于目标（目标无公式时，无公式或空白都算）。"""
    problems = list(locate_problems)
    pending: list[dict] = []
    for key in sorted(state):
        s = state[key]
        if s["formula"] == s["known_bad"]:
            pending.append({"standard": key[0], "row_code": s["code"], "row_name": s["name"], "old": s["formula"],
                            "target": s["target"]})
        elif (s["formula"] or "").strip() != (s["target"] or ""):
            problems.append(f"{key[0]} {s['code']}「{s['name']}」第三种定义 {s['formula']!r}：既不是目标 "
                            f"{s['target']!r}，也不是已知坏式 {s['known_bad']!r}")
    return problems, pending


async def test_attribution_rows_are_target_or_known_bad(pg_tx, request):
    state, locate_problems = await _state(pg_tx)
    problems, pending = verdicts(state, locate_problems)
    request.node.user_properties.extend([("pending_count", str(len(pending))),
                                         ("pending_upgrade", json.dumps(pending, ensure_ascii=False))])
    assert len(state) == 8 and problems == [], problems


async def test_injected_third_definition_is_caught(pg_tx):
    await require_snapshot(pg_tx, "归属行状态守卫的自检（回滚事务内改写一行）")
    state, locate_problems = await _state(pg_tx)
    before, _ = verdicts(state, locate_problems)
    s = state[("soe_consolidated", "IS-075")]
    third = "ROW('IS-049')"
    changed = await pg_tx.execute(text(
        "UPDATE report_config SET formula = :f WHERE is_deleted = false AND report_type = 'income_statement' "
        "AND applicable_standard = 'soe_consolidated' AND row_code = :c"), {"f": third, "c": s["code"]})
    assert changed.rowcount == 1
    after, _ = verdicts(*await _state(pg_tx))
    expected = (f"soe_consolidated {s['code']}「*归属于少数股东的综合收益总额」第三种定义 {third!r}：既不是目标 "
                f"{s['target']!r}，也不是已知坏式 \"SUM_ROW('IS-001','IS-074')\"")
    assert ([p for p in after if p not in before], len(after)) == ([expected], len(before) + 1), after

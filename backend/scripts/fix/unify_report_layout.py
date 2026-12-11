"""报表版式归一：库内 report_config 按致同国企 / 上市两版各一套（规则：backend/data/report_layout_conversion.json）。

    python backend/scripts/fix/unify_report_layout.py                 # 只预览，写 --out 报告
    python backend/scripts/fix/unify_report_layout.py --apply         # 留底后执行（同一事务）
    python backend/scripts/fix/unify_report_layout.py --restore FILE  # 按留底文件回退

执行内容（全局层四个准则 × 六张表）：
1. 对上致同版的库内行：改行次 / 行名 / 缩进 / 合计标记 / 上级行（结构字段，直接改）；
2. 致同版有、库内没有的行：新建（编码取同族另一准则同位置的编码，否则取两准则最大编码 + 1）；
3. 库内同名重复行：改为别名行（公式 ROW(留下的行)、formula_source=layout_alias、行次 900+），读编码的地方照旧取到同一个数；
4. 合计行公式按规则重建；其余公式里指向别名行的 ROW() 改指留下的行；公式经 formula_settings.publish_global 发布（版本、项目层、过期标记走同步内核）；
5. 项目层行：别名编码上的行移到留下的行（已有则软删）；公式里的 ROW() 同样改指；
6. report_line_mapping：别名编码改为留下的行（同项目同科目重复的软删）。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import uuid
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND))

ADMIN_ID = uuid.UUID("b6f8e8d0-8b64-47ab-bbc3-bfaed2b51e98")
STANDARDS = ("soe_consolidated", "soe_standalone", "listed_consolidated", "listed_standalone")
PREFIX_TYPE = {"BS": "balance_sheet", "IS": "income_statement", "CFS": "cash_flow_statement",
               "EQ": "equity_statement", "CFSS": "cash_flow_supplement", "IMP": "impairment_provision"}
_ROW_REF = re.compile(r"ROW\(\s*'([A-Z]+)-(\d+)'\s*\)")
_CODE = re.compile(r"^([A-Z]+)-(\d+)$")
_COLS = ("id", "applicable_standard", "report_type", "row_code", "row_number", "row_name", "indent_level",
         "is_total_row", "parent_row_code", "is_deleted", "formula", "aje_formula", "rje_formula",
         "formula_category", "formula_description", "formula_source", "formula_version")


def _code_num(code: str) -> int:
    m = _CODE.match(code or "")
    return int(m.group(2)) if m else -1


def _fmt_code(prefix: str, n: int) -> str:
    return f"{prefix}-{n:03d}"


def remap_refs(formula: str | None, aliases_by_type: dict[str, dict[str, str]]) -> str | None:
    """公式里 ROW('别名') → ROW('留下的行')（按编码前缀定报表类型，跨报表引用同样处理）。"""
    if not formula:
        return formula

    def sub(m: re.Match) -> str:
        code = f"{m.group(1)}-{m.group(2)}"
        target = aliases_by_type.get(PREFIX_TYPE.get(m.group(1), ""), {}).get(code)
        return f"ROW('{target}')" if target else m.group(0)

    return _ROW_REF.sub(sub, formula)


async def _load(conn):
    import sqlalchemy as sa
    rows = (await conn.execute(sa.text(
        f"SELECT {', '.join(c if c != 'report_type' else 'report_type::text' for c in _COLS)} FROM report_config"
    ))).mappings().all()
    projects = (await conn.execute(sa.text(
        "SELECT id::text, template_type::text tt, report_scope::text rs, is_deleted FROM projects"))).mappings().all()
    return [SimpleNamespace(**{**r, "id": str(r["id"])}) for r in rows], {p["id"]: p for p in projects}


def build_plans(rows, projects):
    """全部表的计划（纯计算）。返回 {(std, rt): dict}。"""
    from app.services import report_layout_conversion as L

    seeds = L.load_seed_layouts()
    by_table = defaultdict(list)
    for r in rows:
        if not r.applicable_standard.startswith("project:"):
            by_table[(r.applicable_standard, r.report_type)].append(r)
    plans = {}
    sibling_codes: dict[tuple[str, str], dict[tuple, str]] = defaultdict(dict)  # (族, 表) → 对行键 → 编码
    next_num: dict[tuple[str, str], int] = {}
    for std in STANDARDS:  # 合并在前：单体优先沿用合并版同位置的编码
        fam = L.family_of(std)
        for rt in ("balance_sheet", "income_statement", "cash_flow_statement", "equity_statement",
                   "cash_flow_supplement", "impairment_provision"):
            seed_rows = seeds.get((std, rt))
            if not seed_rows:
                continue
            table_all = by_table[(std, rt)]
            live = [r for r in table_all if not r.is_deleted]
            plan = L.plan_table(seed_rows, live, family=fam, report_type=rt)
            if not plan.ok:
                raise SystemExit(f"{std} {rt} 计划不完整：孤行 {[o.row_code for o in plan.orphans]} {plan.collisions}")
            keys = L.layout_keys([r["row_name"] for r in seed_rows])
            used = {r.row_code for r in table_all}
            prefix = _CODE.match(seed_rows[0]["row_code"]).group(1)
            fk = (fam, rt)
            sib_all = [r for s in STANDARDS if L.family_of(s) == fam for r in by_table[(s, rt)]]
            next_num.setdefault(fk, max([_code_num(r.row_code) for r in sib_all] + [0]) + 1)
            layout, new_rows = [], []
            for i, (sr, hit, key) in enumerate(zip(seed_rows, plan.assign, keys)):
                if hit is not None:
                    code = hit.row_code
                else:
                    code = sibling_codes[fk].get(key)
                    if not code or code in used:
                        code = _fmt_code(prefix, next_num[fk])
                        next_num[fk] += 1
                    used.add(code)
                    new_rows.append((i, code))
                sibling_codes[fk].setdefault(key, code)
                layout.append((code, sr["row_name"]))
            from_seed = L.formula_from_seed(rt)
            totals = {} if from_seed else L.build_total_formulas(fam, rt, layout)
            leaf = {} if from_seed else L.leaf_formulas(fam, rt)
            leaf_codes = set()
            for code, name in layout:
                if code not in totals and L.raw_name(name) in leaf:
                    totals[code] = leaf[L.raw_name(name)]
                    leaf_codes.add(code)
            plans[(std, rt)] = {"family": fam, "plan": plan, "layout": layout, "new": dict(new_rows),
                                "totals": totals, "leaf_codes": leaf_codes, "seed_rows": seed_rows,
                                "from_seed": from_seed,
                                "live": {r.row_code: r for r in live}}
    return plans


def _seed_leaf_formula(sr: dict) -> str | None:
    f = (sr.get("formula") or "").strip()
    return f if f and "TB(" in f and "ROW(" not in f and "SUM_ROW(" not in f else None


def _source(code: str, p: dict, default):
    if code in p["leaf_codes"]:
        return "试算表审定数"
    return "报表行次引用" if code in p["totals"] else default


def build_changes(plans, rows, projects):
    """→ (结构改动, 每准则发布改动, 项目层改动, 行映射别名表)。"""
    from app.services.formula_settings.stores import report_slot_key
    from app.services.report_layout_conversion import (ALIAS_ROW_NUMBER_BASE, LAYOUT_ALIAS_SOURCE,
                                                        translate_seed_formula)

    aliases_std: dict[str, dict[str, dict[str, str]]] = defaultdict(dict)  # std → rt → {别名: 留下}
    for (std, rt), p in plans.items():
        aliases_std[std][rt] = dict(p["plan"].aliases)
    structure, publish = [], defaultdict(list)
    for (std, rt), p in plans.items():
        plan, layout, live = p["plan"], p["layout"], p["live"]
        seed_code_to_layout = {sr["row_code"]: layout[i][0] for i, sr in enumerate(p["seed_rows"])}
        layout_codes = [c for c, _ in layout]
        for i, (sr, hit) in enumerate(zip(p["seed_rows"], plan.assign)):
            code = layout[i][0]
            st = {"row_number": sr["row_number"], "row_name": sr["row_name"],
                  "indent_level": sr.get("indent_level") or 0, "is_total_row": bool(sr.get("is_total_row")),
                  "parent_row_code": seed_code_to_layout.get(sr.get("parent_row_code") or "")}
            if hit is not None:
                cur = {k: getattr(hit, k) for k in st}
                if cur != st:
                    structure.append({"id": hit.id, "std": std, "rt": rt, "code": code, "old": cur, "new": st})
                old_f = hit.formula
                if p["from_seed"]:  # 公式与来源以种子为准（利润表：spec income-statement-lower-section-formulas）
                    tgt = (translate_seed_formula(sr.get("formula") or None, p["seed_rows"], layout_codes),
                           sr.get("formula_source") or None)
                    if tgt == (None, None):  # 种子留空的取数行由生成器特殊表填，库里有什么保留什么
                        continue
                    if tgt != ((old_f or "").strip() or None, hit.formula_source or None):
                        publish[std].append({"slot_key": report_slot_key(rt, code), "label": sr["row_name"],
                                             "expected_version": hit.formula_version or 1,
                                             "definition": {"formula": tgt[0], "formula_source": tgt[1],
                                                            "formula_category": sr.get("formula_category")},
                                             "_old": old_f})
                    continue
                new_f = p["totals"].get(code, remap_refs(old_f, aliases_std[std]))
                if (new_f or None) != (old_f or None):
                    publish[std].append({"slot_key": report_slot_key(rt, code), "label": sr["row_name"],
                                         "expected_version": hit.formula_version or 1,
                                         "definition": {"formula": new_f, "formula_category": "auto_calc",
                                                        "formula_source": _source(code, p, hit.formula_source)},
                                         "_old": old_f})
                for col in ("aje_formula", "rje_formula"):
                    nv = remap_refs(getattr(hit, col), aliases_std[std])
                    if nv != getattr(hit, col):
                        publish[std].append({"slot_key": report_slot_key(rt, code), "label": sr["row_name"],
                                             "expected_version": hit.formula_version or 1,
                                             "definition": {col: nv}, "_old": getattr(hit, col)})
            else:
                if p["from_seed"]:
                    f = translate_seed_formula(sr.get("formula") or None, p["seed_rows"], layout_codes)
                    src, cat = sr.get("formula_source"), sr.get("formula_category")
                else:
                    f = p["totals"].get(code) or _seed_leaf_formula(sr)
                    src, cat = (_source(code, p, "试算表审定数"), "auto_calc") if f else (None, None)
                publish[std].append({"slot_key": report_slot_key(rt, code), "label": sr["row_name"],
                                     "structure": st, "definition": {
                                         "formula": f, "formula_category": cat, "formula_source": src},
                                     "_old": None, "_new_row": True})
        for k, (alias, survivor) in enumerate(sorted(plan.aliases.items(), key=lambda x: _code_num(x[0]))):
            r = live[alias]
            st = {"row_number": ALIAS_ROW_NUMBER_BASE + k + 1, "row_name": r.row_name,
                  "indent_level": r.indent_level, "is_total_row": False, "parent_row_code": survivor}
            cur = {kk: getattr(r, kk) for kk in st}
            if cur != st:
                structure.append({"id": r.id, "std": std, "rt": rt, "code": alias, "old": cur, "new": st})
            nf = f"ROW('{survivor}')"
            if r.formula != nf or r.formula_source != LAYOUT_ALIAS_SOURCE:
                publish[std].append({"slot_key": report_slot_key(rt, alias), "label": f"{r.row_name}（别名）",
                                     "expected_version": r.formula_version or 1,
                                     "definition": {"formula": nf, "formula_category": "auto_calc",
                                                    "formula_source": LAYOUT_ALIAS_SOURCE,
                                                    "aje_formula": None, "rje_formula": None},
                                     "_old": r.formula})
        for r in plan.dropped:
            publish[std].append({"slot_key": report_slot_key(rt, r.row_code), "label": r.row_name,
                                 "expected_version": r.formula_version or 1, "definition": None, "_old": r.formula,
                                 "_drop": True})
    # 同一公式位的多条改动合并（公式 + 调整列）
    merged = {}
    for std, chs in publish.items():
        by = {}
        for ch in chs:
            cur = by.get(ch["slot_key"])
            if cur is None:
                by[ch["slot_key"]] = ch
            elif ch["definition"] is not None and cur["definition"] is not None:
                cur["definition"].update(ch["definition"])
        merged[std] = list(by.values())
    # 项目层
    proj_changes = []
    for r in rows:
        if not r.applicable_standard.startswith("project:") or r.is_deleted:
            continue
        pid = r.applicable_standard.split(":", 1)[1]
        pr = projects.get(pid)
        if not pr:
            continue
        std = f"{pr['tt'] or 'soe'}_{pr['rs'] or 'standalone'}"
        if std not in aliases_std:
            continue
        amap = aliases_std[std].get(r.report_type, {})
        target = amap.get(r.row_code)
        upd = {}
        for col in ("formula", "aje_formula", "rje_formula"):
            nv = remap_refs(getattr(r, col), aliases_std[std])
            if nv != getattr(r, col):
                upd[col] = nv
        if target:
            clash = any(o.applicable_standard == r.applicable_standard and o.report_type == r.report_type
                        and o.row_code == target and not o.is_deleted for o in rows)
            if clash:
                proj_changes.append({"id": r.id, "pid": pid, "code": r.row_code, "action": "delete"})
                continue
            upd["row_code"] = target
        if upd:
            proj_changes.append({"id": r.id, "pid": pid, "code": r.row_code, "action": "update", "set": upd})
    return structure, merged, proj_changes, aliases_std


def report(plans, structure, publish, proj_changes, out: Path):
    lines = []
    for (std, rt), p in plans.items():
        pl = p["plan"]
        lines.append(f"== {std} {rt}: 致同版 {len(p['layout'])} 行；新增 {len(p['new'])}；别名 {len(pl.aliases)}；"
                     f"删除 {len(pl.dropped)}")
        for i, code in sorted(p["new"].items()):
            lines.append(f"  新增 {code} #{p['seed_rows'][i]['row_number']} {p['layout'][i][1]}")
        for a, s in sorted(pl.aliases.items()):
            lines.append(f"  别名 {a} {p['live'][a].row_name} → {s}")
        for r in pl.dropped:
            lines.append(f"  删除 {r.row_code} {r.row_name}")
    lines.append(f"\n结构改动 {len(structure)} 行")
    for std, chs in publish.items():
        lines.append(f"\n== 发布 {std}：{len(chs)} 个公式位")
        for ch in chs:
            d = ch["definition"]
            new = "删除" if d is None else d.get("formula", d)
            lines.append(f"  {ch['slot_key']} {ch['label']}\n      旧 {ch['_old']}\n      新 {new}")
    lines.append(f"\n项目层改动 {len(proj_changes)}")
    lines.extend(f"  {c}" for c in proj_changes)
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"报告：{out}")


async def apply(args):
    import sqlalchemy as sa

    from app.core.database import async_session
    from app.services.formula_settings.publish import publish_global

    async with async_session() as db:
        conn = await db.connection()
        rows, projects = await _load(conn)
        plans = build_plans(rows, projects)
        structure, publish, proj_changes, aliases_std = build_changes(plans, rows, projects)
        out = Path(args.out)
        report(plans, structure, publish, proj_changes, out)
        if not args.apply:
            print(f"预览：结构 {len(structure)}，发布 {sum(map(len, publish.values()))}，项目层 {len(proj_changes)}")
            return
        rlm = (await conn.execute(sa.text(
            "SELECT m.id::text, m.project_id::text pid, m.report_type::text rt, m.report_line_code code, "
            "m.standard_account_code acc, m.is_deleted FROM report_line_mapping m"))).mappings().all()
        dropped = [(std, rt, r.row_code) for (std, rt), p in plans.items() for r in p["plan"].dropped]
        drop_fr: list[str] = []
        for std, rt, code in dropped:
            pids = [pid for pid, pr in projects.items() if f"{pr['tt'] or 'soe'}_{pr['rs'] or 'standalone'}" == std]
            drop_fr += (await conn.execute(sa.text(
                "SELECT id::text FROM financial_report WHERE NOT is_deleted AND report_type=CAST(:rt AS "
                "financial_report_type) AND row_code=:c AND project_id::text = ANY(:p)"),
                {"rt": rt, "c": code, "p": pids})).scalars().all()
        backup = {"created_at": datetime.now().isoformat(), "report_config": [vars(r) for r in rows],
                  "report_line_mapping": [dict(m) for m in rlm], "financial_report_dropped": drop_fr}
        bpath = BACKEND / "backups" / f"report_layout_unify_{datetime.now():%Y%m%d_%H%M%S}.json"
        bpath.parent.mkdir(exist_ok=True)
        bpath.write_text(json.dumps(backup, ensure_ascii=False, default=str), encoding="utf-8")
        print(f"留底：{bpath}")
        for s in structure:
            await conn.execute(sa.text(
                "UPDATE report_config SET row_number=:rn, row_name=:nm, indent_level=:il, is_total_row=:tr, "
                "parent_row_code=:pc, updated_at=now() WHERE id=:id"),
                {"id": s["id"], "rn": s["new"]["row_number"], "nm": s["new"]["row_name"],
                 "il": s["new"]["indent_level"], "tr": s["new"]["is_total_row"], "pc": s["new"]["parent_row_code"]})
        for std, chs in publish.items():
            if not chs:
                continue
            clean = [{k: v for k, v in ch.items() if not k.startswith("_")} for ch in chs]
            res = await publish_global(db, domain="report", scope=std, changes=clean, user_id=ADMIN_ID,
                                       source="seed", note="报表版式归一（致同国企 / 上市两版，report_layout_conversion.json）")
            print(std, "发布", res["publish_id"], res["summary"].get("counts"))
        # 新建行的结构（write_global 只在新建时用 structure；已有行的上级行编码可能指向新行，结构改动已写）
        for c in proj_changes:
            if c["action"] == "delete":
                await conn.execute(sa.text("UPDATE report_config SET is_deleted=true, updated_at=now() WHERE id=:id"),
                                   {"id": c["id"]})
            else:
                sets = ", ".join(f"{k}=:{k}" for k in c["set"])
                await conn.execute(sa.text(f"UPDATE report_config SET {sets}, updated_at=now() WHERE id=:id"),
                                   {"id": c["id"], **c["set"]})
        moved = dup = 0
        seen = set()
        for m in sorted(rlm, key=lambda x: x["id"]):
            if m["is_deleted"]:
                continue
            pr = projects.get(m["pid"])
            std = f"{pr['tt'] or 'soe'}_{pr['rs'] or 'standalone'}" if pr else None
            target = aliases_std.get(std, {}).get(m["rt"], {}).get(m["code"]) if std else None
            code = target or m["code"]
            k = (m["pid"], m["rt"], m["acc"], code)
            if k in seen:
                await conn.execute(sa.text("UPDATE report_line_mapping SET is_deleted=true, updated_at=now() "
                                           "WHERE id=:id"), {"id": m["id"]})
                dup += 1
                continue
            seen.add(k)
            if target:
                await conn.execute(sa.text("UPDATE report_line_mapping SET report_line_code=:c, updated_at=now() "
                                           "WHERE id=:id"), {"id": m["id"], "c": target})
                moved += 1
        for fid in drop_fr:
            await conn.execute(sa.text("UPDATE financial_report SET is_deleted=true, updated_at=now() WHERE id=:id"),
                               {"id": fid})
        print(f"行映射改指 {moved}，重复软删 {dup}；删除行 {len(dropped)}（已生成报表行 {len(drop_fr)}）")
        await db.commit()


async def restore(path: Path):
    import sqlalchemy as sa

    from app.core.database import async_session

    data = json.loads(path.read_text(encoding="utf-8"))
    old = {r["id"]: r for r in data["report_config"]}
    async with async_session() as db:
        conn = await db.connection()
        cur = (await conn.execute(sa.text("SELECT id::text FROM report_config"))).scalars().all()
        created = [i for i in cur if i not in old]
        for i in created:
            await conn.execute(sa.text("DELETE FROM report_config WHERE id=:id"), {"id": i})
        cols = [c for c in _COLS if c not in ("id", "report_type", "applicable_standard")]
        for r in old.values():
            await conn.execute(sa.text(
                f"UPDATE report_config SET {', '.join(f'{c}=:{c}' for c in cols)} WHERE id=:id"),
                {"id": r["id"], **{c: r[c] for c in cols}})
        for m in data["report_line_mapping"]:
            await conn.execute(sa.text("UPDATE report_line_mapping SET report_line_code=:c, is_deleted=:d "
                                       "WHERE id=:id"), {"id": m["id"], "c": m["code"], "d": m["is_deleted"]})
        for fid in data.get("financial_report_dropped") or []:
            await conn.execute(sa.text("UPDATE financial_report SET is_deleted=false WHERE id=:id"), {"id": fid})
        await db.commit()
    print(f"已回退：删除新建行 {len(created)}，还原 {len(old)} 行配置、{len(data['report_line_mapping'])} 行映射"
          "（financial_report 请重新生成报表）")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--restore")
    ap.add_argument("--out", default=str(BACKEND.parent / "tmp_unify" / "unify_report.txt"))
    args = ap.parse_args()
    if args.restore:
        asyncio.run(restore(Path(args.restore)))
    else:
        asyncio.run(apply(args))


if __name__ == "__main__":
    main()

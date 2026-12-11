"""报表版式转换规则（致同国企 / 上市两版）。

规则数据在 ``backend/data/report_layout_conversion.json``；目标版式（行、顺序、行名、缩进、合计标记）取
``backend/data/report_config_seed.json`` 中该准则的那一套。本模块只做纯计算，不读写库：

- :func:`plan_table` 把库内某准则某报表的行（编码以库为准）对到致同版的每一行：对上的行保留编码，
  致同版有而库内没有的行标为新增，库内同名重复行改为别名（指向留下的那一行）；
- :func:`build_total_formulas` 按规则里的合计构成生成 ``ROW()`` 公式；
- :func:`cross_version_rows` 给出国企版与上市版的行对应（同一会计含义的行）。

执行入口：``backend/scripts/fix/unify_report_layout.py``。
"""
from __future__ import annotations

import json
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Sequence

from app.services.report_template_binding import normalize_row_label

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
CONVERSION_PATH = DATA_DIR / "report_layout_conversion.json"
SEED_PATH = DATA_DIR / "report_config_seed.json"

#: 别名行的 ``formula_source``：不在版式中展示，值 = ROW(留下的行)
LAYOUT_ALIAS_SOURCE = "layout_alias"
#: 别名行的行次从这里往后排（不在任何致同版行次范围内）
ALIAS_ROW_NUMBER_BASE = 900

_ROW_REF = re.compile(r"ROW\(\s*'([^']+)'\s*\)")
_TOP_ENUM = re.compile(r"^[一二三四五六七八九十]+[、.]")
_SEC_ENUM = re.compile(r"^\([一二三四五六七八九十0-9]+\)")
_NUM_ENUM = re.compile(r"^[0-9]+[、.](?!\d)")
_MARKERS = re.compile(r"^[△▲#*]+")


def family_of(standard: str) -> str:
    return "soe" if str(standard).startswith("soe") else "listed"


@lru_cache(maxsize=1)
def load_conversion() -> dict[str, Any]:
    return json.loads(CONVERSION_PATH.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_seed_layouts() -> dict[tuple[str, str], list[dict[str, Any]]]:
    """种子里的致同版版式（不含版式别名行）。"""
    data = json.loads(SEED_PATH.read_text(encoding="utf-8-sig"))
    return {(b["applicable_standard"], b["report_type"]): [r for r in b["rows"]
                                                          if r.get("formula_source") != LAYOUT_ALIAS_SOURCE]
            for b in data}


def raw_name(name: Any) -> str:
    """行名原样比较口径：NFKC + 去全部空白。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(name or "")))


def _plain(name: Any) -> str:
    """去标记后的原样行名（判断序号层级 / 明细行用）。"""
    return _MARKERS.sub("", raw_name(name))


def base_key(name: Any, conversion: dict[str, Any] | None = None) -> tuple[str, str]:
    """规范化行名 + 同义替换 → (key, 标记)。``*`` 只表示「合并报表才有」，不区分行。"""
    conv = conversion or load_conversion()
    k, markers = normalize_row_label(name)
    for old, new in conv["key_rules"]["synonyms"]:
        k = k.replace(old, new)
    return k, "".join(sorted(set(markers) - {"*"}))


def layout_keys(names: Sequence[Any], conversion: dict[str, Any] | None = None) -> list[tuple[str, str, str]]:
    """逐行的对行键 (key, 标记, 段落)。段落只对 ``context_names`` 里的通用行名（如「其他」）取值。"""
    conv = conversion or load_conversion()
    generic = set(conv["key_rules"].get("context_names") or [])
    top = sec = ""
    out: list[tuple[str, str, str]] = []
    for name in names:
        k, m = base_key(name, conv)
        plain = _plain(name)
        ctx = ""
        if k in generic:
            ctx = sec if (_NUM_ENUM.match(plain) and sec) else top
        out.append((k, m, ctx))
        if _TOP_ENUM.match(plain):
            top, sec = k, ""
        elif _SEC_ENUM.match(plain):
            sec = k
    return out


@dataclass
class LayoutPlan:
    """一张表的转换计划。``assign[i]`` = 致同版第 i 行对上的库内行（None = 新增）。"""

    seed_rows: list[dict[str, Any]]
    assign: list[Any]
    aliases: dict[str, str] = field(default_factory=dict)  # 库内重复行编码 → 留下的行编码
    dropped: list[Any] = field(default_factory=list)
    orphans: list[Any] = field(default_factory=list)
    collisions: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.orphans and not self.collisions


def _referenced_codes(rows: Iterable[Any]) -> set[str]:
    out: set[str] = set()
    for r in rows:
        out.update(_ROW_REF.findall(getattr(r, "formula", None) or ""))
    return out


def plan_table(seed_rows: list[dict[str, Any]], live_rows: list[Any], *, family: str, report_type: str,
               conversion: dict[str, Any] | None = None, referenced: set[str] | None = None) -> LayoutPlan:
    """库内行（``row_code / row_name / row_number / formula``）对到致同版各行。

    同键分组内：留下的库内行按（被 ROW 引用 > 有公式 > 行次小）取前 |致同版同键行数| 个，先对上同编码的致同版行，
    其余按顺序配对；组内多出的库内行改为别名，指向该组第一个留下的行。
    """
    conv = conversion or load_conversion()
    referenced = (referenced or set()) | _referenced_codes(live_rows)
    seed_keys = layout_keys([r["row_name"] for r in seed_rows], conv)
    plan = LayoutPlan(seed_rows=list(seed_rows), assign=[None] * len(seed_rows))
    merged_from: dict[tuple, set] = defaultdict(set)
    for syn, raw in zip(seed_keys, _raw_keys(seed_rows, conv)):
        merged_from[syn].add(raw)
    plan.collisions.extend(f"致同版同义替换后重名：{k}" for k, raws in merged_from.items() if len(raws) > 1)

    live_sorted = sorted(live_rows, key=lambda r: (r.row_number or 0, r.row_code))
    live_keys = _live_keys(live_sorted, seed_rows, seed_keys, conv)
    aliases = (conv.get("live_aliases") or {}).get(family, {}).get(report_type, {})
    drops = {tuple(x) for x in (conv.get("drop_live") or {}).get(family, {}).get(report_type, [])}
    live_by_key: dict[tuple, list[Any]] = defaultdict(list)
    for r, key in zip(live_sorted, live_keys):
        if key in drops:
            plan.dropped.append(r)
            continue
        if key[0] in aliases:
            key = (aliases[key[0]], key[1], key[2])
        live_by_key[key].append(r)
    seed_by_key: dict[tuple, list[int]] = defaultdict(list)
    for i, key in enumerate(seed_keys):
        seed_by_key[key].append(i)

    for key, lrows in live_by_key.items():
        seeds = seed_by_key.get(key, [])
        if not seeds:
            plan.orphans.extend(lrows)
            continue
        lrows = sorted(lrows, key=lambda r: (r.row_code not in referenced, not (r.formula or "").strip(),
                                             r.row_number or 0, r.row_code))
        keep, extra = lrows[:len(seeds)], lrows[len(seeds):]
        free = list(seeds)
        rest = []
        for r in keep:
            same = [i for i in free if seed_rows[i]["row_code"] == r.row_code]
            if same:
                plan.assign[same[0]] = r
                free.remove(same[0])
            else:
                rest.append(r)
        for r, i in zip(rest, free):
            plan.assign[i] = r
        survivor = plan.assign[min(i for i in seeds if plan.assign[i] is not None)].row_code
        for r in extra:
            plan.aliases[r.row_code] = survivor
    return plan


def _live_keys(live_sorted: list[Any], seed_rows: list[dict[str, Any]], seed_keys: list[tuple[str, str, str]],
               conv: dict[str, Any]) -> list[tuple[str, str, str]]:
    """库内行的对行键。库内行次是历次种子混排的结果，通用行名（「其他」）的段落不能按库内顺序推：

    先看致同版同编码行（行名同键即取它的段落）；否则取库内前一个能对上致同版的行，按它在致同版中的位置定段落。
    """
    generic = set(conv["key_rules"].get("context_names") or [])
    seed_by_code = {r["row_code"]: k for r, k in zip(seed_rows, seed_keys)}
    first_pos: dict[tuple[str, str], int] = {}
    for i, k in enumerate(seed_keys):
        first_pos.setdefault(k[:2], i)
    states: list[tuple[str, str]] = []
    top = sec = ""
    for r in seed_rows:
        k, _ = base_key(r["row_name"], conv)
        plain = _plain(r["row_name"])
        if _TOP_ENUM.match(plain):
            top, sec = k, ""
        elif _SEC_ENUM.match(plain):
            sec = k
        states.append((top, sec))
    out: list[tuple[str, str, str]] = []
    prev_pos: int | None = None
    for r in live_sorted:
        k, m = base_key(r.row_name, conv)
        if k not in generic:
            out.append((k, m, ""))
            pos = first_pos.get((k, m))
            if pos is not None:
                prev_pos = pos
            continue
        same = seed_by_code.get(r.row_code)
        if same is not None and same[:2] == (k, m):
            out.append(same)
            continue
        t, s = states[prev_pos] if prev_pos is not None else ("", "")
        out.append((k, m, s if (_NUM_ENUM.match(_plain(r.row_name)) and s) else t))
    return out


def _raw_keys(seed_rows: list[dict[str, Any]], conv: dict[str, Any]) -> list[tuple[str, str, str]]:
    """不做同义替换的对行键（判断「替换后才重名」用）。"""
    bare = {**conv, "key_rules": {**conv["key_rules"], "synonyms": []}}
    return layout_keys([r["row_name"] for r in seed_rows], bare)


# ---------------------------------------------------------------- 合计公式


class TotalRuleError(ValueError):
    pass


def _is_detail(name: str) -> bool:
    p = raw_name(name)
    return p.startswith(("其中", "*其中", "#")) or p.endswith((":", "："))


def _find(names: list[str], target: str, start: int = 0, *, unique: bool = True) -> int:
    t = raw_name(target)
    hits = [i for i in range(start, len(names)) if names[i] == t]
    if not hits:
        raise TotalRuleError(f"找不到行：{target}")
    if unique and start == 0 and len(hits) > 1:
        raise TotalRuleError(f"行名不唯一：{target}（{len(hits)} 处）")
    return hits[0]


def _expand(term: Any, names: list[str]) -> list[tuple[int, int]]:
    """一项 → [(行下标, 符号)]。"""
    if isinstance(term, str):
        sign = -1 if term.startswith("-") else 1
        return [(_find(names, term[1:] if sign < 0 else term), sign)]
    a, b = term["range"]
    i = _find(names, a)
    j = _find(names, b, i + 1, unique=False) if raw_name(b) != raw_name(a) else i
    excl = {raw_name(x) for x in term.get("exclude") or []}
    out = []
    for k in range(i, j + 1):
        nm = names[k]
        if nm in excl or (_is_detail(nm) and k not in (i,)) or (k == i and nm.endswith((":", "："))):
            continue
        out.append((k, -1 if _plain(nm).startswith("减:") or _plain(nm).startswith("减：") else 1))
    if not out:
        raise TotalRuleError(f"区间为空：{a} .. {b}")
    return out


def build_total_formulas(family: str, report_type: str, layout: list[tuple[str, str]],
                         conversion: dict[str, Any] | None = None) -> dict[str, str]:
    """``layout`` = 致同版顺序的 [(编码, 行名)] → {合计行编码: ROW 公式}。"""
    conv = conversion or load_conversion()
    rules = (conv.get("totals") or {}).get(family, {}).get(report_type, [])
    names = [raw_name(n) for _, n in layout]
    out: dict[str, str] = {}
    for rule in rules:
        target = _find(names, rule["row"])
        parts: list[str] = []
        seen: set[int] = set()
        for term in rule["terms"]:
            for idx, sign in _expand(term, names):
                if idx == target:
                    raise TotalRuleError(f"{rule['row']} 引用了自己")
                if idx in seen:
                    raise TotalRuleError(f"{rule['row']} 重复引用 {layout[idx][1]}")
                seen.add(idx)
                ref = f"ROW('{layout[idx][0]}')"
                parts.append(ref if not parts and sign > 0 else (f"+ {ref}" if sign > 0 else f"- {ref}"))
        out[layout[target][0]] = " ".join(parts)
    return out


_SUM_ROW_REF = re.compile(r"SUM_ROW\(\s*'([A-Z]+-\d+)'\s*,\s*'([A-Z]+-\d+)'\s*\)")
_QUOTED_CODE = re.compile(r"'([A-Z]+-\d+)'")


def translate_seed_formula(formula: str | None, seed_rows: list[dict[str, Any]], layout_codes: list[str]) -> str | None:
    """种子公式（种子编码）→ 库内编码：按版式位置换码；``SUM_ROW(起, 止)`` 展开为起止之间各行的 ROW 之和
    （库内编码不连续，按编码比的区间会漏行 / 多行）。引用了本表以外的编码原样保留。"""
    if not formula:
        return formula
    pos = {r["row_code"]: i for i, r in enumerate(seed_rows)}
    parts: list[str] = []

    def expand(m: re.Match) -> str:
        a, b = pos.get(m.group(1)), pos.get(m.group(2))
        if a is None or b is None or a > b:
            return m.group(0)
        parts.append("(" + " + ".join(f"ROW('{layout_codes[k]}')" for k in range(a, b + 1)) + ")")
        return f"@@{len(parts) - 1}@@"

    out = _SUM_ROW_REF.sub(expand, formula)
    out = _QUOTED_CODE.sub(lambda m: f"'{layout_codes[pos[m.group(1)]]}'" if m.group(1) in pos else m.group(0), out)
    return re.sub(r"@@(\d+)@@", lambda m: parts[int(m.group(1))], out)


def formula_from_seed(report_type: str, conversion: dict[str, Any] | None = None) -> bool:
    """该报表的公式与来源是否以种子为准（不按合计规则生成）。"""
    conv = conversion or load_conversion()
    return report_type in ((conv.get("formula_from_seed") or {}).get("report_types") or [])


def leaf_formulas(family: str, report_type: str, conversion: dict[str, Any] | None = None) -> dict[str, str]:
    """规则里指定的明细行取数公式：{行名（去空白）: 公式}。"""
    conv = conversion or load_conversion()
    rows = (conv.get("leaf_formulas") or {}).get(family, {}).get(report_type, {})
    return {raw_name(k): v for k, v in rows.items()}


# ---------------------------------------------------------------- 国企 ↔ 上市行对应


def cross_version_rows(scope: str = "standalone", conversion: dict[str, Any] | None = None) -> dict[str, list[dict]]:
    """同一报表国企版与上市版的行对应（按对行键）：[{key, soe, listed}]，只在一版有的行另一侧为 None。"""
    conv = conversion or load_conversion()
    seeds = load_seed_layouts()
    out: dict[str, list[dict]] = {}
    for rt in sorted({t for (_, t) in seeds}):
        soe = seeds.get((f"soe_{scope}", rt)) or []
        listed = seeds.get((f"listed_{scope}", rt)) or []
        lk = {k: r for r, k in zip(listed, layout_keys([r["row_name"] for r in listed], conv))}
        used: set = set()
        rows = []
        for r, k in zip(soe, layout_keys([r["row_name"] for r in soe], conv)):
            hit = lk.get(k)
            if hit is not None:
                used.add(k)
            rows.append({"key": k[0], "soe": r["row_name"], "listed": hit["row_name"] if hit else None})
        for k, r in lk.items():
            if k not in used:
                rows.append({"key": k[0], "soe": None, "listed": r["row_name"]})
        out[rt] = rows
    return out

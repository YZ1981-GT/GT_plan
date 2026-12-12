"""按分类 SUMIF 明细的审定表行（D5 / D6 / D7 共用；前端 ``shared/classAdjudicationModel.ts`` 的移植）。

口径（spec d5-d6-d7-formula-hub-linkage §2，与 D3 审定表按性质区同一规则）：

* 明细有行 ⇒ 期初 未审 / 账项调整 / 重分类调整、期末 账项调整 / 重分类调整 = 明细同分类之和；期末未审派生值 =
  明细同分类「期末未审」之和，走逐格四态（在线编辑覆盖的格 S2 / S4 显示覆盖值）；
* 明细没有行 ⇒ 全取审定表手工格。``per_class_manual``（D6 动态分类）改为逐行判断：明细里没有该分类的行
  才取手工格（手工加的行不因别的分类有明细而清零）；
* 分类固定（``classes``）或按明细出现顺序（``dynamic_classes``）。

明细「期末未审」不是「期末审定」：原先取审定再加审定表上的调整 ⇒ 调整算两遍。
"""
from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.services.formula_hub.d3_adjudication import _cell_or_none, _sum, per_cell_state
from app.services.formula_push.js_compat import parse_num

TOLERANCE = 0.005
#: 模型字母 → 期初 / 期末分量
PRIOR = ("E", "F", "G")
CURRENT = ("Q", "R", "S")


@dataclass(frozen=True)
class ClassSpec:
    detail_item: str
    #: 审定表格键前缀（``D7-1-adj`` ⇒ ``D7-1-adj-{区}-{行}-{字段}``；区为空时省略）
    cell_prefix: str
    class_field: str
    #: 模型字母 → 明细字段：E 期初未审 F 期初调整 G 期初重分类 H 期初审定 Q 期末未审 R 期末调整 S 期末重分类 T 期末审定
    columns: Mapping[str, str]
    name_field: str = ""
    #: 明细里分类为空时记成哪个分类（D6 记「其他」）；None = 照原值（空串）
    empty_class: str | None = None
    #: 分类只认这些值，其余记 ``fallback_class``（D6-3 计提方式：非 group 一律 single，同页面 normalizeRow）
    allowed_classes: tuple[str, ...] | None = None
    fallback_class: str = ""
    per_class_manual: bool = False
    extra: Mapping[str, Any] = field(default_factory=dict)


def _reject(name: str) -> Any:
    raise ValueError(name)


def parse_rows(raw: Any) -> list[dict[str, Any]]:
    if not raw or not isinstance(raw, str):
        return []
    try:
        data = json.loads(raw, parse_constant=_reject)
    except ValueError:
        return []
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []


def detail_rows(spec: ClassSpec, raw: Any) -> list[dict[str, Any]]:
    out = []
    for r in parse_rows(raw):
        cls = r.get(spec.class_field)
        cls = cls if isinstance(cls, str) else ""
        if spec.allowed_classes is not None and cls not in spec.allowed_classes:
            cls = spec.fallback_class
        elif not cls and spec.empty_class is not None:
            cls = spec.empty_class
        row = {letter: parse_num(r.get(f)) for letter, f in spec.columns.items()}
        row.update({"cls": cls, "name": str(r.get(spec.name_field) or "") if spec.name_field else "",
                    "rowId": r.get("rowId"), "raw": r})
        out.append(row)
    return out


def cell_id(spec: ClassSpec, section: str, row_key: str, fld: str) -> str:
    return "-".join(p for p in (spec.cell_prefix, section, row_key, fld) if p)


def amounts(unadjusted: float, aje: float, rje: float) -> dict[str, float]:
    return {"unadjusted": unadjusted, "aje": aje, "rje": rje, "audited": unadjusted + aje + rje}


def build_row(get: Callable[[str], Any], spec: ClassSpec, section: str, row_key: str, label: str,
              prior: tuple[float, float, float], cur_aje: float, cur_rje: float, derived: float | None,
              manual_current: float = 0.0) -> dict[str, Any]:
    """``derived`` 为 None ⇒ 期末未审是手工格（不走四态）。"""
    row: dict[str, Any] = {"section": section, "rowKey": row_key, "label": label, "prior": amounts(*prior)}
    if derived is None:
        row["current"] = amounts(manual_current, cur_aje, cur_rje)
        row["derivedCurrentUnadjusted"] = None
        return row
    item = cell_id(spec, section, row_key, "currentUnadjusted")
    r = per_cell_state(_cell_or_none(get, item), _cell_or_none(get, f"{item}-snap"), derived)
    row["current"] = amounts(r["display"], cur_aje, cur_rje)
    row["derivedCurrentUnadjusted"] = derived
    if r["state"] in ("S2", "S4"):
        row["override"] = {"state": r["state"], "stored": r["stored"] or 0.0, "snap": r["snap"] or 0.0,
                           "derived": r["derived"]}
    return row


def manual_row(get, spec: ClassSpec, section: str, row_key: str, label: str) -> dict[str, Any]:
    def m(f: str) -> float:
        return parse_num(get(cell_id(spec, section, row_key, f)))

    return build_row(get, spec, section, row_key, label, (m("priorUnadjusted"), m("priorAje"), m("priorRje")),
                     m("currentAje"), m("currentRje"), None, m("currentUnadjusted"))


def class_rows(get: Callable[[str], Any], spec: ClassSpec, rows: list[dict[str, Any]], section: str,
               classes: Sequence[tuple[str, str, str]]) -> list[dict[str, Any]]:
    """``classes`` = ``[(rowKey, 显示名, 明细分类值)]``。"""
    has_detail = bool(rows)
    out = []
    for row_key, label, match in classes:
        mine = [r for r in rows if r["cls"] == match]
        use_detail = bool(mine) if spec.per_class_manual else has_detail
        if not use_detail:
            out.append(manual_row(get, spec, section, row_key, label))
            continue

        def s(letter: str, _mine: list = mine) -> float:
            return _sum([r[letter] for r in _mine])

        out.append(build_row(get, spec, section, row_key, label, (s("E"), s("F"), s("G")), s("R"), s("S"), s("Q")))
    return out


def total(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    return {p: amounts(*(_sum([r[p][k] for r in rows]) for k in ("unadjusted", "aje", "rje")))
            for p in ("prior", "current")}


def minus(a: Mapping[str, Any], b: Mapping[str, Any]) -> dict[str, Any]:
    """逐分量 a − b（扣减行 / 净值）。"""
    return {p: amounts(*(a[p][k] - b[p][k] for k in ("unadjusted", "aje", "rje"))) for p in ("prior", "current")}


def dynamic_classes(rows: Sequence[Mapping[str, Any]], stored_keys: Sequence[str]) -> list[str]:
    """已存行键在前，明细里新出现的分类按出现顺序接在后面（去重）。"""
    out: list[str] = []
    for key in [*stored_keys, *(r["cls"] for r in rows)]:
        if key and key not in out:
            out.append(key)
    return out


def stored_keys(raw: Any) -> list[str]:
    if not raw or not isinstance(raw, str):
        return []
    try:
        data = json.loads(raw)
    except ValueError:
        return []
    return [k for k in data if isinstance(k, str)] if isinstance(data, list) else []


def unclassified(rows: Sequence[Mapping[str, Any]], labels: set[str]) -> dict[str, Any]:
    loose = [r for r in rows if r["cls"] not in labels]
    return {"count": len(loose), "endAudited": _sum([r["T"] for r in loose]),
            "endUnadjusted": _sum([r["Q"] for r in loose]), "priorAudited": _sum([r["H"] for r in loose])}


def detail_total(rows: Sequence[Mapping[str, Any]]) -> dict[str, float]:
    return {"endUnadjusted": _sum([r["Q"] for r in rows]), "endAudited": _sum([r["T"] for r in rows]),
            "priorUnadjusted": _sum([r["E"] for r in rows]), "priorAudited": _sum([r["H"] for r in rows])}


def loose_reason(detail_label: str, adjudication_label: str, what: str, u: Mapping[str, Any]) -> str | None:
    if u["count"] and (abs(u["endAudited"]) >= TOLERANCE or abs(u["endUnadjusted"]) >= TOLERANCE
                       or abs(u["priorAudited"]) >= TOLERANCE):
        return (f"{detail_label} 明细表有 {u['count']} 行{what}（期末审定合计 {u['endAudited']:,.2f}），"
                f"未汇总进 {adjudication_label} 审定表")
    return None

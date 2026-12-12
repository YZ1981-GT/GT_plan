"""按分类 SUMIF 的审定表各值来源记录（D5 / D6 / D7 共用；D3 ``d3_value_sources`` 的参数化版本）。

公式管理「数据链路」逐级追溯：附注合计 → 审定表合计 → 各分类行期初 / 期末 未审 / 调整 / 重分类 → 明细按分类汇总
（列出金额最大的明细行）→ 明细合计 → 试算表。

值键：``wp:{wp}:{审定表键}:{区}-{rowKey}:{prior|current}-{unadj|aje|rje|aud}``、
``wp:{wp}:{明细条目}:{total|{区}-{rowKey}}:{字母}``（字母见 :mod:`class_model`）。
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.services.formula_hub import class_model as cm
from app.services.formula_hub.d2_value_sources import Record, _atom, _key

TOP_ROWS = 30
PERIOD_LABELS = {"prior": "期初", "current": "期末"}
PART_LABELS = {"unadj": "未审", "aje": "账项调整", "rje": "重分类调整", "aud": "审定"}
PART_FIELDS = {"unadj": "unadjusted", "aje": "aje", "rje": "rje", "aud": "audited"}
#: 分类行各分量取自明细哪一列
CLASS_FIELDS = {("prior", "unadj"): "E", ("prior", "aje"): "F", ("prior", "rje"): "G",
                ("current", "unadj"): "Q", ("current", "aje"): "R", ("current", "rje"): "S"}
FIELD_LABELS = {"E": "期初未审", "F": "期初账项调整", "G": "期初重分类调整", "H": "期初审定", "Q": "期末未审",
                "R": "期末账项调整", "S": "期末重分类调整", "T": "期末审定"}


@dataclass(frozen=True)
class Labels:
    #: 明细表 / 审定表编号（D7-2 / D7-1）
    detail: str
    adjudication: str
    #: 试算表科目（文案与来源引用）
    account: str
    #: 审定表值键的条目段（``D7-adj``）
    adj_item: str
    #: 分类叫法（款项性质 / 类别 / 合同类型）
    class_label: str
    #: 跟随四表报告文案
    seed_text: Callable[[Mapping[str, Any], int], str] | None = None


def seg(section: str, row_key: str) -> str:
    """值键的行段：``{区}-{rowKey}``（区为空只写 rowKey）。"""
    return f"{section}-{row_key}" if section else row_key


def row_name(labels: Labels, r: Mapping[str, Any]) -> str:
    return f"{labels.detail} · {r['name'] or r['rowId'] or '明细行'}"


def detail_records(wp_id: Any, spec: cm.ClassSpec, labels: Labels, rows: list[dict[str, Any]],
                   tb: Mapping[str, float] | None, seed_report: Mapping[str, Any] | None,
                   sign: float = 1.0) -> list[Record]:
    """明细合计（期末未审 / 期初未审）← 试算表（一致时）或明细录入 / 导入。``sign`` = 试算表与明细同向时 1。"""
    out: list[Record] = []
    for field, tb_col, tb_label in (("Q", "unadjusted", "期末未审数"), ("E", "opening", "年初余额")):
        total = round(sum(r[field] for r in rows), 2)
        if seed_report and seed_report.get("entries") and labels.seed_text:
            hint = _atom("FOUR_TABLE", f"{labels.detail} 明细 {len(rows)} 行跟随四表："
                                       f"{labels.seed_text(seed_report, seed_report['entries'])}",
                         seed_report.get("closing" if field == "Q" else "opening"), f"tb_balance:{labels.account}")
        else:
            reason = (seed_report or {}).get("skipped") or "统一刷新未开启跟随四表"
            hint = _atom("HINT", f"{labels.detail} 明细表共 {len(rows)} 行（{reason}；可在明细表「从余额表导入」）", None)
        tb_value = None if tb is None else round(sign * float(tb.get(tb_col) or 0), 2)
        column = "期末余额" if field == "Q" else "年初余额"
        if tb_value is not None and abs(tb_value - total) < cm.TOLERANCE:
            inputs = [_atom("TB", f"{labels.account}|{column}", tb_value, f"trial_balance:{labels.account}"), hint]
            rule = f"明细合计 = 试算表 {labels.account} {tb_label}"
        else:
            diff = "" if tb_value is None else f"（试算表 {labels.account} {tb_label} {tb_value:,.2f}，差 {total - tb_value:,.2f}）"
            inputs = [_atom("MANUAL", f"{labels.detail} 明细表录入或导入{diff}", total), hint]
            rule = "明细表录入或导入"
        out.append((_key(wp_id, spec.detail_item, "total", field), total, inputs,
                    f"{labels.detail} 明细表 · 合计 · {FIELD_LABELS[field]}", rule))
    return out


def class_records(wp_id: Any, spec: cm.ClassSpec, labels: Labels, rows: list[dict[str, Any]], section: str,
                  classes: Sequence[tuple[str, str, str]]) -> list[Record]:
    """各分类 SUMIF（列出金额最大的明细行）；键 ``{明细条目}:{区}-{rowKey}:{字母}``。"""
    out: list[Record] = []
    for row_key, label, match in classes:
        members = [r for r in rows if r["cls"] == match]
        if spec.per_class_manual and not members:
            continue
        for field in ("E", "F", "G", "Q", "R", "S"):
            value = round(sum(r[field] for r in members), 2)
            if field not in ("E", "Q") and abs(value) < cm.TOLERANCE:
                continue
            top = sorted(members, key=lambda r: -abs(r[field]))[:TOP_ROWS]
            inputs = [_atom("WP_ROW", row_name(labels, r), round(r[field], 2)) for r in top
                      if abs(r[field]) >= cm.TOLERANCE]
            if len(members) > len(inputs):
                inputs.append(_atom("HINT", f"{labels.class_label} = {label} 共 {len(members)} 行，列出金额最大的 {len(inputs)} 行", None))
            out.append((_key(wp_id, spec.detail_item, seg(section, row_key), field), value, inputs,
                        f"{labels.detail} 明细表 · {label} · {FIELD_LABELS[field]}", f"SUMIF({labels.class_label} = {label})"))
    return out


def adjudication_records(wp_id: Any, spec: cm.ClassSpec, labels: Labels, section: str, head: str,
                         model_rows: Sequence[Mapping[str, Any]], *, from_detail: Callable[[Mapping[str, Any]], bool],
                         loose_hint: dict[str, Any] | None = None,
                         aging_box: Callable[[Mapping[str, Any], str], tuple[str, str] | None] | None = None) -> list[Record]:
    """审定表各格。``from_detail(row)`` = 该行取自明细；``aging_box(row, period)`` = 账龄区该期未审取自哪个审定账龄
    （``(值键行段, 账龄框)``），None = 不是账龄区。"""
    out: list[Record] = []
    for c in model_rows:
        base = f"{labels.adjudication} 审定表 · {head} · {c['label']}"
        detail = from_detail(c)
        for period in ("prior", "current"):
            values = {p: round(c[period][f], 2) for p, f in PART_FIELDS.items()}
            for part in ("unadj", "aje", "rje"):
                value = values[part]
                if part != "unadj" and abs(value) < cm.TOLERANCE:
                    continue
                field = CLASS_FIELDS.get((period, part))
                aging = aging_box(c, period) if aging_box else None
                if detail and aging is None and field:
                    inputs = [_atom("WP_ROW", f"{labels.detail} 明细表 · {c['label']} · {FIELD_LABELS[field]}", value,
                                    _key(wp_id, spec.detail_item, seg(section, c["rowKey"]), field))]
                    if part == "unadj" and loose_hint:
                        inputs.append(loose_hint)
                    rule = f"SUMIF({labels.detail} {labels.class_label})"
                elif aging is not None and part == "unadj":
                    aud = round(c[period]["audited"], 2)
                    inputs = [_atom("WP_ROW", f"{labels.detail} 明细表 · 账龄 {c['label']} · {PERIOD_LABELS[period]}审定", aud,
                                    _key(wp_id, spec.detail_item, aging[0], aging[1]))]
                    rule = "审定账龄之和 − 账项调整 − 重分类调整"
                else:
                    inputs = [_atom("MANUAL", "审定表手工录入", value)] if abs(value) >= cm.TOLERANCE else []
                    rule = "手工录入"
                out.append((_key(wp_id, labels.adj_item, seg(section, c["rowKey"]), f"{period}-{part}"), value, inputs,
                            f"{base} · {PERIOD_LABELS[period]}{PART_LABELS[part]}", rule))
            parts = [_atom("WP_ROW", f"{PERIOD_LABELS[period]}{PART_LABELS[p]}", values[p],
                           _key(wp_id, labels.adj_item, seg(section, c["rowKey"]), f"{period}-{p}"))
                     for p in ("unadj", "aje", "rje") if p == "unadj" or abs(values[p]) >= cm.TOLERANCE]
            out.append((_key(wp_id, labels.adj_item, seg(section, c["rowKey"]), f"{period}-aud"), values["aud"], parts,
                        f"{base} · {PERIOD_LABELS[period]}审定", "审定 = 未审 + 账项调整 + 重分类调整"))
    return out


def total_records(wp_id: Any, labels: Labels, section: str, head: str, total: Mapping[str, Any],
                  members: Sequence[tuple[str, str, float, float]], rule: str = "合计 = 各行审定之和",
                  row_key: str = "total") -> list[Record]:
    """合计行审定数；``members`` = ``[(值键行段, 显示名, 期初审定, 期末审定)]``（扣减行金额取负）。"""
    out: list[Record] = []
    for period in ("prior", "current"):
        value = round(total[period]["audited"], 2)
        inputs = [_atom("WP_ROW", f"{name} · {PERIOD_LABELS[period]}审定", round(p if period == "prior" else c, 2),
                        _key(wp_id, labels.adj_item, seg, f"{period}-aud")) for seg, name, p, c in members]
        out.append((_key(wp_id, labels.adj_item, seg(section, row_key), f"{period}-aud"), value, inputs,
                    f"{labels.adjudication} 审定表 · {head} · {PERIOD_LABELS[period]}审定", rule))
    return out


def aging_records(wp_id: Any, spec: cm.ClassSpec, labels: Labels, rows: list[dict[str, Any]],
                  segments: Sequence[Sequence[Any]]) -> list[Record]:
    """明细各行审定账龄之和（D3 ``aging_records`` 同款）；键 ``{明细条目}:aging-{段}:{agingAudited|agingPrior}``。"""
    out: list[Record] = []
    for box, label in (("agingAudited", "期末审定"), ("agingPrior", "期初审定")):
        for seg in segments:
            key, name = str(seg[0]), str(seg[1])
            vals = []
            for r in rows:
                b = r["raw"].get(box)
                vals.append((r, cm.parse_num(b.get(key)) if isinstance(b, dict) else 0.0))
            value = round(sum(v for _r, v in vals), 2)
            top = sorted((x for x in vals if abs(x[1]) >= cm.TOLERANCE), key=lambda x: -abs(x[1]))
            inputs = [_atom("WP_ROW", row_name(labels, r), round(v, 2)) for r, v in top[:TOP_ROWS]]
            if len(top) > TOP_ROWS:
                inputs.append(_atom("HINT", f"{name}有数的明细共 {len(top)} 行，列出金额最大的 {TOP_ROWS} 行", None))
            out.append((_key(wp_id, spec.detail_item, f"aging-{key}", box), value, inputs,
                        f"{labels.detail} 明细表 · 账龄 {name} · {label}", f"{labels.detail} 各行{label}账龄「{name}」之和"))
    return out


def loose_hint(labels: Labels, u: Mapping[str, Any], what: str) -> dict[str, Any] | None:
    if u["count"] and abs(u["endAudited"]) >= cm.TOLERANCE:
        return _atom("HINT", f"{labels.detail} 有 {u['count']} 行{what}（期末审定合计 {u['endAudited']:,.2f}），"
                             "不进任何分类行", None)
    return None

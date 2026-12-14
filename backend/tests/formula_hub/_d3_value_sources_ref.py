# 参考副本：原样取自基准提交 6a41ccb38 的 backend/app/services/formula_hub/d3_value_sources.py
# （git show 6a41ccb38:backend/app/services/formula_hub/d3_value_sources.py，本 spec 改动前实现）。只用于
# test_d3_value_sources_superset.py 的 Property 3 对照，不得被生产代码引用、不得随实现同步修改；
# 除本段注释外与该提交逐字节一致（校验时 CRLF → LF）。
# 原文 sha256 = 070764d2d24ef297c093877367231a6057c939fad508cdf5b415e09460074b1b
# 依赖链（d3_adjudication / d2_value_sources / d3_detail_seed / js_compat）与基准提交逐字节一致
# （git diff 6a41ccb38 -- <依赖> exit 0），故 import 直接指向生产模块，不拷依赖链。
# ---- 以下为原文 ----
"""D3 预收账款：审定表 D3-1 各值的来源记录（spec d3-d4-formula-hub-linkage §3.2）。

D3-1 在前端读时现算，这里按同一模型（:mod:`d3_adjudication`）记录每一格从哪来，供公式管理「数据链路」逐级追溯：
附注 八、38 / 五、38 合计 → D3-1 按性质合计 → 各性质行期初 / 期末 未审 / 调整 / 重分类 → D3-2 明细按款项性质汇总
（列出金额最大的明细行）→ D3-2 明细合计 → 试算表 2203；按账龄 → D3-2 各行审定账龄。

值键 ``wp:{wp_id}:D3-adj:{nature|aging}-{rowKey}:{prior|current}-{unadj|aje|rje|aud}``、
``…:D3-adj:{nature|aging}-total:{prior|current}-aud``、``…:D3-det-rows:{total|nature-{rowKey}|aging-{段}}:{字段}``。
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.services.formula_hub import d3_adjudication as m
from app.services.formula_hub.d2_value_sources import Record, _atom, _key

TOP_ROWS = 30
PERIOD_LABELS = {"prior": "期初", "current": "期末"}
PART_LABELS = {"unadj": "未审", "aje": "账项调整", "rje": "重分类调整", "aud": "审定"}
_PART_FIELDS = {"unadj": "unadjusted", "aje": "aje", "rje": "rje", "aud": "audited"}
#: 按性质行各分量取自 D3-2 哪一列
_NATURE_FIELDS = {("prior", "unadj"): "E", ("prior", "aje"): "F", ("prior", "rje"): "G",
                  ("current", "unadj"): "Q", ("current", "aje"): "R", ("current", "rje"): "S"}
_FIELD_LABELS = {"E": "期初未审", "F": "期初账项调整", "G": "期初重分类调整", "H": "期初审定", "Q": "期末未审",
                 "R": "期末账项调整", "S": "期末重分类调整", "T": "期末审定"}


def detail_records(wp_id: Any, rows: list[dict[str, Any]], tb_2203: Mapping[str, float] | None,
                   seed_report: Mapping[str, Any] | None) -> list[Record]:
    """D3-2 明细合计（期末未审 / 期初未审）← 试算表 2203（一致时）或明细录入 / 导入；各性质汇总 ← 明细行。"""
    from app.services.formula_hub.d3_detail_seed import report_text

    out: list[Record] = []
    for field, tb_col, tb_label in (("Q", "unadjusted", "期末未审数"), ("E", "opening", "年初余额")):
        total = round(sum(r[field] for r in rows), 2)
        if seed_report and seed_report.get("entries"):
            hint = _atom("FOUR_TABLE", f"D3-2 明细 {len(rows)} 行跟随四表：{report_text(seed_report, seed_report['entries'])}",
                         seed_report.get("closing" if field == "Q" else "opening"), "tb_balance:2203")
        else:
            reason = (seed_report or {}).get("skipped") or "统一刷新未开启跟随四表"
            hint = _atom("HINT", f"D3-2 明细表共 {len(rows)} 行（{reason}；可在明细表「从余额表导入」）", None)
        tb_value = None if tb_2203 is None else round(float(tb_2203.get(tb_col) or 0), 2)
        if tb_value is not None and abs(tb_value - total) < m.TOLERANCE:
            inputs = [_atom("TB", f"2203|{'期末余额' if field == 'Q' else '年初余额'}", tb_value, "trial_balance:2203"), hint]
            rule = f"明细合计 = 试算表 2203 {tb_label}"
        else:
            diff = "" if tb_value is None else f"（试算表 2203 {tb_label} {tb_value:,.2f}，差 {total - tb_value:,.2f}）"
            inputs = [_atom("MANUAL", f"D3-2 明细表录入或导入{diff}", total), hint]
            rule = "明细表录入或导入"
        out.append((_key(wp_id, m.DETAIL_ITEM, "total", field), total, inputs,
                    f"D3-2 明细表 · 合计 · {_FIELD_LABELS[field]}", rule))
    for row_key, label in m.NATURE_ROWS:
        members = [r for r in rows if r["nature"] == label]
        for field in ("E", "F", "G", "Q", "R", "S"):
            value = round(sum(r[field] for r in members), 2)
            if field not in ("E", "Q") and abs(value) < m.TOLERANCE:
                continue
            top = sorted(members, key=lambda r: -abs(r[field]))[:TOP_ROWS]
            inputs = [_atom("WP_ROW", f"D3-2 · {r['name'] or r['rowId'] or '明细行'}", round(r[field], 2)) for r in top
                      if abs(r[field]) >= m.TOLERANCE]
            if len(members) > len(inputs):
                inputs.append(_atom("HINT", f"款项性质 = {label} 共 {len(members)} 行，列出金额最大的 {len(inputs)} 行", None))
            out.append((_key(wp_id, m.DETAIL_ITEM, f"nature-{row_key}", field), value, inputs,
                        f"D3-2 明细表 · {label} · {_FIELD_LABELS[field]}", f"SUMIF(款项性质 = {label})"))
    return out


def aging_records(wp_id: Any, rows: list[dict[str, Any]], segments: Sequence[Sequence[Any]]) -> list[Record]:
    out: list[Record] = []
    for box, label in (("agingAudited", "期末审定"), ("agingPrior", "期初审定")):
        for seg in segments:
            key, name = str(seg[0]), str(seg[1])
            vals = [(r, m.parse_num(r[box].get(key))) for r in rows]
            value = round(sum(v for _r, v in vals), 2)
            top = sorted((x for x in vals if abs(x[1]) >= m.TOLERANCE), key=lambda x: -abs(x[1]))
            inputs = [_atom("WP_ROW", f"D3-2 · {r['name'] or r['rowId'] or '明细行'}", round(v, 2)) for r, v in top[:TOP_ROWS]]
            if len(top) > TOP_ROWS:
                inputs.append(_atom("HINT", f"{name}有数的明细共 {len(top)} 行，列出金额最大的 {TOP_ROWS} 行", None))
            out.append((_key(wp_id, m.DETAIL_ITEM, f"aging-{key}", box), value, inputs,
                        f"D3-2 明细表 · 账龄 {name} · {label}", f"D3-2 各行{label}账龄「{name}」之和"))
    return out


def adjudication_records(wp_id: Any, model: Mapping[str, Any], segments: Sequence[Sequence[Any]]) -> list[Record]:
    out: list[Record] = []
    loose = model["unclassified"]
    loose_hint = (_atom("HINT", f"D3-2 有 {loose['count']} 行款项性质不在四类（期末审定合计 {loose['endAudited']:,.2f}），"
                                "不进任何性质行", None)
                  if loose["count"] and abs(loose["endAudited"]) >= m.TOLERANCE else None)
    seg_keys = {m.aging_row_key(str(s[0])): str(s[0]) for s in segments}
    for section, head in (("nature", "按性质"), ("aging", "按账龄")):
        for c in model[section]["rows"]:
            base = f"D3-1 审定表 · {head} · {c['label']}"
            for period in ("prior", "current"):
                values = {p: round(c[period][f], 2) for p, f in _PART_FIELDS.items()}
                for part in ("unadj", "aje", "rje"):
                    value = values[part]
                    if part != "unadj" and abs(value) < m.TOLERANCE:
                        continue
                    field = _NATURE_FIELDS.get((period, part)) if section == "nature" else None
                    if model["hasDetail"] and field:
                        inputs = [_atom("WP_ROW", f"D3-2 明细表 · {c['label']} · {_FIELD_LABELS[field]}", value,
                                        _key(wp_id, m.DETAIL_ITEM, f"nature-{c['rowKey']}", field))]
                        if part == "unadj" and loose_hint:
                            inputs.append(loose_hint)
                        rule = "SUMIF(D3-2 款项性质)"
                    elif section == "aging" and model["hasDetail"] and part == "unadj":
                        box = "agingAudited" if period == "current" else "agingPrior"
                        aud = round(c[period]["audited"], 2)
                        inputs = [_atom("WP_ROW", f"D3-2 明细表 · 账龄 {c['label']} · {PERIOD_LABELS[period]}审定", aud,
                                        _key(wp_id, m.DETAIL_ITEM, f"aging-{seg_keys.get(c['rowKey'], c['rowKey'])}", box))]
                        rule = "审定账龄之和 − 账项调整 − 重分类调整"
                    else:
                        inputs = [_atom("MANUAL", "审定表手工录入", value)] if abs(value) >= m.TOLERANCE else []
                        rule = "手工录入"
                    out.append((_key(wp_id, "D3-adj", f"{section}-{c['rowKey']}", f"{period}-{part}"), value, inputs,
                                f"{base} · {PERIOD_LABELS[period]}{PART_LABELS[part]}", rule))
                parts = [_atom("WP_ROW", f"{PERIOD_LABELS[period]}{PART_LABELS[p]}", values[p],
                               _key(wp_id, "D3-adj", f"{section}-{c['rowKey']}", f"{period}-{p}"))
                         for p in ("unadj", "aje", "rje") if p == "unadj" or abs(values[p]) >= m.TOLERANCE]
                out.append((_key(wp_id, "D3-adj", f"{section}-{c['rowKey']}", f"{period}-aud"), values["aud"], parts,
                            f"{base} · {PERIOD_LABELS[period]}审定", "审定 = 未审 + 账项调整 + 重分类调整"))
        for period in ("prior", "current"):
            total = round(model[section]["total"][period]["audited"], 2)
            out.append((_key(wp_id, "D3-adj", f"{section}-total", f"{period}-aud"), total,
                        [_atom("WP_ROW", f"{c['label']} · {PERIOD_LABELS[period]}审定", round(c[period]["audited"], 2),
                               _key(wp_id, "D3-adj", f"{section}-{c['rowKey']}", f"{period}-aud"))
                         for c in model[section]["rows"]],
                        f"D3-1 审定表 · {head}合计 · {PERIOD_LABELS[period]}审定", "合计 = 各行审定之和"))
    return out


def all_records(wp_id: Any, remarks: Mapping[str, Any], tb_2203: Mapping[str, float] | None,
                segments: Sequence[Sequence[Any]], *, seed_report: Mapping[str, Any] | None = None) -> list[Record]:
    model = m.totals_from_remarks(remarks, segments)
    rows = m.detail_rows(remarks.get(m.DETAIL_ITEM))
    detail = (detail_records(wp_id, rows, tb_2203, seed_report) + aging_records(wp_id, rows, segments)) if rows else []
    return detail + adjudication_records(wp_id, model, segments)

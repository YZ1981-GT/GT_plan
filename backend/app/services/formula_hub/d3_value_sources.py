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
from app.services.formula_hub.d1_value_sources import template_change_rate
from app.services.formula_hub.d2_value_sources import Record, _atom, _key

TOP_ROWS = 30
PERIOD_LABELS = {"prior": "期初", "current": "期末"}
PART_LABELS = {"unadj": "未审", "aje": "账项调整", "rje": "重分类调整", "aud": "审定"}
_PART_FIELDS = {"unadj": "unadjusted", "aje": "aje", "rje": "rje", "aud": "audited"}
#: 按性质行各分量取自 D3-2 哪一列
_NATURE_FIELDS = {("prior", "unadj"): "E", ("prior", "aje"): "F", ("prior", "rje"): "G",
                  ("current", "unadj"): "Q", ("current", "aje"): "R", ("current", "rje"): "S"}
_FIELD_LABELS = {"E": "期初未审", "F": "期初账项调整", "G": "期初重分类调整", "H": "期初审定", "O": "期末余额",
                 "Q": "期末未审", "R": "期末账项调整", "S": "期末重分类调整", "T": "期末审定"}


def detail_records(wp_id: Any, rows: list[dict[str, Any]], tb_2203: Mapping[str, float] | None,
                   seed_report: Mapping[str, Any] | None, *, raw_rows: Sequence[dict[str, Any]] | None = None,
                   ) -> list[Record]:
    """D3-2 明细合计（期末未审 / 期初未审）← 试算表 2203（一致时）或明细录入 / 导入；各性质汇总 ← 明细行。

    合计 Q 列与页面合计行同口径（``recalcRowFormulas`` 重算后求和——外部写入未重算的行，值来源也不显示
    与页面脱节的存储合计）；E 是录入列（重算不改它）取存储值。各性质汇总键（``nature-*``）服务 D3-1
    审定表模型（``readD3AdjudicationModel`` 消费明细存储列）⇒ 保持存储口径，勿「顺手统一」。
    ``raw_rows`` = 原始 JSON 行（推 O/Q 需 credit / debit / entityReclass，归一化行没有）。"""
    from app.services.formula_hub.d3_detail_seed import recalc_row, report_text

    out: list[Record] = []
    totals: dict[str, float] = {}
    for field, attr in (("Q", "endUnadjusted"), ("E", "priorUnadjusted")):
        if field == "E" or raw_rows is None:
            totals[field] = round(sum(r[field] for r in rows), 2)
        else:  # Q：与页面 subtotalRow 同口径（逐行重算后求和）
            totals[field] = round(sum(round(recalc_row(dict(r)).get(attr) or 0, 2) for r in raw_rows), 2)
    for field, tb_col, tb_label in (("Q", "unadjusted", "期末未审数"), ("E", "opening", "年初余额")):
        total = totals[field]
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
            # 变动额（批 A，spec d3-value-coverage-and-crosscheck 任务 2）：期末审定 − 期初审定，逐行、0 也写
            # （页面变动额列每行都显示，``toPageRow.changeAmount = calcChangeAmount(current, prior)``）
            change = round(values["aud"] - round(c["prior"]["audited"], 2), 2)
            change_parts = [
                _atom("WP_ROW", "期末审定", values["aud"],
                      _key(wp_id, "D3-adj", f"{section}-{c['rowKey']}", "current-aud")),
                _atom("WP_ROW", "期初审定", round(c["prior"]["audited"], 2),
                      _key(wp_id, "D3-adj", f"{section}-{c['rowKey']}", "prior-aud")),
            ]
            out.append((_key(wp_id, "D3-adj", f"{section}-{c['rowKey']}", "change"), change,
                        change_parts, f"{base} · 变动额", "变动额 = 期末审定 − 期初审定"))
            # 变动率（与变动额同批，spec d3-value-coverage-and-crosscheck 后续小修）：D 循环模板口径
            # ``calcAdjudicationChangeRate`` = ``template_change_rate``（同 D1-1 先例，跨科目复用同一函数）；
            # 期初为 0（不显示 / N/A）的行不记（宁缺勿造，页面显示空或 N/A）；比率保留 4 位（同 D1 _ROUND_RATE）
            rate = template_change_rate(round(c["prior"]["audited"], 2), values["aud"])
            if rate is not None:
                out.append((_key(wp_id, "D3-adj", f"{section}-{c['rowKey']}", "change-rate"),
                            round(rate, 4),
                            [_atom("WP_ROW", "变动额", change,
                                   _key(wp_id, "D3-adj", f"{section}-{c['rowKey']}", "change")),
                             change_parts[1]],
                            f"{base} · 变动率",
                            "变动率 = 变动额 ÷ 期初审定；期初为 0、期末为正时取 100%，期初、期末都为 0 或期末为负时不计算"))
        for period in ("prior", "current"):
            total = round(model[section]["total"][period]["audited"], 2)
            out.append((_key(wp_id, "D3-adj", f"{section}-total", f"{period}-aud"), total,
                        [_atom("WP_ROW", f"{c['label']} · {PERIOD_LABELS[period]}审定", round(c[period]["audited"], 2),
                               _key(wp_id, "D3-adj", f"{section}-{c['rowKey']}", f"{period}-aud"))
                         for c in model[section]["rows"]],
                        f"D3-1 审定表 · {head}合计 · {PERIOD_LABELS[period]}审定", "合计 = 各行审定之和"))
    return out


def _raw_rows(raw: Any) -> list[dict[str, Any]]:
    """D3-2 原始 JSON 行（保留 credit / debit / entityReclass 等推算列；``detail_rows`` 的归一化行没有）。"""
    out = []
    for r in m._array(raw):
        if isinstance(r, dict):
            out.append(r)
    return out


def _recalc_totals_records(wp_id: Any, raw_rows: list[dict[str, Any]]) -> list[Record]:
    """B1（spec d3-formula-center-onboarding-pilot C6）：D3-2 合计行 H / O / T 列来源（0 也写）。
    页面合计行取**重算值**（``useD3Detail.rows = parsed.map(recalcRowFormulas)`` 后 ``subtotalRow`` 求和），
    这里用 ``d3_detail_seed.recalc_row``（同口径：H=E+F+G / O=E+N−M / Q=O+P / T=Q+R+S）逐行重算后求和，
    原子也记重算后的行值（不引逐行幽灵键；行值口径与页面一致）。既有 ``total:Q`` / ``total:E`` 记录不改。"""
    from app.services.formula_hub.d3_detail_seed import recalc_row

    calc = {"H": "E+F+G", "O": "E+N−M", "T": "Q+R+S"}
    out: list[Record] = []
    for field, attr in (("H", "priorAudited"), ("O", "endBalance"), ("T", "endAudited")):
        recalced = [recalc_row(dict(r)) for r in raw_rows]  # recalc_row 原地写 ⇒ 传拷贝
        total = round(sum(round(r.get(attr) or 0, 2) for r in recalced), 2)
        parts = [_atom("WP_ROW", f"D3-2 · {r.get('customerName') or r.get('rowId') or '明细行'}",
                       round(r.get(attr) or 0, 2))
                 for r in sorted(recalced, key=lambda r: -abs(r.get(attr) or 0))
                 if abs(r.get(attr) or 0) >= m.TOLERANCE][:TOP_ROWS]
        inputs = parts + ([_atom("HINT", f"D3-2 明细 {len(raw_rows)} 行按「{calc[field]}」重算后求和，"
                                     f"列出 {attr} 金额最大的 {len(parts)} 行", None)]
                          if len(raw_rows) > len(parts) else [])
        out.append((_key(wp_id, m.DETAIL_ITEM, "total", field), total, inputs,
                    f"D3-2 明细表 · 合计 · {_FIELD_LABELS[field]}",
                    f"Σ 逐行重算（{calc[field]}）"))
    return out


def _cross_check_record(wp_id: Any, model: Mapping[str, Any]) -> Record | None:
    """B2：性质≠账龄差额 = 按性质合计期末审定 − 按账龄合计期末审定（同一 model；0 也写）。
    原子为两侧合计的值键；页面判定（>0.005 提示）在 ``useD3CrossSheet.natureAgingDiffWarning``。"""
    diff = round(model["nature"]["total"]["current"]["audited"] - model["aging"]["total"]["current"]["audited"], 2)
    parts = [_atom("WP_ROW", f"D3-1 按性质合计 · 期末审定", round(model["nature"]["total"]["current"]["audited"], 2),
                   _key(wp_id, "D3-adj", "nature-total", "current-aud")),
             _atom("WP_ROW", f"D3-1 按账龄合计 · 期末审定", round(model["aging"]["total"]["current"]["audited"], 2),
                   _key(wp_id, "D3-adj", "aging-total", "current-aud"))]
    return (_key(wp_id, "D3-adj", "cross-check", "current-diff"), diff, parts,
            "D3-1 审定表 · 按性质合计 − 按账龄合计 · 期末审定",
            "差额 = 按性质合计期末审定 − 按账龄合计期末审定（同一审定模型）")


def all_records(wp_id: Any, remarks: Mapping[str, Any], tb_2203: Mapping[str, float] | None,
                segments: Sequence[Sequence[Any]], *, seed_report: Mapping[str, Any] | None = None) -> list[Record]:
    model = m.totals_from_remarks(remarks, segments)
    rows = m.detail_rows(remarks.get(m.DETAIL_ITEM))
    raw_rows = _raw_rows(remarks.get(m.DETAIL_ITEM))
    detail = (detail_records(wp_id, rows, tb_2203, seed_report, raw_rows=raw_rows)
              + aging_records(wp_id, rows, segments)) if rows else []
    b1 = _recalc_totals_records(wp_id, raw_rows) if raw_rows else []
    b2 = _cross_check_record(wp_id, model)
    return detail + b1 + ([b2] if b2 else []) + adjudication_records(wp_id, model, segments)

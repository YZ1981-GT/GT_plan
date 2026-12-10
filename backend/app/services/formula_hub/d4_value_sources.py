"""D4 营业收入：D4-1 派生行 / D4-2 / D4-3 各值的来源记录（spec d3-d4-formula-hub-linkage §4.2）。

追溯链：附注 八、64 / 五、62 收入列 → D4-1 主营 / 其他业务小计审定 → 未审 + 审计调整 → D4-2 按产品 / D4-3 按项目汇总
（列出金额最大的行）→ D4-2 / D4-3 合计 → 试算表 6001 / 6051（一致时）。

值键 ``wp:{wp_id}:D4-adj:{main|other}-total:{prior|current}-{unadj|aje|aud}``、
``…:{D4-2-rows|D4-3-rows}:{total|group-{序号}}:{字段}``。
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.services.formula_hub import d4_adjudication as m
from app.services.formula_hub.d2_value_sources import Record, _atom, _key

TOP_ROWS = 30
_SECTIONS = (("main", m.MAIN_ITEM, "D4-2 主营业务收入明细", "6001", "产品"),
             ("other", m.OTHER_ITEM, "D4-3 其他业务收入明细", "6051", "项目"))
_FIELD_LABELS = {"currentUnadjusted": "本期未审", "currentAje": "本期审计调整", "priorUnadjusted": "上期未审",
                 "priorAje": "上期审计调整"}
_PARTS = (("current", "unadj", "currentUnadjusted"), ("current", "aje", "currentAje"),
          ("prior", "unadj", "priorUnadjusted"), ("prior", "aje", "priorAje"))
_PERIOD = {"current": "本期", "prior": "上期"}


def all_records(wp_id: Any, remarks: Mapping[str, Any], tb: Mapping[str, float | None],
                seed_report: Mapping[str, Any] | None = None) -> list[Record]:
    """``tb`` = ``{科目码: 本期未审数}``（取不到为 None）。"""
    from app.services.formula_hub.d4_detail_seed import report_text

    model = m.aggregates_from_remarks(remarks)
    out: list[Record] = []
    for section, item, sheet, code, unit in _SECTIONS:
        groups = model[section]
        if not groups:
            continue
        total = model["total"][section]
        tb_value = tb.get(code)
        for field, label in _FIELD_LABELS.items():
            value = round(total[field], 2)
            inputs = [_atom("WP_ROW", f"{sheet} · {g['label']} · {label}", round(g[field], 2),
                            _key(wp_id, item, f"group-{i}", field))
                      for i, g in enumerate(groups) if abs(g[field]) >= m.TOLERANCE][:TOP_ROWS]
            rule = f"{sheet}各{unit}之和"
            if field == "currentUnadjusted":
                if section == "main" and seed_report and seed_report.get("entries"):
                    inputs.append(_atom("FOUR_TABLE", f"D4-2 跟随序时账：{report_text(seed_report, seed_report['entries'])}",
                                        seed_report.get("closing"), "tb_ledger:6001"))
                if tb_value is not None:
                    if abs(tb_value - value) < m.TOLERANCE:
                        inputs.insert(0, _atom("TB", f"{code}|本期发生额", round(tb_value, 2), f"trial_balance:{code}"))
                        rule += f"（= 试算表 {code} 本期未审）"
                    else:
                        inputs.append(_atom("HINT", f"与试算表 {code} 本期未审 {tb_value:,.2f} 差 {value - tb_value:,.2f}", None))
            out.append((_key(wp_id, item, "total", field), value, inputs, f"{sheet} · 合计 · {label}", rule))
            for i, g in enumerate(groups):
                if abs(g[field]) < m.TOLERANCE:
                    continue
                out.append((_key(wp_id, item, f"group-{i}", field), round(g[field], 2),
                            [_atom("WP_ROW", f"{sheet} · {g['label']}（{g['rows']} 行）", round(g[field], 2))],
                            f"{sheet} · {g['label']} · {label}", f"{unit}「{g['label']}」各行之和"))
        head = "D4-1 审定表 · " + ("主营业务收入小计" if section == "main" else "其他业务收入小计")
        for period in ("current", "prior"):
            parts = []
            for p, part, field in _PARTS:
                if p != period:
                    continue
                value = round(total[field], 2)
                key = _key(wp_id, "D4-adj", f"{section}-total", f"{period}-{part}")
                out.append((key, value, [_atom("WP_ROW", f"{sheet} · 合计 · {_FIELD_LABELS[field]}", value,
                                               _key(wp_id, item, "total", field))],
                            f"{head} · {_PERIOD[period]}{'未审' if part == 'unadj' else '审计调整'}（派生行）",
                            f"{sheet}合计"))
                parts.append(_atom("WP_ROW", f"{_PERIOD[period]}{'未审' if part == 'unadj' else '审计调整'}", value, key))
            out.append((_key(wp_id, "D4-adj", f"{section}-total", f"{period}-aud"), round(total[f"{period}Audited"], 2),
                        parts, f"{head} · {_PERIOD[period]}审定（派生行）", "审定 = 未审 + 审计调整（重分类在 D4-1 行上录）"))
    return out

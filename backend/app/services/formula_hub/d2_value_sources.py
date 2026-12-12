"""D2 应收账款：审定表 D2-1 / 坏账准备 D2-3 各值的来源记录（spec formula-hub-data-chain-closure §8.8）。

D2-1 在前端读时现算（没有持久化的审定行），这里按同一模型（:mod:`d2_adjudication`）记录每一格从哪来，供公式管理
「数据链路」页签逐级追溯：附注 八、5 / 五、5 结构行 → D2-1 各分类期初 / 期末审定 → 未审 / 审计调整 / 重分类 →
D2-2 明细按信用风险组合方式汇总（列出金额最大的明细行）→ D2-2 明细合计 → 试算表 1122；坏账准备 → D2-3 各区小计行。

值键 ``wp:{wp_id}:D2-adj:{rowKey}:{prior|current}-{unadj|aje|rje|aud}``、``…:D2-bd:{area}:{prior|current}-aud``、
``…:D2-detail-rows:{class-rowKey|total}:{字段}``（附注推送输入引用同键，见 :mod:`d2_note_main`）。
"""
from __future__ import annotations

import logging
import uuid
from collections.abc import Mapping
from typing import Any

from app.services.formula_hub import d2_adjudication as m
from app.services.formula_hub.d2_note_main import AREA_LABELS

logger = logging.getLogger(__name__)

#: 每个分类汇总列出的明细行上限（金额绝对值最大的）
TOP_ROWS = 30
PERIOD_LABELS = {"prior": "期初", "current": "期末"}
PART_LABELS = {"unadj": "未审", "aje": "审计调整", "rje": "重分类调整", "aud": "审定"}
_PART_FIELDS = {"unadj": "unadjusted", "aje": "aje", "rje": "rje", "aud": "audited"}
#: 分类行各分量取自 D2-2 的哪一列（期初未审 = 同分类期初审定）
_DETAIL_FIELDS = {("prior", "unadj"): "priorAudited", ("current", "unadj"): "currentUnadjusted",
                  ("current", "aje"): "currentAje", ("current", "rje"): "currentRje"}
_DETAIL_LABELS = {"priorAudited": "期初审定", "currentUnadjusted": "期末未审", "currentAje": "审计调整",
                  "currentRje": "重分类调整"}

Record = tuple[str, float, list[dict[str, Any]], str, str]


def _key(wp_id: Any, item: str, row: str, field: str) -> str:
    from app.services.formula_hub.value_provenance import wp_value_key

    return wp_value_key(wp_id, item, row, field)


def _atom(kind: str, key: str, value: Any, ref: str | None = None) -> dict[str, Any]:
    return {"kind": kind, "key": key[:500], "value": round(value, 2) if isinstance(value, float) else value,
            "source_ref": ref}


def detail_records(wp_id: Any, rows: list[dict[str, Any]], tb_1122: Mapping[str, float] | None,
                   seed_report: Mapping[str, Any] | None = None) -> list[Record]:
    """D2-2 明细合计（期末未审 / 期初审定）← 试算表 1122（与试算表一致时）或明细表录入 / 导入；各分类汇总 ← 明细行。

    ``seed_report`` = 本次跟随四表的结果（:mod:`d2_detail_seed`）：有则加一条四表输入（可「查四表」）并写明跟随情况。
    """
    from app.services.formula_hub.d2_detail_seed import report_text

    out: list[Record] = []
    for field, tb_col, tb_label in (("currentUnadjusted", "unadjusted", "期末未审数"), ("priorAudited", "opening", "年初余额")):
        total = round(sum(r[field] for r in rows), 2)
        if seed_report and seed_report.get("entries"):
            hint = _atom("FOUR_TABLE", f"D2-2 明细 {len(rows)} 行跟随四表：{report_text(seed_report, seed_report['entries'])}",
                         seed_report.get("closing") if field == "currentUnadjusted" else None, "tb_balance:1122")
        else:
            reason = (seed_report or {}).get("skipped") or "统一刷新未开启跟随四表"
            hint = _atom("HINT", f"D2-2 明细表共 {len(rows)} 行（{reason}；可在明细表「从余额表导入」）", None)
        tb_value = None if tb_1122 is None else round(float(tb_1122.get(tb_col) or 0), 2)
        if tb_value is not None and abs(tb_value - total) < m.TOLERANCE:
            inputs = [_atom("TB", f"1122|{'期末余额' if field == 'currentUnadjusted' else '年初余额'}", tb_value,
                            "trial_balance:1122"), hint]
            rule = f"明细合计 = 试算表 1122 {tb_label}"
        else:
            diff = "" if tb_value is None else f"（试算表 1122 {tb_label} {tb_value:,.2f}，差 {total - tb_value:,.2f}）"
            inputs = [_atom("MANUAL", f"D2-2 明细表录入或导入{diff}", total), hint]
            rule = "明细表录入或导入"
        out.append((_key(wp_id, m.DETAIL_ITEM, "total", field), total, inputs,
                    f"D2-2 明细表 · 合计 · {_DETAIL_LABELS[field]}", rule))
    for row_key, _agg, cls, label in m.CLASS_ROWS:
        members = [r for r in rows if isinstance(r["cls"], str) and r["cls"] == cls]
        for field in ("currentUnadjusted", "currentAje", "currentRje", "priorAudited"):
            value = round(sum(r[field] for r in members), 2)
            if field in ("currentAje", "currentRje") and abs(value) < m.TOLERANCE:
                continue
            top = sorted(members, key=lambda r: -abs(r[field]))[:TOP_ROWS]
            inputs = [_atom("WP_ROW", f"D2-2 · {r['name'] or r['rowId'] or '明细行'}", round(r[field], 2)) for r in top
                      if abs(r[field]) >= m.TOLERANCE]
            if len(members) > len(inputs):
                inputs.append(_atom("HINT", f"信用风险组合方式 = {cls} 共 {len(members)} 行，列出金额最大的 {len(inputs)} 行", None))
            out.append((_key(wp_id, m.DETAIL_ITEM, f"class-{row_key}", field), value, inputs,
                        f"D2-2 明细表 · {cls} · {_DETAIL_LABELS[field]}", f"SUMIF(信用风险组合方式 = {cls})"))
    return out


def adjudication_records(wp_id: Any, model: Mapping[str, Any]) -> list[Record]:
    """D2-1 各分类行与合计、净值；D2-3 各区小计。"""
    out: list[Record] = []
    loose = model["unclassified"]
    loose_hint = (_atom("HINT", f"D2-2 有 {loose['count']} 行未填「信用风险组合方式」（期末审定合计 "
                                f"{loose['currentAudited']:,.2f}），不进任何分类行", None)
                  if loose["count"] and abs(loose["currentAudited"]) >= m.TOLERANCE else None)
    for c in model["classes"]:
        head = f"D2-1 审定表 · {c['label']}"
        for period in ("prior", "current"):
            values = {p: round(c[period][f], 2) for p, f in _PART_FIELDS.items()}
            for part in ("unadj", "aje", "rje"):
                value = values[part]
                if part != "unadj" and abs(value) < m.TOLERANCE:
                    continue  # 调整为 0 不记（审定格的输入只列有数的分量）
                field = _DETAIL_FIELDS.get((period, part))
                if model["hasDetail"] and field:
                    inputs = [_atom("WP_ROW", f"D2-2 明细表 · {c['classification']} · {_DETAIL_LABELS[field]}", value,
                                    _key(wp_id, m.DETAIL_ITEM, f"class-{c['rowKey']}", field))]
                    if part == "unadj" and loose_hint:
                        inputs.append(loose_hint)
                else:
                    inputs = [_atom("MANUAL", "审定表手工录入", value)] if abs(value) >= m.TOLERANCE else []
                out.append((_key(wp_id, "D2-adj", c["rowKey"], f"{period}-{part}"), value, inputs,
                            f"{head} · {PERIOD_LABELS[period]}{PART_LABELS[part]}",
                            "SUMIF(D2-2 信用风险组合方式)" if model["hasDetail"] and field else "手工录入"))
            parts = [_atom("WP_ROW", f"{PERIOD_LABELS[period]}{PART_LABELS[p]}", values[p],
                           _key(wp_id, "D2-adj", c["rowKey"], f"{period}-{p}"))
                     for p in ("unadj", "aje", "rje") if p == "unadj" or abs(values[p]) >= m.TOLERANCE]
            out.append((_key(wp_id, "D2-adj", c["rowKey"], f"{period}-aud"), values["aud"], parts,
                        f"{head} · {PERIOD_LABELS[period]}审定", "审定 = 未审 + 审计调整 + 重分类调整"))
    for period in ("prior", "current"):
        gross = round(model["total"][period]["audited"], 2)
        out.append((_key(wp_id, "D2-adj", "total", f"{period}-aud"), gross,
                    [_atom("WP_ROW", f"{c['label']} · {PERIOD_LABELS[period]}审定", round(c[period]["audited"], 2),
                           _key(wp_id, "D2-adj", c["rowKey"], f"{period}-aud")) for c in model["classes"]],
                    f"D2-1 审定表 · 原值合计 · {PERIOD_LABELS[period]}审定", "合计 = 各分类审定之和"))
        if model["provision"]["hasRows"]:
            for area, label in AREA_LABELS.items():
                value = round(model["provision"][area][period], 2)
                out.append((_key(wp_id, "D2-bd", area, f"{period}-aud"), value,
                            [_atom("WP_ROW", f"D2-3 坏账准备明细表 · {label}小计行", value)],
                            f"D2-3 坏账准备 · {label}小计 · {PERIOD_LABELS[period]}审定", "D2-3 小计行审定数"))
            net = round(model["net"][period], 2)
            out.append((_key(wp_id, "D2-adj", "net", f"{period}-aud"), net, [
                _atom("WP_ROW", "原值合计", gross, _key(wp_id, "D2-adj", "total", f"{period}-aud")),
                *[_atom("WP_ROW", f"减：坏账准备 · {label}", round(model["provision"][area][period], 2),
                        _key(wp_id, "D2-bd", area, f"{period}-aud")) for area, label in AREA_LABELS.items()],
            ], f"D2-1 审定表 · 应收账款净值 · {PERIOD_LABELS[period]}审定", "净值 = 原值合计 − 坏账准备合计"))
    return out


#: 附注账龄表各段取自 D2-2 哪组账龄（期末 = 期末审定账龄，期初 = 期初审定账龄）
_AGING_PERIODS = (("agingAudited", "currentAudited", "期末审定"), ("agingPrior", "priorAudited", "期初审定"))


def aging_records(wp_id: Any, raw: Any, segments: list[tuple]) -> list[Record]:
    """D2-2 按账龄段汇总（附注 八、5 / 五、5 账龄段由离屏同步取同一口径）；各段之和与金额合计不一致时写明差额。

    ``segments`` = 项目账龄配置的 ``[(段 key, 段名[, 起始天数])]``。
    """
    rows = [r for r in m._array(raw) if isinstance(r, dict)]
    out: list[Record] = []
    for nested, amount_field, label in _AGING_PERIODS:
        total = round(sum(m.parse_num(r.get(amount_field)) for r in rows), 2)
        aged = 0.0
        for seg in segments:
            key, name = seg[0], seg[1]

            def seg_value(r: Mapping[str, Any], _k: str = key) -> float:
                box = r.get(nested)
                return m.parse_num(box.get(_k)) if isinstance(box, dict) else 0.0

            value = round(sum(seg_value(r) for r in rows), 2)
            aged += value
            top = sorted((r for r in rows if abs(seg_value(r)) >= m.TOLERANCE), key=lambda r: -abs(seg_value(r)))
            inputs = [_atom("WP_ROW", f"D2-2 · {r.get('customerName') or r.get('rowId') or '明细行'}", round(seg_value(r), 2))
                      for r in top[:TOP_ROWS]]
            if len(top) > TOP_ROWS:
                inputs.append(_atom("HINT", f"{name}有数的明细共 {len(top)} 行，列出金额最大的 {TOP_ROWS} 行", None))
            out.append((_key(wp_id, m.DETAIL_ITEM, f"aging-{key}", nested), value, inputs,
                        f"D2-2 明细表 · 账龄 {name} · {label}", f"D2-2 各行{label}账龄「{name}」之和"))
        if rows and abs(round(aged, 2) - total) >= m.TOLERANCE:
            out.append((_key(wp_id, m.DETAIL_ITEM, "aging-gap", nested), round(total - aged, 2), [_atom(
                "HINT", f"D2-2 {label}账龄各段之和 {aged:,.2f} 与{label}合计 {total:,.2f} 差 {total - aged:,.2f}，"
                        "附注账龄段之和与小计对不上", None)],
                        f"D2-2 明细表 · 账龄未分段 · {label}", "合计 − 各账龄段之和"))
    return out


def all_records(wp_id: Any, remarks: Mapping[str, Any], tb_1122: Mapping[str, float] | None,
                segments: list[tuple] = (), *, seed_report: Mapping[str, Any] | None = None) -> list[Record]:
    model = m.totals_from_remarks(remarks)
    rows = m.detail_rows(remarks.get(m.DETAIL_ITEM))
    aging = aging_records(wp_id, remarks.get(m.DETAIL_ITEM), list(segments)) if rows and segments else []
    return ((detail_records(wp_id, rows, tb_1122, seed_report) if rows else []) + aging
            + adjudication_records(wp_id, model))


async def save(db, project_id: uuid.UUID, year: int, wp_id: uuid.UUID, records: list[Record],
               triggered_by: uuid.UUID | None, *, wp_code: str = "D2",
               source_id: str | None = None) -> int:
    """批量写入；失败只记日志（来源记录不影响关联）。

    ``source_id``（spec checklist-value-provenance 2.2）：定义身份来源标识，缺省保持
    ``wp_table_linkage:{wp_code}``；检查表记录器传 ``wp_checklist:{wp_code}`` 复用本函数。
    """
    from app.services.formula_hub.value_provenance import _create_run, _existing, build_record, upsert_values
    from app.services.formula_provenance import definition_identity

    if not records:
        return 0
    sid = source_id if source_id is not None else f"wp_table_linkage:{wp_code}"
    try:
        async with db.begin_nested():
            prior = await _existing(db, project_id, year, [r[0] for r in records])
            run_id = await _create_run(db, project_id, year, "wp", "table_linkage", triggered_by,
                                       {"wp_code": wp_code, "values": len(records)})
            built = [build_record(
                key, key.rsplit(":", 1)[-1], value, inputs, prior.get(key), run_id=run_id, computed_by=triggered_by,
                domain="wp", identity=definition_identity(
                    version=1, layer="system", kind="wp_linkage", source_id=sid,
                    snapshot={"wp_code": wp_code, "label": label, "rule": rule},
                ),
            ) for key, value, inputs, label, rule in records]
            return await upsert_values(db, project_id, year, run_id, built)
    except Exception as exc:  # noqa: BLE001
        logger.warning("%s 来源记录失败: %s", wp_code, exc)
        return 0

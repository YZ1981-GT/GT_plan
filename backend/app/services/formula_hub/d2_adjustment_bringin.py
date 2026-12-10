"""D2：已审批的集中调整分录 → D2-2 明细客户行的审计调整 / 重分类调整（spec formula-hub-data-chain-closure §8.11）。

D2-1 审定表的调整列是 D2-2 明细按信用风险组合方式 SUMIF 现算的（明细有行时审定表手工格不参与），所以调整要落到 D2-2
的客户行上，D2-1、附注才跟着变。调整分录没有客户维度（``adjustments`` / ``adjustment_entries`` 都没有辅助核算列），
后端只做**分配无歧义**的那部分：

* 只取已审批、未删除、命中应收账款原值科目（``1122`` 前缀）的分录组；净额 = Σ借 − Σ贷；
* 目标客户：分录科目名 / 摘要里写到的 D2-2 客户名恰好一个（被别的命中名包含的短名不算）⇒ 该客户；明细只有一行 ⇒
  该行；否则不分配，结果写明原因（在审定表「带入调整」里选客户，或直接在 D2-2 该客户行录入）；
* 该客户在明细里有多行、或该行已录了同类调整 ⇒ 不分配（避免重复）；
* 写法：目标格 = 当前值 + 净额，按模板公式重算该行期末审定；
* 台账 ``D2-adj-central-applied``（与 D1 同形：``{分录组: {by, rowId, field, type, amount}}`` + 写入检查点 ``_cells``）：
  已在台账的组不再带入；本模块带入的组被撤回审批或金额变了，按差额冲回 / 补足；手工带入（``by=manual``）的组不动；
  页面拿旧数据整批保存把带入的格冲回写前值 ⇒ 重新补上。
"""
from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Mapping
from typing import Any

from app.services.formula_hub.d2_adjudication import DETAIL_ITEM, TOLERANCE, parse_num
from app.services.formula_hub.d2_detail_seed import recalc_row

LEDGER_ITEM = "D2-adj-central-applied"
GROSS_PREFIX = "1122"
CELLS_KEY = "_cells"
_FIELD = {"aje": "currentAje", "rje": "currentRje"}


def read_ledger(raw: Any) -> dict[str, Any]:
    try:
        data = json.loads(raw) if isinstance(raw, str) and raw else {}
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def _target(group: Mapping[str, Any], names: Mapping[str, list[int]], row_count: int) -> tuple[str | None, str]:
    text = " ".join([*group.get("names", []), *group.get("descriptions", [])])
    hits = [n for n in names if n and n in text]
    hits = [n for n in hits if not any(n != o and n in o for o in hits)]  # 「人民医院」被「阜阳市人民医院」包含 ⇒ 取长的
    if len(hits) == 1:
        return hits[0], ""
    if not hits and row_count == 1:
        return next(iter(names)), ""
    if len(hits) > 1:
        return None, f"分录写到多个客户（{'、'.join(hits[:3])}），请在审定表「带入调整」选客户"
    return None, "分录科目名 / 摘要没有写到 D2-2 里的客户名，请在审定表「带入调整」选客户或在 D2-2 该客户行录入"


def plan(remarks: Mapping[str, Any], groups: list[dict[str, Any]]) -> tuple[str | None, str | None, list[dict[str, Any]]]:
    """``(新 D2-detail-rows 或 None, 新台账或 None, 逐组结果)``；纯函数。"""
    try:
        rows = json.loads(remarks.get(DETAIL_ITEM) or "[]")
    except (TypeError, ValueError):
        return None, None, [{"status": "skipped", "reason": "D2-2 明细不是合法 JSON"}]
    if not isinstance(rows, list):
        return None, None, [{"status": "skipped", "reason": "D2-2 明细不是行数组"}]
    rows = [dict(r) if isinstance(r, dict) else r for r in rows]
    by_id = {str(r.get("rowId")): r for r in rows if isinstance(r, dict) and r.get("rowId")}
    names: dict[str, list[int]] = {}
    for i, r in enumerate(rows):
        if isinstance(r, dict) and str(r.get("customerName") or "").strip():
            names.setdefault(str(r.get("customerName")).strip(), []).append(i)
    old_ledger = read_ledger(remarks.get(LEDGER_ITEM))
    ledger = {k: v for k, v in old_ledger.items() if not str(k).startswith("_") and isinstance(v, dict)}
    cells = {k: v for k, v in (old_ledger.get(CELLS_KEY) or {}).items() if isinstance(v, list) and len(v) == 2}
    deltas: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    results: list[dict[str, Any]] = []
    for key, (before, after) in list(cells.items()):  # 页面旧数据保存冲回写前值 ⇒ 补回
        row_id, _, field = key.partition("|")
        row = by_id.get(row_id)
        if row is None:
            cells.pop(key)
            continue
        current = round(parse_num(row.get(field)), 2)
        if abs(current - float(after)) < TOLERANCE:
            continue
        if abs(current - float(before)) < TOLERANCE:
            deltas[row_id][field] += float(after) - float(before)
            results.append({"rowId": row_id, "field": field, "status": "restored",
                            "reason": "D2-2 被旧页面保存覆盖，已重新补上已审批调整"})
        else:
            cells.pop(key)  # 有人改过：接受，不再跟踪
    live = {g["group_id"]: g for g in groups}
    for gid, entry in list(ledger.items()):
        if entry.get("by") != "backend":
            continue
        g = live.get(gid)
        if g is not None and g["type"] == entry.get("type") and abs(g["net"] - float(entry.get("amount") or 0)) < TOLERANCE:
            continue
        deltas[str(entry.get("rowId"))][str(entry.get("field"))] -= float(entry.get("amount") or 0)
        ledger.pop(gid)
        results.append({"group_id": gid, "status": "reverted", "rowId": entry.get("rowId")})
    for gid, g in live.items():
        if gid in ledger:
            continue
        name, reason = _target(g, names, len(rows))
        if name is None:
            results.append({"group_id": gid, "no": g.get("no"), "status": "skipped", "reason": reason})
            continue
        if len(names[name]) > 1:
            results.append({"group_id": gid, "no": g.get("no"), "status": "skipped",
                            "reason": f"D2-2 里「{name}」有多行，请在审定表「带入调整」选具体行"})
            continue
        row = rows[names[name][0]]
        field = _FIELD[g["type"]]
        # 该格里不是本模块带入的部分（人工录入 / 手工带入）非零 ⇒ 可能已含此调整
        own = sum(float(e.get("amount") or 0) for e in old_ledger.values() if isinstance(e, dict)
                  and e.get("by") == "backend" and str(e.get("rowId")) == str(row.get("rowId")) and e.get("field") == field)
        if abs(parse_num(row.get(field)) - own) >= TOLERANCE:
            results.append({"group_id": gid, "no": g.get("no"), "status": "skipped",
                            "reason": f"D2-2「{name}」已录{g['type'].upper()}，可能已含此调整，请人工核对后用「带入调整」"})
            continue
        row_id = str(row.get("rowId"))
        deltas[row_id][field] += g["net"]
        ledger[gid] = {"by": "backend", "rowId": row_id, "customer": name, "field": field, "type": g["type"], "amount": g["net"]}
        results.append({"group_id": gid, "no": g.get("no"), "status": "applied", "customer": name, "field": field,
                        "amount": g["net"], "hint": "审定账龄不推算，请到 D2-2 把该客户行的审定账龄按实际分配"})
    changed = False
    for row_id, fields in deltas.items():
        row = by_id.get(row_id)
        if row is None:
            continue
        for field, delta in fields.items():
            if abs(delta) < TOLERANCE:
                continue
            before = round(parse_num(row.get(field)), 2)
            row[field] = round(before + delta, 2)
            cells[f"{row_id}|{field}"] = [before, row[field]]
            changed = True
        recalc_row(row)
    new_ledger = dict(sorted(ledger.items()))
    if cells:
        new_ledger[CELLS_KEY] = dict(sorted(cells.items()))
    old_clean = {k: v for k, v in old_ledger.items()}
    ledger_raw = None if new_ledger == old_clean else json.dumps(new_ledger, ensure_ascii=False, sort_keys=True,
                                                                  separators=(",", ":"))
    return (json.dumps(rows, ensure_ascii=False) if changed else None), ledger_raw, results

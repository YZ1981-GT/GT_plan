"""D2：已审批的坏账准备-应收账款（1231-02）调整 → D2-3 坏账准备明细表目标行的期末 AJE / RJE（spec adjustment-detail-dimensions）。

坏账调整一般只写「补提坏账准备」，没有客户，后端**只按分录行的明细维度**定目标，不猜：

* 「往来单位」⇒ 单项计提区同名子行；
* 「账龄段」⇒ 账龄组合区同名子行（段名与项目账龄配置一致）；
* 「类别」⇒ 客户类型组合区同名子行；
* 只有「计提方式」⇒ 该分类没有子行时写分类小计行（此时小计行就是录入格）；
* 都没有 ⇒ 不分配，写明原因（在 D2-3「带入调整」选目标行）。

坏账准备是贷方余额、D2-3 按正数记 ⇒ 金额 = Σ贷 − Σ借（补提为正）。组内各维度部分分别定目标，有一部分定不了整组不带入。
台账 ``D2-bd-adj-central-applied``（与 D2-3 页面手工带入共用，``by=backend`` 才由本模块冲回），写入检查点同 D2-2。
"""
from __future__ import annotations

import json
import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from app.services.adjustment_detail_dims import aging_key
from app.services.formula_hub.d1_adjustment_bringin import (TARGETS_GONE, entry_parts, entry_targets_present,
                                                             group_parts, ledger_entry_current, parts_signature)
from app.services.formula_hub.d2_adjudication import TOLERANCE, parse_num

LEDGER_ITEM = "D2-bd-adj-central-applied"
PROVISION_PREFIX = "1231-02"
CELLS_KEY = "_cells"
ITEMS = {"individual": "D2-bd-individual-rows", "aging": "D2-bd-aging-rows", "customer-type": "D2-bd-customer-rows"}
_CLASS = {"单项计提": "individual", "账龄组合": "aging", "客户类型组合": "customer-type"}
_FIELD = {"aje": "currentAje", "rje": "currentRje"}
NUMERIC_FIELDS = ("priorUnadjusted", "priorAje", "priorRje", "priorAudited", "currentProvision", "currentOtherIncrease",
                  "currentReversal", "currentWriteOff", "currentOtherDecrease", "currentUnadjusted", "currentAje",
                  "currentRje", "currentAudited")


INSERT = "__insert__:"
INSERTED_MARK = "insertedBy"


def new_sub_row(category: str, label: str) -> dict[str, Any]:
    """前端 ``createEmptySubRow`` 的形状（插在该区小计行前；冲回后全为 0 自动删掉）。"""
    row = {"rowId": f"bd-adj-{uuid.uuid4().hex[:12]}", "category": category, "label": label, "isSubRow": True,
           "isFixed": False, **{f: 0 for f in NUMERIC_FIELDS}, INSERTED_MARK: "adjustment"}
    recalc_row(row)
    return row


def _drop(tables: dict[str, list[dict[str, Any]]], by_key: dict[str, dict[str, Any]], key: str) -> None:
    category, _, row_id = key.partition(":")
    tables[category][:] = [r for r in tables[category] if str(r.get("rowId")) != row_id]
    by_key.pop(key, None)


def recalc_row(row: dict[str, Any]) -> None:
    """前端 ``useD2BadDebt.recalcRow``（模板 E = B + C + D、K = B + SUM(F:G) − SUM(H:J)、N = K + L + M）。"""
    n = {f: parse_num(row.get(f)) for f in NUMERIC_FIELDS}
    row["priorAudited"] = n["priorUnadjusted"] + n["priorAje"] + n["priorRje"]
    row["currentUnadjusted"] = (n["priorUnadjusted"] + n["currentProvision"] + n["currentOtherIncrease"]
                                - n["currentReversal"] - n["currentWriteOff"] - n["currentOtherDecrease"])
    row["currentAudited"] = row["currentUnadjusted"] + n["currentAje"] + n["currentRje"]


def recalc_fixed(rows: list[dict[str, Any]]) -> None:
    """前端 ``recalcFixedRow``：有子行时小计行 = 子行之和；没子行时小计行保持自身值。"""
    fixed = next((r for r in rows if r.get("isFixed")), None)
    subs = [r for r in rows if r.get("isSubRow")]
    if fixed is None or not subs:
        return
    for f in NUMERIC_FIELDS:
        fixed[f] = sum(parse_num(r.get(f)) for r in subs)
    recalc_row(fixed)


def _parse(raw: Any) -> list[dict[str, Any]] | None:
    try:
        data = json.loads(raw) if isinstance(raw, str) and raw else []
    except ValueError:
        return None
    return [dict(r) for r in data if isinstance(r, dict)] if isinstance(data, list) else None


def _norm(text: Any) -> str:
    return str(text or "").replace(" ", "").replace("\u3000", "").strip()


def _target(part: Mapping[str, Any], tables: Mapping[str, list[dict[str, Any]]],
            segments: Sequence[Sequence[Any]]) -> tuple[tuple[str, str] | None, str]:
    """``((分区, 行 id) 或 None, 原因)``。"""
    dims = part.get("dims") or {}

    def one(category: str, wanted: str, by_aging: bool = False) -> tuple[tuple[str, str] | None, str]:
        rows = [r for r in tables[category] if r.get("isSubRow")]
        if by_aging:
            key = aging_key(wanted, segments)
            hits = [r for r in rows if key is not None and aging_key(str(r.get("label") or ""), segments) == key]
        else:
            hits = [r for r in rows if _norm(r.get("label")) == _norm(wanted)]
        if len(hits) == 1:
            return (category, str(hits[0].get("rowId"))), ""
        what = {"individual": "单项计提", "aging": "账龄组合", "customer-type": "客户类型组合"}[category]
        if not hits:
            if by_aging:
                key = aging_key(wanted, segments)
                if key is None:
                    return None, f"分录的账龄段「{wanted}」不在项目账龄配置里"
                wanted = next(str(s[1]) for s in segments if str(s[0]) == key)
            return (category, f"{INSERT}{wanted}"), ""  # 没有这个子行 ⇒ 由 plan 动态插行
        return None, f"D2-3「{what}」有多行「{wanted}」，请在 D2-3「带入调整」选具体行"

    if dims.get("counterparty"):
        return one("individual", dims["counterparty"])
    if dims.get("aging"):
        return one("aging", dims["aging"], by_aging=True)
    if dims.get("category"):
        return one("customer-type", dims["category"])
    category = _CLASS.get(_norm(dims.get("classification")))
    if category:
        if any(r.get("isSubRow") for r in tables[category]):
            return None, f"D2-3「{dims['classification']}」有子行，分录还要写往来单位 / 账龄段 / 客户类型才能定到具体行"
        fixed = next((r for r in tables[category] if r.get("isFixed")), None)
        if fixed is not None:
            return (category, str(fixed.get("rowId"))), ""
    return None, "坏账准备调整没带往来单位 / 账龄段 / 计提方式维度，后端不猜，请在分录里填维度或在 D2-3「带入调整」选目标行"


def plan(remarks: Mapping[str, Any], groups: list[dict[str, Any]],
         segments: Sequence[Sequence[Any]] = ()) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """``({要写的条目: 新值}, 逐组结果)``；纯函数。``groups`` 的净额是 Σ借 − Σ贷（与 1122 同一读法），这里取反。"""
    tables: dict[str, list[dict[str, Any]]] = {}
    for category, item in ITEMS.items():
        rows = _parse(remarks.get(item))
        if rows is None:
            return {}, [{"status": "skipped", "reason": f"{item} 不是合法的行数组"}]
        tables[category] = rows
    if not any(tables.values()):
        return {}, ([{"status": "skipped", "reason": "D2-3 还没有行"}] if groups else [])
    by_key = {f"{c}:{r.get('rowId')}": r for c, rows in tables.items() for r in rows if r.get("rowId")}
    try:
        old_ledger = json.loads(remarks.get(LEDGER_ITEM) or "{}")
    except (TypeError, ValueError):
        old_ledger = {}
    old_ledger = old_ledger if isinstance(old_ledger, dict) else {}
    ledger = {k: v for k, v in old_ledger.items() if not str(k).startswith("_") and isinstance(v, dict)}
    cells = {k: v for k, v in (old_ledger.get(CELLS_KEY) or {}).items() if isinstance(v, list) and len(v) == 2}
    deltas: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    results: list[dict[str, Any]] = []
    for key, (before, after) in list(cells.items()):
        row_key, _, field = key.partition("|")
        row = by_key.get(row_key)
        if row is None:
            cells.pop(key)
            continue
        current = round(parse_num(row.get(field)), 2)
        if abs(current - float(after)) < TOLERANCE:
            continue
        if abs(current - float(before)) < TOLERANCE:
            deltas[row_key][field] += float(after) - float(before)
            results.append({"rowKey": row_key, "field": field, "status": "restored",
                            "reason": "D2-3 被旧页面保存覆盖，已重新补上已审批调整"})
        else:
            cells.pop(key)
    credit_groups = [{**g, "net": -g["net"], "parts": [{**p, "net": -p["net"]} for p in group_parts(g)]} for g in groups]
    live = {g["group_id"]: g for g in credit_groups}
    drop_if_empty: set[str] = set()
    touched: set[str] = set()
    for gid, entry in list(ledger.items()):
        if entry.get("by") != "backend":
            continue
        g = live.get(gid)
        present = entry_targets_present(entry, by_key)
        if g is not None and g["type"] == entry.get("type") and ledger_entry_current(entry, g) and present:
            continue
        for part in entry_parts(entry):
            deltas[str(part.get("rowKey"))][str(part.get("field"))] -= float(part.get("amount") or 0)
        ledger.pop(gid)
        drop_if_empty.update(entry.get("inserted") or [])
        results.append({"group_id": gid, "status": "reverted", **({} if present else {"reason": TARGETS_GONE})})
    own: dict[tuple[str, str], float] = defaultdict(float)
    for e in old_ledger.values():
        if isinstance(e, dict) and e.get("by") == "backend":
            for p in entry_parts(e):
                own[(str(p.get("rowKey")), str(p.get("field")))] += float(p.get("amount") or 0)
    for gid, g in live.items():
        if gid in ledger:
            continue
        field = _FIELD[g["type"]]
        writes: list[dict[str, Any]] = []
        failure = None
        inserted_now: list[str] = []
        for part in group_parts(g):
            target, reason = _target(part, tables, segments)
            if target is None:
                failure = reason
                break
            if target[1].startswith(INSERT):  # D2-3 该区没有这个子行 ⇒ 插到小计行前
                rows = tables[target[0]]
                fixed = next((r for r in rows if r.get("isFixed")), None)
                if (not any(r.get("isSubRow") for r in rows) and fixed is not None
                        and any(abs(parse_num(fixed.get(f))) >= TOLERANCE for f in NUMERIC_FIELDS)):
                    # 该区只录了小计：插子行后小计改按子行求和，会冲掉已录的小计
                    failure = (f"D2-3「{fixed.get('label')}」只录了小计、没有子行，插子行会改掉小计，"
                               "请先在 D2-3 按子行录入或在「带入调整」选小计行")
                    break
                row = new_sub_row(target[0], target[1][len(INSERT):])
                fixed_at = next((i for i, r in enumerate(rows) if r.get("isFixed")), len(rows))
                rows.insert(fixed_at, row)
                target = (target[0], row["rowId"])
                by_key[f"{target[0]}:{row['rowId']}"] = row
                inserted_now.append(f"{target[0]}:{row['rowId']}")
            row_key = f"{target[0]}:{target[1]}"
            if abs(round(parse_num(by_key[row_key].get(field)), 2) - own[(row_key, field)]) >= TOLERANCE:
                failure = f"D2-3「{by_key[row_key].get('label')}」已录{g['type'].upper()}，可能已含此调整，请人工核对后用「带入调整」"
                break
            writes.append({"rowKey": row_key, "field": field, "amount": part["net"]})
        if failure is not None:
            for key in inserted_now:
                _drop(tables, by_key, key)
            results.append({"group_id": gid, "no": g.get("no"), "status": "skipped", "reason": failure})
            continue
        for w in writes:
            deltas[w["rowKey"]][w["field"]] += w["amount"]
        ledger[gid] = {"by": "backend", "type": g["type"], "amount": g["net"], "sig": parts_signature(g),
                       "parts": writes, "field": field, **({"inserted": inserted_now} if inserted_now else {})}
        touched.update(k.partition(":")[0] for k in inserted_now)
        results.append({"group_id": gid, "no": g.get("no"), "status": "applied", "field": field, "amount": g["net"],
                        "targets": [by_key[w["rowKey"]].get("label") for w in writes], "by": "dims",
                        **({"inserted": [by_key[k].get("label") for k in inserted_now]} if inserted_now else {})})
    for row_key, fields in deltas.items():
        row = by_key.get(row_key)
        if row is None:
            continue
        for field, delta in fields.items():
            if abs(delta) < TOLERANCE:
                continue
            before = round(parse_num(row.get(field)), 2)
            row[field] = round(before + delta, 2)
            cells[f"{row_key}|{field}"] = [before, row[field]]
            touched.add(row_key.partition(":")[0])
        recalc_row(row)
    live_inserted = {k for e in ledger.values() for k in (e.get("inserted") or [])}
    for key in drop_if_empty - live_inserted:
        row = by_key.get(key)
        if row is not None and row.get(INSERTED_MARK) == "adjustment" and all(
                abs(parse_num(row.get(f))) < TOLERANCE for f in NUMERIC_FIELDS):
            _drop(tables, by_key, key)
            for cell in [c for c in cells if c.startswith(f"{key}|")]:
                cells.pop(cell)
            touched.add(key.partition(":")[0])
    writes_out: dict[str, str] = {}
    for category in touched:
        recalc_fixed(tables[category])
        writes_out[ITEMS[category]] = json.dumps(tables[category], ensure_ascii=False)
    new_ledger = dict(sorted(ledger.items()))
    if cells:
        new_ledger[CELLS_KEY] = dict(sorted(cells.items()))
    if new_ledger != old_ledger:
        writes_out[LEDGER_ITEM] = json.dumps(new_ledger, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return writes_out, results

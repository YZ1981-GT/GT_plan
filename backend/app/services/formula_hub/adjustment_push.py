"""已审批调整分录 → 通用关联底稿审定表行的 AJE / RJE（spec adjustment-detail-dimensions）。

适用 ``wp_table_linkage.json`` 里登记了 ``adjustment_push`` 的通用关联底稿（审定表按明细分组成行，如 H1 / I1 按资产类别）：

* 科目码前缀 → 审定表块（如 1601 原值 / 1602 累计折旧 / 1603 减值）与方向（资产借方为正、备抵贷方为正）；
* 分录行的「类别」维度经该底稿同一归一化器（H1 ``fa_category``）对上审定表行的类别；审定表没有这一类 ⇒ **动态插一行**
  （行模板同关联补行，明细里也没有这类时标 ``detailMissing``）；没带类别维度 ⇒ 不分配、写明原因（不猜）；
* 组内各维度部分分别定目标，有一部分定不了整组不带入；
* 台账 ``{底稿}-adj-central-applied``（与 D1 / D2 同形：``by / type / amount / sig / parts`` + 写入检查点 ``_cells``）：
  已在台账的组不再带入，撤回 / 金额或维度变化按 ``parts`` 冲回，手工带入（``by=manual``）的组不动，
  页面拿旧数据整批保存冲回写前值 ⇒ 补回；冲回后插的行全为 0 ⇒ 删掉。
"""
from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Mapping
from typing import Any

from app.services.formula_hub.d1_adjustment_bringin import (TARGETS_GONE, entry_parts, entry_targets_present,
                                                             group_parts, ledger_entry_current, parts_signature)

CELLS_KEY = "_cells"
TOLERANCE = 0.005
INSERTED_MARK = "insertedBy"


def ledger_item(wp_code: str) -> str:
    return f"{wp_code}-adj-central-applied"


def _num(value: Any) -> float:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return 0.0
    return n if n == n else 0.0


def _r2(value: float) -> float:
    return round(value + 0.0, 2)


def _block_for(push: Mapping[str, Any], code: str) -> Mapping[str, Any] | None:
    """科目码最长前缀命中的块配置 ``{item_id, direction}``。"""
    best = None
    for prefix, cfg in (push.get("accounts") or {}).items():
        if str(code).startswith(prefix) and (best is None or len(prefix) > len(best[0])):
            best = (prefix, cfg)
    return best[1] if best else None


def plan(entry: Mapping[str, Any], blocks_rows: dict[str, list[dict[str, Any]]], ledger_raw: Any,
         groups_by_prefix: Mapping[str, list[dict[str, Any]]],
         normalize) -> tuple[dict[str, list[dict[str, Any]]], str | None, list[dict[str, Any]]]:
    """``({审定表块条目: 新行}（只含改了的块）, 新台账或 None, 逐组结果)``；纯函数，不改入参。

    ``blocks_rows`` = 关联后的各块行；``groups_by_prefix`` = ``{科目前缀: load_approved_groups 结果}``（净额 Σ借 − Σ贷）。
    """
    push = entry["adjustment_push"]
    fields = push.get("fields") or {"aje": "aje", "rje": "rje"}
    derive = entry.get("derive") or {}
    tables = {item: [dict(r) for r in rows] for item, rows in blocks_rows.items()}
    by_key = {f"{item}:{r.get('rowId')}": r for item, rows in tables.items() for r in rows if r.get("rowId")}
    try:
        old_ledger = json.loads(ledger_raw) if isinstance(ledger_raw, str) and ledger_raw else {}
    except ValueError:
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
        current = _r2(_num(row.get(field)))
        if abs(current - float(after)) < TOLERANCE:
            continue
        if abs(current - float(before)) < TOLERANCE:
            deltas[row_key][field] += float(after) - float(before)
            results.append({"rowKey": row_key, "field": field, "status": "restored",
                            "reason": "审定表被旧页面保存覆盖，已重新补上已审批调整"})
        else:
            cells.pop(key)
    # 各科目块的分录组，金额换成该块方向（资产借方为正；备抵 / 负债贷方为正）
    live: dict[str, dict[str, Any]] = {}
    for prefix, groups in groups_by_prefix.items():
        cfg = (push.get("accounts") or {}).get(prefix)
        if cfg is None:
            continue
        sign = -1.0 if cfg.get("direction") == "credit" else 1.0
        for g in groups:
            # 一笔分录可同时动原值与累计折旧（处置）⇒ 台账键带科目前缀，各块分别记
            gid = f"{g['group_id']}@{prefix}" if len(push.get("accounts") or {}) > 1 else g["group_id"]
            live[gid] = {**g, "group_id": gid, "net": sign * g["net"], "_item": cfg["item_id"],
                         "parts": [{**p, "net": sign * p["net"]} for p in group_parts(g)]}
    drop_if_empty: set[str] = set()
    for gid, e in list(ledger.items()):
        if e.get("by") != "backend":
            continue
        g = live.get(gid)
        present = entry_targets_present(e, by_key)
        if g is not None and g["type"] == e.get("type") and ledger_entry_current(e, g) and present:
            continue
        for p in entry_parts(e):
            deltas[str(p.get("rowKey"))][str(p.get("field"))] -= float(p.get("amount") or 0)
        ledger.pop(gid)
        drop_if_empty.update(e.get("inserted") or [])
        results.append({"group_id": gid, "status": "reverted", **({} if present else {"reason": TARGETS_GONE})})
    own: dict[tuple[str, str], float] = defaultdict(float)
    for e in old_ledger.values():
        if isinstance(e, dict) and e.get("by") == "backend":
            for p in entry_parts(e):
                own[(str(p.get("rowKey")), str(p.get("field")))] += float(p.get("amount") or 0)
    touched: set[str] = set()
    for gid, g in live.items():
        if gid in ledger:
            continue
        item, field = g["_item"], fields[g["type"]]
        rows = tables.setdefault(item, [])
        writes, inserted_now, failure = [], [], None
        for part in group_parts(g):
            wanted = str((part.get("dims") or {}).get("category") or "").strip()
            if not wanted:
                failure = f"分录行没带{push.get('dim_label') or '类别'}维度，后端不猜，请在分录里填写或在审定表「带入调整」选目标行"
                break
            group = normalize(wanted)
            hits = [r for r in rows if not r.get("isSubtotal") and normalize(r.get("category")) == group]
            if len(hits) > 1:
                failure = f"审定表「{group}」有多行，请在审定表「带入调整」选具体行"
                break
            if not hits:  # 审定表没有这一类 ⇒ 插一行（插在第一行小计前，同关联补行）
                row = {**entry["row_template"], "rowId": f"{push['row_id_prefix'][item]}{group}", "category": group,
                       "detailMissing": True, INSERTED_MARK: "adjustment"}
                at = next((i for i, r in enumerate(rows) if r.get("isSubtotal")), len(rows))
                rows.insert(at, row)
                by_key[f"{item}:{row['rowId']}"] = row
                inserted_now.append(f"{item}:{row['rowId']}")
                hits = [row]
            row_key = f"{item}:{hits[0].get('rowId')}"
            if abs(_r2(_num(hits[0].get(field))) - own[(row_key, field)]) >= TOLERANCE:
                failure = f"审定表「{group}」已录{g['type'].upper()}，可能已含此调整，请人工核对后用「带入调整」"
                break
            writes.append({"rowKey": row_key, "field": field, "amount": part["net"]})
        if failure is not None:
            for key in inserted_now:
                row = by_key.pop(key)
                rows.remove(row)
            results.append({"group_id": gid, "no": g.get("no"), "status": "skipped", "reason": failure})
            continue
        for w in writes:
            deltas[w["rowKey"]][w["field"]] += w["amount"]
        touched.add(item)
        ledger[gid] = {"by": "backend", "type": g["type"], "amount": g["net"], "sig": parts_signature(g),
                       "parts": writes, **({"inserted": inserted_now} if inserted_now else {})}
        results.append({"group_id": gid, "no": g.get("no"), "status": "applied", "amount": g["net"], "by": "dims",
                        "targets": [by_key[w["rowKey"]].get("category") for w in writes],
                        **({"inserted": [by_key[k].get("category") for k in inserted_now]} if inserted_now else {})})
    for row_key, fs in deltas.items():
        row = by_key.get(row_key)
        if row is None:
            continue
        for field, delta in fs.items():
            if abs(delta) < TOLERANCE:
                continue
            before = _r2(_num(row.get(field)))
            row[field] = _r2(before + delta)
            cells[f"{row_key}|{field}"] = [before, row[field]]
            touched.add(row_key.partition(":")[0])
        for target, parts in derive.items():
            row[target] = _r2(sum(_num(row.get(p)) for p in parts))
    live_inserted = {k for e in ledger.values() for k in (e.get("inserted") or [])}
    for key in drop_if_empty - live_inserted:
        row = by_key.get(key)
        if row is not None and row.get(INSERTED_MARK) == "adjustment" and all(
                abs(_num(row.get(f))) < TOLERANCE for f in entry["row_template"] if isinstance(entry["row_template"][f], (int, float))
                and not isinstance(entry["row_template"][f], bool)):
            item = key.partition(":")[0]
            tables[item].remove(row)
            by_key.pop(key)
            for cell in [c for c in cells if c.startswith(f"{key}|")]:
                cells.pop(cell)
            touched.add(item)
    new_ledger = dict(sorted(ledger.items()))
    if cells:
        new_ledger[CELLS_KEY] = dict(sorted(cells.items()))
    ledger_out = None if new_ledger == old_ledger else json.dumps(new_ledger, ensure_ascii=False, sort_keys=True,
                                                                   separators=(",", ":"))
    return {item: tables[item] for item in touched}, ledger_out, results

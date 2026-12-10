"""D1：已审批的集中调整分录 → 审定表 D1-1 原值区 AJE / RJE（spec formula-hub-data-chain-closure R5）。

前端审定表「带入调整」弹窗由人手工把调整分录分配到票据种类行；不打开页面，审定表就一直不含已审批调整，
与试算表（已含 AJE）对不上。本模块在后端做**分配无歧义**的那部分，规则：

* 只取已审批（``review_status = approved``）、未删除、命中应收票据原值科目（标准码 ``1121`` 前缀）的分录组；
  净额 = Σ借 − Σ贷（与前端 ``useAdjudicationAdjustmentPull`` direction=debit 同口径）；
* 目标票据种类：分录科目名里点名了银行 / 商业承兑等种类且审定表有该行 ⇒ 该行；否则审定表只有一个有余额的种类
  ⇒ 该行；都不满足 ⇒ 不分配，留给「带入调整」手工处理（结果里写明原因）；
* D1-2 该种类已录了同类调整（AJE / RJE 列非零）⇒ 不分配（调整可能已在明细里，避免重复）；
* 写法与「带入调整」相同：目标格 = 当前值 + 净额（逐格四态下即人工覆盖，明细再变也不冲掉它）；
* 台账 ``D1-adj-central-applied`` 记每个已带入的分录组（``by=manual`` 前端手工带入 / ``by=backend`` 本模块）：
  已在台账的组不再带入；本模块带入的组被撤回审批或金额变了，按差额冲回 / 补足。手工带入的组不动。
"""
from __future__ import annotations

import json
import uuid
from collections import defaultdict
from typing import Any

import sqlalchemy as sa

from app.services.formula_hub import linkage_d1 as m

LEDGER_KEY = "D1-adj-central-applied"
GROSS_PREFIX = "1121"
_FIELD = {"aje": "current-aje", "rje": "current-rje"}
_DETAIL_FIELD = {"aje": "currentAje", "rje": "currentRje"}


async def load_approved_groups(db, project_id: uuid.UUID, year: int, prefix: str = GROSS_PREFIX) -> list[dict[str, Any]]:
    """已审批分录组中命中原值科目的部分：``[{group_id, type, net, names, descriptions, no}]``（``no`` = 分录编号）。

    ``prefix`` = 科目码前缀（D1 应收票据 1121；D2 应收账款 1122 也用这个函数）。
    """
    rows = (await db.execute(sa.text(
        "SELECT entry_group_id, adjustment_type, account_code, account_name, debit_amount, credit_amount, adjustment_no, "
        "description FROM adjustments WHERE project_id = :p AND year = :y AND is_deleted = false "
        "AND review_status = 'approved' AND account_code LIKE :prefix"
    ).bindparams(sa.bindparam("p", type_=sa.Uuid)),  # 按 Uuid 绑定：PG 原生、SQLite 存 32 位十六进制都对得上
        {"p": project_id if isinstance(project_id, uuid.UUID) else uuid.UUID(str(project_id)), "y": year,
         "prefix": f"{prefix}%"})).all()
    groups: dict[str, dict[str, Any]] = {}
    for gid, typ, _code, name, debit, credit, no, desc in rows:
        g = groups.setdefault(str(gid), {"group_id": str(gid), "type": "rje" if str(getattr(typ, "value", typ)).lower() == "rje" else "aje",
                                         "net": 0.0, "names": [], "descriptions": [], "no": str(no or "")})
        g["net"] += float(debit or 0) - float(credit or 0)
        if name:
            g["names"].append(str(name))
        if desc and str(desc) not in g["descriptions"]:
            g["descriptions"].append(str(desc))
    return [{**g, "net": round(g["net"], 2)} for g in groups.values() if abs(g["net"]) > 0.005]


#: 台账里的写入检查点 ``{"rowKey|field": [写前值, 写后值]}``（键以 ``_`` 开头，不是分录组）
CELLS_KEY = "_cells"


def read_ledger(responses: m.Responses, *, with_cells: bool = False) -> dict[str, Any]:
    """分录组台账；``with_cells=True`` 时连同写入检查点（``_cells``）一起返回。"""
    raw = (responses.get(LEDGER_KEY) or {}).get("remark")
    try:
        data = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        data = {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, Any] = {str(k): v for k, v in data.items() if isinstance(v, dict) and not str(k).startswith("_")}
    cells = data.get(CELLS_KEY)
    if with_cells and isinstance(cells, dict):
        out[CELLS_KEY] = {str(k): v for k, v in cells.items() if isinstance(v, list) and len(v) == 2}
    return out


def _restore_lost_writes(responses: m.Responses, cells: dict[str, list], deltas, results) -> dict[str, list]:
    """页面拿旧数据整批保存会把后端刚带入的格冲回写前值（审定表保存不带版本校验）：

    现值 = 写后值 ⇒ 正常；现值 = 写前值 ⇒ 被旧页面冲掉，重新补上差额；都不是 ⇒ 有人改过，接受并不再跟踪。
    """
    rows = {r["rowId"]: r for r in m.read_adj_rows(responses)}
    kept: dict[str, list] = {}
    for key, (before, after) in cells.items():
        row_key, _, field = key.partition("|")
        if row_key not in rows:
            continue
        current = m.read_field_with_fallback(rows[row_key], responses, field)
        if m._eq(current, m._num_or_none(after)):
            kept[key] = [before, after]
        elif m._eq(current, m._num_or_none(before)):
            deltas[row_key][field] += m._n(after) - m._n(before)
            kept[key] = [before, after]
            results.append({"rowKey": row_key, "field": field, "status": "restored",
                            "reason": "审定表被旧页面保存覆盖，已重新补上已审批调整"})
    return kept


def _target_slug(group: dict[str, Any], categories: list[dict[str, Any]], with_balance: list[str]) -> tuple[str | None, str]:
    text = " ".join(group["names"])
    for c in categories:
        label = c["label"].replace("汇票", "")
        if c["slug"] in with_balance and label and label in text:
            return c["slug"], ""
    if len(with_balance) == 1:
        return with_balance[0], ""
    return None, "审定表有多个票据种类，分录未写明种类，请在审定表「带入调整」手工分配"


def plan(responses: m.Responses, groups: list[dict[str, Any]]) -> tuple[dict[str, dict[str, float]], dict, list[dict]]:
    """返回 ``({rowKey: {field: 差额}}, 新台账, 逐组结果)``；纯函数。"""
    ledger = read_ledger(responses, with_cells=True)
    cells = ledger.pop(CELLS_KEY, {})
    categories = m.read_categories(responses)
    amounts = m.read_category_amounts(responses)
    with_balance = [c["slug"] for c in categories
                    if c["slug"] in amounts and any(abs(amounts[c["slug"]][k]) > 0.005
                                                    for k in ("priorUnadjusted", "currentUnadjusted"))]
    detail_rows = m._json_array(responses, m.CAT_ROWS_KEY)
    deltas: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    new_ledger = dict(ledger)
    results: list[dict] = []
    live = {g["group_id"]: g for g in groups}
    cells = _restore_lost_writes(responses, cells, deltas, results)
    for gid, entry in ledger.items():  # 本模块带入过的组：撤回或金额变化 ⇒ 冲回旧额
        if entry.get("by") != "backend":
            continue
        g = live.get(gid)
        if g is not None and g["type"] == entry.get("type") and abs(g["net"] - float(entry.get("amount") or 0)) <= 0.005:
            continue
        deltas[entry["rowKey"]][entry["field"]] -= float(entry.get("amount") or 0)
        new_ledger.pop(gid)
        results.append({"group_id": gid, "status": "reverted", "rowKey": entry["rowKey"]})
    for gid, g in live.items():
        if gid in new_ledger:
            continue
        slug, reason = _target_slug(g, categories, with_balance)
        if slug is None:
            results.append({"group_id": gid, "status": "skipped", "reason": reason})
            continue
        dup = [r for r in detail_rows if isinstance(r, dict) and m.category_slug(m._js_str(r.get("rowId")), m._js_str(r.get("category"))) == slug
               and abs(m._n(r.get(_DETAIL_FIELD[g["type"]]))) > 0.005]
        if dup:
            results.append({"group_id": gid, "status": "skipped",
                            "reason": f"D1-2 该票据种类已录{g['type'].upper()}，可能已含此调整，请人工核对后用「带入调整」"})
            continue
        row_key, field = f"gross-{slug}", _FIELD[g["type"]]
        deltas[row_key][field] += g["net"]
        new_ledger[gid] = {"by": "backend", "rowKey": row_key, "field": field, "type": g["type"], "amount": g["net"]}
        results.append({"group_id": gid, "status": "applied", "rowKey": row_key, "field": field, "amount": g["net"]})
    clean = {k: {f: round(v, 2) for f, v in fs.items() if abs(v) > 0.005} for k, fs in deltas.items()}
    clean = {k: v for k, v in clean.items() if v}
    rows = {r["rowId"]: r for r in m.read_adj_rows(responses)}
    for row_key, fields in clean.items():  # 本次要写的格记检查点（写前值 → 写后值）
        for field, delta in fields.items():
            before = round(m.read_field_with_fallback(rows.get(row_key), responses, field), 2)
            cells[f"{row_key}|{field}"] = [before, round(before + delta, 2)]
    if cells:
        new_ledger[CELLS_KEY] = dict(sorted(cells.items()))
    return clean, new_ledger, results


def apply_deltas(responses: m.Responses, deltas: dict[str, dict[str, float]]) -> str | None:
    """把差额加到审定表行（目标格 = 当前值 + 差额）；行不存在时跳过。返回新的 ``D1-adj-rows`` 或 None。"""
    if not deltas:
        return None
    rows = m.read_adj_rows(responses)
    by_id = {r["rowId"]: r for r in rows}
    changed = False
    for row_key, fields in deltas.items():
        row = by_id.get(row_key)
        if row is None:  # 理论上不会（只分配到 D1-2 有余额的种类，同步已建行）；兜底补行，免得台账记了却没写
            row = {"rowId": row_key, "label": "", "source": "manual"}
            rows.append(row)
            by_id[row_key] = row
        for field, delta in fields.items():
            row[field] = round(m.read_field_with_fallback(row, responses, field) + delta, 2)
            changed = True
    return m.serialize_rows(rows, responses) if changed else None

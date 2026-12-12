"""已审批的集中调整分录 → 明细表行的调整列（通用件；D2-2 / D3-2 / D4-2 / D4-3 共用）。

审定表的调整列由明细按分类 SUMIF 现算，所以调整要落到明细行上，审定表、附注才跟着变（spec formula-hub-data-chain-closure
§8.11、adjustment-detail-dimensions、d3-d4-formula-hub-linkage §3.2 / §4.2）：

* 只取已审批、未删除、命中科目前缀的分录组；分录组按分录行的明细维度拆成若干部分（同维度的行合并），各部分净额
  = Σ借 − Σ贷（``spec.sign = -1`` 的贷方科目取相反数），分别定目标；组内有一部分定不了，整组不带入；
* 目标行：分录行带了行名维度（``spec.name_dim``）⇒ 按它在明细精确找，没有就**动态插一行**（分类取分录的
  ``spec.class_dim`` 维度；冲回后该行全为 0 自动删掉）；没带维度才按科目名 / 摘要猜（猜的从不插行）——写到的行名恰好
  一个（被别的命中名包含的短名不算）⇒ 该行；明细只有一行 ⇒ 该行；
* 「账龄段」维度（``spec.aging_field`` 非空时）⇒ 同时把金额加到该行这一段的审定账龄；
* 该行名在明细里有多行、或该行已录了同类调整 ⇒ 不分配（避免重复）；
* 写法：目标格 = 当前值 + 净额，按 ``spec.recalc`` 重算该行；
* 台账（``{分录组: {by, parts:[{rowKey, field, amount}], sig, …}}`` + 写入检查点 ``_cells``）：已在台账的组不再带入；
  本模块带入的组被撤回审批、金额或维度变了，按 ``parts`` 冲回；手工带入的组不动；页面拿旧数据整批保存把带入的格冲回
  写前值 ⇒ 重新补上。
"""
from __future__ import annotations

import json
import uuid
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.services.adjustment_detail_dims import aging_key
from app.services.formula_hub.d1_adjustment_bringin import (TARGETS_GONE, entry_parts, entry_targets_present,
                                                             group_parts, ledger_entry_current, parts_signature)
from app.services.formula_hub.d2_adjudication import TOLERANCE, parse_num

CELLS_KEY = "_cells"
INSERTED_MARK = "insertedBy"


@dataclass(frozen=True)
class BringinSpec:
    detail_item: str
    ledger_item: str
    #: 行名字段（customerName / product / item）
    name_field: str
    #: 调整类型 → 明细列；类型不在表里 ⇒ 该组不带入（``unsupported_reason``）
    field_by_type: Mapping[str, str]
    #: ``(序号, 行名, 维度) → 新行``
    new_row: Callable[[int, str, Mapping[str, Any]], dict[str, Any]]
    recalc: Callable[[dict[str, Any]], dict[str, Any]]
    #: 判断「调整插的行冲回后是否全空」的金额列（含嵌套账龄框名）
    amount_fields: tuple[str, ...]
    aging_boxes: tuple[str, ...] = ()
    #: 明细表名（原因文案）、审定表名
    detail_label: str = ""
    adjudication_label: str = ""
    #: 行名维度键 / 中文名
    name_dim: str = "counterparty"
    #: 行名的中文叫法（客户 / 产品）与分录维度的中文名（往来单位 / 收入类别）
    name_label: str = "客户"
    dim_label: str = "往来单位"
    #: 账龄段写到哪个嵌套框（空 = 不处理账龄段）
    aging_field: str = ""
    aging_hint: str = ""
    #: 插行后检查的分类列（审定表按它 SUMIF；插行时由 ``new_row`` 从维度取值）
    class_field: str = ""
    #: 插的行没有分类时的提示（``{names}`` = 行名，顿号连接）
    class_missing_hint: str = ""
    #: 净额方向：1 = Σ借 − Σ贷（资产类），-1 = Σ贷 − Σ借（负债 / 收入类）
    sign: int = 1
    unsupported_reason: str = ""


def read_ledger(raw: Any) -> dict[str, Any]:
    try:
        data = json.loads(raw) if isinstance(raw, str) and raw else {}
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def get_field(row: Mapping[str, Any], field: str) -> float:
    """``currentAje`` 或嵌套账龄格 ``agingAudited.within1``。"""
    if "." in field:
        top, _, key = field.partition(".")
        box = row.get(top)
        return round(parse_num(box.get(key)), 2) if isinstance(box, dict) else 0.0
    return round(parse_num(row.get(field)), 2)


def set_field(row: dict[str, Any], field: str, value: float) -> None:
    if "." in field:
        top, _, key = field.partition(".")
        box = row.get(top)
        row[top] = box = dict(box) if isinstance(box, dict) else {}
        box[key] = round(value, 2)
    else:
        row[field] = round(value, 2)


def _index(rows: list, name_field: str) -> dict[str, list[int]]:
    names: dict[str, list[int]] = {}
    for i, r in enumerate(rows):
        if isinstance(r, dict) and str(r.get(name_field) or "").strip():
            names.setdefault(str(r.get(name_field)).strip(), []).append(i)
    return names


def _drop_row(spec: BringinSpec, rows: list, by_id: dict, names: dict, row_id: str) -> None:
    row = by_id.pop(row_id, None)
    if row is None:
        return
    rows.remove(row)
    names.clear()
    names.update(_index(rows, spec.name_field))


def _empty_inserted(spec: BringinSpec, row: Mapping[str, Any]) -> bool:
    """调整插的行冲回后没有任何金额（也没人补录）⇒ 可以删掉。"""
    if row.get(INSERTED_MARK) != "adjustment":
        return False
    for f in spec.amount_fields:
        value = row.get(f)
        values = value if isinstance(value, list) else [value]  # D4-2 的 12 个月是数组
        if any(abs(parse_num(v)) >= TOLERANCE for v in values):
            return False
    boxes = [row.get(box) for box in spec.aging_boxes]
    return not any(abs(parse_num(v)) >= TOLERANCE for box in boxes if isinstance(box, dict) for v in box.values())


def _guess(spec: BringinSpec, text: str, names: Mapping[str, list[int]], row_count: int) -> tuple[str | None, str, str]:
    hits = [n for n in names if n and n in text]
    hits = [n for n in hits if not any(n != o and n in o for o in hits)]  # 「人民医院」被「阜阳市人民医院」包含 ⇒ 取长的
    if len(hits) == 1:
        return hits[0], "", "name"
    if not hits and row_count == 1:
        return next(iter(names)), "", "name"
    if len(hits) > 1:
        return None, (f"分录写到多个{spec.name_label}（{'、'.join(hits[:3])}），"
                      f"请在{spec.adjudication_label}「带入调整」选{spec.name_label}"), "name"
    return None, (f"分录行没带{spec.dim_label}、科目名 / 摘要也没写到 {spec.detail_label} 里的{spec.name_label}名，"
                  f"请在分录里填{spec.dim_label}或在{spec.adjudication_label}「带入调整」选{spec.name_label}"), "name"


def _target(spec: BringinSpec, part: Mapping[str, Any], group: Mapping[str, Any], names: Mapping[str, list[int]],
            row_count: int) -> tuple[str | None, str, str]:
    """``(行名或 None, 不分配的原因, 定位方式 dims | name)``。"""
    wanted = str((part.get("dims") or {}).get(spec.name_dim) or "").strip()
    if wanted:
        return wanted, "", "dims"  # 明细里没有这个行名 ⇒ 由 plan 动态插行
    text = " ".join([*part.get("names", []), *group.get("descriptions", [])])
    return _guess(spec, text, names, row_count)


def plan(spec: BringinSpec, remarks: Mapping[str, Any], groups: list[dict[str, Any]],
         segments: Sequence[Sequence[Any]] = ()) -> tuple[str | None, str | None, list[dict[str, Any]]]:
    """``(新明细行或 None, 新台账或 None, 逐组结果)``；纯函数。``segments`` = 项目账龄段 ``[(key, label, …)]``。"""
    try:
        rows = json.loads(remarks.get(spec.detail_item) or "[]")
    except (TypeError, ValueError):
        return None, None, [{"status": "skipped", "reason": f"{spec.detail_label} 明细不是合法 JSON"}]
    if not isinstance(rows, list):
        return None, None, [{"status": "skipped", "reason": f"{spec.detail_label} 明细不是行数组"}]
    rows = [dict(r) if isinstance(r, dict) else r for r in rows]
    by_id = {str(r.get("rowId")): r for r in rows if isinstance(r, dict) and r.get("rowId")}
    names = _index(rows, spec.name_field)
    old_ledger = read_ledger(remarks.get(spec.ledger_item))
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
        current = get_field(row, field)
        if abs(current - float(after)) < TOLERANCE:
            continue
        if abs(current - float(before)) < TOLERANCE:
            deltas[row_id][field] += float(after) - float(before)
            results.append({"rowId": row_id, "field": field, "status": "restored",
                            "reason": f"{spec.detail_label} 被旧页面保存覆盖，已重新补上已审批调整"})
        else:
            cells.pop(key)  # 有人改过：接受，不再跟踪
    live = {g["group_id"]: g for g in groups}
    drop_if_empty: set[str] = set()
    for gid, entry in list(ledger.items()):
        if entry.get("by") != "backend":
            continue
        g = live.get(gid)
        present = entry_targets_present(entry, by_id)
        if g is not None and g["type"] == entry.get("type") and ledger_entry_current(entry, g) and present:
            continue
        for part in entry_parts(entry):
            deltas[str(part.get("rowKey") or part.get("rowId"))][str(part.get("field"))] -= float(part.get("amount") or 0)
        ledger.pop(gid)
        drop_if_empty.update(entry.get("inserted") or [])
        results.append({"group_id": gid, "status": "reverted", "rowId": entry_parts(entry)[0].get("rowKey"),
                        **({} if present else {"reason": TARGETS_GONE})})
    own: dict[tuple[str, str], float] = defaultdict(float)  # 本模块带入的部分；其余非零 ⇒ 可能已含此调整
    for e in old_ledger.values():
        if isinstance(e, dict) and e.get("by") == "backend":
            for p in entry_parts(e):
                own[(str(p.get("rowKey") or p.get("rowId")), str(p.get("field")))] += float(p.get("amount") or 0)
    inserted_any = False
    for gid, g in live.items():
        if gid in ledger:
            continue
        field = spec.field_by_type.get(g["type"])
        if field is None:
            results.append({"group_id": gid, "no": g.get("no"), "status": "skipped", "reason": spec.unsupported_reason})
            continue
        writes: list[dict[str, Any]] = []
        failure: str | None = None
        how: set[str] = set()
        aging_missing = False
        inserted_now: list[str] = []
        for part in group_parts(g):
            net = spec.sign * float(part["net"])
            name, reason, by = _target(spec, part, g, names, len(rows))
            how.add(by)
            if name is None:
                failure = reason
                break
            if name not in names:  # 分录的行名在明细里还没有 ⇒ 动态插行（审定表按它的分类 SUMIF）
                row = spec.new_row(len(rows) + 1, name, part.get("dims") or {})
                row[INSERTED_MARK] = "adjustment"  # 只在冲回后全为 0 时据此删掉，别的逻辑不读
                spec.recalc(row)
                rows.append(row)
                by_id[row["rowId"]] = row
                names[name] = [len(rows) - 1]
                inserted_now.append(row["rowId"])
            if len(names[name]) > 1:
                failure = f"{spec.detail_label} 里「{name}」有多行，请在{spec.adjudication_label}「带入调整」选具体行"
                break
            row = rows[names[name][0]]
            row_id = str(row.get("rowId"))
            if abs(get_field(row, field) - own[(row_id, field)]) >= TOLERANCE:
                failure = (f"{spec.detail_label}「{name}」已录{g['type'].upper()}，可能已含此调整，"
                           "请人工核对后用「带入调整」")
                break
            writes.append({"rowKey": row_id, "field": field, "amount": round(net, 2), "name": name})
            seg_label = (part.get("dims") or {}).get("aging")
            if spec.aging_field and seg_label:
                key = aging_key(seg_label, segments)
                if key is None:
                    failure = f"分录的账龄段「{seg_label}」不在项目账龄配置里"
                    break
                writes.append({"rowKey": row_id, "field": f"{spec.aging_field}.{key}", "amount": round(net, 2),
                               "name": name})
            elif spec.aging_field:
                aging_missing = True
        if failure is not None:
            for row_id in inserted_now:  # 整组不带入 ⇒ 本组刚插的行也不要
                _drop_row(spec, rows, by_id, names, row_id)
            results.append({"group_id": gid, "no": g.get("no"), "status": "skipped", "reason": failure})
            continue
        for w in writes:
            deltas[w["rowKey"]][w["field"]] += w["amount"]
        inserted_any = inserted_any or bool(inserted_now)
        first = writes[0]
        amount = round(spec.sign * float(g["net"]), 2)
        ledger[gid] = {"by": "backend", "type": g["type"], "amount": g["net"], "sig": parts_signature(g),
                       "parts": [{k: w[k] for k in ("rowKey", "field", "amount")} for w in writes],
                       "rowId": first["rowKey"], "customer": first["name"], "field": field,
                       **({"inserted": inserted_now} if inserted_now else {})}
        hints = [spec.aging_hint] if aging_missing and spec.aging_hint else []
        if spec.class_field and spec.class_missing_hint:
            loose = [by_id[r][spec.name_field] for r in inserted_now if not by_id[r].get(spec.class_field)]
            if loose:
                hints.append(spec.class_missing_hint.format(names="、".join(loose)))
        results.append({"group_id": gid, "no": g.get("no"), "status": "applied", "customer": first["name"],
                        "field": field, "amount": amount, "by": "dims" if how == {"dims"} else "name",
                        **({"inserted": [by_id[r][spec.name_field] for r in inserted_now]} if inserted_now else {}),
                        **({"hint": "；".join(hints)} if hints else {})})
    changed = False
    for row_id, fields in deltas.items():
        row = by_id.get(row_id)
        if row is None:
            continue
        for field, delta in fields.items():
            if abs(delta) < TOLERANCE:
                continue
            before = get_field(row, field)
            set_field(row, field, before + delta)
            cells[f"{row_id}|{field}"] = [before, get_field(row, field)]
            changed = True
        spec.recalc(row)
    live_inserted = {r for e in ledger.values() for r in (e.get("inserted") or [])}
    for row_id in drop_if_empty - live_inserted:
        row = by_id.get(row_id)
        if row is not None and _empty_inserted(spec, row):
            _drop_row(spec, rows, by_id, names, row_id)
            for key in [k for k in cells if k.startswith(f"{row_id}|")]:
                cells.pop(key)
            changed = True
    if inserted_any:
        changed = True  # 本次新插的行（金额可能被同组冲抵为 0）也要落库
    new_ledger = dict(sorted(ledger.items()))
    if cells:
        new_ledger[CELLS_KEY] = dict(sorted(cells.items()))
    ledger_raw = None if new_ledger == old_ledger else json.dumps(new_ledger, ensure_ascii=False, sort_keys=True,
                                                                  separators=(",", ":"))
    return (json.dumps(rows, ensure_ascii=False) if changed else None), ledger_raw, results


def new_row_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"

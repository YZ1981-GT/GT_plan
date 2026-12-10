"""D2-2 明细表跟随四表（spec formula-hub-data-chain-closure §8.11）：统一刷新时按 1122 客户辅助余额重建四表列。

D2-2 每行有两类字段：四表列（期初未审 / 借方发生 / 贷方发生，来自 ``tb_aux_balance`` 按客户归集，与「从余额表导入」
同一共享件 ``aggregate_d_cycle_aux``）和人工列（信用风险组合方式、账龄、调整、函证、备注……）。整表替换会抹掉人工列，
所以按客户名逐行合并：

* 四表有、明细没有、也没落过种子的客户 ⇒ 新增一行（人工列空、账龄段全 0）；落过种子又不在明细里 ⇒ 是人删掉的，不补回；
* 明细这一行的四表列 = 本次四表 ⇒ 不动，记进种子记录；
* 明细这一行的四表列 = 上次落库的种子（没人改过）而四表变了 ⇒ 换成本次四表；
* 四表列与上次种子不同（有人手工改过）⇒ 不动，报告点名（手工优先）；
* 明细里有、四表已没有的客户：四表列仍等于上次种子 ⇒ 清 0（行与人工列保留，报告点名）；
* 同名客户在明细里有多行 ⇒ 不知道该改哪行，不动并点名。

改了四表列的行按模板公式重算派生列（期初审定 / 期末余额 / 期末未审 / 期末审定，与前端 ``recalcRow`` 同）。种子记录存
``D2-seed-meta``：``{客户名: [期初未审, 借方, 贷方]}``（按分取整）。账龄段不推断（平台不猜账龄），金额变了而账龄没跟上时
公式管理的账龄差额说明会点出来。
"""
from __future__ import annotations

import json
import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from app.services.formula_hub.d2_adjudication import DETAIL_ITEM, TOLERANCE, parse_num

SEED_META_ITEM = "D2-seed-meta"
FOUR_TABLE_FIELDS = ("priorUnadjusted", "debitOccurrence", "creditOccurrence")


def recalc_row(row: dict[str, Any]) -> dict[str, Any]:
    """前端 ``useD2Detail.recalcRow``：期末余额以期初未审起算（spec oo-formula-recompute-not-tamper R4）。"""
    row["priorAudited"] = parse_num(row.get("priorUnadjusted")) + parse_num(row.get("priorAje")) + parse_num(row.get("priorRje"))
    row["endBalance"] = (parse_num(row.get("priorUnadjusted")) + parse_num(row.get("debitOccurrence"))
                         - parse_num(row.get("creditOccurrence")))
    row["currentUnadjusted"] = row["endBalance"] + parse_num(row.get("reclassification"))
    row["currentAudited"] = row["currentUnadjusted"] + parse_num(row.get("currentAje")) + parse_num(row.get("currentRje"))
    return row


def _triple(values: Sequence[Any]) -> list[float]:
    return [round(parse_num(v), 2) for v in values]


def _same(a: Sequence[float], b: Sequence[float]) -> bool:
    return all(abs(x - y) < TOLERANCE for x, y in zip(a, b))


def empty_row(seq: int, name: str, segments: Sequence[Sequence[Any]]) -> dict[str, Any]:
    """前端 ``createEmptyRow`` 的形状（账龄三组按项目账龄段全 0）。"""
    aging = {str(s[0]): 0 for s in segments}
    return {
        "rowId": f"dr-seed-{uuid.uuid4().hex[:12]}", "seq": seq, "customerName": name, "companyCode": "",
        "relationType": "非关联方", "priorUnadjusted": 0, "priorAje": 0, "priorRje": 0, "priorAudited": 0,
        "agingPrior": dict(aging), "debitOccurrence": 0, "creditOccurrence": 0, "endBalance": 0, "reclassification": 0,
        "currentUnadjusted": 0, "agingCurrent": dict(aging), "currentAje": 0, "currentRje": 0, "currentAudited": 0,
        "agingAudited": dict(aging), "creditRiskClassification": "", "groupName": "", "isConfirmation": False,
        "postPayment": 0, "remark": "",
    }


def read_meta(raw: Any) -> dict[str, list[float]]:
    try:
        parsed = json.loads(raw) if isinstance(raw, str) and raw else {}
    except ValueError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    return {str(k): _triple(v) for k, v in parsed.items() if isinstance(v, list) and len(v) == 3}


def plan(rows_raw: Any, entries: Sequence[Any], meta_raw: Any,
         segments: Sequence[Sequence[Any]]) -> tuple[list[dict[str, Any]] | None, dict[str, list[float]], dict[str, Any]]:
    """``(新明细行或 None（不用改）, 新种子记录, 报告)``；``entries`` = ``AuxEntry``（aux_name / opening / debit / credit）。"""
    try:
        parsed = json.loads(rows_raw) if isinstance(rows_raw, str) and rows_raw else []
    except ValueError:
        return None, read_meta(meta_raw), {"skipped": "D2-2 明细不是合法 JSON，不跟随四表"}
    if not isinstance(parsed, list):
        return None, read_meta(meta_raw), {"skipped": "D2-2 明细不是行数组，不跟随四表"}
    rows = [dict(r) if isinstance(r, dict) else r for r in parsed]
    meta = read_meta(meta_raw)
    by_name: dict[str, list[int]] = {}
    for i, r in enumerate(rows):
        if isinstance(r, dict) and str(r.get("customerName") or "").strip():
            by_name.setdefault(str(r.get("customerName")).strip(), []).append(i)
    report: dict[str, Any] = {"added": [], "updated": [], "cleared": [], "manual": [], "duplicates": [], "deleted": []}
    new_meta: dict[str, list[float]] = {}
    changed = False
    fresh_names = set()
    for e in entries:
        name = str(e.aux_name or "").strip()
        if not name:
            continue
        fresh_names.add(name)
        fresh = _triple((e.opening, e.debit, e.credit))
        hits = by_name.get(name, [])
        if not hits and name in meta:
            # 上次落过种子、现在明细里没有 ⇒ 是人删掉的：不补回（种子记录保留，之后也不补）
            report["deleted"].append(name)
            new_meta[name] = meta[name]
            continue
        if not hits:
            row = empty_row(len(rows) + 1, name, segments)
            row.update(dict(zip(FOUR_TABLE_FIELDS, fresh)))
            rows.append(recalc_row(row))
            report["added"].append(name)
            new_meta[name], changed = fresh, True
            continue
        if len(hits) > 1:
            report["duplicates"].append(name)
            continue
        row = rows[hits[0]]
        current = _triple(row.get(f) for f in FOUR_TABLE_FIELDS)
        if _same(current, fresh):
            new_meta[name] = fresh
        elif name in meta and _same(current, meta[name]):
            row.update(dict(zip(FOUR_TABLE_FIELDS, fresh)))
            recalc_row(row)
            report["updated"].append(name)
            new_meta[name], changed = fresh, True
        else:
            report["manual"].append(name)
            if name in meta:
                new_meta[name] = meta[name]
    for name, idx in by_name.items():
        if name in fresh_names or name not in meta or len(idx) != 1:
            continue
        row = rows[idx[0]]
        if _same(_triple(row.get(f) for f in FOUR_TABLE_FIELDS), meta[name]) and any(abs(v) >= TOLERANCE for v in meta[name]):
            row.update(dict.fromkeys(FOUR_TABLE_FIELDS, 0))
            recalc_row(row)
            report["cleared"].append(name)
            changed = True
    return (rows if changed else None), new_meta, report


def report_text(report: Mapping[str, Any], total: int) -> str:
    """来源说明里的一句话：本次跟随四表的结果。"""
    if report.get("skipped"):
        return str(report["skipped"])
    parts = [f"按 1122 客户辅助余额归集 {total} 户"]
    for key, label in (("added", "新增"), ("updated", "更新"), ("cleared", "四表已无、清 0"),
                       ("manual", "手工改过未跟随"), ("duplicates", "同名多行未跟随"), ("deleted", "已在明细删除、不补回")):
        names = report.get(key) or []
        if names:
            shown = "、".join(names[:5]) + ("等" if len(names) > 5 else "")
            parts.append(f"{label} {len(names)} 户（{shown}）")
    if report.get("manual"):  # 首次跟随时与四表不一致的行也按手工算；要改回跟随，导入一次后行与四表一致即自动跟随
        parts.append("要让这些行重新跟随四表：在 D2-2 点「从余额表导入」并选「用余额表覆盖」")
    return "；".join(parts)


async def seed_detail(db, project_id: uuid.UUID, year: int, remarks: Mapping[str, Any],
                      segments: Sequence[Sequence[Any]]) -> tuple[dict[str, str], dict[str, Any] | None]:
    """跟随四表：返回 ``(要写的条目 {item: remark}, 报告或 None（没开 / 四表没数）)``。门控与 D1 种子相同（主开关 ∧ 子开关）。"""
    from app.core.config import settings
    from app.services.d_cycle_extraction.d_aux_import import aggregate_d_cycle_aux

    if not (getattr(settings, "D_CYCLE_FOUR_TABLE_EXTRACTION_ENABLED", False)
            and getattr(settings, "D_CYCLE_DETAIL_SEED_ENABLED", False)):
        return {}, None
    try:
        # 另开一个只读会话：共享件取数失败时会 rollback 整个会话（fail-open 设计给端点用），不能让它回滚刷新里的写入
        from sqlalchemy.ext.asyncio import AsyncSession

        bind = getattr(db, "bind", None)
        if bind is None:
            agg = await aggregate_d_cycle_aux(db, str(project_id), year, "D2")
        else:
            async with AsyncSession(bind) as side:
                agg = await aggregate_d_cycle_aux(side, str(project_id), year, "D2")
    except Exception as exc:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).warning("D2-2 跟随四表读取失败: %s", exc)
        return {}, {"skipped": "读取四表客户余额失败（已记日志），D2-2 本次不跟随", "entries": 0}
    if not agg.entries:
        return {}, {"skipped": f"四表没有可归集的客户余额（{agg.reason}），D2-2 不跟随", "entries": 0}
    rows, meta, report = plan(remarks.get(DETAIL_ITEM), agg.entries, remarks.get(SEED_META_ITEM), segments)
    report["entries"] = len(agg.entries)
    report["closing"] = round(sum(float(e.closing) for e in agg.entries), 2)
    writes: dict[str, str] = {}
    if rows is not None:
        writes[DETAIL_ITEM] = json.dumps(rows, ensure_ascii=False)
    if meta != read_meta(remarks.get(SEED_META_ITEM)):
        writes[SEED_META_ITEM] = json.dumps(meta, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return writes, report

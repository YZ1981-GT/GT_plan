"""D3-2 预收账款明细表跟随四表（spec d3-d4-formula-hub-linkage §3.2）：统一刷新时按 2203 客户辅助余额重建四表列。

合并规则见通用件 :mod:`detail_seed`；四表列 = 期初未审 E / 借方 M / 贷方 N（``aggregate_d_cycle_aux(…, "D3")``，与
「从余额表导入」同一共享件），改了四表列按模板重算 H / O / Q / T（贷方科目 O = E + N − M）。种子记录 ``D3-seed-meta``。
账龄段与款项性质不推断（平台不猜），缺了由审定表 / 来源记录点名。
"""
from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from app.services.formula_hub import detail_seed as core
from app.services.formula_hub.d3_adjudication import DETAIL_ITEM
from app.services.formula_push.js_compat import parse_num

SEED_META_ITEM = "D3-seed-meta"
FOUR_TABLE_FIELDS = ("priorUnadjusted", "debit", "credit")


def recalc_row(row: dict[str, Any]) -> dict[str, Any]:
    """前端 ``useD3Detail.recalcRowFormulas``：H = E + F + G，O = E + N − M，Q = O + P，T = Q + R + S。"""
    e = parse_num(row.get("priorUnadjusted"))
    row["priorAudited"] = e + parse_num(row.get("priorAdjustment")) + parse_num(row.get("priorReclass"))
    row["endBalance"] = e + parse_num(row.get("credit")) - parse_num(row.get("debit"))
    row["endUnadjusted"] = row["endBalance"] + parse_num(row.get("entityReclass"))
    row["endAudited"] = row["endUnadjusted"] + parse_num(row.get("endAje")) + parse_num(row.get("endRje"))
    return row


def empty_row(name: str, segments: Sequence[Sequence[Any]], prefix: str = "row-seed") -> dict[str, Any]:
    """前端 ``createEmptyRow`` 的形状（账龄两组按项目账龄段全 0）。"""
    aging = {str(s[0]): 0 for s in segments}
    return {
        "rowId": f"{prefix}-{uuid.uuid4().hex[:12]}", "customerName": name, "companyCode": "", "nature": "",
        "relationType": "非关联方", "priorUnadjusted": 0, "priorAdjustment": 0, "priorReclass": 0, "priorAudited": 0,
        "agingPrior": dict(aging), "debit": 0, "credit": 0, "endBalance": 0, "entityReclass": 0, "endUnadjusted": 0,
        "endAje": 0, "endRje": 0, "endAudited": 0, "agingAudited": dict(aging), "isConfirmed": "",
        "postPeriodSettlement": 0, "remark": "",
    }


def _write_four(row: dict[str, Any], values: Sequence[float]) -> None:
    row.update(dict(zip(FOUR_TABLE_FIELDS, values)))


def spec_for(segments: Sequence[Sequence[Any]]) -> core.SeedSpec:
    return core.SeedSpec(
        detail_item=DETAIL_ITEM, meta_item=SEED_META_ITEM, name_field="customerName",
        read_four=lambda r: [r.get(f) for f in FOUR_TABLE_FIELDS], write_four=_write_four,
        entry_four=lambda e: [e.opening, e.debit, e.credit], entry_name=lambda e: e.aux_name,
        empty_row=lambda _seq, name: empty_row(name, segments), recalc=recalc_row,
        detail_label="D3-2 ", source_label=" 2203 客户辅助余额",
        refollow_hint="要让这些行重新跟随四表：在 D3-2 点「从余额表导入」，导入后与四表一致的行自动跟随",
    )


def report_text(report: Mapping[str, Any], total: int) -> str:
    return core.report_text(spec_for(()), report, total)


async def seed_detail(db, project_id: uuid.UUID, year: int, remarks: Mapping[str, Any],
                      segments: Sequence[Sequence[Any]]) -> tuple[dict[str, str], dict[str, Any] | None]:
    """跟随四表：``(要写的条目, 报告或 None（没开）)``。门控同 D1 / D2。"""
    from app.services.d_cycle_extraction.d_aux_import import aggregate_d_cycle_aux

    if not core.enabled():
        return {}, None
    try:
        agg = await core.side_session_call(db, lambda s: aggregate_d_cycle_aux(s, str(project_id), year, "D3"))
    except Exception as exc:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).warning("D3-2 跟随四表读取失败: %s", exc)
        return {}, {"skipped": "读取四表客户余额失败（已记日志），D3-2 本次不跟随", "entries": 0}
    if not agg.entries:
        hint = core.aux_skip_hint(agg.reason)
        msg = f"四表没有可归集的客户余额（{agg.reason}），D3-2 不跟随"
        return {}, {"skipped": f"{msg}。{hint}" if hint else msg, "entries": 0}
    writes, report = core.writes_for(spec_for(segments), remarks, agg.entries, len(FOUR_TABLE_FIELDS))
    report["entries"] = len(agg.entries)
    report["closing"] = round(sum(float(e.closing) for e in agg.entries), 2)
    report["opening"] = round(sum(float(e.opening) for e in agg.entries), 2)
    report["opening_sign_fixed"] = list(getattr(agg, "opening_sign_fixed", ()) or ())
    return writes, report

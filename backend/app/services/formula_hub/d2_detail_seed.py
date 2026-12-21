"""D2-2 明细表跟随四表（spec formula-hub-data-chain-closure §8.11）：统一刷新时按 1122 客户辅助余额重建四表列。

合并规则见通用件 :mod:`detail_seed`；本模块只放 D2 声明：四表列 = 期初未审 / 借方发生 / 贷方发生（来自
``tb_aux_balance`` 按客户归集，与「从余额表导入」同一共享件 ``aggregate_d_cycle_aux``），种子记录 ``D2-seed-meta``。
账龄段不推断（平台不猜账龄），金额变了而账龄没跟上时公式管理的账龄差额说明会点出来。
"""
from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from app.services.formula_hub import detail_seed as core
from app.services.formula_hub.d2_adjudication import DETAIL_ITEM, parse_num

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


def _write_four(row: dict[str, Any], values: Sequence[float]) -> None:
    row.update(dict(zip(FOUR_TABLE_FIELDS, values)))


def spec_for(segments: Sequence[Sequence[Any]]) -> core.SeedSpec:
    return core.SeedSpec(
        detail_item=DETAIL_ITEM, meta_item=SEED_META_ITEM, name_field="customerName",
        read_four=lambda r: [r.get(f) for f in FOUR_TABLE_FIELDS], write_four=_write_four,
        entry_four=lambda e: [e.opening, e.debit, e.credit], entry_name=lambda e: e.aux_name,
        empty_row=lambda seq, name: empty_row(seq, name, segments), recalc=recalc_row,
        detail_label="D2-2 ", source_label=" 1122 客户辅助余额",
        # 首次跟随时与四表不一致的行也按手工算；要改回跟随，导入一次后行与四表一致即自动跟随
        refollow_hint="要让这些行重新跟随四表：在 D2-2 点「从余额表导入」并选「用余额表覆盖」",
    )


_TEXT_SPEC = spec_for(())


def read_meta(raw: Any) -> dict[str, list[float]]:
    return core.read_meta(raw, len(FOUR_TABLE_FIELDS))


def plan(rows_raw: Any, entries: Sequence[Any], meta_raw: Any,
         segments: Sequence[Sequence[Any]]) -> tuple[list[dict[str, Any]] | None, dict[str, list[float]], dict[str, Any]]:
    """``(新明细行或 None（不用改）, 新种子记录, 报告)``；``entries`` = ``AuxEntry``（aux_name / opening / debit / credit）。"""
    return core.plan(spec_for(segments), rows_raw, entries, meta_raw, len(FOUR_TABLE_FIELDS))


def report_text(report: Mapping[str, Any], total: int) -> str:
    """来源说明里的一句话：本次跟随四表的结果。"""
    return core.report_text(_TEXT_SPEC, report, total)


async def seed_detail(db, project_id: uuid.UUID, year: int, remarks: Mapping[str, Any],
                      segments: Sequence[Sequence[Any]]) -> tuple[dict[str, str], dict[str, Any] | None]:
    """跟随四表：返回 ``(要写的条目 {item: remark}, 报告或 None（没开 / 四表没数）)``。门控与 D1 种子相同（主开关 ∧ 子开关）。"""
    from app.services.d_cycle_extraction.d_aux_import import aggregate_d_cycle_aux

    if not core.enabled():
        return {}, None
    try:
        agg = await core.side_session_call(db, lambda s: aggregate_d_cycle_aux(s, str(project_id), year, "D2"))
    except Exception as exc:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).warning("D2-2 跟随四表读取失败: %s", exc)
        return {}, {"skipped": "读取四表客户余额失败（已记日志），D2-2 本次不跟随", "entries": 0}
    if not agg.entries:
        hint = core.aux_skip_hint(agg.reason)
        msg = f"四表没有可归集的客户余额（{agg.reason}），D2-2 不跟随"
        return {}, {"skipped": f"{msg}。{hint}" if hint else msg, "entries": 0}
    writes, report = core.writes_for(spec_for(segments), remarks, agg.entries, len(FOUR_TABLE_FIELDS))
    report["entries"] = len(agg.entries)
    report["closing"] = round(sum(float(e.closing) for e in agg.entries), 2)
    report["opening_sign_fixed"] = list(getattr(agg, "opening_sign_fixed", ()) or ())
    return writes, report

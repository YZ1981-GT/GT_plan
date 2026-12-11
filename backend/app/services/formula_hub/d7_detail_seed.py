"""D7-2 合同负债明细表跟随四表（spec d5-d6-d7-formula-hub-linkage §3）：统一刷新时按 2205 往来单位辅助余额重建四表列。

合并规则见通用件 :mod:`detail_seed`；四表列 = 期初未审 / 借方发生 / 贷方发生（``aggregate_d_cycle_aux(…, "D7")``，与
「从余额表导入」同一共享件），改了四表列按模板重算（贷方科目 期末余额 = 期初未审 + 贷 − 借）。种子记录 ``D7-seed-meta``。
新行款项性质与「从余额表导入」一致记「预收货款」；账龄段不推断。
"""
from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from app.services.formula_hub import detail_seed as core
from app.services.formula_hub.d7_adjudication import DETAIL_ITEM
from app.services.formula_push.js_compat import parse_num

SEED_META_ITEM = "D7-seed-meta"
FOUR_TABLE_FIELDS = ("priorUnadjusted", "debitAmount", "creditAmount")
DEFAULT_NATURE = "预收货款"


def recalc_row(row: dict[str, Any]) -> dict[str, Any]:
    """前端 ``useD7Detail.recalcRow``：I = F + G + H，P = F − N + O，R = P + Q，U = R + S + T。"""
    e = parse_num(row.get("priorUnadjusted"))
    row["priorAudited"] = e + parse_num(row.get("priorAje")) + parse_num(row.get("priorRje"))
    row["endBalance"] = e + parse_num(row.get("creditAmount")) - parse_num(row.get("debitAmount"))
    row["endUnadjusted"] = row["endBalance"] + parse_num(row.get("entityReclass"))
    row["endAudited"] = row["endUnadjusted"] + parse_num(row.get("endAje")) + parse_num(row.get("endRje"))
    return row


def empty_row(name: str, segments: Sequence[Sequence[Any]], prefix: str = "row-seed",
              nature: str = DEFAULT_NATURE) -> dict[str, Any]:
    """前端 ``createEmptyRow`` 的形状（账龄两组按项目账龄段全 0）。"""
    aging = {str(s[0]): 0 for s in segments}
    return {
        "rowId": f"{prefix}-{uuid.uuid4().hex[:12]}", "contractName": name, "companyName": name, "companyCode": "",
        "relatedPartyType": "非关联方", "natureType": nature, "priorUnadjusted": 0, "priorAje": 0, "priorRje": 0,
        "priorAudited": 0, "agingPrior": dict(aging), "debitAmount": 0, "creditAmount": 0, "endBalance": 0,
        "entityReclass": 0, "endUnadjusted": 0, "endAje": 0, "endRje": 0, "endAudited": 0, "agingAudited": dict(aging),
        "isConfirmed": "", "postTransfer": 0,
    }


def _write_four(row: dict[str, Any], values: Sequence[float]) -> None:
    row.update(dict(zip(FOUR_TABLE_FIELDS, values)))


def spec_for(segments: Sequence[Sequence[Any]]) -> core.SeedSpec:
    return core.SeedSpec(
        detail_item=DETAIL_ITEM, meta_item=SEED_META_ITEM, name_field="companyName",
        read_four=lambda r: [r.get(f) for f in FOUR_TABLE_FIELDS], write_four=_write_four,
        entry_four=lambda e: [e.opening, e.debit, e.credit], entry_name=lambda e: e.aux_name,
        empty_row=lambda _seq, name: empty_row(name, segments), recalc=recalc_row,
        detail_label="D7-2 ", source_label=" 2205 往来单位辅助余额",
        refollow_hint="要让这些行重新跟随四表：在 D7-2 点「从余额表导入」，导入后与四表一致的行自动跟随",
    )


def report_text(report: Mapping[str, Any], total: int) -> str:
    return core.report_text(spec_for(()), report, total)


async def seed_detail(db, project_id: uuid.UUID, year: int, remarks: Mapping[str, Any],
                      segments: Sequence[Sequence[Any]]) -> tuple[dict[str, str], dict[str, Any] | None]:
    """跟随四表：``(要写的条目, 报告或 None（没开）)``。门控同 D1~D4。"""
    return await core.seed_from_aux(db, project_id, year, remarks, "D7", spec_for(segments), len(FOUR_TABLE_FIELDS))

"""G4 债权投资试算表净额。

页面、公式推送、一致性门禁共用：先按 G4 报表项目反查本企业标准科目，
再取原值审定 − 减值审定 − 底稿「一年内到期」审定。不把 1501 / 1504 写死为唯一口径。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Mapping

FALLBACK_GROSS = ("1504",)
FALLBACK_PROVISION = ("1505",)
ONE_YEAR_ROW = "original__one-year"
TB_NET_KEY = "G4-tb-net"


@dataclass(frozen=True)
class G4TbScope:
    gross_codes: tuple[str, ...]
    provision_codes: tuple[str, ...]

    @property
    def load_codes(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys([*self.gross_codes, *self.provision_codes]))


def fallback_scope() -> G4TbScope:
    return G4TbScope(FALLBACK_GROSS, FALLBACK_PROVISION)


async def resolve_g4_tb_scope(db: Any, project_id: Any) -> G4TbScope:
    """客户科目表 → 标准科目表 → 报表公式 → 兜底码。解析失败时用 1504 / 1505。"""
    from app.services.four_table.g_cycle_specs import G4_SPEC
    from app.services.four_table.semantic_account_resolver import resolve_semantic_accounts

    class _Ctx:
        pass

    ctx = _Ctx()
    ctx.db = db
    ctx.project_id = project_id
    try:
        accounts = await resolve_semantic_accounts(ctx, G4_SPEC)
    except Exception:
        return fallback_scope()
    gross = tuple(accounts.standard_codes_of("gross")) or FALLBACK_GROSS
    provision = tuple(accounts.standard_codes_of("provision")) or FALLBACK_PROVISION
    return G4TbScope(gross, provision)


def _decimal(value: Any) -> Decimal:
    if value is None or value == "":
        return Decimal(0)
    try:
        return Decimal(str(value))
    except Exception:
        return Decimal(0)


def _store(raw: Any) -> Mapping[str, Any]:
    if isinstance(raw, dict) and "closingUnadjusted" not in raw and "remark" in raw:
        raw = raw.get("remark")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (TypeError, ValueError):
            return {}
    return raw if isinstance(raw, dict) else {}


def one_year_audited(entries: Mapping[str, Any] | None) -> Decimal:
    """底稿原值区「一年内到期」期末审定 = 未审 + 账项调整。没有该格按 0。"""
    cell = _store((entries or {}).get("G4-1-rows")).get(ONE_YEAR_ROW) or {}
    if not isinstance(cell, dict):
        return Decimal(0)
    return _decimal(cell.get("closingUnadjusted")) + _decimal(cell.get("closingAdjustment"))


def _ending(tb_data: Mapping[str, Mapping[str, Any]], code: str) -> Decimal:
    row = tb_data.get(code) or {}
    return _decimal(row.get("期末余额"))


def component_net(tb_data: Mapping[str, Mapping[str, Any]], scope: G4TbScope) -> Decimal:
    """原值审定合计 − 减值审定合计，尚未扣一年内到期。"""
    gross = sum((_ending(tb_data, code) for code in scope.gross_codes), Decimal(0))
    provision = sum((_ending(tb_data, code) for code in scope.provision_codes), Decimal(0))
    return gross - provision


def pushed_tb_amount(
    tb_data: Mapping[str, Mapping[str, Any]], scope: G4TbScope, entries: Mapping[str, Any] | None,
) -> float:
    """推送给页面的试算表数：原值 − 减值 − 一年内到期。"""
    return float(component_net(tb_data, scope) - one_year_audited(entries))

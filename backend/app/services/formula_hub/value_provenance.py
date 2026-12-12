"""试算表分量 / 调整列 / 底稿格的值来源入库（spec formula-hub-data-chain-closure R2）。

写入方（``TrialBalanceService`` 三个重算函数、``tb_audited_writer`` 两个发布写入、表间关联引擎）在写完值、flush 之后
调本模块；本模块读回写好的值作为 ``calculated_value``，并按与写入方**同一口径**重查参与计算的输入：

* 未审数：当前生效数据集的叶子余额行（``get_active_filter`` + ``leaf_condition`` + ``resolved_standard_code``）；
* 审计调整 / 重分类调整：已审批、非底稿来源、按最终处理生效的分录组（与 ``recalc_adjustments`` 同条件）；
* 审定数：四个分量（未审 + 重分类 + 审计调整 + 底稿调整）；
* 底稿调整：发布来源（``publish_rows`` 的 ``source``）。

来源写入在保存点里，失败只记降级日志、不让试算表重算失败（R2.3）。值键格式是本模块的单一来源。
"""
from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

CALC_VERSION = "tb:1"
#: 试算表分量 → 值键域
TB_COMPONENTS = ("unadjusted", "wp_adjustment", "audited")
ADJ_COMPONENTS = ("aje", "rje")
_COMPONENT_COLUMN = {
    "unadjusted": "unadjusted_amount", "aje": "aje_adjustment", "rje": "rje_adjustment",
    "wp_adjustment": "wp_adjustment", "audited": "audited_amount",
}
#: 计算口径说明（定义快照；改口径须同步改这里，旧来源的 definition_hash 随之变化）
_RULES = {
    "unadjusted": "未审数 = 当前生效数据集叶子科目余额按标准科目汇总（资产负债类取期末余额按科目方向归一，"
                  "损益类取本期单边发生额）",
    "aje": "审计调整 = 已审批、非底稿来源、按最终处理生效的审计调整分录净额（按科目方向归一）",
    "rje": "重分类调整 = 已审批、非底稿来源、按最终处理生效的重分类分录净额（按科目方向归一）",
    "wp_adjustment": "底稿调整 = 底稿发布的审定数 − (未审数 + 重分类调整 + 审计调整)",
    "audited": "审定数 = 未审数 + 重分类调整 + 审计调整 + 底稿调整",
}
_COMPONENT_LABELS = {
    "unadjusted": "未审数", "aje": "审计调整", "rje": "重分类调整", "wp_adjustment": "底稿调整", "audited": "审定数",
}


def tb_value_key(company_code: str, account_code: str, component: str) -> str:
    domain = "adjustment" if component in ADJ_COMPONENTS else "tb"
    return f"{domain}:{company_code}:{account_code}:{component}"


def wp_value_key(wp_id: Any, item_id: str, row_id: str | None = None, field: str | None = None) -> str:
    base = f"wp:{wp_id}:{item_id}"
    return f"{base}:{row_id}:{field}" if row_id and field else base


def note_sync_key(wp_id: Any, table: str, label: str, field: str) -> str:
    """底稿披露表离屏同步到附注的一格（附注子表名 / 行名 / 列）的来源键；附注格溯源按同一函数查。"""
    return wp_value_key(wp_id, "note-sync", f"{table}|{str(label)[:120]}", field)


def domain_of_key(value_key: str) -> str:
    return value_key.split(":", 1)[0]


def component_label(component: str) -> str:
    return _COMPONENT_LABELS.get(component, component)


def _identity(component: str):
    from app.services.formula_provenance import definition_identity

    return definition_identity(
        version=1, layer="system", kind="tb_rule", source_id=f"trial_balance:{component}",
        snapshot={"component": component, "rule": _RULES[component]},
    )


def _dec(value: Any) -> Decimal:
    # + 0 去掉负零：贷方科目没有调整时归一后是 -0，来源面板会显示「-0.00」
    return Decimal(str(value)) + 0 if value is not None else Decimal("0")


def _directed_inputs(inputs: list[dict[str, Any]], total: Any) -> list[dict[str, Any]]:
    """分录组净额（Σ借 − Σ贷）换成与试算表调整列同一方向：贷方科目（负债 / 权益 / 收入 / 备抵）列里存的是贷方为正，
    原样列出时来源面板是「-8,000 + -6,000 = 14,000」。各分录组之和与列值互为相反数才翻（方向由列值本身证明，
    不另查科目方向）；对不上时原样列出，不猜。"""
    raw = sum((_dec(i.get("value")) for i in inputs), Decimal("0"))
    col = _dec(total)
    if not inputs or raw == 0 or abs(raw + col) >= Decimal("0.005") or abs(raw - col) < Decimal("0.005"):
        return inputs
    return [{**i, "value": -_dec(i.get("value")) + 0} for i in inputs]


async def _create_run(
    db: AsyncSession, project_id: uuid.UUID, year: int, domain: str, trigger: str,
    triggered_by: uuid.UUID | None, summary: dict[str, Any],
) -> uuid.UUID:
    from app.models.formula_value_models import FormulaValueRun

    now = datetime.now(timezone.utc)
    run = FormulaValueRun(
        id=uuid.uuid4(), project_id=project_id, year=year, domain=domain, trigger=trigger,
        triggered_by=triggered_by, status="succeeded", started_at=now, finished_at=now, summary=summary,
    )
    db.add(run)
    await db.flush()
    return run.id


async def _existing(db: AsyncSession, project_id: uuid.UUID, year: int, keys: list[str]) -> dict[str, Any]:
    from app.models.formula_value_models import FormulaValueProvenance as P

    if not keys:
        return {}
    out: dict[str, Any] = {}
    for start in range(0, len(keys), 500):
        chunk = keys[start:start + 500]
        rows = (await db.execute(sa.select(P.value_key, P.provenance).where(
            P.project_id == project_id, P.year == year, P.value_key.in_(chunk),
        ))).all()
        out.update({r[0]: r[1] for r in rows})
    return out


async def upsert_values(
    db: AsyncSession, project_id: uuid.UUID, year: int, run_id: uuid.UUID,
    records: list[tuple[str, Any, dict[str, Any]]],
) -> int:
    """批量 upsert ``(value_key, value, provenance)``；返回写入条数。"""
    from app.models.formula_value_models import FormulaValueProvenance as P

    if not records:
        return 0
    now = datetime.now(timezone.utc)
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    for start in range(0, len(records), 500):
        values = [
            {"id": uuid.uuid4(), "project_id": project_id, "year": year, "domain": domain_of_key(key),
             "value_key": key, "value": value, "provenance": prov, "run_id": run_id, "updated_at": now}
            for key, value, prov in records[start:start + 500]
        ]
        stmt = insert(P).values(values)
        stmt = stmt.on_conflict_do_update(
            index_elements=[P.project_id, P.year, P.domain, P.value_key],
            set_={"value": stmt.excluded.value, "provenance": stmt.excluded.provenance,
                  "run_id": stmt.excluded.run_id, "updated_at": stmt.excluded.updated_at},
        )
        await db.execute(stmt)
    return len(records)


async def prune_wp_values(
    db: AsyncSession, project_id: uuid.UUID, year: int, prefixes: Iterable[str], keep: set[str],
) -> int:
    """删掉记录器本次不再产生的底稿值来源（``prefixes`` = 本记录器拥有的 ``wp:{底稿}:{条目}:`` 前缀）。

    记录器只 upsert 本次有数的格（调整为 0、明细删行不记）：调整分录撤回后，旧的「期末审计调整 15,000」会一直留在
    公式管理的底稿来源清单里，与表上的 0 对不上（重药安徽调整分录测试撤回后实测）。只在前缀内删，别的记录器的键不动。
    """
    from app.models.formula_value_models import FormulaValueProvenance as P

    stale: list[str] = []
    for prefix in {p for p in prefixes if p}:
        escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        stale += [k for k in (await db.execute(sa.select(P.value_key).where(
            P.project_id == project_id, P.year == year, P.domain == "wp", P.value_key.like(f"{escaped}%", escape="\\"),
        ))).scalars().all() if k not in keep]
    for start in range(0, len(stale), 500):
        await db.execute(sa.delete(P).where(
            P.project_id == project_id, P.year == year, P.domain == "wp", P.value_key.in_(stale[start:start + 500])))
    return len(stale)


def build_record(
    key: str, component: str, value: Any, inputs: list[dict[str, Any]], prior: Any, *,
    run_id: uuid.UUID, computed_by: uuid.UUID | None, domain: str, identity: Any | None = None,
    value_state: str = "auto",
) -> tuple[str, Any, dict[str, Any]]:
    """组一条来源记录（值取不到 ⇒ 记失败尝试、保留上次采用来源）。"""
    from app.services.formula_provenance import FinalValueProvenanceV1, advance_final_value, build_attempt

    ok = value is not None
    attempt = build_attempt(
        domain=domain, identity=identity or _identity(component), run_id=run_id,
        computed_at=datetime.now(timezone.utc), computed_by=computed_by, calc_version=CALC_VERSION,
        inputs=inputs, calculated_value=value, calculation_status="succeeded" if ok else "failed",
        error_code=None if ok else "VALUE_MISSING",
    )
    try:
        previous = FinalValueProvenanceV1.model_validate(prior) if isinstance(prior, Mapping) else None
    except Exception:  # noqa: BLE001 —— 历史 / 损坏记录：成功重算自然覆盖
        previous = None
    final = advance_final_value(
        previous, value_slot="current", value_state=value_state if ok else "failed",
        attempt=attempt, calculation_applied=ok,
    )
    stored = None if value is None else (format(value, "f") if isinstance(value, Decimal) else value)
    return key, stored, final.model_dump(mode="json")


# ── 输入查询（与写入方同口径） ─────────────────────────────────────────────────


async def _unadjusted_inputs(
    db: AsyncSession, project_id: uuid.UUID, year: int, codes: set[str] | None,
) -> dict[str, list[dict[str, Any]]]:
    from app.models.audit_platform_models import TbBalance
    from app.services.dataset_query import get_active_filter
    from app.services.tb_balance_rollup import leaf_condition, resolved_standard_code

    bal = TbBalance.__table__
    flt = await get_active_filter(db, bal, project_id, year)
    std = resolved_standard_code(bal).label("std")
    sub = (
        sa.select(std, bal.c.account_code, bal.c.account_name, bal.c.closing_balance, bal.c.closing_direction,
                  bal.c.debit_amount, bal.c.credit_amount)
        .select_from(bal).where(flt).where(leaf_condition(bal))
    ).subquery("leaf_rows")
    query = sa.select(sub).where(sub.c.std.isnot(None))
    if codes:
        query = query.where(sub.c.std.in_(sorted(codes)))
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in (await db.execute(query)).all():
        closing = _dec(r.closing_balance)
        if r.closing_direction == "credit":
            closing = -abs(closing)
        elif r.closing_direction == "debit":
            closing = abs(closing)
        is_pl = str(r.std)[:1] in ("5", "6")
        value: Any = {"debit": _dec(r.debit_amount), "credit": _dec(r.credit_amount)} if is_pl else closing
        out[str(r.std)].append({
            "kind": "TB_BALANCE", "key": f"{r.account_code} {r.account_name or ''}".strip()[:500],
            "value": value, "source_ref": f"tb_balance:{r.account_code}", "source_project_id": project_id,
        })
    return out


async def _adjustment_inputs(
    db: AsyncSession, project_id: uuid.UUID, year: int, codes: set[str] | None,
) -> dict[tuple[str, str], list[dict[str, Any]]]:
    from app.models.audit_platform_models import Adjustment, AdjustmentEntry
    from app.services.adjustment_treatment_service import effective_groups_clause

    adj, ae = Adjustment.__table__, AdjustmentEntry.__table__
    query = (
        sa.select(
            ae.c.standard_account_code.label("code"), adj.c.adjustment_type.label("type"),
            adj.c.entry_group_id, sa.func.min(adj.c.adjustment_no).label("no"),
            (sa.func.coalesce(sa.func.sum(ae.c.debit_amount), 0)
             - sa.func.coalesce(sa.func.sum(ae.c.credit_amount), 0)).label("net"),
        )
        .select_from(ae.join(adj, ae.c.adjustment_id == adj.c.id))
        .where(
            adj.c.project_id == project_id, adj.c.year == year, adj.c.is_deleted == sa.false(),
            adj.c.review_status == "approved",
            sa.or_(adj.c.origin.is_(None), adj.c.origin != "workpaper"),
        )
        .group_by(ae.c.standard_account_code, adj.c.adjustment_type, adj.c.entry_group_id)
    )
    query = query.where(await effective_groups_clause(db, adj, project_id=project_id, year=year))
    if codes:
        query = query.where(ae.c.standard_account_code.in_(sorted(codes)))
    out: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in (await db.execute(query)).all():
        kind = getattr(r.type, "value", r.type)
        out[(str(r.code), str(kind))].append({
            "kind": "ADJUSTMENT", "key": f"{r.no or ''} 分录组".strip(),
            "value": _dec(r.net), "source_ref": f"adjustment_group:{r.entry_group_id}",
            "source_project_id": project_id,
        })
    return out


def _component_inputs(company: str, code: str, row: Any) -> list[dict[str, Any]]:
    return [
        {"kind": "TB_COMPONENT", "key": component_label(c), "value": _dec(getattr(row, _COMPONENT_COLUMN[c])),
         "source_ref": tb_value_key(company, code, c)}
        for c in ("unadjusted", "rje", "aje", "wp_adjustment")
    ]


# ── 入口 ────────────────────────────────────────────────────────────────────


async def record_tb_components(
    db: AsyncSession,
    project_id: uuid.UUID,
    year: int,
    *,
    company_code: str = "001",
    account_codes: Iterable[str] | None = None,
    components: Iterable[str],
    trigger: str,
    triggered_by: uuid.UUID | None = None,
    publish_sources: Mapping[str, str] | None = None,
) -> int:
    """记录试算表行指定分量的来源；返回写入条数。失败只记降级日志并返回 0（不影响调用方事务）。"""
    try:
        async with db.begin_nested():
            return await _record(
                db, project_id, year, company_code=company_code,
                account_codes=set(account_codes) if account_codes else None,
                components=tuple(dict.fromkeys(components)), trigger=trigger, triggered_by=triggered_by,
                publish_sources=publish_sources or {},
            )
    except Exception as exc:  # noqa: BLE001 —— R2.3：来源写入不得让试算表重算失败
        logger.warning("试算表来源记录失败 project=%s year=%s: %s", project_id, year, exc)
        try:
            from app.services.stale_degraded_logger import log_stale_degraded

            log_stale_degraded(
                source="formula_hub.value_provenance", target=f"trial_balance:project={project_id}",
                error=str(exc)[:500], context={"year": year, "trigger": trigger, "components": list(components)},
            )
        except Exception:  # noqa: BLE001
            pass
        return 0


async def _record(
    db: AsyncSession, project_id: uuid.UUID, year: int, *, company_code: str, account_codes: set[str] | None,
    components: tuple[str, ...], trigger: str, triggered_by: uuid.UUID | None, publish_sources: Mapping[str, str],
) -> int:
    from app.models.audit_platform_models import TrialBalance

    query = sa.select(TrialBalance).where(
        TrialBalance.project_id == project_id, TrialBalance.year == year,
        TrialBalance.company_code == company_code, TrialBalance.is_deleted == sa.false(),
    )
    if account_codes:
        query = query.where(TrialBalance.standard_account_code.in_(sorted(account_codes)))
    rows = list((await db.execute(query)).scalars().all())
    if not rows:
        return 0
    codes = {str(r.standard_account_code) for r in rows}
    unadj_inputs = await _unadjusted_inputs(db, project_id, year, codes) if "unadjusted" in components else {}
    adj_inputs = (
        await _adjustment_inputs(db, project_id, year, codes)
        if any(c in components for c in ADJ_COMPONENTS) else {}
    )
    keys = [tb_value_key(company_code, str(r.standard_account_code), c) for r in rows for c in components]
    prior = await _existing(db, project_id, year, keys)
    run_id = await _create_run(db, project_id, year, "tb", trigger, triggered_by, {
        "components": list(components), "accounts": len(rows), "company_code": company_code,
    })
    records: list[tuple[str, Any, dict[str, Any]]] = []
    for row in rows:
        code = str(row.standard_account_code)
        for component in components:
            key = tb_value_key(company_code, code, component)
            value = getattr(row, _COMPONENT_COLUMN[component])
            if isinstance(value, Decimal):
                value = value + 0  # 负零 → 0
            if component == "unadjusted":
                inputs = unadj_inputs.get(code, [])
            elif component in ADJ_COMPONENTS:
                inputs = _directed_inputs(adj_inputs.get((code, component), []), value)
            elif component == "wp_adjustment":
                source = publish_sources.get(code)
                inputs = ([{"kind": "WP_PUBLISH", "key": source, "value": _dec(value), "source_ref": source}]
                          if source else [])
            else:
                inputs = _component_inputs(company_code, code, row)
            records.append(build_record(
                key, component, value, inputs, prior.get(key), run_id=run_id, computed_by=triggered_by,
                domain=domain_of_key(key),
            ))
    return await upsert_values(db, project_id, year, run_id, records)

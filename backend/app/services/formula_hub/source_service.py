"""统一来源查询（spec formula-hub-data-chain-closure R3）。

一个入口按域取任一值的来源记录，并把取数明细推成可继续点开的上游节点，逐级可追到四表：

=========== =============================== =====================================================
域          key                              来源
=========== =============================== =====================================================
tb          ``tb:{公司}:{科目}:{分量}``       ``formula_value_provenance``
adjustment  ``adjustment:{公司}:{科目}:{aje|rje}``  ``formula_value_provenance``
wp          ``wp:{wp_id}:{item_id}[...]``    ``formula_value_provenance``
report      ``{report_type}:{row_code}``     ``financial_report.provenance``
push        推送目标 addr_id                 ``formula_push_state.provenance``
note        ``{章节}!{目标}``                ``disclosure_notes.table_data._formula_provenance``
=========== =============================== =====================================================

只读；跨项目输入按读取者可见项目脱敏（``redact_final_provenance``）。
"""
from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.formula_hub.value_provenance import component_label

DOMAINS = ("tb", "adjustment", "wp", "report", "push", "note")


class SourceNotFound(LookupError):
    pass


class SourceKeyInvalid(ValueError):
    pass


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def _attempt(provenance: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    if not isinstance(provenance, Mapping):
        return None
    for key in ("applied_attempt", "last_calculation"):
        if isinstance(provenance.get(key), Mapping):
            return provenance[key]
    return None


def _tb_column_component(column: str) -> str:
    return "unadjusted" if "未审" in column else "audited"


def upstream_nodes(provenance: Mapping[str, Any] | None, *, company_of: Mapping[str, str]) -> list[dict[str, Any]]:
    """取数明细 → 上游节点。``drillable`` = 可以再查来源（有 domain + key）。"""
    attempt = _attempt(provenance)
    nodes: list[dict[str, Any]] = []
    for atom in (attempt or {}).get("inputs") or []:
        if not isinstance(atom, Mapping):
            continue
        ref = str(atom.get("source_ref") or "")
        kind = str(atom.get("kind") or "")
        node: dict[str, Any] = {"kind": kind, "label": atom.get("key"), "value": atom.get("value"),
                                "source_ref": ref or None, "domain": None, "key": None, "drillable": False}
        if ref.startswith(("tb:", "adjustment:", "wp:")):
            node.update(domain=ref.split(":", 1)[0], key=ref, drillable=True)
        elif ref.startswith("trial_balance:"):
            code = ref.split(":", 1)[1]
            column = str(atom.get("key") or "").partition("|")[2]
            company = company_of.get(code, "001")
            node.update(domain="tb", key=f"tb:{company}:{code}:{_tb_column_component(column)}", drillable=True)
        elif ref.startswith("tb_balance:"):
            node.update(domain="four_table", key=ref.split(":", 1)[1])
        elif ref.startswith("adjustment_group:"):
            node.update(domain="adjustment_group", key=ref.split(":", 1)[1])
        nodes.append(node)
    return nodes


async def _company_map(db: AsyncSession, project_id: uuid.UUID, year: int,
                       provenance: Mapping[str, Any] | None) -> dict[str, str]:
    from app.models.audit_platform_models import TrialBalance

    codes = sorted({
        str(a.get("source_ref")).split(":", 1)[1]
        for a in ((_attempt(provenance) or {}).get("inputs") or [])
        if isinstance(a, Mapping) and str(a.get("source_ref") or "").startswith("trial_balance:")
    })
    if not codes:
        return {}
    rows = (await db.execute(sa.select(TrialBalance.standard_account_code, TrialBalance.company_code).where(
        TrialBalance.project_id == project_id, TrialBalance.year == year,
        TrialBalance.standard_account_code.in_(codes), TrialBalance.is_deleted == sa.false(),
    ))).all()
    return {str(r[0]): str(r[1]) for r in rows}


async def _value_domain(db: AsyncSession, project_id: uuid.UUID, year: int, domain: str, key: str):
    from app.models.audit_platform_models import TrialBalance
    from app.models.formula_value_models import FormulaValueProvenance as P, FormulaValueRun

    if not key.startswith(f"{domain}:"):
        raise SourceKeyInvalid(f"{domain} 域的 key 必须以「{domain}:」开头")
    row = (await db.execute(sa.select(P).where(
        P.project_id == project_id, P.year == year, P.domain == domain, P.value_key == key,
    ))).scalar_one_or_none()
    label = key
    if domain in ("tb", "adjustment"):
        parts = key.split(":")
        if len(parts) == 4:
            name = (await db.execute(sa.select(TrialBalance.account_name).where(
                TrialBalance.project_id == project_id, TrialBalance.year == year,
                TrialBalance.company_code == parts[1], TrialBalance.standard_account_code == parts[2],
                TrialBalance.is_deleted == sa.false(),
            ))).scalar_one_or_none()
            label = f"{parts[2]} {name or ''} · {component_label(parts[3])}".replace("  ", " ")
    if row is None:
        raise SourceNotFound("该值还没有来源记录（重算试算表或运行一次刷新后生成）")
    run = await db.get(FormulaValueRun, row.run_id) if row.run_id else None
    run_view = None if run is None else {
        "id": str(run.id), "trigger": run.trigger, "status": run.status,
        "started_at": _iso(run.started_at), "finished_at": _iso(run.finished_at),
    }
    return label, row.value, row.provenance, run_view


async def _report_domain(db: AsyncSession, project_id: uuid.UUID, year: int, key: str):
    from app.models.report_models import FinancialReport, FinancialReportType, ReportGenerationRun
    from app.services.report_provenance import run_display_status

    report_type, _, row_code = key.partition(":")
    if not report_type or not row_code:
        raise SourceKeyInvalid("报表 key 格式为「报表类型:行次编码」")
    try:
        rtype = FinancialReportType(report_type)
    except ValueError as exc:
        raise SourceKeyInvalid(f"未知报表类型「{report_type}」") from exc
    row = (await db.execute(sa.select(FinancialReport).where(
        FinancialReport.project_id == project_id, FinancialReport.year == year,
        FinancialReport.report_type == rtype,
        FinancialReport.row_code == row_code, FinancialReport.is_deleted == sa.false(),
    ))).scalar_one_or_none()
    if row is None:
        raise SourceNotFound("报表行不存在（请先生成报表）")
    run = await db.get(ReportGenerationRun, row.run_id) if row.run_id else None
    run_view = None if run is None else {
        "id": str(run.id), "trigger": run.trigger, "status": run_display_status(run),
        "started_at": _iso(run.started_at), "finished_at": _iso(run.finished_at),
    }
    return f"{row.row_code} {row.row_name or ''}".strip(), row.current_period_amount, row.provenance, run_view


async def _push_domain(db: AsyncSession, project_id: uuid.UUID, year: int, key: str):
    from app.models.formula_push_models import FormulaPushRun, FormulaPushState

    row = (await db.execute(sa.select(FormulaPushState).where(
        FormulaPushState.project_id == project_id, FormulaPushState.year == year, FormulaPushState.addr_id == key,
    ))).scalar_one_or_none()
    if row is None:
        raise SourceNotFound("该推送目标没有记录（还未推送过）")
    run = await db.get(FormulaPushRun, row.last_run_id) if row.last_run_id else None
    run_view = None if run is None else {
        "id": str(run.id), "trigger": run.trigger_source, "status": run.status,
        "started_at": _iso(run.started_at), "finished_at": _iso(run.finished_at),
    }
    return key, row.current_value, row.provenance, run_view


async def _note_domain(db: AsyncSession, project_id: uuid.UUID, year: int, key: str):
    from app.models.note_formula_models import NoteFormulaRun
    from app.models.report_models import DisclosureNote

    section, sep, target = key.partition("!")
    if not sep or not section or not target:
        raise SourceKeyInvalid("附注 key 格式为「章节!目标」")
    note = (await db.execute(sa.select(DisclosureNote).where(
        DisclosureNote.project_id == project_id, DisclosureNote.year == year,
        DisclosureNote.note_section == section, DisclosureNote.is_deleted == sa.false(),
    ))).scalar_one_or_none()
    if note is None:
        raise SourceNotFound("附注章节不存在")
    td = note.table_data if isinstance(note.table_data, dict) else {}
    sidecar = td.get("_formula_provenance") if isinstance(td.get("_formula_provenance"), dict) else {}
    provenance = sidecar.get(f"note:{section}!{target}")
    if provenance is None:
        raise SourceNotFound("该附注格没有公式来源记录")
    values = td.get("_formula_last_values") if isinstance(td.get("_formula_last_values"), dict) else {}
    attempt = _attempt(provenance) or {}
    run = None
    if attempt.get("run_id"):
        try:
            run = await db.get(NoteFormulaRun, uuid.UUID(str(attempt["run_id"])))
        except (TypeError, ValueError):
            run = None
    run_view = None if run is None or run.project_id != project_id else {
        "id": str(run.id), "trigger": run.trigger, "status": run.status,
        "started_at": _iso(run.started_at), "finished_at": _iso(run.finished_at),
    }
    return f"{section} {note.section_title or ''} · {target}", values.get(target), provenance, run_view


async def get_value_source(
    db: AsyncSession, *, project_id: uuid.UUID, year: int, domain: str, key: str,
) -> dict[str, Any]:
    from app.services.formula_provenance import redact_final_provenance

    key = (key or "").strip()
    if domain not in DOMAINS:
        raise SourceKeyInvalid(f"不支持的域「{domain}」，可选：{'、'.join(DOMAINS)}")
    if not key:
        raise SourceKeyInvalid("key 不能为空")
    if domain in ("tb", "adjustment", "wp"):
        label, value, raw, run = await _value_domain(db, project_id, year, domain, key)
    elif domain == "report":
        label, value, raw, run = await _report_domain(db, project_id, year, key)
    elif domain == "push":
        label, value, raw, run = await _push_domain(db, project_id, year, key)
    else:
        label, value, raw, run = await _note_domain(db, project_id, year, key)
    provenance, redacted, legacy = redact_final_provenance(raw, allowed_project_ids={project_id})
    company_of = await _company_map(db, project_id, year, provenance)
    return {
        "domain": domain, "key": key, "label": label,
        "value": None if value is None else (str(value) if not isinstance(value, (int, float, str)) else value),
        "provenance": provenance, "legacy": legacy or provenance is None, "inputs_redacted": redacted,
        "run": run, "upstream": upstream_nodes(provenance, company_of=company_of),
    }

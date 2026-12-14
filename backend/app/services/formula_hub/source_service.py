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


def _is_zero(value: Any) -> bool:
    try:
        return abs(float(value)) < 0.005
    except (TypeError, ValueError):
        return False


def _tb_column_component(column: str) -> str | None:
    """试算表列 → 有来源记录的分量；年初 / 期初余额、发生额没有分量记录（返回 ``None``，节点不可再追溯）。"""
    if "未审" in column:
        return "unadjusted"
    if column in ("", "期末余额", "审定数"):
        return "audited"
    return None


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
            # 试算表分量为 0（没有已审批调整 / 底稿未发布）没有可追的来源，不给「继续追溯」
            zero_component = kind == "TB_COMPONENT" and _is_zero(atom.get("value"))
            node.update(domain=ref.split(":", 1)[0], key=ref, drillable=not zero_component)
        elif ref.startswith("trial_balance:"):
            code = ref.split(":", 1)[1]
            component = _tb_column_component(str(atom.get("key") or "").partition("|")[2])
            if component is not None:
                company = company_of.get(code, "001")
                node.update(domain="tb", key=f"tb:{company}:{code}:{component}", drillable=True)
        elif ref.startswith("tb_balance:"):
            node.update(domain="four_table", key=ref.split(":", 1)[1])
        elif ref.startswith("adjustment_group:"):
            node.update(domain="adjustment_group", key=ref.split(":", 1)[1])
        elif ref.startswith("wp_table:"):
            node.update(domain="wp_table", key=ref.split(":", 1)[1])
        nodes.append(node)
    return nodes


def _snapshot_label(provenance: Mapping[str, Any] | None) -> str | None:
    """记录者写进定义快照的展示名（底稿值：「D1-1 审定表 · 原值 · 银行承兑汇票 · 期末审定」）。"""
    snapshot = (_attempt(provenance) or {}).get("definition_snapshot")
    label = snapshot.get("label") if isinstance(snapshot, Mapping) else None
    return str(label) if label else None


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
    label = _snapshot_label(row.provenance) or label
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
    return _push_label(key, row.rule_id, _rule_descriptions()), row.current_value, row.provenance, run_view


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
        "domain": domain, "key": key, "label": label, "unit": _unit(domain, key),
        "value": None if value is None else (str(value) if not isinstance(value, (int, float, str)) else value),
        "provenance": provenance, "legacy": legacy or provenance is None, "inputs_redacted": redacted,
        "run": run, "upstream": upstream_nodes(provenance, company_of=company_of),
    }


def _unit(domain: str, key: str) -> str | None:
    """值的显示单位（None = 金额；ratio / bool / count）：只有底稿值按科目值绑定反查，其他域一律金额。"""
    if domain != "wp":
        return None
    from app.services.formula_hub.formula_value_bindings import unit_for_value_key

    return unit_for_value_key(key)


def _rule_descriptions() -> dict[str, str]:
    try:
        from app.services.formula_push.rules import load_rules

        return {r.rule_id: str(getattr(r, "description", "") or "") for r in load_rules()}
    except Exception:  # noqa: BLE001 —— 规则清单读不到只影响展示名
        return {}


#: 多列附注规则的字段名（地址 ``#字段`` 后缀）→ 列名
_NOTE_FIELD_LABELS: dict[str, str] = {
    "end_balance": "期末账面余额", "end_provision": "期末坏账准备", "end_book_value": "期末账面价值",
    "prior_balance": "期初账面余额", "prior_provision": "期初坏账准备", "prior_book_value": "期初账面价值",
    "end_book_balance": "期末账面余额", "end_impairment": "期末减值准备", "prior_book_balance": "期初账面余额",
    "prior_impairment": "期初减值准备", "end_gross": "期末账面余额", "end_net": "期末账面价值",
    "prior_gross": "期初账面余额", "prior_net": "期初账面价值",
    "end_revenue": "本期收入", "end_cost": "本期成本", "prior_revenue": "上期收入", "prior_cost": "上期成本",
}


def _push_label(addr_id: str, rule_id: str, descriptions: Mapping[str, str]) -> str:
    """推送目标的展示名：附注格「附注 八、4 应收票据分类 · 合计（期末）」；底稿格取规则说明。"""
    if addr_id.startswith("note://"):
        section, _, rest = addr_id[len("note://"):].partition("/")
        table, _, cell = rest.rpartition("/")
        cell, _, field = cell.partition("#")  # 多列规则地址带字段（…/合计.end#end_provision）
        row, _, period = cell.rpartition(".")
        column = f" · {_NOTE_FIELD_LABELS.get(field, field)}" if field else ""
        return f"附注 {section} {table} · {row}（{'期初' if period == 'prior' else '期末'}）{column}"
    text = descriptions.get(rule_id) or ""
    # 规则说明的「名称」部分：到第一个书名号结束（「期末已质押的应收票据」），否则到第一个「=」「；」为止
    text = text[:text.index("」") + 1] if "」" in text else text.split("=", 1)[0].split("；", 1)[0]
    return f"{text.strip() or addr_id.rsplit('/', 1)[-1]}（推送规则 {rule_id}）"


async def list_workpaper_sources(
    db: AsyncSession, *, project_id: uuid.UUID, year: int, wp_id: uuid.UUID,
) -> dict[str, Any]:
    """本底稿已有来源记录的值清单（公式管理「数据链路」页签按底稿列出，点任一项看来源）。

    两类：①底稿表间关联记下的值（``wp:{wp_id}:…``，如 D1 明细行、审定表各格）；②推送规则写进本底稿或由本底稿
    推到附注的目标（``formula_push_state``：``wp_id`` = 本底稿，或规则编号以本底稿编码开头）。
    """
    from app.models.formula_push_models import FormulaPushState
    from app.models.formula_value_models import FormulaValueProvenance as P

    # 与推送引擎定位底稿同一写法（裸 SQL + 字符串 id）
    wp_code = (await db.execute(sa.text(
        "SELECT wi.wp_code FROM working_paper wp JOIN wp_index wi ON wi.id = wp.wp_index_id "
        "WHERE wp.id = :w AND wp.project_id = :p AND wp.is_deleted = false"
    ), {"w": str(wp_id), "p": str(project_id)})).scalar_one_or_none()
    if wp_code is None:
        raise SourceNotFound("底稿不存在或不属于本项目")
    items: list[dict[str, Any]] = []
    for row in (await db.execute(sa.select(P).where(
        P.project_id == project_id, P.year == year, P.domain == "wp", P.value_key.like(f"wp:{wp_id}:%"),
    ).order_by(P.value_key))).scalars().all():
        # 离屏同步到附注各格的来源（d2_note_sync_sources）单列一组，与底稿内部的表间关联分开
        group = "同步到附注" if ":note-sync:" in row.value_key else "底稿表间关联"
        snapshot = (_attempt(row.provenance) or {}).get("definition_snapshot")
        items.append({"domain": "wp", "key": row.value_key, "label": _snapshot_label(row.provenance) or row.value_key,
                      "value": row.value, "unit": _unit("wp", row.value_key), "group": group,
                      "updated_at": _iso(row.updated_at),
                      # 口径（「D2-2 各行期末审定账龄「1年以内」之和」「披露表手工覆盖」）：清单里直接看到每格怎么来的
                      "rule": snapshot.get("rule") if isinstance(snapshot, Mapping) else None})
    descriptions = _rule_descriptions()
    states = (await db.execute(sa.select(FormulaPushState).where(
        FormulaPushState.project_id == project_id, FormulaPushState.year == year,
        sa.or_(FormulaPushState.wp_id == wp_id, FormulaPushState.rule_id.like(f"{wp_code}.%")),
    ).order_by(FormulaPushState.domain.desc(), FormulaPushState.addr_id))).scalars().all()
    for st in states:
        items.append({"domain": "push", "key": st.addr_id, "label": _push_label(st.addr_id, st.rule_id, descriptions),
                      "value": st.current_value, "unit": None,
                      "group": "推送到附注" if st.domain == "note" else "推送到底稿",
                      "updated_at": _iso(st.updated_at), "rule": f"推送规则 {st.rule_id}"})
    return {"wp_id": str(wp_id), "wp_code": wp_code, "items": items}

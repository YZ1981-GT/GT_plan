"""项目集团关系字段的规范化、两口径同步与派生链接（spec consol-tree-three-code-autobuild）。

集团关系 = 上级企业（名称/代码）+ 最终控制方（名称/代码）+ 与上级关系。它描述的是**企业**，
不是某个项目：同企业代码、同审计年度的合并项目与单户项目必须共享同一份集团关系（需求 1.8）。

本模块职责：
- ``prepare_group_fields``：建项/保存基本信息前的规范化与补齐（空串归 None、USCC 校验、
  关系取值校验；上级=本企业按顶层处理；建项时继承另一口径项目；按上级补控制方；按名称补关系默认）。
- ``propagate_to_counterpart``：保存后把集团关系写到另一口径项目（含其向导回填数据）。
- ``sync_group_links``：任何改变集团结构的写路径之后，按三码重算整年的派生链接 ``parent_project_id``。

同企业另一口径项目的定位**委托** ``parent_company_scope`` 的两个 resolver（不自拼三条件）。
"""

from __future__ import annotations

import copy
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.core import Project
from app.services.group_relation import (
    RELATION_LABELS,
    SELF_REFERENCE_NOTICES,
    effective_parent_code,
    infer_relation_from_name,
    normalize_relation,
    resolve_relation,
    self_reference_kind,
)
from app.services.note_section_catalog import normalize_report_scope
from app.services.parent_company_scope import (
    resolve_consolidated_sibling,
    resolve_parent_standalone_project,
)
from app.services.uscc_validator import format_code_error, normalize_uscc_input, validate_uscc

# 集团关系字段（顺序即向导表单顺序）
GROUP_FIELDS: tuple[str, ...] = (
    "parent_company_name",
    "parent_company_code",
    "relation_to_parent",
    "ultimate_company_name",
    "ultimate_company_code",
)

_UNCHECKED = object()

_SCOPE_LABELS = {"consolidated": "合并", "standalone": "单户"}
_CONFIRMATION_BY_SELF_KIND = {
    "top": "self_top",
    "ultimate": "self_ultimate",
}


def _blank_to_none(value: Any) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    return s or None


def _has_effective_parent(data: Any) -> bool:
    return effective_parent_code(getattr(data, "company_code", None), data.parent_company_code) is not None


def normalize_group_fields(data: Any) -> None:
    """就地规范化并校验集团关系字段（需求 1.3~1.5）。

    - 五个字段空串/空白 ⇒ None，其余去首尾空白；
    - 上级代码、控制方代码非空须通过统一社会信用代码校验；
    - 上级代码**可以**等于本企业代码：表示本企业就是上级企业（前端保存前已请用户确认），
      照存不拒绝，但不当作上级使用（``group_relation.effective_parent_code``）；
    - 与上级关系只能是子公司/分公司（中英文均可），没有有效上级时强制置 None。

    校验失败抛 ``HTTPException(422)``，detail 为中文原因。
    """
    for field in GROUP_FIELDS:
        setattr(data, field, _blank_to_none(getattr(data, field, None)))

    for field, label in (
        ("parent_company_code", "上级企业代码"),
        ("ultimate_company_code", "最终控制方代码"),
    ):
        code = getattr(data, field)
        if code is None:
            continue
        # R1.2：先规范化（NFKC → strip → upper）再校验，入库写规范化值
        normalized = normalize_uscc_input(code)
        if normalized is None:
            setattr(data, field, None)
            continue
        ok, err = validate_uscc(normalized)
        if not ok:
            raise HTTPException(status_code=422, detail=format_code_error(label, err))
        setattr(data, field, normalized)

    try:
        relation = normalize_relation(data.relation_to_parent)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    data.relation_to_parent = relation if _has_effective_parent(data) else None


def validate_group_confirmation(data: Any) -> str | None:
    """按规范化后的三码校验自引用确认合同，并返回现行 self kind。"""
    company_code = _blank_to_none(getattr(data, "company_code", None))
    kind = self_reference_kind(
        company_code,
        getattr(data, "parent_company_code", None),
        getattr(data, "ultimate_company_code", None),
    )
    required = _CONFIRMATION_BY_SELF_KIND.get(kind)
    confirmed = _blank_to_none(getattr(data, "group_relation_confirmation", None))
    codes = {
        "company_code": company_code,
        "parent_company_code": _blank_to_none(getattr(data, "parent_company_code", None)),
        "ultimate_company_code": _blank_to_none(getattr(data, "ultimate_company_code", None)),
    }
    if required is None:
        if confirmed is not None:
            raise HTTPException(
                status_code=409,
                detail={
                    "error_code": "GROUP_RELATION_CONFIRMATION_MISMATCH",
                    "message": "当前集团关系不需要自引用确认，请刷新后重新填写",
                    "required_confirmation": None,
                    "provided_confirmation": confirmed,
                    **codes,
                },
            )
        return kind
    if confirmed is None:
        raise HTTPException(
            status_code=428,
            detail={
                "error_code": "GROUP_RELATION_CONFIRMATION_REQUIRED",
                "message": SELF_REFERENCE_NOTICES[kind],
                "required_confirmation": required,
                **codes,
            },
        )
    if confirmed != required:
        raise HTTPException(
            status_code=409,
            detail={
                "error_code": "GROUP_RELATION_CONFIRMATION_MISMATCH",
                "message": "集团关系确认与当前三码含义不一致，请重新确认",
                "required_confirmation": required,
                "provided_confirmation": confirmed,
                **codes,
            },
        )
    return kind


async def find_counterpart(
    db: AsyncSession,
    *,
    project_id: UUID | None,
    company_code: str | None,
    audit_year: int | None,
    report_scope: str | None,
) -> Project | None:
    """同企业代码、同年度的另一口径项目（合并 ↔ 单户）。

    委托 ``parent_company_scope`` 的两个 resolver（三条件在那里写死，本层不重复），
    字段不齐时 resolver 自己返回 None。
    """
    probe = SimpleNamespace(
        id=project_id,
        company_code=company_code,
        audit_year=audit_year,
        report_scope=report_scope,
    )
    if normalize_report_scope(report_scope) == "consolidated":
        return await resolve_parent_standalone_project(db, probe)  # type: ignore[arg-type]
    return await resolve_consolidated_sibling(db, probe)  # type: ignore[arg-type]


def _counterpart_label(counterpart: Project) -> str:
    scope = _SCOPE_LABELS.get(normalize_report_scope(counterpart.report_scope), "单户")
    name = counterpart.client_name or counterpart.name or ""
    return f"{scope}项目「{name}」"


def inherit_from_counterpart(data: Any, counterpart: Project | None) -> list[str]:
    """建项时：本次未填的集团关系字段从另一口径项目带入（只填空，不覆盖）。"""
    if counterpart is None:
        return []
    inherited = False
    if data.parent_company_code is None and _blank_to_none(counterpart.parent_company_code):
        data.parent_company_code = counterpart.parent_company_code
        data.parent_company_name = data.parent_company_name or counterpart.parent_company_name
        if data.relation_to_parent is None:
            data.relation_to_parent = counterpart.relation_to_parent
        inherited = True
    elif (
        data.relation_to_parent is None
        and data.parent_company_code is not None
        and data.parent_company_code == _blank_to_none(counterpart.parent_company_code)
        and counterpart.relation_to_parent
    ):
        data.relation_to_parent = counterpart.relation_to_parent
        inherited = True
    if data.ultimate_company_code is None and _blank_to_none(counterpart.ultimate_company_code):
        data.ultimate_company_code = counterpart.ultimate_company_code
        data.ultimate_company_name = data.ultimate_company_name or counterpart.ultimate_company_name
        inherited = True
    if not inherited:
        return []
    return [f"已从同企业的{_counterpart_label(counterpart)}带入集团关系"]


async def infer_ultimate_from_parent(
    db: AsyncSession, data: Any, audit_year: int | None
) -> list[str]:
    """控制方代码为空而上级已建项时，沿用上级企业**已填写**的控制方代码（需求 1.9）。

    只抄落库值、不猜：上级自己也没填控制方时保持为空（「上级没有上级 ⇒ 上级即控制方」
    这类推断在上级漏填上级代码时会写出错数，且之后不会被纠正）。
    上级=本企业（本企业就是上级企业）时没有可沿用的上级，不补。
    """
    parent_code = effective_parent_code(getattr(data, "company_code", None), data.parent_company_code)
    if data.ultimate_company_code is not None or parent_code is None:
        return []
    stmt = sa.select(Project).where(
        Project.company_code == parent_code,
        Project.is_deleted == sa.false(),
    )
    if audit_year is not None:
        stmt = stmt.where(Project.audit_year == audit_year)
    rows = list((await db.execute(stmt)).scalars().all())
    # 单户项目优先（集团关系以单户为准，与企业树口径一致）
    rows.sort(key=lambda p: 0 if normalize_report_scope(p.report_scope) == "standalone" else 1)
    for upper in rows:
        ultimate = _blank_to_none(upper.ultimate_company_code)
        if ultimate is None:
            continue
        if ultimate == _blank_to_none(getattr(data, "company_code", None)):
            return []
        data.ultimate_company_code = ultimate
        if data.ultimate_company_name is None:
            data.ultimate_company_name = upper.ultimate_company_name
        return [f"最终控制方已按上级企业补齐为 {upper.ultimate_company_name or ultimate}"]
    return []


def default_relation_by_name(data: Any) -> list[str]:
    """有有效上级而关系未选时，按企业名称补默认关系（需求 2.3）。"""
    if not _has_effective_parent(data) or data.relation_to_parent is not None:
        return []
    data.relation_to_parent = infer_relation_from_name(getattr(data, "client_name", None))
    label = RELATION_LABELS[data.relation_to_parent]
    return [f"与上级关系未填写，已按企业名称默认为「{label}」"]


async def prepare_group_fields(
    db: AsyncSession,
    data: Any,
    *,
    project_id: UUID | None,
    report_scope: str | None,
    inherit: bool,
    previous_parent_code: str | None = None,
    previous_ultimate_code: str | None = None,
) -> list[str]:
    """建项/保存基本信息前处理集团关系字段，返回给用户看的说明（notices）。

    - ``inherit=True``（建项）：先从另一口径项目带入空字段。保存已有项目时不带入
      （用户清空视为有意操作），改由 ``propagate_to_counterpart`` 外推。
    - 控制方代码只在「新建」或「上级代码有变化」时按上级补齐 —— 上级没变而控制方为空，
      视为用户有意清空，不再回填。
    - 有有效上级而关系为空时按名称补默认（不变式：有有效上级 ⇔ 有关系）。
    - 上级=本企业（需求 1.5）：说明按「本企业就是上级企业」/「本企业即为最终控制方」处理；
      只在新建或这层含义变化时说一次，同一组代码再次保存不重复。
    """
    normalize_group_fields(data)
    notices: list[str] = []
    audit_year = getattr(data, "audit_year", None)
    company_code = _blank_to_none(getattr(data, "company_code", None))
    if inherit:
        counterpart = await find_counterpart(
            db,
            project_id=project_id,
            company_code=company_code,
            audit_year=audit_year,
            report_scope=report_scope,
        )
        notices += inherit_from_counterpart(data, counterpart)
    parent_changed = inherit or data.parent_company_code != _blank_to_none(previous_parent_code)
    if parent_changed:
        notices += await infer_ultimate_from_parent(db, data, audit_year)
    notices += default_relation_by_name(data)

    kind = validate_group_confirmation(data)
    previous_kind = None if inherit else self_reference_kind(
        company_code, previous_parent_code, previous_ultimate_code
    )
    if kind is not None and kind != previous_kind:
        notices.append(SELF_REFERENCE_NOTICES[kind])
    return notices


def _group_values(obj: Any) -> dict[str, str | None]:
    return {f: _blank_to_none(getattr(obj, f, None)) for f in GROUP_FIELDS}


def apply_group_values(project: Project, values: dict[str, str | None]) -> bool:
    """把集团关系写到项目的 ORM 列与向导回填数据（深拷贝后整体重赋值，保证 JSONB 变更被追踪）。

    返回是否有变化。只处理 ``GROUP_FIELDS`` 内的键。
    """
    values = {k: v for k, v in values.items() if k in GROUP_FIELDS}
    changed = False
    for key, value in values.items():
        if _blank_to_none(getattr(project, key, None)) != value:
            setattr(project, key, value)
            changed = True
    if isinstance(project.wizard_state, dict):
        ws = copy.deepcopy(project.wizard_state)
        basic = ws.get("steps", {}).get("basic_info", {})
        data = basic.get("data") if isinstance(basic, dict) else None
        if isinstance(data, dict) and any(data.get(k) != v for k, v in values.items()):
            data.update(values)
            project.wizard_state = ws
            changed = True
    return changed


async def propagate_to_counterpart(
    db: AsyncSession, project: Project, *, role_change_baseline: dict[UUID, str | None] | None = None,
) -> list[str]:
    """保存后：把本项目的集团关系写到另一口径项目（ORM 列 + 向导回填数据，需求 1.8）。"""
    counterpart = await find_counterpart(
        db,
        project_id=project.id,
        company_code=_blank_to_none(project.company_code),
        audit_year=project.audit_year,
        report_scope=project.report_scope,
    )
    if counterpart is None:
        return []
    values = _group_values(project)
    if _group_values(counterpart) == values:
        return []
    if role_change_baseline is not None:
        role_change_baseline.setdefault(counterpart.id, counterpart.relation_to_parent)
    apply_group_values(counterpart, values)
    return [f"已同步集团关系到同企业的{_counterpart_label(counterpart)}"]


# ─────────────────────────────── 派生链接（spec 任务 6） ───────────────────────────────

_PENDING_BROADCAST = "group_links.pending_broadcast"
_LISTENERS_ON = "group_links.listeners"


def _flush_pending_broadcast(session: Any) -> None:
    nested = session.get_nested_transaction()
    transaction = nested or session.get_transaction()
    queues = session.info.get(_PENDING_BROADCAST, {})
    pending = queues.pop(transaction, {})
    if not pending:
        return
    if nested is not None:
        # 保存点成功只合并队列，必须等外层事务提交才让前端重读。
        parent = queues.setdefault(nested.parent, {})
        for key, count in pending.items():
            parent[key] = parent.get(key, 0) + count
        return
    from app.services.consol_note_stale_handler import _emit_consol_note_stale
    from app.services.consol_push_service import broadcast_stale
    from app.services.consol_scope_service import _emit_scope_changed

    for project_id, year in sorted(pending, key=lambda item: (str(item[0]), item[1] or 0)):
        _emit_scope_changed(project_id, year)
        # 合并试算 / 附注已标待更新 ⇒ 合并页同时出「建议重新推送」「建议重新汇总」提示（R2.3）；
        # 树变动没有单一来源企业，source_project_id 填该合并项目本身（前端不读该字段）
        broadcast_stale([project_id], year, project_id)
        _emit_consol_note_stale(project_id, year, None, pending[(project_id, year)],
                                reason="group_tree_changed")


def _drop_pending_broadcast(session: Any, transaction: Any) -> None:
    queues = session.info.get(_PENDING_BROADCAST, {})
    queues.pop(transaction, None)


def _broadcast_after_commit(
    db: AsyncSession, project_ids: set[UUID], year: int, note_counts: dict[UUID, int] | None = None,
) -> None:
    """合并范围变更广播挂到提交之后（前端收到广播会立刻重取企业树，提交前推送会读到旧数据）；回滚则丢弃。"""
    if not project_ids:
        return
    from sqlalchemy import event

    session = db.sync_session
    transaction = session.get_nested_transaction() or session.get_transaction()
    pending = session.info.setdefault(_PENDING_BROADCAST, {}).setdefault(transaction, {})
    for pid in project_ids:
        key = (pid, year)
        pending[key] = pending.get(key, 0) + (note_counts or {}).get(pid, 0)
    if not session.info.get(_LISTENERS_ON):
        event.listen(session, "after_commit", _flush_pending_broadcast)
        event.listen(session, "after_transaction_end", _drop_pending_broadcast)
        session.info[_LISTENERS_ON] = True


async def sync_group_links(
    db: AsyncSession,
    year: int | None,
    *,
    role_change_baseline: dict[UUID, str | None] | None = None,
    notices: list[str] | None = None,
) -> set[UUID]:
    """按三码重算该审计年度全部项目的派生链接 ``parent_project_id``（ADR-CTREE-001，需求 7.1~7.3）。

    - 一次推导整年（与建项顺序无关，P5），只写值有变化的行；
    - 受影响的合并项目（变化行的新旧上级）⇒ 合并试算标陈旧 + 提交后广播合并范围变更；
    - 可选 ``role_change_baseline`` 用于在已写入新值时传入写入前角色；父链接不变的子/分公司转换也会失效其旧新上级；
    - 可选 ``notices``：合并项目退出原上级树时追加中文说明（已审批分录随之移出，见 ``group_link_exit_notices``）；
    - 只 flush 不 commit（调用方统一提交）。返回受影响的合并项目 id。
    """
    if year is None:
        return set()
    from app.services.group_topology_lock import lock_topology_years

    await lock_topology_years(db, [year])
    from app.models.consolidation_models import ConsolTrial
    from app.services.consol_group_tree import _derive_links, build_entity_graph, load_year_records
    from app.services.group_relation import RELATION_BRANCH

    records = await load_year_records(db, year)
    graph = build_entity_graph(records, year)
    links = _derive_links(graph)
    affected: set[UUID] = set()
    if role_change_baseline and any(
        rec.id in role_change_baseline and role_change_baseline[rec.id] != rec.relation_to_parent
        for rec in records
    ):
        previous = build_entity_graph([
            replace(rec, relation_to_parent=role_change_baseline[rec.id])
            if rec.id in role_change_baseline else rec
            for rec in records
        ], year)
        for code, entity in graph.entities.items():
            # 空角色等效于子公司；只有实际展开方式改变才需要过期。
            if (entity.relation == RELATION_BRANCH) == (previous.entities[code].relation == RELATION_BRANCH):
                continue
            source = entity.consol or entity.standalone
            if source is not None:
                affected.update(pid for pid in (source.parent_project_id, links.get(source.id)) if pid)
    updates: list[tuple[UUID, UUID | None]] = []
    for rec in records:
        new = links.get(rec.id)
        if new == rec.parent_project_id:
            continue
        updates.append((rec.id, new))
        affected.update(pid for pid in (rec.parent_project_id, new) if pid is not None)
    if notices is not None and updates:
        from app.services.group_link_exit_notices import consol_exit_notices

        notices.extend(await consol_exit_notices(db, year, records, links, updates))
    chain = await _with_ancestors(db, affected)
    for project_id, new in updates:
        await db.execute(
            sa.update(Project).where(Project.id == project_id).values(parent_project_id=new)
        )
    if affected:
        # 批量改挂可能同时移动中间节点，新旧祖先都消费过先后两份树。
        chain |= await _with_ancestors(db, affected)
        await db.execute(
            sa.update(ConsolTrial)
            .where(
                ConsolTrial.project_id.in_(chain),
                ConsolTrial.year == year,
                ConsolTrial.is_deleted == sa.false(),
                ConsolTrial.is_stale == sa.false(),
            )
            .values(is_stale=True)
            .execution_options(synchronize_session=False)
        )
        await _mark_consol_reports_stale(db, chain, year)
        note_counts = await _mark_consol_notes_stale(db, chain, year)
        _broadcast_after_commit(db, chain, year, note_counts)
    await db.flush()
    return affected


async def _with_ancestors(db: AsyncSession, project_ids: set[UUID]) -> set[UUID]:
    """项目集合加上它们沿派生链接 ``parent_project_id`` 的全部上级（读本事务刚写的链接；已见过的不再走，防环）。"""
    seen = set(project_ids)
    frontier = set(project_ids)
    while frontier:
        parents = (await db.execute(
            sa.select(Project.parent_project_id).where(
                Project.id.in_(frontier), Project.parent_project_id.is_not(None),
            )
        )).scalars().all()
        frontier = {pid for pid in parents if pid not in seen}
        seen |= frontier
    return seen


async def _mark_consol_reports_stale(db: AsyncSession, project_ids: set[UUID], year: int) -> None:
    from app.models.report_generation_models import ReportGenerationRun
    from app.models.report_models import FinancialReport

    scope = (
        ReportGenerationRun.project_id.in_(project_ids),
        ReportGenerationRun.year == year,
        ReportGenerationRun.operation_id.is_not(None),
    )
    run_ids = sa.select(ReportGenerationRun.id).where(*scope)
    await db.execute(
        sa.update(FinancialReport).where(
            FinancialReport.project_id.in_(project_ids), FinancialReport.year == year,
            FinancialReport.is_deleted == sa.false(), FinancialReport.run_id.in_(run_ids),
        ).values(is_stale=True).execution_options(synchronize_session=False)
    )
    # 正式读取看运行状态，不只看当前报表槽位；保留历史行快照、摘要和文件。
    await db.execute(
        sa.update(ReportGenerationRun).where(*scope, ReportGenerationRun.status == "succeeded")
        .values(status="stale").execution_options(synchronize_session=False)
    )


async def _mark_consol_notes_stale(db: AsyncSession, project_ids: set[UUID], year: int) -> dict[UUID, int]:
    """合并附注标待更新（原因：集团架构已变化）；已待更新的行保留原有原因。返回 ``{项目: 本次标记行数}``。"""
    from app.models.consol_note_data_models import ConsolNoteData
    from app.services.consol_note_stale_state import ConsolNoteStaleSource, stale_values

    where = (
        ConsolNoteData.project_id.in_(project_ids),
        ConsolNoteData.year == year,
        ConsolNoteData.is_stale == sa.false(),
    )
    rows = (await db.execute(
        sa.select(ConsolNoteData.project_id, sa.func.count()).where(*where).group_by(ConsolNoteData.project_id)
    )).all()
    if rows:
        await db.execute(
            sa.update(ConsolNoteData).where(*where)
            .values(**stale_values(ConsolNoteStaleSource.GROUP_TREE_CHANGED))
            .execution_options(synchronize_session=False)
        )
    return {pid: int(n) for pid, n in rows}


async def sync_group_links_for(db: AsyncSession, *projects: Any) -> set[UUID]:
    """对若干项目涉及的审计年度逐一重算链接（删除、恢复、改报表类型等写路径用）。"""
    from app.services.project_audit_year import resolve_project_audit_year

    years = sorted({y for y in (resolve_project_audit_year(p) for p in projects if p is not None) if y})
    affected: set[UUID] = set()
    for year in years:
        affected |= await sync_group_links(db, year)
    return affected


# ─────────────────────────────── 拖拽改上级（spec consol-autotree-linkage-closure R3）───────────────────────────────

FIELD_LABELS: dict[str, str] = {
    "parent_company_name": "上级企业名称",
    "parent_company_code": "上级企业代码",
    "relation_to_parent": "与上级关系",
    "ultimate_company_name": "最终控制方",
    "ultimate_company_code": "最终控制方代码",
}


async def _company_name_in_year(db: AsyncSession, code: str, year: int | None) -> str | None:
    """企业代码在本年度项目上的企业名称（单户项目优先，与企业树口径一致）；没有建项返回 None。"""
    stmt = sa.select(Project).where(Project.company_code == code, Project.is_deleted == sa.false())
    if year is not None:
        stmt = stmt.where(Project.audit_year == year)
    rows = list((await db.execute(stmt)).scalars().all())
    rows.sort(key=lambda p: 0 if normalize_report_scope(p.report_scope) == "standalone" else 1)
    return next((_blank_to_none(p.client_name) for p in rows if _blank_to_none(p.client_name)), None)


async def reparent_project(
    db: AsyncSession,
    project: Project,
    new_code: str | None,
    *,
    name_hint: str | None = None,
    expected_parent_code: str | None | object = _UNCHECKED,
) -> dict[str, Any]:
    """调整上级企业（「合并」总览页拖拽，ADR-CAL-005）：同企业同年度的合并项目与单户项目同写。

    - 上级企业代码；上级企业名称取新上级本年度项目的企业名称（单户优先），没有建项时用 ``name_hint``；
    - 与上级关系：有有效上级时保留原值、缺省按名称；否则清空（``resolve_relation``）；
    - 最终控制方为空时沿用新上级已填的控制方（``infer_ultimate_from_parent``，只抄不猜）；
    - ORM 列与向导回填数据一起写（``apply_group_values``），再按三码重算整年派生链接
      （受影响合并项目的合并试算标待更新 + 提交后广播）。
    校验：上级代码非空须通过统一社会信用代码校验（422）；形成循环（同年度）⇒ 400。
    只 flush 不 commit。返回 ``{synced: [{id, name, report_scope, fields}], parent_company_name, notices}``。
    """
    from app.services.consol_group_tree import load_year_records, would_form_cycle
    from app.services.group_relation import resolve_relation
    from app.services.project_audit_year import resolve_project_audit_year

    # 服务层也统一规范化，避免绕过路由的调用方把小写、全角或首尾空白写入数据库。
    new_value = normalize_uscc_input(new_code)
    own_code = normalize_uscc_input(project.company_code)
    year = resolve_project_audit_year(project)
    from app.services.group_topology_lock import lock_topology_years

    await lock_topology_years(db, [year])
    await db.refresh(project)
    if expected_parent_code is not _UNCHECKED:
        current_parent_code = normalize_uscc_input(project.parent_company_code)
        expected_code = normalize_uscc_input(expected_parent_code)
        if current_parent_code != expected_code:
            raise HTTPException(
                status_code=409,
                detail={
                    "error_code": "PARENT_CODE_CONFLICT",
                    "message": "企业树已被他人调整，已刷新为最新结构",
                    "current_parent_company_code": current_parent_code,
                },
            )
    if resolve_project_audit_year(project) != year:
        raise HTTPException(status_code=409, detail="项目年度已变化，请刷新后重试")
    own_code = normalize_uscc_input(project.company_code)
    if new_value is not None:
        ok, err = validate_uscc(new_value)
        if not ok:
            raise HTTPException(status_code=422, detail=format_code_error("上级企业代码", err))
        if own_code and year is not None and would_form_cycle(
            await load_year_records(db, year), year, own_code, new_value,
        ):
            raise HTTPException(status_code=400, detail="该调整会形成循环引用（项目成为自己的祖先）")

    counterpart = await find_counterpart(
        db, project_id=project.id, company_code=own_code, audit_year=year, report_scope=project.report_scope,
    )
    targets = [t for t in (project, counterpart) if t is not None]
    parent_name = None
    if new_value is not None:
        parent_name = await _company_name_in_year(db, new_value, year) or _blank_to_none(name_hint)
    notices: list[str] = []
    ultimate: dict[str, str | None] = {}
    if any(_blank_to_none(t.ultimate_company_code) is None for t in targets):
        probe = SimpleNamespace(company_code=own_code, parent_company_code=new_value,
                                ultimate_company_code=None, ultimate_company_name=None)
        notices += await infer_ultimate_from_parent(db, probe, year)
        if probe.ultimate_company_code is not None:
            ultimate = {"ultimate_company_code": probe.ultimate_company_code,
                        "ultimate_company_name": probe.ultimate_company_name}
    synced: list[dict[str, Any]] = []
    previous_roles = {target.id: target.relation_to_parent for target in targets}
    for target in targets:
        before = _group_values(target)
        values: dict[str, str | None] = {
            "parent_company_code": new_value,
            "parent_company_name": parent_name,
            "relation_to_parent": resolve_relation(
                target.relation_to_parent, new_value, target.client_name, target.company_code),
        }
        if _blank_to_none(target.ultimate_company_code) is None:
            values.update(ultimate)
        apply_group_values(target, values)
        after = _group_values(target)
        synced.append({
            "id": str(target.id),
            "name": target.client_name or target.name,
            "report_scope": normalize_report_scope(target.report_scope),
            "fields": [FIELD_LABELS[f] for f in GROUP_FIELDS if before[f] != after[f]],
        })
    if new_value is not None and parent_name is None:
        notices.append(f"上级企业 {new_value} 本年度尚未建项，上级企业名称暂未填写")
    await sync_group_links(db, year, role_change_baseline=previous_roles, notices=notices)
    return {"synced": synced, "parent_company_name": parent_name, "notices": notices}


async def update_group_relationship(
    db: AsyncSession,
    project: Project,
    *,
    parent_company_code: str | None,
    ultimate_company_code: str | None,
    relation_to_parent: str | None,
    sync_links: bool = True,
    validate_cycle: bool = True,
    role_change_baseline: dict[UUID, str | None] | None = None,
) -> dict[str, Any]:
    """显式更新三码关系，供导出回导使用；同企业两口径同写，只 flush 不 commit。

    与拖拽的 ``reparent_project`` 不同，本入口把最终控制方和关系也视为用户确认值，
    且可延迟到整批结束再重算年度链接。
    """
    from app.services.consol_group_tree import load_year_records, would_form_cycle
    from app.services.project_audit_year import resolve_project_audit_year

    own_code = _blank_to_none(project.company_code)
    year = resolve_project_audit_year(project)
    from app.services.group_topology_lock import lock_topology_years

    await lock_topology_years(db, [year])
    await db.refresh(project)
    if resolve_project_audit_year(project) != year:
        raise HTTPException(status_code=409, detail="项目年度已变化，请刷新后重试")
    own_code = _blank_to_none(project.company_code)
    probe = SimpleNamespace(
        company_code=own_code,
        client_name=project.client_name,
        parent_company_name=None,
        parent_company_code=parent_company_code,
        relation_to_parent=relation_to_parent,
        ultimate_company_name=None,
        ultimate_company_code=ultimate_company_code,
    )
    normalize_group_fields(probe)
    parent_code = probe.parent_company_code
    if validate_cycle and own_code and year is not None and parent_code is not None:
        if would_form_cycle(await load_year_records(db, year), year, own_code, parent_code):
            raise HTTPException(status_code=400, detail="该调整会形成循环引用（项目成为自己的祖先）")

    parent_name = None
    if parent_code is not None:
        parent_name = await _company_name_in_year(db, parent_code, year)
        if parent_name is None:
            raise HTTPException(status_code=422, detail="上级企业在本审计年度尚未建项")
    ultimate_name = None
    if probe.ultimate_company_code is not None:
        if probe.ultimate_company_code == own_code:
            ultimate_name = project.client_name
        else:
            ultimate_name = await _company_name_in_year(db, probe.ultimate_company_code, year)
            if ultimate_name is None:
                raise HTTPException(status_code=422, detail="最终控制方在本审计年度尚未建项")

    counterpart = await find_counterpart(
        db, project_id=project.id, company_code=own_code,
        audit_year=year, report_scope=project.report_scope,
    )
    targets = [target for target in (project, counterpart) if target is not None]
    previous_roles = role_change_baseline if role_change_baseline is not None else {}
    for target in targets:
        previous_roles.setdefault(target.id, target.relation_to_parent)
    values = {
        "parent_company_name": parent_name,
        "parent_company_code": parent_code,
        "relation_to_parent": resolve_relation(
            probe.relation_to_parent, parent_code, project.client_name, own_code
        ),
        "ultimate_company_name": ultimate_name,
        "ultimate_company_code": probe.ultimate_company_code,
    }
    synced: list[dict[str, Any]] = []
    for target in targets:
        before = _group_values(target)
        apply_group_values(target, values)
        after = _group_values(target)
        synced.append({
            "id": str(target.id),
            "name": target.client_name or target.name,
            "report_scope": normalize_report_scope(target.report_scope),
            "fields": [FIELD_LABELS[field] for field in GROUP_FIELDS if before[field] != after[field]],
        })
    notices: list[str] = []
    if sync_links:
        await sync_group_links(db, year, role_change_baseline=previous_roles, notices=notices)
    return {
        "synced": synced,
        "parent_company_name": parent_name,
        "ultimate_company_name": ultimate_name,
        "notices": notices,
    }


__all__ = [
    "FIELD_LABELS",
    "GROUP_FIELDS",
    "apply_group_values",
    "default_relation_by_name",
    "find_counterpart",
    "infer_ultimate_from_parent",
    "inherit_from_counterpart",
    "normalize_group_fields",
    "prepare_group_fields",
    "propagate_to_counterpart",
    "validate_group_confirmation",
    "reparent_project",
    "update_group_relationship",
    "sync_group_links",
    "sync_group_links_for",
]

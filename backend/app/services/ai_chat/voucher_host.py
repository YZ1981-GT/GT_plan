"""凭证宿主：上下文只含这张凭证的分录、可见底稿上的抽凭行和识别文字。

权限与底稿宿主同一道门（``workpaper.ai_context`` / ``ai_read``，写动作走
``workpaper.ai_generate``）。登录不够。看不到任何抽中它的底稿就拒绝；
看得到一部分时，看不到的底稿行和只挂在那些底稿上的识别文字不进上下文。
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.ai_chat.access import AI_ENTRY_FAMILY, _WP_READ_GATE, _WP_WRITE_GATE
from app.services.ai_chat.contracts import (
    HOST_WRITE_ACTIONS,
    AiChatAction,
    AiChatDenialCode,
    HostRef,
    HostType,
)
from app.services.voucher_identity import VoucherKey, voucher_label
from app.services.wp_visibility.entry_integration import try_gate_wp

_HOST_ID_LIMIT = 600


def canonical_key(raw: str | None) -> str | None:
    """凭证键规范串。格式不对、缺号或缺日期、超长 → None。"""
    text = (raw or "").strip()
    if not text or len(text) > _HOST_ID_LIMIT:
        return None
    try:
        vk = VoucherKey.from_str(text)
        vk.date_value  # noqa: B018 — 日期必须能解析
    except ValueError:
        return None
    if not vk.voucher_no or not vk.voucher_date:
        return None
    canonical = vk.to_str()
    if len(canonical) > _HOST_ID_LIMIT:
        return None
    return canonical


async def _audit_year(db: AsyncSession, project_id: UUID) -> int | None:
    from app.models.core import Project

    year = (
        await db.execute(
            sa.select(Project.audit_year).where(
                Project.id == project_id,
                Project.is_deleted == sa.false(),
            )
        )
    ).scalar_one_or_none()
    return int(year) if year is not None else None


async def sampling_places(db: AsyncSession, project_id: UUID, key: str) -> tuple[int | None, list[Any]]:
    """本项目抽凭表里抽中这张凭证的行。不过滤可见性，调用方自己过门。"""
    from fastapi import HTTPException

    from app.services.voucher_sampling_batch import BATCH_TARGETS
    from app.services.voucher_sampling_ledger import (
        _resolve_manual,
        _sheet_rows,
        collect_places,
        generated_workpapers,
        project_year,
    )

    try:
        year = await project_year(db, project_id)
    except HTTPException:
        return None, []
    workpapers = await generated_workpapers(db, project_id)
    codes = {t.wp_code for t in BATCH_TARGETS}
    candidates = {code: wp for code, wp in workpapers.items() if code in codes}
    targets = [t for t in BATCH_TARGETS if t.wp_code in candidates]
    stored = await _sheet_rows(
        db,
        sorted({candidates[t.wp_code]["wp_id"] for t in targets}),
        sorted({t.item_id for t in targets if t.shape != "indexed"}),
        sorted({t.index_prefix for t in targets if t.shape == "indexed" and t.index_prefix}),
    )
    places, _skipped = collect_places(targets, candidates, stored)
    await _resolve_manual(db, project_id, year, places)
    return year, [p for p in places if p.key == key]


async def _gate_one(db: AsyncSession, user: Any, wp_id: UUID, *, write: bool) -> Any:
    entrypoint, method, gate_action = _WP_WRITE_GATE if write else _WP_READ_GATE
    return await try_gate_wp(
        db,
        user,
        entrypoint=entrypoint,
        action=gate_action,
        method=method,
        wp_id=wp_id,
        entry_family=AI_ENTRY_FAMILY,
    )


async def gate_voucher_workpapers(
    db: AsyncSession,
    user: Any,
    resource_id: str,
    project_id: UUID | None,
    action: AiChatAction,
) -> AiChatDenialCode | tuple[UUID, list[UUID], bool]:
    """至少一张抽中该凭证的底稿过底稿宿主同一道门才允许。"""
    if project_id is None:
        return AiChatDenialCode.access_denied
    key = canonical_key(resource_id)
    if key is None:
        return AiChatDenialCode.invalid_resource_id
    year, places = await sampling_places(db, project_id, key)
    if year is None or not places:
        return AiChatDenialCode.resource_not_found
    write = action in HOST_WRITE_ACTIONS
    visible: list[UUID] = []
    readonly_flags: list[bool] = []
    for wp_id in sorted({UUID(p.wp_id) for p in places}, key=str):
        ctx = await _gate_one(db, user, wp_id, write=write)
        if ctx is None:
            continue
        if ctx.project_id != project_id:
            return AiChatDenialCode.cross_project
        visible.append(wp_id)
        readonly_flags.append(bool(getattr(ctx, "readonly", False)))
    if not visible:
        return AiChatDenialCode.access_denied
    return project_id, visible, all(readonly_flags)


async def authorize_voucher(resolver: Any, user: Any, principal_id: UUID, resource_id: str, action: AiChatAction, role: str | None, project_hint: UUID | None) -> Any:
    """抽中它的底稿逐张走底稿宿主同一道门。登录不够。"""
    gated = await gate_voucher_workpapers(resolver._db, user, resource_id, project_hint, action)
    if isinstance(gated, AiChatDenialCode):
        return resolver._deny(principal_id, project_hint, gated)
    project_id, visible_ids, readonly = gated
    scope, unbounded = await resolver._resolve_scope(user, project_id)
    from app.services.ai_chat.contracts import AccessDecision

    return AccessDecision(
        allowed=True,
        principal_id=principal_id,
        project_id=project_id,
        cycle_scope=scope,
        allowed_actions=resolver._effective_actions(role, project_bound=True, readonly=readonly),
        scope_unbounded=unbounded,
        detail={"visible_wp_ids": ",".join(str(i) for i in visible_ids)},
    )


async def locate_voucher(db: AsyncSession, host: HostRef) -> Any:
    """反查项目与年度。没有抽中这张凭证的底稿行 → 不存在。不读展示名。"""
    from app.services.ai_chat.host_context import HostLocator

    key = canonical_key(host.id)
    if key is None:
        return AiChatDenialCode.invalid_resource_id.value
    if host.project_id_assertion is None:
        return AiChatDenialCode.access_denied.value
    year = await _audit_year(db, host.project_id_assertion)
    if year is None:
        return AiChatDenialCode.resource_not_found.value
    found_year, places = await sampling_places(db, host.project_id_assertion, key)
    if found_year is None or not places:
        return AiChatDenialCode.resource_not_found.value
    return HostLocator(
        host_type=HostType.voucher,
        resource_id=key,
        project_id=host.project_id_assertion,
        year=year,
        canonical_ref=HostRef(
            type=HostType.voucher,
            id=key,
            project_id_assertion=host.project_id_assertion,
            year_assertion=year,
        ),
    )


def label_voucher(resource_id: str) -> str:
    try:
        return "凭证 " + voucher_label(VoucherKey.from_str(resource_id))
    except ValueError:
        return "凭证"


async def raw_recognition_links(
    db: AsyncSession, project_id: UUID, key: str,
) -> list[tuple[str, str, str, str]]:
    """(附件 id, 底稿 id, 文件名, 识别文字)。不过滤可见性。"""
    from app.models.attachment_models import Attachment
    from app.models.workpaper_models import WorkingPaper
    from app.models.wp_optimization_models import EvidenceLink

    rows = (
        await db.execute(
            sa.select(
                Attachment.id,
                EvidenceLink.wp_id,
                Attachment.file_name,
                Attachment.ocr_text,
            )
            .join(Attachment, Attachment.id == EvidenceLink.attachment_id)
            .join(WorkingPaper, WorkingPaper.id == EvidenceLink.wp_id)
            .where(
                EvidenceLink.voucher_key == key,
                WorkingPaper.project_id == project_id,
                WorkingPaper.is_deleted == sa.false(),
                Attachment.project_id == project_id,
                Attachment.is_deleted == sa.false(),
            )
        )
    ).all()
    return [
        (str(att_id), str(wp_id), name or "", text or "")
        for att_id, wp_id, name, text in rows
    ]


def texts_for_visible(
    links: list[tuple[str, str, str, str]], visible: set[str],
) -> list[tuple[str, str]]:
    """只保留至少挂在一张可见底稿上的附件识别文字。"""
    grouped: dict[str, dict[str, Any]] = {}
    for att_id, wp_id, name, text in links:
        item = grouped.setdefault(att_id, {"name": name, "text": "", "wps": set()})
        item["wps"].add(str(wp_id))
        if name and not item["name"]:
            item["name"] = name
        if text.strip() and not item["text"]:
            item["text"] = text
    out: list[tuple[str, str]] = []
    for item in grouped.values():
        if item["wps"] & visible and str(item["text"]).strip():
            out.append((item["name"] or "附件", item["text"]))
    return out


async def ledger_brief(db: AsyncSession, project_id: UUID, year: int, key: str) -> str:
    from app.services.voucher_sampling_ledger import voucher_ledger_facts

    facts = await voucher_ledger_facts(db, project_id, year, key)
    if not facts or not facts.get("line_count"):
        return ""
    accounts = "、".join(
        f"{code} {name}".strip()
        for code, name in (facts.get("account_names") or {}).items()
    )
    text = (
        f"账面分录：{facts.get('summary') or ''}；"
        f"借方合计 {facts.get('debit_total')}；"
        f"贷方合计 {facts.get('credit_total')}；"
        f"{facts.get('line_count')} 笔"
    )
    if accounts:
        text += f"；{accounts}"
    return text


def render_voucher_context(
    *, ledger_text: str, places: list[Any], ocr: list[tuple[str, str]],
) -> str:
    parts: list[str] = []
    if ledger_text.strip():
        parts.append(ledger_text.strip())
    for place in places:
        facts = place.facts
        parts.append(
            f"底稿 {place.wp_code} {place.sheet_name}：{facts.summary} "
            f"金额 {facts.amount} 科目 {facts.account_code}"
        )
    for name, text in ocr:
        parts.append(f"附件 {name} 识别文字：{text}")
    return "\n".join(parts)


async def load_voucher_text(db: AsyncSession, host: Any, user: Any) -> str:
    """已授权之后组装正文。再次过门，不信任调用方传来的底稿清单。"""
    if user is None or getattr(host, "project_id", None) is None:
        return ""
    key = canonical_key(getattr(host, "resource_id", None))
    if key is None:
        return ""
    year, places = await sampling_places(db, host.project_id, key)
    visible: list[UUID] = []
    for wp_id in sorted({UUID(p.wp_id) for p in places}, key=str):
        if await _gate_one(db, user, wp_id, write=False) is not None:
            visible.append(wp_id)
    vis = {str(i) for i in visible}
    kept = [p for p in places if p.wp_id in vis]
    ledger = ""
    ocr: list[tuple[str, str]] = []
    if vis:
        if year is not None:
            ledger = await ledger_brief(db, host.project_id, year, key)
        links = await raw_recognition_links(db, host.project_id, key)
        ocr = texts_for_visible(links, vis)
    return render_voucher_context(ledger_text=ledger, places=kept, ocr=ocr)

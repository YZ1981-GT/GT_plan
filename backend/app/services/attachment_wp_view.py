"""底稿关联附件的统一视图（spec attachment-evidence-intake 需求 4.1、4.5，ADR-AEI-07）。

来源：整稿关联（associated）∪ ``reference`` 指向本底稿（referenced）∪ 本底稿函证挂载（confirmation）∪ 本底稿证据链接
（evidence_link，行级 / 单元格级）。按附件去重，多来源合并进 ``sources``；主来源优先级
associated > referenced > confirmation > evidence_link。每项另带 ``evidence_positions``（本底稿的行级位置）与
``linked_wp_count``（整稿关联的底稿数）。

组装逻辑原在 ``AttachmentService.get_wp_attachments``（spec attachment-workpaper-linkage-convergence Task 2.2 / 3.1），
挪到这里后服务层方法只做委托：``attachment_service.py`` 已超行数门，新来源不再往里加。
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any
from uuid import UUID

import sqlalchemy as sa

from app.models.attachment_models import Attachment, AttachmentWorkingPaper

if TYPE_CHECKING:
    from app.services.attachment_service import AttachmentService


def _fail_open(event: str, **fields: Any) -> None:
    from app.services.attachment_wp_fail_open import log_awp_fail_open

    log_awp_fail_open(event, **fields)


def _add_source(by_id: dict[str, dict], svc: "AttachmentService", att: Attachment, source: str) -> dict:
    aid = str(att.id)
    row = by_id.get(aid)
    if row is None:
        row = svc._to_dict(att)
        row["source"] = source
        row["sources"] = [source]
        row["association_type"] = None
        by_id[aid] = row
    elif source not in row["sources"]:
        row["sources"].append(source)
    return row


async def linked_wp_id_sets(db, attachment_ids: Iterable[str | UUID]) -> dict[str, set[UUID]]:
    """每个附件出现在哪些底稿：整稿关联 ∪ 行级证据链接 ∪ ``reference`` 指向的底稿（去重）。

    函证挂载由函证模块管理（统一视图里单独标「函证回函」），不计入。行级上传只写证据链接（ADR-AEI-02），
    只数整稿关联会把它们算成「未关联底稿」。
    """
    from app.models.wp_optimization_models import EvidenceLink

    ids = [UUID(str(aid)) for aid in attachment_ids]
    out: dict[str, set[UUID]] = {str(aid): set() for aid in ids}
    if not ids:
        return out
    for model in (AttachmentWorkingPaper, EvidenceLink):
        rows = (await db.execute(
            sa.select(model.attachment_id, model.wp_id).where(model.attachment_id.in_(ids))
        )).all()
        for aid, wid in rows:
            if wid is not None:
                out.setdefault(str(aid), set()).add(wid)
    ref_rows = (await db.execute(
        sa.select(Attachment.id, Attachment.reference_id).where(
            Attachment.id.in_(ids),
            Attachment.reference_type == "working_paper",
            Attachment.reference_id.is_not(None),
        )
    )).all()
    for aid, wid in ref_rows:
        out.setdefault(str(aid), set()).add(wid)
    return out


async def linked_wp_counts(db, attachment_ids: Iterable[str | UUID]) -> dict[str, int]:
    """每个附件出现在几张底稿（口径见 :func:`linked_wp_id_sets`）。"""
    return {aid: len(wps) for aid, wps in (await linked_wp_id_sets(db, attachment_ids)).items()}


async def linked_wp_codes(db, attachment_ids: Iterable[str | UUID]) -> dict[str, dict[str, Any] | None]:
    """每个附件的主关联底稿 ``{wp_id, wp_code}``（附件管理页「关联底稿」跳转 chip 用）。

    口径同 :func:`linked_wp_id_sets`（整稿关联 ∪ 行级证据链接 ∪ reference），只取与附件
    同项目、未删除的底稿；一个附件挂多张底稿时按 wp_code 排序取第一张（chip 只跳一处）。
    无关联底稿 → ``None``。
    """
    from app.models.workpaper_models import WorkingPaper, WpIndex

    ids = [UUID(str(aid)) for aid in attachment_ids]
    out: dict[str, dict[str, Any] | None] = {str(aid): None for aid in ids}
    if not ids:
        return out
    wp_sets = await linked_wp_id_sets(db, ids)
    all_wids = sorted({wid for wps in wp_sets.values() for wid in wps})
    if not all_wids:
        return out
    rows = (await db.execute(
        sa.select(WorkingPaper.id, WpIndex.wp_code)
        .join(WpIndex, WpIndex.id == WorkingPaper.wp_index_id)
        .where(
            WorkingPaper.id.in_(all_wids),
            WorkingPaper.is_deleted == sa.false(),
        )
    )).all()
    code_by_wid = {str(wid): code for wid, code in rows}
    for aid, wids in wp_sets.items():
        visible = sorted((str(wid) for wid in wids if str(wid) in code_by_wid), key=lambda w: code_by_wid[w])
        if visible:
            out[aid] = {"wp_id": visible[0], "wp_code": code_by_wid[visible[0]]}
    return out


async def linked_workpapers(db, attachment_id: UUID) -> list[dict]:
    """附件出现的底稿清单（编码 / 名称），只取与附件同项目、未删除的底稿，按编码排序。"""
    from app.models.workpaper_models import WorkingPaper, WpIndex

    project_id = (await db.execute(
        sa.select(Attachment.project_id).where(Attachment.id == attachment_id)
    )).scalar_one_or_none()
    wp_ids = (await linked_wp_id_sets(db, [attachment_id])).get(str(attachment_id)) or set()
    if project_id is None or not wp_ids:
        return []
    rows = (await db.execute(
        sa.select(WorkingPaper.id, WpIndex.wp_code, WpIndex.wp_name)
        .join(WpIndex, WpIndex.id == WorkingPaper.wp_index_id)
        .where(
            WorkingPaper.id.in_(list(wp_ids)),
            WorkingPaper.project_id == project_id,
            WorkingPaper.is_deleted == sa.false(),
        )
        .order_by(WpIndex.wp_code, WorkingPaper.id)
    )).all()
    return [{"wp_id": str(wid), "wp_code": code, "wp_name": name} for wid, code, name in rows]


async def annotate_linked_wp_count(db, items: list[dict]) -> list[dict]:
    counts = await linked_wp_counts(db, [item["id"] for item in items if item.get("id")])
    codes = await linked_wp_codes(db, [item["id"] for item in items if item.get("id")])
    for item in items:
        aid = str(item.get("id"))
        item["linked_wp_count"] = counts.get(aid, 0)
        primary = codes.get(aid)
        item["wp_code"] = primary["wp_code"] if primary else None
        item["wp_id"] = primary["wp_id"] if primary else None
    return items


async def _apply_confirmation_breakdown(
    db, wp_id: UUID, wp_meta: dict | None, requirements: list[dict] | None, *, strict: bool = False,
) -> None:
    """「函证」声明改为按工作簿登记的函证逐笔判定（spec attachment-confirmation-evidence-loop 需求 6）。

    族内没有登记函证时保持原判定；查询放在保存点里，失败不污染本次读取的事务（fail-open）。
    """
    targets = [r for r in requirements or [] if r.get("type") == "confirmation"]
    if not targets or not wp_meta or not wp_meta.get("project_id"):
        return
    try:
        from app.services.confirmation_evidence_status import confirmation_breakdown

        async with db.begin_nested():
            breakdown = await confirmation_breakdown(db, wp_meta["project_id"], wp_meta.get("wp_code"))
    except Exception:
        _fail_open("awp_confirmation_breakdown_fail_open", wp_id=wp_id)
        if strict:
            raise
        return
    if breakdown is None:
        return
    for req in targets:
        req["breakdown"] = breakdown
        req["satisfied"] = breakdown["missing"] == 0


async def _apply_voucher_samples(
    db, wp_id: UUID, wp_meta: dict | None, requirements: list[dict] | None, *, strict: bool = False,
) -> None:
    """「凭证」类声明附逐笔样本统计 ``samples``（spec attachment-voucher-evidence-binding 需求 5.2，ADR-AVE-06）。

    只展示：声明是否满足的口径不变。用新键 ``samples`` 而不是函证的 ``breakdown``（归档完整性与抽屉按
    ``breakdown`` 当函证处理）。本底稿没有登记样本 ⇒ 不附加；查询在保存点里，失败不污染本次读取（fail-open）。
    """
    targets = [r for r in requirements or [] if r.get("type") == "voucher"]
    if not targets or not wp_meta or not wp_meta.get("project_id"):
        return
    try:
        from app.services.voucher_evidence import voucher_sample_breakdown

        async with db.begin_nested():
            samples = await voucher_sample_breakdown(db, wp_meta["project_id"], wp_id)
    except Exception:
        _fail_open("awp_voucher_samples_fail_open", wp_id=wp_id)
        if strict:
            raise
        return
    if samples is None:
        return
    for req in targets:
        req["samples"] = samples


async def collect_items_for_wps(
    svc: "AttachmentService", wp_ids: Iterable[UUID | str], *, strict: bool = False,
) -> dict[UUID, list[dict]]:
    """多张底稿一次取四个来源（整稿关联 ∪ reference ∪ 函证挂载 ∪ 本底稿证据链接），按底稿分组、组内按附件去重。

    证据声明按组判定时要取组内每张底稿的附件（spec attachment-evidence-policy-closure ADR-AEP-02），逐张查会让
    项目级评估的查询数随组大小平方增长。结果不带 ``linked_wp_count`` 等展示字段，单张底稿视图走 :func:`_collect_items`。
    """
    db = svc.db
    ids = list(dict.fromkeys(UUID(str(wid)) for wid in wp_ids))
    by_wp: dict[UUID, dict[str, dict]] = {wid: {} for wid in ids}
    if not ids:
        return {}

    def bucket(wid) -> dict[str, dict]:
        return by_wp.setdefault(UUID(str(wid)), {})

    # 1) 整稿关联（权威链表）
    link_rows = (await db.execute(
        sa.select(AttachmentWorkingPaper.wp_id, Attachment, AttachmentWorkingPaper.association_type)
        .join(Attachment, Attachment.id == AttachmentWorkingPaper.attachment_id)
        .where(AttachmentWorkingPaper.wp_id.in_(ids), Attachment.is_deleted == sa.false())
    )).all()
    for wid, att, assoc_type in link_rows:
        _add_source(bucket(wid), svc, att, "associated")["association_type"] = assoc_type

    # 2) reference 关联（兼容路径）
    ref_atts = (await db.execute(
        sa.select(Attachment).where(
            Attachment.reference_type == "working_paper",
            Attachment.reference_id.in_(ids),
            Attachment.is_deleted == sa.false(),
        )
    )).scalars().all()
    for att in ref_atts:
        _add_source(bucket(att.reference_id), svc, att, "referenced")

    # 3) 函证只读纳入（wp → confirmations → confirmation_attachment_link）；异常跳过
    try:
        from app.models.confirmation_models import Confirmation, ConfirmationAttachmentLink

        conf_rows = (await db.execute(
            sa.select(Confirmation.wp_id, Attachment)
            .join(ConfirmationAttachmentLink, ConfirmationAttachmentLink.attachment_id == Attachment.id)
            .join(Confirmation, Confirmation.id == ConfirmationAttachmentLink.confirmation_id)
            .where(Confirmation.wp_id.in_(ids), Attachment.is_deleted == sa.false())
        )).all()
        for wid, att in conf_rows:
            _add_source(bucket(wid), svc, att, "confirmation")
    except Exception:
        _fail_open("awp_confirmation_lookup_fail_open", wp_id=ids[0] if len(ids) == 1 else f"{len(ids)} 张底稿")
        if strict:
            raise

    # 4) 本底稿证据链接（行级 / 单元格级）
    from app.models.wp_optimization_models import EvidenceLink

    ev_rows = (await db.execute(
        sa.select(EvidenceLink, Attachment)
        .join(Attachment, Attachment.id == EvidenceLink.attachment_id)
        .where(EvidenceLink.wp_id.in_(ids), Attachment.is_deleted == sa.false())
        .order_by(EvidenceLink.created_at, EvidenceLink.id)
    )).all()
    for link, att in ev_rows:
        row = _add_source(bucket(link.wp_id), svc, att, "evidence_link")
        row.setdefault("evidence_positions", []).append({
            "link_id": str(link.id),
            "sheet_name": link.sheet_name,
            "cell_ref": link.cell_ref,
            "page_ref": link.page_ref,
            "evidence_type": link.evidence_type,
            "voucher_key": link.voucher_key,
            "contract_key": link.contract_key,
        })

    out: dict[UUID, list[dict]] = {}
    for wid, by_id in by_wp.items():
        items = list(by_id.values())
        for item in items:
            item.setdefault("evidence_positions", [])
        out[wid] = items
    return out


async def _collect_items(svc: "AttachmentService", wp_id: UUID, *, strict: bool = False) -> list[dict]:
    """四个来源合并去重后的附件项（不含证据声明与失效信息）。"""
    items = (await collect_items_for_wps(svc, [wp_id], strict=strict)).get(UUID(str(wp_id)), [])
    await annotate_linked_wp_count(svc.db, items)
    return items


async def evaluate_wp_evidence_requirements(db, wp_id: UUID) -> list[dict] | None:
    """兼容入口；事实判定委托四态 EvidenceReadinessService。"""
    from app.services.evidence_readiness import EvidenceReadinessService

    result = await EvidenceReadinessService(db).evaluate_workpaper(wp_id)
    if result.status in {"not_declared", "unknown"}:
        return None
    return [dict(row) for row in result.requirements]


async def build_wp_attachment_view(svc: "AttachmentService", wp_id: UUID) -> dict:
    """返回 ``{"items": [...], "evidence_requirements"?: [...], "stale_info"?: {...}}``。"""
    db = svc.db
    items = await _collect_items(svc, wp_id)
    result: dict = {"items": items}

    # 一次取 wp 元数据，供证据声明 + stale 共用
    wp_meta = await svc._resolve_wp_meta(wp_id)

    # 证据就绪度：展示与 QC/签发/归档共用四态事实；unknown 不伪装成无声明或已满足。
    from app.services.evidence_readiness import EvidenceReadinessService

    readiness = await EvidenceReadinessService(db).evaluate_workpaper(
        wp_id, preloaded_items=items, wp_meta=wp_meta,
    )
    result["evidence_readiness"] = readiness.as_dict()
    if readiness.status in {"ready", "not_ready"}:
        result["evidence_requirements"] = [dict(row) for row in readiness.requirements]

    # stale 失效前置（失败 omit；无失效也返回 has_stale=false 供前端门控）
    try:
        from app.services.workpaper_attachment_stale import build_stale_info

        stale = await build_stale_info(
            db, wp_id=wp_id, attachment_ids=[str(it.get("id")) for it in items if it.get("id")], wp_meta=wp_meta,
        )
        if stale is not None:
            result["stale_info"] = stale
    except Exception:
        _fail_open("awp_stale_fail_open", wp_id=wp_id)

    return result

"""抽凭 AI 草稿进底稿：组装样本与账面、定位行、写回（spec voucher-evidence-recognition-ai R4.1–R4.4）。

``voucher_evidence_drafts`` 只改传入的 dict。这里负责：
- 单笔检查记录：按台账同一套定位（``voucher_check_adopt.find_target`` / ``_locate``）找到行，
  组装本行凭证要素、附件识别字段和账面借贷合计，生成后再读一次库，行没变才写回（``_write_back``）。
- 表级抽凭小结：不写页面结论栏（R3.6），存为独立条目 ``{抽凭表条目}::ai-sample-summary``，
  remark 是 JSON ``{conclusion_message, review_status, conclusion_confirmed, generated_at, by}``。
事实校验不过时不写库，只返回原因。
"""

from __future__ import annotations

import copy
import json
from decimal import Decimal
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import voucher_check_adopt as adopt
from app.services import voucher_evidence_drafts as drafts
from app.services import voucher_sampling_ledger as ledger
from app.services.ocr_fields_partition import iter_field_views
from app.services.voucher_identity import VoucherKey, to_decimal
from app.services.voucher_sampling_batch_targets import target_by_item
from app.services.voucher_sampling_ledger_rows import parse_payload

SUMMARY_SUFFIX = "::ai-sample-summary"
#: 行上「账面往来单位」的字段（一键抽凭写入的行样式，见 voucher_sampling_rows）
_BOOK_PARTY_KEYS = ("customerName", "supplierName", "party", "partyName", "unitName", "counterpartyName")
#: 单据上的对方：发票购销方、回单收付款方、合同 / 对账单对方
_DOC_PARTY_KEYS = ("counterparty", "seller", "buyer", "payee", "payer")
_CHANGED = "生成期间这一行已被修改，未写入，请重新生成"
_ROW_GONE = "底稿里这一行已变化或不存在"


def summary_item_id(item_id: str) -> str:
    return f"{item_id}{SUMMARY_SUFFIX}"


def _abs_dec(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return abs(to_decimal(value))
    except Exception:  # noqa: BLE001 — 认不出的金额当没有
        return None


def _money(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.01")), "f")


def document_parties(cache: Any) -> list[str]:
    """附件识别缓存里的单据对方名称（各来源分区都看，去重保序）。"""
    names: list[str] = []
    for view in iter_field_views(cache):
        for key in _DOC_PARTY_KEYS:
            text = str(view.get(key) or "").strip()
            if text and text not in names:
                names.append(text)
    return names


def _book_party(row: dict) -> str:
    return next((str(row[k]).strip() for k in _BOOK_PARTY_KEYS if str(row.get(k) or "").strip()), "")


def build_sample(place: ledger.Place, row: dict, info: dict, best: dict | None, parties: list[str]) -> dict:
    """一行抽凭表 → 草稿样本。单据金额只取识别出的合计字段（规则解析的文中数字不当单据金额）。"""
    facts = place.facts
    book = _abs_dec(facts.amount) or Decimal("0")
    sample: dict[str, Any] = {
        "voucher_no": facts.voucher_no,
        "book_date": facts.voucher_date,
        "book_amount": _money(book),
        "account_code": facts.account_code,
        "side": facts.side,
    }
    book_party = _book_party(row)
    if book_party:
        sample["counterparty_book"] = book_party
    meta = row.get("_gt") if isinstance(row.get("_gt"), dict) else {}
    if meta.get("why") == "key":
        sample["key_full_check"] = True
        sample["high_value"] = True
    fields = (best or {}).get("fields") or {}
    if fields.get("voucherDate"):
        sample["document_date"] = str(fields["voucherDate"])
    amounts = [a for a in (_abs_dec(x) for x in fields.get("amounts") or []) if a] if fields.get("strictAmount") else []
    if amounts:
        wanted = [w for w in (book, _abs_dec(info.get("debit_total")), _abs_dec(info.get("credit_total"))) if w]
        hit = next((a for a in amounts if a in wanted), None)
        if hit is not None:
            # 与本行或整张凭证合计一致：不算错报（单据对整张凭证时只是金额拆分）
            sample["document_amount"] = _money(hit)
            sample["difference"] = "0"
        else:
            diff = abs(amounts[0] - book)
            sample["document_amount"] = _money(amounts[0])
            sample["difference"] = _money(diff)
            sample["misstatement"] = _money(diff)
    if parties:
        match = next((p for p in parties if book_party and (p in book_party or book_party in p)), None)
        sample["counterparty"] = match or parties[0]
    return sample


def book_entries(place: ledger.Place, info: dict) -> list[dict]:
    out = []
    for key in ("debit_total", "credit_total"):
        amount = _abs_dec(info.get(key))
        if amount and all(_abs_dec(item["amount"]) != amount for item in out):
            out.append({"voucher_no": place.facts.voucher_no, "voucher_date": place.facts.voucher_date,
                        "amount": _money(amount)})
    return out


async def _cache_by_id(db: AsyncSession, ids: list[str]) -> dict[str, Any]:
    if not ids:
        return {}
    from app.models.attachment_models import Attachment

    rows = (await db.execute(
        sa.select(Attachment.id, Attachment.ocr_fields_cache).where(Attachment.id.in_([UUID(i) for i in ids]))
    )).all()
    return {str(att_id): cache for att_id, cache in rows}


async def _samples(db: AsyncSession, project_id: UUID, year: int, visible: set[str],
                   pairs: list[tuple[ledger.Place, dict]]) -> tuple[list[dict], list[dict]]:
    """(样本, 账面)。账面借贷合计与附件识别按凭证批量取。"""
    keys = sorted({p.key for p, _row in pairs if p.key})
    infos = await ledger._ledger_facts(db, project_id, year, [VoucherKey.from_str(k) for k in keys])
    evidence = await ledger.voucher_evidence(db, project_id, keys, visible)
    best_by_key: dict[str, dict | None] = {}
    for key in keys:
        amounts = [abs(to_decimal(p.facts.amount)) for p, _row in pairs if p.key == key and p.facts.amount]
        best_by_key[key] = ledger._recognition(VoucherKey.from_str(key), evidence.get(key) or [], infos.get(key, {}), amounts)
    caches = await _cache_by_id(db, [b["attachment_id"] for b in best_by_key.values() if b])
    samples: list[dict] = []
    books: list[dict] = []
    seen: set[str] = set()
    for place, row in pairs:
        info = infos.get(place.key, {}) if place.key else {}
        best = best_by_key.get(place.key) if place.key else None
        parties = document_parties(caches.get(best["attachment_id"])) if best else []
        samples.append(build_sample(place, row, info, best, parties))
        if place.key and place.key not in seen:
            seen.add(place.key)
            books += book_entries(place, info)
    return samples, books


def _changes(before: dict, after: dict) -> dict[str, Any]:
    return {k: v for k, v in after.items() if k != "_gt" and before.get(k) != v}


def _target_of(place: ledger.Place) -> tuple[bool, bool]:
    spec = target_by_item(place.item_id)
    return bool(spec and spec.mirror_conclusion), bool(spec and spec.shape == "indexed")


async def _assert_writable(db: AsyncSession, user: Any, wp_id: str) -> None:
    from app.services.voucher_sampling_ledger_evidence import _writable

    writable, _denied = await _writable(db, user, [wp_id])
    if wp_id not in writable:
        raise HTTPException(status_code=403, detail="没有这张底稿的编辑权限")


async def _read_row(db: AsyncSession, place: ledger.Place) -> tuple[Any, dict | None]:
    mirror, indexed = _target_of(place)
    stored = await adopt._stored_text(db, place.wp_id, place.entry_id, mirror=mirror)
    payload = parse_payload(stored)
    return payload, adopt._locate(payload, place, indexed=indexed) if payload is not None else None


async def _located(db: AsyncSession, project_id: UUID, user: Any, target: dict):
    collected = await ledger.collect(db, project_id, user)
    live = [p for p in collected.places if p.status != ledger.ROW_MISSING and p.entry_id]
    place = adopt.find_target(live, target)
    if place is None:
        return collected, None, None, None
    await _assert_writable(db, user, place.wp_id)
    payload, row = await _read_row(db, place)
    return collected, place, payload, row


def _result(written: bool, *, field: str | None = None, text: str | None = None, reason: str | None = None,
            disposition: dict | None = None, changes: dict | None = None,
            versions: list[dict] | None = None) -> dict[str, Any]:
    """``versions``：写后版本号（见 ``voucher_check_adopt._write_back``），开着的底稿页据此更新保存基线。"""
    return {"written": written, "field": field, "text": text, "reason": reason,
            "disposition": disposition, "changes": changes or {}, "versions": versions or []}


async def _commit_row(db: AsyncSession, project_id: UUID, user: Any, place: ledger.Place,
                      before: dict, after: dict) -> list[dict] | None:
    """再读一次：行与生成前一致才写回（大模型生成期间页面可能保存过）。没写返回 None，写了返回版本号。"""
    payload, row = await _read_row(db, place)
    if row is None or row != before:
        return None
    row.clear()
    row.update(after)
    mirror, _indexed = _target_of(place)
    version = await adopt._write_back(db, project_id, user, place.wp_id, place.entry_id,
                                      json.dumps(payload, ensure_ascii=False), mirror=mirror)
    await db.commit()
    return [version] if version else []


async def draft_check_note(db: AsyncSession, project_id: UUID, user: Any, target: dict) -> dict[str, Any]:
    from app.services.voucher_sampling_ledger_evidence import _role_name

    collected, place, _payload, row = await _located(db, project_id, user, target)
    if place is None or row is None:
        return _result(False, reason=_ROW_GONE)
    before = copy.deepcopy(row)
    work = copy.deepcopy(row)
    samples, books = await _samples(db, project_id, collected.year, collected.visible, [(place, row)])
    outcome = await drafts.generate_check_note(work, samples, books, role=_role_name(user))
    if not outcome.written:
        return _result(False, reason=outcome.reason)
    versions = await _commit_row(db, project_id, user, place, before, work)
    if versions is None:
        return _result(False, reason=_CHANGED)
    return _result(True, field=outcome.field, text=outcome.text, disposition=outcome.disposition,
                   changes=_changes(before, work), versions=versions)


async def confirm_check_note(db: AsyncSession, project_id: UUID, user: Any, target: dict) -> dict[str, Any]:
    _collected, place, _payload, row = await _located(db, project_id, user, target)
    if place is None or row is None:
        return _result(False, reason=_ROW_GONE)
    before = copy.deepcopy(row)
    work = copy.deepcopy(row)
    if not drafts.confirm_check_note(work):
        return _result(False, reason="这一行没有 AI 草稿")
    versions = await _commit_row(db, project_id, user, place, before, work)
    if versions is None:
        return _result(False, reason=_CHANGED)
    changes = _changes(before, work)
    field = next(iter(changes), None)
    return _result(True, field=field, text=changes.get(field) if field else None, changes=changes,
                   versions=versions)


# ─── 表级抽凭小结 ───────────────────────────────────────────────────────────


def _positive(value: Any) -> str | None:
    amount = _abs_dec(value)
    return _money(amount) if amount else None


def _confidence(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    number = number / 100 if number > 1 else number
    return number if 0 < number < 1 else None


async def sampling_basis(db: AsyncSession, project_id: UUID, year: int, wp_id: str, wp_code: str, item_id: str) -> dict:
    """总体金额取底稿方法学条（一键抽凭按表记 populationAmount）；可容忍错报先取方法学，再取实际执行的重要性。

    取不到就是 None（MUS 上限不算，不把 0 当成已经评价）。
    """
    from app.services.voucher_sampling_batch_methodology import methodology_item_id
    from app.services.voucher_sampling_plan import performance_materiality

    stored = (await db.execute(
        sa.text("SELECT remark FROM checklist_responses WHERE wp_id = CAST(:wp AS uuid) AND item_id = :item"),
        {"wp": wp_id, "item": methodology_item_id(wp_code)},
    )).scalar()
    method = parse_payload(stored)
    method = method if isinstance(method, dict) else {}
    tables = [t for t in method.get("tables") or [] if isinstance(t, dict)]
    table = next((t for t in tables if t.get("itemId") == item_id), None)
    population = _positive(table.get("populationAmount")) if table else (
        None if tables else _positive(method.get("populationAmount")))
    tolerable = _positive(method.get("tolerableMisstatement"))
    if tolerable is None:
        pm = await performance_materiality(db, project_id, year)
        tolerable = _positive(pm)
    return {
        "population": population,
        "tolerable": tolerable,
        "confidence": _confidence(method.get("confidenceLevel")) or 0.95,
        "expected": _positive(method.get("expectedMisstatement")) or "0",
    }


async def read_summary(db: AsyncSession, project_id: UUID, wp_id: str, item_id: str) -> dict | None:
    stored = (await db.execute(
        sa.text(
            "SELECT cr.remark FROM checklist_responses cr JOIN working_paper wp ON wp.id = cr.wp_id "
            "WHERE cr.wp_id = CAST(:wp AS uuid) AND cr.item_id = :item AND wp.project_id = CAST(:pid AS uuid)"
        ),
        {"wp": wp_id, "item": summary_item_id(item_id), "pid": str(project_id)},
    )).scalar()
    record = parse_payload(stored)
    return record if isinstance(record, dict) else None


async def _write_summary(db: AsyncSession, project_id: UUID, user: Any, wp_id: str, item_id: str, record: dict) -> None:
    from app.services.checklist_response_writer import ChecklistResponseWriter

    writer = await ChecklistResponseWriter.for_workpaper(
        db, UUID(wp_id), expected_project_id=project_id, updated_by=user.id,
    )
    await writer.upsert(summary_item_id(item_id), remark=json.dumps(record, ensure_ascii=False))
    await db.commit()


def _sheet(item_id: str):
    spec = target_by_item(item_id)
    if spec is None:
        raise HTTPException(status_code=400, detail="不是一键抽凭目录里的抽凭表")
    return spec


async def draft_sample_summary(db: AsyncSession, project_id: UUID, user: Any, *, wp_id: str, item_id: str,
                               batch_ids: list[UUID] | None = None) -> dict[str, Any]:
    from app.services.voucher_sampling_ledger_evidence import _role_name

    spec = _sheet(item_id)
    collected = await ledger.collect(db, project_id, user, batch_ids=batch_ids or None)
    if (collected.workpapers.get(spec.wp_code) or {}).get("wp_id") != wp_id:
        raise HTTPException(status_code=404, detail="这张抽凭表不在该底稿上，或底稿你无权查看")
    await _assert_writable(db, user, wp_id)
    places = [p for p in collected.places if p.wp_id == wp_id and p.item_id == item_id
              and p.status != ledger.ROW_MISSING and p.entry_id]
    pairs: list[tuple[ledger.Place, dict]] = []
    for place in places:
        _payload, row = await _read_row(db, place)
        if row is not None:
            pairs.append((place, row))
    if not pairs:
        return _result(False, reason="这张抽凭表还没有可汇总的样本")
    samples, books = await _samples(db, project_id, collected.year, collected.visible, pairs)
    basis = await sampling_basis(db, project_id, collected.year, wp_id, spec.wp_code, item_id)
    area: dict[str, Any] = {}
    outcome = await drafts.generate_sample_summary(area, samples, books, role=_role_name(user), **basis)
    if not outcome.written:
        return _result(False, reason=outcome.reason)
    record = {**area, "generated_at": adopt.stamp_now(), "by": adopt.actor_name(user)}
    await _write_summary(db, project_id, user, wp_id, item_id, record)
    return {**_result(True, field="conclusion_message", text=outcome.text, disposition=outcome.disposition),
            "summary": record}


async def confirm_sample_summary(db: AsyncSession, project_id: UUID, user: Any, *, wp_id: str, item_id: str) -> dict[str, Any]:
    _sheet(item_id)
    await _assert_writable(db, user, wp_id)
    record = await read_summary(db, project_id, wp_id, item_id)
    if record is None:
        return _result(False, reason="这张抽凭表还没有 AI 小结")
    if not drafts.confirm_sample_summary(record):
        return _result(False, reason="小结已确认过，没有草稿前缀")
    record.update(confirmed_by=adopt.actor_name(user), confirmed_at=adopt.stamp_now())
    await _write_summary(db, project_id, user, wp_id, item_id, record)
    return {**_result(True, field="conclusion_message", text=record["conclusion_message"]), "summary": record}


async def get_sample_summary(db: AsyncSession, project_id: UUID, user: Any, *, wp_id: str, item_id: str) -> dict[str, Any]:
    from app.services.voucher_evidence import _visible_wp_ids

    _sheet(item_id)
    if {str(w) for w in await _visible_wp_ids(db, user, {UUID(wp_id)})} != {str(UUID(wp_id))}:
        raise HTTPException(status_code=404, detail="底稿不存在或你无权查看")
    return {"wp_id": wp_id, "item_id": item_id, "summary": await read_summary(db, project_id, wp_id, item_id)}

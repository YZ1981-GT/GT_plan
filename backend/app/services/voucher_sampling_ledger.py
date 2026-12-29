"""项目抽凭台账（spec voucher-sampling-ledger-evidence R2）。

台账读一键抽凭目录（``voucher_sampling_batch.BATCH_TARGETS``）里各抽凭表现在存的行，不读 ``sampled_vouchers``：
登记表只到凭证级，不记抽凭表、金额、摘要，手工录入的行也不登记。

- 反向（``batch_ids`` 为空）：本项目已生成底稿里的全部抽凭表行。
- 正向（给了批次号）：行元数据批次号属于这些批次，或分录指纹在这些批次日志的 ``filled_line_fps`` 里
  （一键抽凭遇到表里已有同一分录的旧行不新写，旧行仍是本次样本）。日志里有、表里找不到的分录标「底稿中已无此行」。
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.voucher_identity import (
    LineFingerprint,
    VoucherKey,
    to_decimal,
    voucher_key_sql,
    voucher_keys_in,
    voucher_label,
)
from app.services.voucher_sampling_ledger_match import (
    VERDICT_LABELS,
    LedgerVoucher,
    Recognized,
    compare,
    norm_no,
    recognized_no,
    verdict,
)
from app.services.voucher_check_criteria import adopted_without_opening
from app.services.voucher_sampling_ledger_rows import RowFacts, iter_rows, parse_payload, row_facts

logger = logging.getLogger(__name__)

_CHUNK = 400
ROW_MISSING = "row_missing"
AMBIGUOUS = "ambiguous"
NOT_IN_LEDGER = "not_in_ledger"
STATUS_LABELS = {
    "": "",
    ROW_MISSING: "底稿中已无此行",
    AMBIGUOUS: "同日同号多张凭证，需人工确认",
    NOT_IN_LEDGER: "账中未找到",
}
SOURCE_LABELS = {"engine": "一键抽凭", "manual": "手工"}
PHASE_LABELS = {"preliminary": "预审", "final": "年审"}
SIDE_LABELS = {"D": "借", "C": "贷", "X": ""}


@dataclass
class Place:
    """抽凭表里的一行（或日志里有、表里已找不到的一笔分录）。"""

    wp_id: str
    wp_code: str
    wp_name: str
    item_id: str           # 一键抽凭目录里的抽凭表条目（行号键存法为前缀所属条目）
    entry_id: str          # checklist_responses.item_id（行号键存法为具体行号键）
    sheet_name: str
    facts: RowFacts
    key: str = ""          # 凭证键串；认不出时为空
    status: str = ""
    account_name: str = ""
    adopted_unopened: bool = False  # 采纳了核对建议但没打开过附件


@dataclass
class _Voucher:
    key: str
    vk: VoucherKey | None
    places: list[Place] = field(default_factory=list)


async def project_year(db: AsyncSession, project_id: UUID) -> int:
    year = (await db.execute(
        sa.text("SELECT audit_year FROM projects WHERE id = :pid"), {"pid": str(project_id)},
    )).scalar()
    if year is None:
        raise HTTPException(status_code=400, detail="项目未设置审计年度")
    return int(year)


async def generated_workpapers(db: AsyncSession, project_id: UUID) -> dict[str, dict[str, str]]:
    """wp_code → 最近更新的那张未删除底稿（与一键抽凭选底稿同一口径）。"""
    rows = (await db.execute(
        sa.text("""
            SELECT DISTINCT ON (wi.wp_code) wp.id::text AS wp_id, wi.wp_code, wi.wp_name
            FROM working_paper wp
            JOIN wp_index wi ON wi.id = wp.wp_index_id
            WHERE wp.project_id = :pid AND COALESCE(wp.is_deleted, false) = false
            ORDER BY wi.wp_code, wp.updated_at DESC NULLS LAST
        """),
        {"pid": str(project_id)},
    )).mappings().all()
    return {r["wp_code"]: {"wp_id": r["wp_id"], "wp_name": r["wp_name"] or ""} for r in rows}


async def _sheet_rows(db: AsyncSession, wp_ids: list[str], items: list[str], prefixes: list[str]) -> list[Any]:
    if not wp_ids:
        return []
    like = " OR ".join(f"item_id LIKE :p{i}" for i in range(len(prefixes)))
    sql = (
        "SELECT wp_id::text AS wp_id, item_id, remark, conclusion FROM checklist_responses "
        "WHERE wp_id = ANY(CAST(:wps AS uuid[])) AND (item_id = ANY(:items)"
        + (f" OR {like}" if like else "") + ")"
    )
    params: dict[str, Any] = {"wps": wp_ids, "items": items}
    params.update({f"p{i}": f"{p}%" for i, p in enumerate(prefixes)})
    return list((await db.execute(sa.text(sql), params)).mappings().all())


def collect_places(targets: list[Any], workpapers: dict[str, dict[str, str]], stored: list[Any]) -> tuple[list[Place], int]:
    """抽凭表内容 → 台账行。返回 (行, 缺日期或凭证号而跳过的行数)。

    ``mirror_conclusion`` 的表以结论列为准（与一键抽凭读法一致）；行号键存法每个条目就是一行。
    """
    by_wp_item: dict[tuple[str, str], Any] = {(r["wp_id"], r["item_id"]): r for r in stored}
    places: list[Place] = []
    skipped = 0
    for target in targets:
        wp = workpapers.get(target.wp_code)
        if wp is None:
            continue
        if target.shape == "indexed":
            entries = sorted(
                ((item, rec) for (wid, item), rec in by_wp_item.items()
                 if wid == wp["wp_id"] and item.startswith(target.index_prefix)
                 and item[len(target.index_prefix):].isdigit()),
                key=lambda pair: int(pair[0][len(target.index_prefix):]),
            )
            rows = []
            for item, rec in entries:
                row = parse_payload(rec["remark"])
                if isinstance(row, dict):
                    rows.append((item, item, 0, row))
        else:
            rec = by_wp_item.get((wp["wp_id"], target.item_id))
            if rec is None:
                continue
            text = rec["conclusion"] if target.mirror_conclusion and rec["conclusion"] else rec["remark"]
            rows = [(target.item_id, c, i, row) for c, i, row in iter_rows(parse_payload(text))]
        for entry_id, container, index, row in rows:
            facts = row_facts(container, index, row)
            if facts is None:
                skipped += 1
                continue
            places.append(Place(
                wp_id=wp["wp_id"], wp_code=target.wp_code, wp_name=wp["wp_name"], item_id=target.item_id,
                entry_id=entry_id, sheet_name=target.sheet_name, facts=facts,
                key=facts.vk.to_str() if facts.vk else "",
                adopted_unopened=adopted_without_opening(row),
            ))
    return places, skipped


async def _resolve_manual(db: AsyncSession, project_id: UUID, year: int, places: list[Place]) -> None:
    """没有凭证键的行按「日期 + 凭证号」在当前账套认凭证（凭证号忽略前导零，带凭证字前缀时比凭证字）。"""
    pending = [p for p in places if not p.key]
    if not pending:
        return
    from app.models.audit_platform_models import TbLedger
    from app.services.dataset_query import get_active_filter

    tbl = TbLedger.__table__
    dates = sorted({p.facts.voucher_date for p in pending})
    found: dict[str, list[VoucherKey]] = defaultdict(list)
    try:
        active = await get_active_filter(db, tbl, project_id, year)
        for i in range(0, len(dates), _CHUNK):
            chunk = [date.fromisoformat(d) for d in dates[i:i + _CHUNK]]
            stmt = (
                sa.select(*voucher_key_sql(tbl)).where(active, tbl.c.voucher_date.in_(chunk)).distinct()
            )
            for company, vdate, vtype, vno in (await db.execute(stmt)).all():
                vk = VoucherKey.of(year=year, company_code=company, voucher_date=vdate,
                                   voucher_type=vtype, voucher_no=vno)
                found[vk.voucher_date].append(vk)
    except Exception:  # noqa: BLE001 — 认不出按「账中未找到」显示，不让台账整体失败
        logger.warning("抽凭台账按日期认凭证失败 project=%s", project_id, exc_info=True)
    for place in pending:
        text = place.facts.voucher_no
        same_day = found.get(place.facts.voucher_date, [])
        exact = [vk for vk in same_day if vk.voucher_no == text]
        if not exact:
            number = recognized_no(text)
            prefixed = norm_no(text) != number  # 「记-12」这类带凭证字的写法
            exact = [
                vk for vk in same_day
                if norm_no(vk.voucher_no) == number
                and (not prefixed or not vk.voucher_type or vk.voucher_type in text)
            ]
        if len(exact) == 1:
            place.key = exact[0].to_str()
        else:
            place.status = AMBIGUOUS if exact else NOT_IN_LEDGER


async def _batch_fps(db: AsyncSession, project_id: UUID, batch_ids: list[UUID]) -> dict[str, list[str]]:
    """本项目、未撤销的一键抽凭批次 → {底稿 id: 抽中分录指纹}。不属于本项目或已撤销的批次号忽略。"""
    from app.models.audit_platform_models import WorkpaperExtractionLog as Log

    rows = (await db.execute(
        sa.select(Log.workpaper_id, Log.extraction_criteria).where(
            Log.project_id == project_id,
            Log.extraction_type == "voucher_sampling",
            Log.is_undone == sa.false(),
            Log.batch_id.in_(batch_ids),
        )
    )).all()
    from app.services.voucher_sampling_exclusion import log_identity

    out: dict[str, list[str]] = defaultdict(list)
    for wp_id, criteria in rows:
        out[str(wp_id)] += list(log_identity(criteria).live().line_fps)  # 台账删行释放的分录不再列出
    return out


def select_batches(places: list[Place], batch_ids: list[str], fps_by_wp: dict[str, list[str]],
                   workpapers: dict[str, dict[str, str]]) -> list[Place]:
    """正向筛选：批次号命中或分录指纹在批次日志里；日志里有、表里找不到的补一行「底稿中已无此行」。"""
    wanted = set(batch_ids)
    kept = [p for p in places if p.facts.batch_id in wanted or p.facts.fp in set(fps_by_wp.get(p.wp_id, ()))]
    located = {(p.wp_id, p.facts.fp) for p in kept if p.facts.fp}
    names = {wp["wp_id"]: (code, wp["wp_name"]) for code, wp in workpapers.items()}
    for wp_id, fps in fps_by_wp.items():
        if wp_id not in names:
            continue
        for fp in dict.fromkeys(fps):
            if (wp_id, fp) in located:
                continue
            try:
                lf = LineFingerprint.parse(fp)
            except ValueError:
                continue
            facts = RowFacts(container="", index=-1, row_id="", vk=lf.vk, voucher_no=lf.vk.voucher_no,
                             voucher_date=lf.vk.voucher_date, fp=fp, account_code=lf.account_code, side=lf.side,
                             amount=lf.amount, summary="", batch_id="", phase="", source="engine", checked=False)
            code, name = names[wp_id]
            kept.append(Place(wp_id=wp_id, wp_code=code, wp_name=name, item_id="", entry_id="", sheet_name="",
                              facts=facts, key=lf.vk.to_str(), status=ROW_MISSING))
    return kept


async def _ledger_facts(db: AsyncSession, project_id: UUID, year: int, keys: list[VoucherKey]) -> dict[str, dict]:
    """凭证键 → 账面信息：整张凭证借贷合计、分录数、摘要、各科目名称。"""
    if not keys:
        return {}
    from app.models.audit_platform_models import TbLedger
    from app.services.dataset_query import get_active_filter

    tbl = TbLedger.__table__
    cols = voucher_key_sql(tbl)
    out: dict[str, dict] = {}
    try:
        active = await get_active_filter(db, tbl, project_id, year)
        for i in range(0, len(keys), _CHUNK):
            stmt = (
                sa.select(
                    *cols, tbl.c.account_code,
                    sa.func.min(tbl.c.account_name), sa.func.sum(tbl.c.debit_amount),
                    sa.func.sum(tbl.c.credit_amount), sa.func.count(), sa.func.min(tbl.c.summary),
                )
                .where(active, voucher_keys_in(tbl, keys[i:i + _CHUNK]))
                .group_by(*cols, tbl.c.account_code)
            )
            for company, vdate, vtype, vno, acct, name, debit, credit, count, summary in (await db.execute(stmt)).all():
                vk = VoucherKey.of(year=year, company_code=company, voucher_date=vdate, voucher_type=vtype, voucher_no=vno)
                item = out.setdefault(vk.to_str(), {
                    "debit_total": Decimal("0"), "credit_total": Decimal("0"), "line_count": 0,
                    "summary": "", "account_names": {},
                })
                item["debit_total"] += to_decimal(debit)
                item["credit_total"] += to_decimal(credit)
                item["line_count"] += int(count or 0)
                if summary and not item["summary"]:
                    item["summary"] = str(summary)
                if acct:
                    item["account_names"][str(acct)] = str(name or "")
    except Exception:  # noqa: BLE001 — 账面信息是补充，取不到时这几列留空
        logger.warning("抽凭台账取账面信息失败 project=%s", project_id, exc_info=True)
    return out


async def voucher_evidence(db: AsyncSession, project_id: UUID, keys: list[str], visible: set[str]) -> dict[str, list[dict]]:
    """凭证键 → 本项目可见底稿上挂的凭证证据（同一附件只列一次），带识别字段。"""
    if not keys:
        return {}
    from app.models.attachment_models import Attachment
    from app.models.wp_optimization_models import EvidenceLink
    from app.services.voucher_evidence import _evidence_rows_stmt

    out: dict[str, dict[str, dict]] = defaultdict(dict)
    for i in range(0, len(keys), _CHUNK):
        rows = (await db.execute(
            _evidence_rows_stmt(project_id).where(EvidenceLink.voucher_key.in_(keys[i:i + _CHUNK]))
        )).all()
        for r in rows:
            if str(r.wp_id) not in visible:
                continue
            out[r.voucher_key].setdefault(str(r.attachment_id), {
                "id": str(r.attachment_id), "file_name": r.file_name, "ocr_status": r.ocr_status,
                "wp_ids": [],
            })["wp_ids"].append(str(r.wp_id))
    ids = [UUID(a) for by_att in out.values() for a in by_att]
    caches = {}
    for i in range(0, len(ids), _CHUNK):
        for att_id, cache in (await db.execute(
            sa.select(Attachment.id, Attachment.ocr_fields_cache).where(Attachment.id.in_(ids[i:i + _CHUNK]))
        )).all():
            caches[str(att_id)] = cache
    result: dict[str, list[dict]] = {}
    for key, by_att in out.items():
        items = []
        for att_id, att in by_att.items():
            cache = caches.get(att_id) if isinstance(caches.get(att_id), dict) else {}
            rec = Recognized.from_fields(cache)
            att["recognized"] = rec.as_fields() if rec else None
            att["wp_ids"] = sorted(set(att["wp_ids"]))
            items.append(att)
        result[key] = items
    return result


def _recognition(vk: VoucherKey, attachments: list[dict], ledger: dict, amounts: list[Decimal]) -> dict | None:
    """多份附件时取比对结果最好的一份（一致 > 无法判定 > 不一致），没识别过的附件不算。"""
    best = None
    rank = {"consistent": 0, "undetermined": 1, "inconsistent": 2}
    wanted = [ledger.get("debit_total") or Decimal("0"), ledger.get("credit_total") or Decimal("0"), *amounts]
    for att in attachments:
        rec = Recognized.from_fields(att.get("recognized"))
        if rec is None:
            continue
        result = compare(rec, vk, wanted)
        overall = verdict(result)
        item = {"attachment_id": att["id"], "file_name": att["file_name"], "verdict": overall,
                "label": VERDICT_LABELS[overall], "compare": result, "fields": rec.as_fields()}
        if best is None or rank[overall] < rank[best["verdict"]]:
            best = item
    return best


def _place_out(p: Place) -> dict:
    f = p.facts
    return {
        "wp_id": p.wp_id, "wp_code": p.wp_code, "wp_name": p.wp_name, "item_id": p.item_id,
        "entry_id": p.entry_id, "sheet_name": p.sheet_name, "container": f.container, "index": f.index,
        "row_id": f.row_id, "line_fp": f.fp, "account_code": f.account_code, "account_name": p.account_name,
        "side": f.side, "side_label": SIDE_LABELS.get(f.side, ""), "amount": f.amount, "summary": f.summary,
        "source": f.source, "source_label": SOURCE_LABELS.get(f.source, f.source), "phase": f.phase,
        "phase_label": PHASE_LABELS.get(f.phase, ""), "batch_id": f.batch_id, "checked": f.checked,
        "voucher_no": f.voucher_no, "voucher_date": f.voucher_date,
        "status": p.status, "status_label": STATUS_LABELS.get(p.status, ""),
    }


def assemble(places: list[Place], ledger: dict[str, dict], evidence: dict[str, list[dict]], *, skipped: int) -> dict:
    groups: dict[str, _Voucher] = {}
    for p in places:
        group_key = p.key or f"unresolved:{p.facts.voucher_date}:{p.facts.voucher_no}"
        vk = VoucherKey.from_str(p.key) if p.key else None
        groups.setdefault(group_key, _Voucher(key=p.key, vk=vk)).places.append(p)
    vouchers = []
    for group_key, g in groups.items():
        first = g.places[0].facts
        info = ledger.get(g.key, {}) if g.key else {}
        for p in g.places:
            p.account_name = info.get("account_names", {}).get(p.facts.account_code, "")
        atts = evidence.get(g.key, []) if g.key else []
        amounts = [abs(to_decimal(p.facts.amount)) for p in g.places if p.facts.amount]
        status = next((p.status for p in g.places if p.status in (AMBIGUOUS, NOT_IN_LEDGER)), "")
        if g.key and not info and not status:
            status = NOT_IN_LEDGER
        vouchers.append({
            "key": g.key or None,
            "group_key": group_key,
            "label": voucher_label(g.vk) if g.vk else f"{first.voucher_date} {first.voucher_no}",
            "voucher_date": g.vk.voucher_date if g.vk else first.voucher_date,
            "voucher_type": g.vk.voucher_type if g.vk else "",
            "voucher_no": g.vk.voucher_no if g.vk else first.voucher_no,
            "company_code": g.vk.company_code if g.vk else "",
            "summary": info.get("summary") or next((p.facts.summary for p in g.places if p.facts.summary), ""),
            "debit_total": str(info["debit_total"]) if info else None,
            "credit_total": str(info["credit_total"]) if info else None,
            "ledger_line_count": info.get("line_count", 0),
            "status": status, "status_label": STATUS_LABELS.get(status, ""),
            "wp_codes": sorted({p.wp_code for p in g.places}),
            "sheet_names": sorted({f"{p.wp_code} {p.sheet_name}".strip() for p in g.places if p.sheet_name}),
            "checked": all(p.facts.checked for p in g.places),
            "places": [_place_out(p) for p in g.places],
            "attachments": [{k: v for k, v in a.items() if k != "recognized"} for a in atts],
            "recognition": _recognition(g.vk, atts, info, amounts) if g.vk else None,
        })
    vouchers.sort(key=lambda v: (v["voucher_date"] or "", v["voucher_type"] or "", v["voucher_no"] or "", v["group_key"]))
    verdicts = [v["recognition"]["verdict"] for v in vouchers if v["recognition"]]
    return {
        "summary": {
            "voucher_count": len(vouchers),
            "line_count": len(places),
            "workpaper_count": len({p.wp_id for p in places}),
            "sheet_count": len({(p.wp_id, p.item_id) for p in places if p.item_id}),
            "with_attachment": sum(1 for v in vouchers if v["attachments"]),
            "recognized": {k: verdicts.count(k) for k in ("consistent", "inconsistent", "undetermined")},
            "unresolved": sum(1 for v in vouchers if v["status"] in (AMBIGUOUS, NOT_IN_LEDGER)),
            "skipped_rows": skipped,
            "adopted_without_open": sum(1 for p in places if p.adopted_unopened),
            "adopted_without_open_text": f"没打开过附件就采纳 {sum(1 for p in places if p.adopted_unopened)} 笔",
        },
        "vouchers": vouchers,
    }


@dataclass
class Collected:
    year: int
    workpapers: dict[str, dict[str, str]]
    visible: set[str]
    places: list[Place]
    skipped: int


async def collect(db: AsyncSession, project_id: UUID, user: Any, *, batch_ids: list[UUID] | None = None) -> Collected:
    """读抽凭表、按批次筛选、认手工行的凭证。只看当前用户可见的底稿。"""
    from app.services.voucher_evidence import _visible_wp_ids
    from app.services.voucher_sampling_batch import BATCH_TARGETS

    year = await project_year(db, project_id)
    workpapers = await generated_workpapers(db, project_id)
    codes = {t.wp_code for t in BATCH_TARGETS}
    candidates = {code: wp for code, wp in workpapers.items() if code in codes}
    visible = {str(w) for w in await _visible_wp_ids(db, user, {UUID(wp["wp_id"]) for wp in candidates.values()})}
    workpapers = {code: wp for code, wp in candidates.items() if wp["wp_id"] in visible}
    targets = [t for t in BATCH_TARGETS if t.wp_code in workpapers]
    stored = await _sheet_rows(
        db,
        sorted({workpapers[t.wp_code]["wp_id"] for t in targets}),
        sorted({t.item_id for t in targets if t.shape != "indexed"}),
        sorted({t.index_prefix for t in targets if t.shape == "indexed" and t.index_prefix}),
    )
    places, skipped = collect_places(targets, workpapers, stored)
    if batch_ids:
        fps = await _batch_fps(db, project_id, batch_ids)
        places = select_batches(places, [str(b) for b in batch_ids], fps, workpapers)
    await _resolve_manual(db, project_id, year, places)
    return Collected(year, workpapers, visible, places, skipped)


async def build_ledger(db: AsyncSession, project_id: UUID, user: Any, *, batch_ids: list[UUID] | None = None) -> dict:
    """台账主入口。``batch_ids`` 为空 = 反向汇总全部抽凭表。"""
    c = await collect(db, project_id, user, batch_ids=batch_ids)
    keys = sorted({p.key for p in c.places if p.key})
    ledger = await _ledger_facts(db, project_id, c.year, [VoucherKey.from_str(k) for k in keys])
    evidence = await voucher_evidence(db, project_id, keys, c.visible)
    out = assemble(c.places, ledger, evidence, skipped=c.skipped)
    out.update({"year": c.year, "scope": "batches" if batch_ids else "all",
                "batch_ids": [str(b) for b in batch_ids or []]})
    return out


async def voucher_ledger_facts(db: AsyncSession, project_id: UUID, year: int, key: str) -> dict:
    return (await _ledger_facts(db, project_id, year, [VoucherKey.from_str(key)])).get(key, {})


def match_vouchers(places: list[Place]) -> list[LedgerVoucher]:
    """认出了凭证键的台账凭证（附件只能挂到这些凭证上）。"""
    out: dict[str, LedgerVoucher] = {}
    for p in places:
        if p.key and p.key not in out:
            vk = VoucherKey.from_str(p.key)
            out[p.key] = LedgerVoucher(p.key, vk.voucher_date, vk.voucher_type, vk.voucher_no, voucher_label(vk))
    return list(out.values())

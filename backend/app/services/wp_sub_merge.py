"""子编码底稿数据归一到科目主底稿（spec trim-review-followup-closure R4.3 / R4.4，design §5 / D5 / D6）。

子底稿（D2-6、H1-3 …）与科目主底稿用同一组件，打开子底稿已转到主底稿；子底稿名下历史上写过的条目
（页面打开时自动保存、保存事件按子底稿 id 关联、页面内嵌抽凭）要么并入主底稿，要么删掉，否则一直挡住跳转。

条目处置（按顺序判，命中即止）：
- ``blank``   空值（空串 / ``[]`` / ``{}`` / ``null``）→ 删
- ``same``    与主底稿相同 → 删
- ``derived`` 关联 / 刷新生成的派生条目（没有操作人，或缓存类条目名）→ 删，主底稿刷新时重建
- ``copy``    主底稿没有 → 复制进主底稿后删
- ``merge``   带抽凭批次（``_gt.b``）的抽凭行 → 主底稿没有的批次整批并入，这些批次的抽凭登记 / 抽样记录 /
              抽凭日志改挂主底稿；主底稿已有的批次以主底稿为准
- ``conflict`` 其余内容不同 → 以主底稿为准，删（D5：按更新时间取新有反例；通用按行号合并会把主底稿删过的行加回来）

子底稿的值来源（``wp:{子底稿}:…``）删除，由主底稿刷新重建；在线编辑内容、快照、日志、编辑锁、AI 内容不动（D6）。
写库只 flush 不提交：调用方（``scripts/fix/merge_sub_workpaper_data.py``）演练时回滚，``--apply`` 才提交。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.wp_account_host import _blank, _locate_host, _online_content_versions

DERIVED_SUFFIXES = ("-seed-meta", "-synced-tables", "-overrides", "-tb-data")
DERIVED_PREFIXES = ("note-sync",)
#: 主底稿编辑锁心跳在这么久之内视为有人正在编辑 ⇒ 跳过该子底稿
LOCK_FRESH = timedelta(minutes=10)
SAMPLING_TABLES = (("sampled_vouchers", "working_paper_id"), ("sampling_records", "working_paper_id"),
                   ("workpaper_extraction_log", "workpaper_id"))


@dataclass(frozen=True)
class Cell:
    remark: Any
    conclusion: Any
    wp_ref: Any = None
    updated_by: Any = None
    updated_at: Any = None


def is_derived(item_id: str, cell: Cell) -> bool:
    return cell.updated_by is None or item_id.endswith(DERIVED_SUFFIXES) or item_id.startswith(DERIVED_PREFIXES)


def _rows(text: Any) -> list[Any] | None:
    if not isinstance(text, str) or not text.strip().startswith("["):
        return None
    try:
        value = json.loads(text)
    except ValueError:
        return None
    return value if isinstance(value, list) else None


def _batch(row: Any) -> str | None:
    meta = row.get("_gt") if isinstance(row, dict) else None
    batch = meta.get("b") if isinstance(meta, dict) else None
    return str(batch) if batch else None


def sampling_batches(text: Any) -> set[str] | None:
    """抽凭行（JSON 数组里的行带 ``_gt.b``）涉及的批次；不是抽凭行返回 None。"""
    rows = _rows(text)
    if not rows:
        return None
    batches = {b for b in (_batch(r) for r in rows) if b}
    return batches or None


def merge_sampling(host_text: Any, sub_text: Any) -> tuple[str, set[str], int]:
    """主底稿行在前，子底稿里主底稿没有的批次整批接在后面。

    返回 ``(合并后 JSON, 并入的批次, 没并入的手工行数)``：不带批次的手工行没有身份、无法判断主底稿是否已有，
    不并入（已整行备份），行数写进报告。
    """
    host_rows = _rows(host_text) or []
    host_batches = {b for b in (_batch(r) for r in host_rows) if b}
    sub_rows = _rows(sub_text) or []
    added = [r for r in sub_rows if _batch(r) and _batch(r) not in host_batches]
    manual = sum(1 for r in sub_rows if not _batch(r))
    return json.dumps(host_rows + added, ensure_ascii=False), {_batch(r) for r in added}, manual


def classify(item_id: str, sub: Cell, host: Cell | None) -> str:
    if _blank(sub.remark) and _blank(sub.conclusion):
        return "blank"
    if host is not None and (host.remark, host.conclusion, host.wp_ref) == (sub.remark, sub.conclusion, sub.wp_ref):
        return "same"
    if is_derived(item_id, sub):
        return "derived"
    if host is None:
        return "copy"
    if sampling_batches(sub.remark):
        return "merge"
    return "conflict"


@dataclass
class SubReport:
    project_id: str
    sub_wp_id: str
    sub_code: str
    host_wp_id: str | None
    host_code: str | None
    items: list[dict[str, Any]] = field(default_factory=list)
    moved_batches: list[str] = field(default_factory=list)
    moved_rows: dict[str, int] = field(default_factory=dict)
    #: 改挂会撞主底稿已有登记、留在子底稿的抽凭行数（按表）
    kept_rows: dict[str, int] = field(default_factory=dict)
    provenance_deleted: int = 0
    online_versions: int = 0
    skipped: str | None = None
    backup: list[dict[str, Any]] = field(default_factory=list)


async def _cells(db: AsyncSession, wp_id: str, only: list[str] | None = None, *,
                 for_update: bool = False) -> dict[str, tuple[str, Cell]]:
    sql = ("SELECT id::text, item_id, remark, conclusion, wp_ref, updated_by, updated_at FROM checklist_responses "
           "WHERE wp_id = CAST(:wp AS uuid)")
    params: dict[str, Any] = {"wp": wp_id}
    if only is not None:
        if not only:
            return {}
        sql += " AND item_id = ANY(:items)"
        params["items"] = only
    if for_update:  # 读到写回之间别人保存主底稿同一条目会被覆盖 ⇒ 锁住这些行
        sql += " FOR UPDATE"
    return {r[1]: (r[0], Cell(r[2], r[3], r[4], r[5], r[6])) for r in (await db.execute(sa.text(sql), params)).all()}


async def _host_locked(db: AsyncSession, host_wp_id: str) -> bool:
    since = datetime.now(timezone.utc) - LOCK_FRESH
    return bool((await db.execute(sa.text(
        "SELECT count(*) FROM editing_locks WHERE resource_id = :wp AND released_at IS NULL AND heartbeat_at > :since"),
        {"wp": host_wp_id, "since": since})).scalar())


async def candidate_subs(db: AsyncSession, project_id: str) -> list[str]:
    """项目里名下有 checklist 条目 / 值来源 / 抽凭记录的带「-」编码底稿（未删除）。"""
    base = ("SELECT wp.id::text FROM working_paper wp JOIN wp_index wi ON wi.id = wp.wp_index_id "
            "WHERE wp.project_id = CAST(:p AS uuid) AND wi.wp_code LIKE '%-%' "
            "AND COALESCE(wp.is_deleted, false) = false AND COALESCE(wi.is_deleted, false) = false AND ")
    found: set[str] = set()
    for cond in ("EXISTS (SELECT 1 FROM checklist_responses c WHERE c.wp_id = wp.id)",
                 "EXISTS (SELECT 1 FROM sampled_vouchers s WHERE s.working_paper_id = wp.id)",
                 "wp.id::text IN (SELECT split_part(f.value_key, ':', 2) FROM formula_value_provenance f "
                 "WHERE f.project_id = CAST(:p AS uuid) AND f.value_key LIKE 'wp:%')"):
        found |= {r[0] for r in (await db.execute(sa.text(base + cond), {"p": project_id})).all()}
    return sorted(found)


#: 改挂到主底稿会撞唯一约束的行（主底稿已有同一登记）不动：抽凭登记按 uq_sampled_vouchers_batch /
#: uq_sampled_voucher_manual_project_year_no 的列，抽凭日志按 (workpaper_id, idempotency_key)
_COLLIDES = {
    "sampled_vouchers": (
        "EXISTS (SELECT 1 FROM sampled_vouchers h WHERE h.working_paper_id = CAST(:host AS uuid) "
        "AND h.is_deleted = false AND t.is_deleted = false AND h.project_id = t.project_id AND h.year = t.year "
        "AND h.voucher_no = t.voucher_no AND COALESCE(h.voucher_date, '1900-01-01'::date) = "
        "COALESCE(t.voucher_date, '1900-01-01'::date) AND COALESCE(h.company_code, '') = COALESCE(t.company_code, '') "
        "AND COALESCE(h.voucher_type, '') = COALESCE(t.voucher_type, '') "
        "AND h.batch_id IS NOT DISTINCT FROM t.batch_id)"),
    "sampling_records": "false",
    "workpaper_extraction_log": (
        "(t.idempotency_key IS NOT NULL AND EXISTS (SELECT 1 FROM workpaper_extraction_log h "
        "WHERE h.workpaper_id = CAST(:host AS uuid) AND h.idempotency_key = t.idempotency_key))"),
}


async def _move_sampling(db: AsyncSession, report: SubReport) -> None:
    """子底稿名下的抽凭登记 / 抽样记录 / 抽凭日志全部改挂主底稿（一键抽凭与抽凭台账只认主底稿）；撞约束的留下并报告。"""
    params = {"host": report.host_wp_id, "sub": report.sub_wp_id}
    for table, column in SAMPLING_TABLES:
        where = f"t.{column} = CAST(:sub AS uuid) AND NOT {_COLLIDES[table]}"
        rows = (await db.execute(sa.text(
            f"SELECT row_to_json(t)::text FROM {table} t WHERE {where}"), params)).scalars().all()  # noqa: S608
        report.backup += [{"kind": "sampling_row", "table": table, "row": json.loads(r)} for r in rows]
        result = await db.execute(sa.text(
            f"UPDATE {table} AS t SET {column} = CAST(:host AS uuid) WHERE {where}"), params)  # noqa: S608
        if result.rowcount:
            report.moved_rows[table] = int(result.rowcount)
        kept = int((await db.execute(sa.text(
            f"SELECT count(*) FROM {table} t WHERE t.{column} = CAST(:sub AS uuid)"), params)).scalar() or 0)  # noqa: S608
        if kept:
            report.kept_rows[table] = kept


async def merge_sub(db: AsyncSession, sub_wp_id: str) -> SubReport | None:
    """归一一张子底稿；不是同组件子底稿或没有主底稿返回 None。只 flush 不提交。"""
    from app.services.checklist_response_writer import ChecklistResponseWriter

    located = await _locate_host(db, sub_wp_id)
    # 不是同组件子底稿（含整册组件的子底稿：数据本就单独存放）或没有主底稿 ⇒ 不归一
    if located is None or located[2] is None or located[3] is None:
        return None
    project_id, code, account, host_id = located
    report = SubReport(str(project_id), sub_wp_id, code, host_id, account)
    report.online_versions = await _online_content_versions(db, sub_wp_id)
    if await _host_locked(db, host_id):
        report.skipped = f"主底稿 {account} 正在编辑（编辑锁未释放），本次跳过"
        return report
    sub_cells = await _cells(db, sub_wp_id)
    host_cells = await _cells(db, host_id, sorted(sub_cells), for_update=True)
    writer = await ChecklistResponseWriter.for_workpaper(db, host_id, expected_project_id=project_id)
    moved: set[str] = set()
    for item_id, (row_id, sub) in sorted(sub_cells.items()):
        host = host_cells.get(item_id, (None, None))[1]
        action = classify(item_id, sub, host)
        entry: dict[str, Any] = {"item_id": item_id, "action": action}
        report.backup.append({"kind": "checklist_sub", "wp_id": sub_wp_id, "item_id": item_id, "id": row_id,
                              **{k: _plain(v) for k, v in sub.__dict__.items()}})
        if action == "copy":  # 保留原编制人（不记成系统写入）
            await writer.upsert(item_id, remark=sub.remark, conclusion=sub.conclusion, wp_ref=sub.wp_ref,
                                updated_by=sub.updated_by)
        elif action == "merge":
            report.backup.append({"kind": "checklist_host_before", "wp_id": host_id, "item_id": item_id,
                                  **{k: _plain(v) for k, v in (host.__dict__ if host else {}).items()}})
            merged, batches, manual = merge_sampling(host.remark if host else None, sub.remark)
            entry["batches"] = sorted(batches)
            if manual:
                entry["manual_rows_not_merged"] = manual
            if batches:
                await writer.upsert(item_id, remark=merged,
                                    updated_by=host.updated_by if host else sub.updated_by)
                moved |= batches
        report.items.append(entry)
    report.moved_batches = sorted(moved)
    await _move_sampling(db, report)
    await db.execute(sa.text("DELETE FROM checklist_responses WHERE wp_id = CAST(:wp AS uuid)"), {"wp": sub_wp_id})
    prefix = f"wp:{sub_wp_id}:%"
    fvp = (await db.execute(sa.text(
        "SELECT row_to_json(f)::text FROM formula_value_provenance f WHERE f.project_id = CAST(:p AS uuid) "
        "AND f.value_key LIKE :k"), {"p": str(project_id), "k": prefix})).scalars().all()
    report.backup += [{"kind": "provenance_sub", "row": json.loads(r)} for r in fvp]
    result = await db.execute(sa.text(
        "DELETE FROM formula_value_provenance WHERE project_id = CAST(:p AS uuid) AND value_key LIKE :k"),
        {"p": str(project_id), "k": prefix})
    report.provenance_deleted = int(result.rowcount or 0)
    await db.flush()
    return report


def _plain(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else (str(value) if value is not None and not isinstance(
        value, (str, int, float, bool)) else value)

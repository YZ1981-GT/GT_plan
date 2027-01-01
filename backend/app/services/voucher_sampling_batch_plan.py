"""一键抽凭单表取样（spec voucher-sampling-subject-rules 任务 5；design §2.2、§2.3、§4.2、ADR-2/5/10/11）。

三条路径，`routers/voucher_sampling_batch._process_target` 按请求选一条：
- 统一笔数（请求不带 plan）：`uniform_plan` 转成 `SamplingPlan(mode="uniform")` 走 `planned_extract` / `run_plan`
  （截止窗口、结转排除、子科目、方向、锚点、期后检查都生效，不读重要性、不改判全查，R6）。
- 按科目规则（带 plan）：`planned_extract`，本期一次 `run_plan`，有期后区的表（post_key / G6）对期后
  窗口再调一次，第二次跳过自动快照（ADR-4）。
- 确认写入（带 preview_ref）：`fetch_preview_lines` 按预检抽中的分录指纹取回分录（ADR-10），账套版本
  变了或取不回就抛 `PreviewStale`，这张表不写。
列表接口的规则、默认参数、上次参数（ADR-5）、截止参数与期后数据状态也在这里算，默认笔数不在列表算（ADR-2）。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Optional
from uuid import UUID

import sqlalchemy as sa
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.voucher_sampling_batch import extract_filters, needs_post_pass, select_samples
from app.services.voucher_sampling_plan import (
    SamplingPlan,
    has_post_ledger,
    merge_segments,
    post_ledger_status,
    run_plan,
    skip_sampling_snapshot,
)
from app.services.voucher_sampling_rows import _line_side
from app.services.voucher_sampling_rules import KIND_LABELS, declared_kind, load_rules

logger = logging.getLogger(__name__)

SAMPLE_PREVIEW_LIMIT = 200


class PreviewStale(RuntimeError):
    """预检样本已不能原样写入（账套换了版本 / 分录已不存在）。"""


class PreviewRef(BaseModel):
    """确认写入时随目标带上的预检结果；只由确认接口生成，提交接口拒收。"""

    line_fps: list[str] = Field(min_length=1)
    line_reasons: list[Optional[str]] = Field(default_factory=list)
    dataset_id: Optional[str] = None
    seed: Optional[int] = None
    population_count: int = Field(0, ge=0)
    plan_resolved: Optional[dict] = None
    final_population: Optional[dict] = None
    population_amount: Optional[str] = None  # 统一笔数预检的总体金额（方法学条覆盖率用，R6.1）


@dataclass
class Extracted:
    items: list[dict]
    population: int
    stats: dict[str, Any]
    duplicates: list = field(default_factory=list)
    plan_resolved: Optional[dict] = None
    seed: Optional[int] = None
    status: str = ""  # no_post_ledger / no_anchor_party
    message: str = ""


def _period_end_text(period_end: Optional[date]) -> str:
    return "" if period_end is None else str(period_end)[:10]


def population_mode_of(target: Any, final_mode: Optional[str]) -> Optional[str]:
    # 期后窗口在年审截止日之后，「只抽剩余期间」会与之没有交集；预审样本也不在期后，按全年口径即可。
    return "full_minus_interim" if target.period == "post" else final_mode


def uniform_plan(sample_size: int, method: Optional[str] = None) -> SamplingPlan:
    """统一笔数：固定抽 N 笔，其余规则（窗口、结转、科目、方向、锚点、期后）仍走 run_plan。"""
    chosen = method if method in ("random", "mus") else None
    return SamplingPlan(mode="uniform", sample_size=sample_size, method=chosen)


async def planned_extract(*, db: AsyncSession, project_id: UUID, year: int, target: Any, plan: SamplingPlan,
                          account_codes: list[str], period_end: Optional[date], final_mode: Optional[str],
                          seed: Optional[int], anchors: Optional[list], extract: Any, wp_id: Any) -> Extracted:
    """按科目规则：本期 run_plan，有期后区的表对期后窗口再调一次（不再建快照）。"""
    common = dict(db=db, project_id=project_id, year=year, target=target, plan=plan, extract=extract,
                  period_end=period_end, wp_id=wp_id, anchors=anchors)
    main = await run_plan(**common, base_filters=extract_filters(target, account_codes, period_end),
                          seed=seed, population_mode=population_mode_of(target, final_mode))
    items, population = list(main.items), main.population_count
    resolved = dict(main.plan_resolved)
    duplicates = list(main.cross_workpaper_duplicates)
    if not main.status and needs_post_pass(target) and period_end is not None:
        token = skip_sampling_snapshot.set(True)
        try:
            post = await run_plan(**common, base_filters=extract_filters(target, account_codes, period_end, post=True),
                                  seed=main.seed, population_mode="full_minus_interim")
        finally:
            skip_sampling_snapshot.reset(token)
        items = merge_segments(items, post.items)
        population += post.population_count
        duplicates += list(post.cross_workpaper_duplicates)
        resolved["post_pass"] = post.plan_resolved
    items = select_samples(items, target.side, target.period, _period_end_text(period_end))
    return Extracted(items, population, dict(main.stats), duplicates, resolved, main.seed, main.status, main.message)


async def fetch_preview_lines(db: AsyncSession, project_id: UUID, year: int, ref: PreviewRef) -> list[dict]:
    """按预检指纹取回分录（与抽样同一结构、同一补全），顺序与预检一致；取不回抛 PreviewStale。"""
    from app.models.audit_platform_models import TbLedger
    from app.services.dataset_query import get_active_dataset_id_or_none
    from app.services.ledger_sampling_service import (
        _ledger_row_to_item,
        enrich_items_with_aux_party,
        enrich_voucher_context,
    )
    from app.services.voucher_identity import resolve_line_fps

    try:
        async with db.begin_nested():
            current = await get_active_dataset_id_or_none(db, project_id, year)
    except Exception:  # noqa: BLE001 — 版本识别失败按未识别处理（与抽样同口径）
        logger.warning("确认写入读取账套版本失败 project=%s year=%s", project_id, year, exc_info=True)
        current = None
    if str(current or "") != str(ref.dataset_id or ""):
        raise PreviewStale("预检后账套已换版本，这张表未写入，请重新预检")
    fps = list(dict.fromkeys(ref.line_fps))
    resolved = await resolve_line_fps(db, project_id=project_id, year=year, fps=fps)
    missing = [fp for fp in fps if fp not in resolved]
    if missing:
        raise PreviewStale(f"预检抽中的分录有 {len(missing)} 笔已不存在，这张表未写入，请重新预检")
    rows = (await db.execute(sa.select(TbLedger).where(TbLedger.id.in_(list(resolved.values()))))).scalars().all()
    by_id = {str(row.id): _ledger_row_to_item(row) for row in rows}
    items = [by_id[str(resolved[fp])] for fp in fps if str(resolved[fp]) in by_id]
    items = await enrich_items_with_aux_party(db, project_id, year, items)
    items = await enrich_voucher_context(db, project_id, year, items)
    if [it.get("line_fp") for it in items] != fps:
        raise PreviewStale("预检抽中的分录已变化，这张表未写入，请重新预检")
    reasons = dict(zip(ref.line_fps, ref.line_reasons))
    return [dict(it, why=reasons[it["line_fp"]]) if reasons.get(it["line_fp"]) else it for it in items]


def _magnitude(item: dict) -> Decimal:
    values = [abs(Decimal(str(item[k]))) for k in ("debit_amount", "credit_amount") if item.get(k) not in (None, "")]
    return max(values, default=Decimal("0"))


def preview_fields(ex: Extracted, *, seed: Optional[int], default_reason: str) -> dict[str, Any]:
    """预检结果每表新增字段（design §2.3）；line_reasons / final_population 供确认写入原样带回。"""
    wp_codes = {d.get("voucher_key"): d.get("wp_codes") or [] for d in ex.duplicates if isinstance(d, dict)}
    samples = [{
        "voucher_date": it.get("voucher_date"), "voucher_no": it.get("voucher_no"),
        "account_code": it.get("account_code"), "side": _line_side(it), "amount": str(_magnitude(it)),
        "reason": it.get("why") or default_reason, "other_wp_codes": wp_codes.get(it.get("voucher_key"), []),
        "line_fp": it.get("line_fp"),
    } for it in ex.items[:SAMPLE_PREVIEW_LIMIT]]
    fps = [it.get("line_fp") for it in ex.items]
    complete = all(fps)
    return {
        "plan_resolved": ex.plan_resolved, "samples": samples,
        "samples_truncated": len(ex.items) > SAMPLE_PREVIEW_LIMIT,
        "seed": seed, "line_fps": fps if complete else None,
        "line_reasons": [it.get("why") for it in ex.items] if complete else None,
        "dataset_id": ex.stats.get("dataset_id"), "final_population": ex.stats.get("final_population"),
    }


def annotate_same_workpaper(rows: list[dict]) -> None:
    """同一底稿本批其他抽凭表也抽到的分录：样本标表名，行上给重复笔数。不互斥（R8）。"""
    groups: dict[str, list[dict]] = {}
    for row in rows:
        if row.get("ok") and row.get("wp_code"):
            groups.setdefault(str(row["wp_code"]), []).append(row)
    for group in groups.values():
        owners: dict[str, list[str]] = {}
        for row in group:
            name = str(row.get("sheet_name") or row.get("item_id") or "")
            for fp in row.get("line_fps") or []:
                if fp and name not in owners.setdefault(str(fp), []):
                    owners[str(fp)].append(name)
        for row in group:
            name = str(row.get("sheet_name") or row.get("item_id") or "")
            duplicated = 0
            for fp in row.get("line_fps") or []:
                if any(other != name for other in owners.get(str(fp), [])):
                    duplicated += 1
            row["same_wp_duplicates"] = duplicated
            for sample in row.get("samples") or []:
                others = [other for other in owners.get(str(sample.get("line_fp") or ""), []) if other != name]
                if others:
                    sample["same_wp_tables"] = others
                else:
                    sample.pop("same_wp_tables", None)


def preview_ref_of(row: dict) -> Optional[dict]:
    """预检结果行 → 确认写入带的 preview_ref；旧预检没有指纹时返回 None（确认写入按原样重抽）。"""
    fps = row.get("line_fps")
    if not isinstance(fps, list) or not fps or len(fps) != row.get("sample_count"):
        return None
    return PreviewRef(
        line_fps=fps, line_reasons=row.get("line_reasons") or [], dataset_id=row.get("dataset_id"),
        seed=row.get("seed"), population_count=int(row.get("population_count") or 0),
        plan_resolved=row.get("plan_resolved"), final_population=row.get("final_population"),
        population_amount=None if row.get("population_amount") is None else str(row["population_amount"]),
    ).model_dump(mode="json")


def target_rule_fields(target: Any, rules: Optional[dict] = None,
                       account_codes: Optional[list[str]] = None) -> dict[str, Any]:
    """列表每表的规则与默认参数（读规则文件，不算默认笔数）。"""
    d = (rules or load_rules())["defaults"]
    kind = declared_kind(target)
    defaults: dict[str, Any] = {"method": d["method"], "risk": d["risk"], "key_ratio": d["key_ratio"],
                                "key_cap": d["key_cap"], "key_top_n": d["key_top_n"], "scale": "1",
                                "sample_size": d["walkthrough_size"] if kind == "walkthrough" else None}
    if kind == "cutoff":
        defaults["cutoff"] = {**d["cutoff"], "window_side": target.cutoff_side}
    from app.services.voucher_sampling_batch import closing_default, scope_codes

    actual = scope_codes(target, list(account_codes or []))
    closing = closing_default(target, actual)
    defaults["exclude_closing"] = closing
    return {"rule": {"kind": kind, "label": KIND_LABELS[kind], "closing_default": closing}, "defaults": defaults}


async def last_plans(db: AsyncSession, project_id: UUID) -> dict[tuple[str, str], Any]:
    """每张表最近一条未撤销一键抽凭日志里的 plan（ADR-5），一次查询按项目取；读不到返回空。"""
    from app.models.audit_platform_models import WorkpaperExtractionLog as Log

    criteria = sa.type_coerce(Log.extraction_criteria, sa.JSON)
    item = criteria["item_id"].as_string()
    ranked = sa.select(
        Log.workpaper_id.label("wp_id"), item.label("item_id"), criteria["plan"].label("plan"),
        sa.func.row_number().over(partition_by=(Log.workpaper_id, item),
                                  order_by=Log.created_at.desc()).label("rn"),
    ).where(
        Log.project_id == project_id, Log.extraction_type == "voucher_sampling",
        Log.is_undone == sa.false(), criteria["source"].as_string() == "batch",
    ).subquery()
    try:
        async with db.begin_nested():
            rows = (await db.execute(sa.select(ranked.c.wp_id, ranked.c.item_id, ranked.c.plan)
                                     .where(ranked.c.rn == 1))).mappings().all()
    except Exception:  # noqa: BLE001 — 读不到上次参数就用默认值，不阻断列表
        logger.warning("一键抽凭读取上次参数失败 project=%s", project_id, exc_info=True)
        return {}
    return {(str(r["wp_id"]), str(r["item_id"])): r["plan"] for r in rows if r["item_id"]}


async def target_plan_extras(db: AsyncSession, project_id: UUID, year: Optional[int], target: Any, wp_id: str,
                             *, period_end: Optional[date], post_cache: dict) -> dict[str, Any]:
    """截止参数与期后数据状态；``post_cache`` 按日期缓存「有无期后分录」，同一项目通常只查一次。"""
    from app.services.voucher_sampling_cutoff_params import read_cutoff_params

    kind = declared_kind(target)
    out: dict[str, Any] = {"cutoff_params": None, "post_data": None}
    side, after = "", period_end if kind == "post" else None
    if kind == "cutoff":
        try:
            async with db.begin_nested():
                params = await read_cutoff_params(db, target, wp_id=wp_id, project_id=project_id)
        except Exception:  # noqa: BLE001
            logger.warning("一键抽凭读取截止参数失败 project=%s item=%s", project_id, target.item_id, exc_info=True)
            params = None
        if params is not None:
            out["cutoff_params"] = params.model_dump(mode="json")
            side = params.window_side or ""
            after = params.cutoff_date if side == "post" else None
    if after is None or year is None:
        return out
    if after not in post_cache:
        post_cache[after] = await has_post_ledger(db, project_id, int(year), after)
    has_post = post_cache[after]
    out["post_data"] = {"after": after.isoformat(), "has_post_ledger": has_post,
                        "status": post_ledger_status(kind, side, has_post)}
    return out


async def snapshot_before_write(db: AsyncSession, *, project_id: UUID, wp_id: UUID, user_id: UUID) -> None:
    """一键抽凭确认写入前的快照：同一任务同一底稿只建一份（R3.1）。

    任务号写进快照说明，按说明查库判断建没建过：某张表失败回滚时它建的快照一起回滚，同底稿下一张表照样补建。
    不在任务里（没有任务号）每次都建。
    """
    from app.services.version_trail_service import VersionTrailService
    from app.services.voucher_sampling_plan import batch_job_id

    job = batch_job_id.get()
    description = f"一键抽凭确认写入前（任务 {job}）" if job else "一键抽凭确认写入前"
    if job:
        exists = await db.scalar(sa.text(
            "SELECT 1 FROM workpaper_snapshots WHERE workpaper_id = :wp AND description = :d LIMIT 1"),
            {"wp": str(wp_id), "d": description})
        if exists:
            return
    await VersionTrailService.create_snapshot_fire_and_forget(
        db=db, project_id=project_id, workpaper_id=wp_id, user_id=user_id,
        snapshot_type="auto_sampling", description=description)

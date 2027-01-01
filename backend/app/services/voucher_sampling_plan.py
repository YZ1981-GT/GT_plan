"""一键抽凭按科目规则两段抽取（spec voucher-sampling-subject-rules 任务 4；design §4.1、ADR-2/3/4）。

一张表：先选关键项目（金额 ≥ 阈值，受上限约束），再从剩余总体（金额 < 阈值）按方法抽代表性样本。
两段都经 `voucher_extract`（由调用方注入的 ``extract``），区间 ``[阈值, ∞)`` 与 ``(-∞, 阈值-0.01]``
不相交；总体统计走 voucher_extract 内的探针（``population_probe``），与抽样同一窗口、同一已抽排除、
同一年审口径。表内只在第一次调用建自动快照，后续调用经 ``skip_sampling_snapshot`` 跳过（ADR-4，
shortcut：上下文变量，以后 voucher_extract 拆出服务层函数时改为参数）。
"""

from __future__ import annotations

import logging
import random
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Awaitable, Callable, Literal, Optional
from uuid import UUID

import sqlalchemy as sa
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_platform_models import Materiality, TbLedger
from app.services.dataset_query import get_active_filter
from app.services.ledger_scope_filters import anchor_voucher_keys, count_at_least, population_stats, top_amounts
from app.services.voucher_sampling_cutoff_params import CutoffParams, resolve_cutoff_params, side_window, window_side_of
from app.services.voucher_sampling_rules import declared_kind, load_rules, resolve_kind, size_from_table

logger = logging.getLogger(__name__)

skip_sampling_snapshot: ContextVar[bool] = ContextVar("skip_sampling_snapshot", default=False)
# 一键抽凭整条路径不在抽取时建快照：预检本来就回滚，确认写入由调用方按底稿只建一份（spec voucher-sampling-batch-hardening R3）。
# 与 skip_sampling_snapshot 分开：后者还管总体核对缓存与结转排除计数，不能借用。
sampling_snapshot_off: ContextVar[bool] = ContextVar("sampling_snapshot_off", default=False)
# 当前确认任务号：同一任务同一底稿只建一份写前快照（按快照说明里的任务号查库，单表回滚后下一张表照样能建）
batch_job_id: ContextVar[Optional[str]] = ContextVar("batch_job_id", default=None)
# 一次确认 / 预检任务内共用：总体探针与总体完整性核对按条件缓存（R11）
batch_job_cache: ContextVar[Optional[dict]] = ContextVar("batch_job_cache", default=None)
population_probe: ContextVar[Optional[dict]] = ContextVar("population_probe", default=None)

CENT = Decimal("0.01")
Extract = Callable[..., Awaitable[dict]]


_PLAN_RANGES = {
    "sample_size": ("代表性样本笔数", 0, 200),
    "key_cap": ("关键项目上限笔数", 0, 100),
    "key_top_n": ("关键项目取金额最大的笔数", 0, 100),
}
_CUTOFF_RANGES = {"days_before": ("截止日前天数", 1, 60), "days_after": ("截止日后天数", 1, 60)}


def _range_errors(data: dict, ranges: dict) -> list[str]:
    errors = []
    for key, (label, lo, hi) in ranges.items():
        value = data.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and not lo <= value <= hi:
            errors.append(f"{label}须在 {lo}~{hi} 之间（现为 {value}）")
    return errors


class SamplingPlan(BaseModel):
    """一键抽凭单表参数（design §2.2）。None = 用规则默认值（data/voucher_sampling_rules.json）。"""

    mode: Literal["rule", "custom", "uniform"] = "rule"
    method: Optional[Literal["random", "mus"]] = None
    risk: Optional[Literal["low", "medium", "high"]] = None
    sample_size: Optional[int] = Field(None, ge=0, le=200)  # None = 按样本量表；穿行测试为用户笔数
    key_ratio: Optional[Decimal] = Field(None, ge=Decimal("0.01"), le=1)
    key_cap: Optional[int] = Field(None, ge=0, le=100)
    key_top_n: Optional[int] = Field(None, ge=0, le=100)  # 没有重要性时
    cutoff: Optional[CutoffParams] = None
    scale: Literal["0.5", "1", "1.5"] = "1"  # 只乘样本量表默认笔数，用户填的笔数不乘
    exclude_closing: Optional[bool] = None  # None = 按科目默认（损益类非截止表排除结转）；False = 这张表关掉

    @model_validator(mode="before")
    @classmethod
    def _chinese_range_errors(cls, data: Any) -> Any:
        """越界参数先给中文说明（R2.7）；字段约束仍在，作第二道。"""
        if not isinstance(data, dict):
            return data
        errors = _range_errors(data, _PLAN_RANGES)
        ratio = data.get("key_ratio")
        if ratio not in (None, "") and not isinstance(ratio, bool):
            try:
                ok = Decimal("0.01") <= Decimal(str(ratio)) <= 1
            except (ArithmeticError, ValueError):
                ok = False
            if not ok:
                errors.append(f"关键项目阈值系数须在 1%~100% 之间（现为 {ratio}）")
        cutoff = data.get("cutoff")
        if isinstance(cutoff, dict):
            errors += _range_errors(cutoff, _CUTOFF_RANGES)
            amount = cutoff.get("amount_min")
            try:
                if amount not in (None, "") and Decimal(str(amount)) < 0:
                    errors.append(f"截止金额下限不能为负数（现为 {amount}）")
            except (ArithmeticError, ValueError):
                errors.append(f"截止金额下限不是数字（现为 {amount}）")
        if errors:
            raise ValueError("抽凭参数超出范围：" + "；".join(errors))
        return data


@dataclass
class PlanResult:
    items: list[dict]
    plan_resolved: dict[str, Any]
    seed: int
    population_count: int = 0
    status: str = ""  # "" 正常；no_post_ledger 期后序时账要与本年一起导入；no_anchor_party 锚点行没有往来单位
    message: str = ""
    stats: dict[str, Any] = field(default_factory=dict)  # 抽样调用的 stats（final_population / dataset_id）
    cross_workpaper_duplicates: list = field(default_factory=list)


async def probe_population(db: AsyncSession, query: Any, probe: dict, *, plain: Any = None) -> dict:
    """voucher_extract 在 population_probe 设置时调用：只统计不抽样。

    多个第 k 大金额一次查询取（前 max(k) 笔）；``kth_hits`` = 金额 ≥ 各第 k 大金额的笔数（含并列），
    没有重要性时关键项目笔数直接用它，不再做第二次总体统计（spec trim-refresh-sampling-defect-closure R9）。
    """
    threshold = probe.get("threshold")
    stats = await population_stats(db, query, threshold=threshold)
    ks = sorted({k for k in probe.get("ks") or () if k})
    tops = await top_amounts(db, query, ks[-1]) if ks else []
    kth = {k: tops[k - 1] if len(tops) >= k else None for k in ks}
    hits = {} if threshold is not None else await count_at_least(
        db, query, [v for v in kth.values() if v is not None and v > 0])
    closing = (await population_stats(db, plain)).count - stats.count if plain is not None else None
    return {"probe": {"count": stats.count, "amount": stats.amount, "key_count": stats.key_count,
                      "key_amount": stats.key_amount, "kth": kth, "tops": tops, "closing_excluded": closing,
                      "kth_hits": {k: hits[v] for k, v in kth.items() if v in hits}}}


RECONCILE_CACHE_KEY = "voucher_sampling_population_reconcile"


async def reconcile_once(db: Any, resolve: Callable[..., Awaitable[Any]], project_id: UUID, year: int,
                         account_codes: list[str], dataset_id: Any) -> Any:
    """总体完整性核对（序时账 vs 余额表）只依赖项目 / 年度 / 科目 / 账套版本：按规则两段抽取的第 2 次起
    （``skip_sampling_snapshot``）同一会话里复用第一次的结果（spec trim-refresh-sampling-defect-closure R9）。"""
    cache = batch_job_cache.get()
    shared = ("reconcile", str(project_id), year, tuple(sorted(account_codes or ())), str(dataset_id))
    if cache is not None:
        if shared not in cache:
            cache[shared] = await resolve(db, project_id, year, account_codes, dataset_id)
        return cache[shared]
    cache = db.info.setdefault(RECONCILE_CACHE_KEY, {}) if skip_sampling_snapshot.get() and isinstance(
        getattr(db, "info", None), dict) else None
    if cache is None:
        return await resolve(db, project_id, year, account_codes, dataset_id)
    key = (str(project_id), year, tuple(sorted(account_codes or ())), str(dataset_id))
    if key not in cache:
        cache[key] = await resolve(db, project_id, year, account_codes, dataset_id)
    return cache[key]


async def performance_materiality(db: AsyncSession, project_id: UUID, year: int) -> Optional[Decimal]:
    """实际执行的重要性：本项目本年度最新一条未删除记录；没有或不大于 0 返回 None。

    一次预检任务里几十张表读的是同一条重要性，命中任务缓存后不再各查一次。
    """
    cache = batch_job_cache.get()
    key = ("pm", str(project_id), year)
    if cache is not None and key in cache:
        return cache[key]
    value = await _read_performance_materiality(db, project_id, year)
    if cache is not None:
        cache[key] = value
    return value


async def _read_performance_materiality(db: AsyncSession, project_id: UUID, year: int) -> Optional[Decimal]:
    try:
        async with db.begin_nested():
            value = (await db.execute(
                sa.select(Materiality.performance_materiality).where(
                    Materiality.project_id == project_id, Materiality.year == year,
                    Materiality.is_deleted == sa.false(),
                ).order_by(Materiality.updated_at.desc().nulls_last(), Materiality.created_at.desc()).limit(1)
            )).scalar()
    except Exception:  # noqa: BLE001 — 读不到按未录重要性处理（走金额前 N 笔），不阻断抽凭
        logger.warning("读取实际执行的重要性失败 project=%s year=%s", project_id, year, exc_info=True)
        return None
    return Decimal(str(value)) if value is not None and Decimal(str(value)) > 0 else None


async def has_post_ledger(db: AsyncSession, project_id: UUID, year: int, after: date) -> Optional[bool]:
    """当前账套里有没有 ``after`` 之后的分录（期后表可抽的前提，R3.4）；查不到返回 None（未知）。

    同一任务里多张期后表共用一次探测。
    """
    cache = batch_job_cache.get()
    key = ("post", str(project_id), year, after.isoformat())
    if cache is not None and key in cache:
        return cache[key]
    value = await _read_has_post_ledger(db, project_id, year, after)
    if cache is not None:
        cache[key] = value
    return value


async def _read_has_post_ledger(db: AsyncSession, project_id: UUID, year: int, after: date) -> Optional[bool]:
    try:
        async with db.begin_nested():
            tbl = TbLedger.__table__
            active = await get_active_filter(db, tbl, project_id, year, strict=True)
            row = (await db.execute(
                sa.select(sa.literal(1)).select_from(tbl).where(active, tbl.c.voucher_date > after).limit(1)
            )).first()
    except Exception:  # noqa: BLE001
        logger.warning("探测期后分录失败 project=%s year=%s", project_id, year, exc_info=True)
        return None
    return row is not None


def post_ledger_status(declared: str, window_side: str, has_post: Optional[bool]) -> str:
    """期后表 / 截止表期后段：项目没有资产负债表日后分录时为 no_post_ledger（列表与预检共用）。"""
    needs = declared == "post" or (declared == "cutoff" and window_side == "post")
    return "no_post_ledger" if needs and has_post is False else ""


def cutoff_window(cutoff_date: date, params: CutoffParams, side: str) -> tuple[date, date]:
    """pre = 截止日前 N 天到截止日当天；post = 截止日次日到后 M 天；both = 两段合起来（同 side_window）。"""
    return side_window(cutoff_date, params.days_before, params.days_after, side)


def _mag(item: dict) -> Decimal:
    vals = [abs(Decimal(str(item.get(k)))) for k in ("debit_amount", "credit_amount") if item.get(k) is not None]
    return max(vals, default=Decimal("0"))


def _identity(item: dict) -> Any:
    return item.get("line_fp") or (item.get("voucher_key"), item.get("id"), item.get("account_code"))


def cap_threshold(tops: list, k: int) -> Decimal | None:
    """抬阈值后的新门槛：第 k 大与第 k+1 大不同额时就是第 k 大；同额时取严格大于这一档的最小金额。

    同额分录整体留在代表性样本段，不再被「只留前 k 笔」从两段里同时漏掉（R7）。
    没有严格更大的金额（整档都同额）返回 None，表示不单列关键项目。
    """
    amounts = sorted((Decimal(str(a)) for a in tops if a is not None), reverse=True)
    if k <= 0 or not amounts:
        return None
    if len(amounts) < k:
        return amounts[-1]
    cut = amounts[k - 1]
    if len(amounts) == k or amounts[k] < cut:
        return cut
    above = [a for a in amounts if a > cut]
    return min(above) if above else None


def merge_segments(*segments: list[dict]) -> list[dict]:
    """按分录指纹去重合并，先到先得（关键项目段在前）。"""
    seen, out = set(), []
    for seg in segments:
        for item in seg:
            key = _identity(item)
            if key in seen:
                continue
            seen.add(key)
            out.append(item)
    return out


class _Calls:
    """包装注入的 extract：第一次调用照常建快照，后续调用跳过（ADR-4）。"""

    def __init__(self, extract: Extract, seed: int, population_mode: Optional[str]):
        self.extract, self.seed, self.mode, self.count = extract, seed, population_mode, 0
        self.stats: dict[str, Any] = {}
        self.duplicates: list = []
        self.random_topup = 0

    async def run(self, method: str, params: dict, filters: dict) -> dict:
        token = skip_sampling_snapshot.set(True) if self.count else None
        self.count += 1
        try:
            return await self.extract(method, params, filters, seed=self.seed, population_mode=self.mode)
        finally:
            if token is not None:
                skip_sampling_snapshot.reset(token)

    async def probe(self, filters: dict, *, threshold: Optional[Decimal] = None, ks: list[int] = ()) -> dict:
        import json
        key = ("probe", json.dumps(filters, sort_keys=True, default=str), None if threshold is None else str(threshold), tuple(ks))
        cache = batch_job_cache.get()
        if cache is not None and key in cache:
            return cache[key]
        token = population_probe.set({"threshold": threshold, "ks": list(ks)})
        try:
            found = (await self.run("random", {"sample_size": 1}, filters))["probe"]
        finally:
            population_probe.reset(token)
        if cache is not None:
            cache[key] = found
        return found

    async def sample(self, method: str, size: int, filters: dict, why: str) -> list[dict]:
        """按方法抽 size 笔；MUS 命中不足时用随机补齐（同一总体、去重），写入笔数不少于设定。"""
        if size <= 0:
            return []
        items = [dict(it, why=why) for it in (await self._take(method, size, filters)).get("items") or []]
        if len(items) < size and method == "mus":
            extra = (await self._take("random", size, filters)).get("items") or []
            items = merge_segments(items, [dict(it, why="random") for it in extra])[:size]
            self.random_topup += sum(1 for it in items if it.get("why") == "random")
        return items

    async def take_key(self, threshold: Decimal, filters: dict) -> tuple[list[dict], int, Decimal]:
        res = await self._take("specific_item", 0, filters, threshold=threshold)
        stats = res.get("stats") or {}
        items = [dict(it, why="key") for it in res.get("items") or []]
        return items, int(stats.get("population_count") or 0), Decimal(str(stats.get("population_amount") or 0))

    async def _take(self, method: str, size: int, filters: dict, *, threshold: Decimal | None = None) -> dict:
        params = ({"materiality_threshold": str(threshold)} if method == "specific_item"
                  else {"mus_sample_size": size} if method == "mus" else {"sample_size": size})
        res = await self.run(method, params, filters)
        self.stats = self.stats or dict(res.get("stats") or {})
        self.duplicates += list(res.get("cross_workpaper_duplicates") or [])
        return res


def _bucket_max(rest_rows: int, rules: dict) -> Optional[int]:
    for row in rules["defaults"]["size_table"]:
        if row["max_rows"] is None or rest_rows <= row["max_rows"]:
            return row["max_rows"]
    return None


async def run_plan(
    *,
    db: AsyncSession,
    project_id: UUID,
    year: int,
    target: Any,
    plan: SamplingPlan,
    base_filters: dict,
    extract: Extract,
    period_end: Optional[date],
    wp_id: Any,
    seed: Optional[int] = None,
    population_mode: Optional[str] = None,
    anchors: Optional[list] = None,
    rules: Optional[dict] = None,
) -> PlanResult:
    """单表按规则抽取（design §4.1 九步）。期后窗口另抽的表（post_key / G6）由调用方对期后窗口再调一次。"""
    data = rules or load_rules()
    d = data["defaults"]
    seed = seed if seed is not None else random.randint(0, 2**31)
    method = plan.method or d["method"]
    risk = plan.risk or d["risk"]
    ratio = plan.key_ratio if plan.key_ratio is not None else Decimal(str(d["key_ratio"]))
    key_cap = plan.key_cap if plan.key_cap is not None else d["key_cap"]
    key_top_n = plan.key_top_n if plan.key_top_n is not None else d["key_top_n"]
    declared = declared_kind(target)
    filters = dict(base_filters)
    from app.services.voucher_sampling_batch import closing_default, scope_codes

    filters["account_codes"] = scope_codes(target, list(filters.get("account_codes") or []))
    notes: list[str] = []
    resolved: dict[str, Any] = {
        "kind": declared, "method": method, "risk": risk, "threshold": None, "threshold_source": "none",
        "threshold_raised_from": None, "key_hits": 0, "key_taken": 0, "key_unchecked": 0, "sample_size_used": 0,
        "size_basis": None, "cutoff": None, "rule_version": data["version"], "notes": notes, "mode": plan.mode,
    }
    uniform = plan.mode == "uniform"
    if uniform:
        # 统一笔数：不读重要性、不设关键项目（大额检查除外，取金额最大的 N 笔）、小总体不改判全查（R6）
        n = plan.sample_size if plan.sample_size is not None else 0
        if declared == "large":
            key_cap = n
            key_top_n = n
        else:
            key_cap = 0
            key_top_n = 0

    def done(items: list[dict], count: int = 0, status: str = "", message: str = "") -> PlanResult:
        resolved["random_topup"] = calls.random_topup
        return PlanResult(items, resolved, seed, count, status, message, calls.stats, calls.duplicates)

    calls = _Calls(extract, seed, population_mode)
    post_after: Optional[date] = period_end if declared == "post" else None
    side = ""
    if declared == "cutoff":
        # 保存参数叠加 plan.cutoff 显式给出的字段：只改天数时仍用该表保存的截止日 / 取侧
        params = await resolve_cutoff_params(db, target, plan.cutoff, wp_id=wp_id, project_id=project_id)
        cut = params.cutoff_date or period_end
        if cut is None:
            raise ValueError("项目未设置审计期末，无法确定截止日")
        side = window_side_of(target, params)
        start, end = cutoff_window(cut, params, side)
        filters.update(date_from=start.isoformat(), date_to=end.isoformat(), exclude_closing=params.exclude_closing)
        if params.amount_min > 0:
            filters["amount_min"] = str(params.amount_min)
        resolved["cutoff"] = {"date": cut.isoformat(), "window": [start.isoformat(), end.isoformat()],
                              "side": side, "closing_excluded": None}
        resolved["closing"] = params.exclude_closing
        post_after = cut if side == "post" else None
    else:
        closing = plan.exclude_closing if plan.exclude_closing is not None else closing_default(
            target, list(filters.get("account_codes") or []))
        filters["exclude_closing"] = closing
        resolved["closing"] = closing
    if post_after is not None:
        status = post_ledger_status(declared, side, await has_post_ledger(db, project_id, year, post_after))
        if status:
            return done([], status=status, message=f"期后序时账要与本年一起导入：项目没有 {post_after.isoformat()} 之后的分录")
    if declared == "anchored":
        names = [str(a.get("counterparty") or "").strip() for a in anchors or () if isinstance(a, dict)]
        if not any(names):
            return done([], status="no_anchor_party", message="锚点行没有往来单位，本表空抽")
        from app.services.sampling_population_reconcile import resolve_effective_codes
        codes = (await resolve_effective_codes(db, project_id, list(filters.get("account_codes") or [])))[0]
        keys = await anchor_voucher_keys(db, project_id, year, party_names=names, account_codes=codes)
        filters["include_voucher_keys"] = [k.to_str() for k in keys]

    # 第 3~4 步：总体统计与阈值
    pm = None if uniform or declared == "walkthrough" or key_cap <= 0 else await performance_materiality(db, project_id, year)
    t0 = (pm * ratio).quantize(CENT) if pm is not None else None
    ks = [key_cap, key_cap + 1] if declared != "walkthrough" and key_cap > 0 else []
    if ks and t0 is None and key_top_n > 0:
        ks.append(key_top_n)
    probe = await calls.probe(filters, threshold=t0, ks=ks)
    count = probe["count"]
    excluded = probe["closing_excluded"]
    resolved["closing_excluded"] = excluded
    if resolved["cutoff"] is not None and excluded is not None:
        resolved["cutoff"]["closing_excluded"] = excluded
        if count + excluded:
            notes.append(f"窗口内 {count + excluded} 笔，其中结转凭证 {excluded} 笔已排除")
    elif resolved.get("closing") and excluded:
        notes.append(f"结转凭证 {excluded} 笔已排除")
    kind = declared if uniform else resolve_kind(target, count, rules=data)
    resolved.update(kind=kind, population_count=count, population_amount=str(probe["amount"]))
    if count == 0:
        return done([], 0)
    if kind == "full":  # 第 7 步：小总体全查
        items = [dict(it, why="full") for it in (await calls.take_key(Decimal("0"), filters))[0]]
        resolved["sample_size_used"] = len(items)
        notes.append(f"总体 {count} 笔，已全查")
        return done(items, count)
    if kind == "walkthrough":
        size = plan.sample_size if plan.sample_size is not None else d["walkthrough_size"]
        items = await calls.sample(method, min(size, count), filters, "walkthrough")
        resolved["sample_size_used"] = len(items)
        if size > count:
            notes.append(f"总体 {count} 笔，不足设定的 {size} 笔，已全部抽取")
        return done(items, count)

    threshold = t0
    key_hits = probe["key_count"] if t0 is not None else 0
    if t0 is not None:
        resolved["threshold_source"] = "pm"
    elif ks and key_top_n > 0:
        threshold = probe["kth"].get(key_top_n) or Decimal("0")  # 总体不足 N 笔：全部算关键项目
        resolved["threshold_source"] = "top_n"
        if not uniform:
            notes.append(f"项目未录实际执行的重要性，关键项目取金额最大的 {key_top_n} 笔，请去设置重要性")
        cached = (probe.get("kth_hits") or {}).get(key_top_n)  # 总体统计时已算（注入的 extract 没给就再统计一次）
        key_hits = count if threshold <= 0 else cached if cached is not None else (
            await calls.probe(filters, threshold=threshold))["key_count"]
    if threshold is not None and key_hits > key_cap:
        resolved["threshold_raised_from"] = str(threshold)
        raised = cap_threshold(probe.get("tops") or [], key_cap)
        threshold = raised if probe.get("tops") else probe["kth"].get(key_cap)
    if key_cap and key_hits > key_cap * 10:
        notes.append(f"关键项目命中 {key_hits} 笔，超过上限 {key_cap} 的 10 倍，实际执行的重要性可能偏小")
    key_items: list[dict] = []
    key_pop, key_amount = 0, Decimal("0")
    if threshold is not None:  # 第 5 步：关键项目
        base_min = Decimal(str(filters.get("amount_min") or 0))
        f1 = dict(filters, amount_min=str(max(threshold, base_min)))
        key_items, key_pop, key_amount = await calls.take_key(threshold, f1)
        key_items = sorted(key_items, key=_mag, reverse=True)[:key_cap]
    resolved.update(threshold=None if threshold is None else str(threshold), key_hits=key_hits,
                    key_taken=len(key_items), key_unchecked=max(key_hits - len(key_items), 0))
    if resolved["threshold_raised_from"] is not None and threshold is not None:
        notes.append(f"阈值由 {resolved['threshold_raised_from']} 抬到 {threshold}，"
                     f"另有 {resolved['key_unchecked']} 笔超过原阈值未全查")
    elif resolved["threshold_raised_from"] is not None:
        notes.append(f"原阈值 {resolved['threshold_raised_from']} 处同额超过上限，同额分录改在代表性样本里抽")
    if kind == "large":
        notes.append("大额检查只抽关键项目")
        return done(key_items, count)

    # 第 6 步：代表性样本（金额 < 阈值）
    rest_rows = count - key_pop
    rest_amount = probe["amount"] - key_amount
    size = plan.sample_size if plan.sample_size is not None else size_from_table(
        rest_rows, risk, scale=plan.scale, rules=data)
    resolved["size_basis"] = {"rest_rows": rest_rows, "rest_amount": str(rest_amount),
                              "bucket": _bucket_max(rest_rows, data) if rest_rows > 0 else None}
    rest_items: list[dict] = []
    if threshold is None or threshold > CENT:
        f2 = dict(filters)
        if threshold is not None:
            f2["amount_max"] = str(threshold - CENT)
        why = "cutoff" if kind == "cutoff" else method
        rest_items = await calls.sample(method, min(size, rest_rows), f2, why)
    resolved["sample_size_used"] = len(rest_items)
    if size > rest_rows:
        notes.append(f"剩余总体 {rest_rows} 笔，不足设定的 {size} 笔，已全部抽取")
    return done(merge_segments(key_items, rest_items), count)


def make_extract(pid: UUID, db: AsyncSession, current_user: Any, *, wp_id: UUID, year: int) -> Extract:
    """用 voucher_extract 做 run_plan 的抽取函数（与一键抽凭现有调用同一请求体）。"""
    from app.routers.voucher_sampling import VoucherExtractRequest, voucher_extract

    async def extract(method: str, params: dict, filters: dict, *, seed: Optional[int],
                      population_mode: Optional[str]) -> dict:
        req = VoucherExtractRequest(sampling_method=method, sampling_params=params, random_seed=seed,
                                    final_population_mode=population_mode, filters=filters,
                                    workpaper_id=wp_id, year=year)
        return await voucher_extract(pid, req, db, current_user)

    return extract

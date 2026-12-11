"""D4 分析表 / 附注披露表跟随公式管理统一刷新（spec d3-d4-formula-hub-linkage 续）。

原先三处都是「页面打开时取一次、存过就不再变」，公式管理刷新碰不到：

* **D4-6 重要指标**（``D4-6-indicators-v2``）：只在没存过时用打开页面那一刻的预填，存过后试算表变了也不更新；
* **D4-7 毛利率月度**（``D4-7-monthly``）：只在没存过时按 D4-2 汇总收入，成本恒 0、上期恒 0；
* **D4 附注披露表试算表缓存**（``D4-disc-{listed|soe}-tb-balances``）：只在页面第一次打开或手点「刷新」时取；
* **D4-9 重要客户结构**：全靠手填（见 :mod:`d4_customer_follow`）。

改为统一刷新时按公式算出最新值并写入。指标 / 月度是可编辑格：逐格比对上次自动写入的值（种子记录
``D4-6-seed-meta`` / ``D4-7-seed-meta``）——没人改过（等于上次自动值，或还是空 / 0）的格换成新值，改过的保留并在报告
里点名；披露表缓存是只读的试算表数，每次按试算表覆盖。取不到的数写 None（不造 0）。
"""
from __future__ import annotations

import json
import logging
import re
import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)

INDICATORS_ITEM = "D4-6-indicators-v2"
INDICATORS_META = "D4-6-seed-meta"
#: D4-6 固定 12 项（顺序 = 模板行序 = 前端 ``D4TabIndicator.DEFAULT_INDICATORS``，守卫对拍）
INDICATOR_KEYS = ("ar-to-assets", "ar-turnover-days", "ar-turnover-times", "last-quarter-ratio", "discount-ratio",
                  "allowance-ratio", "return-ratio", "bad-debt-ratio", "revenue-per-employee", "net-profit-margin",
                  "profit-per-employee", "sales-to-material")
MONTHLY_ITEM = "D4-7-monthly"
MONTHLY_META = "D4-7-seed-meta"
DISC_CACHE_ITEMS = ("D4-disc-listed-tb-balances", "D4-disc-soe-tb-balances")
TOLERANCE = 0.005
_NET_PROFIT_ROW = re.compile(r"^[一二三四五六七八九十]+、净利润")
_DISC_CODES = (("revenue_6001", "6001"), ("revenue_6051", "6051"), ("cost_6401", "6401"), ("cost_6402", "6402"))


def _num(v: Any) -> float | None:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _same(a: Any, b: Any) -> bool:
    x, y = _num(a), _num(b)
    if x is None or y is None:
        return x is None and y is None
    return abs(x - y) < TOLERANCE


def follow(current: Mapping[str, Any], fresh: Mapping[str, float | None], meta: Mapping[str, Any]
           ) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    """逐格合并：``(新值, 新种子记录, 人工改过未跟随的格)``。

    跟随条件（任一）：格还是空 / 0 且没有种子记录；等于上次自动写入的值；已经等于新值。其余按人工改过保留。"""
    values: dict[str, Any] = {}
    new_meta: dict[str, Any] = {}
    manual: list[str] = []
    for key, new in fresh.items():
        cur = current.get(key)
        blank = key not in meta and (_num(cur) is None or _num(cur) == 0)
        if blank or (key in meta and _same(cur, meta[key])) or _same(cur, new):
            values[key] = new
            new_meta[key] = new
        else:
            values[key] = cur
            manual.append(key)
            if key in meta:
                new_meta[key] = meta[key]
    return values, new_meta, manual


def _json(raw: Any, default: Any) -> Any:
    try:
        parsed = json.loads(raw) if isinstance(raw, str) and raw else default
    except ValueError:
        return default
    return parsed if isinstance(parsed, type(default)) else default


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _r(v: float | None, nd: int = 2) -> float | None:
    return None if v is None else round(float(v), nd)


# ── 取数 ─────────────────────────────────────────────────────────────────────


async def _report_rows(db, project_id: uuid.UUID, year: int) -> dict[str, tuple[float | None, float | None]]:
    """本年度报表的资产总计（BS-039）与净利润行（利润表「X、净利润」）：``{key: (本期, 上期)}``。"""
    import sqlalchemy as sa

    # 🔴 原 render 预填从 audit_platform_models 导入 FinancialReport（那里没有这个类）⇒ ImportError 被吞、资产总计恒空
    from app.models.report_models import FinancialReport
    from app.models.report_models import FinancialReportType as ReportType

    rows = (await db.execute(sa.select(
        FinancialReport.report_type, FinancialReport.row_code, FinancialReport.row_name,
        FinancialReport.current_period_amount, FinancialReport.prior_period_amount,
    ).where(
        FinancialReport.project_id == project_id, FinancialReport.year == year,
        FinancialReport.is_deleted == sa.false(),
        FinancialReport.report_type.in_((ReportType.balance_sheet, ReportType.income_statement)),
    ).order_by(FinancialReport.row_code))).all()
    out: dict[str, tuple[float | None, float | None]] = {}
    for rtype, code, name, cur, prior in rows:
        kind = getattr(rtype, "value", rtype)
        if kind == ReportType.balance_sheet.value and code == "BS-039":
            out["assets"] = (_num(cur), _num(prior))
        elif kind == ReportType.income_statement.value and "profit" not in out and _NET_PROFIT_ROW.match(
                str(name or "").strip()):
            out["profit"] = (_num(cur), _num(prior))
    return out


async def load_sources(db, project_id: uuid.UUID, year: int) -> dict[str, Any] | None:
    """一次取齐三处要用的数：试算表审定（本期 / 年初）、上年损益发生额、报表资产总计与净利润。读失败返回 None。"""
    from app.services.formula_push.sources import load_prior_pl, load_tb_audited

    codes = ("1122", "1231-02", "6001", "6051", "6401", "6402")
    try:
        async with db.begin_nested():
            tb = await load_tb_audited(db, project_id, year, codes)
            prior = await load_prior_pl(db, project_id, year, ("6001", "6051", "6401", "6402"))
            report = await _report_rows(db, project_id, year)
    except Exception as exc:  # noqa: BLE001
        logger.warning("D4 分析表取数失败（本次不跟随）: %s", exc)
        return None
    if not tb.available:
        return None

    def tb_val(code: str, col: str) -> float | None:
        row = tb.tb_data.get(code)
        return None if row is None or row.get(col) is None else float(row[col])

    def prior_val(code: str) -> float | None:
        row = (prior.tb_data or {}).get(code) if prior is not None else None
        return None if not row or row.get("本期发生额") is None else float(row["本期发生额"])

    return {"tb": tb_val, "prior": prior_val, "report": report}


# ── D4-6 重要指标 ─────────────────────────────────────────────────────────────


def indicator_inputs(src: Mapping[str, Any]) -> tuple[dict, dict, float | None, float | None]:
    """``build_d4_indicator_prefill`` 的四个入参（键沿用 1122 / 6001 / 4103 / 1231）：

    * 期初应收用本年试算表年初余额（不依赖上年试算表）；坏账准备只取应收账款的（1231-02，原先 LIKE '1231%'
      把应收票据 / 其他应收款的坏账准备也加进来）；净利润取利润表「净利润」行（原先取 4103 本年利润，结转后恒 0）；
      资产总计取本年报表 BS-039 本期 / 上期（原先找不到时退到 BS-021 = 债权投资）。"""
    tb, prior, report = src["tb"], src["prior"], src["report"]
    profit = report.get("profit", (None, None))
    assets = report.get("assets", (None, None))
    cur = {"1122": tb("1122", "期末余额"), "6001": tb("6001", "本期发生额"), "4103": profit[0],
           "1231": tb("1231-02", "期末余额")}
    pri = {"1122": tb("1122", "年初余额"), "6001": prior("6001"), "4103": profit[1], "1231": tb("1231-02", "年初余额")}
    return ({k: v for k, v in cur.items() if v is not None}, {k: v for k, v in pri.items() if v is not None},
            assets[0], assets[1])


def compute_indicators(src: Mapping[str, Any]) -> dict[str, dict[str, float | None]]:
    from app.routers.wp_render_strategies._d4_operating_revenue import build_d4_indicator_prefill

    return build_d4_indicator_prefill(*indicator_inputs(src))


def indicator_writes(remarks: Mapping[str, Any], fresh: Mapping[str, Mapping[str, float | None]]
                     ) -> tuple[dict[str, str], list[str]]:
    """``D4-6-indicators-v2`` 按指标 key 逐格（本期 / 上期）跟随；行的其余字段（行业均值、分析）不动。"""
    if not fresh:
        return {}, []
    rows = _json(remarks.get(INDICATORS_ITEM), [])
    rows = [dict(r) for r in rows if isinstance(r, dict)]
    if not rows:  # 没存过：按固定 12 项顺序建行（在线编辑按 key 对模板 12 行）
        rows = [{"key": k, "current": None, "prior": None} for k in INDICATOR_KEYS]
    by_key = {str(r.get("key")): r for r in rows if r.get("key")}
    current = {f"{k}.{p}": by_key.get(k, {}).get(p) for k in fresh for p in ("current", "prior")}
    flat = {f"{k}.{p}": v.get(p) for k, v in fresh.items() for p in ("current", "prior")}
    meta = _json(remarks.get(INDICATORS_META), {})
    values, new_meta, manual = follow(current, flat, meta)
    for cell, value in values.items():
        key, period = cell.rsplit(".", 1)
        row = by_key.get(key)
        if row is None:
            row = {"key": key, "current": None, "prior": None}
            rows.append(row)
            by_key[key] = row
        row[period] = value
    writes: dict[str, str] = {}
    if rows != _json(remarks.get(INDICATORS_ITEM), []):
        writes[INDICATORS_ITEM] = _dump(rows)
    if new_meta != meta:
        writes[INDICATORS_META] = _dump(new_meta)
    return writes, manual


# ── D4-7 毛利率月度 ───────────────────────────────────────────────────────────


async def cost_months(db, project_id: uuid.UUID, year: int) -> list[float] | None:
    """序时账主营业务成本（6401）按月借方发生额（成本费用类取借方，与收入取贷方同一口径）；没有分录返回 None。"""
    from app.services.formula_hub.detail_seed import side_session_call

    async def read(session):
        import sqlalchemy as sa

        from app.models.audit_platform_models import TbLedger
        from app.services.d4_extraction.occurrence import COST_SIDE, ledger_occurrence_expr
        from app.services.dataset_query import get_active_filter

        active = await get_active_filter(session, TbLedger.__table__, project_id, year)
        month = sa.cast(sa.extract("month", TbLedger.voucher_date), sa.Integer)
        rows = (await session.execute(sa.select(month.label("m"), sa.func.sum(ledger_occurrence_expr(COST_SIDE)).label("v"))
                                      .where(active, sa.extract("year", TbLedger.voucher_date) == year,
                                             TbLedger.account_code.like("6401%"))
                                      .group_by(month))).all()
        return rows

    try:
        rows = await side_session_call(db, read)
    except Exception as exc:  # noqa: BLE001
        logger.warning("D4-7 读取序时账成本失败: %s", exc)
        return None
    if not rows:
        return None
    out = [0.0] * 12
    for m, v in rows:
        if m and 1 <= int(m) <= 12:
            out[int(m) - 1] = round(float(v or 0), 2)
    return out


def monthly_fresh(remarks: Mapping[str, Any], costs: Sequence[float] | None,
                  src: Mapping[str, Any] | None) -> dict[str, float | None]:
    """D4-7 月度：收入 = D4-2 各产品同月之和（未审），成本 = 序时账 6401 同月借方，上期 = 上年试算表 6001 / 6401 发生额。"""
    from app.services.formula_hub.d4_adjudication import MAIN_ITEM

    rows = _json(remarks.get(MAIN_ITEM), [])
    revenue = [0.0] * 12
    has_rows = False
    for r in rows:
        months = r.get("months") if isinstance(r, dict) else None
        if isinstance(months, list) and len(months) == 12:
            has_rows = True
            for i, v in enumerate(months):
                revenue[i] += _num(v) or 0.0
    out: dict[str, float | None] = {}
    if has_rows:
        out.update({f"revenue.{i}": round(v, 2) for i, v in enumerate(revenue)})
    if costs is not None:
        out.update({f"cost.{i}": v for i, v in enumerate(costs)})
    if src is not None:
        out["priorRevenue"] = _r(src["prior"]("6001"))
        out["priorCost"] = _r(src["prior"]("6401"))
    return out


def monthly_writes(remarks: Mapping[str, Any], fresh: Mapping[str, float | None]) -> tuple[dict[str, str], list[str]]:
    stored = _json(remarks.get(MONTHLY_ITEM), {})
    data = {"revenue": list(stored.get("revenue") or [0] * 12)[:12], "cost": list(stored.get("cost") or [0] * 12)[:12],
            "priorRevenue": stored.get("priorRevenue"), "priorCost": stored.get("priorCost")}
    data["revenue"] += [0] * (12 - len(data["revenue"]))
    data["cost"] += [0] * (12 - len(data["cost"]))

    def get(cell: str) -> Any:
        if "." in cell:
            box, i = cell.split(".")
            return data[box][int(i)]
        return data[cell]

    before = json.loads(_dump(data))
    meta = _json(remarks.get(MONTHLY_META), {})
    values, new_meta, manual = follow({c: get(c) for c in fresh}, fresh, meta)
    for cell, value in values.items():
        if "." in cell:
            box, i = cell.split(".")
            data[box][int(i)] = value if value is not None else 0
        else:
            data[cell] = value
    writes: dict[str, str] = {}
    if fresh and (data != before or not remarks.get(MONTHLY_ITEM)):
        writes[MONTHLY_ITEM] = _dump(data)
    if new_meta != meta:
        writes[MONTHLY_META] = _dump(new_meta)
    return writes, manual


# ── 附注披露表试算表缓存 ───────────────────────────────────────────────────────


def disclosure_cache_writes(remarks: Mapping[str, Any], src: Mapping[str, Any] | None,
                            now: datetime | None = None) -> dict[str, str]:
    """两张附注披露表的试算表缓存（6001 / 6051 / 6401 / 6402 本期与上年发生额）；数没变不写（刷新时间也不动）。"""
    if src is None:
        return {}
    values: dict[str, float | None] = {}
    for name, code in _DISC_CODES:
        values[name] = _r(src["tb"](code, "本期发生额")) or 0.0
        values[f"prior_{name}"] = _r(src["prior"](code))
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    writes: dict[str, str] = {}
    for item in DISC_CACHE_ITEMS:
        old = _json(remarks.get(item), {})
        if old and all(_same(old.get(k), v) for k, v in values.items()):
            continue
        writes[item] = _dump({**values, "_refreshTime": stamp, "_source": "formula_hub"})
    return writes


async def writes(db, project_id: uuid.UUID, year: int, remarks: Mapping[str, Any]
                 ) -> tuple[dict[str, str], dict[str, Any]]:
    """关联一步：三处要写的条目与报告（``manual`` = 人工改过未跟随的格）。"""
    src = await load_sources(db, project_id, year)
    out: dict[str, str] = {}
    report: dict[str, Any] = {}
    if src is not None:
        w, manual = indicator_writes(remarks, compute_indicators(src))
        out.update(w)
        if manual:
            report["indicators_manual"] = manual
    fresh = monthly_fresh(remarks, await cost_months(db, project_id, year), src)
    if fresh:
        w, manual = monthly_writes(remarks, fresh)
        out.update(w)
        if manual:
            report["monthly_manual"] = manual
    out.update(disclosure_cache_writes(remarks, src))
    from app.services.formula_hub import d4_customer_follow

    total = _r(src["tb"]("6001", "本期发生额")) if src is not None else None
    w, manual = await d4_customer_follow.writes(db, project_id, year, remarks, total)
    out.update(w)
    if manual:
        report["customers_manual"] = manual
    return out, report

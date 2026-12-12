"""D3 预收账款明细表（D3-2）：款项性质预填 + 按序时账先进先出预计账龄（用户 2026-12-11：「需要预填充和预计账龄」）。

平台原则「账龄段与款项性质不推断」（``d3_detail_seed``）仍是默认：导入 / 统一刷新都不调本模块；只有用户在明细表上点
「预填性质 / 预计账龄」才执行，且只填空白（款项性质为空、期末账龄全为 0 的行），已填的一律不动；每行估了什么、按什么假设，
记在独立条目 ``D3-estimate-meta``（页面保存明细行时会丢掉行内未知键，标记不放行内）。

- 款项性质：按往来单位名称 + 序时账摘要的关键字归入致同四类（``NATURE_RULES``），都不命中归「其他」。
- 期末审定账龄：预收账款是贷方科目 —— 期初余额与本年每笔贷方形成余额层，借方先冲最早的层（先进先出）；余下各层按
  「审计截止日 − 发生日」天数落到项目账龄段。期初层的年龄：期初账龄有数时每段顺延一年，没有时按「1 年以内」假设。
  序时账算出的余额与本行期末审定数（含重分类、调整）不等时按比例缩放；对不上序时账（无此单位 / 方向相反）整额归第一段。
- 期初审定账龄：没有上年序时账，期初账龄全为 0 且期初审定数不为 0 时整额归第一段（标「按假设」）。
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Iterable, Mapping, Sequence

from app.services.formula_hub.d3_adjudication import DETAIL_ITEM, NATURE_ROWS

META_ITEM = "D3-estimate-meta"
CENT = 0.005
OTHER = "其他"
#: (款项性质, 关键字正则) —— 按顺序取第一个命中；都不命中归「其他」
NATURE_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("预收销售固定资产款", re.compile(r"固定资产|设备转让|处置资产")),
    ("预收销售土地使用权款", re.compile(r"土地使用权|土地转让|土地款")),
    ("合同不成立时已收取的对价", re.compile(r"合同不成立|合同解除|合同终止|合同无效")),
)
assert {label for label, _ in NATURE_RULES} | {OTHER} == {label for _key, label in NATURE_ROWS}


@dataclass(frozen=True)
class Segment:
    key: str
    day_from: int
    day_to: int | None


@dataclass(frozen=True)
class Movement:
    day: date
    debit: float
    credit: float
    summary: str = ""


def _num(value: Any) -> float:
    try:
        n = float(value or 0)
    except (TypeError, ValueError):
        return 0.0
    return n if n == n and n not in (float("inf"), float("-inf")) else 0.0


def classify_nature(name: str, summaries: Iterable[str] = ()) -> str:
    text = " ".join([name or "", *[s for s in summaries if s]])
    for label, pattern in NATURE_RULES:
        if pattern.search(text):
            return label
    return OTHER


def segment_of(days: int, segments: Sequence[Segment]) -> str:
    for seg in segments:
        if days >= seg.day_from and (seg.day_to is None or days <= seg.day_to):
            return seg.key
    return segments[-1].key if days > segments[-1].day_from else segments[0].key


def row_totals(row: Mapping[str, Any]) -> tuple[float, float]:
    """(期初审定 H, 期末审定 T) —— 与前端 ``recalcRowFormulas`` 同式（贷方科目）。"""
    e = _num(row.get("priorUnadjusted"))
    h = e + _num(row.get("priorAdjustment")) + _num(row.get("priorReclass"))
    q = e + _num(row.get("credit")) - _num(row.get("debit")) + _num(row.get("entityReclass"))
    return h, q + _num(row.get("endAje")) + _num(row.get("endRje"))


def fifo_layers(opening: Sequence[tuple[int, float]], movements: Sequence[Movement], base: date
                ) -> list[tuple[int, float]]:
    """余额层 [(距截止日天数, 带号金额)]：贷方 +、借方 −，反向发生先冲最早的层，冲完剩余另起一层。"""
    layers: list[list[float]] = [[float(d), a] for d, a in sorted(opening, key=lambda x: -x[0]) if abs(a) >= CENT]

    def apply(days: int, amount: float) -> None:
        while abs(amount) >= CENT and layers and (layers[0][1] > 0) != (amount > 0):
            take = min(abs(amount), abs(layers[0][1]))
            sign = 1 if amount > 0 else -1
            layers[0][1] += sign * take
            amount -= sign * take
            if abs(layers[0][1]) < CENT:
                layers.pop(0)
        if abs(amount) >= CENT:
            layers.append([float(days), amount])

    for m in sorted(movements, key=lambda x: x.day):
        days = (base - m.day).days
        if m.credit:
            apply(days, m.credit)
        if m.debit:
            apply(days, -m.debit)
    return [(int(d), a) for d, a in layers]


def _round_to(buckets: dict[str, float], target: float) -> dict[str, float]:
    out = {k: round(v, 2) for k, v in buckets.items()}
    diff = round(target - sum(out.values()), 2)
    if abs(diff) >= CENT and out:
        biggest = max(out, key=lambda k: abs(out[k]))
        out[biggest] = round(out[biggest] + diff, 2)
    return out


def allocate(layers: Sequence[tuple[int, float]], target: float, segments: Sequence[Segment]
             ) -> tuple[dict[str, float], str]:
    """余额层按天数落段、按目标数（期末审定）缩放 → ({段: 金额}, 方式)。"""
    zero = {s.key: 0.0 for s in segments}
    if abs(target) < CENT:
        return zero, "zero"
    total = sum(a for _d, a in layers)
    if not layers or abs(total) < CENT or (total > 0) != (target > 0):
        return {**zero, segments[0].key: round(target, 2)}, "first_segment"
    ratio = target / total
    buckets = dict(zero)
    for days, amount in layers:
        buckets[segment_of(days, segments)] += amount * ratio
    return _round_to(buckets, target), ("ledger_fifo" if abs(ratio - 1) < 1e-9 else "ledger_fifo_scaled")


def _blank(aging: Any, segments: Sequence[Segment]) -> bool:
    box = aging if isinstance(aging, dict) else {}
    return all(abs(_num(box.get(s.key))) < CENT for s in segments)


def estimate(rows: Sequence[dict[str, Any]], ledger: Mapping[str, Sequence[Movement]],
             segments: Sequence[Segment], base: date, year_start: date) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """→ (新行, 报告)。只改空白：款项性质为空才填，期末 / 期初账龄全为 0 才估。"""
    keys = [s.key for s in segments]
    span = (base - year_start).days + 1  # 期初层在截止日的年龄 = 上年年末年龄 + 本年天数
    report: dict[str, Any] = {"rows": {}, "nature": defaultdict(int), "aging": defaultdict(int), "prior_assumed": 0,
                              "kept_nature": 0, "kept_aging": 0, "no_ledger": []}
    out = []
    for raw in rows:
        row = dict(raw)
        name = str(row.get("customerName") or "")
        moves = list(ledger.get(name, ()))
        marks: dict[str, str] = {}
        if not str(row.get("nature") or "").strip():
            row["nature"] = classify_nature(name, [m.summary for m in moves])
            marks["nature"] = "keyword" if row["nature"] != OTHER else "default_other"
            report["nature"][row["nature"]] += 1
        else:
            report["kept_nature"] += 1
        h, t = row_totals(row)
        prior = {k: _num((row.get("agingPrior") or {}).get(k)) for k in keys}
        if _blank(row.get("agingPrior"), segments) and abs(h) >= CENT:
            prior = {**{k: 0.0 for k in keys}, keys[0]: round(h, 2)}
            row["agingPrior"] = prior
            marks["agingPrior"] = "assumed_first_segment"
            report["prior_assumed"] += 1
        if _blank(row.get("agingAudited"), segments):
            ptotal = sum(prior.values())
            scale = h / ptotal if abs(ptotal) >= CENT else 0.0
            # 期初层至少比上年末早一天发生 ⇒ 年龄 = 本年天数 + max(上年末所在段起点, 1)（1 年以内的期初余额本期末满 1 年）
            opening = [(span + max(s.day_from, 1), prior[s.key] * scale) for s in segments]
            aging, how = allocate(fifo_layers(opening, moves, base), t, segments)
            row["agingAudited"] = aging
            if how != "zero":
                marks["agingAudited"] = how if moves else ("opening_only" if how != "first_segment" else how)
                report["aging"][marks["agingAudited"]] += 1
                if not moves:
                    report["no_ledger"].append(name)
        else:
            report["kept_aging"] += 1
        if marks:
            report["rows"][str(row.get("rowId") or name)] = marks
        out.append(row)
    report["nature"], report["aging"] = dict(report["nature"]), dict(report["aging"])
    return out, report


def meta_json(report: Mapping[str, Any], base: date) -> str:
    return json.dumps({
        "estimated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "base_date": base.isoformat(),
        "assumptions": ["款项性质按单位名称与序时账摘要关键字归类，未命中归「其他」",
                        "期末账龄按序时账先进先出：贷方形成余额、借方冲最早的余额层；与期末审定数不等时按比例缩放",
                        "无上年序时账：期初账龄为空时整额按「1 年以内」，期初余额层在本期末顺延一年"],
        "rows": report["rows"],
    }, ensure_ascii=False)


# ---------------------------------------------------------------- 读库


async def load_ledger(db, project_id: Any, year: int) -> tuple[dict[str, list[Movement]], dict[str, Any]]:
    """本年辅助明细账（科目前缀与辅助维度同 D3 辅助余额导入）按单位名称归集。"""
    import sqlalchemy as sa

    from app.models.audit_platform_models import TbAuxLedger
    from app.services.d_cycle_extraction.d_aux_import import aggregate_d_cycle_aux
    from app.services.dataset_query import get_active_filter

    agg = await aggregate_d_cycle_aux(db, str(project_id), year, "D3")
    info = {"prefixes": list(agg.prefixes), "aux_type": agg.aux_type}
    if not agg.prefixes:
        return {}, info
    conds = [await get_active_filter(db, TbAuxLedger.__table__, project_id, year),
             sa.or_(*(TbAuxLedger.account_code.like(f"{p}%") for p in agg.prefixes))]
    if agg.aux_type:
        conds.append(TbAuxLedger.aux_type == agg.aux_type)
    rows = (await db.execute(sa.select(
        TbAuxLedger.aux_name, TbAuxLedger.voucher_date, TbAuxLedger.debit_amount, TbAuxLedger.credit_amount,
        TbAuxLedger.summary).where(*conds))).all()
    out: dict[str, list[Movement]] = defaultdict(list)
    for name, day, debit, credit, summary in rows:
        if day is None:
            continue
        out[str(name or "")].append(Movement(day, _num(debit), _num(credit), str(summary or "")))
    info["ledger_rows"] = len(rows)
    return dict(out), info


async def segments_for(db, project_id: Any) -> list[Segment]:
    from app.services import aging_config_service as acs

    try:
        segs = await acs.get_effective_segments(project_id, "D3", db)
    except Exception:  # noqa: BLE001
        segs = acs.PRESET_SEGMENTS[acs.DEFAULT_SUBJECT_PRESETS["D3"]]
    return [Segment(s.key, int(s.dayFrom), None if s.dayTo is None else int(s.dayTo)) for s in segs]


async def run(db, project_id: Any, year: int, wp_id: Any, base: date) -> dict[str, Any]:
    """读明细 → 估 → CAS 写回明细与标记条目；有人刚改过返回冲突原因、不写。"""
    from app.services.formula_hub.linkage_d2 import _write
    from app.services.formula_push.engine import _read_entries

    snapshot = await _read_entries(db, wp_id, "D3")
    raw = snapshot.get(DETAIL_ITEM, (None, None))[0]
    try:
        rows = json.loads(raw) if raw else []
    except (TypeError, ValueError):
        rows = []
    rows = [r for r in rows if isinstance(r, dict)]
    if not rows:
        return {"status": "skipped", "reason": "D3-2 明细表还没有行，请先从辅助余额表导入"}
    segments = await segments_for(db, project_id)
    ledger, info = await load_ledger(db, project_id, year)
    new_rows, report = estimate(rows, ledger, segments, base, date(year, 1, 1))
    if not report["rows"]:
        return {"status": "unchanged", "reason": "款项性质与账龄都已填写，没有可预填的行", **_summary(report, info)}
    writes = {DETAIL_ITEM: json.dumps(new_rows, ensure_ascii=False), META_ITEM: meta_json(report, base)}
    conflict = await _write(db, project_id, year, wp_id, snapshot, writes, wp_code="D3")
    if conflict:
        return {"status": "conflict", "reason": conflict}
    return {"status": "estimated", **_summary(report, info)}


def _summary(report: Mapping[str, Any], info: Mapping[str, Any]) -> dict[str, Any]:
    return {"nature_filled": report["nature"], "aging_estimated": report["aging"],
            "prior_assumed": report["prior_assumed"], "kept_nature": report["kept_nature"],
            "kept_aging": report["kept_aging"], "no_ledger_count": len(report["no_ledger"]),
            "no_ledger_sample": report["no_ledger"][:10], "ledger": dict(info)}


async def run_for_wp(db, wp_id: Any) -> dict[str, Any]:
    """端点入口：按底稿取项目、审计年度与截止日（截止日 = 账龄基准日）。"""
    import sqlalchemy as sa
    from fastapi import HTTPException

    wp = (await db.execute(sa.text(
        "SELECT w.project_id, p.audit_year, p.audit_period_end FROM working_paper w JOIN projects p "
        "ON p.id = w.project_id WHERE w.id = :w AND NOT p.is_deleted"), {"w": str(wp_id)})).first()
    if not wp:
        raise HTTPException(404, "底稿不存在")
    if not wp.audit_year or not wp.audit_period_end:
        raise HTTPException(422, "项目未设置审计年度或审计截止日，无法计算账龄")
    return await run(db, wp.project_id, int(wp.audit_year), wp_id, wp.audit_period_end)

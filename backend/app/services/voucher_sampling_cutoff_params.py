"""截止表参数读写（spec voucher-sampling-subject-rules ADR-6 / ADR-8、设计 §4.3）。

每张截止表的窗口参数存在 `BatchTarget.criteria_key` 指的 checklist 条目里（值在 remark 列，JSON），
页面与一键抽凭读写同一份。四种存法：
- cycle（I2 / I6 页面）：{cutoffDate, daysBefore, daysAfter, amountThreshold, firstYearClient, ...}；
  本表键读不到时页面回退 `{wp_code}-cutoff-shared-criteria`，这里同样回退。
- k8（K8-6 / K8-7 页签）：{sampleDays, sampleCount, firstEngagement}；只有 sampleDays 时前后都取它。
- window（缺省，L8-5 / D4-17/18 新键）：{daysBefore, daysAfter, windowSide, excludeClosing, amountMin}。
- panel（E1-21 / E1-22 页面截止取数面板存的参数）：与 window 相同，但金额下限是 amountThreshold，截止日是
  cutoffDate；面板另存的方向 / 凭证字 / 摘要 / 排除已抽四个筛选项一键抽凭不用，写回时原样保留。
截止日：`cutoff_date_key`（如 L8-5-reportDate，remark 是纯日期）优先，其次 criteria 里的 cutoffDate，
都没有用项目审计期末 projects.audit_period_end。写回只改窗口字段，其他字段原样保留。
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

import sqlalchemy as sa
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.checklist_response_writer import ChecklistResponseWriter
from app.services.voucher_sampling_rules import criteria_format_of, cutoff_side_fixed, load_rules

DAYS_MIN, DAYS_MAX = 1, 60
WINDOW_SIDES = ("pre", "post", "both")


class CutoffParams(BaseModel):
    """截止六项参数（设计 §2.2）。cutoff_date / window_side 为 None 表示用默认（项目期末 / 该表默认取侧）。"""

    cutoff_date: date | None = None
    days_before: int = Field(5, ge=DAYS_MIN, le=DAYS_MAX)
    days_after: int = Field(5, ge=DAYS_MIN, le=DAYS_MAX)
    window_side: Literal["pre", "post", "both"] | None = None
    exclude_closing: bool = True
    amount_min: Decimal = Field(Decimal("0"), ge=0)


def _as_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and len(value.strip()) >= 10:
        try:
            return date.fromisoformat(value.strip()[:10])
        except ValueError:
            return None
    return None


def _days(value: Any, fallback: int) -> int:
    """照页面 `Math.max(1, Number(x) || fallback)` 读；超过 60 天按 60（R4.1 范围）。"""
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        number = 0
    return min(DAYS_MAX, max(DAYS_MIN, number or fallback))


def _amount(value: Any) -> Decimal:
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return Decimal("0")
    return number if number.is_finite() and number > 0 else Decimal("0")


def _amount_key(fmt: str) -> str:
    """金额下限存在哪个字段：I2 / I6 与截止取数面板用 amountThreshold，其余用 amountMin。"""
    return "amountThreshold" if fmt in ("cycle", "panel") else "amountMin"


def _json_number(value: Decimal) -> int | float:
    return int(value) if value == value.to_integral_value() else float(value)


def _parse_remark(remark: Any) -> Any:
    if remark is None or isinstance(remark, (dict, list)):
        return remark
    try:
        return json.loads(remark)
    except (TypeError, ValueError):
        return remark


PENDING_DOCUMENT_DATE = "待补单据日期"


def cutoff_status_of(voucher_date: Any, document_date: Any, cutoff_date: Any) -> tuple[str, bool]:
    """截止判定（R4.7，设计 §4.5，前端 cutoffStatusOf 同口径）→ (状态, 是否可能跨期)。

    凭证日期与单据日期都有：分处截止日两侧为「可能跨期」，否则「正常」；缺任一日期为「待补单据日期」、不判跨期。
    """
    vd, dd, cut = _as_date(voucher_date), _as_date(document_date), _as_date(cutoff_date)
    if vd is None or dd is None or cut is None:
        return PENDING_DOCUMENT_DATE, False
    cross = (vd <= cut) != (dd <= cut)
    return ("可能跨期" if cross else "正常"), cross


def side_window(cutoff_date: date, days_before: int, days_after: int, side: str) -> tuple[date, date]:
    """窗口取侧 → 实际查询区间（ADR-8，前端 cutoffJudgment.sideQueryRange 同口径）。

    pre = 截止日前 N 天到截止日当天；post = 截止日次日到后 M 天；both = 前 N 天到后 M 天。
    """
    start = cutoff_date + timedelta(days=1) if side == "post" else cutoff_date - timedelta(days=days_before)
    end = cutoff_date if side == "pre" else cutoff_date + timedelta(days=days_after)
    return start, end


def window_side_of(target: Any, params: CutoffParams) -> str:
    """本次实际取侧：L8-5 期前 / 期后固定一侧；其余用参数，未选用该表默认（ADR-8）。"""
    if cutoff_side_fixed(target):
        return target.cutoff_side
    return params.window_side or target.cutoff_side


def parse_cutoff_params(
    target: Any, criteria: Any, *, date_value: Any = None, period_end: Any = None,
    rules: dict[str, Any] | None = None,
) -> CutoffParams:
    """把 criteria（已解析的 JSON）与截止日来源统一为参数，取侧与截止日都已落成具体值。"""
    defaults = (rules or load_rules())["defaults"]["cutoff"]
    stored = criteria if isinstance(criteria, dict) else {}
    fmt = criteria_format_of(target)
    before_raw, after_raw = stored.get("daysBefore"), stored.get("daysAfter")
    if fmt == "k8" and before_raw is None and after_raw is None:
        before_raw = after_raw = stored.get("sampleDays")
    amount_raw = stored.get(_amount_key(fmt))
    closing = stored.get("excludeClosing")
    side = stored.get("windowSide")
    params = CutoffParams(
        cutoff_date=_as_date(_parse_remark(date_value)) or _as_date(stored.get("cutoffDate")) or _as_date(period_end),
        days_before=_days(before_raw, defaults["days_before"]),
        days_after=_days(after_raw, defaults["days_after"]),
        window_side=side if side in WINDOW_SIDES else None,
        exclude_closing=closing if isinstance(closing, bool) else defaults["exclude_closing"],
        amount_min=_amount(amount_raw) if amount_raw is not None else _amount(defaults["amount_min"]),
    )
    return params.model_copy(update={"window_side": window_side_of(target, params)})


def merge_cutoff_criteria(target: Any, stored: Any, params: CutoffParams) -> dict[str, Any]:
    """把参数合并进已存的 criteria，只改窗口字段；截止日有单独键时不写进 criteria（由调用方写那个键）。"""
    merged = dict(stored) if isinstance(stored, dict) else {}
    fmt = criteria_format_of(target)
    merged["daysBefore"] = params.days_before
    merged["daysAfter"] = params.days_after
    merged["excludeClosing"] = params.exclude_closing
    merged[_amount_key(fmt)] = _json_number(params.amount_min)
    if fmt == "k8" and params.days_before == params.days_after:
        # 页签现在只认 sampleDays；前后不等时保留原值，等页签改为读前后两个天数（任务 8）
        merged["sampleDays"] = params.days_before
    if not cutoff_side_fixed(target) and params.window_side is not None:
        merged["windowSide"] = params.window_side
    if params.cutoff_date is not None and not target.cutoff_date_key:
        merged["cutoffDate"] = params.cutoff_date.isoformat()
    return merged


async def _stored_value(db: AsyncSession, wp_id: str, item_id: str) -> Any:
    row = (await db.execute(
        sa.text("SELECT remark, conclusion FROM checklist_responses WHERE wp_id = :wp AND item_id = :item"),
        {"wp": str(wp_id), "item": item_id},
    )).first()
    if row is None:
        return None
    return _parse_remark(row[0] if row[0] is not None else row[1])


async def _stored_criteria(db: AsyncSession, target: Any, wp_id: str) -> Any:
    stored = await _stored_value(db, wp_id, target.criteria_key)
    if not isinstance(stored, dict) and criteria_format_of(target) == "cycle":
        stored = await _stored_value(db, wp_id, f"{target.wp_code}-cutoff-shared-criteria")
    return stored


async def project_period_end(db: AsyncSession, project_id: Any) -> date | None:
    value = (await db.execute(
        sa.text("SELECT audit_period_end FROM projects WHERE id = :pid"), {"pid": str(project_id)},
    )).scalar()
    return _as_date(value)


async def read_cutoff_params(db: AsyncSession, target: Any, *, wp_id: Any, project_id: Any) -> CutoffParams:
    """读该表保存的截止参数；没保存过给默认值（rules defaults.cutoff），截止日默认项目审计期末。"""
    criteria = await _stored_criteria(db, target, str(wp_id))
    date_value = await _stored_value(db, str(wp_id), target.cutoff_date_key) if target.cutoff_date_key else None
    return parse_cutoff_params(
        target, criteria, date_value=date_value, period_end=await project_period_end(db, project_id),
    )


def explicit_fields(override: CutoffParams | None) -> dict[str, Any]:
    """请求里显式给出且不为 None 的字段（pydantic model_fields_set）；没给的用该表保存值，不用模型默认值。"""
    if override is None:
        return {}
    return {k: getattr(override, k) for k in override.model_fields_set if getattr(override, k) is not None}


def overlay_cutoff_params(target: Any, stored: CutoffParams, override: CutoffParams | None) -> CutoffParams:
    """保存参数上叠加本次显式给出的字段；取侧重算（L8-5 仍固定一侧）。"""
    merged = stored.model_copy(update=explicit_fields(override))
    return merged.model_copy(update={"window_side": window_side_of(target, merged)})


async def resolve_cutoff_params(
    db: AsyncSession, target: Any, override: CutoffParams | None, *, wp_id: Any, project_id: Any,
) -> CutoffParams:
    """本次实际使用的截止参数：该表保存值（截止日缺省为项目期末）叠加请求显式给出的字段。"""
    stored = await read_cutoff_params(db, target, wp_id=wp_id, project_id=project_id)
    return overlay_cutoff_params(target, stored, override)


async def write_cutoff_params(
    db: AsyncSession, target: Any, params: CutoffParams, *, wp_id: Any, project_id: Any,
) -> dict[str, Any]:
    """把本次参数合并写回 criteria 键（经 ChecklistResponseWriter，只 flush 不 commit）；返回写入的 criteria。

    未显式给出的窗口字段用该表保存值（不被模型默认值覆盖）；截止日与取侧只在显式给出时写。
    """
    writer = await ChecklistResponseWriter.for_workpaper(db, wp_id, expected_project_id=project_id)
    given = explicit_fields(params)
    stored = await read_cutoff_params(db, target, wp_id=writer.wp_id, project_id=project_id)
    params = stored.model_copy(update={**given, "cutoff_date": given.get("cutoff_date"),
                                       "window_side": given.get("window_side")})
    merged = merge_cutoff_criteria(target, await _stored_criteria(db, target, writer.wp_id), params)
    await writer.upsert(target.criteria_key, remark=json.dumps(merged, ensure_ascii=False))
    if params.cutoff_date is not None and target.cutoff_date_key:
        await writer.upsert(target.cutoff_date_key, remark=params.cutoff_date.isoformat())
    return merged

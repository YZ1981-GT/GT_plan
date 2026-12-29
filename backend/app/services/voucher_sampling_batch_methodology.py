"""一键抽凭写入后的底稿抽样方法学（spec voucher-sampling-subject-rules R6.1，任务 10）。

底稿正文的方法学条（前端 `WpSamplingMethodologyBar`）读 `{底稿编码}-sampling-methodology` 条目，
原来只有页面抽凭引擎回填时由页面写；一键抽凭在服务端直接写行，这个条目从没写过，条上看不到本次怎么抽的。
确认写入每张表后在这里算出新条目内容，由 `_process_target` 经同一个 writer 写入（不新增表，R8.3）：
- 同一底稿可能有几张抽凭表共用这一条：`tables` 按抽凭表各留最近一次一键抽凭，顶层是各表合计；
- 页面引擎回填会整条覆盖（没有 `tables`），之后的一键抽凭从空开始，「最后一次抽样为准」；
- 金额覆盖率 = 样本金额 / 总体金额，金额都按分录借贷两栏绝对值较大者；总体金额取不到就不写覆盖率。
本模块只读不写，便于纯函数测试。
"""

from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation
from typing import Any, Optional
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.voucher_sampling_batch import needs_post_pass

SOURCE = "batch"
_RATE = Decimal("0.0001")


def methodology_item_id(wp_code: str) -> str:
    """与前端 `samplingMethodologyItemKey` 同一键。"""
    return f"{wp_code}-sampling-methodology"


def _dec(value: Any) -> Optional[Decimal]:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _magnitude(item: dict) -> Decimal:
    values = [abs(d) for d in (_dec(item.get(k)) for k in ("debit_amount", "credit_amount")) if d is not None]
    return max(values, default=Decimal("0"))


def _rate(sample: Decimal, population: Optional[Decimal]) -> Optional[float]:
    if population is None or population <= 0:
        return None
    return float((sample / population).quantize(_RATE))


def population_amount(plan_resolved: Optional[dict], fallback: Any = None) -> Optional[Decimal]:
    """总体金额：按科目规则取 plan_resolved（有期后区的加期后段）；统一笔数用调用方给的值。"""
    if not plan_resolved:
        return _dec(fallback)
    main = _dec(plan_resolved.get("population_amount"))
    post = plan_resolved.get("post_pass")
    if main is None or not isinstance(post, dict):
        return main
    extra = _dec(post.get("population_amount"))
    return None if extra is None else main + extra


def uniform_population_amount(target: Any, stats: dict, items: list[dict], *, has_plan: bool) -> Any:
    """统一笔数直抽：voucher_extract 的总体金额只在单段、未截断、样本即写入样本时才对得上（与预检覆盖率同口径）。"""
    if has_plan or needs_post_pass(target) or stats.get("frame_capped") or stats.get("sample_count") != len(items):
        return None
    return stats.get("population_amount")


def table_entry(*, target: Any, method: str, items: list[dict], population_count: int,
                plan_resolved: Optional[dict], amount: Optional[Decimal], seed: Optional[int],
                batch_id: Optional[str], dataset_id: Optional[str]) -> dict[str, Any]:
    sample_amount = sum((_magnitude(it) for it in items), Decimal("0"))
    pr = plan_resolved or {}
    return {
        "itemId": target.item_id, "sheetName": target.sheet_name, "samplingMethod": method,
        "kind": pr.get("kind"), "populationCount": int(population_count or 0),
        "populationAmount": None if amount is None else str(amount), "threshold": pr.get("threshold"),
        "sampleSize": len(items), "sampleAmount": str(sample_amount), "coverageRate": _rate(sample_amount, amount),
        "randomSeed": None if seed is None else str(seed), "batchId": batch_id, "datasetId": dataset_id,
    }


def merge_methodology(stored: Optional[str], entry: dict, account_codes: list[str]) -> dict[str, Any]:
    """把本表条目并进底稿已有的一键抽凭方法学，返回新的方法学（前端 SamplingMethodologySnapshot 同构）。"""
    try:
        previous = json.loads(stored) if stored else None
    except (TypeError, ValueError):
        previous = None
    tables: list[dict] = []
    codes: list[str] = []
    if isinstance(previous, dict) and previous.get("source") == SOURCE:
        tables = [t for t in previous.get("tables") or [] if isinstance(t, dict) and t.get("itemId") != entry["itemId"]]
        codes = [str(c) for c in previous.get("accountCodes") or []]
    tables.append(entry)
    methods = {t.get("samplingMethod") for t in tables}
    amounts = [_dec(t.get("populationAmount")) for t in tables]
    total = None if any(a is None for a in amounts) else sum(amounts, Decimal("0"))
    sample_amount = sum((_dec(t.get("sampleAmount")) or Decimal("0") for t in tables), Decimal("0"))
    single = tables[0] if len(tables) == 1 else None
    return {
        "source": SOURCE,
        "samplingMethod": methods.pop() if len(methods) == 1 else "mixed",
        "samplingInterval": None, "suggestedSampleSize": None, "tolerableMisstatement": None,
        "expectedMisstatement": None, "confidenceLevel": None,
        "sampleSize": sum(int(t.get("sampleSize") or 0) for t in tables),
        "populationCount": sum(int(t.get("populationCount") or 0) for t in tables),
        "populationAmount": None if total is None else str(total),
        "sampleAmount": str(sample_amount), "coverageRate": _rate(sample_amount, total),
        "threshold": single.get("threshold") if single else None,
        "randomSeed": single.get("randomSeed") if single else None,
        "accountCodes": list(dict.fromkeys(codes + [str(c) for c in account_codes])),
        "batchId": entry.get("batchId"), "datasetId": entry.get("datasetId"),
        "tables": tables,
    }


async def next_methodology(db: AsyncSession, wp_id: UUID, wp_code: str, entry: dict,
                           account_codes: list[str]) -> tuple[str, str]:
    """读底稿现有方法学条目，返回 (条目键, 新内容 JSON)；由调用方的 writer 写入。"""
    item_id = methodology_item_id(wp_code)
    stored = (await db.execute(
        sa.text("SELECT remark FROM checklist_responses WHERE wp_id = :wp AND item_id = :item LIMIT 1"),
        {"wp": str(wp_id), "item": item_id},
    )).scalar()
    return item_id, json.dumps(merge_methodology(stored, entry, account_codes), ensure_ascii=False)

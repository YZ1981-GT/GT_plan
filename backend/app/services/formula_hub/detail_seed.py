"""明细表跟随四表（通用件；D2-2 / D3-2 / D4-2 共用，spec formula-hub-data-chain-closure §8.11、d3-d4-formula-hub-linkage §2）。

明细每行有两类字段：四表列（来自四表归集，如期初未审 / 借方 / 贷方，或 12 个月发生额）和人工列。整表替换会抹掉
人工列，所以按行名逐行合并：

* 四表有、明细没有、也没落过种子的行名 ⇒ 新增一行（人工列空）；落过种子又不在明细里 ⇒ 是人删掉的，不补回；
* 明细这一行的四表列 = 本次四表 ⇒ 不动，记进种子记录；
* 明细这一行的四表列 = 上次落库的种子（没人改过）而四表变了 ⇒ 换成本次四表；
* 四表列与上次种子不同（有人手工改过）⇒ 不动，报告点名（手工优先）；首次就与四表不一致且没有种子记录的行同样按手工；
* 明细里有、四表已没有的行名：四表列仍等于上次种子 ⇒ 清 0（行与人工列保留，报告点名）；
* 同名在明细里有多行 ⇒ 不知道该改哪行，不动并点名。

改了四表列的行按 ``spec.recalc`` 重算派生列。种子记录 ``{行名: [四表列…]}``（按分取整）存 ``spec.meta_item``。
"""
from __future__ import annotations

import json
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.services.formula_hub.d2_adjudication import TOLERANCE, parse_num

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SeedSpec:
    detail_item: str
    meta_item: str
    #: 行名字段（customerName / product）
    name_field: str
    #: 四表列的读写方式：``(读出四表列向量, 写回四表列向量)``；向量按分取整
    read_four: Callable[[Mapping[str, Any]], list[float]]
    write_four: Callable[[dict[str, Any], Sequence[float]], None]
    #: 归集条目 → 四表列向量
    entry_four: Callable[[Any], list[float]]
    #: 归集条目 → 行名
    entry_name: Callable[[Any], str]
    #: ``(序号, 行名) → 新行``（人工列空、四表列 0）
    empty_row: Callable[[int, str], dict[str, Any]]
    recalc: Callable[[dict[str, Any]], dict[str, Any]]
    #: 报告用：明细表名、四表口径
    detail_label: str
    source_label: str
    #: 报告里「重新跟随」的操作提示
    refollow_hint: str
    unit: str = "户"


def rounded(values: Sequence[Any]) -> list[float]:
    return [round(parse_num(v), 2) for v in values]


def _same(a: Sequence[float], b: Sequence[float]) -> bool:
    return len(a) == len(b) and all(abs(x - y) < TOLERANCE for x, y in zip(a, b))


def read_meta(raw: Any, width: int) -> dict[str, list[float]]:
    try:
        parsed = json.loads(raw) if isinstance(raw, str) and raw else {}
    except ValueError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    return {str(k): rounded(v) for k, v in parsed.items() if isinstance(v, list) and len(v) == width}


def plan(spec: SeedSpec, rows_raw: Any, entries: Sequence[Any], meta_raw: Any,
         width: int) -> tuple[list[dict[str, Any]] | None, dict[str, list[float]], dict[str, Any]]:
    """``(新明细行或 None（不用改）, 新种子记录, 报告)``；``width`` = 四表列个数。"""
    try:
        parsed = json.loads(rows_raw) if isinstance(rows_raw, str) and rows_raw else []
    except ValueError:
        return None, read_meta(meta_raw, width), {"skipped": f"{spec.detail_label}明细不是合法 JSON，不跟随四表"}
    if not isinstance(parsed, list):
        return None, read_meta(meta_raw, width), {"skipped": f"{spec.detail_label}明细不是行数组，不跟随四表"}
    rows = [dict(r) if isinstance(r, dict) else r for r in parsed]
    meta = read_meta(meta_raw, width)
    by_name: dict[str, list[int]] = {}
    for i, r in enumerate(rows):
        if isinstance(r, dict) and str(r.get(spec.name_field) or "").strip():
            by_name.setdefault(str(r.get(spec.name_field)).strip(), []).append(i)
    report: dict[str, Any] = {"added": [], "updated": [], "cleared": [], "manual": [], "duplicates": [], "deleted": []}
    new_meta: dict[str, list[float]] = {}
    changed = False
    fresh_names = set()
    for e in entries:
        name = str(spec.entry_name(e) or "").strip()
        if not name:
            continue
        fresh_names.add(name)
        fresh = rounded(spec.entry_four(e))
        hits = by_name.get(name, [])
        if not hits and name in meta:
            report["deleted"].append(name)  # 落过种子、现在明细里没有 ⇒ 是人删掉的：不补回
            new_meta[name] = meta[name]
            continue
        if not hits:
            row = spec.empty_row(len(rows) + 1, name)
            spec.write_four(row, fresh)
            rows.append(spec.recalc(row))
            report["added"].append(name)
            new_meta[name], changed = fresh, True
            continue
        if len(hits) > 1:
            report["duplicates"].append(name)
            continue
        row = rows[hits[0]]
        current = rounded(spec.read_four(row))
        if _same(current, fresh):
            new_meta[name] = fresh
        elif name in meta and _same(current, meta[name]):
            spec.write_four(row, fresh)
            spec.recalc(row)
            report["updated"].append(name)
            new_meta[name], changed = fresh, True
        else:
            report["manual"].append(name)
            if name in meta:
                new_meta[name] = meta[name]
    for name, idx in by_name.items():
        if name in fresh_names or name not in meta or len(idx) != 1:
            continue
        row = rows[idx[0]]
        if _same(rounded(spec.read_four(row)), meta[name]) and any(abs(v) >= TOLERANCE for v in meta[name]):
            spec.write_four(row, [0.0] * width)
            spec.recalc(row)
            report["cleared"].append(name)
            changed = True
    return (rows if changed else None), new_meta, report


def report_text(spec: SeedSpec, report: Mapping[str, Any], total: int) -> str:
    """来源说明里的一句话：本次跟随四表的结果。"""
    if report.get("skipped"):
        return str(report["skipped"])
    unit = spec.unit
    parts = [f"按{spec.source_label}归集 {total} {unit}"]
    for key, label in (("added", "新增"), ("updated", "更新"), ("cleared", "四表已无、清 0"),
                       ("manual", "手工改过未跟随"), ("duplicates", "同名多行未跟随"), ("deleted", "已在明细删除、不补回"),
                       ("opening_sign_fixed", "辅助余额期初方向与期末核对后更正符号")):
        names = report.get(key) or []
        if names:
            shown = "、".join(names[:5]) + ("等" if len(names) > 5 else "")
            parts.append(f"{label} {len(names)} {unit}（{shown}）")
    if report.get("manual"):
        parts.append(spec.refollow_hint)
    return "；".join(parts)


def writes_for(spec: SeedSpec, remarks: Mapping[str, Any], entries: Sequence[Any],
               width: int) -> tuple[dict[str, str], dict[str, Any]]:
    """按归集结果算要写的条目 ``{item: remark}`` 与报告。"""
    rows, meta, report = plan(spec, remarks.get(spec.detail_item), entries, remarks.get(spec.meta_item), width)
    writes: dict[str, str] = {}
    if rows is not None:
        writes[spec.detail_item] = json.dumps(rows, ensure_ascii=False)
    if meta != read_meta(remarks.get(spec.meta_item), width):
        writes[spec.meta_item] = json.dumps(meta, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return writes, report


def enabled() -> bool:
    """门控（与 D1 / D2 种子相同）：四表取数主开关 ∧ 明细跟随子开关。"""
    from app.core.config import settings

    return bool(getattr(settings, "D_CYCLE_FOUR_TABLE_EXTRACTION_ENABLED", False)
                and getattr(settings, "D_CYCLE_DETAIL_SEED_ENABLED", False))


#: 明细表「四表没有可归集余额」时给用户的可操作指引（2026-12-21 公式管理 D~N 体检 #6）。
#: 原先只写四表没有可归集的客户余额（no_aux_type），用户看不懂该去哪补数据。
_AUX_REASON_HINTS: dict[str, str] = {
    "no_aux_type": "处理：在账套导入的辅助余额表里给该科目挂上往来单位（客户/供应商）维度后重新导入；"
                   "若已导入，检查该数据集是否为 active 且科目映射已指向此科目。",
    "no_prefixes": "处理：检查报表行配置是否已解析出该循环的科目映射（无兜底码）。",
    "no_active_dataset": "处理：先激活本项目本年度的账套数据集。",
    "no_rows": "处理：四表库该科目暂无辅助余额明细，确认导入口径（明细行是否含往来单位）。",
    "error": "处理：读取四表辅助余额时异常，查看后端日志排查。",
}


def aux_skip_hint(reason: str | None) -> str:
    """把 ``no_aux_type`` 等归集空因翻译成可操作指引（未知 reason 返回空串）。"""
    return _AUX_REASON_HINTS.get(str(reason or ""), "")


async def side_session_call(db, fn):
    """另开一个只读会话执行 ``fn(session)``：共享取数件失败时会 rollback 整个会话（fail-open 设计给端点用），
    不能让它回滚刷新里的写入。没有 bind（测试替身）时直接用 ``db``。"""
    bind = getattr(db, "bind", None)
    if bind is None:
        return await fn(db)
    from sqlalchemy.ext.asyncio import AsyncSession

    async with AsyncSession(bind) as side:
        return await fn(side)


async def seed_from_aux(db, project_id, year: int, remarks: Mapping[str, Any], wp_code: str, spec: SeedSpec,
                        width: int) -> tuple[dict[str, str], dict[str, Any] | None]:
    """D 循环明细跟随四表（D5 / D6 / D7 共用，与 D3 ``seed_detail`` 同款）：``(要写的条目, 报告或 None（没开）)``。

    归集走 ``aggregate_d_cycle_aux``（与「从余额表导入」同一共享件，含期初方向更正）；读失败 / 四表没有可归集的
    辅助余额 ⇒ 不写、报告写明原因。"""
    from app.services.d_cycle_extraction.d_aux_import import aggregate_d_cycle_aux

    if not enabled():
        return {}, None
    label = spec.detail_label.strip()
    try:
        agg = await side_session_call(db, lambda s: aggregate_d_cycle_aux(s, str(project_id), year, wp_code))
    except Exception as exc:  # noqa: BLE001
        logger.warning("%s 跟随四表读取失败: %s", label, exc)
        return {}, {"skipped": f"读取四表辅助余额失败（已记日志），{label} 本次不跟随", "entries": 0}
    if not agg.entries:
        hint = aux_skip_hint(agg.reason)
        msg = f"四表没有可归集的辅助余额（{agg.reason}），{label} 不跟随"
        return {}, {"skipped": f"{msg}。{hint}" if hint else msg, "entries": 0}
    writes, report = writes_for(spec, remarks, agg.entries, width)
    report["entries"] = len(agg.entries)
    report["closing"] = round(sum(float(e.closing) for e in agg.entries), 2)
    report["opening"] = round(sum(float(e.opening) for e in agg.entries), 2)
    report["opening_sign_fixed"] = list(getattr(agg, "opening_sign_fixed", ()) or ())
    return writes, report

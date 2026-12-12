"""调整分录行的明细维度（spec adjustment-detail-dimensions）。

调整分录原先只有科目与金额，审定表「带入调整」只能按摘要 / 科目名猜目标行。分录行带上维度后，带入按维度精确找：

* 五种维度键固定（:data:`DIM_KEYS`），显示名按科目登记（D1 的「类别」叫票据种类、H1 叫资产类别）；
* 登记表 ``backend/data/adjustment_detail_dims.json``：按科目码前缀（最长前缀优先）登记所属底稿、需要哪些维度、选项来源；
* 选项只是候选，允许录入列表外的值。
"""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

#: 维度键（顺序 = 带入时按维度找目标行的优先级）
DIM_KEYS: tuple[str, ...] = ("counterparty", "item", "category", "aging", "classification")
#: 维度键的通用中文名（导入导出列名；科目可在登记表里改显示名）
DIM_LABELS: dict[str, str] = {"counterparty": "往来单位", "item": "项目", "category": "类别",
                              "aging": "账龄段", "classification": "计提方式"}
MAX_VALUE_LEN = 100
REGISTRY_PATH = Path(__file__).resolve().parents[2] / "data" / "adjustment_detail_dims.json"
SOURCE_TYPES = frozenset({"aux", "aging", "fixed", "wp_rows"})


class DetailDimsError(ValueError):
    """维度不合法（未知键 / 值过长 / 不是对象）。"""


def normalize_dims(raw: Any) -> dict[str, str] | None:
    """规范化：只留五种键，值去首尾空白，空值丢弃，全空返回 None；未知键 / 过长 / 非字符串值抛 :class:`DetailDimsError`。"""
    if raw is None or raw == "":
        return None
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as exc:
            raise DetailDimsError("明细维度不是合法 JSON") from exc
    if not isinstance(raw, Mapping):
        raise DetailDimsError("明细维度必须是「维度: 值」的对象")
    out: dict[str, str] = {}
    for key, value in raw.items():
        if key not in DIM_KEYS:
            raise DetailDimsError(f"未知的明细维度「{key}」（只支持：{'、'.join(DIM_LABELS.values())}）")
        if value is None:
            continue
        if not isinstance(value, (str, int, float)) or isinstance(value, bool):
            raise DetailDimsError(f"{DIM_LABELS[key]}的值必须是文字")
        text = str(value).strip()
        if not text:
            continue
        if len(text) > MAX_VALUE_LEN:
            raise DetailDimsError(f"{DIM_LABELS[key]}「{text[:20]}…」超过 {MAX_VALUE_LEN} 字")
        out[key] = text
    return {k: out[k] for k in DIM_KEYS if k in out} or None


def dims_signature(dims: Any) -> str:
    """内容签名用的规范串（键序固定；不合法按空算，签名只用于比较）。"""
    try:
        norm = normalize_dims(dims)
    except DetailDimsError:
        norm = None
    return json.dumps(norm or {}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


# ── 登记表 ──────────────────────────────────────────────────────────────────


@lru_cache(maxsize=1)
def load_registry() -> tuple[dict[str, Any], ...]:
    data = json.loads(REGISTRY_PATH.read_bytes())
    entries = []
    seen: set[str] = set()
    for entry in data.get("entries") or []:
        prefix = str(entry["prefix"])
        if prefix in seen:
            raise ValueError(f"明细维度登记表重复登记科目 {prefix}")
        seen.add(prefix)
        for dim in entry.get("dims") or []:
            if dim["key"] not in DIM_KEYS:
                raise ValueError(f"{prefix}: 未知维度 {dim['key']}")
            for src in dim.get("sources") or []:
                if src.get("type") not in SOURCE_TYPES:
                    raise ValueError(f"{prefix}.{dim['key']}: 未知选项来源 {src.get('type')}")
        entries.append(entry)
    # 最长前缀优先
    return tuple(sorted(entries, key=lambda e: len(str(e["prefix"])), reverse=True))


def _code_forms(code: str) -> list[str]:
    """科目码的两种写法（标准码 ``1231-02`` 与原始码 ``1231.02`` / ``123102``）。"""
    c = str(code or "").strip()
    return list(dict.fromkeys([c, c.replace(".", "-"), c.replace("-", "")]))


def entry_for(account_code: str) -> dict[str, Any] | None:
    """科目码命中的登记项（最长前缀）；没登记返回 None。"""
    forms = _code_forms(account_code)
    for entry in load_registry():
        prefix = str(entry["prefix"])
        if any(f.startswith(prefix) or f.startswith(prefix.replace("-", "")) for f in forms if f):
            return entry
    return None


def dims_for(account_code: str) -> list[dict[str, Any]]:
    entry = entry_for(account_code)
    return list(entry.get("dims") or []) if entry else []


# ── 选项 ────────────────────────────────────────────────────────────────────

_OPTION_LIMIT = 500


async def _aux_options(db: Any, project_id: str, year: int, prefix: str) -> list[str]:
    from app.services.four_table.aux_aggregation import aggregate_aux_by_name_ex

    raw_prefixes = list(dict.fromkeys([prefix.replace("-", "."), prefix.replace("-", ""), prefix]))
    result = await aggregate_aux_by_name_ex(db, project_id, year, raw_prefixes)
    names = sorted(result.entries, key=lambda e: -abs(float(e.closing or 0)))
    return [str(e.aux_name).strip() for e in names if str(e.aux_name or "").strip()][:_OPTION_LIMIT]


async def _aging_options(db: Any, project_id: str, subject: str) -> list[str]:
    from app.services import aging_config_service as acs

    try:
        segs = await acs.get_effective_segments(project_id, subject, db)
    except Exception:  # noqa: BLE001 — 读不到按默认段
        segs = acs.PRESET_SEGMENTS[acs.DEFAULT_SUBJECT_PRESETS.get(subject, "FIVE_YEAR")]
    return [str(s.label) for s in segs]


async def _wp_row_options(db: Any, project_id: str, wp_code: str, item_id: str, field: str) -> list[str]:
    import sqlalchemy as sa

    rows = (await db.execute(sa.text(
        "SELECT cr.remark FROM checklist_responses cr JOIN working_paper wp ON wp.id = cr.wp_id "
        "JOIN wp_index wi ON wi.id = wp.wp_index_id "
        "WHERE wp.project_id = :p AND wp.is_deleted = false AND wi.wp_code = :c AND cr.item_id = :i"
    ), {"p": str(project_id), "c": wp_code, "i": item_id})).scalars().all()
    out: list[str] = []
    for raw in rows:
        try:
            data = json.loads(raw) if raw else []
        except (TypeError, ValueError):
            continue
        for row in data if isinstance(data, list) else []:
            value = str((row or {}).get(field) or "").strip() if isinstance(row, dict) else ""
            # 小计 / 合计行（「客户类型组合小计」「按单项计提小计」）不是可选的明细
            if value and not value.endswith(("合计", "小计")) and value not in out:
                out.append(value)
    return out[:_OPTION_LIMIT]


async def options(db: Any, project_id: str, year: int, account_code: str) -> dict[str, Any]:
    """``{wp_code, label, dims: [{key, label, options, sources}]}``；某个来源取数失败只记 ``warnings``，其余照常。"""
    entry = entry_for(account_code)
    if entry is None:
        return {"account_code": account_code, "wp_code": None, "label": None, "dims": [], "warnings": []}
    warnings: list[str] = []
    dims_out = []
    for dim in entry.get("dims") or []:
        values: list[str] = []
        for src in dim.get("sources") or []:
            try:
                if src["type"] == "fixed":
                    got = [str(v) for v in src.get("options") or []]
                elif src["type"] == "aging":
                    got = await _aging_options(db, project_id, str(src.get("subject") or entry["wp_code"]))
                elif src["type"] == "aux":
                    async with db.begin_nested():  # PG 上一条失败不让整个会话 aborted
                        got = await _aux_options(db, project_id, year, str(entry["prefix"]))
                else:
                    async with db.begin_nested():
                        got = await _wp_row_options(db, project_id, entry["wp_code"], src["item_id"], src["field"])
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"{dim.get('label') or DIM_LABELS[dim['key']]}选项读取失败：{exc}")
                got = []
            values.extend(v for v in got if v not in values)
        dims_out.append({"key": dim["key"], "label": dim.get("label") or DIM_LABELS[dim["key"]],
                         "options": values[:_OPTION_LIMIT], "sources": [s["type"] for s in dim.get("sources") or []]})
    return {"account_code": account_code, "wp_code": entry["wp_code"], "label": entry.get("label"),
            "dims": dims_out, "warnings": warnings}


def aging_key(label: str, segments: Sequence[Sequence[Any]]) -> str | None:
    """账龄段名 → 段键（``segments`` = ``[(key, label, ...)]``）；名称写法差异（「1年以内（含1年）」）按包含关系兜底。"""
    text = str(label or "").strip().replace(" ", "")
    if not text:
        return None
    for seg in segments:
        if str(seg[1]).replace(" ", "") == text or str(seg[0]) == text:
            return str(seg[0])
    hits = [str(seg[0]) for seg in segments if str(seg[1]).replace(" ", "") in text or text in str(seg[1]).replace(" ", "")]
    return hits[0] if len(hits) == 1 else None

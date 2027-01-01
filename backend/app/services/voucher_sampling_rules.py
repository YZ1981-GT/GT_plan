"""一键抽凭按科目规则抽：默认值读取与规则解析（spec voucher-sampling-subject-rules ADR-1）。

默认值在 `data/voucher_sampling_rules.json`，按文件修改时间重读，读入即校验，坏文件直接报错不静默回退。
每张表的结构性规则（测试类型、方向、子科目、截止参数）在 `voucher_sampling_batch_targets.BatchTarget`。
"""

from __future__ import annotations

import copy
import json
import threading
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

RULES_PATH = Path(__file__).resolve().parents[2] / "data" / "voucher_sampling_rules.json"

# full 是运行时改判（总体 ≤ 全查门槛），目录里不写
DECLARED_KINDS = ("detail", "large", "cutoff", "post", "walkthrough", "anchored")
KINDS = DECLARED_KINDS + ("full",)
KIND_LABELS = {
    "detail": "细节测试",
    "large": "大额检查",
    "cutoff": "截止测试",
    "post": "期后测试",
    "walkthrough": "穿行测试",
    "anchored": "按已有行",
    "full": "小总体全查",
}
METHODS = ("random", "mus")
RISKS = ("low", "medium", "high")
CUTOFF_FORMATS = ("cycle", "k8", "window", "panel")
CUTOFF_SIDES = ("pre", "post", "both")
SIDES = ("", "debit", "credit")

_lock = threading.Lock()
_cache: tuple[int, dict[str, Any]] | None = None


class RulesError(ValueError):
    """默认值文件不合法。"""


def _num(value: Any, name: str, lo: float, hi: float, *, integer: bool = False, lo_open: bool = False) -> Any:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise RulesError(f"{name} 必须是数字")
    if integer and not isinstance(value, int):
        raise RulesError(f"{name} 必须是整数")
    if (value <= lo if lo_open else value < lo) or value > hi:
        raise RulesError(f"{name} 超出范围（{lo}~{hi}）：{value}")
    return value


def validate_rules(payload: Any) -> dict[str, Any]:
    """校验默认值文件；不合法抛 RulesError。返回原对象（已确认结构）。"""
    if not isinstance(payload, dict):
        raise RulesError("默认值文件不是对象")
    version = payload.get("version")
    if not isinstance(version, str) or not version.strip():
        raise RulesError("缺少 version")
    d = payload.get("defaults")
    if not isinstance(d, dict):
        raise RulesError("缺少 defaults")
    if d.get("method") not in METHODS:
        raise RulesError(f"defaults.method 只能是 {METHODS}")
    if d.get("risk") not in RISKS:
        raise RulesError(f"defaults.risk 只能是 {RISKS}")
    _num(d.get("key_ratio"), "defaults.key_ratio", 0, 1, lo_open=True)
    _num(d.get("key_cap"), "defaults.key_cap", 0, 100, integer=True)
    _num(d.get("key_top_n"), "defaults.key_top_n", 0, 100, integer=True)
    _num(d.get("full_check_max"), "defaults.full_check_max", 0, 200, integer=True)
    _num(d.get("walkthrough_size"), "defaults.walkthrough_size", 0, 200, integer=True)
    cutoff = d.get("cutoff")
    if not isinstance(cutoff, dict):
        raise RulesError("缺少 defaults.cutoff")
    _num(cutoff.get("days_before"), "defaults.cutoff.days_before", 1, 60, integer=True)
    _num(cutoff.get("days_after"), "defaults.cutoff.days_after", 1, 60, integer=True)
    if not isinstance(cutoff.get("exclude_closing"), bool):
        raise RulesError("defaults.cutoff.exclude_closing 必须是 true / false")
    _num(cutoff.get("amount_min"), "defaults.cutoff.amount_min", 0, float("inf"))
    table = d.get("size_table")
    if not isinstance(table, list) or not table:
        raise RulesError("defaults.size_table 不能为空")
    previous = d.get("full_check_max")
    for index, row in enumerate(table):
        name = f"defaults.size_table[{index}]"
        if not isinstance(row, dict):
            raise RulesError(f"{name} 不是对象")
        last = index == len(table) - 1
        bound = row.get("max_rows")
        if last:
            if bound is not None:
                raise RulesError(f"{name}.max_rows 最后一档必须为 null（不设上限）")
        else:
            _num(bound, f"{name}.max_rows", 1, 10**9, integer=True)
            if bound <= previous:
                raise RulesError(f"{name}.max_rows 必须大于上一档（{previous}）")
            previous = bound
        sizes = [_num(row.get(risk), f"{name}.{risk}", 0, 200, integer=True) for risk in RISKS]
        if sizes != sorted(sizes):
            raise RulesError(f"{name} 笔数须低 ≤ 中 ≤ 高")
    return payload


def load_rules(path: Path | None = None) -> dict[str, Any]:
    """读默认值文件；文件改过就重读。返回副本，调用方改动不影响缓存。"""
    global _cache
    target = path or RULES_PATH
    if path is not None:
        return copy.deepcopy(validate_rules(json.loads(target.read_text(encoding="utf-8"))))
    mtime = target.stat().st_mtime_ns
    with _lock:
        if _cache is None or _cache[0] != mtime:
            _cache = (mtime, validate_rules(json.loads(target.read_text(encoding="utf-8"))))
        return copy.deepcopy(_cache[1])


def rule_version() -> str:
    return str(load_rules()["version"])


def _bucket(rest_rows: int, table: list[dict[str, Any]]) -> dict[str, Any]:
    for row in table:
        if row["max_rows"] is None or rest_rows <= row["max_rows"]:
            return row
    return table[-1]


def size_from_table(
    rest_rows: int, risk: str, *, scale: Any = "1", rules: dict[str, Any] | None = None,
) -> int:
    """剩余总体笔数分档 × 风险等级查默认笔数，再乘整体系数（四舍五入）。

    不按总体截断：总体不足时由调用方以总体为限并说明（R3.1）。剩余总体为 0 返回 0。
    """
    if risk not in RISKS:
        raise ValueError(f"风险等级只能是 {RISKS}：{risk}")
    if rest_rows <= 0:
        return 0
    data = rules or load_rules()
    base = _bucket(rest_rows, data["defaults"]["size_table"])[risk]
    factor = Decimal(str(scale))
    if factor <= 0:
        raise ValueError(f"系数必须大于 0：{scale}")
    return int((Decimal(base) * factor).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def declared_kind(target: Any) -> str:
    """目录里写的测试类型；没写时期后表推为 post，其余推为 detail。"""
    kind = getattr(target, "kind", "") or ""
    if kind:
        return kind
    return "post" if getattr(target, "period", "") == "post" else "detail"


def resolve_kind(target: Any, population_rows: int | None = None, *, rules: dict[str, Any] | None = None) -> str:
    """本次抽取用的测试类型。总体 1~全查门槛笔时改判 full；穿行测试按用户笔数，不改判。"""
    kind = declared_kind(target)
    if population_rows is None or population_rows <= 0 or kind == "walkthrough":
        return kind
    limit = (rules or load_rules())["defaults"]["full_check_max"]
    return "full" if population_rows <= limit else kind


def cutoff_side_fixed(target: Any) -> bool:
    """L8-5 期前 / 期后两张表各取一侧，不随用户选的取侧改（ADR-8）。"""
    return declared_kind(target) == "cutoff" and getattr(target, "period", "") in ("current", "post")


def criteria_format_of(target: Any) -> str:
    return getattr(target, "criteria_format", "") or "window"


def target_problems(target: Any) -> list[str]:
    """一张表的结构性规则自检，守卫与启动检查共用。空列表 = 没问题。"""
    problems: list[str] = []
    kind = getattr(target, "kind", "") or ""
    if kind and kind not in DECLARED_KINDS:
        problems.append(f"kind 只能是 {DECLARED_KINDS}：{kind}")
    if getattr(target, "side", "") not in SIDES:
        problems.append(f"side 只能是 debit / credit / 空：{target.side}")
    subs = getattr(target, "sub_accounts", ())
    if not isinstance(subs, tuple) or any(not isinstance(c, str) or not c.strip() for c in subs):
        problems.append("sub_accounts 必须是非空编码组成的元组")
    banned = getattr(target, "exclude_accounts", ())
    if not isinstance(banned, tuple) or any(not isinstance(c, str) or not c.strip() for c in banned):
        problems.append("exclude_accounts 必须是非空编码组成的元组")
    cutoff_fields = (target.criteria_key, target.criteria_format, target.cutoff_date_key, target.cutoff_side)
    if declared_kind(target) == "cutoff":
        if not target.criteria_key:
            problems.append("截止表缺 criteria_key")
        if criteria_format_of(target) not in CUTOFF_FORMATS:
            problems.append(f"criteria_format 只能是 {CUTOFF_FORMATS}：{target.criteria_format}")
        if target.cutoff_side not in CUTOFF_SIDES:
            problems.append(f"截止表 cutoff_side 只能是 {CUTOFF_SIDES}：{target.cutoff_side}")
        if cutoff_side_fixed(target) and target.cutoff_side != ("post" if target.period == "post" else "pre"):
            problems.append("期前 / 期后固定的截止表 cutoff_side 与 period 不一致")
    elif any(cutoff_fields):
        problems.append("不是截止表却写了截止参数字段")
    return problems

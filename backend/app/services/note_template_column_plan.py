"""附注模板模式：库内表列与模板样例表列按含义对位（spec ``note-word-template-fidelity`` R3 / R4.2）。

克隆路径原先只比列数、按位置写值：列数相同而顺序不同（递延所得税「递延所得税资产/负债」与「可抵扣/应纳税暂时性
差异」两列互换）时金额落在错误的列下；列数不同（应交税费库里 5 列、模板 2 个期间列）时整张表回退成程序生成的表头。

本模块把模板表头（``note_word_table.parse_word_table`` 的逐列路径）与库内表头（标题行库 ``column_keys``）都换成
列语义键（期间、计量、类型）后对位，给 ``render_cloned_table`` 一个取列顺序。库内表结构不改（用户 2027-01-01 定：
保留平台现有表结构）；对不上、或库内有数的列在模板里没有位置时，调用方按平台表结构导出。本模块不访问数据库。
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any

__all__ = ["ColumnPlan", "kind_index", "plan_columns", "split_compound_header_paths"]

IDENTITY = "identity"  # 按位置（现状）
PERMUTATION = "permutation"  # 列数相同、含义一一对上、顺序不同：按含义重排
PROJECTED = "projected"  # 列数不同、库内有数的列都对上：套模板表头，模板独有列留空
LOSSY = "lossy"  # 列数不同、库内有数的列在模板里没有位置
UNKNOWN = "unknown"  # 表头解析不了或一列都对不上
_USABLE = frozenset({IDENTITY, PERMUTATION, PROJECTED})


@dataclass(frozen=True)
class ColumnPlan:
    mode: str
    #: 模板第 j 列（0 = 标签列）取库内有效列（``_valid_indices`` 同序，0 = 标签列）的第几列；None = 留空
    order: tuple[int | None, ...] = ()
    #: 库内无数、模板没有位置、不导出的列
    dropped: tuple[str, ...] = ()
    #: 库内有数、模板没有位置的列（``lossy``）
    lost: tuple[str, ...] = ()
    #: 模板的金额 / 比例列在库内没有对应列（``lossy``：留空会被读成没有数，按平台表结构导出）
    missing: tuple[str, ...] = ()
    count_mismatch: bool = False

    @property
    def usable(self) -> bool:
        return self.mode in _USABLE


def kind_index(header_index: int, n_kinds: int, n_headers: int) -> int | None:
    """列语义数组的下标。

    度量目录与表头等长，第 0 项是标签列；既有调用按数据列传（比表头少 1）。
    对不上就返回 None，调用方按金额列处理。
    """
    if n_kinds <= 0 or header_index <= 0:
        return None
    idx = header_index if n_kinds == n_headers else header_index - 1
    return idx if 0 <= idx < n_kinds else None


def _template_keys(sample) -> list[Any] | None:
    """样例表逐列语义键；逻辑列数与网格列数不同（Word 手工拆格）时返回 None，保持按位置写。"""
    from app.services.note_table_header_library import path_keys
    from app.services.note_template_table_look import sample_leaf_columns
    from app.services.note_word_table import parse_word_table

    wt = parse_word_table(sample, "")
    if not wt.header_rows or wt.columns != sample_leaf_columns(sample):
        return None
    return path_keys(wt.header_paths)


def _match(t, d, balance: set[tuple[str, ...]]) -> str | None:
    """模板列键 ``t`` 与库内列键 ``d``：``exact`` / ``balance``（模板不带计量、库内是余额计量 + 同一计量）/ None。"""
    if t is None or d is None or t.kind != d.kind:
        return None
    if t.period and d.period and t.period != d.period:
        return None
    if t.measure == d.measure:
        return "exact"
    if len(d.measure) == len(t.measure) + 1 and (d.measure[0],) in balance and d.measure[1:] == t.measure:
        return "balance"
    return None


def _shown_columns(table: dict, valid: list[int]) -> set[int]:
    """库内有效列里，任一行显示值不为空的列（有效列序号，0 = 标签列不计）；0 与空显示为空白。"""
    from app.services.note_template_table_look import _row_values
    from app.services.note_word_exporter import _is_amount, fmt_amount_gt

    out: set[int] = set()
    for row in table.get("rows") or []:
        if not isinstance(row, dict):
            continue
        for k, v in enumerate(_row_values(row, valid)):
            if v is None or v == "":
                continue
            text = fmt_amount_gt(v) if _is_amount(v) or v == 0 else str(v)
            if str(text).strip() not in ("", "-", "—", "－"):
                out.add(k + 1)
    return out


def plan_columns(sample, table: dict) -> ColumnPlan:
    """模板样例表各列取库内表的哪一列。

    单列匹配：类型相同；期间相同或任一侧没有期间；计量相同，或模板不带计量而库内是「账面余额 / 公允价值」这类余额计量
    （预付款项「期末数 / 金额」↔「期末数 / 账面余额-金额」）。精确匹配优先，唯一才算；一个库内列被两个模板列选中则都不算。
    列数相同只在一一对上且顺序不同时重排，否则按位置（现状）；列数不同时库内有数的列都对上才套模板表头。
    """
    import app.services.note_template_table_look as look
    from app.services.note_table_header_library import column_keys, load_vocabulary

    valid = look._valid_indices(table) if isinstance(table, dict) else []
    grid = look.sample_leaf_columns(sample) if sample is not None else 0
    if not valid or not grid:
        return ColumnPlan(UNKNOWN, count_mismatch=bool(valid) and grid != len(valid))
    mismatch = grid != len(valid)
    identity = tuple(range(len(valid)))
    try:
        tkeys = _template_keys(sample)
        all_keys = column_keys(table)
        dkeys = [all_keys[i] if i < len(all_keys) else None for i in valid]
    except Exception:  # noqa: BLE001 — 表头解析失败：保持现状
        tkeys = None
    if tkeys is None or len(tkeys) != grid:
        return ColumnPlan(UNKNOWN, count_mismatch=True) if mismatch else ColumnPlan(IDENTITY, identity)
    balance = set(load_vocabulary().balance_measures)
    choice: dict[int, int] = {}
    for j in range(1, grid):
        graded = [(i, _match(tkeys[j], dkeys[i], balance)) for i in range(1, len(valid))]
        cands = [i for i, g in graded if g == "exact"] or [i for i, g in graded if g == "balance"]
        if len(cands) == 1:
            choice[j] = cands[0]
    used_twice = {i for i, n in Counter(choice.values()).items() if n > 1}
    choice = {j: i for j, i in choice.items() if i not in used_twice}
    # 库内一个期间只有一列合计数（「期末数」），模板把该期间拆成金额 + 比例：合计数写入金额列，比例留空。
    # 只在这种合计数上放行；库内已有「金额」却没有「比例」时仍按平台表结构（留空会被读成没有数）。
    paired_periods: set[str] = set()
    if mismatch and tkeys is not None:
        paired_periods = _pair_period_totals(tkeys, dkeys, choice)
    if not mismatch:
        if len(choice) == grid - 1 and any(choice[j] != j for j in choice):
            return ColumnPlan(PERMUTATION, (0, *(choice[j] for j in range(1, grid))))
        return ColumnPlan(IDENTITY, identity)
    headers = table.get("headers") or []

    def _label(i: int) -> str:
        key = dkeys[i]
        return key.label if key is not None and key.path else str(headers[valid[i]] if valid[i] < len(headers) else "")

    used = set(choice.values())
    shown = _shown_columns(table, valid)
    lost = tuple(_label(i) for i in range(1, len(valid)) if i not in used and i in shown)
    # 模板独有列只有说明类（「是否为政府补助」「计提理由」）可以留空
    missing = tuple(
        tkeys[j].label for j in range(1, grid)
        if j not in choice and tkeys[j].kind != "text"
        and not (tkeys[j].period in paired_periods and tkeys[j].kind in ("amount", "ratio"))
    )
    if lost or missing or not used:
        return ColumnPlan(LOSSY if lost or missing else UNKNOWN, lost=lost, missing=missing, count_mismatch=True)
    dropped = tuple(_label(i) for i in range(1, len(valid)) if i not in used)
    return ColumnPlan(PROJECTED, (0, *(choice.get(j) for j in range(1, grid))), dropped=dropped, count_mismatch=True)


def _primary_amount(key: Any) -> bool:
    """模板里承接期间合计数的那一列：金额，或账面余额；坏账准备 / 减值准备不是。"""
    if key is None or key.kind != "amount" or not key.period:
        return False
    if not key.measure:
        return True
    text = "/".join(key.measure)
    if any(word in text for word in ("坏账", "减值", "准备")):
        return False
    return text in {"账面余额", "金额", "余额"} or text.endswith("账面余额")


def _pair_period_totals(tkeys: list[Any], dkeys: list[Any], choice: dict[int, int]) -> set[str]:
    """库内「期末数」这种没有计量词的合计数，写入模板同期间的金额 / 账面余额列。

    对上之后，同期间没单独给数的比例、坏账准备列留空，不再把整张表退回平台表结构。
    """
    used = set(choice.values())
    periods: set[str] = set()
    open_d = [
        i for i in range(1, len(dkeys))
        if i not in used and dkeys[i] is not None and dkeys[i].kind == "amount"
        and not dkeys[i].measure and dkeys[i].period
    ]
    for period in {dkeys[i].period for i in open_d}:
        sources = [i for i in open_d if dkeys[i].period == period]
        targets = [
            j for j in range(1, len(tkeys))
            if j not in choice and _primary_amount(tkeys[j]) and tkeys[j].period == period
        ]
        if len(sources) == 1 and len(targets) == 1:
            choice[targets[0]] = sources[0]
            periods.add(period)
    for column, source in choice.items():
        template = tkeys[column]
        data = dkeys[source] if source < len(dkeys) else None
        if template.period and _primary_amount(template) and data is not None and not data.measure:
            periods.add(template.period)
    return periods


def split_compound_header_paths(table: dict) -> dict | None:
    """按平台表结构导出时，把压缩成「中级-叶」的三级表头（「账面余额-金额」）拆开画三级（R4.2）。

    拆层口径同标题行库 ``_level_parts``（带数字 / 公式的不拆）。有拆分才返回带 ``_header_paths`` 的浅拷贝，否则 None；
    ``_render_table`` 对 ``_header_paths`` 走既有 N 级表头画法。
    """
    from app.services.note_period_layout import header_paths
    from app.services.note_table_header_library import _level_parts

    try:
        paths = header_paths(table)
    except Exception:  # noqa: BLE001 — 表头结构坏了：按原表
        return None
    out: list[list[str]] = []
    changed = False
    for c, path in enumerate(paths):
        parts = _level_parts(path[-1]) if c and path else []
        if len(parts) > 1:
            changed = True
            out.append([*path[:-1], *parts])
        else:
            out.append(list(path))
    return {**table, "_header_paths": out} if changed else None

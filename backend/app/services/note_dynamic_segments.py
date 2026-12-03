"""受限资产类共享表按实际内容出段 / 出行（spec disclosure-dynamic-rows-from-workpaper R12）。

八、93 / 五、82 这类「按科目分段、每段归属一个循环」的共享表，原先首次同步就把模板里**所有段**的骨架行铺出来，
没有受限情形的段也留一行空标签（货币资金 / 应收票据 / …）。改为：

* 基线只带不属于任何段的行（「其他」兜底行、合计、「……」可扩行），不再预置各段骨架；
* 某个 owner 推送有行 ⇒ 按模板顺序把它的段插到已有各段之间；
* owner 推送为空 ⇒ 该段从附注里去掉（原先是恢复模板骨架）；
* 同步后整表按实际内容修剪全空行（共享表原先在修剪豁免里）。

只对名单内的表生效，其余共享表（外币货币性项目、现金流补充资料等）保持原行为。
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.services.note_shared_table_segments import SEG_KEY, stamp_baseline_rows

#: 按实际内容出段的共享表（表名前缀；覆盖「（续：上年年末）」等变体）
DYNAMIC_SEGMENT_TABLE_PREFIXES: tuple[str, ...] = (
    "所有权和使用权受到限制的资产",  # 国企 八、93
    "所有权或使用权受到限制的资产",  # 上市 五、82
)


def is_dynamic_segment_table(table_name: str | None) -> bool:
    name = str(table_name or "").strip()
    return bool(name) and name.startswith(DYNAMIC_SEGMENT_TABLE_PREFIXES)


def dynamic_baseline(tpl: Sequence[Any]) -> list[dict]:
    """模板骨架里不属于任何段的行（兜底行 / 合计 / 可扩行）；各段骨架不预置。"""
    return [r for r in stamp_baseline_rows(tpl) if not str(r.get(SEG_KEY) or "").strip()]


def _segment_order(tpl: Sequence[Any]) -> list[str]:
    seen: list[str] = []
    for row in tpl:
        code = str(row.get("report_row_code") or "").strip() if isinstance(row, Mapping) else ""
        if code and code not in seen:
            seen.append(code)
    return seen


def _seg_of(row: Any) -> str:
    return str(row.get(SEG_KEY) or "").strip() if isinstance(row, Mapping) else ""


_TAIL_ROW_TYPES = frozenset({"unowned", "total", "subtotal", "expandable", "header_label", "dynamic_anchor", "dynamic_marker_end"})


def has_unstamped_segment_rows(rows: Sequence[Any]) -> bool:
    """有没有「没戳、又不是兜底 / 合计 / 可扩行」的行 ⇒ 历史数据（逐段骨架没落 ``_seg``），按旧口径处理。"""
    for row in rows:
        if not isinstance(row, Mapping) or _seg_of(row):
            continue
        if str(row.get("row_type") or "data") in _TAIL_ROW_TYPES or row.get("is_total"):
            continue
        return True
    return False


def insert_index(baseline: Sequence[Any], tpl: Sequence[Any], owner: str) -> int | None:
    """owner 的段不在基线里时的插入位置（按模板里各段的先后）。

    紧跟在模板顺序上排在它前面的最后一个已存在段之后；没有前序段就放在后序第一个已存在段之前；
    一个段都没有就放在整表最前（基线里剩下的都是不属于任何段的尾部行）。
    基线里有行但没有任何 ``_seg`` 戳（历史数据）⇒ 返回 ``None``，由调用方按旧的模板下标口径处理。
    """
    rows = list(baseline)
    if has_unstamped_segment_rows(rows):
        return None
    order = _segment_order(tpl)
    if owner not in order:
        return None
    pos = order.index(owner)
    earlier, later = set(order[:pos]), set(order[pos + 1:])
    last_earlier = -1
    first_later: int | None = None
    for i, row in enumerate(rows):
        seg = _seg_of(row)
        if seg in earlier:
            last_earlier = i
        elif seg in later and first_later is None:
            first_later = i
    if last_earlier >= 0:
        return last_earlier + 1
    if first_later is not None:
        return first_later
    return 0

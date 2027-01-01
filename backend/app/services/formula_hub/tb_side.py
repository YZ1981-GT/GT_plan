"""勾稽右值「试算表数」取值（F/G 系 tb_diff 共用，spec formula-management-p0-followup-closure R2）。

门禁要回答「审定合计是否等于当前试算表」：取得到实时试算表（``tb_rows`` 解析出该科目）时一律按实时值核对，
页面保存值或推送快照与实时值相差超过 0.005 时在说明里写出两个数，不静默；取不到实时值（推送时
``entry_checks`` 传 ``tb_rows=None``、试算表缺该科目）按原回退顺序取保存值。
"""
from __future__ import annotations

from collections.abc import Sequence

#: 保存值与实时值的差异提示阈值（与 tb_diff 判定容差同级）
_TB_TOL = 0.005


def resolve_tb_side(stored: Sequence[tuple[str, float | None]], live: float | None, live_label: str,
                    *, pushed_item: str) -> tuple[float | None, str, str]:
    """返回 ``(取用值, 来源标签, 说明附注)``。

    ``stored`` 按原回退顺序列出 ``(条目, 值)``；``pushed_item`` 是公式推送写入的快照条目（统一刷新会改写），
    其余条目是页面保存的值（统一刷新不改，须在页面更新）。
    """
    if live is None:
        for item, value in stored:
            if value is not None:
                return value, item, ""
        return None, stored[-1][0] if stored else live_label, ""
    notes = []
    for item, value in stored:
        if value is None or abs(value - live) <= _TB_TOL:
            continue
        if item == pushed_item:
            notes.append(f"推送写入的试算表数（{item}）{value:,.2f} 与当前试算表 {live:,.2f} 不一致，请统一刷新")
        else:
            notes.append(f"页面保存的试算表数（{item}）{value:,.2f} 与当前试算表 {live:,.2f} 不一致，请在页面更新")
    note = f"；已按当前试算表核对，{'；'.join(notes)}" if notes else ""
    return live, live_label, note

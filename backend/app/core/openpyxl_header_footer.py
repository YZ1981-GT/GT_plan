"""让 openpyxl 保留没有分段符的页眉页脚。

openpyxl 3.1 的 ``_split_string`` 只接受 ``&L``、``&C``、``&R`` 按这个顺序出现的字符串。
对不上就 ``UserWarning``，并返回三段空串，读出来的页脚是空的，整册再保存会把原文丢掉。
致同模板里的页码是 ``Page &P``、``第 &P 页，共 &N 页``，没有分段符。Excel 把这种整段放在页脚中间。

只改匹配失败的分支。能按原正则切开的字符串仍交给 openpyxl，避免改动已有页眉的拆分结果。
"""

from __future__ import annotations

import re

# 与 openpyxl 3.1.5 worksheet/header_footer.py 里的 ITEM_REGEX 相同，只用来判断会不会告警。
_ITEM_REGEX = re.compile(
    """
    (&L(?P<left>.+?))?
    (&C(?P<center>.+?))?
    (&R(?P<right>.+?))?
    $""",
    re.VERBOSE | re.DOTALL,
)

_installed = False


def install_openpyxl_header_footer() -> None:
    """进程内替换一次。重复调用无效果。"""
    global _installed
    if _installed:
        return

    from openpyxl.worksheet import header_footer as header_footer

    original = header_footer._split_string

    def _split_string(text: str):
        if _ITEM_REGEX.match(text) is None:
            # 没有分段符（或顺序不是 L→C→R）时，整段视为居中，不再告警、不再丢字。
            return {"left": None, "center": text, "right": None}
        return original(text)

    header_footer._split_string = _split_string
    _installed = True

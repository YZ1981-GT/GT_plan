# -*- coding: utf-8 -*-
"""附注模板的无括号编制指引判据（生成分流与交付过滤共用）。

只收已由国企模板真源坐实的窄形态；不能把所有 ``注：`` / ``企业应`` 都当指引，
例如「注：期末余额中无持本公司 5% 以上表决权股份的股东单位欠款」是可出具正文。
"""
from __future__ import annotations

import re

_PLAIN_GUIDANCE_RE = re.compile(
    r"^(?:"
    r"注\s*[:：]\s*(?:"
    r"企业应(?:当)?(?:详细)?(?:说明|披露)"
    r"|包括重要的[^。]{0,80}?应(?:当)?披露"
    r"|\d{1,2}[.、．]\s*应(?:当)?披露"
    r"|关联交易约定以净额结算的[，,](?:应收|应付)关联方款项可以抵销后金额填列"
    r")"
    r"|\d{1,2}[.、．]\s*终止经营的项目或资产应逐一在报告中披露"
    r")"
)


def is_plain_guidance_paragraph(text: str | None) -> bool:
    """是否为不带外层括号、但语义明确是给编制人的模板要求。"""
    return bool(_PLAIN_GUIDANCE_RE.match((text or "").strip()))

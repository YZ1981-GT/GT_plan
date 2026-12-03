"""底稿导入 / 导出的行数口径（单一来源）。

底稿 Excel 导入、明细取数、导出原先各自写死 ``_ROW_LIMIT = 500``（约 40 个模块），超出的行静默丢弃或只给一条告警
——往来单位、借款合同、凭证明细一多就少数据，明细合计与科目余额对不上。审计底稿要求明细覆盖全部行，因此不再按行数
截断（用户 2026-12-03 明确：「这一定要放开」）。

上传体积仍由全局请求体上限（``middleware/body_limit``、``settings.MAX_UPLOAD_SIZE_MB``）兜住，行数不再单独设限。
各模块保留原常量名、改为引用本常量，原有「超限截断 / 告警」分支因此不再触发；新代码不要再写行数上限。
守卫：``tests/test_import_row_limit_unbounded.py``。
"""
from __future__ import annotations

import sys
from typing import Final

#: 不截断（``sys.maxsize``：比较、切片、``range``、SQL ``LIMIT`` 都可直接使用）
IMPORT_ROW_LIMIT: Final[int] = sys.maxsize

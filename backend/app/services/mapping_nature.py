"""科目性质判定伴生模块（从 mapping_service 抽出，降主文件行数）。

同号不同义防护：客户账套与平台标准科目表各自编号，一级码相同不代表同一科目。
和平物流 2025 实测：客户 4001 实收资本（equity/credit）被 exact_code 命中标准
4001 生产成本（expense/debit），2.15 亿灌进生产成本；同类还有 4101。
"""
from __future__ import annotations

from app.models.audit_platform_models import AccountChart

#: 科目性质互斥组：资产/成本/费用 与 负债/权益/收入 是对立的会计等式两侧。
_NATURE_GROUPS: tuple[frozenset[str], ...] = (
    frozenset({"asset", "expense"}),
    frozenset({"liability", "equity", "revenue"}),
)


def same_account_nature(client: AccountChart, std: AccountChart) -> bool:
    """客户科目与标准科目是否「同性质」——一级码精确匹配的前置条件。

    判据：两侧 category 分属互斥组、或 direction 都已知且相反 ⇒ 不同性质。
    category 缺失（None）不判——只挡明确冲突，不误伤老数据里没填类别的科目。
    """
    c_cat, s_cat = client.category, std.category
    if c_cat and s_cat and c_cat != s_cat:
        for group in _NATURE_GROUPS:
            if c_cat in group and s_cat not in group:
                return False
    c_dir, s_dir = client.direction, std.direction
    if c_dir and s_dir and c_dir != s_dir:
        return False
    return True


__all__ = ["same_account_nature"]
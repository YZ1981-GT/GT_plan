"""科目借贷方向判定 — 单一权威源（ledger-sign-convention-unify 需求 2、3）。

入库层 converter、trial_balance 生成层、迁移脚本三处共用本模块，杜绝各处各判一套。

判定优先级（需求 3.5）：
1. 备抵/反向科目特例（名称正则）——编码大类与正常方向相反，只能靠名称识别：
   - 资产备抵（累计折旧/摊销、坏账/减值/跌价准备、折耗）→ credit
   - 权益备抵（库存股）→ debit
2. 科目类别（复用 account_chart_service._infer_category，名称关键词优先 + 编码兜底）：
   - asset / expense → debit
   - liability / equity / revenue → credit
3. 名称为空 → 仅编码兜底，标低置信度。

direction ∈ {"debit", "credit"}；source 对齐 DirectionSource 枚举。
纯函数，不访问 DB。
"""

from __future__ import annotations

import re

from app.models.audit_platform_models import AccountCategory
from app.services.account_chart_service import _infer_category

# ---------------------------------------------------------------------------
# 备抵/反向科目正则（与前端 TrialBalance.vue getDirection 对齐）
# ---------------------------------------------------------------------------

# 资产备抵：挂资产类编码（1xxx）但正常余额在贷方
_CONTRA_CREDIT_PATTERN = re.compile(
    r"累计折旧|累计摊销|坏账准备|减值准备|跌价准备|折耗|减值损失准备|未实现融资收益"
)

# 权益备抵：挂权益类编码但正常余额在借方（库存股）
_CONTRA_DEBIT_PATTERN = re.compile(r"库存股")

# 借方正常的类别
_DEBIT_CATEGORIES = {AccountCategory.asset, AccountCategory.expense}
# 贷方正常的类别
_CREDIT_CATEGORIES = {
    AccountCategory.liability,
    AccountCategory.equity,
    AccountCategory.revenue,
}


def _contra_direction(name: str) -> str | None:
    """备抵/反向科目（名称正则）的正常方向；名称不是备抵科目时返回 None。"""
    name = (name or "").strip()
    if not name:
        return None
    if _CONTRA_CREDIT_PATTERN.search(name):
        return "credit"
    if _CONTRA_DEBIT_PATTERN.search(name):
        return "debit"
    return None


def resolve_account_direction(code: str, name: str = "") -> tuple[str, str]:
    """判定科目正常借贷方向。

    Args:
        code: 科目编码
        name: 科目名称（用于备抵识别与类别名称关键词匹配）

    Returns:
        (direction, source)
        - direction ∈ {"debit", "credit"}
        - source ∈ DirectionSource 枚举值
    """
    name = (name or "").strip()
    code = (code or "").strip()

    # 1. 备抵/反向科目特例（名称优先级最高）
    contra = _contra_direction(name)
    if contra is not None:
        return contra, "contra_account"

    # 2. 按类别推断（_infer_category 已名称优先 + 编码兜底）
    category = _infer_category(code, name)

    if name:
        # 名称非空：判定来源标为类别推断（_infer_category 内部已优先用名称关键词）
        source = "account_category_inferred"
    else:
        # 名称为空：仅靠编码兜底，低置信度
        source = "account_category_inferred_low_confidence"

    if category in _CREDIT_CATEGORIES:
        return "credit", source
    # asset / expense / 其余兜底为借方
    return "debit", source


def resolve_direction_with_project_override(
    code: str,
    name: str,
    project_direction: str | None,
    *,
    standard_name: str | None = None,
) -> str:
    """trial_balance 生成层的方向判定：备抵名称 > 项目标准科目表 direction > 编码/名称推断。

    1. 名称（客户一级科目名或标准科目名 ``standard_name``，任一）命中备抵正则
       （累计折旧 / 累计摊销 / 减值准备 / 跌价准备 / 坏账准备 / 库存股 ……）：
       正常方向是会计事实，项目表的 direction 不能把它改掉。2026-06~07 建的项目（重药安徽、
       和平药房、医疗器械、陕西华氏）标准科目表把这类科目记成 debit（平台种子一直是 credit）；
       12-21 让项目表压过名称识别后，它们的累计折旧、减值准备在试算表里全部变成负数，
       报表公式 ``原值 - 累计折旧`` 于是把折旧加了回去（12-14 合并试算快照里同一科目还是正数）。
    2. 其余科目采信项目标准科目表显式的 direction（如 2602 未确认融资费用是租赁负债的借方备抵，
       direction=debit；按编码大类会被猜成 credit 取反成负数）。
    3. 项目表无该码 direction 时回退 :func:`resolve_account_direction`。

    Args:
        code: 科目编码
        name: 科目名称
        project_direction: 项目标准科目表的 direction（枚举或字符串，如 "debit"/"credit"；None=无）
        standard_name: 项目标准科目表里该码的名称（客户名不含备抵字样时用它识别备抵）

    Returns:
        direction ∈ {"debit", "credit"}
    """
    contra = _contra_direction(name) or _contra_direction(standard_name or "")
    if contra is not None:
        return contra
    if project_direction is not None:
        # AccountDirection 枚举 → 字符串值（debit/credit）
        return project_direction.value if hasattr(project_direction, "value") else str(project_direction)
    resolved, _src = resolve_account_direction(code, name or "")
    return resolved


__all__ = ["resolve_account_direction", "resolve_direction_with_project_override"]

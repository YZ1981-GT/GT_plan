"""D 循环 render 测试替身共用：判断一条 trial_balance 查询是不是在取备抵科目。

D6 试算平衡表数改净额口径（原值 1141 − 备抵 1142 / 1231-05，spec d5-d6-d7-formula-hub-linkage §9 G2）后，
render 会另查一次备抵科目；按 SQL 文本路由的替身原先对所有 trial_balance 查询返回同一行，
备抵也会取到原值 ⇒ 净额恒 0。替身用本函数把备抵查询路由成「无数据」。
"""
from __future__ import annotations

from types import SimpleNamespace

D6_GROSS_CODE = "1141"
D6_PROVISION_CODES = ("1142", "1231-05")

#: 备抵查询的「无数据」行（聚合查询读 amount / unadjusted / audited）
ZERO_TB_ROW = SimpleNamespace(amount=0, unadjusted=0, audited=0)


def binds_provision_only(stmt, params, *, gross: str = D6_GROSS_CODE,
                         provision: tuple[str, ...] = D6_PROVISION_CODES) -> bool:
    """语句参数里只有备抵码、没有原值码（text() 看 params，ORM 语句看编译后的绑定参数）。"""
    bound = [str(params or "")]
    try:
        bound.append(str(stmt.compile().params))
    except Exception:  # noqa: BLE001 — text() 等无法单独编译时只看 params
        pass
    text = " ".join(bound)
    return any(c in text for c in provision) and gross not in text

"""一致性门控 — E1 货币资金勾稽（只读消费公式中心勾稽产出）

D~N 域公式管理体检（2026-12-19，``tmp_formula_audit/DN_AUDIT_REPORT.md``）钉出的唯一漏网科目：
``e1_extra_checks`` 四条勾稽（``e1.tb_diff`` / ``e1.check_balance`` / ``e1.reconciliation_diff`` /
``e1.statement_cross_check``）此前只进推送运行记录与公式中心，consistency_gate 无出口。
本模块照 :mod:`app.services.consistency_gate._d_cycle_checks` 样板补出口（E1 单科目版，无科目循环）。

- 数据源 = ``formula_subjects.SUBJECTS["E1"].check_producer`` 登记的产出函数（与推送 tier_a.entry_checks
  同一 check_producer，纯函数，不回写任何数据；体系 B 零改动）；
- entries = E1 底稿 ``checklist_responses`` 现值的 ``{item_id: remark}`` 叠加层；
- **tb_rows 恒传 None**：E1 四条勾稽数据源全部是 checklist_responses 键（试算平衡表数读推送引擎写入的
  ``E1-adj-tb-amount-ending`` 键，见 ``e1_extra_checks.subject_checks`` docstring），不需要 TB 行。

**blocking 判据 = 金额型白名单**（同 D1/D4/D-cycle/F/G/H/I/JK；D1 教训：「warn=True 不通过即 blocking」
在真库演练下恒 0）：白名单（:data:`E1_CYCLE_BLOCKING_CHECK_IDS`）不通过 ⇒ blocking；白名单外不通过 ⇒
warning；通过 ⇒ passed。初版只放 ``e1.tb_diff``（审定合计 ↔ 试算平衡表数，与各循环 tb_diff 族同型的
跨表金额核对）；三条表内/行内核对（借贷平衡 / 逐行调节差异 / 对账单交叉）无 TB 侧、稳定性未经真库演练
⇒ 全留 warning（同 H5/H8、JK j1.allocation_closure 先例）。🔴 真库演练校准后定稿，不擅自扩。
"""
from __future__ import annotations

import logging
from typing import Any, Mapping
from uuid import UUID

import sqlalchemy as sa

from app.services.consistency_gate._models import CheckItem, _fail, _ok

logger = logging.getLogger(__name__)

#: wp_code → 检查项名称前缀（仪表盘 ``_infer_cycle_from_check`` 按「e1」前缀归 E 循环）
SUBJECT_NAMES: dict[str, str] = {
    "E1": "E1 货币资金勾稽",
}

#: 金额型硬勾稽白名单：不通过 ⇒ blocking。初版一条 = ``e1.tb_diff``（E1-1 审定合计期末审定
#: vs 试算平衡表数 ``E1-adj-tb-amount-ending``，跨表推送键核对，与各循环 tb_diff 族同型）；
#: 其余三条（``e1.check_balance`` / ``e1.reconciliation_diff`` / ``e1.statement_cross_check``）
#: 是表内/行内核对，稳定性未经真库演练 ⇒ 留 warning。守卫钉各 id 与产出方常量逐字一致。
E1_CYCLE_BLOCKING_CHECK_IDS: frozenset[str] = frozenset({
    "e1.tb_diff",
})


async def _load_entries(db: Any, project_id: UUID, code: str) -> tuple[Mapping[str, Any] | None, str]:
    """定位项目内未删的 ``code`` 底稿，读其 checklist_responses 现值组装 ``{item_id: remark}``。

    返回 ``(entries, reason)``：找不到底稿 / 底稿无响应行时 ``entries`` 为 None、``reason`` 给中文原因
    （reason 文案形态是 _impl 分支判定的契约：前两种 = 结构性不可用，第三种 = 数据缺失）。
    """
    from app.models.workpaper_models import WorkingPaper, WpIndex

    idx = (await db.execute(
        sa.select(WpIndex.id).where(
            WpIndex.project_id == project_id,
            WpIndex.wp_code == code,
            WpIndex.is_deleted == sa.false(),
        ).limit(1)
    )).scalar_one_or_none()
    if idx is None:
        return None, f"本项目没有 {code} 底稿"

    wp = (await db.execute(
        sa.select(WorkingPaper.id).where(
            WorkingPaper.wp_index_id == idx,
            WorkingPaper.is_deleted == sa.false(),
        ).order_by(WorkingPaper.updated_at.desc()).limit(1)
    )).scalar_one_or_none()
    if wp is None:
        return None, f"{code} 底稿已裁剪或删除"

    rows = (await db.execute(sa.text(
        "SELECT item_id, remark FROM checklist_responses WHERE wp_id = :wp_id"
    ), {"wp_id": str(wp)})).all()
    if not rows:
        return None, f"{code} 底稿还没有任何核对表响应（未编制）"
    return {r.item_id: r.remark for r in rows if r.remark is not None}, ""


def _to_items(results: list[dict[str, Any]], code: str) -> list[CheckItem]:
    """``subject_checks`` 产出 → CheckItem 列表（每条勾稽一项，severity 按白名单归属）。"""
    check_name_prefix = SUBJECT_NAMES[code]
    items: list[CheckItem] = []
    for c in results:
        check_id = c.get("check_id", "")
        ok = bool(c.get("ok"))
        detail = c.get("message", "")
        diff = c.get("diff")
        suffix = f"（差异 {diff:,.2f}）" if isinstance(diff, (int, float)) else ""
        severity = "blocking" if (not ok and check_id in E1_CYCLE_BLOCKING_CHECK_IDS) else "warning"
        name = f"{check_name_prefix}:{check_id}"
        if ok:
            items.append(_ok(name, details=detail, severity=severity))
        else:
            items.append(_fail(name, reason=detail + suffix, details=detail + suffix, severity=severity))
    return items


def _producer():
    """从 ``formula_subjects.SUBJECTS["E1"].check_producer`` 懒加载产出函数（登记路径单一来源）。"""
    from app.services.formula_hub.formula_subjects import SUBJECTS, resolve

    return resolve(SUBJECTS["E1"].check_producer)


async def build_e1_cycle_check(db: Any, project_id: UUID, year: int, code: str,
                               entries: Mapping[str, Any]) -> list[CheckItem]:
    """E1 勾稽检查项（entries 已由 ``_load_entries`` 取好；分支判定在 _impl）。

    勾稽全部缺数据不产出 ⇒ 返回空列表（_impl 转 not_executed）；否则逐条勾稽一项。
    tb_rows 恒 None —— E1 四条勾稽全部读 checklist_responses 键（含推送写入的
    ``E1-adj-tb-amount-ending``），不需要 TB 行（见模块 docstring）。
    """
    results = _producer()(entries, None)
    return _to_items(results, code)

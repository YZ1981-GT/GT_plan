"""一致性门控 — N 循环（税费）勾稽（N4，只读消费公式中心勾稽产出）

spec m-n-cycle-formula-second-tier-closure R3（tasks 4.2）。照 :mod:`_m_checks` /
:mod:`_jk_checks` 样板：`_impl.py` 只加一个 ``@_guarded("n_cycle_reconciliation")``
方法壳（分支 ID 字面量留 _impl），取数组装全在本伴生模块。
- 数据源 = ``formula_subjects.SUBJECTS["N4"].check_producer``（:mod:`formula_hub.n_extra_checks`）；
  N1/N2/N3/N5 无同口径勾稽产出方（CHECKS_FINAL §2：行级/申报侧/变动合计数据侧全空）⇒ 门禁只扫 N4；
- entries = N4 底稿 ``checklist_responses`` 现值叠加层；N4 勾稽是 ``N4-1-rows`` JSON 行内交叉
  （Σaudited vs Σ(unadjusted+aje+rje)），不取试算表。
**blocking 判据**：初版白名单空集——唯一勾稽 ``n4.detail_cross_validation`` 真库仅和平药房 1 项目
有 JSON 样本（CHECKS_FINAL §5：单项目样本首版 warning，演练后视情况升 blocking）。空集 = N 系
不通过恒 warning（留痕级），blocking 恒 0 不是缺陷而是数据现状（宁缺勿造，D1 教训反证：
判据未演练前不擅自升 blocking）。
"""
from __future__ import annotations

import logging
from typing import Any, Mapping
from uuid import UUID

import sqlalchemy as sa

from app.services.consistency_gate._models import CheckItem, _fail, _ok

logger = logging.getLogger(__name__)

#: 检查项名称前缀（「N4 …」归 N 循环）
SUBJECT_NAMES: dict[str, str] = {
    "N4": "N4 所得税费用明细勾稽",
}

#: 金额型硬勾稽白名单：初版空集（唯一勾稽单项目样本，tasks 4.4 演练后视情况升）。
N_CYCLE_BLOCKING_CHECK_IDS: frozenset[str] = frozenset()


async def _load_entries(db: Any, project_id: UUID, code: str) -> tuple[Mapping[str, Any] | None, str]:
    """定位项目内未删的 ``code`` 底稿，读 checklist_responses 现值组装 ``{item_id: remark}``。"""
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
    """``subject_checks`` 产出 → CheckItem 列表（severity 按白名单归属）。"""
    check_name_prefix = SUBJECT_NAMES[code]
    items: list[CheckItem] = []
    for c in results:
        check_id = c.get("check_id", "")
        ok = bool(c.get("ok"))
        detail = c.get("message", "")
        diff = c.get("diff")
        suffix = f"（差异 {diff:,.2f}）" if isinstance(diff, (int, float)) else ""
        severity = "blocking" if (not ok and check_id in N_CYCLE_BLOCKING_CHECK_IDS) else "warning"
        name = f"{check_name_prefix}:{check_id}"
        if ok:
            items.append(_ok(name, details=detail, severity=severity))
        else:
            items.append(_fail(name, reason=detail + suffix, details=detail + suffix, severity=severity))
    return items


def _producer(code: str):
    """从 ``formula_subjects.SUBJECTS[code].check_producer`` 懒加载产出函数。"""
    from app.services.formula_hub.formula_subjects import SUBJECTS, resolve

    return resolve(SUBJECTS[code].check_producer)


async def build_n_cycle_check(db: Any, project_id: UUID, year: int,
                              code: str, entries: Mapping[str, Any]) -> list[CheckItem]:
    """单科目勾稽检查项（entries 已取好；分支判定在 _impl）。N 系不取 TB。"""
    results = _producer(code)(entries, None)
    return _to_items(results, code)

# ---------------------------------------------------------------------------
# mixin：从 _impl 借方法给 _gate 组合类（形态照 _m_checks；import 放模块尾部）
# ---------------------------------------------------------------------------

from app.services.consistency_gate._impl import ConsistencyGate as _Impl  # noqa: E402 须在 _impl 定义 N 循环方法后导入


class NChecksMixin:
    """N 循环（税费）勾稽（组合类见 _gate.ConsistencyGate）。"""

    check_n_cycle_reconciliation = _Impl.check_n_cycle_reconciliation

    # 🔴 helper 必须一并借（tmp_i_gate 同型缺陷）：组合类不是 _Impl 子类。
    _n_cycle_subject_items = _Impl._n_cycle_subject_items
    _N_CYCLE_STRUCTURAL_SUFFIXES = _Impl._N_CYCLE_STRUCTURAL_SUFFIXES

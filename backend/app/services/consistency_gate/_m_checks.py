"""一致性门控 — M 循环（股东权益）勾稽（M6，只读消费公式中心勾稽产出）

spec m-n-cycle-formula-second-tier-closure R3（tasks 4.2）。照 :mod:`_jk_checks` /
:mod:`_i_checks` 样板：`_impl.py` 只加一个 ``@_guarded("m_cycle_reconciliation")``
方法壳（分支 ID 字面量留 _impl，AST 双射守卫只扫 _impl.py），取数组装全在本伴生模块。
- 数据源 = ``formula_subjects.SUBJECTS["M6"].check_producer``（:mod:`formula_hub.m_extra_checks`，
  纯函数不回写；体系 B 零改动）；M1~M5/M7~M10 无同口径勾稽产出方（CHECKS_FINAL §2 十二条候选
  全部不建：数据侧缺 TB 活键 / 分录 / 行级 / 跨科真值）⇒ 门禁只扫 M6；
- entries = M6 底稿 ``checklist_responses`` 现值的 ``{item_id: remark}`` 叠加层；
- 🔴 M 循环勾稽纪律「只读 responses 标量、不取试算表」（design §3.3）：``_load_tb_rows`` 恒 None，
  TB 侧核对由推送链路与旧 VR-M6-01（体系 A）覆盖。
**blocking 判据 = 金额型白名单**（同 D1/D4/D-cycle/F/H/I/JK）：白名单不通过 ⇒ blocking；白名单外
不通过 ⇒ warning；通过 ⇒ passed。初版唯一条 ``m6.adjudication_vs_detail``（CHECKS_FINAL §5：
两侧活数据、真库有真实差异样本 212,442,513.14 vs 209,016,418.38；键重定向见
:mod:`formula_hub.m_extra_checks` 模块注释）。tasks 4.4 真库演练校准后定稿，不擅自扩。
"""
from __future__ import annotations

import logging
from typing import Any, Mapping
from uuid import UUID

import sqlalchemy as sa

from app.services.consistency_gate._models import CheckItem, _fail, _ok

logger = logging.getLogger(__name__)

#: 检查项名称前缀（仪表盘 ``_infer_cycle_from_check`` 按编码前缀「M6 …」归 M 循环）
SUBJECT_NAMES: dict[str, str] = {
    "M6": "M6 未分配利润勾稽",
}

#: 金额型硬勾稽白名单：不通过 ⇒ blocking。唯一条 = M6 审定表期末 ↔ 明细表结转后期末
#: （两侧前端保存写入 = 活数据；真库真实差异样本 ⇒ blocking 有拦截力，非恒 0）。
M_CYCLE_BLOCKING_CHECK_IDS: frozenset[str] = frozenset({
    "m6.adjudication_vs_detail",
})


async def _load_entries(db: Any, project_id: UUID, code: str) -> tuple[Mapping[str, Any] | None, str]:
    """定位项目内未删的 ``code`` 底稿，读 checklist_responses 现值组装 ``{item_id: remark}``。

    reason 文案形态是 _impl 分支判定的契约：前两种 = 结构性不可用，第三种 = 数据缺失。"""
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
        severity = "blocking" if (not ok and check_id in M_CYCLE_BLOCKING_CHECK_IDS) else "warning"
        name = f"{check_name_prefix}:{check_id}"
        if ok:
            items.append(_ok(name, details=detail, severity=severity))
        else:
            items.append(_fail(name, reason=detail + suffix, details=detail + suffix, severity=severity))
    return items


def _producer(code: str):
    """从 ``formula_subjects.SUBJECTS[code].check_producer`` 懒加载产出函数（登记路径单一来源）。"""
    from app.services.formula_hub.formula_subjects import SUBJECTS, resolve

    return resolve(SUBJECTS[code].check_producer)


async def build_m_cycle_check(db: Any, project_id: UUID, year: int,
                              code: str, entries: Mapping[str, Any]) -> list[CheckItem]:
    """单科目勾稽检查项（entries 已取好；分支判定在 _impl）。M 系不取 TB（勾稽纪律）。"""
    results = _producer(code)(entries, None)
    return _to_items(results, code)

# ---------------------------------------------------------------------------
# mixin：从 _impl 借方法给 _gate 组合类（形态照 _jk_checks；import 放模块尾部）
# ---------------------------------------------------------------------------

from app.services.consistency_gate._impl import ConsistencyGate as _Impl  # noqa: E402 须在 _impl 定义 M 循环方法后导入


class MChecksMixin:
    """M 循环（股东权益）勾稽（组合类见 _gate.ConsistencyGate）。"""

    check_m_cycle_reconciliation = _Impl.check_m_cycle_reconciliation

    # 🔴 helper 必须一并借：组合类不是 _Impl 子类，主方法体内的 ``self._m_cycle_subject_items``
    # 与 ``self._M_CYCLE_STRUCTURAL_SUFFIXES`` 只会在 _Impl 上解析；只借主方法 ⇒ 生产入口
    # 跑 M 检查必 AttributeError，被 ``@_guarded`` 吞成单条 exception 条目
    # （tmp_i_gate/gate_rehearsal.py 演练实证的同型缺陷）。
    _m_cycle_subject_items = _Impl._m_cycle_subject_items
    _M_CYCLE_STRUCTURAL_SUFFIXES = _Impl._M_CYCLE_STRUCTURAL_SUFFIXES

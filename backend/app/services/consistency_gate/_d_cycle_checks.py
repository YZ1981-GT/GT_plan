"""一致性门控 — D 循环五科目统一勾稽（D2/D3/D5/D6/D7，只读消费公式中心勾稽产出）

spec d-cycle-formula-second-tier-closure R3（tasks 6）。用户 2026-12-17 裁定方案①：一个伴生模块承载五科目，
`_impl.py` 只加一个 `@_guarded("d_cycle_hub_checks")` 方法（每科目一个分支 ≤ ~6 行），避免五改 `_impl.py`。

照 :mod:`app.services.consistency_gate._d1_checks` / :mod:`_d4_checks` 样板：
- 数据源 = ``formula_subjects.SUBJECTS[code].check_producer`` 登记的产出函数（与推送 tier_a.entry_checks
  同一 check_producer，纯函数，不回写任何数据；体系 B 零改动）；
- entries = 该科目底稿 ``checklist_responses`` 现值的 ``{item_id: remark}`` 叠加层；
- tb_rows = 推送同款 ``note_direct.code_note_rows``（试算表不可用时为 None，tb 类勾稽自然不产出）。

**blocking 判据 = 金额型白名单**（同 D1/D4；D1 批教训：「warn=True 不通过即 blocking」在真库演练下恒 0）：
白名单（:data:`D_CYCLE_BLOCKING_CHECK_IDS`）不通过 ⇒ blocking；白名单外不通过 ⇒ warning；通过 ⇒ passed。
白名单初版 5 条（产出方已稳定入库）；``d2.tb_gap`` 不放——其产出方横跨 ``d2_note_main`` / ``d2_extra_checks``
两个模块、真库稳定性未演练，待 tasks 7 真库校准后再议。

D3 / D7 的 ``subject_checks`` 有可选第三参 ``segments``（项目账龄生效段），不传按默认段兜底；
本模块按两参调用（与推送 :mod:`formula_push.bindings.tier_a` 的 check_producer 调用形态一致）。
"""
from __future__ import annotations

import logging
from typing import Any, Mapping
from uuid import UUID

import sqlalchemy as sa

from app.services.consistency_gate._models import CheckItem, _fail, _ok

logger = logging.getLogger(__name__)

#: 五科目：wp_code → 检查项名称前缀（仪表盘 ``_infer_cycle_from_check`` 按编码前缀归 D 循环）
SUBJECT_NAMES: dict[str, str] = {
    "D2": "D2 应收账款勾稽",
    "D3": "D3 预收款项勾稽",
    "D5": "D5 应收款项融资勾稽",
    "D6": "D6 合同资产勾稽",
    "D7": "D7 合同负债勾稽",
}

#: 金额型硬勾稽白名单：不通过 ⇒ blocking（初版只放产出方已稳定入库的条目，tasks 6.6 / 6.6 备注）。
#: ``d2.tb_gap`` 待复核（产出方跨模块、未真库演练）⇒ 不放；守卫钉各 id 与产出方常量逐字一致。
D_CYCLE_BLOCKING_CHECK_IDS: frozenset[str] = frozenset({
    "d3.aging_tb_diff",   # D3-1 按账龄合计期末审定 vs 试算表 2203
    "d5.tb_diff",         # D5-1 公允价值合计期末审定 vs 试算表 1124
    "d6.tb_diff",         # D6 审定合计 vs 试算表（1141−1142−1231-05）
    "d7.aging_tb_diff",   # D7-1 账龄合计期末审定 vs 试算表 2205
    "d7.detail_tb_check",  # D7-2 明细合计 vs checklist 键存的 TB 数
})

#: 试算表科目码（与各科 check_producer 内部取数同源）
_TB_CODES: dict[str, tuple[str, ...]] = {
    "D2": ("1122", "1231-02"),   # 应收账款 + 坏账准备备抵
    "D3": ("2203",),
    "D5": ("1124",),
    "D6": ("1141", "1142", "1231-05"),  # 合同资产净额三码
    "D7": ("2205",),
}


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


async def _load_tb_rows(db: Any, project_id: UUID, year: int, code: str) -> list[dict] | None:
    """推送同款试算表附注行；试算表不可用返回 None（tb 类勾稽自然不产出）。"""
    from app.services.formula_push.bindings.note_direct import code_note_rows
    from app.services.formula_push.sources import load_tb_audited

    tb = await load_tb_audited(db, project_id, year, _TB_CODES[code])
    if not tb.available:
        return None
    from app.services.formula_push.bindings.tier_a import _load_wp_mapping

    account_name = _load_wp_mapping().get(code, code)
    return code_note_rows(code, account_name, _TB_CODES[code], tb.tb_data, None)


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
        severity = "blocking" if (not ok and check_id in D_CYCLE_BLOCKING_CHECK_IDS) else "warning"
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


async def build_d_cycle_check(db: Any, project_id: UUID, year: int,
                              code: str, entries: Mapping[str, Any]) -> list[CheckItem]:
    """单科目勾稽检查项（entries 已由 ``_load_entries`` 取好；分支判定在 _impl）。

    勾稽全部缺数据不产出 ⇒ 返回空列表（_impl 转 not_executed）；否则逐条勾稽一项。
    """
    tb_rows = await _load_tb_rows(db, project_id, year, code)
    results = _producer(code)(entries, tb_rows)
    return _to_items(results, code)
# ---------------------------------------------------------------------------
# mixin：从 _impl 借方法给 _gate 组合类
# ---------------------------------------------------------------------------
# 形态取 _d4_checks 变体（mixin 定义在伴生模块内），不另建 _d_cycle_gate_mixin.py：
# 本模块只有一个方法要借、且 _d4_checks 已确立「伴生模块内借 _Impl 方法」的先例，
# 单独一个 5 行文件不值得多一个导入点。import 放模块尾部——_impl 定义完 check_d_cycle_hub_checks 后才能借。

from app.services.consistency_gate._impl import ConsistencyGate as _Impl  # noqa: E402 须在 _impl 定义 D 循环方法后导入


class DCycleChecksMixin:
    """D 循环五科目统一勾稽（组合类见 _gate.ConsistencyGate）。"""

    check_d_cycle_hub_checks = _Impl.check_d_cycle_hub_checks

    # 🔴 helper 必须一并借（tmp_i_gate/gate_rehearsal.py 演练实证的同型缺陷）：组合类不是
    # _Impl 子类，主方法体内 ``self._d_cycle_subject_items`` / ``self._D_CYCLE_STRUCTURAL_SUFFIXES``
    # 只会在 _Impl 上解析；只借主方法 ⇒ 生产入口（router/签字/导出走 _gate.ConsistencyGate）跑
    # hub 检查必 AttributeError，被 ``@_guarded`` 吞成单条 exception 条目，五科勾稽在生产路径恒不执行。
    _d_cycle_subject_items = _Impl._d_cycle_subject_items
    _D_CYCLE_STRUCTURAL_SUFFIXES = _Impl._D_CYCLE_STRUCTURAL_SUFFIXES
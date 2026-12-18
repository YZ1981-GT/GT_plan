"""一致性门控 — F 循环四科目统一勾稽（F1/F3/F4/F5，只读消费公式中心勾稽产出）

spec f-cycle-formula-second-tier-closure R3（tasks 7）。照 :mod:`_d_cycle_checks` 样板（用户 2026-12-17
裁定 D 循环一个伴生模块承载五科目，F 循环同型：`_impl.py` 只加一个 ``@_guarded("f_cycle_hub_checks")``
方法，每科目一个分支，避免多改逼近 2000 行软限的 `_impl.py`）。

- 数据源 = ``formula_subjects.SUBJECTS[code].check_producer`` 登记的产出函数（F1/F3/F4/F5 四科指向
  :mod:`formula_hub.f_extra_checks` 的分派入口，与推送 tier_a.entry_checks 同一 check_producer，
  纯函数，不回写任何数据；体系 B 零改动）；
- entries = 该科目底稿 ``checklist_responses`` 现值的 ``{item_id: remark}`` 叠加层；
- tb_rows = 推送同款 ``note_direct.code_note_rows``（试算表不可用时为 None；F 循环勾稽实际只读
  responses 标量条目、不消费 tb_rows，照旧传入只为与 check_producer 签名兼容）。

**F2 不在本模块**：F2 后端没有勾稽产出方（元数据里借贷平衡等只在页面算），design §4 明确 F2 只做
带值转正（波次 4，已完成）、不做勾稽 ⇒ 门禁不扫 F2。

**blocking 判据 = 金额型白名单**（同 D1/D4/D-cycle；D1 教训：「warn=True 不通过即 blocking」在真库
演练下恒 0）：白名单（:data:`F_CYCLE_BLOCKING_CHECK_IDS`）不通过 ⇒ blocking；白名单外不通过 ⇒
warning；通过 ⇒ passed。初版 3 条 = design §4.3 裁定的 tb_diff 族（``f4.tb_diff`` 未建——F4 没有
「审定合计 vs TB」页面口径，只有交叉验证，不进初版白名单）；``f4.cross_check`` 视波次 3 任务 8
真库演练校准后再议。
"""
from __future__ import annotations

import logging
from typing import Any, Mapping
from uuid import UUID

import sqlalchemy as sa

from app.services.consistency_gate._models import CheckItem, _fail, _ok

logger = logging.getLogger(__name__)

#: 四科目：wp_code → 检查项名称前缀（仪表盘 ``_infer_cycle_from_check`` 按编码前缀归 F 循环）
SUBJECT_NAMES: dict[str, str] = {
    "F1": "F1 预付账款勾稽",
    "F3": "F3 应付票据勾稽",
    "F4": "F4 应付账款勾稽",
    "F5": "F5 营业成本勾稽",
}

#: 金额型硬勾稽白名单：不通过 ⇒ blocking（design §4.3 初版 3 条；真库演练校准在 tasks 8）。
#: 守卫钉各 id 与产出方常量逐字一致。
F_CYCLE_BLOCKING_CHECK_IDS: frozenset[str] = frozenset({
    "f1.tb_diff",   # F1-1 账龄审定合计 vs 试算表 1123
    "f3.tb_diff",   # F3-1 审定合计 vs 试算表 2201
    "f5.tb_diff",   # F5-1 审定合计 vs 试算表 6401
})

#: 试算表科目码（与各科 check_producer 内部取数同源；F 循环勾稽只读 responses 条目，此表只为
#: ``_load_tb_rows`` 组装 tb_rows 传参形态兼容）
_TB_CODES: dict[str, tuple[str, ...]] = {
    "F1": ("1123",),
    "F3": ("2201",),
    "F4": ("2202",),
    "F5": ("6401",),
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
    """推送同款试算表附注行；试算表不可用返回 None（勾稽产出不消费它，仅为签名兼容传参）。"""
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
        severity = "blocking" if (not ok and check_id in F_CYCLE_BLOCKING_CHECK_IDS) else "warning"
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


async def build_f_cycle_check(db: Any, project_id: UUID, year: int,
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
# 形态取 _d4_checks / _d_cycle_checks 先例（mixin 定义在伴生模块内）。import 放模块尾部——
# _impl 定义完 check_f_cycle_hub_checks 后才能借。

from app.services.consistency_gate._impl import ConsistencyGate as _Impl  # noqa: E402 须在 _impl 定义 F 循环方法后导入


class FCycleChecksMixin:
    """F 循环四科目统一勾稽（组合类见 _gate.ConsistencyGate）。"""

    check_f_cycle_hub_checks = _Impl.check_f_cycle_hub_checks

    # 🔴 helper 必须一并借（tmp_i_gate/gate_rehearsal.py 演练实证的同型缺陷）：组合类不是
    # _Impl 子类，主方法体内的 ``self._f_cycle_subject_items`` 只会在 _Impl 上解析；只借主方法 ⇒
    # 生产入口（router/签字/导出走 _gate.ConsistencyGate）跑 hub 检查必 AttributeError，被
    # ``@_guarded`` 吞成单条 exception 条目，四科勾稽在生产路径恒不执行。
    _f_cycle_subject_items = _Impl._f_cycle_subject_items
    _F_CYCLE_STRUCTURAL_SUFFIXES = _Impl._F_CYCLE_STRUCTURAL_SUFFIXES
"""一致性门控 — D4 营业收入勾稽（只读消费公式中心勾稽产出）

spec d4-value-coverage-and-gate-closure 任务 3。照 D1 先例（:mod:`app.services.consistency_gate._d1_checks`）：
D4 的 10 条勾稽原本只进推送运行记录 ``formula_push_run.detail.checks`` 与公式中心页面（体系 B），
不进任何门禁 ⇒ 金额勾稽差异拦不住签字 / 导出。

本模块把体系 B 的产出**只读**接进门禁：
- 数据源 = ``formula_hub.d4_extra_checks.subject_checks(entries, tb_rows)``（与推送同一 check_producer，
  纯函数，不回写任何数据；体系 B 零改动）；
- entries = 该 D4 底稿 ``checklist_responses`` 现值的 ``{item_id: remark}`` 叠加层（与 ``_d1_checks`` 同构）；
- tb_rows = 推送同款 ``note_direct.code_note_rows``（试算表不可用时为 None，tb 类勾稽自然不产出）。

**blocking 判据 = 金额型白名单**（与 D1 同判据；D4 产出全部 ``warn=False`` 留痕级，warn 无从区分）：
- 白名单 4 条金额硬勾稽（明细合计/审定合计 − 试算表科目，容差 0.005）不通过 ⇒ blocking；
- 白名单外（比例类 / 异常类 / 附注校对等留痕项）不通过 ⇒ warning（仅留痕级提示）；
- 通过 ⇒ passed（severity 保持 warning，不影响 Property 10 判定）。
"""
from __future__ import annotations

import logging
from typing import Any, Mapping
from uuid import UUID

import sqlalchemy as sa

from app.services.consistency_gate._models import CheckItem, _fail, _ok
from app.services.consistency_gate._impl import ConsistencyGate as _Impl  # noqa: E402 须在 _impl 定义 D4 方法后导入（借方法给 _gate 组合类，照 _d1_gate_mixin 样板）

logger = logging.getLogger(__name__)

#: 门禁检查项名称（仪表盘 ``_infer_cycle_from_check`` 按前缀归到 D 循环）
D4_CHECK_NAME = "D4 营业收入勾稽"

#: 金额型硬勾稽白名单：不通过 ⇒ blocking。守卫 ``TestWhitelistMembershipGuard`` 钉住这些 id
#: 确实在 subject_checks 产出全集 ``EXTRA_CHECK_IDS`` 里（防手误拼错）。
D4_BLOCKING_CHECK_IDS: frozenset[str] = frozenset({
    "d4.tb_6001",      # D4-2 主营业务收入明细合计本期审定 vs 试算表 6001
    "d4.tb_6051",      # D4-3 其他业务收入明细合计本期审定 vs 试算表 6051
    "d4.main-cross",   # 主营段审定小计 ↔ D4-2 明细交叉核对
    "d4.other-cross",  # 其他段审定小计 ↔ D4-3 明细交叉核对
})

#: 试算表科目码（营业收入两条：6001 主营业务收入 / 6051 其他业务收入，损益类取本期发生额口径）
_D4_TB_CODES: tuple[str, ...] = ("6001", "6051")


async def _load_d4_entries(db: Any, project_id: UUID) -> tuple[Mapping[str, Any] | None, str]:
    """定位项目内未删的 D4 底稿，读其 checklist_responses 现值组装 ``{item_id: remark}``。

    返回 ``(entries, reason)``：找不到底稿 / 底稿无响应行时 ``entries`` 为 None、``reason`` 给中文原因。
    """
    from app.models.workpaper_models import WorkingPaper, WpIndex

    idx = (await db.execute(
        sa.select(WpIndex.id).where(
            WpIndex.project_id == project_id,
            WpIndex.wp_code == "D4",
            WpIndex.is_deleted == sa.false(),
        ).limit(1)
    )).scalar_one_or_none()
    if idx is None:
        return None, "本项目没有 D4 底稿"

    wp = (await db.execute(
        sa.select(WorkingPaper.id).where(
            WorkingPaper.wp_index_id == idx,
            WorkingPaper.is_deleted == sa.false(),
        ).order_by(WorkingPaper.updated_at.desc()).limit(1)
    )).scalar_one_or_none()
    if wp is None:
        return None, "D4 底稿已裁剪或删除"

    rows = (await db.execute(sa.text(
        "SELECT item_id, remark FROM checklist_responses WHERE wp_id = :wp_id"
    ), {"wp_id": str(wp)})).all()
    if not rows:
        return None, "D4 底稿还没有任何核对表响应（未编制）"
    return {r.item_id: r.remark for r in rows if r.remark is not None}, ""


async def _load_tb_rows(db: Any, project_id: UUID, year: int) -> list[dict] | None:
    """推送同款试算表附注行（D4 = 6001 与 6051，损益类取本期发生额）；试算表不可用返回 None。"""
    from app.services.formula_push.bindings.note_direct import code_note_rows
    from app.services.formula_push.sources import load_tb_audited

    tb = await load_tb_audited(db, project_id, year, _D4_TB_CODES)
    if not tb.available:
        return None
    from app.services.formula_push.bindings.tier_a import _load_wp_mapping

    account_name = _load_wp_mapping().get("D4", "D4")
    return code_note_rows("D4", account_name, _D4_TB_CODES, tb.tb_data, None)


def _to_items(results: list[dict[str, Any]]) -> list[CheckItem]:
    """``subject_checks`` 产出 → CheckItem 列表（每条勾稽一项，severity 按白名单归属）。"""
    items: list[CheckItem] = []
    for c in results:
        check_id = c.get("check_id", "")
        ok = bool(c.get("ok"))
        detail = c.get("message", "")
        diff = c.get("diff")
        suffix = f"（差异 {diff:,.2f}）" if isinstance(diff, (int, float)) else ""
        severity = "blocking" if (not ok and check_id in D4_BLOCKING_CHECK_IDS) else "warning"
        name = f"{D4_CHECK_NAME}:{check_id}"
        if ok:
            items.append(_ok(name, details=detail, severity=severity))
        else:
            items.append(_fail(name, reason=detail + suffix, details=detail + suffix, severity=severity))
    return items


async def load_d4_gate_inputs(db: Any, project_id: UUID, year: int) -> tuple[Mapping[str, Any] | None, str]:
    """定位 D4 底稿 + 读 checklist_responses 组装 entries。

    返回 ``(entries, reason)``；entries 为 None 时 reason 给中文原因（供 _impl 决定 not_applicable / not_executed）。
    试算表行不在此取（build_d4_check 内部按需取，避免无底稿时白查）。
    """
    return await _load_d4_entries(db, project_id)


async def build_d4_check(db: Any, project_id: UUID, year: int,
                         entries: Mapping[str, Any]) -> list[CheckItem]:
    """D4 营业收入勾稽检查项（entries 已由 ``load_d4_gate_inputs`` 取好；分支判定在 _impl）。

    勾稽全部缺数据不产出 ⇒ 返回空列表（_impl 转 not_executed）；否则逐条勾稽一项（severity 按白名单归属）。
    """
    from app.services.formula_hub.d4_extra_checks import subject_checks

    tb_rows = await _load_tb_rows(db, project_id, year)
    results = subject_checks(entries, tb_rows)
    return _to_items(results)


# ---------------------------------------------------------------------------
# mixin：从 _impl 借方法给 _gate 组合类（照 _d1_gate_mixin 样板，避免循环导入）
# ---------------------------------------------------------------------------


class D4ChecksMixin:
    """D4 营业收入勾稽（组合类见 _gate.ConsistencyGate）。"""

    check_d4_revenue_hub_checks = _Impl.check_d4_revenue_hub_checks

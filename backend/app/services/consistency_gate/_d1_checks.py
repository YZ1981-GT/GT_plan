"""一致性门控 — D1 应收票据勾稽（只读消费公式中心勾稽产出）

spec d1-checks-consistency-gate。D1 的 20 条勾稽原本只进推送运行记录 ``formula_push_run.detail.checks``
与公式中心页面（体系 B），不进任何门禁；D1 也不在本门禁其余 16 类检查里 ⇒ 金额勾稽差异拦不住签字 / 导出。

本模块把体系 B 的产出**只读**接进门禁：
- 数据源 = ``formula_hub.d1_disclosure_extract.subject_checks(entries, tb_rows)``（与推送 ``tier_a.entry_checks``
  同一 check_producer，纯函数，不回写任何数据）；
- entries = 该 D1 底稿 ``checklist_responses`` 现值的 ``{item_id: remark}`` 叠加层（与 ``_d1_responses`` 同构）；
- tb_rows = 推送同款 ``note_direct.code_note_rows``（试算表不可用时为 None，tb 类勾稽自然不产出）。

**blocking 判据 = 金额型白名单**（用户 2026-12-16 拍板「挑 3~4 条金额型设 blocking」）：
- 白名单 4 条金额型硬勾稽（左−右同向、容差 0.005~0.01）不通过 ⇒ blocking；
- 白名单外（含 C 类 ``_quiet`` 产出的 warn=False 留痕项）不通过 ⇒ warning（仅留痕级提示）；
- 通过 ⇒ passed。

取舍记录：曾评估过「warn=True 且不通过 ⇒ blocking」判据（与推送告警口径一致），但真库演练
（2026-12-16，【测试】安徽）显示该判据下 blocking 恒为 0——8 项失败中 6 项是 C 类 warn=False、
两条 tb_check_* 也是 warn=False、唯一 warn=True 的 provision_gap 现已通过，门禁拦不到任何东西，
不满足本 spec「金额差异拦得住签字/导出」的核心诉求，故回退白名单方案。代价：白名单项不通过时
公式中心告警（体系 B）可能无对应文字（tb_check_* 是 warn=False），两处口径不完全一致——
这是用户拍板接受的取舍，改动判据前须再对齐。

体系 B 行为零改动：本模块不碰 formula_push / 公式中心任何代码。
"""
from __future__ import annotations

import logging
from typing import Any, Mapping
from uuid import UUID

import sqlalchemy as sa

from app.services.consistency_gate._models import CheckItem, _fail, _ok

logger = logging.getLogger(__name__)

#: 门禁检查项名称（仪表盘 ``_infer_cycle_from_check`` 按前缀归到 D 循环）
D1_CHECK_NAME = "D1 应收票据勾稽"

#: 金额型硬勾稽白名单（左−右同向、容差 0.005~0.01）：不通过 ⇒ blocking（用户 2026-12-16 拍板）。
#: 守卫 ``TestWarnAttributionGuard`` 钉住这些 id 确实在 subject_checks 产出全集里（防手误拼错）。
D1_BLOCKING_CHECK_IDS: frozenset[str] = frozenset({
    "d1.provision_gap",      # 审定表坏账准备期末/期初 vs D1-4 坏账准备合计
    "d1.gross_vs_d1_2",      # 审定表原值小计期末未审 vs D1-2 合计期末未审
    "d1.tb_check_current",   # 净值小计期末审定数 vs 试算表（1121 − 1231-01）
    "d1.tb_check_prior",     # 同上，期初
})

#: 试算表科目码（与 d1_disclosure_extract._TB_GROSS_CODE / _TB_CONTRA_CODE 同源：1121 应收票据 − 1231-01 坏账准备）
_D1_TB_CODES: tuple[str, ...] = ("1121", "1231-01")


async def _load_d1_entries(db: Any, project_id: UUID) -> tuple[Mapping[str, Any] | None, str]:
    """定位项目内未删的 D1 底稿，读其 checklist_responses 现值组装 ``{item_id: remark}``。

    返回 ``(entries, reason)``：找不到底稿 / 底稿无响应行时 ``entries`` 为 None、``reason`` 给中文原因。
    """
    from app.models.workpaper_models import WorkingPaper, WpIndex

    idx = (await db.execute(
        sa.select(WpIndex.id).where(
            WpIndex.project_id == project_id,
            WpIndex.wp_code == "D1",
            WpIndex.is_deleted == sa.false(),
        ).limit(1)
    )).scalar_one_or_none()
    if idx is None:
        return None, "本项目没有 D1 底稿"

    wp = (await db.execute(
        sa.select(WorkingPaper.id).where(
            WorkingPaper.wp_index_id == idx,
            WorkingPaper.is_deleted == sa.false(),
        ).order_by(WorkingPaper.updated_at.desc()).limit(1)
    )).scalar_one_or_none()
    if wp is None:
        return None, "D1 底稿已裁剪或删除"

    rows = (await db.execute(sa.text(
        "SELECT item_id, remark FROM checklist_responses WHERE wp_id = :wp_id"
    ), {"wp_id": str(wp)})).all()
    if not rows:
        return None, "D1 底稿还没有任何核对表响应（未编制）"
    return {r.item_id: r.remark for r in rows if r.remark is not None}, ""


async def _load_tb_rows(db: Any, project_id: UUID, year: int) -> list[dict] | None:
    """推送同款试算表附注行（D1 = 1121 与 1231-01）；试算表不可用返回 None。"""
    from app.services.formula_push.bindings.note_direct import code_note_rows
    from app.services.formula_push.sources import load_tb_audited

    tb = await load_tb_audited(db, project_id, year, _D1_TB_CODES)
    if not tb.available:
        return None
    from app.services.formula_push.bindings.tier_a import _load_wp_mapping

    account_name = _load_wp_mapping().get("D1", "D1")
    return code_note_rows("D1", account_name, _D1_TB_CODES, tb.tb_data, None)


def _to_items(results: list[dict[str, Any]]) -> list[CheckItem]:
    """``subject_checks`` 产出 → CheckItem 列表（每条勾稽一项，severity 按白名单归属）。"""
    items: list[CheckItem] = []
    for c in results:
        check_id = c.get("check_id", "")
        ok = bool(c.get("ok"))
        detail = c.get("message", "")
        diff = c.get("diff")
        suffix = f"（差异 {diff:,.2f}）" if isinstance(diff, (int, float)) else ""
        severity = "blocking" if (not ok and check_id in D1_BLOCKING_CHECK_IDS) else "warning"
        name = f"{D1_CHECK_NAME}:{check_id}"
        if ok:
            items.append(_ok(name, details=detail, severity=severity))
        else:
            items.append(_fail(name, reason=detail + suffix, details=detail + suffix, severity=severity))
    return items


async def load_d1_gate_inputs(db: Any, project_id: UUID, year: int) -> tuple[Mapping[str, Any] | None, str]:
    """定位 D1 底稿 + 读 checklist_responses 组装 entries；并取推送同款试算表行缓存供 build 用。

    返回 ``(entries, reason)``；entries 为 None 时 reason 给中文原因（供 _impl 决定 not_applicable / not_executed）。
    试算表行不在此取（build_d1_check 内部按需取，避免无底稿时白查）。
    """
    return await _load_d1_entries(db, project_id)


async def build_d1_check(db: Any, project_id: UUID, year: int,
                         entries: Mapping[str, Any]) -> list[CheckItem]:
    """D1 应收票据勾稽检查项（entries 已由 ``load_d1_gate_inputs`` 取好；分支判定在 _impl）。

    勾稽全部缺数据不产出 ⇒ 返回空列表（_impl 转 not_executed）；否则逐条勾稽一项（severity 按 warn 归属）。
    """
    from app.services.formula_hub.d1_disclosure_extract import subject_checks

    tb_rows = await _load_tb_rows(db, project_id, year)
    results = subject_checks(entries, tb_rows)
    return _to_items(results)
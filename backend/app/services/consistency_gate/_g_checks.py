"""一致性门控 — G 循环四科目统一勾稽（G1/G4/G5/G6，只读消费公式中心勾稽产出）

spec g-cycle-formula-second-tier-closure 波次 5（tasks 5.3）。照 :mod:`_h_checks` /
:mod:`_f_cycle_checks` 样板：`_impl.py` 只加一个 ``@_guarded("g_cycle_hub_checks")`` 方法壳
（每科目一段字面量分支，AST 双射守卫只扫 _impl.py），取数组装全在本伴生模块。

- 数据源 = ``formula_subjects.SUBJECTS[code].check_producer`` 登记的产出函数（G1/G4/G5/G6 四科
  同指 :mod:`formula_hub.g_extra_checks`，与推送 ``balance_adj.entry_checks`` 同一 check_producer，
  纯函数不回写；体系 B 零改动）；
- entries = 该科目底稿 ``checklist_responses`` 现值的 ``{item_id: remark}`` 叠加层；
- tb_rows = 推送同款 ``note_direct.code_note_rows``，科目码取推送侧单一来源
  ``balance_adj._SPECS[code].account_codes``（G 系勾稽右值统一读 ``G{c}-1-tb-amount`` 推送快照，
  ``tb_rows`` 有意不用，照旧传入只为与 check_producer 签名兼容——g_extra_checks 模块注记）。

**G2/G3/G7~G14 不在本模块**：波次 4 只登记 G1/G4/G5/G6 四科 check_producer
（CHECK_FACTS / tasks 4.3 裁决，G7 明细行键真库全空、G13.fv_cross 改期），其余科目没有勾稽产出方
⇒ 门禁不扫，避免每加一科都改本模块。

**blocking 判据 = 金额型白名单**（同 D1/D4/D-cycle/F/H；D1 教训：「warn=True 不通过即 blocking」
在真库演练下恒 0）：白名单（:data:`G_CYCLE_BLOCKING_CHECK_IDS`）不通过 ⇒ blocking；白名单外
不通过 ⇒ warning；通过 ⇒ passed。初版 3 条 = design §5 裁定的「产出方已稳定入库」金额勾稽
（tb_diff 族：``g1.tb_diff`` / ``g4.tb_diff`` / ``g5.tb_check``；三条借贷平衡族留 warning）。
🔴 真库演练校准在 tasks 5.5（D 系教训：白名单条目产出多为 skip 属数据现状，演练时记录
blocking 失败数后再定稿，不擅自扩）。守卫钉各 id 与产出方常量逐字一致。
"""
from __future__ import annotations

import logging
from typing import Any, Mapping
from uuid import UUID

import sqlalchemy as sa

from app.services.consistency_gate._models import CheckItem, _fail, _ok

logger = logging.getLogger(__name__)

#: 四科目：wp_code → 检查项名称前缀（仪表盘 ``_infer_cycle_from_check`` 按编码前缀归 G 循环，
#: CYCLES 已含 "G" ⇒ 不改生产代码，单测钉住——同 JK/L 先例）
SUBJECT_NAMES: dict[str, str] = {
    "G1": "G1 交易性金融资产勾稽",
    "G4": "G4 债权投资勾稽",
    "G5": "G5 长期应收款勾稽",
    "G6": "G6 其他债权投资勾稽",
}

#: 金额型硬勾稽白名单：不通过 ⇒ blocking。初版 3 条 = design §5 裁定的 tb_diff 族
#: （「审定合计 ↔ 试算表推送键」跨表核对，产出方已稳定入库）。三条借贷平衡族（g1/g4/g5/g6
#: .voucher_balance）是表内核对、稳定性未经真库演练，全留 warning。
#: ✅ tasks 5.5 真库演练校准（2026-12-18，GATE_REHEARSAL.md）：维持 3 条不回退不扩充——
#: 真库 rows 键空窗致四科恒 nodata（blocking=0 属数据现状非判据缺陷）；SAVEPOINT 注入演练
#: 证明 g1.tb_diff 不通过即 blocking、白名单外 voucher_balance 正确降 warning，判据有区分度。
#: 借贷平衡族不升白名单（表内核对稳定性未证）。
G_CYCLE_BLOCKING_CHECK_IDS: frozenset[str] = frozenset({
    "g1.tb_diff",   # G1-1 账面余额合计（审定）vs 试算表推送键 G1-1-tb-amount
    "g4.tb_diff",   # G4-1 债权投资净值（审定）vs G4-1-tb-amount
    "g5.tb_check",  # G5-1 长期应收款净额（审定）vs G5-1-tb-amount
})


def _tb_codes(code: str) -> tuple[str, ...]:
    """试算表科目码，取推送侧单一来源 ``balance_adj._SPECS[code].account_codes``。

    不另抄字面量：推送已裁决的科目码口径（含 G6/G8 的 ``_g_codes`` 双族拆分）就是这一份，
    抄第二份迟早与推送分裂（H 系 design §3.3 先例）。
    """
    from app.services.formula_push.bindings import balance_adj

    spec = balance_adj._SPECS[code]
    return tuple(spec.account_codes)


async def _load_entries(db: Any, project_id: UUID, code: str) -> tuple[Mapping[str, Any] | None, str]:
    """定位项目内未删的 ``code`` 底稿，读其 checklist_responses 现值组装 ``{item_id: remark}``。

    返回 ``(entries, reason)``：找不到底稿 / 底稿已裁剪时 ``entries`` 为 None、``reason`` 给中文原因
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
    """推送同款试算表附注行；试算表不可用返回 None（G 系勾稽产出不消费它，仅为签名兼容传参）。"""
    from app.services.formula_push.bindings.note_direct import code_note_rows
    from app.services.formula_push.sources import load_tb_audited

    codes = _tb_codes(code)
    tb = await load_tb_audited(db, project_id, year, codes)
    if not tb.available:
        return None
    from app.services.formula_push.bindings.tier_a import _load_wp_mapping

    account_name = _load_wp_mapping().get(code, code)
    return code_note_rows(code, account_name, codes, tb.tb_data, None)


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
        severity = "blocking" if (not ok and check_id in G_CYCLE_BLOCKING_CHECK_IDS) else "warning"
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


async def build_g_cycle_check(db: Any, project_id: UUID, year: int,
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
# 形态取 _h_checks / _f_cycle_checks 先例（mixin 定义在伴生模块内，不另建独立 mixin 文件：
# 只有一个方法要借，单独 5 行文件不值得多一个导入点）。import 放模块尾部——_impl 定义完
# check_g_cycle_hub_checks 后才能借。

from app.services.consistency_gate._impl import ConsistencyGate as _Impl  # noqa: E402 须在 _impl 定义 G 循环方法后导入


class GChecksMixin:
    """G 循环四科目统一勾稽（组合类见 _gate.ConsistencyGate）。"""

    check_g_cycle_hub_checks = _Impl.check_g_cycle_hub_checks

    # 🔴 helper 必须一并借（tmp_i_gate/gate_rehearsal.py 演练实证的同型缺陷）：组合类不是
    # _Impl 子类，主方法体内的 ``self._g_cycle_subject_items`` / ``self._G_CYCLE_STRUCTURAL_SUFFIXES``
    # 只会在 _Impl 上解析；只借主方法 ⇒ 生产入口（router/签字/导出走 _gate.ConsistencyGate）跑
    # hub 检查必 AttributeError，被 ``@_guarded`` 吞成单条 exception 条目，四科勾稽在生产路径恒不执行。
    _g_cycle_subject_items = _Impl._g_cycle_subject_items
    _G_CYCLE_STRUCTURAL_SUFFIXES = _Impl._G_CYCLE_STRUCTURAL_SUFFIXES
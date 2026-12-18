"""一致性门控 — H 循环四科目统一勾稽（H1/H2/H5/H8，只读消费公式中心勾稽产出）

spec h-cycle-formula-second-tier-closure R3（tasks 4.2）。照 :mod:`_d_cycle_checks` /
:mod:`_f_cycle_checks` 样板：`_impl.py` 只加一个 ``@_guarded("h_cycle_hub_checks")`` 方法壳
（每科目一段字面量分支，AST 双射守卫只扫 _impl.py），取数组装全在本伴生模块。

- 数据源 = ``formula_subjects.SUBJECTS[code].check_producer`` 登记的产出函数（H1/H2/H5/H8 四科
  分别指向 :mod:`formula_hub.h1/h2/h5/h8_extra_checks`，与推送 ``balance_adj.entry_checks``
  同一 check_producer，纯函数不回写；体系 B 零改动）；
- entries = 该科目底稿 ``checklist_responses`` 现值的 ``{item_id: remark}`` 叠加层；
- tb_rows = 推送同款 ``note_direct.code_note_rows``，科目码取推送侧单一来源
  ``balance_adj._SPECS[code].account_codes``（H1=1601/1602/1603/1606 等，不另抄一份）。

**H3~H10 不在本模块**：H3/H4/H6/H9/H10 没有勾稽产出方（波次 1~3 裁决：数据链不足或体量小），
H7 审定表前端未实现（extract ``Unavailable``）⇒ 门禁不扫，避免每加一科都改本模块。

**blocking 判据 = 金额型白名单**（同 D1/D4/D-cycle；D1 教训：「warn=True 不通过即 blocking」
在真库演练下恒 0）：白名单（:data:`H_CYCLE_BLOCKING_CHECK_IDS`）不通过 ⇒ blocking；白名单外
不通过 ⇒ warning；通过 ⇒ passed。白名单初版 = 两条「审定 ↔ TB」金额勾稽（design §8 裁定），
tasks 4.3 真库演练校准后定稿；守卫钉各 id 与产出方常量逐字一致。
"""
from __future__ import annotations

import logging
from typing import Any, Mapping
from uuid import UUID

import sqlalchemy as sa

from app.services.consistency_gate._models import CheckItem, _fail, _ok

logger = logging.getLogger(__name__)

#: 四科目：wp_code → 检查项名称前缀（仪表盘 ``_infer_cycle_from_check`` 按编码前缀归 H 循环）
SUBJECT_NAMES: dict[str, str] = {
    "H1": "H1 固定资产勾稽",
    "H2": "H2 在建工程勾稽",
    "H5": "H5 油气资产勾稽",
    "H8": "H8 使用权资产勾稽",
}

#: 金额型硬勾稽白名单：不通过 ⇒ blocking。初版两条 = design §8 裁定的「审定 ↔ TB」金额条：
#: ``h1.tb_diff``（三区块审定合计 vs 1601/1602/1603）与 ``h2.tb_diff``（在建工程审定 vs 1604）。
#: ``h1.triangle`` 不放——它是表内三层滚动核对（不含 TB 侧），数据源是前端行清单而非推送链路，
#: 稳定性未经真库演练（D1 教训：判据写错 ⇒ blocking 恒 0 = 永红门禁等于没门禁）；
#: H5/H8 的勾稽两条都是表内核对（明细 ↔ 审定），同样无 TB 侧，暂全留 warning。
#: 🔴 tasks 4.3 真库演练校准后定稿，不擅自扩。
H_CYCLE_BLOCKING_CHECK_IDS: frozenset[str] = frozenset({
    "h1.tb_diff",   # H1-1 三区块审定合计 vs 试算表 1601/1602/1603
    "h2.tb_diff",   # H2-1 在建工程审定合计 vs 试算表 1604
})


def _tb_codes(code: str) -> tuple[str, ...]:
    """试算表科目码，取推送侧单一来源 ``balance_adj._SPECS[code].account_codes``。

    不另抄字面量：推送已裁决的科目码口径（含 H8 双族 ``codes_for_cycle_slot``）就是这一份，
    抄第二份迟早与推送分裂（design §3.3）。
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
    """推送同款试算表附注行；试算表不可用返回 None（tb 类勾稽自然不产出）。"""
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
        severity = "blocking" if (not ok and check_id in H_CYCLE_BLOCKING_CHECK_IDS) else "warning"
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


async def build_h_cycle_check(db: Any, project_id: UUID, year: int,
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
# 形态取 _d_cycle_checks / _f_cycle_checks 先例（mixin 定义在伴生模块内，不另建 _h_gate_mixin.py：
# 只有一个方法要借，单独 5 行文件不值得多一个导入点）。import 放模块尾部——_impl 定义完
# check_h_cycle_hub_checks 后才能借。

from app.services.consistency_gate._impl import ConsistencyGate as _Impl  # noqa: E402 须在 _impl 定义 H 循环方法后导入


class HChecksMixin:
    """H 循环四科目统一勾稽（组合类见 _gate.ConsistencyGate）。"""

    check_h_cycle_hub_checks = _Impl.check_h_cycle_hub_checks

    # 🔴 helper 必须一并借（tmp_i_gate/gate_rehearsal.py 演练实证的同型缺陷）：组合类不是
    # _Impl 子类，主方法体内的 ``self._h_cycle_subject_items`` / ``self._H_CYCLE_STRUCTURAL_SUFFIXES``
    # 只会在 _Impl 上解析；只借主方法 ⇒ 生产入口（router/签字/导出走 _gate.ConsistencyGate）跑
    # hub 检查必 AttributeError，被 ``@_guarded`` 吞成单条 exception 条目，四科勾稽在生产路径恒不执行。
    _h_cycle_subject_items = _Impl._h_cycle_subject_items
    _H_CYCLE_STRUCTURAL_SUFFIXES = _Impl._H_CYCLE_STRUCTURAL_SUFFIXES
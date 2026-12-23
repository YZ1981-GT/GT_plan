"""一致性门控 — I 循环五科目统一勾稽（I1/I2/I3/I4/I6，只读消费公式中心勾稽产出）

spec i-cycle-formula-second-tier-closure R3（tasks 4.2）。照 :mod:`_h_checks` /
:mod:`_f_cycle_checks` 样板：`_impl.py` 只加一个 ``@_guarded("i_cycle_hub_checks")`` 方法壳
（每科目一段字面量分支，AST 双射守卫只扫 _impl.py），取数组装全在本伴生模块。

- 数据源 = ``formula_subjects.SUBJECTS[code].check_producer`` 登记的产出函数（I1/I2/I3/I4/I6 五科
  指向 :mod:`formula_hub.i_extra_checks` 的 `i{c}_subject_checks`，与推送 entry_checks 同一
  check_producer，纯函数不回写；体系 B 零改动）；
- entries = 该科目底稿 ``checklist_responses`` 现值的 ``{item_id: remark}`` 叠加层；
- tb_rows = 推送同款 ``note_direct.code_note_rows``，科目码取推送侧单一来源
  ``balance_adj._SPECS[code].account_codes``（I1=1701/1702/1703、I2=1704、I3=1711、I4=1801）；
  🔴 I6 是损益类（6604 研发费用本期发生额）**不在** `balance_adj._SPECS`（balance_adj 只登记
  资产类），科目码取 I 循环科目单一真源 ``four_table.i_cycle_accounts.I_CYCLE_SEGMENTS`` 的段
  兜底码（与 i_extra_checks 头注「I6=6604 损益类发生额」同源）。

**I5 不在本模块**：I5 后端没有勾稽产出方（无标准科目，`balance_adj.SPECS["I5"].no_account_reason`，
波次 1.2 裁决 CHECKS_FINAL 定稿）⇒ 门禁不扫 I5。

**blocking 判据 = 金额型白名单**（同 D1/D4/D-cycle/H/F；D1 教训：「warn=True 不通过即 blocking」
在真库演练下恒 0）：白名单（:data:`I_CYCLE_BLOCKING_CHECK_IDS`）不通过 ⇒ blocking；白名单外
不通过 ⇒ warning；通过 ⇒ passed。白名单初版 = 五条「审定 ↔ TB」金额勾稽（design §8 裁定：
只放真库有数据的锚点核对条）；tasks 4.3 真库演练校准后定稿；守卫钉各 id 与产出方常量逐字一致。
"""
from __future__ import annotations

import logging
from typing import Any, Mapping
from uuid import UUID

import sqlalchemy as sa

from app.services.consistency_gate._models import CheckItem, _fail, _ok

logger = logging.getLogger(__name__)

#: 五科目：wp_code → 检查项名称前缀（仪表盘 ``_infer_cycle_from_check`` 按编码前缀归 I 循环）
SUBJECT_NAMES: dict[str, str] = {
    "I1": "I1 无形资产勾稽",
    "I2": "I2 开发支出勾稽",
    "I3": "I3 商誉勾稽",
    "I4": "I4 长期待摊费用勾稽",
    "I6": "I6 研发费用勾稽",
}

#: 金额型硬勾稽白名单：不通过 ⇒ blocking。初版五条 = design §8 裁定的「审定 ↔ TB」金额条：
#: ``i1.tb_diff``（三区块审定小计 vs 1701/1702/1703）、``i2.tb_diff``（开发支出审定 vs 1704）、
#: ``i3.tb_diff``（商誉审定 vs 1711）、``i4.tb_diff``（长期待摊审定 vs 1801）、
#: ``i6.tb_diff``（研发费用审定 vs 6604 本期发生额）。
#: 三角 / 借贷平衡类（``i1.triangle`` / ``i4.triangle`` / ``i2.check_balance`` /
#: ``i6.check_balance`` / ``i6.validate_vri601``）不放——它们不含 TB 侧、数据源是前端行清单
#: 而非推送链路，稳定性未经真库演练（D1 教训：判据写错 ⇒ blocking 恒 0 = 永红门禁等于没门禁）。
#: 🔴 tasks 4.3 真库演练校准后定稿，不擅自扩。
I_CYCLE_BLOCKING_CHECK_IDS: frozenset[str] = frozenset({
    "i1.tb_diff",   # I1-1 三区块审定小计 vs 试算表 1701/1702/1703 审定数
    "i2.tb_diff",   # I2-1 开发支出审定合计 vs 试算表 1704 审定数
    "i3.tb_diff",   # I3-1 商誉审定合计 vs 试算表 1711 审定数
    "i4.tb_diff",   # I4-1 长期待摊审定合计 vs 试算表 1801 审定数
    "i6.tb_diff",   # I6-1 研发费用审定合计 vs 试算表 6604 本期发生额
})


def _tb_codes(code: str) -> tuple[str, ...]:
    """试算表科目码。

    I1~I4 取推送侧单一来源 ``balance_adj._SPECS[code].account_codes``；I6 是损益类不在
    `balance_adj._SPECS`（那里只登记资产类），改取 I 循环科目单一真源
    ``four_table.i_cycle_accounts.I_CYCLE_SEGMENTS`` 的段兜底码（6604）。不另抄字面量。
    """
    from app.services.formula_push.bindings import balance_adj

    if code in balance_adj._SPECS:
        return tuple(balance_adj._SPECS[code].account_codes)
    from app.services.four_table.i_cycle_accounts import I_CYCLE_SEGMENTS

    codes: list[str] = []
    for seg in I_CYCLE_SEGMENTS[code]:
        # fallback 形态两型：字符串（资产类段）或元组（I6 损益类 ('6604',)）——统一摊平为一维
        fb = seg.fallback
        if not fb:
            continue
        codes.extend(fb if isinstance(fb, (tuple, list)) else [fb])
    return tuple(dict.fromkeys(codes))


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
    """推送同款试算表附注行；试算表不可用返回 None（tb 类勾稽自然不产出）。

    I6 损益类经 ``code_note_rows`` 内部 ``_is_pl_code`` 自动取「本期发生额」列（同 I6 勾稽口径）。
    """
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
        severity = "blocking" if (not ok and check_id in I_CYCLE_BLOCKING_CHECK_IDS) else "warning"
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


async def build_i_cycle_check(db: Any, project_id: UUID, year: int,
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
# 形态取 _d_cycle_checks / _f_cycle_checks / _h_checks 先例（mixin 定义在伴生模块内，不另建
# _i_gate_mixin.py：只有一个方法要借，单独 5 行文件不值得多一个导入点）。import 放模块尾部——
# _impl 定义完 check_i_cycle_hub_checks 后才能借。

from app.services.consistency_gate._impl import ConsistencyGate as _Impl  # noqa: E402 须在 _impl 定义 I 循环方法后导入


class IChecksMixin:
    """I 循环五科目统一勾稽（组合类见 _gate.ConsistencyGate）。"""

    check_i_cycle_hub_checks = _Impl.check_i_cycle_hub_checks

    # 🔴 helper 必须一并借：组合类不是 _Impl 子类，主方法体内的 ``self._i_cycle_subject_items``
    # 与 ``self._I_CYCLE_STRUCTURAL_SUFFIXES`` 只会在 _Impl 上解析；只借主方法 ⇒ 生产入口
    # （router/签字/导出走 _gate.ConsistencyGate）跑 hub 检查必 AttributeError，被 ``@_guarded``
    # 吞成单条 exception 条目，五科勾稽在生产路径恒不执行（tmp_i_gate/gate_rehearsal.py 演练实证）。
    _i_cycle_subject_items = _Impl._i_cycle_subject_items
    _I_CYCLE_STRUCTURAL_SUFFIXES = _Impl._I_CYCLE_STRUCTURAL_SUFFIXES
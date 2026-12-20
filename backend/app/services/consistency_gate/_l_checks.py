"""一致性门控 — L 循环八科目统一勾稽（L1~L8，只读消费公式中心勾稽产出）

spec l-cycle-formula-second-tier-closure 波次 4（R3）。照 :mod:`_d_cycle_checks` / :mod:`_f_cycle_checks`
样板：`_impl.py` 只加一个 ``@_guarded("l_cycle_hub_checks")`` 方法 + 每科目一个分支出口方法，
避免多改逼近行数上限的 `_impl.py`。

- 数据源 = ``formula_subjects.SUBJECTS[code].check_producer`` 登记的产出函数（L1~L8 八科指向
  :mod:`formula_hub.l_extra_checks` 的具名入口，与推送 note_direct.entry_checks 同一 check_producer，
  纯函数，不回写任何数据；体系 B 零改动）；
- entries = 该科目底稿 ``checklist_responses`` 现值的 ``{item_id: remark}`` 叠加层；
- tb_rows = 恒传 None：🔴 L 系走 note_direct 族，``entry_checks`` 本来就传 ``tb_rows=None``
  （F 系注释「不取试算表」是有意设计，WAVE3_KEYS_VERIFIED §0 裁决 L 系 tb_diff 本批不建）⇒
  本模块**不查四表组装 tb_rows**（与 F/D 版的 ``_load_tb_rows`` 不同），少一次全表查询。

**blocking 判据 = 金额型白名单**（同 D1/D4/D-cycle/F-cycle；D1 教训：「warn=True 不通过即 blocking」
在真库演练下恒 0）：白名单（:data:`L_CYCLE_BLOCKING_CHECK_IDS`）不通过 ⇒ blocking；白名单外 ⇒
warning；通过 ⇒ passed。🔴 L 系没有 tb_diff ⇒ 初版白名单为空集（HANDOFF2 裁决），候选
adjudication_vs_detail / balance_check 待波次 4.6 真库演练校准后再定。

**旧体系 A 并存**：``check_l_cycle_triangle_reconciliation``（VR-L8-01/L1-01/L3-01）三条均为体系 A
独有口径（前端无同型页面算法，tasks 1.3 已核实），本批不退役、只加函数头注释。
"""
from __future__ import annotations

import logging
from typing import Any, Mapping
from uuid import UUID

import sqlalchemy as sa

from app.services.consistency_gate._models import CheckItem, _fail, _ok

logger = logging.getLogger(__name__)

#: 八科目：wp_code → 检查项名称前缀（仪表盘 ``_infer_cycle_from_check`` 按编码前缀归 L 循环；
#: CYCLES 已含 "L"，tasks 4.5 只加单测钉住不改生产代码）
SUBJECT_NAMES: dict[str, str] = {
    "L1": "L1 短期借款勾稽",
    "L2": "L2 应付利息勾稽",
    "L3": "L3 长期借款勾稽",
    "L4": "L4 应付债券勾稽",
    "L5": "L5 长期应付款勾稽",
    "L6": "L6 专项应付款勾稽",
    "L7": "L7 其他非流动负债勾稽",
    "L8": "L8 财务费用勾稽",
}

#: 金额型硬勾稽白名单：不通过 ⇒ blocking。🔴 空集是演练定稿结论（2026-12-18 波次 4.6，
#: drill_46.py 三项目只读演练 failed=0）——L 系无 tb_diff（note_direct 族不传 TB，WAVE3 §0），
#: 金额型候选（各科 adjudication_vs_detail / balance_check）真库演练无失败 ⇒ 维持留痕级（warning）。
#: 🔴 再演练触发条件：真实项目录入 L 系审定数（checklist_responses 有 L1~L8 现值）后复扫；
#: 若届时出现金额型失败再定白名单，不擅自扩（D1 教训：恒 0 白名单 = 没门禁，但无数据时硬设也是假绿）。
#: 守卫钉本集合与白名单成员 id 逐字等于 ``l_extra_checks`` 的产出常量。
L_CYCLE_BLOCKING_CHECK_IDS: frozenset[str] = frozenset()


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
        severity = "blocking" if (not ok and check_id in L_CYCLE_BLOCKING_CHECK_IDS) else "warning"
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


async def build_l_cycle_check(db: Any, project_id: UUID, year: int,
                              code: str, entries: Mapping[str, Any]) -> list[CheckItem]:
    """单科目勾稽检查项（entries 已由 ``_load_entries`` 取好；分支判定在 _impl）。

    勾稽全部缺数据不产出 ⇒ 返回空列表（_impl 转 not_executed）；否则逐条勾稽一项。
    tb_rows 恒 None（note_direct 族不取试算表，L 系勾稽纯读 responses 条目）。
    """
    results = _producer(code)(entries, None)
    return _to_items(results, code)

"""公式推送 skip 原因分层（2026-12-21 公式管理 D~N 体检 #5）+ 明细跟随空因指引（#6）+ 试算表体检告警（#7）。

和平物流实测 97 条 skipped 被用户当故障排查；这里钉死三档归类（设计性跳过 / 数据缺口 / 配置缺口），
以及 no_aux_type 空因附带可操作指引、试算表体检前置空科目骨架告警。
"""
from __future__ import annotations

import pytest

from app.services.formula_push.skip_classification import (
    classify_push_item,
    classify_skip_reason,
    format_skip_label,
    summarize_skip_categories,
    summarize_skip_items,
)


def test_zero_row_with_existing_details_is_not_missing_data():
    reason = '附注「其他应收款」表中没有「应收股利」行（取数为 0，按实际内容出行，不补空行）；'
    assert classify_skip_reason(reason + '本科目取数为 0，表里已有其他明细行，合计按本表其他行计算，附注保持原值') == 'design'
    assert classify_skip_reason('国企模板没有按组合明细表，不写上市版组合明细') == 'design'
    assert classify_skip_reason(reason + '没有 2024 年试算表') == 'data'
    assert classify_skip_reason('K1-2 明细数据缺失，组合未审数保持原值') == 'data'


def test_d6_g3_m1_regular_skips_are_design_not_data():
    """D6 国企模板不适用、G3/M1 零值不补行：不能因为原因里带「明细」被判成数据缺口。"""
    assert classify_skip_reason('国企模板没有按组合明细表，不写上市版组合明细') == 'design'
    m1 = ('附注「其他应付款」表中没有「应付股利」行（取数为 0，按实际内容出行，不补空行）；'
          '本科目取数为 0，表里已有其他明细行，合计按本表其他行计算，附注保持原值')
    g3 = ('附注「其他应收款」表中没有「应收股利」行（取数为 0，按实际内容出行，不补空行）；'
          '本科目取数为 0，表里已有其他明细行，合计按本表其他行计算，附注保持原值')
    assert classify_skip_reason(m1) == 'design'
    assert classify_skip_reason(g3) == 'design'
    # 同一行带真实缺口（缺上年试算表）仍是数据缺口
    assert classify_skip_reason(m1.replace('附注保持原值', '没有 2024 年试算表')) == 'data'


def test_conflict_blocked_and_real_gaps_are_explainable():
    # 真实缺数
    assert classify_skip_reason('损益类上期发生额取上年试算表：本项目没有 2024 年试算表，没有上年项目') == 'data'
    assert classify_skip_reason('上期列是上年年初余额，本年试算表没有，附注保持原值') == 'data'
    assert classify_skip_reason('附注「货币资金」表中没有「数字货币」行（取数为 0，按实际内容出行，不补空行）') == 'design'
    assert classify_skip_reason('试算表尚未生成（四表导入并重算试算表后推送）') == 'data'
    assert classify_skip_reason('本项目没有 D2 底稿') == 'data'
    assert classify_skip_reason('银行存款明细中没有该行（四表 1002，在底稿「重新取数」后纳入）') == 'data'
    # 配置缺口
    k3 = ('附注 八、42「其他应付款」的底稿同步结果里没有「按款项性质列示」表，'
          '仅旧模板中存在，请核对 K3 披露明细并重新同步，未推送')
    assert classify_skip_reason(k3) == 'config'
    assert classify_skip_reason('附注表缺少「期末」列：表头里找不到唯一的「期末 / 期初」金额列') == 'config'
    # 模板不适用 / 人工保护不误报为缺数
    assert classify_skip_reason('本项目口径没有这张底稿的披露表') == 'design'
    assert classify_skip_reason('章节不适用于本项目口径（单体项目的合并专属章节等），未写入') == 'design'
    # 冲突与拒写
    assert classify_skip_reason('底稿并发修改，附注本次未推送') == 'conflict'
    assert classify_skip_reason('底稿（复核通过）公式推送不改写（下次打开编辑后重新推送）') == 'blocked'
    assert classify_skip_reason('附注 八、5 标记了整节人工覆盖，未写入') == 'blocked'
    # 动作直接决定冲突 / 归属拒写，不依赖原因文字
    assert classify_push_item('conflict', '任意原因') == 'conflict'
    assert classify_push_item('blocked', '写入归属矩阵没有这一格，按未登记拒写') == 'blocked'
    assert classify_push_item('skipped', '国企模板没有按组合明细表，不写上市版组合明细') == 'design'


def test_receipt_items_carry_category_and_totals_match_skipped_count():
    from app.services.formula_push.results import BLOCKED, CONFLICT, PushItem

    items = [
        PushItem('D6.disc.listed.groups', 'note', 'note', None, 'skipped',
                 reason='国企模板没有按组合明细表，不写上市版组合明细'),
        PushItem('G3.note.main', 'note', 'note', None, 'skipped',
                 reason='附注「其他应收款」表中没有「应收股利」行（取数为 0，按实际内容出行，不补空行）'),
        PushItem('D4.note.main', 'note', 'note', None, 'skipped',
                 reason='没有 2024 年试算表，没有上年项目'),
        PushItem('K3.note.subtable_4', 'note', 'note', None, 'skipped',
                 reason='附注 八、42「其他应付款」里没有「按款项性质列示」表（子表规则只按表名精确定位），未推送'),
        PushItem('X1', 'note', 'note', None, CONFLICT, reason='并发修改：条目「a」在推送期间被保存'),
        PushItem('X2', 'note', 'note', None, BLOCKED, reason='写入归属矩阵没有这一格，按未登记拒写'),
        PushItem('W1', 'note', 'note', None, 'write', reason=None),
        PushItem('U1', 'note', 'note', None, 'unchanged', reason=None),
    ]

    detail_items = [item.as_dict() for item in items]
    categories = [it.get('category') for it in detail_items]
    assert categories == ['design', 'design', 'data', 'config', 'conflict', 'blocked', None, None]

    counts, review, top = summarize_skip_items(items)
    assert counts == {'design': 2, 'data': 1, 'config': 1, 'conflict': 1, 'blocked': 1}
    assert sum(counts.values()) == 6  # == skipped-like count (skipped + conflict + blocked)
    assert {row['category'] for row in review} == {'data', 'config', 'conflict', 'blocked'}
    assert all(row['category'] != 'design' for row in review)
    assert top[0]['count'] >= 1 and {row['reason'] for row in top} >= {'没有 2024 年试算表，没有上年项目'}


def test_e1_zero_conditional_row_is_design_skip():
    from app.services.formula_push.bindings import e1_calc

    rows = {r["key"]: r for r in e1_calc.disclosure_main_rows({}, "soe")}
    digital = rows["digital"]
    assert digital["ending_resolved"] is False
    assert digital["ending_reason"] == "取数为 0，按实际内容出行，不补空行"
    assert classify_skip_reason(f"附注「货币资金」表中没有「数字货币」行（{digital['ending_reason']}）") == "design"
    # 非条件行（如银行存款）取不到仍是数据缺口，不补零为正常
    assert "ending_reason" not in rows["bank"]

    with_digital = {"E1-adj-slot-digital": "100"}
    resolved = {r["key"]: r for r in e1_calc.disclosure_main_rows(with_digital, "soe")}["digital"]
    assert resolved["ending_resolved"] is True and resolved["ending"] == 100.0


def test_skip_classification_three_buckets() -> None:
    # 设计性跳过：国企模板不写上市版披露表、模板类型无对应章节、按实际内容出行
    assert classify_skip_reason("本项目附注为国企模板，不写上市版披露表") == "design"
    assert classify_skip_reason("附注模板类型「soe」没有对应的附注章节，未推送附注") == "design"
    assert classify_skip_reason("附注「营业收入、营业成本」表中没有「其他业务」行（取数为 0，按实际内容出行，不补空行）") == "design"
    # 企业没有该科目 → 按实际业务跳过，不算数据缺口
    assert classify_skip_reason("底稿未取到该行数值（本项目无此科目），附注保持原值") == "design"
    # 数据缺口：无上年试算表、明细未建立
    assert classify_skip_reason(
        "损益类上期发生额取上年试算表：本项目没有 2024 年试算表，没有上年项目"
    ) == "data"
    assert classify_skip_reason("D2-2 明细表还没有行") == "data"
    # 配置缺口：章节标题不匹配、表名不匹配、章节未生成
    assert classify_skip_reason("附注 八、23 是「在建工程」章节，不是「工程物资」，未推送") == "config"
    assert classify_skip_reason("附注 八、65「销售费用」里没有「销售费用（按费用性质列示）」表（子表规则只按表名精确定位），未推送") == "config"
    assert classify_skip_reason("附注尚未生成「八、9」章节") == "config"
    assert classify_skip_reason("") == "other"
    assert classify_skip_reason(None) == "other"


def test_summarize_skip_categories_sorts_and_only_nonzero() -> None:
    reasons = [
        "本项目附注为国企模板，不写上市版披露表",
        "本项目附注为国企模板，不写上市版披露表",
        "附注 八、23 是「在建工程」章节，不是「工程物资」，未推送",
        "底稿未取到该行数值（本项目无此科目），附注保持原值",
    ]
    assert summarize_skip_categories(reasons) == {"design": 3, "config": 1}
    assert summarize_skip_categories([]) == {}


def test_format_skip_label() -> None:
    assert format_skip_label("design") == "设计性跳过"
    assert format_skip_label("data") == "数据缺口"
    assert format_skip_label("config") == "配置缺口"
    assert format_skip_label("conflict") == "并发冲突"
    assert format_skip_label("blocked") == "归属拒写"
    assert format_skip_label("other") == "其他"
    assert format_skip_label("unknown_key") == "unknown_key"


def test_aux_skip_hint_has_actionable_guidance() -> None:
    from app.services.formula_hub.detail_seed import aux_skip_hint

    hint = aux_skip_hint("no_aux_type")
    assert "辅助余额表" in hint and "往来单位" in hint, "no_aux_type 必须给出可操作指引（去哪补维度）"
    assert aux_skip_hint("no_active_dataset"), "no_active_dataset 也要有指引"
    assert aux_skip_hint("unknown_reason") == ""


@pytest.mark.asyncio
async def test_leaf_coding_warnings_surface_empty_skeleton_parent() -> None:
    """试算表体检把「空科目骨架」告警前置：父码有金额、下级全 0 → warnings 点名，consistent 不受影响。"""
    from decimal import Decimal
    from types import SimpleNamespace
    from uuid import uuid4

    from app.services.trial_balance_service import TrialBalanceService

    class _Result:
        def __init__(self, rows):
            self._rows = rows

        def scalars(self):
            return self

        def all(self):
            return self._rows

    rows = [
        SimpleNamespace(standard_account_code="2211", audited_amount=Decimal("100"), account_name="应付职工薪酬"),
        SimpleNamespace(standard_account_code="221101", audited_amount=Decimal("0"), account_name="工资"),
        SimpleNamespace(standard_account_code="1001", audited_amount=Decimal("50"), account_name="库存现金"),
    ]

    class _DB:
        async def execute(self, _q):
            return _Result(rows)

    svc = TrialBalanceService(_DB())
    warnings = await svc.leaf_coding_warnings(uuid4(), 2025)
    assert len(warnings) == 1
    assert warnings[0]["code"] == "2211"
    assert "空科目骨架" in warnings[0]["message"] or "下级科目金额全部为 0" in warnings[0]["message"]

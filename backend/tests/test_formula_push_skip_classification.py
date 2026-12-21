"""公式推送 skip 原因分层（2026-12-21 公式管理 D~N 体检 #5）+ 明细跟随空因指引（#6）+ 试算表体检告警（#7）。

和平物流实测 97 条 skipped 被用户当故障排查；这里钉死三档归类（设计性跳过 / 数据缺口 / 配置缺口），
以及 no_aux_type 空因附带可操作指引、试算表体检前置空科目骨架告警。
"""
from __future__ import annotations

import pytest

from app.services.formula_push.skip_classification import (
    classify_skip_reason,
    format_skip_label,
    summarize_skip_categories,
)


def test_skip_classification_three_buckets() -> None:
    # 设计性跳过：国企模板不写上市版披露表、模板类型无对应章节、按实际内容出行
    assert classify_skip_reason("本项目附注为国企模板，不写上市版披露表") == "design"
    assert classify_skip_reason("附注模板类型「soe」没有对应的附注章节，未推送附注") == "design"
    assert classify_skip_reason("附注「营业收入、营业成本」表中没有「其他业务」行（取数为 0，按实际内容出行，不补空行）") == "design"
    # 数据缺口：无上年试算表、无此科目、明细未建立
    assert classify_skip_reason(
        "损益类上期发生额取上年试算表：本项目没有 2024 年试算表，没有上年项目"
    ) == "data"
    assert classify_skip_reason("底稿未取到该行数值（本项目无此科目），附注保持原值") == "data"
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
    assert summarize_skip_categories(reasons) == {"design": 2, "config": 1, "data": 1}
    assert summarize_skip_categories([]) == {}


def test_format_skip_label() -> None:
    assert format_skip_label("design") == "设计性跳过"
    assert format_skip_label("data") == "数据缺口"
    assert format_skip_label("config") == "配置缺口"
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

"""G4 试算表净额：原值 − 减值 − 一年内到期，推送不再只取写死的 1504。"""
from decimal import Decimal

from app.services.formula_push.bindings import balance_adj
from app.services.formula_push.rules import PushRule, PushSource, PushTarget
from app.services.formula_push.bindings.balance_adj import BalanceAdjSources
from app.services.formula_push.sources import FormulaSources, TbAuditedSnapshot
from app.services.four_table.g4_tb_net import G4TbScope, one_year_audited, pushed_tb_amount


def test_pushed_amount_is_gross_minus_provision_minus_one_year():
    scope = G4TbScope(("1504",), ("1505",))
    tb = {
        "1504": {"期末余额": Decimal("1000")},
        "1505": {"期末余额": Decimal("100")},
    }
    entries = {"G4-1-rows": '{"original__one-year": {"closingUnadjusted": 50, "closingAdjustment": 0}}'}
    assert one_year_audited(entries) == Decimal("50")
    assert pushed_tb_amount(tb, scope, entries) == 850


def test_formula_target_uses_resolved_net_not_static_1504():
    binding = balance_adj.binding_for("G4")
    binding._g4_scope = G4TbScope(("1604",), ("1605",))
    binding._last_tb_data = {
        "1604": {"期末余额": Decimal("800")},
        "1605": {"期末余额": Decimal("30")},
        "1504": {"期末余额": Decimal("99999")},
    }
    entries = {"G4-1-rows": '{"original__one-year": {"closingUnadjusted": 20, "closingAdjustment": 5}}'}
    rule = PushRule(
        rule_id="G4.tb_amount", page_key="workpaper:G4", stage="source", policy="system",
        target=PushTarget(domain="workpaper", wp_code="G4", sheet_code="G4-1", item_id="G4-1-tb-amount"),
        source=PushSource(kind="formula", expression="TB('1504','期末余额')", context=(("tb", "trial_balance_audited"),)),
        triggers=("manual",), description="test",
    )
    sources = BalanceAdjSources(formula=FormulaSources(tb=TbAuditedSnapshot(tb_data={}, available=True)))
    targets, skips = binding._formula_target(rule, entries, sources)
    assert skips == []
    assert targets[0].formula_value == 745

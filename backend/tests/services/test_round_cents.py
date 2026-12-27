"""``_decimal_helpers.round_cents``：float 金额按分 half-up，与前端 ``utils/decimal.ts`` ``roundCents`` 同算法。

前端 ``src/utils/__tests__/roundCents.spec.ts`` 对同一份样例 ``tests/fixtures/round_cents_cases.json`` 断言，
任一侧改算法另一侧必红。另钉住原先各自复刻 ``Math.round(x * 100) / 100`` / 银行家舍入的 8 个辅助函数都改走它。
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from app.services._decimal_helpers import round_cents

_CASES = json.loads((Path(__file__).resolve().parents[1] / "fixtures" / "round_cents_cases.json").read_text(encoding="utf-8"))["cases"]


def test_shared_cases_match_frontend_expectations() -> None:
    assert len(_CASES) > 300
    bad = [c for c in _CASES if not (round_cents(c["x"]) == c["expected"]
                                     and math.copysign(1, round_cents(c["x"])) == math.copysign(1, c["expected"]))]
    assert bad == []


@pytest.mark.parametrize("x, expected", [
    (1.005, 1.01),      # floor(x*100+0.5) 写法得 1.0
    (0.125, 0.13),      # round(x*100)/100（银行家）得 0.12
    (-1.005, -1.01),
    (0.03 * 5.5, 0.17),  # 0.16499999999999998
])
def test_known_divergences_of_old_helpers(x: float, expected: float) -> None:
    assert round_cents(x) == expected


def test_non_finite_and_huge_pass_through() -> None:
    assert math.isnan(round_cents(float("nan")))
    assert round_cents(float("inf")) == float("inf")
    assert round_cents(1e21) == 1e21
    assert math.copysign(1, round_cents(-0.001)) == 1.0


def test_mirrors_delegate_to_round_cents() -> None:
    from app.routers.wp_render_strategies._k1_import_export import _k1_1_round2
    from app.services.formula_hub.checklist_f3_sources import _round2 as f3_round2
    from app.services.formula_hub.d1_extra_checks import _cents
    from app.services.formula_hub.f_cycle_common import js_round2
    from app.services.formula_push.bindings.balance_adj_calc import _round2 as bal_round2
    from app.services.formula_push.bindings.k1 import _round2 as k1_round2
    from app.services.formula_push.bindings.k1_calc import _round2 as k1c_round2
    from app.services.four_table.k1_detail_seed import _round2 as seed_round2

    for fn in (_k1_1_round2, f3_round2, _cents, js_round2, bal_round2, k1_round2, k1c_round2, seed_round2):
        assert [fn(x) for x in (1.005, 0.125, -1.005, 0.03 * 5.5)] == [1.01, 0.13, -1.01, 0.17], fn.__module__
